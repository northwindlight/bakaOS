# 哪吒 D1 CPU 超频

`overclock-1152` 为 Allwinner D1-H Nezha 设备树增加 1152 MHz 工作点，沿用板上固定的 1.1 V CPU 电源和已有的 cpufreq 驱动。408 和 1008 MHz 工作点仍可用。标准构建的最高工作点为 1008 MHz。

```sh
make BAKA_PROFILE=overclock-1152 BAKA_ETHADDR=02:00:00:00:00:01
```

示例 MAC 用于离线构建测试，部署时请为目标板指定唯一的本地管理 MAC。建议在独立检出的仓库中构建超频镜像。也可以在切换配置前移走完整的 `out/` 目录，以保留标准构建，便于按[安装和恢复](install.md)还原。需要长期使用超频配置时，应先在目标板验证冷启动和长时间负载，并外部测温。该板的主线设备树没有可供内核读取的 CPU 热区。

## 已有实测和本次验证

2026-11-10 在一块哪吒板上，用运行时内核模块通过 Linux 时钟框架切换到 1152 MHz。时钟树显示 CPU 仍使用 PLL_CPUX，RISC-V AXI 为 576 MHz。三次 24 MiB SHA-256 测试的平均用户态耗时约 1.80 秒，1008 MHz 时约 2.04 秒。历史测试还发现，1200 MHz 会切换到共享外设 PLL 并改变其分频，因此配置上限选在 1152 MHz。

当前配置使用设备树 overlay。离线已核对合并后的 DTB 保留原有工作点，且只增加 1152 MHz、1.1 V 这一项。该 DTB 的实机启动、cpufreq 切换和长时间稳定性有待验收。

## 板上检查

启动后可查看内核公布的频率和当前限制。输出以 kHz 为单位。超频配置的可用频率列表应包含 `1152000`。默认 `performance` governor 会请求当前策略允许的最高频率，因此启用该配置后，正常启动会请求 1152 MHz。

```sh
policy=/sys/devices/system/cpu/cpufreq/policy0
cat "$policy/scaling_available_frequencies"
cat "$policy/scaling_max_freq" "$policy/scaling_cur_freq"
```

如需临时恢复至标准频率上限，以 root 身份执行 `echo 1008000 > "$policy/scaling_max_freq"`。完整回退使用标准构建。
