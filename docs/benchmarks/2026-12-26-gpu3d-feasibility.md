# 阶段二（3D Vulkan 转发）可行性记录（2026-12-26）

目标：Android 宿主（无 KVM）上用 virtio-gpu 把 Windows 的渲染卸载到手机 GPU。
本轮为可行性侦察，不改业务代码。复现：`tests/aurorajit/gpu3d-probe.sh`（WSL 内运行）。

## 1. QEMU 11 的依赖接线（`meson.build` 1420–1430）

- `virgl = dependency('virglrenderer', method: 'pkg-config')` → 需要交叉到
  aarch64-linux-android 的 `libvirglrenderer` + `.pc`（GL 渲染器 / Venus 路径）。
- `rutabaga = dependency('rutabaga_gfx_ffi', method: 'pkg-config')` → rutabaga_gfx
  的 Rust FFI 静态库（Venus 与 gfxstream 两条后端都经它接入）。
- `have_rust`：QEMU 自身的 Rust 组件要求 `rustc`（交叉 + 原生）与 bindgen。
- `hw/display/meson.build`：`virtio-gpu-rutabaga.c` 仅在 `rutabaga.found()` 时编译。

## 2. 本机现状

| 项 | 状态 |
|---|---|
| rustup + cargo 1.101（host） | 已装（`~/.cargo/bin`） |
| `aarch64-linux-android` Rust std | 已装 |
| NDK clang / libvulkan.so / vulkan headers | 已有 |
| bindgen-cli | 未装 |
| libdrm / virglrenderer / rutabaga_gfx_ffi 交叉产物 | 未构建 |

## 3. 源码获取（今日阻塞点）

- `git clone https://github.com/google/rutabaga_gfx`：挂起 10 分钟只传 112 KB。
- `codeload.github.com/google/rutabaga_gfx`（main/master）：404。
- `chromium.googlesource.com/crosvm/crosvm/+archive/.../rutabaga_gfx.tar.gz`：404。

结论：rutabaga_gfx 的源今天从这个网络拿不到；换网络/镜像后再试。QEMU 自身
不带 rutabaga 的 wrap，只能靠系统 pkg-config，所以必须先把依赖链交叉编出来。

## 4. 剩余依赖链（host 侧，按序）

1. `libdrm`（aarch64-linux-android，meson）→ `.pc`。
2. `libepoxy`（禁 x11/glx）→ `virglrenderer` 的 GL 渲染器依赖；Venus 路径
   可只走 Vulkan（volk + vulkan-headers），但仍需 virglrenderer 的 vulkan 后端。
3. `virglrenderer`（`-Dvenus=true`，Vulkan 1.1/1.3 转发）。
4. `rutabaga_gfx_ffi`（Rust，`cargo build --target aarch64-linux-android`，
   CC 指向 NDK clang；生成 `rutabaga_gfx_ffi.pc` + 静态库）。
5. QEMU configure 加 `--enable-rutabaga --enable-virglrenderer`，构建出
   `virtio-gpu-pci-rutabaga`；HengE 下的 kick/完成开销需要和 0031 同样的统计。

## 5. Guest 侧（Windows）硬缺口（不变）

Venus 需要 guest 内的 Vulkan ICD（Mesa venus 仅 Linux）；gfxstream 的 Windows
ICD 未产品化；DXVK 依赖可用 ICD；DWM 走 WDDM。三条路对 Windows 都缺驱动，
所以 Windows 的 3D 卸载在驱动补齐前不可交付。技术验证应先在 Linux ARM64
guest（Alpine `mesa-vulkan-virtio`）上跑 vkcube。

## 6. 下一步

1. 网络恢复后重跑 `gpu3d-probe.sh`，补齐第 4 节 1–4。
2. 在 WSL 以 `--enable-rutabaga` 试编 QEMU，确认 `virtio-gpu-pci-rutabaga`
   设备产物与 HengE 桥接的 kick 开销。
3. Linux guest（Alpine + venus ICD）跑 vkcube 做链路验证；Windows 驱动单独立项。
