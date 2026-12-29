# 4 KiB Q1T1 NVMe 完成队列对照（r0036）

目标为约 20 MB/s 的 4 KiB Q1T1 随机读和随机写，分别约 4,883 IOPS，
即每笔约 205 µs。r0031 在 M21 WinPE 的 F2FS 热缓存对照中达到
随机读 8.67 MiB/s、平均 450 µs，随机写 7.60 MiB/s。

## 改动

新增默认关闭的 NVMe 设备属性 `aurora-cq-inline=on`。成功的 4 KiB 或更小
的普通读写完成后，如果 CQ 为空、没有启用 DBBUF、当前在主 AioContext 且持有 BQL，
直接调用原有受防重入保护的 CQ 回调。CQE DMA、队列更新和中断仍由该回调执行。
其余请求继续调度 CQ BH，包括 Flush、IOThread、多条待发 CQE、带元数据或分区命名空间的读写。

早期同机型 trace 中，读入队到 CQE 写入的分段 P50 为 27 µs。r0036 省去的是该次
调度等待的一部分。来宾读到 IAR 之前的等待仍需单独测量。

## 已验证

- r0036 Android ARM64 完整交叉编译通过，引擎 SHA-256 为
  `4f8bde4196add579d06536bdc5fd0c5d0e4a81f179f060ad836e2ee1dc7a3032`。
- M21 独立 QTest 两组均通过。验证 4 KiB 写入、Flush、4 KiB 读回、8 KiB 读回、
  同时提交两条读和 CQ 回绕。trace 确认开关关闭时没有内联，打开时单条 4 KiB
  读写走内联路径，Flush 和 8 KiB 读走常规路径。
- GIC byte scan 与 RAM scan 回归均返回 `[8257, 65535, 8192]`。

QTest 的来宾 CPU 暂停，结果用于检查队列和数据正确性。

## WinPE Q1T1 真机对照

M21，WinPE ARM64，2 vCPU / 1 GiB，F2FS，64 KiB Extended L2 QCOW2，
主循环 NVMe、writeback、两组均启用非阻塞读。ITS 开启，关闭 QEMU I/O trace。
每组交替跑三次，实际起跑温度 37.0–45.1 °C，每轮校验 130 个数据块。
以下为三轮中位数及最小到最大范围。

| 指标 | CQ BH | CQ 内联 |
|---|---:|---:|
| 随机读 MiB/s | 9.23 [7.79–9.74] | 9.13 [8.12–9.30] |
| 随机读平均 µs | 422 [400–500] | 427 [419–480] |
| 随机读 P95 µs | 719 [543–785] | 543 [534–638] |
| 随机读 P99 µs | 904 [668–1421] | 684 [645–914] |
| 随机写 MiB/s | 6.84 [6.53–7.34] | 7.29 [5.86–8.11] |
| 随机写后 Flush ms | 98.0 [43.4–136.3] | 97.4 [95.5–106.7] |

CQ 内联的读 P99 中位数降低约 24%，平均读延迟和吞吐持平。写吞吐中位数上升
约 7%，两组范围重叠。未达到约 20 MB/s 的目标，属性继续默认关闭。
原始 JSON 和截图保存在 `build/windows/r0036-cq-its-50c-*`。

### ITS 关闭筛选

保持同一引擎与测试盘，切换 `its=off`，每组各一轮。实际起跑温度 35.8 和 36.6 °C，
各校验 130 个数据块。关闭 trace，便于观察性能。该轮按机器选项记录中断对照。

| 指标 | CQ BH | CQ 内联 |
|---|---:|---:|
| 随机读 MiB/s | 9.31 | 8.11 |
| 随机读平均 µs | 419 | 481 |
| 随机读 P99 µs | 866 | 1521 |
| 随机写 MiB/s | 8.18 | 9.21 |

单轮筛选中，切换路径仍未让随机读写接近 20 MB/s。原始结果保存在
`build/windows/r0036-cq-intx-50c-*`。八轮均使用独立测试盘，测试引擎已退出，
手机上的正式应用和盘未改动。开跑前另结束了来宾关机后仍在占用 CPU 的旧 simpleperf 采集进程。

## 复现

在专用设备测试目录预置 WinPE、固件和带标记的 64 KiB Extended L2 测试镜像后执行。

```powershell
python tests/aurorajit/nvme_cq_inline.py SERIAL DEVICE_ENGINE
python tests/aurorajit/windows/run_qd1_matrix.py SERIAL --engine DEVICE_ENGINE --workdir DEVICE_SCRATCH --disk r0036-qd1-ext64.qcow2 --exe build/quick4k/qd1.exe --prefix r0036-cq-its-50c --cool-to 50 --modes nowait cq-inline
python tests/aurorajit/windows/qd1_report.py build/windows --prefix r0036-cq-its-50c
```

中断筛选使用同一镜像和引擎，另指定 `--its off --prefix r0036-cq-intx-50c --rounds 1`。
如需验证来宾实际中断类型，可另开 trace 核对 `pci_nvme_irq_pin` 和 `pci_nvme_irq_msix`。
