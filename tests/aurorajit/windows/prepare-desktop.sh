#!/usr/bin/env bash
# Only operate on newly created files, never a host block device. The WIM
# must be a private, disposable extraction from the original ISO.
set -euo pipefail
[[ $# == 3 || $# == 4 ]] ||
    { echo 'Usage: prepare-desktop.sh extracted.wim index new-base.qcow2 [new-overlay.qcow2]'; exit 2; }
src=$(realpath -e "$1")
index=$2
out=$(realpath -m "$3")
[[ -f "$src" && "$index" =~ ^[1-9][0-9]*$ && ! -e "$out" && ! -L "$3" ]]
overlay=
if [[ $# == 4 ]]; then
    overlay=$(realpath -m "$4")
    [[ "$overlay" != "$out" && "$(dirname "$overlay")" == "$(dirname "$out")" &&
       ! -e "$overlay" && ! -L "$4" ]]
fi
here=$(dirname "$(realpath "$0")")
work=$(mktemp -d -p "$(dirname "$src")" avm-desktop-XXXXXXXX)
echo "$work"
cd "$work"
wiminfo "$src" "$index" > info
grep -iE 'Name:|Architecture:|Edition ID:|Total Bytes:' info
grep -qi 'Architecture:.*arm64' info
grep -qi 'Edition ID:.*Professional' info
cp "$here/desktop-audit.xml" answer.xml
printf 'add answer.xml /Windows/Panther/unattend.xml\n' | wimupdate "$src" "$index"
size=65536
offset=317
truncate -s "${size}M" layout.raw
sgdisk -n 1:2048:+300M -t 1:ef00 -c 1:EFI -n 2:0:+16M -t 2:0c01 -c 2:MSR \
    -n 3:0:$(((size-1)*2048-1)) -t 3:0700 -c 3:Windows layout.raw
sgdisk -v -p layout.raw
sgdisk -i 3 layout.raw | grep -F "First sector: $((offset*2048)) "
dd if=layout.raw of=prefix bs=1M count=$offset conv=sparse status=none
dd if=layout.raw of=suffix bs=1M skip=$((size-1)) conv=sparse status=none
truncate -s 300M esp
mkfs.fat -F 32 -h 2048 -n AVMBOOT esp
dd if=esp of=prefix bs=1M seek=1 conv=notrunc,sparse status=none
truncate -s "$((size-offset-1))M" windows.ntfs
mkntfs -F -Q -s 512 -p $((offset*2048)) -H 255 -S 63 -L AuroraWin11 windows.ntfs
wimapply "$src" "$index" windows.ntfs
ntfsls -p /Windows windows.ntfs | grep -i '^explorer.exe$'
ntfscat windows.ntfs /Windows/Panther/unattend.xml | cmp - answer.xml
ntfsfix -n windows.ntfs
qemu-img convert -p -m 8 -O qcow2 -o cluster_size=65536 prefix windows.ntfs suffix "$out"
qemu-img check "$out"
qemu-img info "$out"
sha256sum "$out"
if [[ -n "$overlay" ]]; then
    # 128 KiB / 32 subclusters = 4 KiB. Aligned first writes to the
    # overlay can allocate one subcluster without copying the backing cluster.
    (set -o noclobber; : > "$overlay")
    qemu-img create -q -f qcow2 -F qcow2 -b "$(basename "$out")" \
        -o cluster_size=131072,extended_l2=on "$overlay"
fi
