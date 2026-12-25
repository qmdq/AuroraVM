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

## 4. 每个 IO 的延迟链与 inline-io 实验（已撤回）

QEMU 11.1 上游 NVMe 在主循环模式下每个命令要经过：
doorbell MMIO（vCPU 持 BQL 写）→ `qemu_bh_schedule(sq->bh)` → 主循环唤醒 →
`nvme_process_sq` → 线程池 `blk_aio_*` → 完成 BH → 主循环唤醒 →
`nvme_post_cqes` → INTx → vCPU 中断 → Windows DPC。两次主循环唤醒各约
50–150 µs（eventfd + futex + 调度）。

实验补丁给 NVMe 设备加了 `inline-io` 属性：

- doorbell 写入本身就在 BQL 下、且就是 SQ BH 的执行上下文，直接调用
  `nvme_process_sq`（上游在 ioeventfd 路径已有同样的调用方式）。
- 块完成回调已在队列所属 AioContext 的 BQL 下，直接 `nvme_post_cqes`，
  省掉 CQ BH；带 mem_reentrancy_guard 的 BH 保留给其它调用者。
- `inline-io=off` 回到上游 BH 路径。

实测（WinPE，2 vCPU/1 GiB，2 GiB 新建 qcow2，4K QD1）：

| 引擎 / 配置 | 顺序写/读 | 4K 写/读 | 中位 / P95 / P99 µs | WinPE 就绪 |
|---|---:|---:|---|---:|
| 9dd124b7：SQ + 完成都内联，第 1 轮 | 470 / 709 | 12 / 12 | 274 / 480 / 683 | 84 s |
| 9dd124b7：inline-io=off（热机） | 186 / 385 | 4 / 4 | 829 / 1343 / 2284 | 163 s |
| 257a930e：只内联完成投递 | 259 / 181 | 7 / 7 | 453 / 825 / 1627 | 84 s |
| 051abdb4：SQ + 完成都内联，干净变量区 | 启动失败 | | | >220 s |

**结论：撤回，不进引擎。** 第 1 轮的 12/12 MB/s 是真实测量，但随后两轮
冷机复测在同一引擎上启动失败；最初以为是热，再用每轮重置变量区的
`windows_boot.py` 交叉验证，引擎能 73 s 启动，于是定位到夹具复用了跨轮次
持久的 AAVMF 变量区（累积的启动项让固件在控制台前停住，800×600 黑屏）。
夹具修正后：只内联完成投递能启动但 4K 回到 7/7 MB/s（收益为零）；SQ 与
完成都内联则稳定挂死。原因在 doorbell 写入运行于 vCPU 线程：持 BQL 时
`qemu_get_current_aio_context()` 返回主上下文，`blk_aio_*` 会在该线程上
内联创建并切换 ucontext 协程，这不是 QEMU 允许的协程上下文。收益全部来自
省掉 SQ BH 那一次唤醒，而这一步没有安全的实现方式，所以 0027 删除，引擎
回到 0026 状态；应用侧的 `qemu_nvme_inline_io` 设置一并撤回。

## 5. 夹具修正与 RAW

- `windows_bench.py` 每轮从 `files/AAVMF_VARS.fd` 重建 `cache/AAVMF_VARS.fd.pad…`
  （应用 ISO 启动也是这样做的），加 `--cool-to`（读 `/sys/class/thermal` 的
  `cpu-*` 区；`dumpsys thermalservice` 在这台机器上有几个恒报 93.9 °C 的
  坏传感器，不能用来判断温度）。
- RAW 对照（引擎 0d7f6b99 = 0026 状态，2 GiB 稀疏 RAW，应用内部 F2FS，
  `--format raw`）：顺序写 507 / 读 201 MB/s，**4K QD1 写 6 / 读 7 MB/s，
  中位 432 µs，P99 1665 µs**——与 qcow2 基线相同。4K QD1 的瓶颈不在镜像
  格式，RAW 换不来 4K 收益；顺序写与 qcow2 同量级（qcow2 两轮 240–470）。
  RAW 的价值仍是空间与 COW 语义，不是这个延迟。

## 6. 构建能力边界

- `CONFIG_LINUX_AIO` 未定义（bionic 无 libaio），`aio=native` 在该构建不可用。
- io_uring 未编入（无 liburing），且 Android 14+ 对非特权应用封禁
  `io_uring_setup`，不应作为方向。
- NVMe IOThread（0018）：INTx 客户机下 4K 更慢，已实测，不默认启用。
- inline-io（0027）：见第 4 节，已撤回。

## 7. 下一步（按预期收益）

1. **低队列深度同步 IO**：QD1 下每个 IO 两次线程池交接约 200 µs，比 F2FS 的
   140 µs IO 本身还贵。在 SQ BH（主循环线程，协程上下文正确）里对"未完成
   请求数 ≤ 2 的小请求"改用同步 `blk_preadv/pwritev`，省掉两次交接；高队列
   深度仍走线程池。这是 4K QD1 唯一还没试过的有效杠杆。
2. Windows 安装盘放应用内部 F2FS（已有导入机制，磁盘也走一遍）。
3. extended_l2 默认开（已做），高队列深度随机写待 WinPE 以外的负载验证。
