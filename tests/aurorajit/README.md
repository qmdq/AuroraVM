# AuroraJIT ARM64 真机复测

完整桌面系统使用[独立的部署说明](windows/README.md)。已安装 v8 实验 APK 并完成配置的手机可以直接使用 `python tests/aurorajit/desktop.py $serial start`。该命令启动应用并监测显示，监测结束后不会关机。WinPE 命令只用于验证预安装环境。

## 快速验证 WinPE

在 fork 根目录使用 Windows PowerShell、Python 3.10+、已获授权的 ADB 和一台 ARM64 手机。指定真机序列号，避免误用模拟器。脚本默认读取手机 `/sdcard/Download/AuroraVM-Win11-ARM64-PE.img`，只读加载，使用临时 UEFI 变量。不会挂载用户已有系统盘。默认使用 2 vCPU 和 2048 MiB，另需足够的宿主可用内存。执行同一引擎的测试不要并发，以免共享手机临时目录。

```powershell
adb devices -l
$serial = '替换为设备序列号'
python tests/aurorajit/windows_boot.py $serial --require-ready
```

脚本推送本地 ARM64 ELF，用 QMP 采样，检测到就绪后退出。截图和时间在 `build/windows/<时间>/ready.png` 和 `ready.json`。检测器匹配当前中文 WinPE 的固定字体与 1280×720 帧。更换显示模式、语言或字体可能需要人工复核。若本地 `build/windows` 内存在同名镜像，脚本比对手机和电脑的 SHA-256。测试使用 adb shell。用下面的独立冒烟测试验证 APK 自身的 UID。

```powershell
$stock = (Get-ChildItem 'build/aurora-native/henge-android-*/native-build/q-henge' | Sort-Object LastWriteTime -Descending | Select-Object -First 1).FullName
python tests/aurorajit/windows_boot.py $serial $stock --require-ready
python tests/aurorajit/system_smoke.py $serial --linux
```

可在应用内配置一台新 ARM64 UEFI 虚拟机，使用 Henge、cortex-a53、ramfb，将测试镜像的副本作为 RAW USB 启动盘。已实测的路径是上面的无磁盘脚本。命令行显示 `AURORA_WINPE_ARM64_READY` 后可执行 `wpeutil shutdown`。WinPE 没有持久化桌面，重启会丢失 X 盘修改。

## 目录与构建

- `qemu-henge` 为锁定的上游子模块。补丁保存在 `build-tools/aurorajit`，按文件名前缀应用。
- `build-tools/build-wsl-native.sh` 负责交叉编译。普通实验配方仍沿用 `page8` 名称，补丁 SHA-256 区分版本。原始对照只应用 Android 链接兼容修正。
- `tests/aurorajit` 放汇编、独立引擎基准和整机测试。测试二进制不打进 APK。
- `build/aurora-native` 保存配方、引擎和校验和；`build/bench` 保存测量与火焰图；`build/windows` 保存本地测试盘和采集帧。均为可重建输出，清理整个 build 前应备份自用镜像。
- [实测记录](../../docs/benchmarks/2026-12-24/README.md)包含原始数据和已知局限。

在 Ubuntu WSL 里从项目根目录执行。需要已准备的 NDK r27c、固定版本 QEMU、交叉库与子项目缓存，详见构建脚本。默认不覆盖不同的已有引擎。确认已有引擎的 SHA-256 后可设置 `AURORA_REPLACE_SHA256` 让构建器先备份它。

```bash
AURORA_VARIANT=henge-android bash build-tools/build-wsl-native.sh
bash build-tools/build-wsl-native.sh
```

Windows 使用 JDK 21、Android SDK 36.1 和 NDK 27.1.12297006。配置 ANDROID_HOME 和 JAVA_HOME。若配套库缺失，使用本地校验过的 2.0.7 APK 补齐。需要本机标准 Android debug.keystore。

```powershell
python build-tools/stage-debug-assets.py ..\AuroraVM\out\qodroid-v2.0.7.apk
.\gradlew.bat --no-configuration-cache "-Porg.gradle.java.installations.paths=$env:JAVA_HOME" "-Pandroid.overridePathCheck=true" "-PauroraNdk=27.1.12297006" "-PauroraLab=true" :app:assembleDebug
python build-tools/test-install-aurora-native.py
adb -s $serial install -r app/build/outputs/apk/debug/app-debug.apk
python tests/aurorajit/build.py
python tests/aurorajit/run.py $serial
python tests/aurorajit/summarize.py
python tests/aurorajit/profile.py
```

微基准的 CPU 掩码针对 MEIZU 21，其他设备需按拓扑调整。运行会更新 `build/bench`。不要在移动 ELF 或重新编译后用旧样本生成火焰图。

比较原始 Henge、v7 和 v8 时，在构建和运行基准前设置 `$env:AURORA_BENCH='v8'`，输出在 `build/bench-v8`。独立的 race 程序用链接器包装函数控制解锁后的发帖时序。原版与 v7 应复现错误页序，v8 必须正确。计时、APK 和整机程序不包含这些包装函数。旧版 APK 冒烟测试另加 `--receipt poll-qalign-v7`。

stats-v9 引擎增加了客户机指令计数器。使用独立 ELF 验证时加 `--stats --receipt stats-v9`，脚本会启用 `-accel henge,stats=1` 并要求输出中出现 `aurora: guest-insns`。该计数是基本块入口估算，不是退休指令数。应用内可在“状态 → 引擎性能计数器”选择采样间隔并导出 JSON/CSV。

## 从自有 Windows 11 ARM64 ISO 重建

在 Linux 或 WSL 使用 7-Zip、wimtools、mtools、dosfstools、gdisk。输出必须为新文件，临时目录需至少 4 GiB。只修改临时提取的 boot.wim，保留原 ISO。文件时间戳和 GPT 标识符会导致重建后的镜像哈希变化。

```bash
bash tests/aurorajit/windows/make-winpe.sh /path/to/source.iso build/windows/AuroraVM-Win11-ARM64-PE.img
```

将生成的测试盘放入手机 Download 目录，与电脑上的版本保持一致。Windows 文件与镜像仅供本地验证，不进入源码仓库。
