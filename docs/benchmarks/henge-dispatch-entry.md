# Henge 执行入口源码审计

目标是 Snapdragon 8 Elite 上的 Android ARM64 宿主和 Windows ARM64 客户机，沿用免 Root 和无 KVM 的 Henge 路线。当前引用的历史性能数据来自 Snapdragon 8 Gen 3 的魅族 21。按本轮要求暂停采样和测试，当前补丁的运行时正确性与性能均待测。

## 现有实现

审计依据为固定版本 qemu-henge `28d4e2906703e241d50eb184437dcea0d062da09` 的核心补丁及本仓库 `build-tools/aurorajit` 中的叠加补丁。 [完整能力矩阵](2026-12-24/README.md)

| 模块 | 源码中的实现和待核实项 |
|---|---|
| ARM64 翻译与指令复用 | `translate.c` 使用 `hv_classify` 筛选可直接复用的指令，为特权操作、保留寄存器和慢路径生成代码。 |
| Fastmem | `HV_FM_WIN` 有条件使用线性映射。Windows 热点的安全覆盖率与收益待测。 |
| Software MMU 与多级 TLB | `mmu.c` 实现页表遍历、权限检查、软件 TLB、ASID stash 和重填。缺少通用逐访存 L2 TLB 命中率数据。 |
| Load/Store | 生成代码内检查 tag、载入 addend，再访问 RAM。MMIO、页尾、对齐和权限涉及慢路径。 |
| 寄存器映射 | 常用 GPR 直接使用对应宿主寄存器。`x6`、`x7`、`x15` 等保留位置通过替换或回写处理。|
| 基本块链接 | `hv_chain_thunk`、已解析直接链接和代码失效处理已存在。 |
| 间接跳转 | `hv_ijc_thunk`、`hv_ijc_resolve` 和返回缓存已存在。共享失效和版本校验需要独立测量。 |
| Trace JIT | `HV_SUPERBLOCKS` 可跨分支继续翻译。带热点追踪、侧退出管理和去优化的分层追踪器尚未识别到。 |
| 多线程分层 JIT | `0009` 合并并行的重复翻译请求。独立的后台优化层与替换协议尚未识别到。 |
| 持久化 AOT | `HV_AOT_FILE`、快照和 `hv_aot_replay` 已存在。Windows 的跨启动命中收益待测。 |
| vCPU 并发 | 存在请求序号、确认、暂停点和批量失效。锁等待时间仍缺同场景数据。 |
| 空闲等待 | WFI/WFE 已有等待和唤醒路径。尾延迟和供电下的功耗待测。 |
| NEON | 已有直接执行和向量访存路径。`0014` 增加单次 Q 访问对齐检查。 |
| PGO 和 ThinLTO | 本轮没有使用 PGO 数据或改变链接优化级别。 |
| Android ADPF | `0010` 已绑定 vCPU 并上报工作时段。Windows 持续负载下的收益待测。 |

## 已有采样

`build/bench-v8/request-straight.folded` 是 Henge 实验基线的 1,067 个 SIGPROF 样本。该独立夹具频繁调用短块入口，函数仅按叶帧计数。比较完整 Windows 启动时需另采 Henge 调用栈。已有 Windows TCG 样本只用于该后端的诊断。 [历史采样和夹具](2026-12-24/README.md)

| Henge 函数 | 样本数 | 占比 |
|---|---:|---:|
| `run_loop` | 176 | 16.49% |
| `unpark` | 117 | 10.97% |
| `hv_enter` | 105 | 9.84% |
| `poll_requests` | 61 | 5.72% |
| `hv_fp_enter` | 59 | 5.53% |

`hv_irqtrace` 另有 53 个样本，占 4.97%。已有 `request-memory.folded` 的 1,021 个样本中，627 个落在同一个 JIT 叶位置，191 个落在另一个叶位置。历史指针追逐夹具的静态输出约为 4.60 个内联 ARM64 指令字每条已翻译来宾指令，普通整数夹具约为 1.77。动态退休指令比及通用 TLB 命中率待采样。

## 改动与回退

`0019-aurorajit-dispatch-entry.patch` 修改 Henge 核心 C 和 ARM64 汇编。优化入口把目标代码地址暂存在译码器预留的 `x15`，省去对宿主栈的一次写入和一次读出。两条入口都保留宿主寄存器保存、来宾寄存器装载及跨核生成代码的 `ISB`。C 调度选择入口；当 IRQ 跟踪未开启时，优化路径省去仅用于诊断的跟踪调用。仍读取 IRQ/FIQ 电平，并执行现有掩码、优先级、计数及异常投递路径。访存权限检查、JIT 代码缓存容量和 AOT 格式沿用现有实现。

实验 APK 继续默认选择 Henge。`files/henge-debug.conf` 中设置 `HV_AURORA_DISPATCH=1` 后，下次启动虚拟机使用优化入口，删除该键或设为 `0` 则回退到原入口。设置 `HV_IRQTRACE=1` 可在优化入口保留详细中断记录。完整二进制 A/B 可使用构建目录中的上一版 `previous-arm-engine.so` 及已有原始 Henge 对照 ELF。

## 本轮结果

| 项目 | 已有历史基线 | 本轮优化后 |
|---|---|---|
| 单核整数 1 亿轮 | v8 实验基线 280.509 ms | 待测试 |
| 双核整数每核 7500 万轮 | v8 实验基线 211.445 ms | 待测试 |
| 指针追逐 5000 万次 | v8 实验基线 613.157 ms，原生 196.791 ms | 待测试 |
| TLB 命中、Miss 代价 | 无同场景数据 | 待测试 |
| Dispatcher 频率、翻译耗时、代码缓存和锁等待 | 部分已有 `stats` 计数器 | 待采样 |
| Windows 启动和应用启动 | 历史 Henge WinPE 就绪帧 115.3 s，完整桌面和应用启动待测 | 待测试 |
| 功耗和持续性能 | 无本场景功耗基线 | 待测试 |

以上为历史夹具中位数，可以定位热点。发布前需要在同一设备用同一镜像与负载进行 A/B，覆盖 TCG 差分、权限/异常、原子操作、代码失效、多核一致性和 Windows 启动。Snapdragon 8 Elite 的各项结果均待测试。

## 构建产物

Android ARM64 原生交叉编译和 `:app:assembleDebug` 均已完成。实验 APK 含新引擎与 `libswtpm.so`，签名为 Android Debug v2。Gradle 因已有的跨盘符增量缓存回退到完整 Kotlin 编译。按本轮指示未部署此 APK。

| 产物 | SHA-256 |
|---|---|
| `out/AuroraJIT-Henge-TPM2-5675535254.apk` | `4997d1636408c8f8ea855df6ffc7bf60aa2bd7cc3fae51fe76199acca07b212e` |
| APK 内 `libqemu-system-aarch64.so` | `0395853b6c3a53be4b6934653a83ca91d351e9305ccb8d35f90917d407f50288` |
| 上一版 AuroraJIT 回退 ELF | `846cd4d80d6e8d8e22d8720ce8ba9f6331b4591f943b2307fce5a8504c946011` |
| 原始 Henge 对照 ELF | `6af20ca4be3aec8f849cb2fdfe142c4c408d0b2cc9b8cbfc6b569e6ab353fd8b` |
