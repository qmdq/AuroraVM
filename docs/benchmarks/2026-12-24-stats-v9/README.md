# AuroraJIT stats-v9：客户机指令计数器与监控面板

本记录只描述 2026-12-24 新增的引擎计数器、应用内监控和构建身份。没有新的真机性能结论。

## 改动

- `build-tools/aurorajit/0016-aurorajit-guest-insns.patch` 在 HengE dispatcher 的基本块入口累计 `guest_insns` 和每个 vCPU 的 `guest_insns_n`。计数仅在 `-accel henge,stats=N` 开启时进行，关闭时不增加运行时工作。
- 引擎在原有 `stats` 块后新增一行：

  ```text
    aurora: guest-insns 45.5M/s (block-entry estimate) cpu0 20.0M/s cpu1 25.5M/s, indirect 12K/s, translate-wait 3K/s 1.5ms, translate 80.0 us
  ```

  `guest-insns` 是“基本块入口 × 块长度”的估算，不是退休指令数；发生异常或块内提前退出时可能高估。TLB 命中率、锁等待和上下文切换没有可用的引擎计数器，界面显示“未报告”，不推算假值。
- 执行收据从 `request-v8` 改为 `stats-v9`。AOT 版本未改变，因为翻译结果格式没有变化。
- 应用新增 `HengeStats.kt`：解析 `stats`、`refill`、`aurora`、`walks/s by caller` 和 `aot` 行，保留最近 60 个采样，支持 JSON/CSV 导出。
- “状态”页新增“引擎性能计数器”区：关闭/1 秒/2 秒/5 秒选择、客户机 MIPS 60 秒曲线、块入口、翻译速率与延迟、代码缓存、慢速访存、系统寄存器、中断/异常、TLB 刷新/重填、IJC 填充、WFI 空闲、AOT 命中率和逐 vCPU MIPS。修改间隔需重启虚拟机。

## 构建身份

| 项目 | 值 |
| --- | --- |
| HengE | `28d4e2906703e241d50eb184437dcea0d062da09` |
| QEMU | `005c61c0ef6f6ae615283440b4bb7be51b2c6ddd`（v11.1.3） |
| 配方 | `page8-e2143de8c1` |
| 引擎版本 | `henge-11.1.3-e2143de8c1` |
| 引擎 SHA-256 | `ce0fedea046122eabc87193eb507f362034b226f7a42d7d4224917b8cbdf9e8a` |
| APK SHA-256 | `91834395060df2170ab6491f87532f5645e74cb3715e054108dc4dd0c5084823` |
| APK 大小 | 81,852,458 字节 |
| 包名 | `com.pxkf.qodroid.aurorajit` |
| 签名 | Android Debug（v2），非发布签名 |

## 已验证

- 0001–0016 补丁序列在固定 QEMU/HengE 源上干净应用；引擎侧静态归档用 NDK 27.1.12297006 编译通过。
- WSL 完整交叉编译通过，`llvm-strip` 后的 QEMU 可执行文件安装到 `app/src/main/jniLibs/arm64-v8a/libqemu-system-aarch64.so`。
- `build-tools/test-install-aurora-native.py` 的 6 项 ELF/16 KiB 对齐检查通过。
- `:app:assembleDebug` 通过；`zipalign -c -P 16 4` 通过；`apksigner verify` 通过 v2 签名。
- APK 内引擎与安装文件逐字节一致（SHA-256 相同）。
- `HengeStatsParserTest` 5 项通过：主行、附加行、跨 chunk 缓冲、刷新间隔和 JSON/CSV 缺失值。

## 未验证

- MEIZU 21 未连接，未在真机运行 stats-v9，也没有 Windows 启动、应用启动、功耗或持续性能数据。
- 连接的 emulator-5554 是 Android 9 / API 28，缺少 `memfd_create`（API 30），无法链接该引擎；没有把它当作验证结果。
- 客户机 MIPS 是块入口估算，不能与硬件退休指令或 Windows 整机性能等同。
- 新计数器没有改变翻译或执行路径，但尚未做 stats 开/关的 A/B 开销测量。

## 复现

```powershell
# Windows，项目根目录；先按 AURORAVM_DEVELOPMENT.md 准备 JDK/SDK/NDK
$env:JAVA_HOME="D:\Program Files\Android\Android Studio\jbr"
$env:ANDROID_HOME="D:\work\android"
$env:GRADLE_USER_HOME="X:\AuroraVM-fork\build\gradle-isolated"
.\gradlew.bat --no-configuration-cache "-Porg.gradle.java.installations.paths=$env:JAVA_HOME" `
  "-Pandroid.overridePathCheck=true" "-PauroraNdk=27.1.12297006" "-PauroraLab=true" `
  :app:assembleDebug
```

```bash
# WSL，项目根目录；AURORA_REPLACE_SHA256 必须是当前引擎的散列
AURORA_VARIANT=page8 AURORA_REPLACE_SHA256=<current-engine-sha256> \
  bash build-tools/build-wsl-native.sh
```

应用内：状态 → 引擎性能计数器 → 选择 1/2/5 秒 → 重启虚拟机。导出按钮生成 `files/diagnostics/aurora-perf-<时间>.json` 和 `.csv`，只包含计数器，不读取客机磁盘或文档。
