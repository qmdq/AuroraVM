<p align="right">
  <b>简体中文</b> · <a href="README.en.md">English</a>
</p>

<div align="center">

# AuroraVM

**在 ARM64 Android 手机上运行 Windows 11 ARM64 和 Linux 虚拟机，无需 root。**

AuroraVM 基于 Qodroid 和 Podroid，使用 QEMU 11 与 HengE 的 ARM64 动态翻译。项目包含 CPU 调度、NVMe 存储、桌面显示和实验性 GPU 加速的源码、构建配方与真机测试记录。

[![License: GPL v2](https://img.shields.io/badge/license-GPLv2-blue?style=flat-square)](LICENSE)
![Android 8+](https://img.shields.io/badge/Android-8%2B-3DDC84?style=flat-square&logo=android&logoColor=white)
![arm64](https://img.shields.io/badge/arch-arm64-orange?style=flat-square)
![No root](https://img.shields.io/badge/root-not%20required-22c55e?style=flat-square)

[**从源码构建**](#从源码构建) · [**真机实测**](#auroravm-真机实测) · [**QEMU 补丁**](build-tools/aurorajit/) · [**版本渠道**](docs/RELEASE_CHANNELS.md)

</div>

## AuroraVM 真机实测

以下是魅族 21（Adreno 750）运行 Windows 11 ARM64 的实测截图。Neptune 实验版通过 DXVK 和 Turnip 使用手机 GPU。锁屏遮罩修复后，三轮独立读回测试的矩形区域均为 0 个错误像素，每轮检查 184,320 个像素。

| 修复前 | 修复后 |
| --- | --- |
| ![锁屏时间被白块遮盖](docs/benchmarks/neptune-turnip-lock-before.png) | ![锁屏时间和日期完整显示](docs/benchmarks/neptune-turnip-lock-after.png) |

![Windows 11 ARM64 任务管理器显示 QEMU NVMe 和 VirtIO GPU](docs/benchmarks/neptune-turnip-taskmgr.png)

[锁屏修复报告](docs/benchmarks/2026-12-29-neptune-turnip-mask.md) · [Neptune 与 Venus 实测](docs/benchmarks/2026-12-28-venus-win11.md) · [CPU 性能测试](docs/benchmarks/2026-12-27-cpu-performance-r0047.md)

## 界面预览

<table>
  <tr>
    <td align="center" width="50%">
      <img src="img/screenshot-1.jpg" width="260" alt="Qodroid 主控页" /><br />
      <sub>主控：选择 Linux / Windows 并启动</sub>
    </td>
    <td align="center" width="50%">
      <img src="img/screenshot-2.jpg" width="260" alt="Qodroid 终端页" /><br />
      <sub>终端：xterm-256color 与快捷键栏</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="img/screenshot-3.jpg" width="260" alt="Qodroid 文件页" /><br />
      <sub>文件：浏览 Linux 文件系统</sub>
    </td>
    <td align="center" width="50%">
      <img src="img/screenshot-4.jpg" width="260" alt="Qodroid 设置页" /><br />
      <sub>设置：主题、语言与虚拟机资源</sub>
    </td>
  </tr>
</table>

<sub>早期 Qodroid 中文界面。应用内可切换英文。</sub>

## 核心特性

- **真实的 Linux VM**：Alpine Linux + 自编译内核，支持 `apk` 包管理，系统与数据可持久化。
- **Windows 虚拟机**：加载自有磁盘镜像（Windows 11 ARM64 / x86_64），UEFI 固件 + virtio 存储，内置 VNC 桌面查看器。
- **ARM64 加速**。HengE 将 ARM64 客机代码动态翻译后交给手机 CPU 执行。可切换 QEMU TCG 兼容模式。支持 pKVM 的设备可为符合条件的客机使用 AVF。
- **实验性 Windows GPU 加速**。Neptune 实验版通过 VirtIO GPU 和本机 VNC 显示桌面。实测配置使用魅族 21、Adreno 750 和 UTM Windows ARM64 客机驱动。
- **内置终端**：完整 xterm-256color，100+ 配色主题与多种等宽字体，实时调整窗口大小，快捷键齐全。
- **X11 / VNC 桌面**：在应用内查看 Linux 图形界面，支持触摸、触摸板、键盘、鼠标与音频。
- **容器开箱即用**：预装 Podman、Docker 与 LXC；检测到 podman 为空时可自动改用 docker。
- **SSH、端口转发与 USB 直通**：从电脑 SSH 进入虚拟机，把 guest 端口暴露到局域网，或直通 USB 设备。
- **共享与备份**：手机 Download 目录可挂载进虚拟机；磁盘镜像可导出 qcow2，支持一键导入恢复包重建 Linux。
- **中英双语、离线文档**：内置使用文档、常见问题与 GPL v2 许可证全文，断网也能阅读。
- **无需 root**：支持 Android 8+ 的 arm64 设备，不需要解锁 Bootloader 或刷机。

> 在「设置 → Linux 导入」加载自己的 Alpine 镜像。

## 上游 Qodroid 版本记录

<details>
<summary><b>Qodroid 2.0.3 的主要改动</b></summary>

- **memfd 直连显示**：QEMU 把 raw 像素直接传给应用（脏矩形发送 + 输入走 VNC 5901 + 重连即推整帧，首帧延迟从 1300–1900ms 降到 2–12ms）。
- **AAudio 音频后端**：低延迟 playback-only 音频（`-audiodev aaudio`），可选声卡型号。
- **9p PAC-free setjmp shim**：修复 arm64 上 9p 下载共享的 SIGILL 崩溃。
- **CPU 白名单明确**：henge 可选 `cortex-a53 / a57 / a76`；a76 最快，用于 Windows / 无桌面 Alpine；带 Xorg 桌面的导入 Linux 仍需 a53（a76 会让 glamor SIGILL）。`auto` 已按启动模式自动选好。
- **首页版本 + 架构显示修复**：按当前 ABI 显示对应的 QEMU 版本号与架构。
- **X11 虚拟按键振动** + 其它稳定性修复。

</details>

<details>
<summary><b>Qodroid 2.0.2 的主要改动</b></summary>

- **磁盘库**：注册 qcow2 / ISO、复制进内部存储转 raw、导出 qcow2。
- **CPU auto 型号**：按启动模式（Linux 直启 / 导入镜像 / Windows）自动选 CPU。
- **henge Windows 启动修复** + 720p 固件 + AAudio 声卡 + Windows DNS 修复。
- **关于页**：下载入口 + 更新日志。
- **最后一个内置 Alpine Linux 的版本**（此后 APK 移除 Alpine 载荷，改为外部导入）。

</details>

<details>
<summary><b>Qodroid 2.0.1 相比 2.0.0 的主要改动</b></summary>

- **QEMU 硬件配置页（新）**：独立设置页可调 CPU 型号、机器类型、磁盘协议与缓存、网卡型号、显示设备型号、USB 控制器、TCG 线程模型 / TB 缓存 / 大核绑定、highmem 与自定义参数；CPU / 网卡 / USB 下拉列出 QEMU 支持的全部型号。
- **显示设备可选型号**：像网卡一样弹出型号列表——x86_64：`auto / std / cirrus / vmware / qxl / virtio-vga / none`；arm64：`auto / ramfb / virtio-gpu / ramfb+virtio-gpu / none`；跨架构残留值自动回落 `auto`。
- **x86 virtio-vga 支持**：补齐 `virtio-vga / ramfb / qxl / cirrus / vmware` 所需的 VGA BIOS ROM（此前选这些型号会启动失败）。
- **Linux 镜像导入（UEFI）**：Linux 模式也能像 Windows 一样导入 qcow2 / raw / img 磁盘镜像 + 挂载安装 ISO + UEFI 引导（arm64 → AAVMF / x86_64 → OVMF），支持磁盘 / ISO 启动顺序切换；保留 Alpine 直启模式。
- **X11 / VNC 查看器**：显示比例改为 AUTO（顶部满宽不走形）/ FILL（满屏 cover 裁剪）；全屏悬浮菜单（QMP 优雅关机 / 重启、扩展按键三态、横竖屏锁定三入口）；快照（savevm）菜单移至 X11 页；RTC 默认跟随宿主机时间。
- **Alpine 恢复包**：root 密码统一为 `qodroid`（原 `podroid`）；修复 ttyAMA0 终端无显示（inittab 补 getty 行）。
- **其它**：新增「每次启动清空 QEMU 日志」开关（默认开）；容器备份简化为磁盘镜像导出（qcow2）+ 恢复包导入；移除文件页与首页遗留的容器计数。

</details>

<details>
<summary><b>Qodroid 2.0.0 相比上游的主要改动</b></summary>

- **Windows 虚拟机支持**：可直接加载 x86 磁盘镜像，q35 + OVMF/UEFI，内置 VNC 桌面查看器。
- **Windows 启动优化**：
  - 默认启用 USB 绝对定位指针（`-usb -device usb-tablet`），触屏下鼠标不再漂移；
  - VNC 增加「暴露到局域网」开关，默认仅本机 `127.0.0.1`，开启后允许局域网其它设备连接；
  - Windows 模式下隐藏「自动登录 Linux」选项；
  - 若 Windows 无法联网，请在其网卡手动把 DNS 设为 `8.8.8.8` / `223.5.5.5`（QEMU slirp 的内置 DNS 在 Android 上转发不可靠；ping 不通是 slirp 不转发 ICMP 所致，不代表断网）。
- **容器引擎回落**：检测到 podman 为空时自动改用 docker（适配使用 1Panel 等管理工具、其容器位于 docker 的场景）；容器备份同时支持 docker 与 podman，不再依赖 guest 内的旧脚本目录。
- **X11 / VNC 查看器改进**：
  - 底部快捷键栏与终端对齐，补全 `DEL` / `ENTER` / `SHIFT` / `PASTE`；
  - 新增 `WIN` 键——单按发送 Win 键弹出开始菜单；
  - 默认触摸模式改为触摸板（Trackpad），设置面板默认选中同步。
- **移除磁盘镜像备份**：备份 / 恢复统一走容器备份，不再包含虚拟机磁盘镜像导出。
- **关于页**：新增「开源与许可证」区块，内置 GPL v2 全文，断网可见。
- **内置使用文档**：关于页可进入「使用文档」，涵盖启动、创建容器、端口转发、备份与常见问题。
- **其他**：文件页灰色提示居中；更新日志独立成页；镜像源下拉与当前值显示。

</details>

## 快速开始

1. 按 [构建步骤](#从源码构建) 生成 AuroraVM 调试 APK，并安装到手机。
2. 选择 **Linux** 或 **Windows**，配置自己的客机镜像。
3. 点击 **启动虚拟机**，通过终端或图形界面进入客机。

> **默认凭据**：Linux 账号 `root`，密码 `qodroid`，SSH 端口 `9922`。修改密码后终端与 SSH 登录都需要使用新密码。

```sh
# 容器开箱即用
podman run --rm alpine echo "hello from a container"
docker run -d -p 8080:80 nginx

# 端口转发：TCP / UDP，QEMU 与 AVF 后端均可用
podroid-forward add 8080 8080 tcp
podroid-forward clean                # 清空全部端口转发规则

# 从电脑 SSH 进入虚拟机
ssh root@<手机IP> -p 9922
```

## Windows 虚拟机

- 加载自己的 Windows 镜像。ARM64 客机使用 `virt` 和 AAVMF/UEFI，x86_64 客机使用 `q35` 和 OVMF/UEFI。
- 默认启用 USB 绝对定位指针，触屏下鼠标不再漂移。
- 桌面通过内置 VNC 查看器显示；VNC 默认只监听本机，可按需暴露到局域网。
- 底部快捷键栏包含 `DEL` / `ENTER` / `WIN` / `F1`–`F12`。
- 如果 Windows 无法联网，请在网卡中手动设置 DNS 为 `8.8.8.8` / `223.5.5.5`。

> `ping` 不通是正常的：QEMU slirp 不转发 ICMP，判断联网请直接打开网页。

## 性能调优

以下是早期 HengE 配置的实测记录，结果随版本、设备和客机环境变化。近期记录见 [AuroraVM 基准测试](docs/benchmarks/)。

### 加速后端

| 后端 | 说明 |
|---|---|
| **henge** | 进程内 ARM64→ARM64 直译引擎，guest 指令 1:1 翻译后直接跑在宿主核心上；不需要 root / KVM，是这里实际使用的加速路径 |
| TCG | 纯软件模拟（上游 Podroid 在普通设备上的默认），慢好几倍 |
| AVF (pKVM) | 只有厂商真正实现了 pKVM 的设备才可用；**且只支持内置 Alpine**，导入的 UEFI 镜像走不了 |

### Guest CPU 型号：列表里能选 ≠ 跑得起来

QEMU 的 `virt` 板名义上支持十几个 AArch64 型号，但在这套 henge 栈上能稳定用的只有**架构级别为 ARMv8.0 的那几个**：

| 型号 | 架构 | 实测结果 | 7-Zip Tot |
|---|---|---|---|
| **cortex-a53** | ARMv8.0 | ✅ 全场景稳定 | **3675**（桌面）/ 3310（无桌面） |
| cortex-a72 | ARMv8.0 | ✅ 可用但更慢 | 3022 |
| cortex-a57 | ARMv8.0 | ✅ 可用但更慢 | 2802 |
| **cortex-a76** | ARMv8.2 | ✅ 无桌面 / ❌ 带 Xorg 桌面 | **4697**（无桌面）/ **7758**（Alpine） |
| cortex-a55 | ARMv8.2 | ❌ Xorg SIGILL | — |
| neoverse-n1 | ARMv8.2 | ❌ Xorg SIGILL | — |
| cortex-a710 | ARMv9 | ❌ 串口无输出 | — |

**规律**：所有 ARMv8.0 型号都能跑，所有 ARMv8.2+ 型号在带 Xorg 桌面的 guest 上会崩。原因是 Xorg 的 glamor 会按 CPU 报告的能力位选择 SIMD 路径，而 henge 对 ARMv8.2 扩展指令的仿真不完整。**改 CPU 的能力寄存器骗 guest 是无效的**（实测把 a76 的全部能力寄存器降成 a57 的值，照样崩）。

所以选型只按场景看：

- **带图形桌面的 Linux 镜像**（GXDE 等）→ `cortex-a53`。唯一稳定选项。
- **无桌面的 Linux**（内置 Alpine、纯 CLI、编译/服务）→ `cortex-a76`。比 a53 快 42%，Alpine 上能到 7758。
- **Windows 11 ARM64** → `cortex-a76`。Windows 11 硬性要求 ARMv8.1+ 的 LSE atomics，ARMv8.0 型号起不来。

引擎的 `auto` 已经按启动模式自动做这个选择：

```
LINUX + 内置 Alpine   → cortex-a76
LINUX + 导入镜像      → cortex-a53
Windows              → cortex-a76
```

想覆盖它就显式指定型号。

### 可选的 CPU 型号（受 QEMU 编译限制）

**重要：这份 QEMU 只编入 3 个 AArch64 型号**——`cortex-a53 / cortex-a57 / cortex-a76`（外加 TCG 的 `max`）。运行 `-cpu help` 也只有这几个。**任何其它名字（a55、a710、a64fx、neoverse-*、a35、a72 等）都会让 QEMU 直接报 `Invalid CPU model` 并中止**，选择器里也不会提供。所以实际能比的就是这 3 个。

在**内置 Alpine（纯 CLI，无桌面）**上，henge 加速、4 vCPU / 4096 MB，`sysbench 1.0.20 cpu --cpu-max-prime=20000`，单核 / 4 线程各跑 10 秒，**每轮测前先把 SoC 空载降到 ~36 °C 同一低温基线再开测**（消除热降频偏差）：

| CPU 型号 | 架构 | 起始温度 | 单核峰值 | 4核峰值 | 单核 events/s | 4核 events/s |
|---|---|---|---|---|---|---|
| **cortex-a53** | ARMv8.0 | 37 °C | 52 °C | 68 °C | 2068 | 7779 |
| cortex-a57 | ARMv8.0 | 36 °C | 59 °C | 68 °C | 2013 | **7796** |
| **cortex-a76** | ARMv8.2 | 36 °C | 52 °C | 68 °C | **2146** | 7799 |

**结论**：

- 三者**纯计算差异极小**：单核 2013–2146（±3%）、4 核 7779–7799（±0.3%）。henge 是 1:1 直译，ALU 负载几乎一样。
- **温度才是主导变量**：同一型号在低温基线（36 °C）比高温（48 °C）单核高约 30%、4 核高约 10%。真正拉开分数的不是型号，是**起始温度和热降频**。
- 满载 10 秒内都会冲到 ~68 °C，随后持续负载必然降频——**散热比选型号重要得多**。

**实用建议**：三者都能稳定跑纯 CLI Alpine，`cortex-a76` 综合最佳（单核最高、官方验证、Windows 也用它）。带图形桌面（Xorg/glamor）时仍只能 `cortex-a53`（ARMv8.2 的 a76 在桌面下会 SIGILL，见上表）。

> 说明：早期一份"10 个型号对比"表是错的——当时白名单只放了 3 个型号，其余名字被引擎静默回退成 a76，等于都在测 a76。上表是只测这 3 个真实型号后的数据。

### vCPU 数量：4 优于 2

| vCPU | CPU 温度 | 7-Zip Tot |
|---|---|---|
| **4** | 56–58 °C | **2903–3310** |
| 2 | 53–56 °C | 1721 |

减到 2 核**性能掉 44%、温度只降 2 °C**（两个核照样满载，只是总核数少）。**发热敏感时不要靠减核**——换轻量桌面、降低 VNC 分辨率、减少宿主后台应用都更有效。

### 存储位置：搬到 App 内部存储

`/storage/emulated/0`（FUSE/9p）的每次 I/O 都要往返宿主，与 App 内部存储（f2fs 直读）差一个量级：

| 项目 | 内部存储 | `/storage/emulated/0` |
|---|---|---|
| 顺序写 512 MB | **949 MB/s** | 173 MB/s |
| 顺序读 512 MB | **644 MB/s** | 284 MB/s |

用「磁盘」页的**复制**按钮把镜像搬进来即可（搬家会自动把启动路径指到新位置）。

### 磁盘格式：raw 比 qcow2 快约 4 倍

同为内部存储，qcow2 的 L2 表与写时复制元数据是明显开销：

| 格式 | 顺序写 | 顺序读 |
|---|---|---|
| **raw** | **949 MB/s** | **644 MB/s** |
| qcow2 | 243 MB/s | 281 MB/s |

「磁盘」页的复制动作是 `qemu-img convert -O raw`，所以一次操作同时完成"搬家 + 换格式"。ISO 不做复制。

### 已知限制

- Windows GPU 加速需要单独构建 Neptune 实验包并安装兼容的客机驱动。[Neptune 实验说明](docs/benchmarks/2026-12-28-venus-win11.md)
- **ARMv8.2+ 的 CPU 型号带桌面会崩**（见上表），这是 henge 的指令覆盖度限制，不是显卡或固件问题。
- **发热是持续的**：带桌面的 guest 会让 4 个 vCPU 长期高负载。不用时请停止虚拟机。

## 从源码构建

向 `test` 或 `stable` 推送构建相关变更时，GitHub Actions 会从源码编译 AuroraVM 的 QEMU 和软件 TPM 2.0，运行单元测试并上传 ARM64 调试 APK。在一次成功运行的 **Artifacts** 中可下载 APK 和 SHA-256。[自动构建](https://github.com/qmdq/AuroraVM/actions) · [版本渠道与签名](docs/RELEASE_CHANNELS.md)

在 x86_64 Linux 或 WSL 2 中准备固定版本的 QEMU 源码，并交叉编译 Android ARM64 引擎。

```sh
git clone --branch test --recurse-submodules https://github.com/qmdq/AuroraVM.git
git clone --depth 1 --branch v11.1.3 --recurse-submodules https://github.com/qemu/qemu.git qemu-upstream
cd AuroraVM
bash build-tools/build-wsl-native.sh --setup
```

准备好 Android SDK、所需原生库和运行时资源后，执行 `bash ./gradlew -PauroraLab=true :app:assembleDebug`。Windows 下可使用 `gradlew.bat`。APK 位于 `app/build/outputs/apk/debug/app-debug.apk`。

[引擎构建详情](docs/AURORAVM_DEVELOPMENT.md#build-separately) · [Android 运行时载荷](docs/PC_BUILD_WINDOWS.md) · [Neptune 实验版构建](docs/benchmarks/2026-12-28-venus-win11.md#复现)

## 目录结构

| 目录 | 说明 |
| --- | --- |
| `app/` | Android 应用：Compose UI、虚拟机控制与设置 |
| `terminal-emulator/` | 终端模拟器引擎 |
| `terminal-view/` | 终端视图组件 |
| `build-rootfs/` | Alpine rootfs 构建脚本 |
| `qemu-henge/` | 固定版本的 HengE 构建配方与上游补丁 |
| `build-tools/aurorajit/` | AuroraVM 的 QEMU 补丁 |
| `tests/aurorajit/` | 引擎基准与真机验证工具 |
| `docs/`、`img/` | 文档与截图 |

## 文档与支持

- 应用内：**关于 → 使用文档**（中英双语，离线可读）
- 上游使用文档：[Qodroid 英文指南](https://mf9593.github.io/Qodroid/docs/guide/)
- 问题反馈：[AuroraVM GitHub Issues](https://github.com/qmdq/AuroraVM/issues)

## 贡献

欢迎各种形式的贡献：Bug 报告、内核配置调整、新主题、UI 优化、X11 输入修复等。

- **Pull Request**：请先阅读 [CONTRIBUTING.md](CONTRIBUTING.md)，保持改动聚焦，推送前运行 `./build-all.sh test`，并在描述中说明原因。
- **Bug 报告**：请附上设备型号、Android 版本、复现步骤和诊断日志（应用内 **设置 → 导出诊断日志**）。

## 致谢

| 项目 | 用途 |
| --- | --- |
| [QEMU](https://www.qemu.org) | 机器模拟 |
| [Termux](https://github.com/termux/termux-app) | 终端模拟器引擎 |
| [Alpine Linux](https://alpinelinux.org) | Guest 发行版 |

完整列表见 [CREDITS.md](CREDITS.md)。

## 许可证

[GPL v2](LICENSE)。AuroraVM 基于 [Qodroid](https://github.com/mf9593/Qodroid) 和 [Podroid](https://github.com/ExTV/Podroid)。HengE 来自 [qemu-henge](https://github.com/mf9593/qemu-henge)，各组件保留原有版权与许可证。

---

<p align="center">
  <a href="README.en.md">English</a> · <b>简体中文</b>
</p>
