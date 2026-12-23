#!/usr/bin/env bash
# Build a disposable ARM64 UEFI/WinPE lab disk. The ISO is read-only.
set -euo pipefail
[[ $# == 2 || ( $# == 3 && $3 == --provision-desktop ) ]] ||
    { echo "Usage: make-winpe.sh source.iso new.img [--provision-desktop]"; exit 2; }
here=$(dirname "$(realpath "$0")")
iso="$(realpath -e "$1")"
out="$(realpath -m "$2")"
[[ -f "$iso" && ! -e "$out" && ! -L "$2" ]] || exit 2
seven="${SEVEN_ZIP:-7z}"
tmp="$(mktemp -d)"
trap 'rm -rf -- "$tmp"' EXIT
cd "$tmp"
"$seven" x -y "$iso" -omedia efi boot bootmgr.efi sources/boot.wim > extract.log
wim=media/sources/boot.wim
test -s media/efi/boot/bootaa64.efi
test -s media/efi/microsoft/boot/bcd
test -s media/boot/boot.sdi
wimlib-imagex info "$wim" | grep -Ei 'Boot Index|Architecture|Name:|Version:'
index=$(wimlib-imagex info "$wim" | awk '/^Boot Index:/ {print $NF}')
[[ "$index" =~ ^[1-9][0-9]*$ ]]
wimlib-imagex info "$wim" "$index" | grep -qi 'Architecture:.*arm64'
# Run only a version and architecture probe. Never partition, install or
# touch any attached disk. WinPE's X: is recreated on every restart.
printf '%s\r\n' '[LaunchApps]' '%SYSTEMROOT%\System32\cmd.exe, /k X:\AuroraCheck.cmd' > winpeshl.ini
printf '%s\r\n' '@echo off' 'title AuroraVM ARM64 WinPE' 'ver' \
    'echo CPU: %PROCESSOR_ARCHITECTURE%' \
    'if /i "%PROCESSOR_ARCHITECTURE%"=="ARM64" echo AURORA_WINPE_ARM64_READY' \
    'echo Running from RAM. Type wpeutil shutdown to power off.' > AuroraCheck.cmd
if [[ $# == 3 ]]; then
    sed 's/\r$//;s/$/\r/' "$here/provision.cmd" > AuroraCheck.cmd
fi
printf '%s\n' 'add winpeshl.ini /Windows/System32/winpeshl.ini' 'add AuroraCheck.cmd /AuroraCheck.cmd' |
    wimlib-imagex update "$wim" "$index" --threads=3
wimlib-imagex verify "$wim" 2>&1 | tr '\r' '\n' | tail -2
truncate -s 896M esp.img
mkfs.fat -F 32 -n AURORAPE -h 2048 esp.img
mcopy -s -i esp.img media/* ::/
mdir -i esp.img ::/efi/boot ::/sources
fsck.fat -n esp.img
truncate -s 900M win.img
sgdisk -n 1:2048:+896M -t 1:ef00 -c 1:AuroraPE win.img
dd if=esp.img of=win.img bs=1M seek=1 conv=notrunc,sparse status=none
sgdisk -v win.img
cp -n --sparse=always win.img "$out"
sha256sum "$out"
