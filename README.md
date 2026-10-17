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

宿主基线：Debian 13，aarch64；x86_64 需要补充验收。构建无需 root。依赖和磁盘需求见 [构建说明](docs/build.md)。

```sh
make doctor
make prepare       # 精确版本及 SHA256 见 sources.lock.json
make userspace
make openssh       # OpenSSH/SFTP + OpenSSL + zlib，替代默认 Dropbear 服务
make initramfs
make kernel
BAKA_ETHADDR=02:00:00:00:00:01 make firmware  # 请为每块板设置不同地址
make image
make check
make test
```

产物位于 `out/artifacts/`。`rootfs.ubi` 是 **sys 分区镜像**，不是整盘刷机镜像；`u-boot.bin` 是尚未封装的主线二进制，不能直接写入 boot_package 区。[安装和恢复](docs/install.md) 描述边界与验收要求。

干净重建的用户态采用 musl + BusyBox + Bash + OpenRC + dhcpcd。`make openssh` 安装 OpenSSH/SFTP 并切换默认服务，Dropbear 留作备用。当前在用板还安装了 curl、nano、htop 等扩展，二者的差距逐项列在 [现状和后续工作](docs/roadmap.md)。项目没有从私人 rootfs 打包生成发行版。

首次启动在串口设置本机 root 密码，并可录入 SSH 公钥；没有共享默认密码、预置私钥或 Wi-Fi 凭据。Dropbear 仅接受公钥登录。内核和模块成套构建，禁止靠伪造旧版本串复用模块。

## 维护

- 改依赖：更新 `sources.lock.json`，记录来源和原因，干净构建。
- 改板型：新增 `boards/<board>/`，不要往公共脚本加入宿主绝对路径。
- 改服务：验证无网络启动、获得地址、DHCP 续租和重启；不要用一次性 DHCP 代替客户端常驻。
- 发版本：依照 [发布流程](docs/release.md)，保存源代码、补丁、配置、构建环境和 SHA256。

提交问题请附板型、版本、串口启动日志和复现步骤，先删去密码、公钥以外的密钥、无线凭据及个人网络信息。[贡献说明](CONTRIBUTING.md)

镜像内 `/etc/bakaos/build.json` 保存源码版本、依赖锁定和构建工具信息；`/etc/os-release` 的 BUILD_ID 对应源码摘要，方便报告和追踪重建。

原创构建脚本与文档采用 MIT；Linux、U-Boot、BusyBox 等上游代码及其衍生补丁仍遵守各自许可，见 [第三方来源](THIRD_PARTY.md)。
