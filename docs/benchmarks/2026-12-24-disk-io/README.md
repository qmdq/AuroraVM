# 2026-12-24 磁盘 IO 与内存链路实测

MEIZU 21 / Android 16 / F2FS + FBE + LZ4（app 内部存储）/ 免 Root。
Windows 11 ARM64 已安装在 files/win11（1.2 GiB qcow2 叠加盘，
backing 为 17 GiB 只读基础盘，NVMe + cache=writeback + aio=threads，无 IOThread）。
所有数字为实测，未锁频、未关温控。

## 实际数据链路（已验证）

Windows Guest (NVMe queue) -> QEMU NVMe 设备（主事件循环处理完成中断，
无独立 IOThread）-> QCOW2 叠加盘（64 KiB cluster，COW：4K 写 -> 读基础盘 64K
+ 写叠加盘 64K + 元数据）-> backing 只读基础盘 17 GiB -> cache=writeback
（宿主 Page Cache）-> aio=threads（线程池，非 native AIO）-> POSIX pread/pwrite
-> F2FS(FBE+inlinecrypt) -> UFS。

没有 SAF/FUSE 中间层；磁盘在 app 内部存储，QEMU 用 POSIX FD 直接访问。
Java 与 Native 之间无磁盘数据复制（QEMU 是独立进程，非 JNI）。

## 宿主侧基准（app UID，F2FS，app 内部存储，1 GiB 文件）

| 模式 | 吞吐 | 平均延迟 | P95 | P99 |
|---|---:|---:|---:|---:|
| 顺序读 1M（缓存热） | 1063-1455 MB/s | 0.15-0.34 ms | - | 24-31 ms |
| 顺序写 1M | 790-1432 MB/s | 0.54-0.55 ms | 0.8-6.2 ms | 6.5-9.2 ms |
| 顺序读 1M O_DIRECT | 1172-1220 MB/s | 0.71-0.75 ms | 1.4-1.7 ms | 2.5-2.7 ms |
| 顺序写 1M O_DIRECT | 822-1047 MB/s | 0.77-0.92 ms | 1.0-2.2 ms | 6.5-9.1 ms |
| 4K 随机读 QD1 | 25-32 MB/s (6.2-8K IOPS) | 0.14-0.18 ms | 0.25-0.32 ms | 0.39-0.89 ms |
| 4K 随机读 QD1 O_DIRECT | 25 MB/s (6.25K IOPS) | 0.136 ms | 0.253 ms | 0.393 ms |
| 4K 随机写 QD1 O_DIRECT | 31 MB/s (7.8K IOPS) | 0.121 ms | 0.201 ms | 0.334 ms |
| 4K 随机读 QD32 O_DIRECT | 245 MB/s (61K IOPS) | 0.462 ms | 0.949 ms | 1.24 ms |
| 4K 随机写 QD32 O_DIRECT | <3.4 MB/s（300 秒未完成，手动终止） | - | - | - |

要点：UFS 本身顺序约 1.2 GB/s、4K 随机读 QD1 约 7K IOPS。
4K 随机写 QD32 O_DIRECT 严重劣化（疑似 F2FS GC + FBE 写放大）。

## 客户机侧基准（WinPE -> NVMe -> QCOW2 -> F2FS，diskbench.exe 直写物理盘）

| 模式 | 吞吐 | 平均延迟 | P95 | P99 |
|---|---:|---:|---:|---:|
| 顺序写 1 GiB | 304 MB/s | - | - | - |
| 顺序读 1 GiB | 453 MB/s | - | - | - |
| 4K 随机写 256 MiB | 5 MB/s（约 1300 IOPS） | - | - | - |
| 4K 随机读 256 MiB | 6 MB/s（约 1500 IOPS） | 0.509 ms | 0.971 ms | 1.864 ms |

## 瓶颈排名（实测依据）

1. QCOW2 叠加盘 COW 写放大：每个 4K 客户写 -> 读基础盘 64K + 写叠加盘 64K
   + L2/refcount 元数据；实测客户机 4K 随机写只有 5 MB/s（宿主同路径 O_DIRECT
   7.8K IOPS，差约 5-10 倍）。Windows 安装停在 5%、文件复制慢与此直接对应。
2. NVMe 完成中断在主事件循环（无 IOThread）：与 2 个 vCPU 共用 BQL，
   IO 完成与 vCPU 执行串行化；app 的 iothread 选项仅支持 virtio，当前 NVMe
   无独立线程。
3. 客户机 4K 随机读延迟 0.5 ms（宿主 0.14 ms）：QCOW2 元数据查找 + NVMe 模拟
   + F2FS 路径叠加；影响应用启动/注册表/小文件随机读。
4. 宿主 4K 随机写 QD32 O_DIRECT 劣化：F2FS GC + FBE 写放大，但 app 用
   buffered writeback 实际不受影响（QEMU cache=writeback 走 Page Cache）。
5. Henge 内存路径：单次访存约 10 条宿主指令，页尾精确 guard 优化（Page8）
   已合入；相比磁盘链路 5-10 倍差距，CPU 内存不是当前第一瓶颈。

## 已排除的怀疑

- 磁盘访问路径没有 SAF/FUSE（app 内部存储 POSIX FD）。
- Java 与 Native 之间没有磁盘数据复制（QEMU 独立进程）。
- QCOW2 L2 缓存默认 32 MB 覆盖 64 GiB 虚拟盘（L2 元数据仅约 8 MB），
  缓存大小不是瓶颈。
- Guest/Host 双重 Page Cache 存在（writeback + F2FS），但这是 writeback
  语义的正确性要求，不是可删除的重复。

## 工具与复现

- tests/aurorajit/diskbench.c + disk_bench.py：宿主 app UID F2FS 基准。
- guest/diskbench_win.c + tools/mkfat16.py + windows_bench.py：
  WinPE 内 NVMe 直写物理盘基准（JSON 写回测试盘 0 号扇区，qemu-img dd 读回）。
- QMP query-blockstats：运行中 VM 的读写字节数/操作数/总耗时。

## 本轮未做（下轮候选，按收益排序）

1. 把 Windows 数据盘改为独立 RAW（或合并叠加盘为独立 qcow2，去掉 backing
   COW）—— 预期 4K 随机写提升 5 倍以上；需先在副本上验证。
2. virtio-blk + IOThread（需确认 Windows 客机 virtio 驱动）对比 NVMe 主循环。
3. aio=native + cache=none 在 F2FS 上的 A/B（当前 threads+writeback）。
4. Henge Fastmem/多级 TLB（内存链路本轮未动，等磁盘链路收敛后按同一方法论测）。

## 2026-12-24 晚：NVMe IOThread 补丁实测（新增）

给 QEMU 11.1.3 的 NVMe 设备模型加了可选 `iothread=` 属性
（`build-tools/aurorajit/0018-aurora-nvme-iothread.patch`）：
块设备后端挂到 IOThread 的 AioContext，IO 队列的 SQ 处理、块完成和 CQE
投递离开主事件循环；管理队列和设备状态仍留在主循环。实现要点：

- IO 队列 BH 建在 IOThread 上，管理队列 BH 留在主循环；块完成跨上下文时
  回跳到队列所属上下文（`nvme_enqueue_completion_bh`）。
- CQ head doorbell 延迟到 IOThread 处理，避免与 CQE 投递竞争。
- reset/exit/migration 前 drain + quiesce IOThread，再释放队列。
- IOThread 上的 BH **不能**带 `mem_reentrancy_guard`：否则 BH 运行期间
  vCPU 的 NVMe doorbell 写会被 QEMU 重入保护丢弃
  （`Blocked re-entrant IO on MemoryRegion: nvme`），表现为客户机 IO 超时。

实测（MEIZU 21，WinPE，2 vCPU/1024 MiB，NVMe + 2 GiB qcow2 测试盘，
同一 diskbench.exe，`tests/aurorajit/windows_bench.py`）：

| 配置 | 顺序写 | 顺序读 | 4K 随机写 | 4K 随机读 | 随机读 avg/P95/P99 |
|---|---:|---:|---:|---:|---|
| 主循环（对照，同引擎 8a85a662e3） | 566 MB/s | 525 MB/s | 6 MB/s | 7 MB/s | 446/809/1426 µs |
| NVMe + IOThread（同引擎） | 208 MB/s | 597 MB/s | 4 MB/s | 4 MB/s | 923/1314/1774 µs |

顺序读写两次运行波动可达 ±50%（温控/Page Cache），4K 随机相对稳定。
结论：**Henge 的 Windows 客户机固定使用 INTx**（`-M virt,its=off`，
引擎验证过的中断路径），IOThread 发中断仍要拿 BQL，4K 随机没有收益，
延迟反而变差；补丁保留（MSI-X 客户机可用），但应用默认不给 NVMe
挂 iothread。NVMe 4K 的主要瓶颈仍是 QCOW2 overlay 的 COW 放大。
