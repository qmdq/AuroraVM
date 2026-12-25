# CNTVCT_EL0 内联读：移除最高频的 MRS Helper

MEIZU 21 / Snapdragon 8 Elite / Android 16，Henge 引擎，Linux PID1 无盘启动
（`tests/aurorajit/linux_stats.py`，`-accel henge,stats=1`）。

## 定位

引擎统计的 `reg_hist` 只统计进入 Helper 的 MRS/MSR。Linux 启动采样中最高频的
Helper 是 `S3_3_C14_C0_2`（CNTVCT_EL0），6700 次读/秒；整体 MRS Helper
8K/s。原因是 `translate_counter` 沿用 macOS 的 commpage 判断，Linux 兼容层
在 `0xfffffc090` 铺零页，使 `type` 读到 0 并直接返回“交给 Helper”。

## 改动

`translate_counter` 改为按宿主 `CNTFRQ_EL0` 决定：

- 19.2 MHz（本机）：`isb; mrs r, cntvct_el0; movz x7,#5; mul r,r,x7; lsr r,r,#2`，
  与 `hv_host_ticks_24mhz()` 的 `(cntvct*5)>>2` 完全一致。
- 24 MHz：只发 `isb; mrs x15, cntvct_el0`。
- 其他频率：发 `(cntvct * mult) >> 32`，`mult = (24 MHz << 32) / CNTFRQ`，
  用 `mul` + `umulh` + 移位合并，与 `plat_linux.c` 的通用换算一致。

EL0 的 CNTKCTL 检查和 OOL 回退保持不变。`cntvoff` 与 `timer_epoch` 在当前
构建中没有写入点（恒为 0），内联路径与 Helper 的 `guest_ticks` 结果一致。

补丁：`build-tools/aurorajit/0023-aurora-cntvct-inline.patch`。

## PC 验证（QEMU 用户态，无真机）

`tests/aurorajit/build_linux.py` 用 `aarch64-linux-gnu-gcc` 把引擎和独立基准
编成 ARM64 Linux ELF，在 x86 WSL 上用 `qemu-aarch64 -L /usr/aarch64-linux-gnu`
运行。QEMU 用户态的 `CNTFRQ_EL0` 是 1 GHz，正好覆盖通用缩放路径。

基准新增 `counter` 模式（`bench.c` + `fixtures.S`）：客户机在 EL1 执行
`mrs x0, cntvct_el0`，宿主用 `hv_guest_ticks()` 前后包夹，检查单调性和区间，
并统计 `m->stats.helper[HV_OP_MRS]`。

| 构建 | counter 10 次的 MRS Helper | 正确性 |
|---|---:|---|
| pre（0022，无内联） | 10 | 通过 |
| post（0023，含内联） | 0 | 通过 |

post 的完整回归（QEMU 用户态）全部通过：

- `validate 1`：4K 非恒等 MMU、TLBI、PAN fault、translation fault、SMC。
- `boundary` / `narrow-boundary` / `vec-boundary`：跨页与向量边界。
- `memory` / `compute` / `straight` / `pageend`。
- `smp-memory` / `smp-compute`（2 vCPU）。
- `kicks 1`：2000 次跨线程请求与确认。

设备侧此前的 A/B 由本补丁的早期版本（`a2c919a8`，只含 19.2 MHz 快速路径）
测得；该设备 CNTFRQ 正是 19.2 MHz，快速路径与最终补丁完全相同。最终补丁
额外覆盖其他宿主频率，并已通过上面的 QEMU 用户态 1 GHz 验证。

## A/B（同一设备、同一 Linux 启动、同一 stats 命令）

| 指标 | 优化前（f86aef9f） | 优化后（a2c919a8） |
|---|---:|---:|
| MRS Helper/s | 8K | 1K |
| CNTVCT_EL0 Helper 读/s | 6700 | 0（不再出现在直方图） |
| Linux PID1 | READY | READY |

慢速内存和 TLB miss 在两次采样间也有变化，但它们随启动阶段波动，不归因于
本次改动。本次只声明 CNTVCT 相关 Helper 的下降。

## 构建与安装

- 最终引擎 SHA-256：`2068f1dcd5294b98283c6284d681d50673e880321d08fded1d8f8c324504ca54`
- APK 内引擎哈希与上表一致，已安装到 `com.pxkf.qodroid.aurorajit`。
- 同一 APK 还包含 TPM 2.0 开关（QEMU 设置页“TPM 2.0 设备”）。
- 按要求，最终引擎的验证在 PC（QEMU 用户态）完成，安装后未再跑真机测试。

## 已撤销（2026-12-26，真机复现）

真机 WinPE 固件启动把问题暴露出来了：含本补丁的引擎在 "Start boot option"
停住，`cpu0 take: delivered=0`，一个定时器中断都没有；同一棵树去掉本补丁
（`4f1bb629`）63 秒进 WinPE。两次构建的补丁集逐字节比对，唯一差别就是本补丁。

根因是时基。Android 上 commpage shim 全零，旧代码读到的 `type == 0`，所以
CNTVCT 一直由 helper 回答：`hv_guest_ticks(m) - m->timer_epoch - cntvoff`，
也就是从零起算、按 `timer_scale` 换算到客户机 CNTFRQ 域的值。本补丁内联后
返回的是未减 epoch 的宿主 24 MHz 计数（手机上约 1.4e11 tick）。固件用
CNTVCT 推算 CVAL 写进去，比引擎定时器比较用的纪元后时基大 1.4e11，
中断永远不会到。Linux 的无盘 PID1 和上面的 bench 都没有定时器依赖，
所以当时没看出来。

PC 回归漏掉的另一个原因：`counter` 用例只检查了单调性，且 bench 的
`timer_epoch` 为 0。现在用例先设置 `timer_epoch`，再要求读数落在
`hv_guest_ticks - epoch` 的区间内；含本补丁的引擎在手机原生 bench 上
稳定返回 41。

收益方面，CNTVCT 读只有每秒几千次，helper 开销可以忽略，不值得为此冒
时基错误的风险。补丁文件已从 `build-tools/aurorajit/` 移除；要做内联，
必须在线路里减去运行期的 `timer_epoch` 与 `cntvoff` 并应用 `timer_scale`，
再过一遍加强后的 `counter` 用例。
