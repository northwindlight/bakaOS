# bakaOS

面向全志 D1 哪吒开发板的轻量 Linux 系统：主线内核、musl、Bash、OpenRC，根文件系统位于 SPI NAND 的 UBI/UBIFS 卷。目标是把已经运行起来的系统变成可以从源码构建、定位问题、持续更新的项目。

目前为 **0.1 开发版**。仓库正在从单机实验整理为公开构建系统；构建验证和真机验证分别记录在 [验证记录](docs/validation.md)。不要把生成文件视为已通过刷机验收的发行镜像。

## 支持范围

第一块板：Allwinner D1-H Nezha，玄铁 C906，1 GiB RAM、256 MiB SPI NAND。串口 UART0，115200 8N1。首版支持 NAND 上已有 boot0 的设备；SD 卡启动、其他容量和其他板型尚未验证。

运行链为：

```text
Allwinner boot0 → 带 D1 加载头的 OpenSBI → 自编 U-Boot
  → UBI rootfs:/boot/kernel.uImage + /boot/dtb
  → 内嵌 initramfs → UBIFS rootfs → BusyBox init → OpenRC
```

boot0/fes1 及全志专有封包工具没有收入源码仓库。其获取、使用和再分发条件需要单独核实；首版不宣称全启动链均为开源实现。

## 构建

宿主基线为 Debian 13 / aarch64。构建以普通用户运行。先按构建说明安装依赖，再从仓库根目录运行一条命令。[构建说明](docs/build.md)

```sh
make BAKA_ETHADDR=02:00:00:00:00:01
```

构建会校验锁定源码，生成 OpenSSH/SFTP 用户态、initramfs、内核与模块、固件组件及 UBI 镜像，最后检查产物。示例 MAC 用于离线构建测试，部署时请为每块板指定唯一的本地管理 MAC。

默认 profile 为 `stock`，保留 1008 MHz 上限。显式选择 `overclock-1152` 可构建最高 1152 MHz 的实验配置。[超频配置与回退](docs/overclock.md)

```sh
make BAKA_PROFILE=overclock-1152 BAKA_ETHADDR=02:00:00:00:00:01
```

产物、构建清单和 SHA256 位于 `out/artifacts/`。`rootfs.ubi` 仅供匹配的 NAND `sys` 分区使用。已有兼容启动固件、分区几何匹配且 `sys` 无坏块的哪吒可通过 USB FEL 更新该分区。带坏块的 NAND 可从独立救援 Linux 使用 MTD 工具安装。[FEL 刷入与恢复](docs/install.md)

启动固件封包可用 `make PACK_BOOT=1 BAKA_ETHADDR=02:00:00:00:00:01` 生成，需提供外部封包工具和模板。构建阶段只生成文件。[外部封包输入](docs/install.md)

标准用户态包括 musl、BusyBox、Bash、OpenRC、dhcpcd 和 OpenSSH/SFTP，Dropbear 保留为备用。现役板与源码构建的功能差距见[现状和后续工作](docs/roadmap.md)。

首次启动在串口设置本机 root 密码，并可录入 SSH 公钥；没有共享默认密码、预置私钥或 Wi-Fi 凭据。Dropbear 仅接受公钥登录。内核和模块成套构建，禁止靠伪造旧版本串复用模块。

## 维护

- 改依赖：更新 `sources.lock.json`，记录来源和原因，干净构建。
- 改板型：新增 `boards/<board>/`，不要往公共脚本加入宿主绝对路径。
- 改服务：验证无网络启动、获得地址、DHCP 续租和重启；不要用一次性 DHCP 代替客户端常驻。
- 发版本：依照 [发布流程](docs/release.md)，保存源代码、补丁、配置、构建环境和 SHA256。

提交问题请附板型、版本、串口启动日志和复现步骤，先删去密码、公钥以外的密钥、无线凭据及个人网络信息。[贡献说明](CONTRIBUTING.md)

镜像内 `/etc/bakaos/build.json` 保存源码版本、依赖锁定和构建工具信息；`/etc/os-release` 的 BUILD_ID 对应源码摘要，方便报告和追踪重建。

原创构建脚本与文档采用 MIT；Linux、U-Boot、BusyBox 等上游代码及其衍生补丁仍遵守各自许可，见 [第三方来源](THIRD_PARTY.md)。
