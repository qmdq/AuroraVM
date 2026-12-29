# r0044 NVMe 块 I/O 线程分流

在实验 APK 的 `files/henge-debug.conf` 设置 `NVME_IO_THREADS=2` 或 `4`，重启 HengE Windows 虚拟机即可启用。`NVME_IO_THREADS=1` 选择原有单 IOThread 路径。`NVME_IO_QUEUES` 继续控制向来宾公布的队列对数，来宾驱动决定实际创建数量。对照时可将队列对数固定为 `4`。`NVME_IO_AFFINITY=0` 可取消逐线程绑核。

多线程模式按 `(CQID - 1) % 线程数` 分派读、写、Write Zeroes、FUA 和显式 Flush 的块 I/O。多个 SQ 共享 CQ 时使用同一个 worker。块协程完成后回到提交上下文，再处理 DMA 完成和 CQE。SQ/CQ 管理、请求列表与中断状态由主循环在 BQL 下维护。该版本的并行范围是块 I/O。

M21 真机用临时 raw 镜像通过 2 和 4 worker 的 qtest。测试通过工作线程 TID 验证 CQ 映射，覆盖共享 CQ、并发读取、4 KiB 写入与读回、FUA、显式 Flush、队列删除及控制器重置后重新启用。

```powershell
python tests/aurorajit/nvme_cq_inline.py SERIAL DEVICE_ENGINE --workers 2
python tests/aurorajit/nvme_cq_inline.py SERIAL DEVICE_ENGINE --workers 4
```

## M21 WinPE QD32 对照

同一份 r0044 引擎，4 vCPU、4 对 NVMe I/O 队列、ITS 开启、writeback 和 Extended L2 QCOW2。三张测试盘从同一带标记的 2 GiB 镜像复制。每种配置完成一轮 4 KiB 随机读写，每方向 8,192 个请求，均通过 130 块读回校验。WinPE 的队列创建日志均记录了 SQ/CQ 1–4。

| IOThread | 绑定的 CPU | 起跑温度 °C | 读 MB/s | 写 MB/s | 读 P99 ms | 写 P99 ms |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | `1` | 36.6 | 28.30 | 21.13 | 18.90 | 26.63 |
| 2 | `1,0` | 35.8 | 20.66 | 23.11 | 13.32 | 13.58 |
| 4 | `1,0,1,0` | 35.8 | 25.06 | 27.13 | 17.61 | 13.10 |

4 线程的单轮写吞吐比本次 1 线程高约 28%，读吞吐低约 11%。此组合仅使用两颗小核。首次 2 线程尝试的 QMP 管道在 WinPE 启动中断，复测完成。原始数据在 `build/windows/r0044-nvme-io*-q4-qd32-retry-*`。

## r0045 独立队列线程

在 **QEMU 硬件参数 → 存储 → NVMe I/O 线程数** 选择关闭、1、2 或 4。该项显示在使用 NVMe 系统盘的 HengE Windows 配置中。App 保存的值优先，下次启动虚拟机时应用。

选 1 时，I/O SQ/CQ 和块 I/O 共用 `nvmeio0`。选 2 或 4 时，I/O SQ/CQ 由 `nvmequeue` 处理，块 I/O 继续按 CQ 分派给 `nvmeioN`，共享同一 CQ 的 SQ 使用同一个块 I/O worker。管理队列和 PCI 中断投递由主循环处理。

M21 真机的 qtest 分别核对了 2 和 4 个块 I/O worker 的线程 ID，验证独立队列线程、INTx 拉高与撤销、共享 CQ、FUA、Flush、队列删除及控制器重置。

```powershell
python tests/aurorajit/nvme_cq_inline.py SERIAL DEVICE_ENGINE --workers 2 --queue-thread
python tests/aurorajit/nvme_cq_inline.py SERIAL DEVICE_ENGINE --workers 4 --queue-thread
```

M21 WinPE 使用 4 个块 I/O worker 和 4 对队列启动，完成一轮 4 KiB QD32 随机测试与 130 块读回校验。随机读为 25.62 MB/s，随机写为 22.17 MB/s，写 P99 为 21.17 ms。r0044 的 4 worker 单轮写为 27.13 MB/s，起跑温度与队列线程配置有差异。r0045 原始数据在 `build/windows/r0045-nvme-queue-io4-qd32-20261227-084704`。
