# Windows ARM64 桌面交互专项

## 已测瓶颈

魅族 21 的现有 Neptune 会话采集了 18,304 个 CPU 样本。采样期间未注入桌面操作，客机当时的窗口状态未经确认。下表是进程 CPU 采样占比。当前会话的 256 MiB JIT 日志记录了累计 12 次容量刷新。

| CPU 排名 | 符号 | 样本占比 |
| --- | --- | ---: |
| 1 | 指令缓存维护 `__clear_cache` | 7.69% |
| 2 | 间接跳转解析 `hv_ijc_resolve` | 6.69% |
| 3 | 间接跳转入口 `hv_xjump_thunk` | 5.40% |
| 4 | 原子加 `__aarch64_ldadd4_acq_rel` | 4.43% |
| 5 | 页表遍历 `hv_mmu_walk` | 3.82% |

另一组相同机型的 [WinPE NVMe 中断分段](2026-12-26-nvme-irq-handler.md) 中，准备置线到 vCPU 首次观察 IRQ 为 89.90/155.31 µs（P50/P95），IAR 的 BQL 等待为 0.31/41.09 µs。首次观察时，多数 IRQ 仍被客机 DAIF.I 屏蔽。两组数据来自不同负载，分别用于确定 CPU 和 NVMe 中断采样方向。开始菜单、右键菜单和应用启动仍需各自的端到端分段。

用已安装的 Neptune 引擎启动独立 Windows 覆盖层时，启动日志捕获到 3,799 行 ICC 诊断输出。源码显示该分支在 BQL 内累加计数并向 stderr 写日志。该次复验进入 Windows Boot Manager，VirtIO 画面持续未激活，未取得交互样本。

## 本轮源码

| 模块 | 改动 | 对照 |
| --- | --- | --- |
| Henge JIT | `0049-aurora-jit-coherent-cache.patch` 增加合并发布模式 2。仅当宿主报告 IDC 或 DIC 时，省略对应的缓存维护指令；保留所需的屏障和执行线程同步，沿用原有双映射及 SMC 失效路径。 | `HV_JIT_PAIR_SYNC=0` 使用原发布路径，`1` 使用 r0039 合并发布，`2` 使用新实验。 |
| Henge 系统寄存器与 BQL | `0050-aurora-gate-icc-diagnostics.patch` 将每次寄存器访问附带的计数及同步日志移到既有的 sysreg 跟踪开关后。寄存器权限、GIC 优先级、屏蔽位、异常及实际 IAR/EOIR 路径沿用原实现。 | 用 `-accel henge,trace=sysreg` 重开诊断。 |
| 输入 | `RfbWriteQueue.kt` 只合并同一连接上待发送的相邻无按键指针移动。按键、滚轮、按钮状态切换、拖动和 RFB 控制消息维持队列顺序。 | 调试包 `files/x11-debug.conf` 中设置 `coalesce_pointer=0` 并重连。 |
| VNC 显示 | `X11ViewModel.kt` 缓冲接收流，整宽脏区连续复制，空更新继续请求下一帧且跳过无效上屏。Raw/ZRLE 和分辨率切换继续走现有协议。 | 调试包同文件中设置 `buffered_receive=0` 并重连。 |

输入和显示快路径启用于 Windows 桌面。已有 ADPF 交互窗口约 750 ms，仍使用 Android 性能提示、设备热状态和空闲回落。WFI 短轮询保持由现有实验开关控制。当前数据支持继续测量间接跳转、BQL 持有和应用首开等待，尚未量化重写寄存器映射、GIC 或存储策略对界面响应的影响。

IDC/DIC 的边界及屏障顺序可核对 Arm 的缓存维护说明和 LLVM 的 AArch64 实现。[Arm](https://developer.arm.com/community/arm-community-blogs/b/architectures-and-processors-blog/posts/caches-self-modifying-code-implementing-clear-cache) · [LLVM compiler-rt](https://github.com/llvm/llvm-project/blob/main/compiler-rt/lib/builtins/clear_cache.c)

## JIT 发布真机 A/B

魅族 21，CPU 7，Android NDK ARM64 独立 Henge 夹具。同一二进制，每组按 ABBA 顺序重复至各 10 轮。每轮各维护范围执行 150,000 次，计时包含写入、缓存维护、执行和结果校验。数值是每轮平均耗时的中位数，单位 ns/op。

| 维护范围 | 默认 0 | 实验 2 | 变化 | 已有合并 1（另组） | 实验 2（另组） | 变化 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 个指令字 | 671.01 | 405.86 | −39.5% | 352.49 | 369.57 | +4.8% |
| 8 个指令字 | 765.36 | 403.74 | −47.2% | 426.95 | 399.41 | −6.5% |
| 64 个指令字 | 854.41 | 537.00 | −37.1% | 609.58 | 516.62 | −15.2% |

没有控制起跑温度，表中两组独立对照。实验模式保持关闭。原始数据在本地 `build/desktop-interaction/device-ab.txt` 和 `device-pair-ab.txt`。

三种模式的 Android 真机独立引擎通过 validate（含 TLBI、PAN、SMC 和跨页链 SMC）、kick、4 vCPU 内存、页边界、计数器和 10,000 次跨线程发布。跨线程测试由执行线程在观察到发布后做上下文同步并核对指令结果。

WSL 使用 `qemu-aarch64` 重跑模式 0 与 2 的相同回归，均通过。Neptune App 构建通过 477 项单测。App APK 使用项目原有打包原生库，r0050 完整 QEMU 引擎以独立文件构建。完整构建时修正了现有 RAM 缓存补丁的 QTAILQ 接口及缺失头文件，缓存策略沿用原实现。

完整 r0050（`henge-11.1.3-c1eda351df`）在魅族 21 上用 2 vCPU、1 GiB、只读 WinPE 介质和独立 AAVMF VARS 启动。默认模式在 59.5 到 63.4 秒之间进入 READY，该轮记录到 ICC 访问计数，逐批 ICC 诊断输出为零。实验模式 2 在 79.2 到 83.7 秒之间进入 READY。两次为连续的单轮启动验证，统计开关和温度条件有差别。结果在本地 `build/windows/20261229-015403/ready.json`、`build/windows/20261229-015548/ready.json`。

## 分段采样和验收

调试包 `files/x11-debug.conf` 设置 `latency=1` 并重连。以 `adb logcat -s DesktopLatency:I` 读取均值、P50/P95/P99 和丢弃样本数。时钟为 `System.nanoTime()`。每阶段每秒最多保留最近 512 个样本，已合并的悬停事件只测最终发送的一条。

| 日志阶段 | 时间边界 |
| --- | --- |
| INPUT_QUEUE | 指针或键事件进入 ViewModel 到串行发送开始 |
| INPUT_WRITE | 发送开始到 Socket 写入和 flush 返回 |
| VNC_RECEIVE_DECODE | RFB 更新类型字节交给解码器到矩形解码完成，可能含 Socket 读取等待 |
| FRAMEBUFFER_APPLY | VNC 脏区或本地 MEMFD 矩形写入 App 帧缓冲 |
| RENDER_QUEUE | App 请求绘制到渲染工作开始，含限帧和 vsync 等待 |
| FRAME_SUBMIT | 渲染工作开始到画面提交返回，包含像素处理和宿主渲染 |

Android 提交时间无法确认屏幕实际出光。QEMU 的 VNC 服务器编码和发送耗时也需要单独采样。现有 QMP blockstats 可对照 I/O 次数、平均耗时和直方图，`schedstat` 可测 vCPU 可运行排队，Henge 统计可观察 JIT 翻译、TLB 缺失和 MMIO 次数，NVMe IRQ trace 可分解磁盘中断。输入设备 IRQ、全局锁持有、系统寄存器时长及已翻译代码执行时长尚缺同一桌面操作的配对数据。

使用 `collect_simpleperf.py --scene start-menu` 采集手动操作期间的热点。场景还包括 `task-manager`、`explorer`、`settings`、`context-menu` 和 `switch`。加 `--auto` 后通过 QMP 发送快捷键，适合对照客机和引擎阶段，手机输入链路需另测。

用同一时钟的录像或采集记录标注输入、首个有效画面和可交互时刻。分别为 VNC、本地显示、首次使用、重复使用及持续负载保存各 10 次。运行 `python tests/aurorajit/desktop_latency_report.py capture.csv` 输出均值、分位数及超时次数。报告工具文档列出 CSV 字段。调试归因与正式延时验收分轮执行，减少采样干扰。
