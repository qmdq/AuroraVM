#!/usr/bin/env bash
# Run on the device via run-as. Boots the ISO with TCG and a caller-chosen
# GICv3 ITS setting so HAL_INITIALIZATION_FAILED can be attributed to the
# interrupt controller or to the accelerator.
set -uo pipefail
PKG=com.pxkf.qodroid.aurorajit
FOLDER=/data/user/0/$PKG/files/win11
NATIVE=$(dirname "$(pm path $PKG | sed 's/^package://")")/lib/arm64
ITS="${ITS:-off}"
ACCEL="${ACCEL:-tcg,thread=multi}"
CPU="${CPU:-max}"
LOG="its-$ITS.log"
SOCK="its-$ITS.sock"
cd "$FOLDER" || exit 1
rm -f "$SOCK" "$LOG" "its-$ITS.ppm"
export LD_LIBRARY_PATH="$NATIVE"
"$NATIVE/libqemu-system-aarch64.so" \
    -M "virt,gic-version=3,its=$ITS,virtualization=off,acpi=on" \
    -accel "$ACCEL" -cpu "$CPU" -smp 2 -m 4096 \
    -drive if=pflash,unit=0,format=raw,readonly=on,file=code.fd \
    -drive if=pflash,unit=1,format=raw,file=setup-iso-cdrom-vars.fd \
    -drive if=none,id=iso,media=cdrom,format=raw,readonly=on,file=setup-iso.iso \
    -device qemu-xhci,id=usb -device usb-kbd,bus=usb.0 \
    -device usb-tablet,bus=usb.0 \
    -device usb-storage,drive=iso,bus=usb.0,bootindex=1 \
    -device ramfb -display none -nic none \
    -qmp "unix:$SOCK,server,nowait" -serial "file:$LOG" &
echo "pid=$!"
