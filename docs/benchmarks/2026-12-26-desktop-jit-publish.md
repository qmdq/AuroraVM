# Windows ARM64 桌面采样与 JIT 发布实验

2026-12-26，MEIZU 21，Android 报告 SM8650。QMP henge-11.1.3-350dab431c，
4 vCPU、4096 MiB、henge,jit-mb=1024,stats=1，NVMe RAW writeback threads，
ramfb + VNC。SMBIOS 的 8 Elite 字符串不能作为实机型号依据。本次未跑 TCG 或 X11。

## 复测

Windows 桌面亮屏且已有可切换的窗口时，在仓库根执行
`python tests/aurorajit/collect_simpleperf.py --auto --screens --histogram drive1`。
脚本通过调试包 run-as，发四组 Alt+Tab 和一次 Win+I。不带 --auto 则手动操作。
--screens 依赖 Pillow，缩略图、原始数据和调度记录在本地 build/simpleperf 下，请勿提交私人画面。
需要独占 QMP 监视器空闲时段。若采样进程被强制终止，检查 query-blockstats 中的直方图状态。

## 运行中版本基线

本地 20261226-232521，simpleperf cpu-clock 997 Hz，每场 5 秒，均零丢样。
桌面、切换器、设置齿轮经采样后截图核对。未确认冷热启动，也未精确捕获首帧。
进程 CPU 时间按 cpu-clock 事件计，多个线程累加。schedstat 窗口包含采样前后 ADB 调用，
为不同时间区间。各线程按 TID 18552、18558、18559、18565 排列，单位 ms。
等待仅指可运行但尚未调度，不能直接解释为 WFI 或锁等待。

|场景|样本|进程 CPU 秒|调度窗口秒|运行 ms|排队 ms|drive1 读/写次数|
|---|---:|---:|---:|---|---|---|
|桌面|3080|3.089|5.860|1025/560/787/957|128/103/87/97|0/0|
|切窗|12378|12.415|5.758|3688/2979/3587/2967|136/90/91/77|234/86|
|设置|16583|16.633|5.703|4924/4339/4825/4549|85/49/42/57|138/97|

### Top 20

采样点自身占比，JIT 匿名地址和受限内核符号未归因。不能将整个函数占比都归到某个调用点。

|序|桌面|切窗|设置|
|---|---|---|---|
| 1 | `5.62% run_loop` | `7.46% run_loop` | `5.25% hv_xjump_thunk` |
| 2 | `4.71% hv_xjump_thunk` | `6.26% __clear_cache` | `5.16% run_loop` |
| 3 | `3.73% write_guard` | `5.19% hv_xjump_thunk` | `4.12% __clear_cache` |
| 4 | `3.18% hv_mmu_walk` | `3.81% hv_mmu_walk` | `3.94% hv_mmu_walk` |
| 5 | `2.01% fast_composite_over_n_8_8888` | `3.25% hv_ijc_resolve` | `3.21% hv_ijc_resolve` |
| 6 | `2.01% getenv` | `2.56% write_guard` | `3.10% write_guard` |
| 7 | `1.95% tlb_fill` | `1.80% __aarch64_ldadd4_acq_rel` | `2.10% __aarch64_ldadd4_acq_rel` |
| 8 | `1.56% hv_tlb_refill` | `1.76% tlb_fill` | `1.97% tlb_fill` |
| 9 | `1.20% hv_ijc_resolve` | `1.50% chain_early` | `1.35% hv_tlb_refill` |
| 10 | `1.04% hv_ijc_fill` | `1.41% hv_unchain_slot` | `1.27% getenv` |
| 11 | `0.97% hv_helper_entry` | `1.32% getenv` | `1.16% hv_ijc_fill` |
| 12 | `0.91% fast_path_fill` | `1.27% hv_ijc_fill` | `1.15% hv_block_find` |
| 13 | `0.78% __aarch64_ldadd4_acq_rel` | `1.08% hv_block_find` | `1.13% chain_early` |
| 14 | `0.75% hv_helper` | `1.04% hv_tlb_refill` | `1.12% ijc_drop_va` |
| 15 | `0.71% scudo::Allocator<scudo::AndroidNormalConfig, &scudo_malloc_postinit>::allocate(unsigned long, scudo::Chunk::Origin, unsigned long, bool)` | `0.95% translate_emit` | `1.01% hv_tlb_switch_user` |
| 16 | `0.68% hv_tlb_switch_user` | `0.89% hv_tlb_switch_user` | `0.88% hv_unchain_slot` |
| 17 | `0.65% @plt` | `0.55% hv_host_ticks_24mhz` | `0.71% translate_emit` |
| 18 | `0.58% unknown[+6f10bf5ed4]` | `0.55% translate_mem_impl` | `0.69% hv_chain_thunk` |
| 19 | `0.58% unknown[+6f10bf5ee0]` | `0.54% hv_helper_thunk` | `0.67% hv_helper_thunk` |
| 20 | `0.55% hv_mem_emulate` | `0.52% hv_helper_entry` | `0.58% hv_helper` |

### 优先级

1. accel/henge/engine/core/dispatch.c 的 run_loop 与 host/enter_elf.S 的 hv_xjump_thunk
   是持续热点。间接跳转未命中走 hv_ijc_resolve。先分析命中分布，保留代际检查、退出请求和 NZCV。
2. 切窗单函数第二位 __clear_cache。core/translate.c 发布代码、dispatch.c 链接分支、
   machine.c 撤销链接均会走 host/jit_region_linux.c 的 hv_jit_finish。本轮只改变这一个可独立测量的点。
3. core/mmu.c 的 hv_mmu_walk、tlb_fill、hv_tlb_refill 合计切窗 6.61%、设置 7.26%。
   先区分切换、容量冲突和主动失效。没有直接证据支持调大 TLB 或跳过 TLBI。
4. 20261226-233902 再次切窗，14042 样本，__clear_cache 3.63%。
   QMP 块层直方图读 3 次 P95/P99 上界 10 ms，写 6 次上界 7 ms。
   样本过少，且没有覆盖 Guest 排队到 IRQ 响应。此轮未改引擎，不作 A/B。
   .stats 为日志尾部摘录，可能跨越采样区间。频率、温控只采端点，不能证明持续降频。

## 0039 独立实验

双映射同一物理页。对 RW、RX 均按 CTR_EL0 行宽清 D-cache，DSB ISH 后对两个地址失效
I-cache，再 DSB ISH、ISB。没有改变跨核通知、W^X、写入原子性和旧代码生命周期。
默认关闭。Debug 包 files/henge-debug.conf 设置 HV_JIT_PAIR_SYNC=1 后重新启动 VM 生效，
删除该行或设为 0 回退到两次编译器清缓存调用。旧 APK 不含此补丁。

PowerShell 构建时设置 `$env:AURORA_BENCH='pair'` 后执行 `python tests/aurorajit/build.py`。
将 build/bench-pair/r0039 推至 /data/local/tmp 并 chmod 755。
用 `adb shell HV_JIT_PAIR_SYNC=1 taskset 80 /data/local/tmp/r0039 publish 150000`
分别按 0/1/1/0/0/1/1/0 执行。每次只改写首条 MOV，维护指定长度，执行并检查返回值。
下列为 ns/op，含写入、维护、调用和校验。共 360 万次。Android NDK -O2 独立测试，
有运行中的 VM 干扰，不能外推到整个桌面。

|维护字数|原版四轮|合并四轮|中位数下降|
|---|---|---|---|
|1|464.23 483.19 486.12 517.07|296.84 288.32 256.87 254.12|43.8%|
|8|526.93 574.95 545.77 490.21|243.85 276.51 315.50 307.32|45.6%|
|64|503.46 564.04 586.88 656.49|359.45 367.63 382.15 380.76|35.0%|

两组 validate（含 TLBI、权限、SMC、chained_smc）、boundary、counter、kicks、
smp-memory 100000 4 均返回 correct=true。未做跨核反复发布压力测试。
WSL AURORA_BUILD_ONLY=1 JOBS=10 bash build-tools/build-wsl-native.sh 构建成功，
q-henge SHA256 d28525b39fa02c6e3297dcdc129974ba01266ce7f7d42c4751cef2dfdc9a6da2。

仍需完成每核有效指令率、精确 TB 命中和重译归因、慢路径时长、BQL 持有和等待、
IRQ 端到端及显示复制和上屏延迟。新引擎未在 Windows 中启用。菜单、资源管理器、设置热启动、
拖动 FPS、QD1 和 30 分钟持续负载全部待验收。
