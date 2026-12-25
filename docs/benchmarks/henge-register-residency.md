# Henge ARM64 寄存器映射

## 现有映射与 ABI

Henge 在块内将多数来宾 GPR 和全部 NEON 寄存器映射到同名宿主寄存器。宿主 X6、X7、X15 是翻译器临时寄存器，X28 指向 `HvCpu`。来宾 X6、X7、X15、X18、X28 以 `HvCpu.x[]` 为规范状态。块内宿主 SP 保存当前来宾 SP，切到宿主 C 之前恢复宿主栈。Android 的宿主 X18 保留给 ShadowCallStack。 [Android ARM64 ABI](https://developer.android.com/ndk/guides/abis#arm64-v8a)

`translate_copy` 根据操作数字段替换来宾保留寄存器。若免费临时寄存器用尽，`spill` 与 `unspill` 把借用的 GPR 存入 `HvCpu.spill[]`，成对时用 `STP/LDP`。`enter_elf.S` 的入口和退出负责 GPR、NZCV、SP 与 NEON 状态的转移。全量 C Helper 会同步来宾状态，轻量 TLB refill 已有专用入口，只保护它会覆盖的通用寄存器和 NZCV，同时由 `-mgeneral-regs-only` 避免覆盖 NEON。FPCR/FPSR 的切换遵循现有执行边界。 [AAPCS64](https://github.com/ARM-software/abi-aa/blob/main/aapcs64/aapcs64.rst)

## 本轮实现

`0021-aurorajit-register-residency.patch` 在核心 `translate.c` 为连续、无访存、无分支的整数指令安排最多三个临时映射。先识别活跃输入，再生成入区加载和离区回写。进入前未被读取的值可跳过加载，区内被多次更新的值只写回一次。每段最多 16 条指令，在原基本块内结束。活跃性分析识别 `MOVK` 对目的值的读取。W 写入的高 32 位清零沿用 ARM64 原生指令语义。SP 和 XZR 编码走既有翻译；状态在异常指令、子程序调用、访存、块边界或调试停点前归位。

此轮保留现有块链接、NEON 映射、NZCV/FPCR/FPSR 边界以及完整 Helper 同步流程。优化区沿用原有指令页保护、失效和跨核退出协议。只有预估状态槽访问确实减少时才生成驻留区。暂不使用调试分组或 `HV_K3` 强制加载路径。实验开关 `HV_AURORA_REGMAP=1` 默认关闭，原版翻译可用同一二进制对照。开关开启时跳过既有 AOT 回放和写入，避免两组互相复用代码。

| 专项 | 目前范围 |
|---|---|
| 固定映射与动态分配 | 继续使用同名 GPR 映射。对最多三个原本驻内存的来宾寄存器，按区分配已有临时寄存器。 |
| 活跃性、脏状态与延迟同步 | 区内计算 live-in，跟踪写入，在边界提交。 |
| Spill/Fill | 目标是减少来宾状态槽的载入和回写。借用非临时宿主寄存器的 `spill[]` 路径保持现状。 |
| 跨块、循环驻留 | 块内可优化循环体。直连边继续使用原 ABI，跨块常驻待做。 |
| Helper 按需保存和标志位 | 轻量 refill 已有专用 ABI。通用 Helper 的细粒度保存以及跨边界 NZCV 延迟同步待做。 |
| NEON 和热点 Trace 分配 | 沿用直接 SIMD 映射。跨块活跃区间和完整 Linear Scan 待做。 |

## 差分与计数

在 WSL 的 QEMU `qemu-aarch64`（TCG）上执行 ARM64 参考函数，并在同一环境中通过 Henge 运行逐字节相同的客体代码。原路径和驻留路径各校验 256 组输入，检查返回值、SP、X18、X28，校验和均为 `1db3faafb5b67000`。另外，两组的 BRK 均得到 `ELR=0x1040c`、`ESR=0xf2000321`，优化区计算得到的 X18 在异常入口为 `0x43215681`。既有非恒等映射、PAN、TLBI、缺页、SMC、跨页标量与 NEON、双 vCPU、2,000 次退出请求均通过。

| 固定整数夹具 | 原路径 | 驻留路径 |
|---|---:|---:|
| 每条已翻译 Guest 指令的静态 Host 内联指令字 | 120 / 38 = 3.16 | 102 / 38 = 2.68 |
| 四段共 16 条已优化 Guest 指令的 `HvCpu.x[]` 加载 | 16 | 4 |
| 同四段的 `HvCpu.x[]` 回写 | 16 | 10 |
| 每千条已翻译区域指令的状态槽读取 / 写入 | 1,000 / 1,000 | 250 / 625 |
| Dispatcher 发起的上下文进入 | 258 | 258 |
| C Helper 进入次数 | 1 | 1 |

区域计数是静态代码生成数据，原路径区域计数按对同一组操作数应用原映射规则计算。实际退休指令数、通用 `spill[]` 访问次数、Helper 延迟与完整 Windows ARM64 性能待测。本机是嵌套执行环境，手机未连接 ADB。

复现脚本为 `tests/aurorajit/regmap_diff.sh <已应用补丁的 QEMU 源码> build/regmap-tcg`，原始日志在 `build/regmap-tcg/`。

Android ARM64 构建与打包已完成。实验 APK 使用手机已安装 AuroraJIT 的同一签名，仍包含分层 JIT UI 和实验 TPM 后端。上一版引擎保存在 `build/aurora-native/page8-f2c89b3525-e0j9ji5a/previous-arm-engine.so`。

| 产物 | SHA-256 |
|---|---|
| `out/AuroraJIT-Henge-RegMap-f2c89b3525-update.apk` | `60393859c9b914b4c3b61c55db9204a65fedb7d667126a1609d6e23c4e4167a4` |
| APK 内 `libqemu-system-aarch64.so` | `b2836cce5f4d9cf2a220f88433fb76c140504888635df433afb7943ed55b1aba` |
