# AuroraVM GPU 加速专项优化方案

2026-12-27 · 面向 Android ARM64 无 Root、无 KVM 的 QEMU/HengE 构建 · [返回总规划](AURORAVM_OPTIMIZATION_PLAN.md)

首轮实施完成调试包安装、分段计时和 Android 实机 A/B。Windows 11 ARM64 专用绘制随后通过 1,200 帧端到端验证。当前构建中的标准 D3D11 和 Vulkan 探针未取得手机 GPU。[首轮记录](benchmarks/2026-12-27-gpu-lab-profiling.md) · [Windows 联调记录](benchmarks/2026-12-27-win11-arm64-gpu-e2e.md)

2026-12-28，独立实验引擎接入 UTM viogpu-wddm v0.6、Venus、Neptune 和 Turnip。原版 ARM64 vkcube 在魅族 21 的 Adreno 750 上通过 180 和 900 帧测试。Windows D3D11 使用 VirtIO 硬件设备完成清屏和像素读回。Android 环回 VNC 已能输出 VirtIO 桌面和 vkcube 画面，局部颜色伪影和 AuroraVM 手机界面集成仍待完成。[Windows 实测](benchmarks/2026-12-28-venus-win11.md)

## 1. 决策摘要

**第一轮先完成魅族 21 上的 Vulkan 联调和分段计时，同时核查 Windows 11 ARM64 渲染驱动。暂缓在这台手机上全量移植 Venus。** 当前系统 Vulkan 驱动未枚举出 Mesa Android 路径要求的两项扩展。先在应用实际使用的驱动中复查，再决定是否投入后端移植。

| 希望改善的体验 | 验证对象 | 能证明的结果 |
| --- | --- | --- |
| 拖动窗口、滚动页面更流畅 | 现有 ramfb → VNC/MEMFD → Android 显示 | 像素传送和显示延迟改善。Windows 仍可能使用软件渲染 |
| 专用应用调用手机 GPU | guest_gpu.exe → QGPU v1 → Android Vulkan | 自定义绘制命令可在手机 GPU 上执行 |
| 普通 Windows 应用使用硬件 3D | 原生 ARM64 应用 → 客机图形驱动 → 匹配的虚拟设备和宿主后端 | 无需修改应用即可渲染。Vulkan、Direct3D、DWM 桌面合成分别验收 |

第一轮建议交付三件东西：一份带帧序号的真机报告、一张 Windows 驱动兼容表，以及一个有 A/B 结果支持的优化补丁。若缺少可靠差异，保留基线并记录排除的瓶颈。

## 2. 已核实的起点

以下是本次只读设备检查和离线测试的结果。未启动 Windows 客机，未安装驱动，未测得端到端 FPS 或加速比。

| 项目 | 本次观察 | 对方案的影响 |
| --- | --- | --- |
| 测试机 | MEIZU 21，SM8650，Android API 36，Adreno 750 | 第一台验证机，结果只适用于该驱动组合 |
| 应用 | 2.0.7-AuroraJIT-r0047-Test，系统可解析 GuestGpuLabActivity | 可从现有调试入口开始。仍需检查实际加载的原生库 |
| 物理设备 | Vulkan 1.3.128，driverVersion 原值 2150604843 | 后续按设备、驱动和构建归档，避免混入系统实例版本 |
| 计时 | 图形队列有效位 48，timestampPeriod 约 52.083 ns，枚举到 VK_GOOGLE_display_timing | 可尝试 GPU 时间戳和呈现时间采集，仍需检查运行时结果 |
| 外部资源 | 枚举到 VK_ANDROID_external_memory_android_hardware_buffer、VK_KHR_external_memory_fd、VK_EXT_queue_family_foreign | 继续测 AHardwareBuffer 导入。不同外部内存句柄的支持情况需分别验证 |
| Venus 缺口 | 系统枚举的 132 项设备扩展中未见 VK_EXT_external_memory_dma_buf 和 VK_EXT_image_drm_format_modifier | 当前无法按 [Mesa Android 要求](https://docs.mesa3d.org/drivers/venus.html) 直接认定可用 |
| 离线协议 | WSL 编译并运行 [guest_gpu_wire_check.c](../tests/aurorajit/windows/guest_gpu_wire_check.c)，1,200 帧及分片 ACK 校验通过 | 只覆盖模拟 Winsock、客户端构帧与应答处理，未覆盖 SLIRP、JNI 或 GPU |

### 复查设备能力

在 PowerShell 7 中执行。默认只连接一台设备，多机时为每条 adb 命令加 `-s <序列号>`。以 **devices 下的物理设备** 为准。

```powershell
$adb = 'D:/work/android/platform-tools/adb.exe'  # 本机 SDK 路径
& $adb devices -l
& $adb shell getprop ro.build.version.sdk
& $adb shell dumpsys package com.pxkf.qodroid.aurorajit | Select-String 'versionName'
& $adb shell cmd package resolve-activity --brief -n com.pxkf.qodroid.aurorajit/com.pxkf.qodroid.gpu.GuestGpuLabActivity
$vk = & $adb shell cmd gpu vkjson | Out-String | ConvertFrom-Json -AsHashtable
foreach ($d in $vk.devices) {
    $d.properties | Select-Object deviceName,apiVersion,driverVersion
    $d.properties.limits.timestampPeriod
    $d.queues | Select-Object queueFlags,timestampValidBits
    $d.extensions.extensionName | Sort-Object
}
```

应用内在选定物理设备后记录设备名、驱动版本、图形队列和扩展清单。若与系统查询不同，以实际加载的驱动重做判断。扩展齐全后仍要做内存导出、导入、同步、读回和销毁的最小测试。

## 3. P0 真机验证

### 3.1 先跑现有版本，不改协议

构建与命令见 [GPU 实验说明](GUEST_GPU_LAB.md)。APK、客户端和原生库按实际版本及 SHA-256 配对。不要把工作目录内的 r0041 GpuLab 包当成设备上的 r0047。

1. 用独立 Windows 11 ARM64 测试副本，确认 QEMU 用户态网络已开启，默认宿主地址为 `10.0.2.2:41987`。保留可正常启动的 ramfb 配置。
2. 在主机生成本轮令牌。把 ARM64 客户端放到客机，在客机命令行运行 `guest_gpu.exe <32位十六进制令牌>`，随即用同一令牌启动 Android 实验窗口。令牌只用于本轮，日志和截图脱敏。
3. 同时保存客户端退出码、Android 的 `AuroraVulkan` 日志和画面证据。日志应包含 `guest-draw` 与实际 GPU 名称。只看到 `present` 不能判定专用绘制通过。
4. 每轮两个周期，按下表核对。连续三轮均收到序号 1 至 1,200 的完整 ACK，画面正确，无崩溃、超时或设备丢失，才进入性能实验。录屏只用于功能核验，计时轮关闭录屏。

| ACK 序号 | 预期画面 | 每轮样本量 |
| --- | --- | ---: |
| 1–60、601–660 | 每段前后 30 帧使用不同清屏色 | 120 |
| 61–240、661–840 | 三角形旋转且颜色变化 | 360 |
| 241–600、841–1,200 | 立方体旋转且纹理变化 | 720 |

**关键偏差**：当前 [客户端](../tests/aurorajit/windows/guest_gpu.c) 每帧等待 ACK，再执行 `Sleep(16)`。一次循环还包括构帧、网络往返和宿主处理。直接用 1,200 除以总时间会混入主动休眠。Android 显示的 accepted FPS 也只统计成功确认的请求。

### 3.2 增加三个独立测量模式

以下模式和统计字段均为拟开发项。现有程序只支持演示流程。

| 模式 | 节奏 | 用途 |
| --- | --- | --- |
| 演示 | 保留逐帧 ACK 与 Sleep(16) | 复核兼容性和画面，作为原始对照 |
| 吞吐 | 去掉主动休眠，先固定单帧在途 | 测单帧往返、提交上限和背压。交换链仍可能受刷新率限制 |
| 交互 | 按固定截止时间发送，先测 30 Hz，再测 60 Hz | 检查按时显示比例、P95 帧间隔与排队。错过截止时间时不突发补发 |

功能测试沿用 1,200 帧。性能测试按场景独立运行，建议先预热 10 秒，再采集 60 秒。固定分辨率、刷新率、亮度、电源状态、客机 vCPU 和起始温度范围。保存实际刷新周期，避免把系统动态刷新当作渲染回退。

### 3.3 计时落点与数据口径

| 位置 | 拟改动 | 如何解释 |
| --- | --- | --- |
| [guest_gpu.c](../tests/aurorajit/windows/guest_gpu.c) 的 exchange | 用 QueryPerformanceCounter 记录构帧、发送至完整 ACK、实际休眠；同步更新 [LLVM 导入表](../tests/aurorajit/windows/build_guest_gpu.py) 和 mock | RTT 含宿主处理时间，不能直接称为网络延迟 |
| [GuestGpuLabActivity.kt](../app/src/debug/java/com/pxkf/qodroid/gpu/GuestGpuLabActivity.kt) 的 Session | 记录读头等待、读载荷、JNI、写 ACK；保留帧序号和三角形数 | 等待下一帧包含发送端节流，单列统计 |
| [aurora_vulkan.c](../build-tools/aurora_vulkan.c) 的 nativeDraw | 分开记录等待 fence、获取交换链图像、命令录制、队列提交、呈现调用耗时与返回码 | JNI 包含这些子阶段，汇总时避免重复相加 |
| GPU | 每个在途槽位分配首尾两个时间戳查询，等对应 fence 完成后取回上一轮数据，再重置复用 | 按有效位处理回绕，毫秒数为 tick 差 × timestampPeriod ÷ 1,000,000。避免为采样逐帧等待设备空闲 |
| 屏幕 | 运行时启用 VK_GOOGLE_display_timing，关联 presentID 和序号，异步读取历史记录 | 统计实际呈现间隔及覆盖率。缺记录时标记未知，可辅以系统帧轨迹；输入到屏幕延迟独立用高速录像核验 |

按非敏感的 run_id、交换链代次和帧序号关联。各端只计算本地时钟差，禁止直接相减客机和宿主的绝对时间。预分配采样区、批量导出并记录溢出数。先对比开关采样的开销。参考 [Khronos 时间戳示例](https://docs.vulkan.org/samples/latest/samples/api/timestamp_queries/README.html) 和 [显示计时扩展](https://docs.vulkan.org/refpages/latest/refpages/source/VK_GOOGLE_display_timing.html)。

## 4. P1 根据实测选择优化

按照首轮数据选择一项执行。保留原路径作为对照，每轮只改变一个变量。

| 观察到的现象 | 优先实验 | 通过条件与停止条件 |
| --- | --- | --- |
| 包头与载荷分开发送时 RTT 偏高 | 把 20 字节头和载荷合并为一次 send_all，继续处理部分发送，保持 v1 字节布局 | 用分片接收和旧客户端互通验证。RTT 无改善则不继续改传输 |
| 单帧在途导致 GPU 等待，宿主经常空闲 | 增加最多 2 帧在途的实验开关，按序号回收，断线清空，限制排队深度 | 对照相同发送节奏。吞吐上升但显示 P95 变差时退回 1 帧 |
| 分配或 GC 对应长帧 | 会话复用最大 7,168 字节载荷缓冲，JNI 显式传有效长度并验证上限 | 测 64 → 1 → 0 三角形切换，禁止把缓冲容量当绘制长度 |
| 录制时间随绘制数增长 | 增加 1、12、64 三角形固定压力场景。将逐三角形 push constants 和 draw 与批量顶点绘制对比 | 每个在途槽独立管理缓冲，保留 UV、颜色、纹理、遮挡顺序。收益仅在压力场景出现时不默认启用 |
| 获取交换链图像耗时高，GPU 执行短 | 对照实际刷新周期、呈现时间和发送节奏 | 若已稳定按目标刷新，停止提高队列深度 |
| 只有 Windows 桌面卡顿 | 走 [桌面显示路径](benchmarks/2026-12-26-android-gpu-present.md)，分测脏区、解码、AHB 拷贝和显示 | 固定拖窗与滚动回放。单独记录桌面限帧策略，禁止用专用客户端数据替代 |

### 故障恢复是启用前提

- 启动、旋转或 Surface 重建、前后台切换、网络断开与重连各做 10 次。触发交换链失效后停止旧代提交，重新创建有效资源，记录恢复首帧时间。
- 对 `VK_ERROR_OUT_OF_DATE_KHR` 进入重建流程，对 `VK_SUBOPTIMAL_KHR` 记录并择机重建。围栏重置后提交失败时废弃该槽或重建会话，避免后续等待永远不会完成的围栏。
- 令牌错误、重复序号、超长报文、非有限浮点数或中途断开时，应拒绝异常帧、释放资源并允许新会话。保留 debug 限定、回环监听和 DUMP 权限。
- 桌面 Vulkan Direct 路径初始化失败可能黑屏。提供显式切回已验证显示配置的入口，复测冷启动。实验窗口失败只终止该会话，不改用户虚拟机的默认显卡。

## 5. Windows 11 ARM64 驱动可行性

### 5.1 选型与停止条件

| 候选 | 现有证据 | 本项目下一步 | 决策 |
| --- | --- | --- | --- |
| virtio-win 的 viogpudo | [Win11 ARM64 打包清单](https://github.com/virtio-win/kvm-guest-drivers-windows/blob/master/win11_arm64.ddf) 列出 SYS、INF、CAT。[驱动模板](https://github.com/virtio-win/kvm-guest-drivers-windows/blob/master/viogpu/viogpudo/viogpudo.inx) 标识 DOD 显示控制器 | 确认可获得的包、架构、签名及 PCI ID。测试分辨率切换、重启和恢复 | **先做显示验证**。仅安装成功不计 3D |
| Yttrium + Venus | [发布记录](https://github.com/arehnman/yttrium-virtio-gpu/releases) 有 ARM 构建线索。[项目说明](https://github.com/arehnman/yttrium-virtio-gpu) 将其列为 Alpha，使用 WDDM 内核驱动与 Mesa 用户态驱动，参考验证平台为 x64 | 核实同一版本 ARM64 KMD、UMD、Vulkan ICD 及签名。宿主先验证 Mesa 所需扩展与资源共享 | **优先做驱动审查**。本机缺两项扩展，暂缓标准 Venus 整链开发 |
| gfxstream + rutabaga | [gfxstream](https://github.com/google/gfxstream) 提供图形命令转发组件，[QEMU](https://www.qemu.org/docs/master/system/devices/virtio/virtio-gpu.html) 提供 rutabaga 接口 | 分别证明 Windows ARM64 客户端驱动可用、Android 宿主可构建且能创建上下文。核对 capset 和同步协议 | **备选**。无法确认匹配的客机驱动时，只保留调研 |
| 现有 QGPU v1 | 客户端发送有限的三角形和纹理数据，Android 原生层执行 Vulkan 命令 | 用于验证通信、渲染及性能工具。若需支持自有应用，再评估受限绘制接口 | **近期主线**。不能作为通用 Vulkan ICD 或 DWM 驱动交付 |

[此前的可行性记录](benchmarks/2026-12-26-gpu3d-feasibility.md) 列出了 Android 交叉构建缺口。建议把驱动和宿主能力核查提前到依赖移植之前。Virglrenderer/Venus 与 rutabaga/gfxstream 分支各自验证，无需先把两个后端都编入同一个安装包。

### 5.2 最小验证顺序

**A. 清点驱动包和设备。** 在可丢弃的测试副本中先记录 ramfb 基线，再在独立配置里启用待测 VirtIO GPU。按实际设备 ID 对照 INF。Windows 的 x64 应用模拟无法代替原生 ARM64 内核驱动，见 [Microsoft 的架构说明](https://learn.microsoft.com/en-us/windows/arm/apps-on-arm-x86-emulation)。检查 SYS、用户态 DLL 的 PE 架构、CAT 签名及文件覆盖范围，记录 Secure Boot 状态和分发许可。记录缺项，不为通过测试降低正式系统的签名要求。

```powershell
# 在 Windows ARM64 测试客机内采集，变更前后分别保存
Get-CimInstance Win32_OperatingSystem | Select-Object Version,BuildNumber,OSArchitecture
Get-PnpDevice -Class Display | Select-Object Status,FriendlyName,InstanceId
Get-CimInstance Win32_PnPSignedDriver |
    Where-Object DeviceClass -eq 'DISPLAY' |
    Select-Object DeviceName,DriverVersion,InfName,IsSigned,Signer
dxdiag /t "$env:TEMP\aurora-dxdiag.txt"
```

**B. 验证宿主最小后端。** 对 Venus，先检查 Android 所需三项扩展及外部资源测试。若仍缺项，换到满足条件的测试设备或另行验证兼容驱动，再投入交叉编译。对 gfxstream，先用 NDK 在应用权限下创建宿主渲染上下文。再分别核实实际 QEMU 二进制公开的设备、capset、blob、host-visible 映射及 fence 完成。可用 Linux ARM64 客机做对照，隔离宿主与 Windows 驱动问题。仅使用可信测试镜像，后端保持显式开关。

**C. 验证普通 ARM64 Vulkan 应用。** 在测试客机中使用原生 ARM64 的 Vulkan 工具查看 [Loader 与 ICD 加载情况](https://github.com/KhronosGroup/Vulkan-Loader/blob/main/docs/LoaderDriverInterface.md)。记录设备、队列、扩展和实际 DLL。运行未修改的窗口样例，再用独立离屏用例画固定色块并读回比对。同步核对宿主后端提交次数和 GPU 时间戳。关闭实验后端复测，排除软件渲染器或 Android 仅做最终合成造成的误判。

**D. 验证 Direct3D 和桌面。** 若候选包含原生 D3D 用户态驱动，单独跑 ARM64 D3D11 硬件设备样例，记录适配器、特性级别、实际后端和帧时间，排除 WARP。若选择翻译层，先核对对应进程架构和必需 Vulkan 特性。对 DWM 使用 Windows 图形跟踪确认合成任务所在适配器，并关联宿主提交。只通过 Vulkan 时，报告仅标记 Vulkan 通过。x64 模拟应用另设一组。

## 6. 实施顺序和交付标准

| 顺序 | 工作包 | 可交付成果 | 未通过时 |
| --- | --- | --- | --- |
| 1 | 实机联调和驱动清点，可并行开展 | 三轮功能记录、应用内扩展清单、驱动包兼容表 | 按连接、鉴权、设备创建、提交、呈现定位首个失败点 |
| 2 | 客机、JNI、GPU 和显示计时 | 三种模式的分场景数据及采样开销 | 无呈现时间时保留 RTT 和 GPU 数据，屏幕指标留空 |
| 3 | 单变量优化与稳定性测试 | 一份 A/B 报告、对应开关和恢复记录 | 无稳定收益则维持原路径 |
| 4 | 满足前置条件的通用 3D 路线 | 未修改应用、宿主执行和读回三类证据 | 缺失方明确到架构、扩展、驱动文件或后端能力 |

**建议验收阈值，尚未实测。** 先用相同配置重复测试估计波动，再做至少 5 对交替 A/B。提前选定场景与主指标，例如 60 Hz 交互下实际呈现间隔 P95，或固定场景的 CPU 录制耗时。至少 4 对同向、主指标中位数改善 ≥10% 且超过基线波动，其他关键延迟或持续吞吐恶化 ≤5%。跑满 20 分钟检查温升、内存趋势和末段表现。若基线已稳定达到显示目标，改以同帧率下 CPU 开销为主指标。画面错误、挂死、设备丢失或回退失败均阻止默认启用。

报告放入 `docs/benchmarks/`，保留原始 CSV 和日志的相对路径。记录设备、驱动、APK 与客户端哈希、镜像版本、分辨率、刷新率、前后温度、样本量、失败数和缺失原因。不得用 0 填补缺失的测量值。

| 轮次 / 场景 | 唯一变量 | ACK RTT P95 | GPU P50 / P95 | 实际呈现间隔 P95 / P99 | 呈现记录覆盖率 | CPU / 温升 | 正确性与回退 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A 基线 | 待定 | 待测 | 待测 | 待测 | 待测 | 待测 | 待测 |
| B 实验 | 待定 | 待测 | 待测 | 待测 | 待测 | 待测 | 待测 |

**第一轮结束时的决策**：若现有示例稳定且 Windows 驱动或宿主扩展仍缺失，发布范围限定为实验绘制和已验证的桌面显示改进。只有普通应用通过独立验证，才扩大对应 API 的支持范围。
