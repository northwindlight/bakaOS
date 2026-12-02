# 从源码构建

## 宿主

已检查的环境为 Debian 13 / aarch64，原生 RISC-V 交叉 GCC 和 LLVM。预计至少预留 15 GiB，完整内核模块构建可能更多，建议 25 GiB。默认 `JOBS=4`，可自行降低。

```sh
sudo apt install build-essential git patch python3 curl ca-certificates \
  gcc-riscv64-linux-gnu binutils-riscv64-linux-gnu linux-libc-dev-riscv64-cross \
  clang lld llvm bison flex bc libssl-dev libelf-dev libncurses-dev \
  meson ninja-build pkg-config device-tree-compiler u-boot-tools mtd-utils \
  rsync cpio gzip xz-utils bzip2 kmod openssl perl file
```

`make doctor` 只检查环境，不安装软件。Python 至少 3.12，解包使用 tar 的 data 过滤器。环境检查还会让 Clang 编译一个使用玄铁扩展的 RISC-V 目标。记录实际 `clang --version`。

## 一键构建

安装依赖后，在仓库目录运行以下命令。

```sh
make BAKA_ETHADDR=02:00:00:00:01
```

示例 MAC 用于离线测试。部署前将它替换成该板独有的本地管理单播地址。可用 `JOBS=8` 指定编译并行度，用 `BAKA_PROFILE=overclock-1152` 生成 1152 MHz 实验镜像。默认 `BAKA_PROFILE=stock`。两种配置共用内核源码和用户态。根文件系统与 OpenSBI 都会写入所选设备树。

默认目标 `all` 检查宿主依赖，准备锁定的源码，构建用户态与 OpenSSH、initramfs、Linux、OpenSBI 和 U-Boot，最后打包并回读校验 UBI。产物与 `SHA256SUMS` 位于 `out/artifacts/`，编译日志位于 `out/logs/`。如果中途失败，查看提示中的日志，修复后可重跑同一条命令。

如需同时生成厂商格式的 `boot_package.fex`，在同一条命令上加 `PACK_BOOT=1` 并提供外部输入。

```sh
make PACK_BOOT=1 BAKA_ETHADDR=02:00:00:00:01 \
  D1_PACK_TOOLS=/path/to/tools D1_SYS_CONFIG=/path/to/sys_config.bin \
  D1_UBOOT_HEADER=/path/to/uboot-header-template.fex
```

`D1_PACK_TOOLS` 目录需要有 `update_uboot` 和 `dragonsecboot`。在 aarch64 宿主上运行 x86_64 工具时，按实际环境填写 `D1_PACK_RUNNER=qemu-x86_64`，并安装并配置对应的模拟器与运行库。刷写步骤见 [安装和恢复](install.md)。

## 输入和输出

`sources.lock.json` 为唯一源码版本入口。Git 源固定到完整提交 ID，tar 源固定 SHA256，补丁按清单顺序应用。源码准备仅修改 `out/src/`，不修改原有工作树。`out/cache/` 可离线预置源码包；本地缓存并不等于已经核实上游签名。如果构建机下载不稳定，可以在联网更顺畅的主机下载固定版本，按清单核对 SHA256，再把对应文件放入 `out/cache/`。

首次下载可能较慢，内核 Git 快照解包也会生成大量文件。构建入口为 `scripts/baka.py`，Makefile 是它的快捷方式。一个输出目录仅允许一个写入者。

也可用 `make prepare` 预下载源码，用 `make userspace openssh initramfs kernel firmware image check BAKA_ETHADDR=...` 分阶段构建。用户态阶段先导出内核 UAPI 头，再编 musl 工具链包装器，随后构建 BusyBox、Bash、libcap、OpenRC、Dropbear 和 dhcpcd。所有 ELF 都面向 riscv64；musl 的安装前缀是构建 sysroot，运行时解释器固定为 `/lib/ld-musl-riscv64.so.1`。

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
