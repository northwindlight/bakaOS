# 安装、更新和恢复

现有兼容启动固件的哪吒可通过 USB FEL 更新 sys。新装或启动区损坏时，先选用该板型的独立救援介质或原厂恢复流程。

## 现役板的实测布局（2026-10-17）

| 分区 | 偏移 | 大小 | 用途 |
| --- | --- | --- | --- |
| boot0 | 0x000000 | 1 MiB | 全志初始化代码 |
| uboot | 0x100000 | 3 MiB | boot_package |
| secure_storage | 0x400000 | 1 MiB | 保留 |
| sys | 0x500000 | 251 MiB | UBI，卷名 rootfs |

实测擦除块 128 KiB、最小写入 2048 B，UBIFS LEB 126976 B；构建明确使用 U-Boot 已启用的 LZO 压缩。这是这块板的记录；刷另一块板前必须读取其 `/proc/mtd` 和 MTD 几何，不能仅凭本表确定目标。旧日志里“256K UBI”“Tina MBR”“FIT boot 分区”的方案不属于当前启动布局。

## 产物

- `rootfs.tar.gz`：root UID/GID 的 rootfs 文件归档，用于检查或离线安装。
- `rootfs.ubifs`：UBIFS 文件系统，不是整片 NAND 数据。
- `rootfs.ubi`：含 rootfs 卷的 UBI 镜像，仅用于匹配的 sys MTD。
- `kernel.uImage`、`dtb`：同一次构建的启动文件，位于 rootfs 的 `/boot/`。
- `u-boot.bin`：链接地址 0x42000640 的主线 U-Boot 裸件，仍需 D1 spare head 和合法 boot_package 容器。
- `opensbi.bin`：自带 0x1000 D1 加载头的 fw_jump；不能再套第二层头。
- `boot_package.fex`：可选的厂商工具封装输出，必须单独真机验收。
- `manifest.json`、`SHA256SUMS`：来源、大小、摘要及开发态标记。

## 首次装机

1. 接好独立串口并验证能进入 FEL / U-Boot；现有维护工具是 `tools/d1uart`，见其 `--help`。不要同时启两个串口读者。
2. 备份整片 NAND 原始数据、坏块信息、分区布局、可启动固件及串口日志。验证备份大小和 SHA256。
3. 在离线副本上完成 boot_package 封装。当前仓库不包含 boot0/fes1 和专有封包工具，也不提供把裸 `u-boot.bin` 当可刷固件的命令。
4. 核对目标 MTD、几何和镜像摘要，再在维护窗口进行刷写。不得对已挂载的根文件系统所在 MTD 执行裸写入。
5. 刷写后读回摘要、从串口观察完整启动；首次设置密码及 SSH 公钥，再检查有线 DHCP 和重启。

initramfs 只挂载已有 UBI，不自动格式化、创建卷或猜测 mtd3。缺失 rootfs 时进入救援 shell，首次初始化必须由安装步骤明确完成。

## 用 FEL 更新 SPI NAND

[FEL 操作手册](fel.md)包含 USB 探测、MTD 几何检查、完整数据区备份、sys 写入和读回命令。已有兼容 boot0/boot_package 并且 sys 无坏块的板可按手册操作。

## 在独立救援 Linux 中安装 sys 卷

前提是已经从 RAM、SD 或 USB 启动独立的救援环境，具备 mtd-utils，且当前根文件系统不在待写入的 sys 分区。先读 `/proc/mtd`、`mtdinfo`、`ubinfo -a` 和 `/proc/mounts`，用实测名称、偏移及几何确定设备号。

下面的 `mtd3` 仅对应上表所述哪吒板；换板必须替换成实际设备。命令会覆盖整个 sys，必须在备份和目标核对完成后手动执行：

```sh
# 如果救援环境已自动 attach sys，先卸载它的所有卷，再 detach 对应设备。
ubidetach -m 3
ubiformat /dev/mtd3 -f rootfs.ubi
ubiattach -m 3
mkdir -p /mnt/newroot
mount -t ubifs ubi0:rootfs /mnt/newroot
sha256sum /mnt/newroot/boot/kernel.uImage /mnt/newroot/boot/dtb
umount /mnt/newroot
sync
```

实际 attach 后的 UBI 编号也以 `ubinfo` 为准，不能假设救援系统没有占用 ubi0。首次未 attach 时不执行 detach。读回文件摘要应与 `manifest.json` 一致，再切换启动介质。

`boot_package.fex` 属另一条维护步骤：必须确认现有 boot0 使用的物理副本位置、坏块处理、目标分区只读属性及可用恢复方式。启动区损坏或空白 NAND 的 boot0/fes1 安装依赖对应板型的原厂恢复流程。

## 使用已有封包工具生成 boot_package

`make pack-boot` 调用标准 `update_uboot` 和 `dragonsecboot`，不手写 TOC1 描述符，也不烧写设备。先完成 `make firmware`，再提供自行取得的外部输入：

```sh
D1_PACK_TOOLS=/path/to/pack-bintools/src \
D1_SYS_CONFIG=/path/to/sys_config.bin \
D1_UBOOT_HEADER=/path/to/valid-d1-u-boot.fex \
make pack-boot
```

`D1_UBOOT_HEADER` 只提供合法的 0x640 spare head 模板；主线代码来自本次构建。OpenSBI 自带头，原样交给封包工具。输入文件摘要写入 `pack-inputs.json`，不记录私人绝对路径。非 x86 宿主可用 `D1_PACK_RUNNER` 指定显式模拟器前缀，例如 `qemu-x86_64 -L /path/to/amd64-root`。需要验证工具的宿主架构及依赖；工具来源和许可不会因脚本调用而改变。

## 内核更新

内核、DTB 与 `/lib/modules/<release>` 必须配套。先在离线 rootfs 验证新版本，保留已验证恢复介质，再安排上板。复制动态库或在用二进制时应写入新文件并原子 rename，避免覆盖正在 mmap 的文件导致 SIGBUS。

不可使用旧全志 `sunxi_flash` 的 sprite 写路径更新启动分区：已有记录显示该路径会只擦除而不编程。FEL 工具的擦除进度也不代表芯片已完成，必须等待完成并读回抽查。

## 验收

检查 UART 登录、rootfs 卷、SSH/SFTP（若安装 OpenSSH）、DHCP 获得/续租/重新插线、无网络启动、正常重启、冷启动、模块加载及恢复入口。以串口日志和读回结果为准；缺少一行日志不能直接断言板子已经死机。
