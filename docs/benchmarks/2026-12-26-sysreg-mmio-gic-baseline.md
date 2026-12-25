# 系统寄存器 / MMIO / GIC / 虚拟时钟：基线与瓶颈排名

## 测量条件

- MEIZU 21（Snapdragon 8 Elite，Android 16），引擎 `4f1bb629`（= stable 的
  0020–0022，不含 0023/0024），`windows_boot.py --stats`，AAVMF 固件从 USB
  启动 WinPE，`henge,stats=1` 每秒一个统计块，共 45 块。
- 解析脚本 `tests/aurorajit/stats_table.py`：每块一行，列出慢访问成因、
  系统寄存器速率、间接分支 miss、kick、中断投递和页表遍历。

## 分阶段画像（每秒速率）

| 阶段 | blocks | guest insns | MMIO | 系统寄存器 | BR/BLR miss | IJC 填充 | 页表遍历 | 中断 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 固件 1 s | 210K | 1.1M | 68K | 2.8M | 175K | 0 | 84K | - |
| 固件 8–14 s | 300–710K | 3–7M | 60–177K | 0.3–2.5M | ≈blocks | 0 | 50–134K | 100 |
| 等待 15–37 s | 90–200K | 0.2–0.5M | 1K | 0.1–0.2M | 8K | 0 | 90–200K | 100 |
| winload 40 s | 50K | 0.2M | 0 | **13.1M** | 0 | 86K | 148K | 64 |
| PE 加载 41–44 s | 40–130K | 0.2–0.5M | 0 | 0.05–1.4M | 1K | 43–169K | 0.8–2.1M | 313–373 |

## 瓶颈排名

1. **固件阶段 MMIO 退出**：60–177K/s，每次进 QEMU 设备模型（设备锁 +
   地址空间分发 + 返回）。现有统计只有一个总数，哪个设备在刷不知道；
   0025 增加了按区域计数（引擎内 GIC 与 QEMU catch-all 分开）。
2. **CNTVCTSS 忙等**：平均 285K/s、峰值 2.8M/s 的 helper 读。EDK2 的
   `Stall`/`MicroSecondDelay` 用计数器忙等，时长由时间决定，内联只会让空转
   变便宜，不会缩短启动；0023 已经证明内联一旦丢掉 epoch 就会断掉定时器。
3. **`TLBI VMALLE1IS` 突发**：winload 阶段单秒 1299 万次。引擎已是快路径
   （约 77 ns/次，`cache drops full 4823/s`，`kernel VA 1.5M/s`），那一秒
   基本被它吃满；再快需要改 TLB 项的失效表示，不是本輪范围。
4. **固件阶段间接分支 100% miss**：`cache miss 88–100%`，`ijc fills 0`。
   `ijc_resolve` 对 EL1 低半区目标按 `va[55] != kernel` 判为 "odd"，
   而 EDK2 跑在低半区恒等映射，IJC 对固件整体关闭。但这一阶段 13K 个块
   多数是冷代码，`va[55]` 还是引擎区分内核/用户 TLB 项的基础
   （`kernel_entry`、salt、kttbr 世代），改它风险高、收益有限，暂不动。
5. **PE 加载阶段**：页表遍历 2M/s（流式访问新页，walk cache 帮不上），
   `ldp/stp` 跨页尾慢访问 389K/s，"other" 慢访问 479K/s。
6. **中断与 kick**：中断投递 100–373/s，`kick all` 380–1573/s，`wakes`
   64–832/s。约 400/s 的 kick 是 kicker 线程让 cpu0 定期轮询设备的固定
   节拍，按每次 2 µs 估算约占 0.1% CPU；设备锁等待 0/s。

## 已有机制（不重复开发）

- `translate_sysreg_inline`：TPIDR_EL0 / TPIDRRO_EL0 / TPIDR_EL1 / ELR_EL1 /
  SPSR_EL1 直接内联为 CPU 结构体字段读写。`tpidr` bench：N 次循环
  `mrs → +1 → msr`，MRS/MSR helper 均为 0。
- GICv3 的 distributor / redistributor / ITS 是引擎内设备模型
  （`engine/devices/gicv3.c`，`self_locked`），CPU 接口走 `henge-icc-ops`，
  不经 QEMU。
- TLBI 快路径：ASID / 范围 / VMALL 的延迟丢弃，`TLBIs left to other CPUs`
  只在确有缓存目标时才跨核。
- CNTVCT 由 helper 回答（纪元后、带 `timer_scale`），Android 的 commpage
  shim 全零，`type == 0`。
- 每 vCPU 的 `jc` 前端缓存、IJC、light 分支缓存，stop-the-world 全量刷。
- MMIO 查找是对 `nmmio` 个区域的线性扫描，区域只有个位数，单次几条比较，
  不是瓶颈；成本在设备模型本身。

## 本轮改动

- `0025-aurorajit-mmio-region-stats.patch`：`HvMmio` 增加
  `reads/writes/reads_prev/writes_prev`，`hv_phys_read/write` 仅在 stats 模式
  计数，`print_stats` 按区域打印 `mmio region <name>: reads/s writes/s`，
  引擎内设备标注 `(engine)`。原生引擎 `d62ffc09` 已编好（test 分支）。
- `bench.c` 新增 `tpidr` 模式；`stats_table.py` 把 stats 日志汇总成表。
- 0024 晋级 stable：引擎 `aee608a3`，真机 WinPE 63.3 s 就绪。

## 下一步

1. 用 `d62ffc09` 跑一次 WinPE `--stats`，看 `mmio region` 分布。若是 UART
   状态寄存器轮询或 pflash 窗口走 catch-all，可分别用只读影子寄存器 /
   窗口镜像把这类访问留在引擎内；若集中在 PCIe/USB，则属于设备模型本身。
2. 虚拟时钟：CNTVCT 内联必须在线路里减运行期 `timer_epoch + cntvoff` 并
   应用 `timer_scale`，再过加强后的 `counter` 用例；收益是空转变便宜，
   不缩短启动，优先级低于 MMIO。
3. EL1 低半区 IJC 需要单独立项：先补低半区 EL1 客户机的差分测试，再动
   `kernel_entry` 分类。
