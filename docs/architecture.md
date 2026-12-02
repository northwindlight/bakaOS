# 启动链与构建边界

## 四类输入

1. 上游源码：`sources.lock.json`，精确版本、包摘要、Git 快照摘要。
2. 板级配置在 `boards/nezha/`。上游补丁应用到 `out/src/` 的固定源码副本，超频 overlay 在生成最终板卡 DTB 时叠加。
3. 公共运行配置：`rootfs/` 和 `initramfs/init`，不包含现役设备的身份和网络状态。
4. 外部全志输入：合法取得的 spare head 模板、sys_config、封包工具；仅在可选 pack-boot 阶段读取，记录摘要，未收入仓库。

## NAND 启动链

boot0 完成 DRAM 初始化并按 TOC1 项装载 OpenSBI 和 U-Boot。主线 U-Boot 是 S 模式代码，不能让它再调用 DRAM 训练覆盖 boot0 已建立的内存状态。U-Boot 通过内嵌 DT 获得 RAM 和 MTD 描述，读取 `sys` 的 `rootfs` UBIFS 卷，再从普通 `/boot` 目录取内核和 DTB。

| 内容 | 地址或布局 | 来源 |
| --- | --- | --- |
| OpenSBI 加载地址 | 0x40000000 | D1 head 的 run_addr |
| OpenSBI 固件头 | 0x1000 字节 | 补丁内嵌，禁止重复套头 |
| 传给 S 模式的 FDT | 0x41001000 | FW_JUMP_FDT_ADDR |
| U-Boot 包加载地址 | 0x42000000 | spare head 的 run_addr |
| U-Boot 真实入口 | 0x42000640 | head 后紧跟主线代码 |
| 内核 load / entry | 0x40200000 | legacy uImage 头 |
| 内核 DTB 装载地址 | 0x65f00000 | 板级 bootcmd |
| rootfs | ubi0:rootfs | sys MTD 中的 UBI 卷 |

三个 DT 消费方必须区分：OpenSBI 自带 `FW_FDT_PATH`；主线 U-Boot 使用自己的内嵌 DT；Linux 使用 rootfs `/boot/dtb`。boot_package 的 DT 条目不能代替这三个来源。旧 SDK U-Boot/FIT 方案仅属于历史，不应写进当前默认启动命令。

## 格式校验

`pack-boot` 不手写 TOC1：先为主线 U-Boot 拼接 0x640 spare head，再调用 `update_uboot -no_merge` 正规化，检查长度及加和校验，最后调用 `dragonsecboot`。

spare head 的控制字段按现有 SDK `private_uboot.h`：`check_sum@0x0c`、`align_size@0x10`、`length@0x14`、`uboot_length@0x18`、`run_addr@0x2c`。早期资料把 0x10 写成 length，已在此仓库修正。启动文件与固件容器是不同产物，不能互换。

## 用户态与服务

musl 包装器和 UAPI 头仅服务于构建。BusyBox 是静态救援工具集；Bash、OpenRC、网络与 SSH 程序动态链接 musl。构建端检查目标架构、解释器和共享库依赖闭包。rootfs 不携带开发头、静态库、源码目录软链或宿主 RPATH。

BusyBox init 驱动 OpenRC 的 sysinit、boot、default、shutdown 阶段。NAND 挂载前只运行小型 initramfs；没有 UBI/rootfs 就进入救援，不执行自动格式化。首次设置在串口完成，随后通过 getty 登录或用用户提供的 SSH 公钥远程登录。

网络地址由 dhcpcd 维护完整租约生命周期。OpenRC 模块脚本经过兼容补丁，只向 BusyBox modprobe 传支持的参数；板载以太网模块明确在启动时加载，不依赖未安装的 udev。NTP 独立常驻，不在 local.d 里阻塞等待网络。OpenRC 依赖缓存只留在 /run，避免无 RTC 时持久缓存压过服务更新。

## 更新边界

内核、DTB、模块来自同次构建。当前入口会生成独立 `-bakaos` release，不伪装成现役旧版本。向量指令、DSP 预留区和 SPI 提频属于独立实验；没有对应 profile 和硬件验收时不合入基础镜像。
