# Android GPU present path (2026-12-26)

## Implemented

The viewer now prefers Android's GPU display-list path for both VNC and MEMFD
sources. QEMU still sends encoded or raw dirty updates; after they are decoded
into the framebuffer and coalesced by the render loop, Android API 29+
submits the bitmap draw with `HardwareRenderer` and `RenderNode`. Devices
older than API 29 use `SurfaceHolder.lockHardwareCanvas()`; any GPU submit
failure falls back to software canvas on the next Surface. A debug
`present=sw` file override forces the old path.

- File: `app/src/main/java/com/pxkf/qodroid/x11/X11SurfaceRenderer.kt`
- Session switch: `X11ViewModel.preferHwPresent`
- Debug log markers: `gpu-present renderer=HardwareRenderer` and
  `X11Stats ... present=hwr`
- Fallback: any hardware lock/draw/post failure switches back to software canvas.

This removes the per-frame hardware-canvas lock and moves scaling/composition
to Android's RenderThread GPU pipeline. It does not execute guest D3D/OpenGL on
the phone GPU.

## MEMFD AHardwareBuffer fast path

The MEMFD source can now decode into GPU-sampled `AHardwareBuffer`s instead of
an Android `Bitmap`. QEMU's BGRX rows are copied byte-for-byte into RGBA AHBs;
only alpha is forced opaque, and a GPU `ColorFilter` swaps red/blue during
composition. This removes the Java `IntArray -> Bitmap.setPixels` conversion and
the ordinary Bitmap texture upload. It is a 2D present fast path, not Guest 3D
command forwarding.

- Ring: two AHBs (`CPU_WRITE_OFTEN | GPU_SAMPLED_IMAGE`)
- Debug marker: `X11Stats ... present=ahb`
- Fallback: unavailable native allocation/library falls back to Bitmap path.

Input events hold an interactive 30 FPS cap for 750 ms. After the interaction
window, update-driven presents fall to 8 FPS (5 FPS in low-power mode); a truly
static desktop sends no frames and presents no frames.

## Explicit Vulkan present

`libaurora_display.so` now contains a native Vulkan scanout renderer. It imports
the CPU-written `AHardwareBuffer` as a Vulkan sampled image, performs scaling and
BGR-to-RGB swizzle in a fragment shader, and presents through
`VK_KHR_android_surface`. The Direct path deliberately stays black if Vulkan
initialization fails; it does not silently fall back to CPU/Bitmap.

This is the consumer half of the selected AHB producer phase. The baseline still
receives dirty rows from QEMU and copies them into AHB, so it is not yet the
final zero-copy producer. The next step is a QEMU-side AHB producer that sends
buffer handles and dirty rectangles only.

## Not implemented

Windows 11 3D acceleration still requires a guest-side WDDM/Vulkan driver plus
a QEMU host backend. The existing `virtio-gpu-pci` device without a Windows
driver remains Microsoft Basic Display Adapter; rutabaga/gfxstream dependencies
are still not available in the pinned Android build.
