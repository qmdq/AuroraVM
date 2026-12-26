#!/usr/bin/env bash
# Probe the host-side prerequisites for the phase-2 3D path
# (virtio-gpu + rutabaga_gfx + virglrenderer/gfxstream, Android aarch64).
# Read-only: reports what exists and what is missing. Run inside WSL.
set -u
NDK="${NDK:-$HOME/.cache/auroravm-wsl/android-ndk-r27c/toolchains/llvm/prebuilt/linux-x86_64}"
PREFIX="${PREFIX:-$HOME/.cache/auroravm-wsl/deps}"
ok=0; fail=0
chk() { # chk NAME "detail"
    if eval "$2" >/dev/null 2>&1; then printf "  [ok]   %s\n" "$1"; ok=$((ok+1))
    else printf "  [MISS] %s\n" "$1"; fail=$((fail+1)); fi
}
echo "== 3D host-side prerequisites (Android aarch64 cross) =="
chk "rust cargo (host)"          "command -v \$HOME/.cargo/bin/cargo"
chk "rust aarch64-linux-android std" "\$HOME/.cargo/bin/rustup target list --installed | grep -qx aarch64-linux-android"
chk "bindgen-cli (QEMU rust bindings)" "command -v \$HOME/.cargo/bin/bindgen"
chk "NDK clang (aarch64-linux-android30)" "test -x $NDK/bin/aarch64-linux-android30-clang"
chk "pkg-config"                 "command -v pkg-config"
chk "libdrm (aarch64 .pc)"       "PKG_CONFIG_LIBDIR=$PREFIX/lib/pkgconfig pkg-config --exists libdrm"
chk "virglrenderer (aarch64 .pc)" "PKG_CONFIG_LIBDIR=$PREFIX/lib/pkgconfig pkg-config --exists virglrenderer"
chk "vulkan headers (NDK sysroot)" "test -f $NDK/sysroot/usr/include/vulkan/vulkan_core.h"
chk "libvulkan.so link stub"     "test -f $NDK/sysroot/usr/lib/aarch64-linux-android/30/libvulkan.so"
chk "rutabaga_gfx_ffi (.pc)"     "PKG_CONFIG_LIBDIR=$PREFIX/lib/pkgconfig pkg-config --exists rutabaga_gfx_ffi"
chk "rutabaga_gfx source"        "test -d \$HOME/.cache/auroravm-wsl/source/rutabaga/rutabaga_gfx"
echo "-- network reachability (10 s each) --"
for u in https://github.com/google/rutabaga_gfx \
         https://chromium.googlesource.com/crosvm/crosvm/+/refs/heads/main/rutabaga_gfx/ \
         https://gitlab.freedesktop.org/virgl/virglrenderer; do
    if curl -sfI --connect-timeout 10 "$u" >/dev/null 2>&1; then printf "  [ok]   %s\n" "$u"
    else printf "  [MISS] %s\n" "$u"; fi
done
echo "ok=$ok miss=$fail"
