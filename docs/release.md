# 发布流程

1. 在干净 checkout 中运行 `make doctor`，保存 OS、工具链和构建工具版本。
2. 运行 `make BAKA_ETHADDR=02:00:00:00:00:01`，将示例 MAC 替换为板卡专用地址，记录源码版本、构建 profile、日志和产物 SHA256。如需封装启动固件，配置外部封包输入并在同一次构建传入 `PACK_BOOT=1`。
3. 执行仓库检查、rootfs 架构/解释器/私密状态检查、BusyBox 清单及 QEMU 冒烟。检查 UID/GID、权限、模块 release 与启动文件。
4. 在目标板的维护窗口做冷启动、串口、SSH、DHCP 续租、重插线、重启和恢复验收。记录板型、NAND 几何、版本与结果。
5. 为所有分发组件收集实际源代码、构建配方、补丁及其许可证；未确认再分发条件的 boot0/fes1/封包工具不加入 release。
6. 检查包内无 `/home` 私人文件、SSH host key、authorized_keys、密码哈希、Wi-Fi 凭据、租约、机器 ID 或历史备份。
7. 发布版本 tag、源码 zip、镜像 zip、SHA256SUMS、manifest 和验证说明。标明安装目标分区及恢复方法。

GitHub Actions 目前只做轻量源码检查和单元测试。完整镜像构建及硬件验证没有完成前，不自动上传“稳定镜像”。版本状态由验收记录决定。
