#!/usr/bin/env bash
# Build the headless DXVK libraries required by the experimental Neptune renderer.
set -euo pipefail

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
cache="${AURORA_WSL_CACHE:-$HOME/.cache/auroravm-wsl}"
ndk="${NDK_TOOLCHAIN:-$cache/android-ndk-r27c/toolchains/llvm/prebuilt/linux-x86_64}"
work="$cache/venus-lab"
dxvk=a2d7cdf0fa8999390788539acb4fa58906e3ae72
source="$work/source/dxvk-$dxvk"
build="$work/dxvk-neptune-android-build"
out="$root/build/venus-lab/neptune"
export PATH="$work/glslang-tools/usr/bin:$cache/venv/bin:$PATH"

test -f "$work/android.ini"
command -v glslang >/dev/null || command -v glslangValidator >/dev/null

fetch() {
    local destination="$1" repository="$2" commit="$3"
    if [[ -f "$destination/.aurora-source-commit" ]] &&
       [[ "$(cat "$destination/.aurora-source-commit")" == "$commit" ]]; then
        return
    fi
    local archive="$work/dxvk-$commit.tgz"
    if [[ ! -s "$archive" ]]; then
        curl --fail --location --retry 2 --connect-timeout 10 --max-time 90 \
            "https://codeload.github.com/$repository/tar.gz/$commit" -o "$archive.part"
        mv "$archive.part" "$archive"
    fi
    mkdir -p "$destination"
    tar -xf "$archive" --strip-components=1 -C "$destination"
    printf '%s\n' "$commit" > "$destination/.aurora-source-commit"
}

if [[ ! -f "$source/meson.build" ]]; then
    fetch "$source" osy/dxvk "$dxvk"
fi
cd "$source"
fetch include/native/directx Joshua-Ashton/mingw-directx-headers 9df86f2341616ef1888ae59919feaa6d4fad693d
fetch include/spirv KhronosGroup/SPIRV-Headers 04f10f650d514df88b76d25e83db360142c7b174
fetch include/vulkan KhronosGroup/Vulkan-Headers 5d94bb4dcc968cccce1f601324fcaf3eda92a52b
fetch subprojects/dxbc-spirv doitsujin/dxbc-spirv 0e79a703db8b23004c77dbabacf25ed2d41f0bd9
fetch subprojects/dxbc-spirv/submodules/spirv_headers KhronosGroup/SPIRV-Headers c8ad050fcb29e42a2f57d9f59e97488f465c436d
fetch subprojects/libdisplay-info doitsujin/libdisplay-info 275e6459c7ab1ddd4b125f28d0440716e4888078
fetch subprojects/directx-native osy/directx-native 5f17578dafb97d107abcc81d4e439bcc27d3ae88

python3 - <<'PY'
from pathlib import Path

changes = (
    (Path("subprojects/directx-native/meson.build"), "elif system == 'linux'",
     "elif system in ['linux', 'android']"),
    (Path("src/dxvk/dxvk_device.cpp"),
     """    if (m_features.core.features.shaderInt16 && m_features.vk12.shaderFloat16)
      m_shaderOptions.flags.set(DxvkShaderCompileFlag::Supports16BitArithmetic);""",
     """    // On Android Turnip, a min16 color interpolated across a D2D clear
    // quad can leave an opaque triangle in an otherwise transparent mask.
    // Promote minimum precision to 32 bits on the GPU for this backend.
    bool allowMin16 = true;
#if defined(__ANDROID__) && defined(DXVK_WSI_HEADLESS)
    if (m_adapter->matchesDriver(VK_DRIVER_ID_MESA_TURNIP)
     && env::getEnvVar("AURORA_NEPTUNE_NATIVE_MIN16") != "1") {
      allowMin16 = false;
      Logger::info("Aurora Neptune: promoting Turnip minimum precision shaders to 32 bits");
    }
#endif
    if (allowMin16 && m_features.core.features.shaderInt16 && m_features.vk12.shaderFloat16)
      m_shaderOptions.flags.set(DxvkShaderCompileFlag::Supports16BitArithmetic);"""),
    (Path("src/dxvk/dxvk_device_info.cpp"), '      ENABLE_EXT(khrSwapchain, true),',
     '''#if defined(__ANDROID__) && defined(DXVK_WSI_HEADLESS)
      ENABLE_EXT(khrSwapchain, env::getEnvVar("DXVK_WSI_DRIVER") != "Headless"),
#else
      ENABLE_EXT(khrSwapchain, true),
#endif'''),
)
for path, old, new in changes:
    source = path.read_text()
    if new in source:
        continue
    if source.count(old) != 1:
        raise SystemExit(f"Unexpected Android DXVK build context in {path}")
    path.write_text(source.replace(old, new, 1))

header = '#include "../util/util_env.h"\n'
for path in (Path("src/dxvk/dxvk_device_info.cpp"), Path("src/dxvk/dxvk_device.cpp")):
    source = path.read_text()
    if header not in source:
        path.write_text(header + source)
PY

if [[ ! -f "$build/build.ninja" ]]; then
    meson setup "$build" --cross-file "$work/android.ini" \
        --prefix "$work/android-neptune" --libdir lib -Dbuildtype=release \
        -Dnative_headless=true -Dnative_sdl2=disabled -Dnative_sdl3=disabled -Dnative_glfw=disabled \
        -Denable_d3d8=false -Denable_d3d9=false -Denable_d3d10=false
fi
ninja -C "$build" -j"${JOBS:-8}"
mkdir -p "$out"
install -m 644 "$build/src/d3d11/libdxvk_d3d11.so" "$build/src/dxgi/libdxvk_dxgi.so" "$out/"
for test in context_blt_test shared_import_test; do
    "$ndk/bin/aarch64-linux-android30-clang++" -std=c++17 -O2 \
        -Iinclude/native/windows -Iinclude/native/directx -Isubprojects/directx-native/include \
        -Wl,-z,max-page-size=16384 "tests/native/$test.cpp" -ldl -o "$out/${test//_/-}"
done
"$ndk/bin/aarch64-linux-android30-clang++" -std=c++17 -O2 \
    -Iinclude/native/windows -Iinclude/native/directx -Isubprojects/directx-native/include \
    -Wl,-z,max-page-size=16384 "$root/tests/aurorajit/neptune_mask_probe.cpp" -ldl -o "$out/neptune-mask-probe"
install -m 644 "$ndk/sysroot/usr/lib/aarch64-linux-android/libc++_shared.so" "$out/"
printf 'Android headless DXVK and upstream test: %s\n' "$out"
