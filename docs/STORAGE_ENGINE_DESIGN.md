# 存储数据面重构设计（改进版）

基于 QEMU 11.1.3 + HengE、`hw/nvme`、`block/qcow2`、0018/0022/0028 补丁和
`docs/benchmarks/2026-12-24-disk-io`、`2026-12-26-disk-io-round2` 的实测。
本文是对"Windows → VirtIO/NVMe → 共享内存请求队列 → Native IO Engine →
RAW/QCOW2 → F2FS"这一目标架构的修订：**方向保留，四处改法**。

## 0. 先纠正四个前提（都有实测或源码依据）

| 原图假设 | 事实 | 影响 |
|---|---|---|
| 需要新建一个"Native Storage Engine" | QEMU 本身就是 C 写的原生引擎：NVMe 设备模型、BlockBackend、qcow2、协程线程池全在 `libqemu-system-aarch64.so` 里，已是 NDK 构建 | 另起一个引擎只会复制 qcow2/快照/flush 语义。要做的是**把已有数据面搬出主循环**，不是再写一个 |
| 设备与引擎之间加一层共享内存请求队列 | 客户机的 SQ/CQ 本身就是共享内存环；宿主侧 `qemu_bh_schedule` 已是 MPSC 队列 + `aio_notify`，线程池也有自己的队列 | 再加一层 SPSC 环 = 多一次入队/出队和一次唤醒。QD1 每秒只有 1500 个请求，任何多出来的交接都是纯延迟 |
| 把 SQ 处理搬到 vCPU 线程（doorbell 内联） | 0027 实验已撤回：vCPU 线程持 BQL 时 `blk_aio_*` 会在该线程上创建并切换 ucontext 协程，不是合法协程上下文，第二次冷启动即挂死 | doorbell 只能**通知**，不能在 vCPU 线程上跑块层 |
| QCOW2/RAW 决定 4K QD1 | RAW 与 QCOW2 在 QD1 下中位延迟相同（432 vs 454 µs），extended_l2 对 QD1 无变化 | 镜像格式是二阶问题，只在**高队列深度随机写**和 COW 上有收益 |

真正的延迟构成（WinPE，QD1，总 450 µs）：宿主 F2FS 4K IO 约 140 µs，
其余约 310 µs 是**两次跨线程交接**：doorbell → SQ 处理（主循环唤醒 + BQL）
和完成 → CQE（完成 BH + CQ BH 两次主循环唤醒）。0028 的两个 trace 事件
（`pci_nvme_sq_latency`、`pci_nvme_io_latency`）就是为了把这两段分别量出来。

## 1. 改进后的数据面

```
Windows stornvme（每 CPU 一对 IO 队列；its=on 时 MSI-X，its=off 时 INTx）
   │  SQ doorbell：vCPU 线程 MMIO，仅在这一次写期间持 BQL
   ▼
┌─────────────────────────────── NVMe 设备模型（QEMU 原有）───────────────────────────────┐
│ 控制面（主循环，BQL）                        数据面（IOThread 的 AioContext，无 BQL）     │
│   Admin 队列、Set Features、Create/Delete CQ/SQ、   SQ doorbell → 该队列 AioContext 的 BH  │
│   Reset/Abort/Flush、控制器寄存器                  → nvme_process_sq 解析、PRP→qiov       │
│                                                    → blk_aio_preadv/pwritev（协程）       │
│   交接①只做 aio_notify；IOThread 开 poll 窗口，不睡死 → 唤醒 5–20 µs 而非主循环 50–150 µs   │
└─────────────────────────────────────────────────────────────────────────────────────┘
   │
   ▼  Block Layer（原有）：[raw] 或 [qcow2: L2 cache, extended_l2 子簇, 首写才 COW]
   │
   ▼  线程池（aio=threads，本平台唯一可用）：worker 对 F2FS fd 做 pread/pwrite（cache=none 时 O_DIRECT）
   │
   ▼  Android F2FS / UFS（应用内部存储；不用 /storage/emulated 的 FUSE 路径）
   ▲
   │  完成：worker → 线程池完成 BH（在 IOThread 上）→ 协程恢复 → 完成入队 → cq->bh → CQE 直写客机 RAM
   │  → MSI-X：经引擎桥直写 GIC ITS，不拿 BQL → hv_cpu_wake(目标 vCPU)
   │  交接②不再经过主循环；INTx 路径仍要 BQL，这是 its=on 必须先验证的原因
```

和原图相比，变化只有三件事：**IOThread 真正脱离 BQL**、**doorbell 改为跨线程通知且
IOThread 保持热**、**完成通知直通 GIC**。其余全部复用 QEMU 已有机制。

## 2. 各环节怎么做

### 2.1 提交路径（交接①）

- doorbell 写在 `nvme_process_db`（vCPU 线程、BQL 下）只做 `qemu_bh_schedule(sq->bh)`，
  BH 建在队列所属的 IOThread AioContext 上（0018 已实现 `iothread=` 属性）。
  不内联 `nvme_process_sq`。
- IOThread 配 `poll-max-ns`/`poll-grow`/`poll-shrink`：有 IO 的那几百微秒内保持忙等，
  doorbell 到 SQ 处理只剩一次跨核 notify；空闲超过窗口才睡。窗口上限由
  thermal status 决定（引擎已有 `AThermal_getCurrentThermalStatus`；SEVERE 以上关轮询），
  避免 8 Elite 为此多烧一个核。
- 批量：`nvme_process_sq` 已经一次 BH 消费 SQ 里全部新命令，`nvme_post_cqes` 也已一次
  写完全部 CQE，不需要再加批处理层。

### 2.2 数据路径

- PRP ≤ 2 页的读写（4K/连续小请求全部属于此类）：`nvme_map_prp` 直接把客机物理页
  加进 qiov，块层经 `address_space_map` 拿到宿主指针，**文件 ↔ 客机 RAM 零拷贝**，
  不要再加 bounce buffer。只有 SGL、跨页非对齐、PRP 链超长时才走 bounce，并从
  按 `max_transfer_size` 预分配的池里取。
- 每请求临时对象：`NvmeRequest` 已按队列预分配；剩余高频分配是 `qemu_iovec_init_async`
  的 iovec 数组。做一个 per-queue 的 iovec 池（固定 2–8 项），省掉每次 `g_malloc/free`。
  这是微秒级收益，排在交接①②之后。

### 2.3 完成路径（交接②）

- 完成回调、CQE 写入都在 IOThread 的 AioContext，不再 `aio_bh_schedule_oneshot`
  回主循环。
- 中断：MSI-X 走 GICv3 ITS（LPI）。HengE 权威模式下 GIC 是引擎内设备
  （`hv_gicv3_*`），所以 IOThread 可以直接调引擎的 LPI 注入入口
  （`g->mu` 是短互斥，不是 BQL），再 `hv_cpu_wake` 目标 vCPU。
  INTx 路径必须 `pci_set_irq` → BQL，0018 在 INTx 下测得更慢就是这一步。
  **先决条件：`its=on` 在 WinPE/Win11 下 MSI-X 实际生效**，用 0028 的
  `irq_msix`/`irq_pin` 计数验证（夹具已改为默认 `--its on`）。
- 中断合并：QD1 不合并；高 QD 时由客机 Set Features 决定，设备按协议执行。
  不在设备侧自造定时器去延迟 QD1 的单次完成。
- GIC 侧（引擎）：`hv_gicv3_update_body` 每次线变化对**全部 CPU** 重算 HPPI；
  MSI-X 每队列一个 vector 后线变化更频繁。改为"只重算目标 CPU、缓存 HPPI、
  pending/active 位图 ctz"，这是模块 D 的内容，等 MSI-X 验证通过后做。

### 2.4 镜像格式

- 新建镜像默认 `extended_l2=on`（已做）；64K→128K cluster + extended_l2 在**副本**上
  用 `libqemu-img.so create -o cluster_size=128k,extended_l2=on` 对比 QD32 随机写，
  不碰用户镜像。
- RAW 只在不需要快照/叠加时使用：数据盘导入应用内部 F2FS 并转 RAW 的功能已有
  （`DiskCopyService`），用户当前系统盘仍在 FUSE 路径，先导入再谈格式。
- L2/refcount cache 默认已覆盖 64 GiB 盘，不是瓶颈，不动。

### 2.5 不做的

- io_uring（Android 对应用封禁）、libaio（bionic 无）、在 vCPU 线程上跑协程、
  任何忽略 flush 的模式、新造一层宿主侧请求环。

## 3. 实施顺序与开关（每步可 A/B、可回退）

> r0028 的 WinPE 对照测得 MSI-X 的 4 KiB QD1 读中位延迟比 INTx 高 166 µs。
> 后续 `HENGE_COST` 对照将主要差异缩小到 QEMU 的 IAR 服务时间。
> 0029 已优化 GICv3 的 LPI 待处理表扫描，保留 `HENGE_LPI_BYTE_SCAN=1` 做同版本对照。
> 见 [中断扫描实测](benchmarks/2026-12-26-gic-lpi-scan.md)。真实 Win11 的完整工作负载
> 仍需验证，IOThread 轮询和引擎直注中断按剩余瓶颈评估。
>
> 随后的 [随机 4 KiB 对照](benchmarks/2026-12-26-random-4k.md) 显示，主循环配合
> 0030 非阻塞缓存读时，读 P99 为 723 µs。独立 IOThread 留作实验开关。新建差分盘
> 优先验证 64 KiB + Extended L2。0031 的采样表将后续中断分析聚焦到 GIC pending
> 至 IAR 的 vCPU 和客机路径。

| 步 | 改动 | 开关 | 验证 | 风险 |
|---|---|---|---|---|
| 1 | 真机跑 0028：`windows_bench.py --trace --stats`，`--its on/off` 各一轮 | 无代码 | `nvme_trace_table.py`：doorbell→SQ、提交→完成、完成→CQE 三段；`irq_msix/irq_pin` 计数 | 装包会停当前 VM |
| 1a | QEMU GICv3 LPI 表分块读取（0029） | `HENGE_LPI_BYTE_SCAN=1` 恢复逐字节扫描 | IAR 服务时间、4 KiB QD1、优先级顺序 | RAM 映射与中断选择 |
| 1b | 真实 Win11 虚拟机上 `its=off` 对照（启动、USB、NVMe、桌面交互） | `-M virt,…,its=off`（应用设置项，待加） | 启动与安装盘可见、4K QD1、掉帧 | INTx 下 xHCI/NVMe 共线；Win11 未在该模式实测 |
| 2 | （降为可选）NVMe 挂 IOThread + `poll-max-ns` | `iothread=iothread0,poll-max-ns=…`，`--iothread` 夹具开关 | 同上；看 CPU 温度 | 轮询发热；交接①上限 41 µs |
| 2b | T9→T10 埋点：桥接层记设备置线，`is_icc_iar1` 处求差 | `henge,stats=1` | 两种 its 模式的分位数 | 仅统计 |
| 3 | 若完成→CQE 或 IRQ 占大头且 its=on 生效：引擎桥 —— IOThread 直注 LPI，不经 BQL | `HV_IRQ_DIRECT=1` | `gic rise->iar p99`、`kick consumed nothing` 占比 | ITS/LPI 语义；INTx 自动回退 |
| 4 | GIC HPPI 缓存（只重算目标 CPU） | `HV_GIC_HPPI_CACHE=1` | 多核 IPI/SGI 回归、`validate/kicks/smp-memory` | 跨核同步 |
| 5 | per-queue iovec 池 | `HV_NVME_IOV_POOL=1` | `memcpy`/分配计数 | 生命周期 |
| 6 | 128K+extended_l2、cache=none 对比 | 镜像参数 / 现有设置 | QD32 随机写、4K QD1、崩溃后 `qemu-img check` | F2FS 对 O_DIRECT 的对齐要求 |

步骤 2 不写一行 C；步骤 3–5 是源码级改动，各自独立提交，默认关闭。

## 4. 时间戳口径（对应任务里的 T0–T10）

| 任务定义 | 现有/计划埋点 |
|---|---|
| T0 收到 doorbell / T1 doorbell 处理完 | 0028 `sq->doorbell_ns`（T0）；T1 即 BH 入队，无独立戳 |
| T2 请求解析完 / T3 DMA 映射完 | 计划：`req->submit_ns` 拆成 parse/map 两个戳，仅 trace 时读时钟 |
| T4 QCOW2 映射完 / T5 提交宿主 IO | 0028 `submit_ns` 含 T4+T5；`dev_us` = T5→T7 |
| T6 宿主 IO 完成 / T7 完成回调 | 0028 `complete_ns`（T7）；T6 与 T7 之间是线程池完成 BH 的等待，可从 `dev_us` 与线程池耗时差推 |
| T8 更新 CQ | 0028 `post_us`（T5→T8） |
| T9 发出中断 / T10 vCPU 响应 | 0027 `rise->iar`（T9→T10）；T9 本身计划在引擎桥里加戳 |
| BQL 等待 / 主循环唤醒 | `henge_kick`/`cost[]`（HENGE_COST=1）已有；0027 `kicks consumed` 给唤醒有效性 |

异步阶段重叠，不累加；以 0028 两个事件 + 0027 两行对照。

## 5. 验收口径

研发目标沿用任务文本（QD1 读 0.50→0.30 ms 为第一阶段），但每个数字只在同一引擎、
同一 `--its`、同一温度窗口（`--cool-to`）下比较；4K QD1 看中位与 P99，QD32 看 IOPS，
写放大用 `qemu-img check` 前后的宿主写入量算。达不到的照实记录，不改口径。
