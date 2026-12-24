# Windows 11 ARM64 精简测试盘

沿用 Windows 11 Pro China Only ARM64 安装源、现有 UEFI 引导分区和 64 GiB 虚拟容量。维护盘通过 DISM 移除可选 AppX 包，保留 Explorer、驱动、更新、Defender、Microsoft Store 和应用框架。目标盘的 AuroraSlim 目录记录维护前后的应用清单和 DISM 日志。

1. 按[桌面实验盘说明](README.md)制作初始 Windows 系统盘，写入 UEFI 启动文件。在第一次启动 Windows 前保存差分盘。
2. 用 `make-slim-pe.sh <现有 AuroraVM WinPE 镜像> <新维护盘>` 生成精简维护盘。需要 wimtools 和 mtools。
3. 在临时 ARM64 虚拟机中挂载一份初始 Windows 差分盘，保持基础盘只读。将维护盘作为只读 USB 盘优先启动。脚本只定位卷标为 AuroraWin11、带部署应答文件与 Explorer 的唯一 Windows 卷。看到 AURORA_SLIM_DONE 后正常关机。
4. 把差分盘导出到基础盘旁边。用 `qemu-img convert -c -m 8 -O qcow2 -o compression_type=zlib <差分盘> <新镜像>` 生成单文件。运行 `qemu-img check`、`qemu-img compare` 和 `qemu-img info` 检查是否完整及是否仍引用基础盘。

首次启动配置为 Windows 审核模式，供离线测试。虚拟机使用 ARM64、UEFI、NVMe、ramfb 和 AuroraJIT。
