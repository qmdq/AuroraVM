# NVMe 小核分工与多队列基线

## 控制器现状

QEMU 11 的现有 0018 补丁提供一个可选的 NVMe IOThread。Admin SQ/CQ 留在主循环，I/O
SQ 的取命令 BH 和 CQ 的完成 BH 跑在同一个独立 AioContext。来宾在 MMIO 写 doorbell 时
更新队列位置并调度 BH；CQ head 通过 pending 值交给所有者更新。PRP/SGL 映射和 DMA
校验继续走 QEMU NVMe 原路径。块层的异步协程在提交 AioContext 中运行，Android file-posix
的线程池从该上下文创建宿主文件 I/O worker。

SQ 本身已经按批次消费，CQ 已经批量回写。INTx 通知取得 BQL，MSI-X 通知最终仍需进入
中断路由和 HengE vCPU 唤醒路径。队列数只限定可协商的最大 I/O 队列对数，实际启用数量
由 Windows 驱动决定。挂起 I/O 深度与来宾创建的 SQ/CQ 数量分别统计。

VirtIO-Blk 的 `iothread-vq-mapping` 给每个 vq 设置一个生产者 AioContext，同一块后端仍只
有单个用于块图维护和块任务的归属。NVMe 还允许多个 SQ 共享 CQ。后续应该按 CQ 分配
AioContext，引用它的 SQ 跟随同一个所有者，I/O CQID 1–2 与 3–4 分别分给两个工作线程。
Admin 队列始终使用 NVMe CQID/SQID 0，图中的 I/O 队列 0–3 只是示意编号。

当前 reset 的 park 标志只有写入点，消费 SQ 的入口没有检查该标志。控制器还共享 CQ pending
计数、MSI-X 状态和 namespace 管理状态。多线程版本需要先建立停止提交、停掉 doorbell、
排空后端、排空完成回调和释放队列的明确顺序，并验证 Flush、Delete SQ/CQ、快照和重置。
本阶段只改变现有队列线程的宿主 affinity，并暴露可测的队列数上限。

## r0043 变更

- 自动大核/辅助核分工启用时，专用 `nvmeio0` 在启动前绑定到辅助组中排序最靠后的一核。
  QEMU 检查该核心仍在 launcher 继承的 affinity 掩码内，失败则保留继承的掩码并写日志。
  IOThread 的文件 I/O worker 从同一线程池继承 affinity。没有写死 CPU 号。
- `NVME_IOTHREAD=1` 启用现有专用线程，`NVME_IO_QUEUES=1|2|4|8` 限制可协商队列对数，
  `NVME_IO_AFFINITY=0` 使用辅助组掩码作为绑核对照。去掉这些调试设置即可回到主循环默认路径。
- 普通 Write、Write Zeroes 和 Zone Append 的 FUA，在数据和独立元数据完成后，先等
  `blk_aio_flush` 完成再发 CQE。失败和中止请求不会再次提交。显式 Flush 路径继续使用块层。
- Windows ARM64 测试程序新增 QD4、QD32。它在带标记的 2 GiB 测试盘上使用无缓冲重叠 I/O
  和 IOCP。QD1 保留同步 I/O 的对照行为。三组均进行随机和顺序测试、Flush 及读回校验。

## 基线和复现

先前 M21 WinPE、2 vCPU、F2FS 和 Extended L2 QCOW2 的 QD1 对照中，主循环写中位数
为 7.80 MiB/s，单 IOThread 写 6.78 MiB/s。这是旧引擎与设置的历史基线。
[原始对照](2026-12-26-random-4k.md)

M21 的新基线使用 r0041 原控制器、WinPE ARM64、4 vCPU、1 GiB、ITS、writeback
和相同的内部 F2FS Extended L2 QCOW2 测试盘。未启用非阻塞读，每种深度各一轮，
每轮校验 130 块。顺序访问深度为 1，随机读写每方向为 8,192 次 4 KiB 请求。

| 随机深度 | 读 MB/s | 写 MB/s | 读 P95 / P99 µs | 写 P95 / P99 µs | 写后 Flush ms |
|---:|---:|---:|---:|---:|---:|
| QD1 | 6.65 | 6.95 | 1183 / 2401 | 865 / 1847 | 94.45 |
| QD4 | 19.80 | 18.71 | 1239 / 1832 | 1312 / 2016 | 94.45 |
| QD32 | 20.16 | 17.82 | 9750 / 11460 | 10023 / 11996 | 125.22 |

QD4 首轮的物理磁盘 `ReOpenFile` 被 WinPE 拒绝，修正为单独打开异步句柄，并再次查验
容量和测试标记。上表只统计通过的运行。原始数据位于 `build/windows/r0041-nvme-baseline-qd*`。

r0043 在手机通过了主循环与独立 IOThread 的 FUA 和 Flush 检查。IOThread 测试还验证
了两个 SQ 共享同一 CQ、队列删除和控制器重置。4 vCPU WinPE 运行期间，从线程状态确认
`nvmeio0` 和测试负载触发的两个文件 worker 的 `Cpus_allowed_list` 均为 `1`，其它
设备的 worker 仍可使用其继承的掩码。

以下单轮 QD4 对照在相同测试盘上执行。两个实验都只有一个 IOThread，启用 CPU 1
绑核，关闭忙轮询。队列列记录向来宾公布的上限。

| 配置 | 读 MB/s / IOPS | 写 MB/s / IOPS | 读 P95 / P99 µs | 写 P95 / P99 µs | 写后 Flush ms |
|---|---:|---:|---:|---:|---:|
| r0041 原控制器 | 19.80 / 4835 | 18.71 / 4567 | 1239 / 1832 | 1312 / 2016 | 94.45 |
| r0043 小核 IOThread，1 对队列 | 16.95 / 4138 | 17.60 / 4298 | 1808 / 3912 | 1357 / 2920 | 109.91 |
| r0043 小核 IOThread，4 对队列 | 21.65 / 5286 | 17.53 / 4279 | 1042 / 2129 | 1336 / 4380 | 147.39 |

该组比较包含引擎版本和队列设置差异。小核 IOThread 仍为可选项。原始数据位于
`build/windows/r0043-nvme-io1-*`，其中包含顺序吞吐、块层计数和约 33 秒的宿主 CPU
采样。CPU 采样窗口包含基准结束后的空闲时间。

小核 IOThread、4 对队列的补测仍使用 4 vCPU 和同一镜像。QD1 和 QD32 两轮的
`pci_nvme_create_sq` 记录均确认 Windows 建立了 SQ/CQ 1–4。该 trace 记录队列创建，
无法证明测试请求均匀使用四个队列。

| 深度 | 读 MB/s / IOPS | 写 MB/s / IOPS | 读 P95 / P99 µs | 写 P95 / P99 µs | 写后 Flush ms |
|---:|---:|---:|---:|---:|---:|
| QD1 | 7.30 / 1783 | 7.27 / 1774 | 876 / 1650 | 716 / 2036 | 152.90 |
| QD32 | 31.11 / 7595 | 27.38 / 6684 | 5981 / 14637 | 8566 / 16296 | 141.26 |

QD32 首次运行的 QMP 管道在启动过程中中断，无有效结果。ADB 重连后复测成功。
以上单轮数据显示 QD32 吞吐上升，P99 变长。QD1 写 20 MB/s 与 QD4 写 50 MB/s
均未达到，2 和 4 IOThread 组合、BQL 分段统计及应用安装时间仍待测。

```powershell
python tests/aurorajit/windows/build_qd1.py build/quick4k/nvme-qd4.exe --llvm-bin 'C:/Program Files/LLVM/bin' --depth 4
python tests/aurorajit/windows/run_qd1_matrix.py SERIAL --engine DEVICE_ENGINE --workdir DEVICE_SCRATCH --disk r0036-qd1-ext64.qcow2 --vcpus 4 --nvme-io-queues 4 --nvme-io-core CORE --exe build/quick4k/nvme-qd4.exe --prefix nvme-qd4-q4 --modes main io
python tests/aurorajit/windows/qd1_report.py build/windows --prefix nvme-qd4-q4
python tests/aurorajit/nvme_cq_inline.py SERIAL DEVICE_ENGINE --fua
```

固定同一磁盘、4 vCPU、缓存模式、实际起跑温度和 IRQ 方案。把 QD1/QD4/QD32 分别
编译并使用不同的日志前缀。用 `--nvme-io-queues 1` 与 `4` 分别做现有一个 IOThread 的对照。
脚本为显式指定的 I/O 核读取 `query-iothreads` 的 TID 和 `/proc/<tid>/status`，绑核未命中
时退出。应用安装和应用启动耗时需要另在完整 Windows 11 客户机上测量。
