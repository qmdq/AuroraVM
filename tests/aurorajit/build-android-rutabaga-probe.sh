#!/usr/bin/env bash
# Build the Android rutabaga FFI for the Venus and optional Neptune lab.
set -euo pipefail

cache="${AURORA_WSL_CACHE:-$HOME/.cache/auroravm-wsl}"
ndk="${NDK_TOOLCHAIN:-$cache/android-ndk-r27c/toolchains/llvm/prebuilt/linux-x86_64}"
work="$cache/venus-lab"
prefix="$work/android"
rutabaga=481477db08f02c1067011393c43551ee469a5eee
neptune="${AURORA_NEPTUNE_PROBE:-0}"
if [[ "$neptune" == 1 ]]; then
    prefix="$work/android-neptune"
fi
export PATH="$HOME/.cargo/bin:$PATH"
export CARGO_TARGET_AARCH64_LINUX_ANDROID_LINKER="$ndk/bin/aarch64-linux-android30-clang"
export CC_aarch64_linux_android="$CARGO_TARGET_AARCH64_LINUX_ANDROID_LINKER"
export CXX_aarch64_linux_android="$ndk/bin/aarch64-linux-android30-clang++"
export AR_aarch64_linux_android="$ndk/bin/llvm-ar"
export PKG_CONFIG_ALLOW_CROSS=1
export PKG_CONFIG_LIBDIR="$prefix/lib/pkgconfig"
if [[ "$neptune" == 1 ]]; then
    export PKG_CONFIG_LIBDIR="$PKG_CONFIG_LIBDIR:$work/android/lib/pkgconfig"
fi
export CARGO_TARGET_DIR="$work/rutabaga-build"
export CARGO_HOME="$work/cargo-home"
export CARGO_NET_RETRY=2
export CARGO_HTTP_TIMEOUT=25
unset PKG_CONFIG_PATH

pkg-config --atleast-version 1.3.0 virglrenderer
source="$work/source/rutabaga_gfx-$rutabaga"
if [[ ! -d "$source" ]]; then
    curl --fail --location --retry 2 --connect-timeout 20 --max-time 90 "https://codeload.github.com/magma-gpu/rutabaga_gfx/tar.gz/$rutabaga" -o "$work/rutabaga.tar.gz"
    tar -xf "$work/rutabaga.tar.gz" -C "$work/source"
fi
if [[ "$neptune" == 1 ]]; then
    neptune_source="$work/source/rutabaga-neptune-$rutabaga"
    if [[ ! -d "$neptune_source" ]]; then
        cp -a "$source" "$neptune_source"
    fi
    source="$neptune_source"
fi
cd "$source"
# The upstream Cargo package omits AOSP's nativewindow crate. This lab uses
# fd-backed Venus blobs, so compile out its optional AHB-specific branches.
python3 - "$neptune" <<'PY'
from pathlib import Path
import sys

manifest = Path("Cargo.toml")
text = manifest.read_text()
feature = 'aurora_dma_buf_only = []'
if feature not in text:
    manifest.write_text(text.replace("[features]\n", f"[features]\n{feature}\n", 1))

cfg = 'target_os = "android"'
omit_ahb = 'not(feature = "aurora_dma_buf_only")'
for name in ("ahb", "formats", "gralloc"):
    path = Path("src/rutabaga_gralloc") / f"{name}.rs"
    text = path.read_text().replace(f"cfg({cfg})", f"cfg(all({cfg}, {omit_ahb}))")
    path.write_text(text)
renderer = Path("src/virgl_renderer.rs")
text = renderer.read_text().replace(
    f"cfg(all({cfg}, virgl_renderer_unstable))",
    f"cfg(all({cfg}, virgl_renderer_unstable, {omit_ahb}))",
)
renderer.write_text(text)

core = Path("src/rutabaga_core.rs")
old = ".use_venus(local_capset_enabled(RUTABAGA_CAPSET_VENUS))"
new = old + "\n                .use_render_server(local_capset_enabled(RUTABAGA_CAPSET_VENUS))"
text = core.read_text()
if ".use_render_server(local_capset_enabled(RUTABAGA_CAPSET_VENUS)" not in text:
    if text.count(old) != 1:
        raise SystemExit("Unexpected rutabaga Venus renderer setup")
    core.write_text(text.replace(old, new, 1))

if sys.argv[1] == "1":
    # This separate build links UTM's virglrenderer. Its Neptune capset 7
    # and renderer flag 15 overlap upstream Magma and ROCm respectively.
    def update(path, old, new, count=1):
        text = path.read_text()
        if new in text:
            return
        if text.count(old) != count:
            raise SystemExit(f"Unexpected Neptune port context in {path}")
        path.write_text(text.replace(old, new))

    flags = Path("src/rutabaga_utils.rs")
    update(flags, "pub fn use_rocm(self, v: bool) -> VirglRendererFlags {",
           """pub fn use_neptune(self, v: bool) -> VirglRendererFlags {
        self.set_flag(1 << 15, v)
    }

    pub fn use_rocm(self, v: bool) -> VirglRendererFlags {""")
    update(core, 'component: RutabagaComponentType::Magma,\n        name: "magma"',
           'component: RutabagaComponentType::VirglRenderer,\n        name: "neptune"')
    update(core, '| capset_enabled(RUTABAGA_CAPSET_ROCM);',
           '| capset_enabled(RUTABAGA_CAPSET_MAGMA);')
    update(core, '.use_render_server(local_capset_enabled(RUTABAGA_CAPSET_VENUS))',
           '.use_render_server(local_capset_enabled(RUTABAGA_CAPSET_VENUS)\n'
           '                    || local_capset_enabled(RUTABAGA_CAPSET_MAGMA))')
    update(core, '.use_rocm(local_capset_enabled(RUTABAGA_CAPSET_ROCM));',
           '.use_neptune(local_capset_enabled(RUTABAGA_CAPSET_MAGMA));')
    update(core, '| (1 << RUTABAGA_CAPSET_ROCM);', '| (1 << RUTABAGA_CAPSET_MAGMA);')
    update(core, 'push_capset(RUTABAGA_CAPSET_DRM);\n                    push_capset(RUTABAGA_CAPSET_ROCM);',
           'push_capset(RUTABAGA_CAPSET_DRM);\n                    push_capset(RUTABAGA_CAPSET_MAGMA);',
           count=2)

    # Windows uses empty submits to schedule fences. An empty Rust byte slice
    # can carry a dangling address of 1, which virglrenderer rejects even at
    # zero dwords. Keep the submit (and any input fences) intact.
    update(renderer, 'let dword_count = (commands.len() / size_of::<u32>()) as i32;',
           '''let dword_count = (commands.len() / size_of::<u32>()) as i32;
        let mut empty_buffer = 0u32;
        let buffer = if commands.is_empty() {
            std::ptr::addr_of_mut!(empty_buffer).cast::<c_void>()
        } else {
            commands.as_mut_ptr().cast::<c_void>()
        };''')
    update(renderer, '                commands.as_mut_ptr() as *mut c_void,',
           '                buffer,', count=2)
PY
if ! rustup target list --installed | grep -qx aarch64-linux-android; then
    rustup target add aarch64-linux-android
fi
if [[ ! -s Cargo.lock ]]; then
    cargo generate-lockfile
fi
cargo rustc --locked --release --target aarch64-linux-android -p rutabaga_gfx_ffi --features rutabaga_gfx/virgl_renderer,rutabaga_gfx/aurora_dma_buf_only -- -C link-arg=-Wl,-soname,librutabaga_gfx_ffi.so

install -m 755 "$CARGO_TARGET_DIR/aarch64-linux-android/release/librutabaga_gfx_ffi.so" "$prefix/lib/"
install -D -m 644 ffi/src/include/rutabaga_gfx_ffi.h "$prefix/include/rutabaga_gfx/rutabaga_gfx_ffi.h"
cat > "$prefix/lib/pkgconfig/rutabaga_gfx_ffi.pc" <<EOF
Name: rutabaga_gfx_ffi
Description: Android rutabaga FFI (experimental graphics build)
Version: 0.1.90
Cflags: -I$prefix/include
Libs: -L$prefix/lib -lrutabaga_gfx_ffi
EOF
printf 'Android rutabaga prefix: %s\n' "$prefix"
