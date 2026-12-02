# 验证记录

## 2026-12-03 一键构建与 FEL 检查

构建宿主为 RPi5，Debian 13.7 / aarch64，RISC-V GCC 14.2.0、Clang 22.1.8。从固定输入重新构建 6.18.44-bakaos 内核、模块、固件与 UBI。Git 输入使用完整提交 ID 及归档摘要，tar 输入使用锁定的 SHA256。

| 项目 | 结果 |
| --- | --- |
| 标准一键构建 | `make BAKA_ETHADDR=02:00:00:00:00:01` 从空构建目录生成用户态、initramfs、内核和模块、OpenSBI、U-Boot、UBIFS/UBI 和 rootfs 归档。示例 MAC 用于离线验证。 |
| 外部固件封包 | `PACK_BOOT=1` 使用 RPi5 上已有外部工具、模板和板级参数。封包器校验三个 TOC1 项，生成 `boot_package.fex`。 |
| 镜像与来源 | `make check` 核对 UBI 几何及 CRC 并逐字节回读 UBIFS。对 `SHA256SUMS` 中的构建产物逐项核验，镜像内来源记录与外部清单的提交和 profile 一致。 |
| 两种设备树 | 检查最终 DTB 的 `opp-hz`。标准档为 408 / 1008 MHz，超频档增加 1152 MHz / 1.1 V，已有节点保持原样。两档整镜像均通过 UBI 回读及 SHA256 核验。 |
| RISC-V 用户态 | QEMU user mode 校验程序版本和 SFTP 功能入口。BusyBox rootfs 和 initramfs 分别核对 193/193 与 195/195 个 applet，各通过 7 项数据处理检查。 |
| 新内核启动 | QEMU virt / C906 以新编的 6.18.44-bakaos 内核和 RAM rootfs 运行首次设置、OpenRC、串口登录、SSH 公钥登录、16,640 字节 SFTP 往返、DHCP 服务停止及重启后重新取得地址，随后正常关机。 |
| FEL | 11 项仓库测试通过，其中 3 项覆盖模拟 NAND 写读、错误输入拒写和 USB 互斥。用新生成的镜像和测试 MTD 参数执行了离线计划。真机 USB FEL、NAND 冷启动和超频负载仍待验证。 |

QEMU 使用虚拟板和 RAM 根。D1 boot0、物理 NAND 和共享时钟的行为须在真机验收。[FEL 恢复与验证](fel.md) · [超频配置](overclock.md)

## 2026-10-17 历史验收

状态：2026-10-17，源码整理和离线构建验收进行中。现役板仅做只读检查，没有部署本仓库产物，没有重启或刷写。

| 项目 | 已完成的检查 | 边界 |
| --- | --- | --- |
| 现役板 | D1 Nezha、riscv64/C906、6.18.44、OpenRC/OpenSSH/dhcpcd 版本、MTD 几何和挂载 | 现役状态不代表新镜像验收 |
| 源码准备 | 三棵 Git 提交在公开上游可查；musl/BusyBox/Bash/libcap/OpenRC 从公开地址重下载摘要一致；Dropbear 镜像摘要一致 | Dropbear 原站 403，已切换其 README 指定镜像 |
| 基础用户态 | 从源码构建 musl、BusyBox、Bash、libcap、OpenRC、Dropbear、dhcpcd | 已修复交叉工具、安装路径和只读文件 strip 问题 |
| 用户态运行 | QEMU 下 Bash 中文、OpenRC 0.63.3、dhcpcd 10.5.2、Dropbear 2026.94 | 不模拟 D1 外设 |
| 完整用户态启动 | 现役版本内核 + QEMU virt/C906 + 新 rootfs：首次设密、BusyBox PID1、串口登录、OpenSSH、NTP、DHCP、网卡 down/up 后恢复地址、关机 | groups/sysctl/net provider/UsePAM 接线问题已修复并重新启动验证；没有 OpenRC 服务错误；D1 NAND 启动另行验收 |
| DHCP 生命周期 | pidfile `/run/dhcpcd/pid` 与原生 `--exit`：stop 成功、重新 start 后获取地址、关机正常退出 | 不以短时测试代替真实长租约续租验收 |
| SSH/SFTP | 首次设置录入临时公钥，宿主通过仅绑定 localhost 的映射端口以 root 公钥登录；SFTP 往返 16413 字节逐字节相同，SHA256 `af2efbd234afb6cb8c1935bf265d388819add9b3ffa04fbcfeb5a0ab7c47a181` | 临时密钥与虚拟机状态未进入发行 rootfs |
| OpenSSH/TLS | 从锁定源码编译 OpenSSL 3.5.7、zlib 1.3.2、OpenSSH 10.3p1；QEMU 版本查询及 SFTP requests 查询通过 | 没有在现役板替换服务 |
| BusyBox rootfs | 193/193 工具清单、QEMU --help、7 项纯数据处理检查 | 不在构建宿主上运行服务、刷写或重启命令 |
| initramfs | 195 项配置构建、归档生成、QEMU 195/195 及 7 项数据处理通过 | NAND 外设启动待真机验收 |
| rootfs 检查 | 程序必需项、RISC-V ELF、musl 解释器、共享库闭包、私密状态 | 不是完整启动验收 |
| 单元检查 | 归档确定性、console 节点、配置替换、模块配置拒绝、MAC、根内软链解析 | 结果需与实际产物核对 |
| CI | GitHub Actions Source checks 已通过（7 个单元检查、源码检查、Shell 语法） | 未将源码 CI 标为完整镜像/硬件验收 |
| 固件头工具 | 厂商 update_uboot 对离线样例的正规化、长度及加和校验 | 样例不用于启动 |
| 固件编译 | OpenSBI 277824 字节；D1 头与输入 DTB 完整匹配；U-Boot S 模式入口 0x42000640、内嵌 DTB、默认 MAC 与配置一致 | 非真机启动验收；固件使用离线测试 MAC |
| boot_package | 厂商 update_uboot/dragonsecboot 输出 1163264 字节，三项名称/边界正确，逐项与输入相同；正规化未改变主线代码或其内嵌 DTB | 厂商工具和模板仅作为外部输入，没有收入公开仓库 |

开发日志留在 `out/`，不加入源码仓库。后续完成内核、OpenSSH、固件及镜像构建后更新本表；硬件验收应单列板型、NAND 型号、冷启动日志、网络续租/重插线和恢复结果。
