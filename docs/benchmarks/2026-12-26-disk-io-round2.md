# 磁盘 IO 专项第二轮：4K QD1 延迟链与 NVMe inline-io（2026-12-26）

MEIZU 21 / Android 16 / 免 Root / HengE。所有数字为实测，未锁频、未关温控。
接续 `2026-12-24-disk-io/README.md`，那一轮已确认链路无 SAF/FUSE、无 Java
复制，瓶颈在 NVMe 主循环 + QCOW2 + 每请求延迟。

## 1. 测试类型更正

WinPE 里的 `diskbench.exe`（`AuroraVM_废弃/guest/diskbench_win.c`）：

- 顺序：1 MiB 块，QD1 同步，1 GiB，`FILE_FLAG_NO_BUFFERING`。
- **"4K random" 实际是 4 KiB 顺序、QD1、同步、无缓冲**（`off += 4096`），
  不是随机偏移；报告的 `avg` 是中位数（`lat[lat_n/2]`）。
- 因此 4K 的 6 MB/s = 1500 IOPS = 每个 IO 约 450 µs 往返。这个量级是延迟
  瓶颈而不是带宽瓶颈：宿主 F2FS 同路径 4K QD1 O_DIRECT 只要 140 µs。

## 2. 真实配置与路径核对

- 当前 Windows 配置：`custom_image_path_arm64=/storage/emulated/0/Download/qodroid-64g.qcow2`，
  `boot_from_iso=true`，`qemu_disk_interface=nvme`，4 vCPU / 6 GiB。
- ISO 已被应用自动导入 `files/win11/install.iso`（8.97 GB，与 /sdcard 的
  v2 ISO 同大小），安装时读 ISO 走应用内部 F2FS，不是 FUSE。
- 目标盘在 `/storage/emulated/0/Download`（FUSE/MediaProvider）。
  `run-as` 进程是 `runas_app` 域，FUSE 对它拒绝访问，所以无法用应用 UID 的
  shell 测这条路径；用 shell 身份测得：FUSE 上 `O_DIRECT` 不生效（退化为
  缓冲 IO，页缓存命中 1.4 µs），6 GiB 文件顺序写 340 MB/s，4K 随机读落空时
  p95 0.27 ms（F2FS 为 0.15–0.25 ms）。FUSE 不是 4K QD1 的主因。
- 应用内部 F2FS 复测（1 GiB 文件，app UID）：顺序读 1.1–1.3 GB/s，4K 随机读
  QD1 22–38 MB/s（p95 0.29 ms），QD32 O_DIRECT 249 MB/s，4K 随机写 QD1 O_DIRECT
  55 MB/s。

## 3. QCOW2 extended_l2：正确但不是这个数字的解药

`Qcow2Creator` 新建镜像默认 `extended_l2=on`（不兼容特性位 4）：4K 写入新
cluster 只写被触碰的 4K 子簇，不再补零整个 64K cluster，消除 16 倍写放大；
新增设置 `qcow2_extended_l2`（默认开）与 `qcow2_lazy_refcounts`（默认关，
延迟引用计数 fsync，崩溃后 `qemu-img check -r leaks` 可修），QEMU 设置页可切。
L1 尺寸按 16 字节 L2 项重算（每项 256 MiB），单元测试覆盖两种布局。

实测（WinPE，NVMe 主循环，inline-io 关）：64K 基线 4K QD1 6/6 MB/s、中位
454 µs；extended_l2 6/7 MB/s、中位 434 µs——**没有实质变化**。QD1 下每秒
只有 1500 个请求，补零 60 KB 的带宽远未触顶，瓶颈在延迟链。extended_l2 对
高队列深度的真实随机写仍有意义，保留为默认，但不声明它改善了这个基准。

## 4. 每个 IO 的延迟链与 inline-io（0027）

QEMU 11.1 上游 NVMe 在主循环模式下每个命令要经过：
doorbell MMIO（vCPU 持 BQL 写）→ `qemu_bh_schedule(sq->bh)` → 主循环唤醒 →
`nvme_process_sq` → 线程池 `blk_aio_*` → 完成 BH → 主循环唤醒 →
`nvme_post_cqes` → INTx → vCPU 中断 → Windows DPC。两次主循环唤醒各约
50–150 µs（eventfd + futex + 调度）。

`build-tools/aurorajit/0027-aurora-nvme-inline-io.patch` 给 NVMe 设备加
`inline-io` 属性（默认开）：

- doorbell 写入本身就在 BQL 下、且就是 SQ BH 的执行上下文，直接调用
  `nvme_process_sq`（上游在 ioeventfd 路径已有同样的调用方式）。
- 块完成回调已在队列所属 AioContext 的 BQL 下，直接 `nvme_post_cqes`，
  省掉 CQ BH；带 mem_reentrancy_guard 的 BH 保留给其它调用者。
- `inline-io=off` 回到上游 BH 路径；应用设置 `qemu_nvme_inline_io`
  （默认开），`qemu-set nvmeinline=on|off` 可切换，重启 VM 生效。

实测（同一引擎 9dd124b7，WinPE，2 vCPU/1 GiB，2 GiB 新建 qcow2，4K QD1）：

| 配置 | 顺序写/读 | 4K 写/读 | 中位 / P95 / P99 µs | WinPE 就绪 |
|---|---:|---:|---|---:|
| inline-io=on（第 1 轮） | 470 / 709 | 12 / 12 | 274 / 480 / 683 | 84 s |
| inline-io=off（第 1 轮） | 186 / 385 | 4 / 4 | 829 / 1343 / 2284 | 163 s |

第 1 轮 off 明显处于热降频（启动 163 s），差距被放大；见第 5 节的交替复测。

## 5. 交替复测与 RAW

（待填：on2 / off2 / raw-on 数据。）

## 6. 构建能力边界

- `CONFIG_LINUX_AIO` 未定义（bionic 无 libaio），`aio=native` 在该构建不可用。
- io_uring 未编入（无 liburing），且 Android 14+ 对非特权应用封禁
  `io_uring_setup`，不应作为方向。
- NVMe IOThread（0018）：INTx 客户机下 4K 更慢，已实测，不默认启用。
