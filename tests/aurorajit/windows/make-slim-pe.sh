#!/usr/bin/env bash
# Reuse a local AuroraVM WinPE disk produced by make-winpe.sh.
# Its FAT32 EFI partition begins at LBA 2048 (512-byte sectors).
set -euo pipefail
[[ $# == 2 ]] || { echo 'Usage: make-slim-pe.sh avm-winpe.img new-servicing.img'; exit 2; }
source_image=$(realpath -e "$1")
output=$(realpath -m "$2")
script="$(dirname "$(realpath "$0")")/slim-offline.cmd"
[[ -f "$source_image" && ! -e "$output" && ! -L "$2" ]]
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cd "$work"
cp --sparse=always "$source_image" servicing.img
mcopy -i servicing.img@@1048576 ::/sources/boot.wim boot.wim
test -s boot.wim
sed 's/\r$//;s/$/\r/' "$script" > AuroraCheck.cmd
index=$(wiminfo boot.wim | awk '/^Boot Index:/ {print $NF}')
[[ "$index" =~ ^[1-9][0-9]*$ ]]
wiminfo boot.wim "$index" | grep -qi 'Architecture:.*arm64'
printf 'add AuroraCheck.cmd /AuroraCheck.cmd\n' | wimupdate boot.wim "$index"
wimextract boot.wim "$index" /AuroraCheck.cmd --to-stdout | cmp - AuroraCheck.cmd
mcopy -o -i servicing.img@@1048576 boot.wim ::/sources/boot.wim
(
    set -o noclobber
    cat servicing.img > "$output"
)
sha256sum "$output"
