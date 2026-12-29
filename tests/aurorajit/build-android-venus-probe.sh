#!/usr/bin/env bash
# Build only the isolated Venus renderer against the existing Aurora Android NDK.
set -euo pipefail

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
cache="${AURORA_WSL_CACHE:-$HOME/.cache/auroravm-wsl}"
ndk="${NDK_TOOLCHAIN:-$cache/android-ndk-r27c/toolchains/llvm/prebuilt/linux-x86_64}"
work="$cache/venus-lab"
prefix="$work/android"
virgl=dd0652b13e589c4c124ea79123a3adcd85173f4f
epoxy=1.5.10
export PATH="$cache/venv/bin:$PATH"
export PKG_CONFIG_LIBDIR="$prefix/lib/pkgconfig"
unset PKG_CONFIG_PATH

test -x "$ndk/bin/aarch64-linux-android30-clang"
mkdir -p "$work/source" "$prefix/lib/pkgconfig" "$work/ndk-compat/log" "$work/ndk-compat/cutils"

archive() {
    local source="$1" url="$2"
    if [[ ! -d "$work/source/$source" ]]; then
        curl --fail --location --retry 2 --connect-timeout 20 --max-time 90 "$url" -o "$work/$source.tar.gz"
        tar -xf "$work/$source.tar.gz" -C "$work/source"
        test -d "$work/source/$source"
    fi
}

archive "libepoxy-$epoxy" "https://codeload.github.com/anholt/libepoxy/tar.gz/refs/tags/$epoxy"
archive "virglrenderer-$virgl" "https://codeload.github.com/utmapp/virglrenderer/tar.gz/$virgl"

# The imported Mesa utilities expect platform headers that the NDK omits.
cat > "$work/ndk-compat/log/log.h" <<'EOF'
#pragma once
#include <android/log.h>
#define LOG_PRI(priority, tag, ...) __android_log_print(priority, tag, __VA_ARGS__)
EOF
cat > "$work/ndk-compat/cutils/properties.h" <<'EOF'
#pragma once
#include <string.h>
#include <sys/system_properties.h>
#define PROPERTY_KEY_MAX 32
#define PROPERTY_VALUE_MAX PROP_VALUE_MAX
static inline int property_get(const char *key, char *value, const char *fallback)
{
    int length = __system_property_get(key, value);
    if (length || !fallback)
        return length;
    size_t limit = PROPERTY_VALUE_MAX - 1;
    size_t count = strnlen(fallback, limit);
    memcpy(value, fallback, count);
    value[count] = '\0';
    return (int)count;
}
EOF

cat > "$work/android.ini" <<EOF
[binaries]
c = '$ndk/bin/aarch64-linux-android30-clang'
cpp = '$ndk/bin/aarch64-linux-android30-clang++'
ar = '$ndk/bin/llvm-ar'
strip = '$ndk/bin/llvm-strip'
pkg-config = '/usr/bin/pkg-config'
[properties]
pkg_config_libdir = ['$PKG_CONFIG_LIBDIR']
[built-in options]
c_args = ['-fPIC','-I$work/ndk-compat']
cpp_args = ['-fPIC','-I$work/ndk-compat']
c_link_args = ['-Wl,-z,max-page-size=16384','-llog']
cpp_link_args = ['-Wl,-z,max-page-size=16384']
[host_machine]
system = 'android'
cpu_family = 'aarch64'
cpu = 'aarch64'
endian = 'little'
EOF

cat > "$PKG_CONFIG_LIBDIR/egl.pc" <<EOF
Name: EGL
Description: Android NDK EGL
Version: 1.5
Libs: -lEGL
EOF

common=(--cross-file "$work/android.ini" --prefix "$prefix" --libdir lib)
if [[ ! -f "$work/epoxy-build/build.ninja" ]]; then
    epoxy_options=(--default-library static -Dglx=no -Degl=yes -Dx11=false -Dtests=false)
    meson setup "$work/epoxy-build" "$work/source/libepoxy-$epoxy" "${common[@]}" "${epoxy_options[@]}"
fi
meson install -C "$work/epoxy-build"

virgl_options=(-Dbuildtype=release -Dvenus=true -Dplatforms=[] -Dtests=false -Ddrm-renderers=[] -Dunstable-apis=true)
virgl_source="$work/source/virglrenderer-$virgl"
virgl_build="$work/virgl-android-build"
if [[ "${AURORA_NEPTUNE_PROBE:-0}" == 1 ]]; then
    directx=942bd55dc51c06ec6b905bbf64ebab8e913aed43
    archive "directx-native-$directx" "https://codeload.github.com/osy/directx-native/tar.gz/$directx"
    stage="$work/android-neptune-src"
    virgl_build="$work/virgl-neptune-android-build"
    prefix="$work/android-neptune"
    virgl_options+=(-Dneptune=true)
    mkdir -p "$stage"
    if [[ ! -d "$stage/virglrenderer-$virgl" ]]; then
        cp -a "$virgl_source" "$stage/"
    fi
    virgl_source="$stage/virglrenderer-$virgl"
    if [[ ! -d "$stage/directx-native-$directx" ]]; then
        cp -a "$work/source/directx-native-$directx" "$stage/"
    fi
    ln -sfn "$stage/directx-native-$directx" "$virgl_source/subprojects/directx-native"
    python3 - "$virgl_source" <<'PY'
from pathlib import Path
import sys

root = Path(sys.argv[1])
changes = (
    (root / "subprojects/directx-native/meson.build",
     "elif system == 'linux'", "elif system in ['linux', 'android']"),
    (root / "src/meson.build",
     "if host_machine.system() == 'linux'\n      virgl_sources += 'neptune/npt_hostmem.c'",
     "if host_machine.system() in ['linux', 'android']\n      virgl_sources += 'neptune/npt_hostmem.c'"),
)
for path, old, new in changes:
    source = path.read_text()
    if new not in source:
        if source.count(old) != 1:
            raise SystemExit(f"Unexpected Neptune build file {path}")
        path.write_text(source.replace(old, new, 1))
PY
fi
if [[ ! -f "$virgl_build/build.ninja" ]]; then
    meson setup "$virgl_build" "$virgl_source" --cross-file "$work/android.ini" \
        --prefix "$prefix" --libdir lib "${virgl_options[@]}"
fi
meson install -C "$virgl_build"
mkdir -p "$prefix/bin"

cc="$ndk/bin/aarch64-linux-android30-clang"
common_c=(-O2 -Wall -Wextra -Wl,-z,max-page-size=16384)
"$cc" "${common_c[@]}" -shared -fPIC -Wl,-soname,libvulkan.so.1 \
    "$root/build-tools/aurora_venus_loader.c" -ldl -o "$prefix/lib/libvulkan.so.1"
"$cc" "${common_c[@]}" -I"$prefix/include" -L"$prefix/lib" \
    "$root/tests/aurorajit/android_venus_renderer_probe.c" -lvirglrenderer \
    -o "$prefix/bin/venus-renderer-probe"
"$cc" "${common_c[@]}" "$root/tests/aurorajit/android_vulkan_backend_probe.c" \
    -lvulkan -ldl -o "$prefix/bin/vulkan-backend-probe"
printf 'Android Venus prefix: %s\n' "$prefix"
