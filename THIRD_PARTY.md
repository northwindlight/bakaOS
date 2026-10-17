# 第三方来源与许可边界

顶层 MIT 许可适用于 bakaOS 原创构建逻辑和文档，不替代下列组件自身的许可。补丁属于对应上游代码的修改，应随对应代码的许可分发。实际发行包需收录完整许可文本及满足其源代码提供要求。

| 内容 | 来源入口 | 许可资料 |
| --- | --- | --- |
| Linux 及内核补丁 | sources.lock.json: linux | 上游 COPYING、LICENSES/；仓库内 licenses/Linux-COPYING |
| U-Boot 及补丁 | sources.lock.json: uboot | 上游 Licenses/ 和源文件 SPDX；本仓库 licenses/U-Boot-README |
| OpenSBI 及补丁 | sources.lock.json: opensbi | 上游 COPYING.BSD、ThirdPartyNotices.md；BSD 文本已保留 |
| musl | sources.lock.json: musl | 源码 COPYRIGHT |
| BusyBox | sources.lock.json: busybox | 源码 LICENSE、各文件声明 |
| Bash | sources.lock.json: bash | 源码 COPYING |
| OpenRC | sources.lock.json: openrc | 源码 LICENSE、AUTHORS 和文件声明 |
| libcap | sources.lock.json: libcap | 源码 License、文件头声明 |
| Dropbear | sources.lock.json: dropbear | 源码 LICENSE，及所带库的许可 |
| dhcpcd | sources.lock.json: dhcpcd | 源码 LICENSE 与文件头声明 |
| OpenSSH | sources.lock.json: openssh | 源码 LICENCE 及逐文件声明 |
| OpenSSL | sources.lock.json: openssl | 源码 LICENSE.txt 与逐文件声明 |
| zlib | sources.lock.json: zlib | 源码 README 中的许可文本 |

本地已验证源码包的 SHA256 已固定；来源 URL 是获取入口，是否仍可下载由干净重建验收，不把本地缓存当作上游签名验证。

`tools/` 中 d1uart、固件解析工具、C 网络看护工具和 BusyBox 合并/冒烟工具来自此前 D1 工程的本地维护代码；保留原文件注释。网络看护工具尚未接入默认镜像，需完成配置通用化和源码审查。

全志 boot0、fes1、闭源封包工具及其工具链二进制没有收入仓库。当前未核实其再分发授权，因此不在镜像包中顺手带入。用户自行取得的 SDK 与原厂镜像应按各自条款使用。
