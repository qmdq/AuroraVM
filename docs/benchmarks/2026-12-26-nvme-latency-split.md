# NVMe 4K QD1 延迟拆分与 ITS/MSI-X 对照（2026-12-26）

MEIZU 21，引擎 `henge-11.1.3-839010eca1`（0026 + 0027 统计 + 0028 trace），WinPE，
2 vCPU / 1 GiB，NVMe 主循环，`bench-extl2.qcow2`（2 GiB，extended_l2），应用内部 F2FS。
每轮 `--cool-to 50` 起步（实际 37–38 °C），WinPE 83–92 s 就绪，diskbench 240 s。

## 1. 中断模式：应用走的是 MSI-X，旧基准走的是 INTx

`--its on`（应用 `QemuEngine.kt` 的 Henge 路径）下 trace 计数
`pci_nvme_irq_msix 135430 / irq_pin 0`：WinPE 的 stornvme 实际用 MSI-X。
此前所有 6–7 MB/s 的基准都是夹具写死的 `its=off`（INTx）。两条路径不是同一个东西。

| 同引擎同盘，不开 trace | 4 KiB 写/读 MiB/s | 4 KiB 读中位 µs | P95 | P99 | 1 MiB 写/读 MiB/s | 启动 s |
|---|---:|---:|---:|---:|---:|---:|
| `its=on`（MSI-X） | 4 / 5 | **592** | 1049 | 1819 | 325 / 296 | 83 |
| `its=off`（INTx） | 5 / 6 | **426** | 870 | 1534 | 209 / 212 | 83 |

MSI-X 的 4 KiB 读中位延迟多 166 µs。夹具使用同步、无缓冲、连续偏移的 4 KiB I/O，
旧 JSON 字段 `rand_read_avg_us` 记录的是读中位数。
bench 阶段引擎计数（中位）：MSI-X 1455 irq/s、1462 wakes/s、2000 MMIO/s；
INTx 1730 irq/s、1768 wakes/s、6000 MMIO/s。中断处理路径需要单独测量。

## 2. 三段交接的实测（`--its on --trace`，13 万样本）

| 段 | 事件 | p50 µs | p95 | p99 |
|---|---|---:|---:|---:|
| doorbell → SQ 处理（主循环唤醒 + BQL） | `pci_nvme_sq_latency` sq2 | **41** | 93 | 223 |
| SQ 取命令 → 完成入队 | `pci_nvme_io_latency` cq2 读/写 dev | 178 / 200 | 516 / 543 | 4009 / 2587 |
| SQ 取命令 → CQE 落客机内存 | 同上 post | 202 / 229 | 574 / 607 | 4063 / 2615 |
| 完成入队 → CQE 落客机内存 | 逐请求计算 post − dev | 27 / 28 | 119 / 78 | 155 / 156 |

原 r0028 把完成事件的纳秒值标成了 `us`。上表按原始日志重新换算，SQ 事件仍以微秒记录。
开全量 `pci_nvme*` trace 时每个 I/O 多写 7–8 行日志，该轮读中位 893 µs。不同轮次、
不同中断模式的分位数无法相减后归因，也无法据此扣除 trace 开销。

## 3. 中断处理测量

可用 `HENGE_COST=1` 拆分 IAR 的 BQL 等待和设备模型服务时间。
若测量中断注入到 IAR 的耗时，0027 的 GIC 分位数在
`engine/devices/gicv3.c`，而当前配置的 ICC 走 QEMU 的 cpreg 表（`henge-cpu.c`
`is_icc_iar1`），`m->gic` 统计没有输出，需要在桥接层补这个戳。

## 4. `kicks consumed` 的读法修正

bench 阶段 cpu0 每秒消费 3900–6300 个 exit_req，其中只有 14–16 个在同一轮 dispatcher
迭代里取到中断。这不是"几千次无效唤醒"：`hv_check_interrupts` 的快速路径和 WFI
返回路径取中断不经过 run_loop 的 kick 消费计数，所以 "nothing" 桶混合了真正的
kicker 空转和"唤醒后在别处取走中断"两种情况。kicker 本身的空转仍是 400/s/CPU，
每次约 2 µs，可忽略；这个分类需要在 0027 里补上快速路径的计数才有意义。

## 5. 对设计文档的修订

`docs/STORAGE_ENGINE_DESIGN.md` 第 3 节的顺序改为：

1. ~~IOThread + poll-max-ns~~：交接①只有 41 µs，收益上限 <10%，降为可选。
2. **先定中断模式**：在真实 Win11 虚拟机上 A/B `its=off`（WinPE 上快 30%），
   确认 Win11 启动、USB、NVMe 都正常后再决定应用默认值。
3. **T9→T10 埋点**：桥接层记设备置线时间，`is_icc_iar1` 处求差，按 its 模式分位数。
4. 若 T9→T10 占 >100 µs：引擎侧让 GIC 线变化直接走 `hv_cpu_wake`，缩短
   `cpu_interrupt → qemu_cpu_kick → 桥接` 这一跳；这是第 3 步数据出来后的源码改动。
5. HPPI 缓存、iovec 池顺延。

原始日志：`build/windows/its-on-20261226-111535/`（trace）、
`its-on-notrace-20261226-112319/`、`its-off-notrace-20261226-112909/`（各含 qemu.err 与 result.json）。
汇总脚本：`tests/aurorajit/nvme_trace_table.py`、`bench_stats_compare.py`、`stats_table.py`。
