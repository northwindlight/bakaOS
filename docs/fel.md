# 用 USB FEL 更新哪吒的 SPI NAND

这条流程面向 Allwinner D1-H Nezha、1 GiB DDR3、256 MiB MX35LF2GE4AD SPI NAND。现有 boot0 与 boot_package 必须能启动、支持从 sys 的 UBI 卷读取 /boot，并且 sys 已有相同几何的 UBI。此流程只更新 sys 中的内核、DTB、模块和用户态。写入会覆盖旧 rootfs、账户和应用数据，请先导出要保留的文件与配置。

## 在进入 FEL 前记录 MTD

在目标板当前的 Linux 下运行。请把输出和 `/proc/mtd` 带回接 USB 数据线的 Linux 主机。

```sh
cat /proc/mtd
(
    for dev in /sys/class/mtd/mtd[0-9]*; do
        [ -r "$dev/name" ] && [ "$(cat "$dev/name")" = sys ] || continue
        for key in name offset size erasesize writesize bad_blocks bbt_blocks; do
            value=$(cat "$dev/$key") || exit 1
            printf '%s=%s\n' "$key" "$value"
        done
    done
) > sys-mtd.txt
cat sys-mtd.txt
```

`offset` 应为 5242880，`size` 为 263192576，`erasesize` 为 131072，`writesize` 为 2048。只在同一块板的 `bad_blocks` 和 `bbt_blocks` 均为 0 时走直刷。XFEL 1.4.0 按物理地址擦写，没有 Linux MTD/UBI 的坏块管理。有坏块、保留块或无法获取同一块板的 MTD 记录时，从配套的 microSD 救援 Linux 启动，使用 [mtd-utils 安装 sys](install.md#在独立救援-linux-中安装-sys-卷)。救援 Linux 的 DTB 也必须描述现有 NAND 分区。 [XFEL 1.4.0 的 SPI NAND 实现](https://github.com/xboot/xfel/blob/445e8aefe6914c85817cc9bd1d201629364b0ec6/spinand.c)

## 进入 FEL 并识别板子

1. 保持独立的 3.3 V UART0 串口连接，使用 115200 8N1。Linux 主机通过 USB 数据线连接哪吒的 USB0 OTG Type-C 口。
2. 按住 FEL 键给板子上电或复位，待 USB 枚举后松开。主机应检测到 `1f3a:efe8`。
3. 安装可识别 D1/F133 的 XFEL 1.4.0，配置随 XFEL 提供的 udev 权限或在具备 USB 访问权限的终端使用。每次只接一块 FEL 设备，同一次操作期间只运行一个 XFEL 客户端。

```sh
lsusb -d 1f3a:efe8
python3 scripts/nezha-fel.py probe
```

预期显示 `AWUSBFEX ID=0x00185900(D1/F133)` 与 `MX35LF2GE4AD`。如果只看到 Linux 的 SSH 地址而没有这个 USB 设备，把步骤放到实际连接 OTG 的机器上执行。 [D1-H 的 BROM 与 FEL](https://bbs.aw-ol.com/assets/uploads/files/1644998259400-d1-h_usermanual_v1.0.pdf#page=159) · [哪吒开发板原理图](https://dl.linux-sunxi.org/D1/D1_Nezha_development_board_schematic_diagram_20210224.pdf) · [XFEL 1.4.0](https://github.com/xboot/xfel/tree/445e8aefe6914c85817cc9bd1d201629364b0ec6)

## 核对镜像、写入并读回

在仓库根目录运行。使用同一次构建输出的 `rootfs.ubi` 和 `manifest.json`，默认路径为 `out/artifacts`。从其他目录读取时传 `--artifacts /path/to/artifacts`。备份目录须预先存在，留出至少 1 GiB 空间。XFEL 导出数据区备份，不含 OOB 和坏块标记。请将备份和摘要留在本地。若要备份或恢复整片 NAND 含 OOB 的物理状态，请采用对应芯片的原厂流程或 NAND 工具。

先生成离线计划，核对主机输出的镜像大小、摘要和写入范围：

```sh
python3 scripts/nezha-fel.py flash-sys \
    --mtd-info /path/to/sys-mtd.txt --backup /path/to/nezha-before.bin
```

在 FEL 下用同样参数加 `--write` 执行：

```sh
python3 scripts/nezha-fel.py flash-sys \
    --mtd-info /path/to/sys-mtd.txt --backup /path/to/nezha-before.bin --write
```

工具先从板上读取 256 MiB 到新备份并打印 SHA256。它检查备份中的 boot0、TOC1 和原有 UBI 签名，再将 `rootfs.ubi` 写到 `0x500000`。XFEL 的 `spinand write` 会擦除镜像覆盖的块。工具另擦除 sys 尾部，防止旧 UBI 元数据残留。最后逐字节检查镜像和擦空区，并核对 boot0、uboot 和 secure_storage 所在的前 5 MiB。写入后通过 UART 观察正常启动、首次设置和测试重启。命令报错或读回不一致时保留备份和输出，在 FEL 或救援环境中排查。

## 启动固件和空白 NAND 的恢复

`make pack-boot` 输出 `boot_package.fex`，它是 boot0 加载的 TOC1 容器。厂商完整烧录镜像还包含板型配套的 boot0、fes1 和烧录描述。更新启动固件时，按目标板的坏块规则和实际冗余位置处理。历史烧录记录中，厂商工具会根据镜像长度决定第二个副本的位置。

空白 NAND 或启动区损坏时，用全志 PhoenixSuit 经 USB FEL 写入与板型和 SPI NAND 匹配的完整厂商 `.img`。例如，全志 Tina SDK 的 `d1-h_nezha-tina` 方案可打包出 `tina_d1-h-nezha_uart0.img`。 [全志 D1-H 哪吒编译和烧写指南](https://docs.aw-ol.com/d1/study/study_4compile/)

1. 在 Windows 安装全志 USB 烧写驱动和 PhoenixSuit，在“一键刷机”中选择完整 `.img`。 [全志 D1-H 研发生产工具](https://docs.aw-ol.com/d1/source/2_gettools/)
2. 按住哪吒 FEL 键，通过 OTG 连接主机并上电。PhoenixSuit 提示检测到烧录设备后松键，确认开始烧录。
3. 等工具报告完成，再通过串口检查恢复后的启动。用 Linux 核对 MTD 布局，并确认 U-Boot 能从 sys 的 rootfs 卷读取 `/boot`。根据实测结果准备兼容的启动固件，再使用救援 Linux 或本页直刷流程安装 bakaOS。

仓库核验覆盖离线计划、输入校验和模拟 NAND 的写入、读回。当前这套 XFEL 流程的真机烧录和冷启动仍待验收。
