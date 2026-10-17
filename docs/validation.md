# 验证记录

状态：2026-10-17，源码整理和离线构建验收进行中。现役板仅做只读检查，没有部署本仓库产物，没有重启或刷写。

| 项目 | 已完成的检查 | 边界 |
| --- | --- | --- |
| 现役板 | D1 Nezha、riscv64/C906、6.18.44、OpenRC/OpenSSH/dhcpcd 版本、MTD 几何和挂载 | 现役状态不代表新镜像验收 |
| 源码准备 | 三棵 Git 提交在公开上游可查；musl/BusyBox/Bash/libcap/OpenRC 从公开地址重下载摘要一致；Dropbear 镜像摘要一致 | Dropbear 原站 403，已切换其 README 指定镜像 |
| 基础用户态 | 从源码构建 musl、BusyBox、Bash、libcap、OpenRC、Dropbear、dhcpcd | 已修复交叉工具、安装路径和只读文件 strip 问题 |
| 用户态运行 | QEMU 下 Bash 中文、OpenRC 0.63.3、dhcpcd 10.5.2、Dropbear 2026.94 | 不模拟 D1 外设 |
| 完整用户态启动 | 现役版本内核 + QEMU virt/C906 + 新 rootfs：首次设密、BusyBox PID1、串口登录、OpenSSH、NTP、DHCP、网卡 down/up 后恢复地址、关机 | 启停检查发现的服务兼容问题已补入配置，dhcpcd 停止流程补验中；D1 NAND 启动另行验收 |
| OpenSSH/TLS | 从锁定源码编译 OpenSSL 3.5.7、zlib 1.3.2、OpenSSH 10.3p1；QEMU 版本查询及 SFTP requests 查询通过 | 没有在现役板替换服务 |
| BusyBox rootfs | 193/193 工具清单、QEMU --help、7 项纯数据处理检查 | 不在构建宿主上运行服务、刷写或重启命令 |
| initramfs | 195 项配置构建、归档生成、QEMU 195/195 及 7 项数据处理通过 | NAND 外设启动待真机验收 |
| rootfs 检查 | 程序必需项、RISC-V ELF、musl 解释器、共享库闭包、私密状态 | 不是完整启动验收 |
| 单元检查 | 归档确定性、console 节点、配置替换、模块配置拒绝、MAC、根内软链解析 | 结果需与实际产物核对 |
| 固件头工具 | 厂商 update_uboot 对离线样例的正规化、长度及加和校验 | 样例不用于启动 |

开发日志留在 `out/`，不加入源码仓库。后续完成内核、OpenSSH、固件及镜像构建后更新本表；硬件验收应单列板型、NAND 型号、冷启动日志、网络续租/重插线和恢复结果。
