# Neptune 在 Adreno 750 上的局部遮罩修复

魅族 21，Windows 11 ARM64，Neptune，Android Headless DXVK，Turnip Adreno 750。测试日期为 2026-12-29（构建机本地时间）。

## 现象与处理

锁屏时间和日期被白块遮盖，任务管理器的文字、图标和窗口边缘有斜切三角形或异常颜色。捕获应用交给 DWM 之前的 A8 遮罩时，矩形内已经出现实心三角形。对照绘制的六个顶点和变换常量后，发现 Direct2D 的一对着色器（`vs.c6f3`、`fs.b413`）通过 Float16 传递颜色。单独切换任务管理器的渲染库后，窗口内部先恢复，仍用旧库的任务栏和阴影继续异常。

`tests/aurorajit/build-android-neptune-dxvk.sh` 在 Android Headless 构建使用 Turnip 时关闭 DXVK 的 `Supports16BitArithmetic`，让最低精度浮点和整数运算使用 32 位。所有绘制仍在 GPU 上执行。保留原来的 A8 格式和共享纹理路径。该设置作用于这条路径下的所有最低精度着色器，其他设备和性能影响尚未评估。仅在对照进程中设置 `AURORA_NEPTUNE_NATIVE_MIN16=1` 可以恢复原生精度。

| 修复前 | 修复后 |
| --- | --- |
| ![时间被白色三角形遮盖](neptune-turnip-lock-before.png) | ![时间和日期完整显示](neptune-turnip-lock-after.png) |

修复版冷启动后检查了锁屏、登录界面、桌面、开始菜单、任务栏、任务管理器进程页及性能页。在客机输出和手机 X11 预览中均未再看到上述遮挡、斜切或洋红色阴影。渲染日志确认物理设备为 Turnip Adreno 750，并出现 `promoting Turnip minimum precision shaders to 32 bits`。仍有 `rutabaga_cmd_context_destroy` 报告 `invalid context id`，本次没有观察到它导致上述显示异常。

![任务管理器性能页、窗口边缘和任务栏](neptune-turnip-taskmgr.png)

## 独立像素测试

`neptune_mask_probe.cpp` 用 192 次六顶点绘制在 512 × 384 的共享 A8 目标上生成交替透明和不透明的矩形，并逐像素读回。矩形之间留一行灰色分隔线。使用与实测着色器一致的 Shader Model 4.0 和 `min10float`。检查 SPIR-V 可见，原生模式下顶点和片元着色器之间使用 Float16，默认修复版使用 Float32。早期用 `min16float` 和 Shader Model 5.0 的样例在两组中都生成 Float32，不能作为对照。

| 最终源码复测 | 原生模式矩形内错误像素 / 184,320 | 默认修复版矩形内错误像素 / 184,320 | 两组分隔线错误像素 / 12,288 |
| --- | ---: | ---: | ---: |
| 1 | 105,802 | 0 | 0 |
| 2 | 100,147 | 0 | 0 |
| 3 | 123,034 | 0 | 0 |

在仓库根目录用 WSL 运行 `bash tests/aurorajit/build-android-neptune-dxvk.sh` 构建 ARM64 探针。手机需安装对应 Neptune 实验版 APK。以下命令在 Windows PowerShell 中运行，默认使用唯一连接的 ADB 设备。返回值 0 表示通过，1 表示像素错误，2 表示测试初始化或读回失败。

```powershell
python tests/aurorajit/compile_neptune_mask.py
$lib = (adb shell pm path com.pxkf.qodroid.aurorajit).Trim().Replace("package:","").Replace("base.apk","lib/arm64")
$dir = "/data/local/tmp/neptune-mask-$([guid]::NewGuid().ToString('N'))"
adb shell mkdir -p $dir
Push-Location build/venus-lab/neptune
adb push neptune-mask-probe mask-vs.dxbc mask-ps.dxbc "$dir/"
Pop-Location
adb shell chmod 755 "$dir/neptune-mask-probe"
foreach ($mode in 1,0) {
    adb shell mkdir -p "$dir/$mode"
    adb shell env XDG_CACHE_HOME=$dir/$mode LD_LIBRARY_PATH=$lib AURORA_VENUS_DRIVER_PATH=$lib/libturnip.so DXVK_WSI_DRIVER=Headless DXVK_LOG_PATH=$dir/$mode AURORA_NEPTUNE_NATIVE_MIN16=$mode $dir/neptune-mask-probe $lib/libdxvk_d3d11.so $dir/mask-vs.dxbc $dir/mask-ps.dxbc
    Write-Output "native=$mode exit=$LASTEXITCODE"
}
```

本地调试包和已安装 APK 的 SHA-256 均为 `a8307fb569cb914451537801291ce93d7421f83b8fcb0dcc29077845fe4db828`。
