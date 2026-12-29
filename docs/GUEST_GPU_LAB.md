# Windows ARM64 → Android Vulkan 绘制实验

## 当前图形链路

- 项目使用 QEMU 11.1.3 和 HengE 引擎。Windows ARM64 的自动显卡配置使用 ramfb。固件把客户机帧缓冲地址交给 QEMU，ramfb 给显示监听器提供软件渲染完毕的像素。Pixman 和 VNC 编码路径处理这些像素，普通显示也可通过 X11 客户端。QEMU 是应用启动的子进程。
- 现有 Android Vulkan present 在支持的设备上导入 AHardwareBuffer，并在 Android Surface 上采样显示。它接收像素，客户机的 DWM 和应用渲染仍由客户机驱动决定。此前的 Win11 诊断使用 ramfb。当前样机和来宾安装未连接，无法重新读取该客机的驱动状态。
- 当前 Android QEMU 构建没有链接 rutabaga 或 virglrenderer 的 3D 后端。后续接入 VirtIO-GPU 3D 时可复用 QEMU 的 PCI 设备、VirtQueue、能力协商和 fences。Venus 路径还要求主客机具备资源 blob 和匹配的驱动支持。[QEMU VirtIO-GPU](https://www.qemu.org/docs/master/system/devices/virtio/virtio-gpu.html) · [Mesa Venus](https://docs.mesa3d.org/drivers/venus.html)
- gfxstream 的 Apache-2.0 项目是后续转发候选。还需实证 Windows ARM64 ICD 及 Android 主机的构建和内存导入。virtio-win 的 viogpu 可用于评估显示输出，DWM 的 3D 加速需要额外的渲染驱动。DXVK 依赖来宾能访问所需 Vulkan 能力。本原型只链接 Android NDK Vulkan loader，未引入这些组件的源码或二进制。[gfxstream](https://github.com/google/gfxstream) · [virtio-win viogpu](https://github.com/virtio-win/kvm-guest-drivers-windows/tree/master/viogpu) · [DXVK 驱动要求](https://github.com/doitsujin/dxvk/wiki/Driver-support)

## 第一阶段实现

Windows ARM64 客户端生成每帧的顶点、UV、颜色和纹理数据，使用 QEMU SLIRP 的客户机到主机链路把批次发到 Android 的 IPv4 回环端口。使用标准 `10.0.2.2` 主机地址且启用来宾网卡。早期验证复用现有用户态网络，后续再用 VirtQueue 替换这个传输。 [QEMU 用户态网络](https://www.qemu.org/docs/master/system/devices/net.html)

Android 调试 Activity 的专用线程收包、校验并调用 Vulkan。仅选择有 Vulkan 图形和呈现队列的硬件 GPU。每个批次支持清屏和最多 64 个三角形，纹理是客户机给出的 2×2 RGBA texel，通过 push constants 传到片元着色器。客户机侧负责计算旋转和立方体面朝向，GPU 执行插值、光栅化和纹理取样。两组提交 fence 和按交换链图像分配的 present semaphore 用于复用资源。每帧处理最多一个待确认批次。关闭调试窗口会关闭连接并释放渲染器。

- Android 端入口是 `app/src/debug/.../gpu/GuestGpuLabActivity.kt`，仅调试清单注册并用 Android 的 `DUMP` 权限限制外部启动。服务绑定 `127.0.0.1`，会话用 128 位随机令牌验证。CPU 端限制报文版本、序号、绘制数、浮点范围和长度。
- `build-tools/aurora_vulkan.c` 复用 Surface、交换链和 Vulkan 初始化，增加独立的绘制 pipeline。着色器由 `build-tools/CMakeLists.txt` 构建。
- `tests/aurorajit/windows/guest_gpu.c` 通过 Winsock 发送批次，严格核对每个确认序号。Windows ARM64 构建使用 `build_guest_gpu.py`。

协议 v1 前置 16 字节令牌。每帧包含五个 32 位头字段，依次为 `QGPU` magic、版本、递增序号、RGBA 清屏颜色和三角形数。颜色按 RGBA 字节排列，其余头字段为大端。每个三角形占 112 字节，小端 float32 的三组 `x,y,u,v` 和三组 RGBA，最后四个 RGBA texel。主机成功提交呈现时返回该序号，大端。这个确认用于传输反压，实际屏幕呈现时刻需另测。

## 构建与真机核验

```powershell
python tests/aurorajit/windows/build_guest_gpu.py build/guest_gpu.exe --llvm-bin 'C:/Program Files/LLVM/bin'
.\gradlew.bat -PauroraLab=true :app:assembleDebug
```

可在 WSL 离线检查客机发送的 1,200 帧和分片 ACK。该检查使用模拟 Winsock，
只验证协议及几何数据。

```bash
cc -O2 -Wall -Wextra -Werror tests/aurorajit/windows/guest_gpu_wire_check.c -o /tmp/aurora-guest-gpu-wire
/tmp/aurora-guest-gpu-wire
```

将 `guest_gpu.exe` 放入能联网的 Windows ARM64 测试客机。可先在宿主 PowerShell 生成一个测试会话令牌并记录下来。在来宾执行客户端，随后用 ADB 打开 Android GPU 窗口。客户端会尝试等待连接。

```powershell
$gpuToken = [Guid]::NewGuid().ToString('N')
$gpuToken
adb shell am start -n com.pxkf.qodroid.aurorajit/com.pxkf.qodroid.gpu.GuestGpuLabActivity --es token $gpuToken
adb logcat -s AuroraVulkan
```

来宾命令行使用 `guest_gpu.exe <令牌>`。预期看到两种清屏颜色、旋转且换色的三角形、旋转且换纹理的立方体。让客户端完整发送 1,200 帧并取得逐帧确认。用 `AuroraVulkan` 日志核对实际物理设备名称和 Vulkan 版本，用屏幕录制核对各阶段视觉变化。需要 GPU 耗时时开启下文的性能采集。

这个实验尚未实现 Vulkan ICD、WDDM、DXVK 或 GPU 共享资源映射。当前传输和纹理为验证阶段，DWM 和普通 Windows 应用的 3D 加速需要后续的来宾驱动验证。

## 性能采集

重新构建实验 APK 和客机客户端。用附加参数 `--ez profile true` 启动上面的 Android 实验窗口，即可采集分段数据。每个有效会话结束后，应用把最近一轮数据写到私有目录。实际呈现计时是否可用，以初始化日志和导出的记录数为准。

在 Windows ARM64 客机中使用以下模式之一。每次只运行一条，使用同一令牌启动对应的 Android 会话。

```powershell
$gpuToken = Read-Host '输入本轮 Android 窗口令牌'
.\guest_gpu.exe $gpuToken throughput cube > guest-throughput.csv
.\guest_gpu.exe $gpuToken 30hz cube > guest-30hz.csv
.\guest_gpu.exe $gpuToken 60hz cube > guest-60hz.csv
```

可把 `cube` 改为 `clear` 或 `triangle`。性能模式预热 10 秒，采集随后 60 秒。吞吐模式保持单帧在途。定频模式跳过已经错过的发送时隙。原有只传令牌的命令仍运行 1,200 帧演示。客机 CSV 紧跟连接提示，记录 QPC 频率和每帧构帧、ACK RTT、节奏等待的 tick 数。将 tick 差除以 QPC 频率可得秒数。

从主机导出 Android CSV。Windows PowerShell 可用 cmd 的二进制原样重定向，以保留 UTF-8。

```powershell
cmd.exe /d /c 'adb exec-out run-as com.pxkf.qodroid.aurorajit cat files/guest-gpu-lab.csv > android-gpu.csv'
```

CSV 的第一段记录读头、载荷、JNI、ACK 写入和 Vulkan 调用耗时，第二段记录显示引擎返回的呈现时间。GPU 查询返回已完成槽位的结果，请按 `gpu_sequence` 关联，空字段表示该行没有已完成查询。关闭会话时最后几帧的 GPU 或显示数据可能尚未返回。Windows 客机的测量区间按已输出的序号与 Android CSV 对齐。Android 记录也覆盖预热。不同端的时钟各自计算时间差。

可以通过 `--ez reuse_payload true` 测试复用会话接收缓冲。默认每帧独立分配，便于 A/B。对照时保持负载、采样开关、分辨率和刷新率一致。

### 无客机时验证 Android 链路

在 AuroraVM-fork 根目录运行以下命令。它会重启调试应用，确保没有运行中的虚拟机。脚本通过自动分配的 ADB 转发端口发送同样格式的绘制命令，检查 64、1、0 个三角形交替提交，以及无效输入后重连。该链路的 RTT 包含 ADB 转发开销。

```powershell
python tests/aurorajit/guest_gpu_smoke.py build/gpu-smoke-baseline.csv
python tests/aurorajit/guest_gpu_smoke.py build/gpu-smoke-reuse.csv --reuse-payload
```

驱动兼容性和候选后端的验证步骤见 [GPU 加速专项方案](GPU_ACCELERATION_PLAN.md)。

Windows 11 ARM64 诊断桌面经 NetKVM 和 SLIRP 向魅族 21 提交了 1,200 帧，Android 导出了 GPU 与呈现计时。标准 Windows API 探针结果见同一份记录。[Windows 联调记录](benchmarks/2026-12-27-win11-arm64-gpu-e2e.md)
