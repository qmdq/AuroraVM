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

## 5. 补充（17:30）："每隔几秒卡一下"的直接原因是统计代码本身

用户反馈的是有节律的卡顿，和上面的换出型卡顿不同。用 `run-as` 在 QEMU 进程上
计时（`build/rollup-timing.sh`）：

| 读取 | 耗时 |
|---|---:|
| 两次 `date` 调用（基线） | 8 ms |
| `cat /proc/<qemu>/smaps_rollup` | **169 / 172 / 180 ms** |
| `cat /proc/<qemu>/status` | 23 ms |
| `cat /proc/<qemu>/stat` | 32 ms |

0026 的 `host mem:` 行由 `print_stats` 在**vCPU 线程上**打印，每秒读一次
`smaps_rollup`（RSS、AnonHugePages）再读 `/proc/self/stat`（缺页）。于是 cpu0
每秒在内核里遍历整个 4 GB 进程的页表 170 ms，再花 20–30 ms 读 stat——
**每秒约 190 ms 一个 vCPU 不运行客户机**，这就是节律卡顿。换来的
AnonHugePages 在这台机器上恒为 0（THP=never）。

修法（0032 + App 侧）：

- 引擎 `hv_host_mem_stats` 改为 `/proc/self/statm`（当前 RSS，O(1) 的 mm 计数器）
  + `getrusage`（缺页计数，O(1)），不再碰 `smaps_rollup`/`stat`；`host mem` 行去掉
  `anon huge`，解析器兼容新旧两种格式。
- App 运行日志的 PSS 仍来自 `smaps_rollup`（170 ms 的内核时间），改为每 30 s 刷一次
  并复用上次值；RSS 改读 `statm`。

补丁 `build-tools/aurorajit/0032-aurorajit-cheap-mem-stats.patch`，引擎
`henge-11.1.3-fa6251478d`，APK `2.0.7-AuroraJIT-r0032-Test`。验证口径：装上后
`host mem` 行仍每秒输出，而 vCPU 不再有每秒一次的 170 ms 停顿；这需要用户
确认卡顿消失（引擎日志本身没有能直接显示这 170 ms 的计数）。
