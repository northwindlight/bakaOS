# 从源码构建

## 宿主

已检查的环境为 Debian 13 / aarch64，原生 RISC-V 交叉 GCC 和 LLVM。预计至少预留 15 GiB，完整内核模块构建可能更多，建议 25 GiB。默认 `JOBS=4`，可自行降低。

```sh
sudo apt install build-essential git patch python3 curl ca-certificates \
  gcc-riscv64-linux-gnu binutils-riscv64-linux-gnu linux-libc-dev-riscv64-cross \
  clang lld llvm bison flex bc libssl-dev libelf-dev libncurses-dev \
  meson ninja-build pkg-config device-tree-compiler u-boot-tools mtd-utils \
  rsync cpio gzip xz-utils bzip2 kmod qemu-user-static
```

`make doctor` 只检查环境，不安装软件。Python 至少 3.12，解包使用 tar 的 data 过滤器。内核玄铁扩展依赖编译器支持；记录实际 `clang --version`，不能只记录“已装 clang”。

## 输入和输出

`sources.lock.json` 为唯一源码版本入口。Git 源固定到完整提交 ID，tar 源固定 SHA256，补丁按清单顺序应用。源码准备仅修改 `out/src/`，不修改原有工作树。`out/cache/` 可离线预置源码包；本地缓存并不等于已经核实上游签名。

首次下载可能较慢，内核 Git 快照解包也会生成大量文件。构建入口为 `scripts/baka.py`，Makefile 是它的快捷方式。一个输出目录仅允许一个写入者。

依次运行 README 中命令。用户态阶段先导出内核 UAPI 头，再编 musl 工具链包装器，随后构建 BusyBox、Bash、libcap、OpenRC、Dropbear 和 dhcpcd。所有 ELF 都面向 riscv64；musl 的安装前缀是构建 sysroot，运行时解释器固定为 `/lib/ld-musl-riscv64.so.1`。

BusyBox 保留现有白名单：rootfs 193 项，initramfs 195 项；按实际 `busybox.links` 精确比较，缺少或多出都会失败。`/bin/sh` 在 rootfs 中为 Bash，在 initramfs 中为 BusyBox ash。

内核采用现有 6.18.44 补丁基线。以下配置必须内建，否则 NAND、USB 或 switch_root 启动可能失败：DMA_SUN6I、SPI_SUN6I、MTD_SPI_NAND、MTD_UBI、UBIFS_FS、PHY_SUN4I_USB、DEVTMPFS 和 initramfs。模块安装到同一次构建生成的 release 目录。

U-Boot 只构建固件目标，使用 `NO_PYTHON=1`，不编译宿主 pylibfdt Python 绑定；避免旧树的 SWIG 接口与新宿主不兼容。内置 C 版 dtc 仍正常参与固件构建。

源码版本或补丁变化后，入口会拒绝复用指纹不符的源码树。将对应 `out/src/<name>` 和 `out/build/<name>` 移出后重新构建；无需触碰旧项目目录。正式发布应从空的 `out/` 开始。

基础用户态完成后运行 `make openssh`，编译动态链接的 OpenSSL/zlib/OpenSSH，安装 SFTP 服务端并把默认 SSH 服务切换到 OpenSSH。运行时 CA 路径固定为 `/etc/ssl`；CA 证书包与 curl/wget 的配方仍列在扩展工作中，不把编出 TLS 库当成已验证 HTTPS 工具链。

## 虚拟机启动检查

内核和 rootfs 构建完成后安装 `qemu-system-misc`，运行 `make qemu`。它复制 rootfs 到 `out/qemu/`，以 RAM 根启动真实 BusyBox init / OpenRC，首次设置和测试写入仅存在于虚拟机内存。串口日志位于 `out/qemu/serial.log`，Ctrl-a x 退出。

可检查 `rc-status -a`、`ip -4 addr show eth0`、`ps`；测试网卡 down/up 后 DHCP 恢复。虚拟机没有对外映射 SSH 端口。该测试覆盖用户态启动，不覆盖 D1 的 boot0、SPI NAND、物理以太网或无线硬件。

需要验证 SSH/SFTP 时可运行 `python3 scripts/qemu.py --ssh-port 2223`，仅绑定宿主的 127.0.0.1；在首次设置中录入测试公钥，再连接 `root@127.0.0.1:2223`。测试密钥和 known_hosts 应放在 `out/qemu/`，不要带入发行 rootfs。

## 可重复性的边界

脚本固定压缩归档中的 UID/GID、时间戳和顺序，记录源码输入。但尚未完成两台干净宿主的逐字节比较；UBIFS/UBI、编译器及工具版本仍可能影响二进制。不能把“输入已固定”写成“全部产物 bit-for-bit reproducible”。

默认用户态为 `-Os -mtune=thead-c906`，便于 qemu-user 冒烟。现役板的向量 OpenSSL 和 `mitigations=off` 属扩展配置，首版不默默混入基础配置。未来向量 profile 必须同时声明工具链、DT 扩展和内核参数，并单独记录真机测试。
