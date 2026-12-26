# 中断 / MMIO / 唤醒路径统计埋点（0027）与 NVMe 延迟 trace（0028）

目的：给"设备退出、中断注入、vCPU 无效唤醒"这三条路径补上低开销计数，
先拿基线再决定改哪里。本轮**只加统计，不改执行逻辑**；两处新代码都在
`--stats` / `--trace` 关闭时为零成本或一次原子读。

## 0027：引擎侧（`accel/henge/engine`）

| 行 | 位置 | 含义 |
|---|---|---|
| `mmio region <name>: reads/s writes/s` 下新增 `regs: w0x1000/4=12.3K/s …` | `machine.c:mmio_reg_note`，`dispatch.c:print_stats` | 每个区域最热的寄存器（方向、偏移、宽度）。每区域 12 项定长表，新寄存器替换计数最小项，`hv_phys_read/write` 只在 `stats_interval` 下记 |
| `kicks consumed/s (irq/request/nothing): cpu0 400 (12/87/301) …` | `dispatch.c:run_loop` | 每个 vCPU 消费掉的 `exit_req` 数，以及它最终**带来了什么**：取到了中断 / 处理了 TLBI 等请求 / 两者皆无（kicker 每 2.5 ms 的空转往返）。`m->tick` 只算定时器截止，不做设备工作，不算"有事" |
| `gic: hppi evals XK/s` | `gicv3.c:hv_gicv3_stats_print` | `hv_gicv3_update` 的重算次数（每次对全部 CPU 跑一遍 `hppi_ex`） |
| `gic cpuN: iar A/s (spurious S/s), rise->iar us p50 P p95 Q p99 R, iar->eoi n E/s p99 F us` | `gicv3.c`（扩展原 `HENGE_IAR_LAT` 的 A5） | 中断线 0→1 到客机 IAR 的延迟（本秒内样本的分位数，环形缓冲 256 条），以及处理函数自身长度 IAR→EOIR（按 active 优先级栈深度记时间戳，嵌套 ISR 不串） |

打印格式见 `stats_table.py`（已能解析以上三行，表尾多出 `kick irq/req/none` 与
`gic iar/s p50/p95/p99 eoi_p99` 两列，以及 `MMIO registers` 汇总）。

代价：`HvMmio` +200 B/区域，`HvStats` +256 B；`iar_lat_note` 原来仅在环境变量
打开时调用，现在每次 IAR 调用一次（一次 `clock_gettime`，仅 `stats_interval` 时
写环形缓冲）。

## 0028：QEMU NVMe 侧（`hw/nvme`，叠在 0018/0022 之后）

新 trace 事件（`--trace enable=pci_nvme*` 即可抓到，`windows_bench.py --trace` 已默认）：

- `pci_nvme_sq_latency(sqid, usec)`：SQ doorbell 写入 → `nvme_process_sq` 开跑。
  这是主循环（或 IOThread）被唤醒并拿到 BQL 的等待，也就是 inline-io 实验想省掉的那一段。
- `pci_nvme_io_latency(cqid, opcode, dev_us, post_us)`：命令被取走到完成入队（块层 +
  设备），以及再到 CQE 写进客机内存（多出的一段就是 CQ BH 等主循环的时间）。

时间戳只在对应事件启用时读取（`trace_event_get_state`），`NvmeRequest` 多两个
`uint64_t`，`NvmeSQueue` 多一个；不参与迁移状态。`tests/aurorajit/nvme_trace_table.py`
把 `qemu.err` 汇总成 doorbell→SQ、按 CQ/opcode 的 dev/post 分位数。

## 验证

- 引擎侧 NDK 静态检查：`page8-e7fabfd83e` 通过；原生引擎 `henge-11.1.3-839010eca1`
  （sha256 `f7532ec9…`），APK `2.0.7-AuroraJIT-r0028-Test` 内的 .so 与之一致。
- PC 回归（`build_linux.py post27 27`，qemu-aarch64）：`counter`、`tpidr`、`kicks`、
  `smp-memory` 全部 `correct:true`；`validate`/`boundary` 无输出（与 0026 相同）。
  `stats=1 s` 变体跑 `compute`/`memory` 无崩溃，但基准循环在链内不进 dispatcher，
  `print_stats` 没有触发——新增打印行**待真机 `--stats` 验证**。
- 0028 在 0018→0022 之后的 QEMU 源码上 `patch --dry-run` 干净套用，完整交叉编译通过。

## 待测（真机）

1. `windows_boot.py <serial> … --stats --seconds 240 --interval 10`：
   看固件 / WinPE 阶段的 `regs:` Top N（谁在刷 MMIO）、`kicks consumed` 的
   nothing 占比、`rise->iar` p99。
2. `windows_bench.py … --trace --stats` + 自动汇总：QD1 下 doorbell→SQ 与
   CQ BH 两段等待各多少微秒，对照此前推算的"两次主循环唤醒各 50–150 µs"。

## 中断模式核对：INTx 还是 MSI-X

应用里 Henge 路径的 machine 参数是 `virt,gic-version=3,its=on`（`QemuEngine.kt`），
而此前所有 WinPE 基准夹具写死 `its=off`，`2026-12-24-disk-io/README.md` 里
"Henge 的 Windows 客户机固定使用 INTx"说的是夹具，不是应用——两边可能不是
同一条中断路径。夹具改为 `--its on|off`（默认 on，与应用一致），并在
`--trace` 时统计 `pci_nvme_irq_msix` / `pci_nvme_irq_pin` 条数打印出来，
用数据回答客户机到底走了哪种中断；`--stats` 同时打开 `henge,stats=1`，
`qemu.err` 随结果一起拉回输出目录。
