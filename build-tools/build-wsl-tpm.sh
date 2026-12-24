#!/usr/bin/env bash
# Android ARM64 swtpm for the AuroraJIT debug APK. Uses the NDK and GLib
# dependency cache prepared by build-wsl-native.sh.
set -euo pipefail
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cache=${AURORA_WSL_CACHE:-$HOME/.cache/auroravm-wsl}
ndk=${NDK_TOOLCHAIN:-$cache/android-ndk-r27c/toolchains/llvm/prebuilt/linux-x86_64}
jobs=${JOBS:-8}
[[ -x "$ndk/bin/aarch64-linux-android30-clang" && -f "$cache/deps/lib/pkgconfig/glib-2.0.pc" ]] ||
    { echo "Prepare the Android NDK and GLib cache with build-wsl-native.sh first." >&2; exit 2; }
mkdir -p "$cache/tpm-downloads"
work=$(mktemp -d "$cache/tpm-build-XXXXXXXX")
echo "TPM build directory: $work"
cd "$work"

fetch() {
    local archive=$1 url=$2 sum=$3 file="$cache/tpm-downloads/$1"
    if [[ ! -f "$file" ]]; then
        curl -fLsS --retry 2 "$url" -o "$file.part"
        mv "$file.part" "$file"
    fi
    printf '%s  %s\n' "$sum" "$file" | sha256sum -c
    tar xf "$file"
}

fetch openssl-3.5.10.tar.gz https://github.com/openssl/openssl/releases/download/openssl-3.5.10/openssl-3.5.10.tar.gz \
    809c73022dfbda5dc7c6c6908cb838d59cbbace61c02f4e6b5cbf0b3c456ca03
fetch libtpms-0.10.3.tar.gz https://codeload.github.com/stefanberger/libtpms/tar.gz/refs/tags/v0.10.3 \
    624b1bb12f0c491c1bcad7ea5255997a3b2620a05daae3d6ad0f803891cb4723
fetch swtpm-0.10.2.tar.gz https://codeload.github.com/stefanberger/swtpm/tar.gz/refs/tags/v0.10.2 \
    f61cf6f1e9bbcb4cefb30b70cafaf1c4df54c6961e65cfa63830e8ad0e220134
fetch libtasn1-4.20.0.tar.gz https://ftp.gnu.org/gnu/libtasn1/libtasn1-4.20.0.tar.gz \
    92e0e3bd4c02d4aeee76036b2ddd83f0c732ba4cda5cb71d583272b23587a76c
fetch json-glib-1.10.8.tar.xz https://download.gnome.org/sources/json-glib/1.10/json-glib-1.10.8.tar.xz \
    55c5c141a564245b8f8fbe7698663c87a45a7333c2a2c56f06f811ab73b212dd

prefix=$work/deps
export PATH="$cache/venv/bin:$ndk/bin:$PATH"
(
    export ANDROID_NDK_ROOT
    ANDROID_NDK_ROOT=$(realpath "$ndk/../../../..")
    cd openssl-3.5.10
    ./Configure android-arm64 -D__ANDROID_API__=30 --prefix="$prefix" --libdir=lib \
        no-shared no-module no-tests
    make -j"$jobs" build_libs
    make install_dev
) > openssl.log 2>&1

export CC="$ndk/bin/aarch64-linux-android30-clang"
export AR="$ndk/bin/llvm-ar" RANLIB="$ndk/bin/llvm-ranlib"
export PKG_CONFIG_LIBDIR="$prefix/lib/pkgconfig:$cache/deps/lib/pkgconfig"
export CPPFLAGS="-I$prefix/include -I$cache/deps/include"
export LDFLAGS="-L$prefix/lib -L$cache/deps/lib -Wl,-z,max-page-size=16384"
export CFLAGS="-O2 -fPIC -fPIE"
(
    cd libtpms-0.10.3
    sed -i 's/\bindex(/strchr(/g' src/tpm2/RuntimeProfile.c
    autoreconf -fi
    ./configure --host=aarch64-linux-android --prefix="$prefix" --libdir="$prefix/lib" \
        --disable-shared --enable-static --with-openssl --without-tpm1
    make -j"$jobs" -C src
    make -C src install
    make -C include install
    make install-pkgconfigDATA
) > libtpms.log 2>&1
(
    cd libtasn1-4.20.0
    ./configure --host=aarch64-linux-android --prefix="$prefix" --libdir="$prefix/lib" \
        --disable-shared --enable-static --disable-doc
    make -j"$jobs" -C lib
    make -C lib install
) > libtasn1.log 2>&1

# The cache's .pc files already contain absolute Android include paths.
sed '/^sys_root =/d' "$cache/android-cross.ini" > android-cross.ini
(
    meson setup json-build json-glib-1.10.8 --cross-file android-cross.ini --prefix "$prefix" \
        --libdir lib --default-library static -Dintrospection=disabled -Dtests=false -Dgtk_doc=disabled
    ninja -C json-build -j"$jobs" install
) > json-glib.log 2>&1

mkdir bin
printf '%s\n' '#!/bin/sh' 'exec /usr/bin/pkg-config --static "$@"' > bin/pkg-config
chmod +x bin/pkg-config
(
    cd swtpm-0.10.2
    export PATH="$work/bin:$PATH" LIBS="-lcrypto -ldl"
    sed -i 's/\bindex(/strchr(/g' src/swtpm/check_algos.c src/swtpm/common.c
    autoreconf -fi
    ./configure --host=aarch64-linux-android --prefix="$prefix" --without-cuse --without-gnutls \
        --without-selinux --without-seccomp --disable-tests --disable-shared --enable-static
    make -j"$jobs" -C src/swtpm swtpm
) > swtpm.log 2>&1

out=$root/app/build/aurora-tpm
libs=$out/jniLibs/arm64-v8a
licenses=$out/assets/licenses/tpm2
mkdir -p "$libs" "$licenses"
"$ndk/bin/llvm-strip" --strip-debug -o "$libs/libswtpm.so" swtpm-0.10.2/src/swtpm/swtpm
"$ndk/bin/llvm-readelf" --program-headers --dynamic "$libs/libswtpm.so"
cp swtpm-0.10.2/COPYING "$licenses/swtpm.txt"
cp libtpms-0.10.3/LICENSE "$licenses/libtpms.txt"
cp openssl-3.5.10/LICENSE.txt "$licenses/openssl.txt"
cp libtasn1-4.20.0/COPYING.LESSERv2 "$licenses/libtasn1.txt"
cp json-glib-1.10.8/COPYING "$licenses/json-glib.txt"
cp "$cache/source/glib-2.82.5/COPYING" "$licenses/glib.txt"
cp "$cache/source/libffi-3.4.6/LICENSE" "$licenses/libffi.txt"
cp "$cache/source/pcre2-10.44/LICENCE" "$licenses/pcre2.txt"
sha256sum "$libs/libswtpm.so"
