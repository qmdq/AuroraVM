# Windows 11 ARM64 桌面实验盘

在 fork 根目录操作。仅在独立实验包 `com.pxkf.qodroid.aurorajit` 中使用。设备序号用 `adb devices -l` 确认，本文用 `$serial` 表示。不要清除实验包的数据或卸载应用，否则会删除私有目录中的系统盘和所有未导出的修改。

## 从已有系统盘启动

在应用首页启动 Windows，或使用下面的命令。启动用的是 Android Activity 和应用自己的前台服务。独立 QMP 监测套接字位于应用私有目录，不监听网络端口。只有实验版中指定路径的测试盘使用该套接字。该配置关闭虚拟网卡，应用的 VNC 只监听手机本机。

```powershell
python tests/aurorajit/desktop.py $serial start --seconds 1800
# 已运行时单独截图或查看状态
python tests/aurorajit/desktop.py $serial shot
python tests/aurorajit/desktop.py $serial status
```

截图保存在 `build/windows/desktop-*/`，采样文件每行包含相对秒数、帧哈希和各盘读写累计字节。监测超时或按 Ctrl+C 停止本地采样不会关机。使用 Windows 开始菜单正常关机。审核模式自动进入内置管理员的测试桌面，适合隔离验证，不能作为日常账户。不要在测试镜像内添加个人凭据。交给个人使用前需结束审核模式并完成 Windows 初始设置。

## 从自有 ISO 构建

需要 WSL/Linux 环境中的 7-Zip、wimtools、ntfs-3g、gdisk、dosfstools、mtools 和 qemu-img。确保临时区和本地磁盘有足够空间。脚本只创建普通文件。为每次制作选择新的空目录，保留原 ISO。脚本向临时的 install.wim 添加应答文件，请勿使用唯一的源文件。检查目标索引确为 ARM64 专业版。若 wimlib 报告忽略扩展属性，需另外验证依赖这些属性的功能。

```bash
iso=/path/to/source.iso
scratch=$(mktemp -d -p "$HOME")
mkdir -p build/windows
7z x "$iso" -o"$scratch" sources/install.wim
wiminfo "$scratch/sources/install.wim"
bash tests/aurorajit/windows/prepare-desktop.sh "$scratch/sources/install.wim" 1 build/windows/Win11-Pro-ARM64-base.qcow2 build/windows/Win11-ARM64.qcow2
bash tests/aurorajit/windows/make-winpe.sh "$iso" build/windows/AVM-BCD.img --provision-desktop
```

基础盘已包含 Windows、MSR 和空的 EFI 分区。差分盘以相对路径引用同目录基础盘，两个文件必须成对保留。下面仅用于**全新的实验安装**。脚本拒绝覆盖同名文件。手机暂存时需要约两份基础盘的空间。先安装 [v8 实验 APK](../README.md)。

```powershell
python tests/aurorajit/windows/stage-disk.py $serial build/windows/Win11-Pro-ARM64-base.qcow2 --readonly
python tests/aurorajit/windows/stage-disk.py $serial build/windows/Win11-ARM64.qcow2
python tests/aurorajit/windows/stage-disk.py $serial build/windows/AVM-BCD.img --readonly
python tests/aurorajit/desktop.py $serial provision
```

在另一个终端用 `desktop.py $serial shot` 查看首次引导结果。此阶段使用实验包 UID 和 APK 内引擎，启动临时 WinPE 给唯一的 NVMe 虚拟盘执行 BCDBoot。脚本只识别卷标 AuroraWin11 和 AVMBOOT，不格式化分区。在画面确认 `AURORA_BCDBOOT_OK` 后，执行 `python tests/aurorajit/desktop.py $serial enter`，等待 WinPE 关机。执行 `python tests/aurorajit/desktop.py $serial configure` 进行一次性配置，然后启动应用。已有配置会被拒绝。

## 备份

确认 Windows **完全关机**，且电脑当前目录有匹配的基础盘，再导出手机上的差分盘。导出期间保持关机。应用中的基础盘、差分盘都位于 `files/win11` 下。默认重新核验两端基础盘 SHA-256。

```powershell
python tests/aurorajit/windows/export-overlay.py $serial build/windows/Win11-backup.qcow2
```

可在 WSL 用全新输出名合并为不依赖基础盘的单文件。输出完成后检查虚拟盘和 backing file 信息，保留原始文件直到验证成功。

```bash
cd build/windows
qemu-img check Win11-backup.qcow2
test ! -e Win11-standalone.qcow2 && qemu-img convert -p -O qcow2 Win11-backup.qcow2 Win11-standalone.qcow2
qemu-img check Win11-standalone.qcow2
qemu-img info Win11-standalone.qcow2
```

## 切换到独立 RAW 系统盘

关闭 Windows，并在复制和验证期间保持关机。在可访问完整 backing 链的目录中，用新的输出文件名生成稀疏 RAW 副本。可用空间需覆盖实际写入的数据。RAW 的逻辑容量等于虚拟盘容量。

```bash
test ! -e Win11-ARM64-standalone.img &&
qemu-img convert -p -f qcow2 -O raw -S 4k Win11-ARM64.qcow2 Win11-ARM64-standalone.img &&
qemu-img compare -f qcow2 -F raw Win11-ARM64.qcow2 Win11-ARM64-standalone.img
```

确认比对成功后，将副本放到实验包的私有目录 `files/win11/Win11-ARM64-standalone.img`，保留稀疏空洞。安装支持该命令的 AuroraJIT 实验 APK 后执行：

```powershell
adb -s $serial shell content call --uri content://com.pxkf.qodroid.aurorajit.control --method lab-desktop-raw
```

返回 `ok desktop lab uses standalone RAW` 后，下次启动通过 QEMU RAW 块驱动访问系统盘。Windows 继续使用 NVMe，实验桌面仍在离线模式运行。原 QCOW2 链保留切换时的内容，切换后的 Windows 写入保存在 RAW 盘中。

## 启用 TPM 2.0

带 swtpm 的 AuroraJIT APK 支持通过 QEMU TPM TIS 向 ARM64 Windows 实验桌面提供 TPM 2.0。在 WSL 中准备过 QEMU 构建依赖后，运行 `bash build-tools/build-wsl-tpm.sh`，再打包 AuroraJIT APK。关闭虚拟机后执行：

```powershell
adb -s $serial shell content call --uri content://com.pxkf.qodroid.aurorajit.control --method lab-desktop-tpm
```

QEMU 会在启动客户机前核对 TPM 设备绑定。备份启用 TPM 的 Windows 时，同时保存系统盘、实验包中的 `no_backup/desktop-tpm2` 和 `files/win11/desktop-tpm2.bound`。启用 BitLocker 时保存恢复密钥。TPM 与 UEFI Secure Boot 是独立功能。

原版 ARM64 ISO 的独立安装测试使用实验包私有目录下的 `win11/setup-iso.raw`。选用该磁盘启动时，应用自动挂载 TPM 2.0。也可以从项目根目录用已有的空白测试盘和只读 ISO 启动诊断：

```powershell
python -B tests/aurorajit/windows_setup_diag.py $serial iso --tpm
```

测试盘的 TPM 永久状态位于 `no_backup/setup-iso-tpm2`，磁盘绑定位于 `files/win11/setup-iso-tpm2.bound`。诊断脚本使用单独的 `setup-iso-tpm-vars.fd`，TPM 身份与桌面实验机各自保存。已有绑定时，磁盘路径被替换或 TPM 永久状态丢失都会中止启动。
