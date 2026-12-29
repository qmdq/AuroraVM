# GPU 实验计时与 Surface 修复

## 交付

- Android 实验包位于 `app/build/outputs/apk/debug/app-debug.apk`，包名 `com.pxkf.qodroid.aurorajit`。SHA-256 为 `0c72055b9eb151e42e1a43d495c37157b86bf23f89518904b823fdac38fea0e2`。
- Windows ARM64 客户端位于 `build/guest_gpu_profile.exe`。PE 头为 `IMAGE_FILE_MACHINE_ARM64`，SHA-256 为 `3ae8acfae09055898531bfc629b33193cefc42753ac728fd2029608bacdba2fc`。
- 调试 Activity 支持 `profile` 和 `reuse_payload` 两个布尔参数。复用缓冲默认关闭。支持的设备可分别记录 GPU 完成时间和显示时间。
- 客户端保留原有演示模式，增加吞吐、30 Hz、60 Hz 三种测量模式。现有 QGPU v1 帧布局和 ACK 保持兼容。

具体使用方式见 [GPU 实验说明](../GUEST_GPU_LAB.md)。优先级和发布条件见 [专项方案](../GPU_ACCELERATION_PLAN.md)。

## 首帧崩溃

初次实机尝试中，Android 进程在 `libvulkan.so` 的 `CreateAndroidSurfaceKHR` 内收到 SIGSEGV，客户端在首帧 ACK 前断开。符号化回溯指向共享的 `create_renderer`。原调用把 JNI 的 Surface 对象传到了创建信息指针的位置。修复后构造 `VkAndroidSurfaceCreateInfoKHR`，用已经从 Java Surface 获取的 `ANativeWindow` 设置 `window`，同时记录初始化失败码。该函数供实验绘制和桌面 Vulkan present 共用。

## 检查结果

| 检查 | 结果 |
| --- | --- |
| Android Gradle 调试构建 | 成功 |
| 魅族 21 覆盖安装 | 成功 |
| Windows ARM64 LLVM 构建 | 成功，PE 头确认 ARM64 |
| WSL Winsock 模拟 | 1,200 帧与分片 ACK 通过，60 Hz 计时模式通过，包含预热过滤 |
| 修复后 Android 帧测试 | 魅族 21 两组各确认 1,200 帧，Adreno 750 GPU 查询和显示时间均有记录 |
| 截屏像素核验 | 在合成输出中核对三角形 RGB (32, 192, 58) 和背景 RGB (25, 37, 56) |
| Windows 11 图形栈 | 客机完整链路待验证 |

## 魅族 21 单轮 A/B

Android 16，Adreno 750，驱动原值 2150604843，实验 Surface 2340 × 1027。主机通过 ADB 转发重复发送 64、1、0 三角形三种负载。两轮各有 1,198 个 GPU 时间戳结果，最后两个槽位的结果在结束时尚未回收。两组均验证拒绝错误令牌、超出三角形数量限制、NaN 顶点后可重新连线并绘制首帧。

| 组别 | 显示计时样本 | ACK RTT P95 | GPU P95 | JNI P95 | 获取交换链图像 P95 | 实际呈现间隔 P95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A 每帧独立缓冲 | 1,108 / 1,200 | 31.00 ms | 2.424 ms | 15.026 ms | 13.951 ms | 16.641 ms |
| B 复用会话缓冲 | 1,107 / 1,200 | 31.00 ms | 2.401 ms | 14.936 ms | 13.820 ms | 16.640 ms |

原始数据见 [A 组](../../build/gpu-smoke-baseline.csv) 和 [B 组](../../build/gpu-smoke-reuse.csv)。显示计时样本缺失时无法确认对应帧的呈现情况。每组仅一轮，ACK RTT 含 ADB 转发开销，且未控制起跑温度。获取交换链图像耗时的 P95 约为 14 ms，命令录制耗时的 P95 约为 0.9 ms。单轮数据显示缓冲复用差异很小，维持默认关闭。Windows 客机经 SLIRP 的往返延迟及持续性能待另测。

## 本地 Windows 驱动核查

本地 `build/phone-nic-virtio-win.iso` 的 `viogpudo/w11/ARM64` 提供版本 100.103.104.30200。INF 匹配 PCI `VEN_1AF4&DEV_1050`，SYS 的 PE 架构为 ARM64。CAT 的 Authenticode 状态为 Valid，签发者为 Microsoft Windows Hardware Compatibility Publisher。该包提供 DOD 显示驱动，安装、分辨率切换与恢复需要在 Windows 11 客机内验证。

已安装的 Android QEMU 二进制枚举到 `virtio-gpu-pci`、`virtio-gpu-device` 和 `ramfb`，可列出 `user` 网络后端。普通应用使用 Vulkan、Direct3D 或 DWM 加速仍需分别验证。标准 Venus 路线还受魅族 21 上两项设备扩展缺口限制。
