# r0047 Android ARM64 CPU 性能优化与验证

2026-12-27。魅族 21，SM8650，Android 16，8 个核心在线。原生引擎为 QEMU 11.1.3 Android ARM64，构建标识 `henge-11.1.3-c1d3fd9ff5`。Windows ARM64 实验包通常使用 HengE，它与 QEMU TCG 是不同的翻译后端。

## CPU 执行路径与改动

- 启动链经 Android 设置、QEMU 参数生成、加速器初始化，再为来宾 vCPU 创建宿主线程。HengE 在宿主 ARM64 上生成 ARM64 代码，热路径使用分派缓存与直接链，访存和异常通过现有 MMU、设备模型及慢路径。MTTCG 使用独立的 `thread=multi` 与 `tb-size` 参数。QMP 实测 MTTCG 的 8 个 vCPU 有 8 个不同线程 ID，HengE 的 2 个及 4 个 vCPU 也各有独立线程。线程独立本身无法量化并行效率或 BQL 等待。
- [历史 Windows 桌面采样](2026-12-26-desktop-jit-publish.md) 的切窗热点包括 `run_loop` 7.46%、`__clear_cache` 6.26%、`hv_xjump_thunk` 5.19%、`hv_mmu_walk` 3.81% 和 `getenv` 1.32%。这些是旧引擎的采样点占比。r0047 把分派、异常、GIC、定时器及 WFI 的诊断环境变量查询移至初始化。新计数只在启用引擎统计时记录初次 TB 分派探测，重试探测各自计数，直接链和生成代码内 IJC 命中绕过该计数。
- Android 状态页显示宿主频率、最大频率、CPU Capacity、热状态、建议 vCPU 数和逐线程利用率。内核缺值时显示未报告。状态页使用可读的内核频率接口，驱动可能只提供策略频率。来宾指令速率沿用基本块入口估算。TB 计数与缓存使用量来自引擎统计。WinPE 应用 UID 测试的一次末段样本记录 9,573,372 次分派命中和 790,972 次未命中，约 92.4%，容量 512 MiB，容量触发整体刷新为 0 次。
- App 已移除向 SMBIOS 同时填入宿主峰值的逻辑。固定 QEMU 源码的 Type 4 默认值是 2,000 MHz。检查了 `virt` 的 CPU 模型、ACPI 生成代码、SMBIOS、AAVMF 引导链及计时接口。项目内未找到对应的 2.4 GHz 性能上限，Windows 任务管理器该数字的具体来源待来宾导表验证。HengE 的 24 MHz 虚拟计数器及虚拟时钟维持原设定。魅族 21 的内核报告峰值按核心组为 2.2656、2.9568、3.1488 和 3.3024 GHz，Capacity 分别为 379、867、923 和 1024。这些是 CPU 拓扑参数，持续高频收益尚无对照数据。
- `VncClient` 的 Raw 矩形解码复用缓冲区视图，沿用已有的脏矩形更新。已有独立 NVMe 队列线程及按 CQ 分派的块 I/O worker 继续可用。寄存器映射、跨页链、TLBI、异步分层 JIT 和 MMU 实验保留其现有控制。当前采样支持继续定位间接跳转、JIT 发布与访存成本。NZCV、NEON、内存顺序、权限语义、BQL 结构和设备中断路径没有新增实验性改写。
- 原生构建采用项目的 NDK r27c、Clang、Meson 及现有 `-O3 -fno-semantic-interposition` 构建参数。依赖构建保留各自参数。App 产物为可安装的 Debug 实验包。ThinLTO、PGO、特定 SoC ISA 和函数布局实验缺少本轮对照数据，生产构建参数沿用原配置。

## App 设置和回退

在 **QEMU 硬件参数 → 性能 → CPU 性能模式** 选择节能、均衡、高性能或极致性能，重启虚拟机应用。节能关闭本模式的 ADPF 性能请求，缓存使用 256 MiB。均衡采用 Android 调度。高性能可优先把独立 vCPU 放到快核，极致性能可将主循环放到余下核心。显式选满宿主允许的核心时交回 Android 调度。Windows ARM64 可选 2、4、6、8 核等档位，状态页建议值为宿主留出余量。

均衡和性能模式依据启动时可用内存、来宾内存及宿主保留量选择 256、512 或 1024 MiB，显式设置优先。HengE 在 vCPU 有效工作时提交 ADPF 时长报告。按键或鼠标按下可请求最多 750 ms 的加强，空闲回落，中度热状态放宽，重度停止。系统控制调频和热保护。纯 TCG 当前采用自动缓存策略，加速器的线程模式遵从已有参数。

测试包可在 `files/henge-debug.conf` 设置 `HV_ADPF_VCPU=0`、`HV_ADPF_INTERACTION=0`、`HV_VCPU_PIN=off`、`HV_TB_LOOKUP_STATS=0` 或 `HV_TRACE_ENV_LIVE=1`。重启 VM 后分别关闭性能请求、输入增强、绑核或计数，或恢复实时环境查询。原有 r0045 测试包可供整包回退。

## 魅族 21 对照数据

r0045 对 r0047，HengE 独立引擎夹具，ADB shell UID，ADPF 关闭，JIT 配置 256 MiB。相同输入及每线程 1,000 万次迭代，每种组合交替顺序执行 5 次。表中为 `guest_ns` 的中位数折算成毫秒，吞吐变化按旧耗时除以新耗时再减 1。各组开始时可读 CPU 热区最大值在 37.7–46.1 °C。测试未固定快核，短任务重复间有波动。

| 工作负载 | vCPU | r0045 ms | r0047 ms | 同负载吞吐变化 |
| --- | ---: | ---: | ---: | ---: |
| 计算 | 1 | 13.36 | 14.05 | −4.9% |
| 并行计算 | 2 | 44.59 | 44.35 | +0.5% |
| 并行计算 | 4 | 51.48 | 47.66 | +8.0% |
| 并行计算 | 6 | 48.72 | 55.73 | −12.6% |
| 并行计算 | 8 | 47.38 | 47.01 | +0.8% |
| 并行访存 | 2 | 79.22 | 82.50 | −4.0% |
| 并行访存 | 4 | 83.04 | 82.74 | +0.4% |
| 并行访存 | 6 | 87.06 | 88.37 | −1.5% |
| 并行访存 | 8 | 88.24 | 104.70 | −15.7% |

三种缓存容量均通过页表转换、TLBI、PAN、权限异常、SMC 及跨页链 SMC 回归。r0047 的 4 vCPU 小夹具每档运行 3 次，256/512/1024 MiB 的计算中位数分别为 40.37/32.16/46.20 ms，访存为 73.08/80.35/87.23 ms。该夹具只反复执行少量代码，三档测试顺序固定。数据不足以判断 Windows 下大缓存的长期收益。

## 构建及系统验证

- `:app:testDebugUnitTest` 474 项通过，`:app:assembleDebug` 成功，APK v2 签名通过。安卓版 QEMU ELF、APK 内 ARM64 引擎和手机上安装的引擎 SHA-256 均为 `9274cb72f1bc622c88c8133864910ff0a9a6d9fa019d56b17adfcb05de82fec7`。
- WSL 原生交叉编译成功。QEMU 用户态 ARM64 执行和安卓真机夹具通过 MMU、TLBI、PAN、SMC、跨页链、WFI 唤醒请求、计数器、边界访问及 2/4/6/8 vCPU 计算与内存回归。WSL 还验证了关闭新计数及恢复实时环境查询。
- WinPE 只读引导介质、独立 UEFI 变量和 2 vCPU/2 GiB，ADB shell 冒烟运行在 55.41–59.17 秒出现 READY。已安装 APK 的引擎通过应用 UID 冒烟运行在 50.92–55.17 秒出现 READY，两个 vCPU 均建立 ADPF 会话，系统接受实际时长报告。两次运行的 UID、性能请求、JIT 大小与测试起点有差异，时间仅用于记录启动完成。交互增强、实际调频效果和热保护回落仍需同条件对照。
- 完整 Windows 11 ARM64 使用独立 QCOW2 写入层启动。QMP 确认原始磁盘及其文件块节点为只读。4 vCPU、4 GiB、512 MiB JIT、ADB shell UID、ADPF 关闭。第 108.61 秒捕获到锁屏，后续到达密码提示。另一张实验 raw 镜像只到达 UEFI Shell。登录后的空闲、资源管理器和设置启动、输入延迟及持续性能待验证。

### 完整 Windows 启动的缓存占用

用同一只读 backing、每次新建的差分盘和独立 UEFI 变量依次跑 512、1024、256 MiB。4 vCPU、4 GiB 来宾 RAM、ADB shell UID、ADPF 关闭。下表的刷新总数和最大 RSS 取引擎日志的前 140 秒，锁屏取 QMP 首张确认截图。512 MiB 起跑未记录 CPU 热区温度，1024 MiB 和 256 MiB 分别为 38.9 °C 和 42.0 °C。

| JIT 档位 | 到锁屏首张截图 s | 容量触发整体刷新次数 | 首次容量刷新 s | 最大样本进程 RSS MiB |
| ---: | ---: | ---: | ---: | ---: |
| 256 MiB | 119.88 | 4 | 77 | 5,023 |
| 512 MiB | 108.61 | 1 | 97 | 5,713 |
| 1024 MiB | 120.62 | 0 | — | 6,122 |

3 个档位均启动到锁屏。1024 MiB 在本组采样内消除了容量刷新，最大样本 RSS 比 512 MiB 多 409 MiB。每档仅一轮，温度和调度不同，启动时间不足以判断缓存排序。刷新次数及 RSS 展示了动态缓存策略所需的容量与内存取舍。


单核 +30%、多核 +50%、Windows 桌面空闲 CPU 低于 10%、持续性能和桌面交互收益均需整机复测。本轮覆盖的是调度与可观测性、引擎与 App 功能以及独立短负载。测试包为 `build/AuroraVM-2.0.7-AuroraJIT-r0047-CpuPerf-Test.apk`，SHA-256 `f1f5f2c63f6c506a0611be7caa86672e449e23348a1866592a008ca12a44711e`。

## 本轮文件

以下 App 路径以 `app/src/main/java/com/pxkf/qodroid/` 为基准。

| 区域 | 文件 |
| --- | --- |
| App 参数与设置 | `data/repository/SettingsRepository.kt`、`engine/QemuCpuPerformance.kt`、`engine/QemuEngine.kt`、`ui/screens/qemu/QemuSettingsScreen.kt`、`ui/screens/qemu/QemuSettingsViewModel.kt` |
| 状态、拓扑与显示 | `engine/HengeStats.kt`、`util/QemuCpuTopology.kt`、`util/QemuThreadSampler.kt`、`ui/screens/status/StatusScreen.kt`、`ui/screens/status/StatusViewModel.kt`、`x11/VncClient.kt` |
| 界面资源和包 | `app/src/main/res/values/strings.xml`、`app/src/main/res/values-zh/strings.xml`、`app/build.gradle.kts`、`app/src/main/jniLibs/arm64-v8a/libqemu-system-aarch64.so` |
| 原生补丁和构建 | `build-tools/aurorajit/0046-aurora-dispatch-diagnostics.patch`、`build-tools/aurorajit/0047-aurora-adpf-modes.patch`、`build-tools/prepare-aurora-native.py` |
| 回归和夹具 | `QemuCpuPerformanceTest.kt`、`QemuCpuTopologyTest.kt`、`QemuThreadSamplerTest.kt`、`tests/aurorajit/bench.c`、`tests/aurorajit/build.py`、`tests/aurorajit/build_linux.py` |

