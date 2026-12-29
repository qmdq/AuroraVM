# NVMe 中断处理分段（r0037）

r0036 的 Q1T1 随机读平均约 420 µs。此前采样中，GIC pending 到 IAR 的中位耗时约
85–113 µs，GIC IAR 确认本身约 6 µs。r0037 继续拆开前一段，避免把全部等待归到 GIC 确认函数。

用同一个采样 ID 关联 GIC pending、GIC 选择 IRQ 并准备置线、HengE 首次观察到 IRQ、
实际 IRQ 异常入口、来宾 IAR 系统寄存器退出、BQL 获取和 IAR 确认。记录首次观察时的
DAIF.I 状态，按照宿主单调时间排序。IRQ 置线到首次观察同时包含调度和翻译块检查延迟，
单独的调度贡献需要宿主调度 trace 才能确定。异常入口到 IAR 退出包含来宾中断入口指令及
其翻译执行时间。出现重复置线、多个异常入口或时序不匹配的 ID 不进入分段统计。

该采样只在启动时开启 `aurora_nvme_irq_*` trace 时启用。它不改变 GIC 优先级、
来宾屏蔽位和异常投递决策。跟踪数据用于定位热点，正式性能对照应关闭 trace。

## M21 WinPE 采样

ITS 开启，NVMe 主循环、writeback、文件缓存非阻塞读开启。两轮从 31.1 和 31.8 °C
起跑。第一轮使用默认宿主调度；第二轮确认 vCPU 0 绑定到 CPU 7、vCPU 1 绑定到 CPU 2。
下表汇总 CQ2 分段，各段分位数分别计算。

| CQ2 阶段 | 默认调度 P50 / P95 µs | 绑定 P50 / P95 µs |
|---|---:|---:|
| GIC pending → 准备置线 | 1.30 / 4.63 | 2.86 / 4.84 |
| 准备置线 → vCPU 首次观察 IRQ | 89.90 / 155.31 | 95.42 / 168.75 |
| 首次观察 IRQ → 异常入口 | 30.36 / 77.81 | 20.05 / 101.09 |
| 异常入口 → IAR 系统寄存器退出 | 20.83 / 32.24 | 16.15 / 29.27 |
| IAR BQL 等待 | 0.31 / 41.09 | 0.21 / 45.47 |
| BQL 获取 → GIC IAR | 1.25 / 2.24 | 0.94 / 1.67 |
| GIC IAR 确认 | 5.05 / 7.40 | 3.80 / 6.51 |

默认调度匹配 481 个 CQ2 事件，其中 470 个有完整分段，466 个在首次观察时 IRQ
被 DAIF.I 屏蔽。绑定对应 449、448、438 个。主要时间发生在 vCPU 首次观察 IRQ 前，
绑定这一轮没有缩短该段。首次观察后到异常入口的等待包含来宾屏蔽；优化不能跳过来宾
的 DAIF.I 语义。原始日志位于 `build/windows/r0037-irq-phases-20261226-220842/` 和
`build/windows/r0037-irq-phases-pin-20261226-221314/`。

## WFI 短轮询（r0038）

`AURORA_WFI_POLL_US` 默认 0，最大 100 µs。vCPU 从 WFI 退出且准备停车时，
可在释放 BQL 后短暂轮询原有 IRQ/FIQ 线。重新获取 BQL 后仍走原有的事件处理，
保留计时器、暂停和实际中断决策。M21 同引擎、同 QCOW2、ITS 开启，0 和 80 µs
各一轮，起跑温度 33.7 和 34.6 °C；均通过 130 个数据块校验。

| 指标 | 0 µs | 80 µs |
|---|---:|---:|
| IRQ 置线 → 首次观察 P50 / P95 µs | 87.14 / 150.21 | 82.45 / 128.91 |
| 随机读 MiB/s | 8.65 | 8.70 |
| 随机读平均 / P99 µs | 450 / 984 | 448 / 817 |
| 随机写 MiB/s | 7.48 | 7.43 |
| QEMU CPU 占单核百分比 | 52.8% | 51.1% |

CPU 占用采样约 33 秒，包含测试和其后的空闲，两轮不能据此下能耗结论。两轮 CQ2
分别有 511 和 516 个完整分段。轮询略缩短了观察延迟，未带来明显吞吐改善，保持关闭。
原始日志位于 `build/windows/r0038-wfi-0-20261226-221857/` 和
`build/windows/r0038-wfi-80-20261226-222053/`。

## 15 MB/s 目标与内部 RAW 筛选

15 MB/s 对应 4 KiB Q1T1 约 3,662 IOPS，每笔约 273 µs。使用同引擎和内部 F2FS
上的 2 GiB 带标记 RAW，保持 writeback、主循环 NVMe 和非阻塞读，关闭 trace 与短轮询。
ITS 开关各一轮，起跑温度 35.8 和 35.4 °C。原始日志目录为 `build/windows/r0038-raw-its-*`。

| MSI-X/ITS 配置 | 随机读 MB/s | 随机读均值 µs | 随机写 MB/s | 随机写均值 µs |
|---|---:|---:|---:|---:|
| ITS 开启 | 10.03 | 407 | 7.92 | 516 |
| ITS 关闭 | 10.71 | 381 | 12.66 | 323 |

上表使用十进制 MB/s，与 15 MB/s 目标直接比较。ITS 关闭的写入结果是单轮筛选，
尚未证明同配置能长期达到该速度。

同盘同引擎的 `HENGE_LEGACY_WFI=1` 单轮从 37.0 °C 起跑，随机读 11.76 MB/s、
347 µs，随机写 10.19 MB/s、401 µs。相对上面的默认 ITS 关闭轮，读稍快、写更慢。
应用继续使用默认 WFI 路径。原始 JSON 位于 `build/windows/r0038-raw-intx-legacy-wfi-20261226-222720/`。

默认 WFI 路径、ITS 关闭的同盘复测中，1 vCPU 为读 9.32 MB/s、写 9.69 MB/s；
2 vCPU 为读 10.22 MB/s、写 9.11 MB/s。结合首次两 vCPU 结果，随机读范围为
10.22–10.71 MB/s，随机写为 9.11–12.66 MB/s。两轮两 vCPU 均校验 130 个块。
复测原始 JSON 位于 `build/windows/r0038-raw-intx-vcpus-*`。

本轮在约 11 MB/s 的读侧阶段结果处收尾。测试仅作用于独立引擎与内部测试盘，
未应用到手机上的正式 VM 或当前系统盘。

```powershell
python tests/aurorajit/windows_bench.py SERIAL --engine DEVICE_ENGINE --shell-workdir DEVICE_SCRATCH --disk r0036-qd1-ext64.qcow2 --diskbench-exe build/quick4k/qd1.exe --bench-seconds 32 --cool-to 50 --read-nowait --trace-event 'aurora_nvme_irq_*' --label r0037-irq-phases
python tests/aurorajit/nvme_irq_table.py PATH_TO_QEMU_ERR
```
