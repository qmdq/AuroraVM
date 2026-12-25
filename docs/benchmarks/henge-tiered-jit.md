# Henge 异步分层 JIT

在「设置 → QEMU 硬件参数 → 性能」中开启「异步分层 JIT（实验）」。选用支持该功能的 ARM64 Henge 时才显示开关，设置在下次启动虚拟机时生效。应用默认使用 Henge，分层 JIT 默认关闭，并与 `HV_AURORA_DISPATCH` 各自生效。调试包在首次保存界面开关前会沿用 `files/henge-debug.conf` 中的 `HV_AURORA_TIERED_JIT`。

| 层级 | 当前实现 |
|---|---|
| Tier 0 | 沿用 Henge 翻译器和现有并行编译路径。vCPU 首次遇到新块时可直接执行该层。 |
| Tier 1 | 同一 vCPU 观察到 64 次调度入口后可提交任务。后台编译器针对支持的整数块去掉 `NOP`，并合并相邻、同寄存器、不更新条件标志的 64 位立即数加减。 |
| Tier 2 | 同一 vCPU 观察到 512 次调度入口后可提交任务。支持同页条件分支的顺序路径合并，以及简单回边的一次展开。展开的两轮之间检查退出请求。 |
| AOT | 现有 Henge AOT 继续服务 Tier 0。优化层持久化待完成正确性验证后接入。 |

两个低优先级编译线程读取最多 32 条已复制的来宾指令，产出普通数据缓冲区里的 ARM64 机器码。vCPU 在后台工作期间可以继续使用现有代码。调度线程尝试锁失败时立即沿用当前版本。线程间最多保留 32 个编译任务及结果。

后台线程不持有来宾内存地址或可执行缓存地址。结果发布前，vCPU 重新核对来宾字节、物理页代际、RAM 槽代际和 JIT 代际，再通过现有写入与指令缓存同步接口发布。优化入口沿用现有寄存器 ABI 和返回路径。原有直接链和间接缓存继续引用 Tier 0，已有代码可以运行到自然退出。缓存代际变化后，旧优化入口会随现有代码缓存一起失效。

当前热点计数覆盖到达 dispatcher 的块。通过已链接入口执行的次数尚未纳入，包含访存、系统指令和复杂控制流的块继续使用既有翻译。通用跨块寄存器分配与 Windows 热点覆盖率仍待后续工作。启用 Henge 的 `stats` 输出后，`aurora-tiered` 行提供各层排队、发射、发布数、拒绝数、过期数和编译线程累计耗时计数。

已暂停真机验证。TCG 差分、权限和异常行为、原子与多核一致性、单核与多核性能、访存、Windows 与应用启动、功耗和持续运行性能均待测。后台编译的覆盖率和收益以开关启停的同设备 A/B 为准。

Android ARM64 原生引擎已编译，实验 APK 已打包并验证 Debug v2 签名。上一版引擎保留在 `build/aurora-native/page8-ffdb8648f0-sr0so4az/previous-arm-engine.so`。

| 产物 | SHA-256 |
|---|---|
| `out/AuroraJIT-Henge-Tiered-TPM2-ffdb8648f0.apk` | `c74e5e5270cee48a7bd7f851ee5cfedc018d29cc52dbb1aeb8082f9488dc522d` |
| 带图形开关的 `out/AuroraJIT-Henge-Tiered-UI-ffdb8648f0.apk` | `5f9c82db066d5e819bf0d9a25d6dd8f49c887763bbf2ff4987741562c5a604cb` |
| APK 内 `libqemu-system-aarch64.so` | `9d20b0695e04feec43b01fe06e7e86f03da1c46916bc36e9d8837f8f91a5fa15` |
