# 现状与后续工作

目标是持续维护一套针对 C906 的小系统。先将可重建基线跑通，再补齐现役板的扩展，最后做公开发行验收。

## 当前板与源码构建基线

| 部分 | 现役板（2026-10-17 只读实测） | 本仓库的基础构建 |
| --- | --- | --- |
| 内核 | 6.18.44-00009-g03eb9d3c300b | 同源码基线，独立 -bakaos release |
| initramfs | 带历史首建逻辑 | 只挂载、失败进入救援 |
| rootfs | musl / Bash / OpenRC | 从源码重建 |
| BusyBox | 主线 1.38.0，193/195 工具 | 保留配置及清单断言 |
| SSH | OpenSSH 10.3p1，保留 Dropbear | 独立 OpenSSH/SFTP 构建步骤，保留备用 Dropbear |
| DHCP | dhcpcd 10.5.2 常驻 | 同版本 |
| 发现和无线 | mdnsd、USB/netlink 看护、iw | 源码工具已收拢，尚未加入基础镜像 |
| 扩展工具 | curl/wget/nano/htop/fastfetch/iperf3 等 | 待补齐配方与逐项验收 |
| CPU 时钟 | 1008 MHz 基线，1152 MHz 有运行时短测 | `stock` 上限为 1008 MHz，`overclock-1152` 待真机验收 |
| 向量 | xtheadvector DT + mitigations=off | 基础 profile 不启用，待独立 profile |
| boot0 / 封包 | 依赖全志组件和现有 boot_package | 再分发来源及许可待核实 |

不把“现役板能启动”当作“新仓库产物已刷机验证”。也不将 SPI 时钟实验补丁默认应用：它在旧记录中存在启动失败组合，单独留存为 `.disabled` 文件。

## 工作清单

- [ ] 干净源码完整构建及 QEMU 用户态验证（进展见 validation）。
- [x] 固定 U-Boot 外层加载头和 boot_package 的封包配方，使用外部工具与模板。
- [ ] 核实可公开再分发的 boot0/fes1 及封包组件来源。
- [ ] 验收 USB FEL 更新 `sys` 和独立救援 Linux 恢复流程。
- [ ] 验收 `overclock-1152` 冷启动、外部测温和长时间负载。
- [x] OpenSSH + OpenSSL + zlib 的构建入口；完整构建验收见 validation。
- [ ] nano/ncurses、网络工具及性能工具配方，逐包记录许可证和动态依赖。
- [ ] 无线配置改为用户自配；检查现有看护工具中的单板假设及旧 DHCP 调用。
- [ ] XTheadVector profile：工具链固定、真实指令验证、真机功能测试。
- [ ] 串口驱动下完成全新 rootfs 的冷启动、续租、重启及恢复测试。
- [ ] 第二台干净宿主重建、差异归因及 CI 缓存策略。
- [ ] 首个带源代码与校验和的公开发行版。

## 已接受的约束

动态链接 musl，优先控制 256 MiB NAND 占用；保留 Bash 作为系统 shell；使用 OpenRC；不引入通用包管理器重做发行版。BSP 源码可作为硬件参照。未实测的千兆吞吐或向量收益不写作系统保证。
