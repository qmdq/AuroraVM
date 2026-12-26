# 显示链路摸底与 0035 ramfb 脏矩形差分（2026-12-26）

Windows（arm64 virt，无驱动状态）的显示面是 **ramfb**：固件通过 fw_cfg 把
分辨率（720p）和帧缓冲客户机地址写给 QEMU，`ramfb_create_display_surface`
用 `physical_memory_map` 把这块客户机 RAM 直接映射为 console surface——
**零拷贝扫描**：VNC/memfd 监听器读的 surface 数据就是活的客机帧缓冲。

## 1. 链路与根因

```
Windows（BasicDisplay，软光标）→ 写 GOP 帧缓冲（客机 RAM）
  → ramfb_display_update()（每个刷新 tick 调用，~16–30 ms）
  → qemu_console_update_full(con)     ← 旧路径：无条件全屏脏区
  → dpy_gfx_update(0,0,w,h) 给每个监听器（VNC、memfd、VNC 输入侧通道）
  → VNC: vs->damage 全屏 → Raw/ZRLE 编码 → loopback → App 解码上屏
  → memfd: 每矩形写 socket（原始 XRGB8888，App 端两拷贝直通）
```

根因：ramfb **没有硬件脏区跟踪**，`ramfb_display_update` 的注释就写着
"simple full screen update"——鼠标动一下（Windows 软光标写帧缓冲）和任务
管理器刷新一样，都触发全屏推送（720p×4 ≈ 2.8 MB/帧 × 30 Hz ≈ 83 MB/s）。
这也是"任务管理器一开就占 20%+ vCPU"的主要成分。

## 2. 0035：ramfb 影子帧差分（`0035-aurora-ramfb-dirtyrect.patch`）

`ramfb_display_update` 改为行粒度差分：

1. surface 数据指针就是映射的客机帧缓冲（活数据，无额外拷贝）。
2. 与影子帧（上一次推送的内容，~2.8 MB）按行 memcmp，找连续变化行段。
3. 每段 `dpy_gfx_update(con, 0, y0, width, rows)`，并把段拷进影子。

静态桌面每 tick 只剩一次全帧 memcmp（约 0.3 ms）；光标移动缩成一个
小行段。`HV_RAMFB_FULL=1` 恢复旧行为（A/B 用）。

## 3. App 侧（现状与候选）

- VNC 路径：`VncClient.kt` release 默认 Raw（无压缩），ZRLE 仅 debug；
  `X11SurfaceRenderer.kt` 已按 RFB 脏行上屏（lockCanvas dirty rect）。
- MEMFD 路径：`MemfdClient.kt` 按矩形收原始 XRGB，`MemfdFrame` 直通
  `X11ViewModel` → 渲染器；`x11-debug.conf` 的 `display=memfd` 选择。
- 两者在 0035 之后都自动获得脏矩形粒度，无需客户端改动。
- Guest 侧（窗口操作慢的根因）：Windows 无显卡驱动，DWM 以软件方式合成，
  且 Win11 的窗口切换/打开/最小化带动画。每次切换 = 200–300 ms 内每帧
  全屏软件重绘，再叠加 DBT 翻译，是"应用切换慢、窗口拖动慢"的主因。
  关闭视觉效果即可把切换降为一次重绘（HKCU：VisualFXSetting=2、
  MinAnimate=0、DragFullWindows=0、EnableTransparency=0，重启 explorer 生效）。

## 4. 待验证（真机）

1. 空闲桌面：bytes/s（memfd socket 计数）与 vCPU 占用对比 0034。
2. 任务管理器常开：全屏推送频率（0035 后应只在内容变化时推送）。
3. 点击开始菜单端到端延迟（App 指针时间戳 → 帧到达时间戳）。
4. 无花屏/黑屏/撕裂（长时间运行 + 分辨率切换）。

## 5. r0035 安装后首验（19:35 启动，4 vCPU 绑核 + 4 GiB + 0032/0033/0035）

- 0034 绑核生效：`henge-pin: vcpu0->core2, vcpu1->core5, vcpu2->core6,
  vcpu3->core7，rc=0`（绑定列表经 sanitize 后升序，四个均为大核）。
- 0032 新格式 `host mem: rss 6410 MB, faults/s minor 10 major 79` 在跑，
  每秒一次的 smaps_rollup 170 ms 停顿确认消失。
- TLBI 风暴塌缩：`TLBIs left to other CPUs raced 5/s`（0034 前 16704/s）、
  `tlbi acks 32/s 0.1%`（0034 前 21111/s 占 24.8%）、`TLBI posts 38/s`
  （0034 前 21158/s）。0033 的有界自旋把竞态精确失效的转化率提上来了。
- 残余：majflt 79–162/s（4 GiB guest + 引擎开销下仍有 477 MB 换出，
  但比 0034 前的 4.3 GB 大幅下降）；空闲时 vCPU 各 3–7% 运行、
  runqueue 等待 0.6–1.6%——健康。
