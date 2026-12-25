# 内存管理专项：架构审计、瓶颈与改动（2026-12-26）

对象：Qodroid / AuroraVM 的 HengE 引擎（`accel/henge/engine`）与 QEMU 11.1.3
的集成层；设备 MEIZU 21，Android 16，无 Root，无 KVM。原则同前几轮：先
确认已有什么，再按实测改，不重复实现，不编造数据。

## 1. 现有内存架构（代码对照）

| 方向 | 现状 | 依据 |
|---|---|---|
| Guest RAM 分配 | 默认按需提交。应用只传 `-m N`；`-mem-prealloc` 仅调试开关 `MEM_PREALLOC=1`。QEMU `qemu_anon_ram_alloc` → `qemu_ram_mmap` 用 `MAP_NORESERVE` 先 `PROT_NONE` 预留再改权限，首触才提交；RAM 块 `MADV_DONTFORK` | `QemuEngine.kt:1722`，`HengeDebugConfig.kt`，QEMU `util/oslib-posix.c:208`，`util/mmap-alloc.c:170` |
| 大页 | QEMU 对 RAM 块调 `MADV_HUGEPAGE`，但 bionic 头文件不导出该宏，`QEMU_MADV_HUGEPAGE` 退化为 `-1`，Android 上静默无效 | QEMU `system/physmem.c:2275`，`include/qemu/madvise.h:43`；NDK r27 `sys/mman.h` 无 `MADV_HUGEPAGE` |
| 引擎侧 RAM 注册 | `hv_machine_add_ram(pa,size,host,readonly)` 直接使用 QEMU 的宿主指针，不复制；按 4 KiB 页分配 `code_pages/page_gen/ijc_va/chain_head/whint` 元数据，`calloc` 懒提交 | `core/machine.c:380-420` |
| 引擎大表 | `blocks`（3M 项）、`slots` 及 6 个槽位数组（6M 项）、每 CPU 的 IJC/ucode/stash 表在 `hv_machine_init` 一次 `calloc`，顺序复用，全量刷后从头用 | `core/machine.c:88-120` |
| 访存快路径 | load/store 内联，软件 TLB 4 KiB 页（`HV_TLB_PAGE_BITS=12`），每 CPU 4 张表（EL0/EL1/PAN/...），Windows 内核线性映射有 `HV_FM_WIN` 专用加法路径；页尾、MMIO、TLB miss、原子、代码页写入走慢路径 | `core/cpu.h:28`，`core/mmu.c`，`core/memop.c` |
| 软件 TLB | 每 vCPU 直接映射 `HV_TLB_SIZE` 项，独立 IJC/light 分支缓存与 `jc` 前端缓存，ASID/TTBR stash，ASID/范围/全量 TLBI 延迟丢弃，跨核 TLBI 用 ack 等待 | `core/mmu.c:390-470, 540-700`，`core/machine.c:220-240` |
| 磁盘到 Guest RAM | 零复制：NVMe PRP/SGL 经 `dma_memory_map` 直接生成指向 Guest RAM 的 iovec，raw 后端 `preadv` 直接落入；qcow2 只在 COW/元数据路径复制；NVMe 请求按队列预分配 | QEMU `hw/nvme/ctrl.c:4911`，`hw/nvme/dma.c`，`block/file-posix.c` |
| 引擎侧复制 | `hv_phys_read/write` 只在 MMIO catch-all 路径做 ≤8 B 的 memcpy；设备 DMA 直接写宿主指针 | `core/machine.c:570-640` |
| 显示 | ramfb 的 DisplaySurface 直接引用 Guest RAM，编码器只复制脏区 | QEMU `hw/display/ramfb.c` |
| 分配器 | 引擎稳态无 malloc：翻译用 JIT 竞技场与栈上 Emit，发布用预分配数组；QEMU 侧每命令约一次小 `qemu_iovec` 分配；宿主为 bionic Scudo（线程本地缓存） | `core/translate.c`，QEMU `hw/nvme/ctrl.c:2747` |
| 多核 | 每 vCPU 独立线程与 TLB/IJC/jc；`tr_mu` 仅翻译发布，`big_mu` 仅 CPU 0 设备轮询；实测翻译锁、设备锁等待均为 0/s | `core/dispatch.c`，WinPE 统计 `waits: translation lock 0/s, device lock 0/s` |
| 动态回收 | 懒提交使 RSS 跟随 Guest 触碰；QEMU 自带 `virtio-balloon`，回收走 `ram_block_discard_range`（`MADV_DONTNEED`），应用未启用 | QEMU `hw/virtio/virtio-balloon.c:98` |
| JIT 内存 | 16 MiB 竞技场，memfd 双映射 W^X，发布时 `__clear_cache`；失效块只在整个刷写时回收 | `host/jit_region_linux.c`，`core/dispatch.c:hv_flush_blocks` |

## 2. 实测瓶颈（依据见 2026-12-26-sysreg-mmio-gic-baseline.md）

1. **宿主侧没有大页**：Guest RAM 全部由 4 KiB/16 KiB 宿主页支撑。WinPE 的
   PE 加载阶段页表遍历 2.1M/s、`ldp/stp` 跨页尾慢访问 389K/s，宿主 DTLB
   覆盖范围只有十几 MiB，多 GB 工作集下每次随机访存都可能多一次宿主页表
   遍历。这是本轮唯一确认"应开而未开"的机制。
2. **软件 TLB 4 KiB 页与宿主 16 KiB 页不匹配**：同一宿主页要占 4 个软件
   TLB 项，PE 加载阶段 refill 遍历 2.1M/s。改 16 KiB 软件页需要验证
   来宾 4 个连续 PTE 的物理连续性，属于研究项，不在本轮改。
3. **页尾慢路径**：`ldp/stp` 跨 4 KiB 软件页尾走 helper（389K/s，约 0.4%
   的 pair 访存），可改为两半各自内联检查。
4. `memory` 夹具：64 KiB 工作集下 guest 5.9 ns/轮，原生 1.6 ns/轮（3.7×），
   其中内联访存约 11 条宿主指令；这是快路径本身的成本，不是慢路径。
5. 缺页：懒提交下首触每个宿主页一次 minor fault；大页会把每次提交从
   4 KiB/16 KiB 提到 2 MiB/32 MiB，fault 次数同比下降，但首触提交粒度
   变粗（见风险）。

## 3. 本轮改动（0026，test 分支）

- `hv_machine_add_ram` 对 ≥2 MiB 的可写 RAM 区域调用弱符号
  `hv_ram_thp_hint`；`plat_linux.c` 用数值 14（`MADV_HUGEPAGE`）madvise，
  `EINVAL` 忽略，`HV_NO_THP=1` 关闭用于 A/B。只读窗口（pflash）与小区域跳过。
- `print_stats` 新增 `host mem: rss MB, anon huge MB, faults/s minor/major`，
  每个统计间隔读一次 `/proc/self/smaps_rollup` 与 `/proc/self/stat`。
- bench：`HV_BENCH_DATA_KB` 调数据区大小；新增 `chase` 模式（随机置换
   数组上的指针追逐，放大宿主 TLB 压力）；输出附带 host_mem。
- PC 回归（qemu-user，256 MiB 数据区）：validate/kicks/SMP/memory/chase
  全部通过；`/proc/self/stat` 解析用原生小程序验证（64 MiB 触碰 →
  minflt 16490）。

## 4. 真机结果（MEIZU 21，2026-12-26）

- 内核页大小 4096，`/sys/kernel/mm/transparent_hugepage/enabled` 为
  `[never]`：这台机器的透明大页在内核层关闭，非特权进程改不了，
  `MADV_HUGEPAGE` 不起作用。因此 0026 的大页提示在目标机上**没有收益可测**，
  它只对 THP 为 `madvise`/`always` 的设备有效（提示保留，默认开，
  `HV_NO_THP=1` 可关，内核拒绝时静默回退）。
- `chase`（512 MiB 随机置换，`memory_ab.py`，各 5 次中位数）：第一轮
  guest 666 ns/步、原生 575；第二轮 guest 311、原生 214。两轮相差 2 倍，
  来自未绑核时线程在大/小核间迁移和频率漂移，不是 THP（两轮的 THP 状态
  完全相同）。脚本已改为 `taskset 80` 固定在 CPU 7（与 v7 基准一致），
  之后的数字才有可比性。
- `memory`（512 MiB 顺序）：4.8 / 1.4 与 8.8 / 2.6 ns/轮，同样只反映波动。
- 随机链上原生就需 ~214–575 ns/步，guest 只多 ~90–100 ns：大工作集随机访存
  的成本主要在宿主 TLB miss 与 DRAM 延迟，软件 TLB 的查表本身不是瓶颈；
  而这正是大页能改善、但本机用不上的部分。
- 0026 在这台机器上的实际价值是可观测性：`host mem` 行与运行参数记录
  （`PerfLogRecorder`）给出 RSS、AnonHugePages、minor/major fault 曲线，
  后续内存优化有了直接依据。

## 5. 风险与回退

- 大页让"按需提交"变粗：16 KiB 页内核上 THP 为 32 MiB，首触一个字节可能
  提交 32 MiB；对稀疏触碰的 Guest 会抬高 RSS。`HV_NO_THP=1` 立即回退，
  代码路径无其它副作用；`host mem` 的 anon huge 与 rss 可直接观察代价。
- 内核 THP 为 `never` 时 madvise 返回 EINVAL，行为与改动前一致。
- 引擎不用 mprotect 做代码页保护，大页不会引入保护粒度问题。

## 6. 不做或后置的项

- jemalloc/mimalloc：引擎稳态无 malloc，QEMU 侧每 IO 一次小分配，Scudo
  已线程本地缓存；没有测量支持替换，不做。
- VirtIO Balloon：QEMU 侧就绪，Windows ARM64 来宾驱动是否可用未验证，
  不默认启用。
- 软件 TLB 16 KiB 页、pair 访存拆半内联：收益可测但改动在翻译器核心，
  下一轮用 `pair-boundary` 夹具和 PE 加载场景单独评估。
