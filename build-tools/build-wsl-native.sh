#!/usr/bin/env bash
# Build the actual Aurora Page8 QEMU executable on Ubuntu WSL 2.
# Uses a user-owned Linux cache; never uninstalls anything from Android.
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
HOST_QEMU="${AURORA_QEMU_SOURCE:-$ROOT/../qemu-upstream}"
CACHE="${AURORA_WSL_CACHE:-$HOME/.cache/auroravm-wsl}"
JOBS="${JOBS:-4}"
PIN=005c61c0ef6f6ae615283440b4bb7be51b2c6ddd
SLIRP=26be815b86e8d49add8c9a8b320239b9594ff03d
mkdir -p "$CACHE"/{downloads,source,deps/{include,lib/pkgconfig}}
exec > >(tee "$CACHE/build.log") 2>&1
if [[ "${1:-}" == "--setup" ]]; then
    elevate=()
    if (( EUID != 0 )); then elevate=(sudo); fi
    "${elevate[@]}" apt-get update
    "${elevate[@]}" apt-get install -y --no-install-recommends \
        build-essential git curl unzip xz-utils ca-certificates pkg-config ninja-build \
        python3 python3-pip python3-venv python3-packaging python3-yaml python3-tomli \
        flex bison autoconf automake libtool gettext libglib2.0-dev libglib2.0-bin \
        patch meson
elif [[ -n "${1:-}" ]]; then
    echo "Usage: bash build-tools/build-wsl-native.sh [--setup]" >&2; exit 2
fi
for cmd in git curl unzip ninja meson python3 make pkg-config patch; do
    command -v "$cmd" >/dev/null || { echo "Missing $cmd; run with --setup"; exit 2; }
done
[[ "$(uname -m)" == x86_64 ]] || { echo "This builder requires x86_64 Linux"; exit 2; }
# QEMU vendors its tested Meson version, so use it instead of Ubuntu's
# potentially old system Meson. This needs no PyPI download.
if [[ ! -x "$CACHE/venv/bin/meson" ]]; then
    python3 -m venv --system-site-packages "$CACHE/venv"
    "$CACHE/venv/bin/python" -m pip install --no-index "$HOST_QEMU/python/wheels/meson-1.11.1-py3-none-any.whl" "$HOST_QEMU/python/wheels/pycotap-1.3.1-py3-none-any.whl"
fi
export PATH="$CACHE/venv/bin:$PATH"
fetch() {
    local url="$1" name="$2"
    if [[ ! -s "$CACHE/downloads/$name" ]]; then
        curl -fL --retry 3 --connect-timeout 30 "$url" -o "$CACHE/downloads/$name.part"
        mv "$CACHE/downloads/$name.part" "$CACHE/downloads/$name"
    fi
}
unpack() {
    local name="$1" url="$2" archive="$3"
    fetch "$url" "$archive"
    if [[ ! -d "$CACHE/source/$name" ]]; then
        tar xf "$CACHE/downloads/$archive" -C "$CACHE/source"
    fi
}
export PREFIX="$CACHE/deps"
export NDK_TOOLCHAIN="${NDK_TOOLCHAIN:-$CACHE/android-ndk-r27c/toolchains/llvm/prebuilt/linux-x86_64}"
if [[ ! -x "$NDK_TOOLCHAIN/bin/clang" ]]; then
    fetch https://dl.google.com/android/repository/android-ndk-r27c-linux.zip android-ndk-r27c-linux.zip
    unzip -q -n "$CACHE/downloads/android-ndk-r27c-linux.zip" -d "$CACHE"
fi
LLVM="$NDK_TOOLCHAIN/bin"
export CC="$LLVM/aarch64-linux-android30-clang"
export CXX="$LLVM/aarch64-linux-android30-clang++"
export AR="$LLVM/llvm-ar" RANLIB="$LLVM/llvm-ranlib"
export PKG_CONFIG_LIBDIR="$PREFIX/lib/pkgconfig"
unset PKG_CONFIG_PATH
export PATH="$LLVM:$PATH"
[[ -x "$CC" ]] || { echo "Linux NDK not found: $CC"; exit 2; }

# Native Linux tools, ARM64 Android libraries: never link Ubuntu host libc.
cat > "$CACHE/android-cross.ini" <<EOF
[binaries]
c = '$CC'
cpp = '$CXX'
ar = '$AR'
strip = '$LLVM/llvm-strip'
ranlib = '$RANLIB'
pkg-config = '/usr/bin/pkg-config'
[properties]
sys_root = '$NDK_TOOLCHAIN/sysroot'
pkg_config_libdir = ['$PREFIX/lib/pkgconfig']
[built-in options]
c_args = ['-fPIC','-O2','-I$PREFIX/include']
cpp_args = ['-fPIC','-O2','-I$PREFIX/include']
c_link_args = ['-L$PREFIX/lib','-Wl,-z,max-page-size=16384']
cpp_link_args = ['-L$PREFIX/lib','-Wl,-z,max-page-size=16384']
[host_machine]
system = 'linux'
cpu_family = 'aarch64'
cpu = 'aarch64'
endian = 'little'
EOF
autoconf_dep() {
    local dir="$1" marker="$2"; shift 2
    if [[ ! -s "$PREFIX/lib/$marker" ]]; then
        (cd "$CACHE/source/$dir"; ./configure --host=aarch64-linux-android --prefix="$PREFIX" --enable-static --disable-shared "$@"; make -j"$JOBS"; make install)
    fi
}
meson_dep() {
    local dir="$1" marker="$2"; shift 2
    if [[ ! -s "$PREFIX/lib/$marker" ]]; then
        local out="$CACHE/source/$dir/aurora-android-build"
        if [[ ! -f "$out/build.ninja" ]]; then
            env -u CC -u CXX -u AR -u RANLIB -u CFLAGS -u CPPFLAGS -u LDFLAGS -u PKG_CONFIG_LIBDIR meson setup "$out" "$CACHE/source/$dir" --cross-file "$CACHE/android-cross.ini" --prefix "$PREFIX" --libdir lib --default-library static "$@"
        fi
        ninja -C "$out" -j"$JOBS" install
    fi
}
export CFLAGS="-O2 -fPIC -I$PREFIX/include"
export CPPFLAGS="-I$PREFIX/include"
export LDFLAGS="-L$PREFIX/lib"
unpack pcre2-10.44 https://github.com/PCRE2Project/pcre2/releases/download/pcre2-10.44/pcre2-10.44.tar.gz pcre2-10.44.tar.gz
autoconf_dep pcre2-10.44 libpcre2-8.a
unpack libffi-3.4.6 https://github.com/libffi/libffi/releases/download/v3.4.6/libffi-3.4.6.tar.gz libffi-3.4.6.tar.gz
autoconf_dep libffi-3.4.6 libffi.a
unpack glib-2.82.5 https://download.gnome.org/sources/glib/2.82/glib-2.82.5.tar.xz glib-2.82.5.tar.xz
meson_dep glib-2.82.5 libglib-2.0.a -Dselinux=disabled -Dlibmount=disabled -Dtests=false
unpack pixman-0.44.2 https://cairographics.org/releases/pixman-0.44.2.tar.xz pixman-0.44.2.tar.xz
meson_dep pixman-0.44.2 libpixman-1.a -Da64-neon=disabled
unpack attr-2.5.2 https://download.savannah.gnu.org/releases/attr/attr-2.5.2.tar.gz attr-2.5.2.tar.gz
autoconf_dep attr-2.5.2 libattr.a
# Use the upstream coroutine mechanism; compile its PAC-safe jump shim below.
if [[ ! -s "$PREFIX/lib/libucontext.a" ]]; then
    if [[ ! -d "$CACHE/source/libucontext/.git" ]]; then
        git clone --depth=1 https://github.com/kaniini/libucontext.git "$CACHE/source/libucontext"
    fi
    make -C "$CACHE/source/libucontext" -j"$JOBS" ARCH=aarch64 CC="$CC" EXPORT_UNPREFIXED=yes
    install -Dm644 "$CACHE/source/libucontext/libucontext.a" "$PREFIX/lib/libucontext.a"
    install -Dm644 "$CACHE/source/libucontext/include/libucontext/libucontext.h" "$PREFIX/include/libucontext/libucontext.h"
    install -Dm644 "$CACHE/source/libucontext/arch/common/include/libucontext/bits.h" "$PREFIX/include/libucontext/bits.h"
    printf '%s\n' '#ifndef PODROID_UCONTEXT_SHIM_H' '#define PODROID_UCONTEXT_SHIM_H' '#include_next <ucontext.h>' '#include <libucontext/libucontext.h>' '#define getcontext libucontext_getcontext' '#define makecontext libucontext_makecontext' '#define setcontext libucontext_setcontext' '#define swapcontext libucontext_swapcontext' '#endif' > "$PREFIX/include/ucontext.h"
fi
# Windows-mounted source may have CRLF/filemode differences; clone to the
# WSL filesystem. The original checkout is only read, never edited.
QEMU="$CACHE/source/qemu"
if [[ ! -d "$QEMU/.git" ]]; then
    git -c safe.directory="$HOST_QEMU" clone --no-hardlinks --no-checkout "$HOST_QEMU" "$QEMU"
    git -C "$QEMU" checkout --detach "$PIN"
fi
[[ "$(git -C "$QEMU" rev-parse HEAD)" == "$PIN" ]] || { echo "Unexpected QEMU revision"; exit 2; }
[[ -z "$(git -C "$QEMU" status --porcelain)" ]] || { echo "QEMU source is not clean"; exit 2; }
if [[ ! -d "$QEMU/subprojects/slirp/.git" ]]; then
    git clone https://gitlab.freedesktop.org/slirp/libslirp.git "$QEMU/subprojects/slirp"
    git -C "$QEMU/subprojects/slirp" checkout --detach "$SLIRP"
fi
[[ "$(git -C "$QEMU/subprojects/slirp" rev-parse HEAD)" == "$SLIRP" ]] || { echo "Unexpected slirp revision"; exit 2; }

# Meson downloads wraps into each disposable work/src by default. Seed the
# pinned revisions once in the persistent WSL source tree instead. Prefer
# verified archives fetched by Windows (which can have different connectivity).
seed_wrap() {
    local name="$1" ref="$2" url="$3" patchdir="${4:-}"
    local target="$QEMU/subprojects/$name"
    local archive="$ROOT/build/wsl-subproject-cache/$name-$ref.tar"
    if [[ -d "$target" ]]; then
        if [[ -f "$target/.aurora-pinned-commit" ]] && [[ "$(cat "$target/.aurora-pinned-commit")" == "$ref" ]]; then
            echo "Using cached $name $ref"
            return
        fi
        if [[ -e "$target/.git" ]] && [[ "$(git -C "$target" rev-parse HEAD)" == "$ref" ]]; then
            echo "Using existing pinned checkout: $name"
            return
        fi
        echo "Unexpected existing $target; inspect before replacing it." >&2
        exit 2
    fi
    if [[ -f "$archive" && -f "$archive.sha256" ]]; then
        (cd "$(dirname "$archive")"; sha256sum -c "$(basename "$archive").sha256")
    else
        archive="$CACHE/downloads/$name-$ref.tar"
        if [[ ! -s "$archive" ]]; then
            local candidate found=
            for candidate in "$CACHE"/build-*/work/src/subprojects/"$name"; do
                if [[ -e "$candidate/.git" ]] && git -C "$candidate" cat-file -e "$ref^{commit}" 2>/dev/null; then
                    git -C "$candidate" archive --format=tar --output="$archive.part" "$ref"
                    mv "$archive.part" "$archive"
                    found=1; break
                fi
            done
            if [[ -z "$found" ]]; then
                local fetch_dir
                fetch_dir="$(mktemp -d "$CACHE/source/$name-fetch-XXXXXXXX")"
                git -C "$fetch_dir" init -q
                if ! git -C "$fetch_dir" fetch --depth=1 "$url" "$ref"; then
                    git -C "$fetch_dir" fetch --depth=1 "https://github.com/qemu/$name.git" "$ref"
                fi
                git -C "$fetch_dir" archive --format=tar --output="$archive.part" "$ref"
                mv "$archive.part" "$archive"
            fi
        fi
    fi
    [[ "$(git get-tar-commit-id < "$archive")" == "$ref" ]] || {
        echo "Wrong archive revision for $name" >&2; exit 2;
    }
    local unpacked
    unpacked="$(mktemp -d "$QEMU/subprojects/.$name-seed-XXXXXXXX")"
    tar xf "$archive" -C "$unpacked"
    # Meson would apply this overlay after a fresh wrap download. Since we
    # prepopulate the directory ourselves, install the same overlay explicitly.
    if [[ -n "$patchdir" ]]; then
        cp -a "$QEMU/subprojects/packagefiles/$patchdir/." "$unpacked/"
    fi
    printf '%s\n' "$ref" > "$unpacked/.aurora-pinned-commit"
    mv "$unpacked" "$target"
    echo "Seeded $name $ref"
}
seed_wrap keycodemapdb f5772a62ec52591ff6870b7e8ef32482371f22c6 https://gitlab.com/qemu-project/keycodemapdb.git
seed_wrap dtc b6910bec11614980a21e46fbccc35934b671bd81 https://gitlab.com/qemu-project/dtc.git
seed_wrap berkeley-softfloat-3 b64af41c3276f97f0e181920400ee056b9c88037 https://gitlab.com/qemu-project/berkeley-softfloat-3.git berkeley-softfloat-3
seed_wrap berkeley-testfloat-3 e7af9751d9f9fd3b47911f51a5cfd08af256a9ab https://gitlab.com/qemu-project/berkeley-testfloat-3.git berkeley-testfloat-3

# Stage exact source patch bytes in the Windows project. Copy recipe to Linux
# to avoid building a case-sensitive Linux source tree on NTFS.
variant="${AURORA_VARIANT:-page8}"
[[ "$variant" == page8 || "$variant" == henge-android ]] || exit 2
recipe="$(python3 "$ROOT/build-tools/prepare-aurora-native.py" "$variant" --check-ndk-bin "$LLVM")"
build="$(mktemp -d "$CACHE/build-XXXXXXXX")"
cp -a "$recipe/." "$build/"
ln -s "$QEMU" "$build/qemu"
export CC_SHIM="$CC" AR_SHIM="$AR" SYSROOT_SHIM="$NDK_TOOLCHAIN/sysroot"
bash "$build/apply.sh"
gpu_config=()
gpu_ldflags=
gpu_version=
if [[ -n "${AURORA_VENUS_PREFIX:-}" ]]; then
    venus_prefix="$(realpath -- "$AURORA_VENUS_PREFIX")"
    export PKG_CONFIG_LIBDIR="$PKG_CONFIG_LIBDIR:$venus_prefix/lib/pkgconfig"
    pkg-config --exists rutabaga_gfx_ffi
    patch --batch --fuzz=0 -d "$build/work/src" -p1 < "$ROOT/build-tools/aurorajit/experimental-rutabaga-venus.patch"
    gpu_config+=(--enable-rutabaga-gfx)
    gpu_ldflags="-Wl,-rpath-link,$venus_prefix/lib"
    gpu_version=-venus-lab
    if [[ "${AURORA_NEPTUNE_PROBE:-0}" == 1 ]]; then
        patch --batch --fuzz=0 -d "$build/work/src" -p1 < "$ROOT/build-tools/aurorajit/experimental-rutabaga-neptune.patch"
        patch --batch --fuzz=0 -d "$build/work/src" -p1 < "$ROOT/build-tools/aurorajit/experimental-rutabaga-neptune-scanout.patch"
        patch --batch --fuzz=0 -d "$build/work/src" -p1 < "$ROOT/build-tools/aurorajit/experimental-neptune-ram-slots.patch"
        if [[ "${AURORA_NEPTUNE_FENCE_PROBE:-0}" == 1 ]]; then
            patch --batch --fuzz=0 -d "$build/work/src" -p1 < "$ROOT/build-tools/aurorajit/experimental-rutabaga-neptune-fence.patch"
        fi
        gpu_version=-neptune-lab
    fi
fi
"$CC" -c "$build/work/src/util/qemu_jmp.S" -o "$build/qemu_jmp.o"
"$AR" rcs "$PREFIX/lib/libqemujmp.a" "$build/qemu_jmp.o"
# Configure against the actual patched QEMU source. API 30 is sufficient for
# Android memfd and AAudio; use the same feature set as its pinned build.sh.
mkdir "$build/native"
cd "$build/native"
unset CFLAGS CPPFLAGS LDFLAGS
export PKG_CONFIG=/usr/bin/pkg-config
export HOST_CC=/usr/bin/cc
"$build/work/src/configure" \
    --target-list=aarch64-softmmu --cross-prefix="$LLVM/llvm-" --cc="$CC" --cxx="$CXX" \
    --with-pkgversion="henge-11.1.3-$(cat "$build"/patches/*.patch | sha256sum | cut -c1-10)$gpu_version" \
    --extra-cflags="-O3 -fno-semantic-interposition -I$PREFIX/include" \
    --extra-ldflags="-L$PREFIX/lib -Wl,-z,max-page-size=16384 -Wl,--whole-archive $PREFIX/lib/libucontext.a $PREFIX/lib/libqemujmp.a -Wl,--no-whole-archive $gpu_ldflags" \
    --enable-henge --enable-slirp --enable-vnc --enable-pixman --enable-fdt=internal \
    --enable-virtfs --enable-attr --enable-tpm --enable-pie --with-coroutine=ucontext \
    --disable-kvm --disable-gtk --disable-sdl --disable-dbus-display --disable-gio --disable-libudev --disable-werror --disable-zstd \
    --disable-alsa --disable-pa --disable-docs --disable-guest-agent --disable-modules \
    --disable-capstone --disable-malloc-trim --disable-keyring --disable-l2tpv3 \
    --disable-plugins --disable-replication --disable-vhost-crypto --disable-vhost-kernel \
    --disable-vhost-vdpa --disable-vhost-user -Ddefault_library=static "${gpu_config[@]}"
for feature in CONFIG_TCG CONFIG_VNC CONFIG_PIXMAN CONFIG_VIRTFS CONFIG_ATTR CONFIG_SLIRP; do
    grep -Eq "^#define $feature([[:space:]]|$)" config-host.h config-target.h aarch64-softmmu-config-target.h 2>/dev/null || {
        echo "Required QEMU feature not detected: $feature"; exit 4;
    }
done
ninja -j"$JOBS" qemu-system-aarch64
mkdir -p "$recipe/native-build"
"$LLVM/llvm-strip" --strip-debug -o "$recipe/native-build/q-henge" qemu-system-aarch64
(cd "$recipe/native-build"; sha256sum q-henge > q-henge.sha256)
binary="$recipe/native-build/q-henge"
"$LLVM/llvm-readelf" -d "$binary" | grep NEEDED
if [[ "$variant" == henge-android ]]; then
    echo "Stock Henge control (kept outside the APK): $binary"
    exit 0
fi
if [[ "${AURORA_BUILD_ONLY:-0}" == 1 || -n "$gpu_version" ]]; then
    printf '\nStandalone ARM QEMU: %s\nBuild log: %s\n' "$binary" "$CACHE/build.log"
    exit 0
fi
install_args=()
old="$ROOT/app/src/main/jniLibs/arm64-v8a/libqemu-system-aarch64.so"
if [[ -f "$old" && -n "${AURORA_REPLACE_SHA256:-}" ]]; then
    [[ "$(sha256sum "$old" | cut -d' ' -f1)" == "$AURORA_REPLACE_SHA256" ]] || exit 5
    cp "$old" "$recipe/previous-arm-engine.so"
    install_args+=(--replace)
fi
python3 "$ROOT/build-tools/install-aurora-native.py" "$recipe" "$binary" "${install_args[@]}"
printf '\nVerified ARM QEMU: %s\nBuild log: %s\n' "$binary" "$CACHE/build.log"
