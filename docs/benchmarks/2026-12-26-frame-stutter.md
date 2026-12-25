# 帧率不稳 / 间歇卡顿：真机日志定位（2026-12-26）

MEIZU 21，APK r0026-Test，Win11 ARM64 4 vCPU / 6 GiB / NVMe / `cache=writethrough`，
VM 已连续运行 15 分钟以上。数据来自运行参数日志（2 s 一条，389 条运行样本）、
`/proc` 探针（`tests/aurorajit/phone_vm_probe.sh`）、logcat 与 `dumpsys gfxinfo`。

## 1. 宿主把虚拟机换出到 swap，vCPU 线程在缺页里停顿（主因）

- QEMU 进程 `VmSwap 4.3 GB`、`VmRSS 3.0 GB`：6 GiB 客户机加 1.2 GB 引擎开销，
  手机 11.5 GB RAM 下系统可用仅 2.0 GB，Flyme smart_zram（12 GB，含 UFS 换出）
  把客户机冷页换出。
- 累计 major fault 50 万次，四个 vCPU 线程各 5–10 万次；探针期间 208 次/s。
- 运行日志里 17 段"缺页风暴"（≥1000 次/s），最长 22 s，峰值 14588 次/s
  （换入约 57 MB/s），占运行时间 14%。每次 major fault 是 vCPU 线程同步等
  swap 读回（UFS 后端 0.3–1 ms 量级），一秒内上千次即让该 vCPU 停顿几十毫秒，
  Windows 桌面合成（DWM）出帧随之延迟。缺页段内 vCPU 利用率也更高
  （中位 38.6% vs 安静段 28.1%）：用户一操作，Windows 触碰冷内存就触发。
- App 自身渲染不是瓶颈：`dumpsys gfxinfo` 18538 帧中 jank 5.16%，
  p50 6 ms / p95 18 ms / p99 44 ms。

## 2. 温控引擎压频率（次因，负载上来时叠加）

- vCPU 负载几秒内 `cpu-1-*` 传感器到 93–95 °C（thermalservice 记录），
  ThermalEngine 随即设上限：`CPU[2] 5→10, CPU[5] 2→7, CPU[7] 16→20`。
- 降回 45 °C 后上限仍在：大核 2.52 GHz（额定 3.15）、超大核 2.04 GHz
  （额定 3.30）、小核 2.04（额定 2.27）；采样时大核实际运行 0.5–1.8 GHz 摆动。
  频率台阶与上限切换本身就是一次可感知的掉速。
- `HV_ADPF_VCPU=1` 的 vCPU ADPF 会话每 10–20 s 建立又关闭一次
  （power-service `setPowerHintSession`/`close`），目标 1.0–2.0 ms/32 次退出。
  该机制此前未测出收益（`2026-12-24/README.md`），其频率抖动贡献待 A/B。
- 调度等待不是主因：空闲时 vCPU 线程 10 s 内 runqueue 等待 280–420 ms（3–4%）。

## 3. 其它核对

- `cache=writethrough`（非默认 writeback）：每次客户机写都同步落盘，
  Windows 后台写（注册表、日志、Defender、索引）期间 IO 延迟放大，
  会在交互中叠加卡顿。
- 空闲 Windows 本身占 0.5–1 核（830 irq/s、2446 exc/s、6081 SVC/ERET/s），
  是热量的来源之一；这是客户机行为，不是引擎空转。

## 4. 处置

立即可验证的配置项（改后用 `phone_vm_probe.sh` 对比 majflt/s 与频率）：

1. 客户机内存 6 GiB → 4 GiB：宿主常驻减少约 2 GB，减少换出。
2. 磁盘缓存 `writethrough` → `writeback`（QEMU 默认，guest flush 仍生效；
   `unsafe` 仍禁用）。
3. 负载以桌面交互为主时试 2–3 vCPU，减少发热与温控台阶。
4. 启动虚拟机前关闭后台应用（可用内存越多，换出越少）。

引擎侧后续：IRQ/MMIO/唤醒统计（0027）继续；内存压力分级回收（文档
`2026-12-26-memory-audit.md`）只能压缩引擎自身的 1.2 GB 开销，解不了 6 GiB
客户机的换出；vCPU ADPF 会话抖动做一次 `HV_ADPF_VCPU=0` 的 A/B。
