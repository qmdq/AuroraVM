# NVMe IOThread 补丁计划

目标：让 NVMe 的 IO 完成离开主事件循环，客户机 4K 随机 IO 从约 1500 IOPS
提升到 4000+ IOPS。QEMU 11.1.3 上游 NVMe 设备没有 iothread 属性。

## 改动点（hw/nvme/ctrl.c）

1. 设备属性：`DEFINE_PROP_LINK("iothread", NvmeCtrl, iothread, TYPE_IOTHREAD, ...)`。
2. `nvme_realize()`（约 9627 行）：`iothread_get_aio_context()` 取专用 ctx，
   `blk_attach_aio_context(blk, ctx)` 绑定块后端。
3. `nvme_cq_notifier` / `nvme_sq_notifier`（约 4766-4823 行）：
   `event_notifier_set_handler` 改为 `aio_set_event_notifier(ctx, ...)`。
4. 清理路径（约 4859、5593 行）：`aio_set_event_notifier(ctx, ..., NULL)`。
5. `nvme_unrealize` / reset：先 acquire ctx、排空 BH、解绑 block backend。

## QemuEngine 侧

- NVMe 分支加 `iothread=iothread0`。
- `iothread0Needed` 对 NVMe 也返回 true。

## 验证

- WinPE `diskbench` NVMe+IOThread A/B：4K 随机读写、顺序读写。
- Windows 启动、安装、关机、快照恢复回归。
