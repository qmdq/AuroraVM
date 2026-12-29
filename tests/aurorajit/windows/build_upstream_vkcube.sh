#!/usr/bin/env bash
# Build the unchanged Khronos vkcube source for Windows ARM64 in WSL.
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd)"
work="${AURORA_WSL_CACHE:-$HOME/.cache/auroravm-wsl}/venus-lab/vkcube"
tools=1cb3a319969cf0d3e2315b0a87a27447f55b4167
headers=8864cdc896bbc2a9b6eb36b3218fc9ef57908d77
mingw=llvm-mingw-20261215-ucrt-ubuntu-22.04-x86_64
mingw_sha=7f4e94c4c3a22644d55d161c15c3c0cb4aae2373a83af87e460bb8c0af7058be
mkdir -p "$work"
cd "$work"

download() {
    local archive="$1" url="$2"
    if [[ ! -s "$archive" ]]; then
        curl --fail --location --retry 2 --connect-timeout 20 --max-time 240 "$url" -o "$archive.part"
        mv "$archive.part" "$archive"
    fi
}

download "$mingw.tar.xz" "https://github.com/mstorsjo/llvm-mingw/releases/download/20261215/$mingw.tar.xz"
printf '%s  %s\n' "$mingw_sha" "$mingw.tar.xz" | sha256sum --check --status
[[ -d "$mingw" ]] || tar -xf "$mingw.tar.xz"
download Vulkan-Tools.tar.gz "https://codeload.github.com/KhronosGroup/Vulkan-Tools/tar.gz/$tools"
download Vulkan-Headers.tar.gz "https://codeload.github.com/KhronosGroup/Vulkan-Headers/tar.gz/$headers"
[[ -d "Vulkan-Tools-$tools" ]] || tar -xf Vulkan-Tools.tar.gz
[[ -d "Vulkan-Headers-$headers" ]] || tar -xf Vulkan-Headers.tar.gz

if ! command -v cmake >/dev/null; then
    if [[ ! -x ./tools/bin/cmake ]]; then
        python3 -m venv tools
        ./tools/bin/pip --disable-pip-version-check install --index-url https://pypi.org/simple cmake==3.31.10
    fi
    export PATH="$work/tools/bin:$PATH"
fi
cat > windows-arm64.cmake <<EOF
set(CMAKE_SYSTEM_NAME Windows)
set(CMAKE_SYSTEM_PROCESSOR ARM64)
set(CMAKE_C_COMPILER "$work/$mingw/bin/aarch64-w64-mingw32-clang")
set(CMAKE_CXX_COMPILER "$work/$mingw/bin/aarch64-w64-mingw32-clang++")
set(CMAKE_RC_COMPILER "$work/$mingw/bin/aarch64-w64-mingw32-windres")
EOF
cmake -S "Vulkan-Headers-$headers" -B headers-build -G Ninja "-DCMAKE_INSTALL_PREFIX=$work/headers"
cmake --install headers-build
options=(-DBUILD_CUBE=ON -DBUILD_ICD=OFF -DBUILD_VULKANINFO=OFF -DBUILD_TESTS=OFF -DCOMPILE_CUBE_SHADERS=OFF)
options+=("-DCMAKE_TOOLCHAIN_FILE=$work/windows-arm64.cmake" "-DCMAKE_PREFIX_PATH=$work/headers")
cmake -S "Vulkan-Tools-$tools" -B cube-build -G Ninja -DCMAKE_BUILD_TYPE=Release "${options[@]}"
cmake --build cube-build --target vkcube
mkdir -p "$root/build/venus-lab"
install -m 644 cube-build/cube/vkcube.exe "$root/build/venus-lab/vkcube.exe"
sha256sum "$root/build/venus-lab/vkcube.exe"
"$work/$mingw/bin/aarch64-w64-mingw32-clang" -O2 -Wall -Wextra -Werror \
    "$root/tests/aurorajit/windows/d3d11_readback.c" -ld3d11 \
    -o "$root/build/venus-lab/d3dread.exe"
