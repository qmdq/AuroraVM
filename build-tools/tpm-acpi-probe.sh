#!/usr/bin/env bash
# Reproduce the ARM virt TPM 2.0 ACPI exposure without a phone.
#
# Boots AAVMF with a swtpm-backed tpm-tis-device, waits for the firmware to
# install the ACPI tables, dumps low guest memory and looks for the TPM2
# table and the DSDT _HID. Runs entirely inside the user's home directory.
set -uo pipefail

ROOT="$HOME/qemu-host"
SYS="$ROOT/root"
WORK="$ROOT/probe"
FW="${1:-/mnt/c/Users/33043/OneDrive/Desktop/临时/hqodroid/AuroraVM-fork/app/src/main/assets/qemu/AAVMF_CODE.fd}"

mkdir -p "$SYS" "$WORK"

if [[ "${FETCH:-1}" == 1 ]]; then
    echo "== resolving packages =="
    apt-get install --print-uris -y qemu-system-arm swtpm 2>/dev/null |
        grep -o "https\?://[^']*" >"$WORK/uris.txt"
    cat "$WORK/uris.txt"
    cd "$ROOT/debs"
    xargs -n1 -P4 curl -fsSLO <"$WORK/uris.txt"
fi

for deb in "$ROOT"/debs/*.deb; do
    dpkg -x "$deb" "$SYS"
done

export LD_LIBRARY_PATH="$SYS/usr/lib/x86_64-linux-gnu:$SYS/usr/lib/x86_64-linux-gnu/swtpm:$SYS/usr/lib"
QEMU="$SYS/usr/bin/qemu-system-aarch64"
SWTPM="$SYS/usr/bin/swtpm"

echo "== missing libraries =="
ldd "$QEMU" | grep -i "not found" || echo "qemu: none"
ldd "$SWTPM" | grep -i "not found" || echo "swtpm: none"

echo "== versions =="
"$QEMU" --version | head -1
"$SWTPM" --version | head -1

echo "== booting AAVMF with tpm-tis-device =="
rm -f "$WORK/mem.bin" "$WORK/swtpm.sock"
rm -rf "$WORK/state"
mkdir -p "$WORK/state"
chmod 700 "$WORK/state"
echo "== swtpm startup =="
echo "state: $(ls -ld "$WORK/state") $(ls -a "$WORK/state" | tr '\n' ' ')"
"$SWTPM" socket --tpm2 --tpmstate "dir=$WORK/state,mode=0600,lock" \
    --ctrl "type=unixio,path=$WORK/swtpm.sock" --log "file=$WORK/swtpm.log" &
swtpm_pid=$!
for _ in $(seq 40); do [[ -S "$WORK/swtpm.sock" ]] && break; sleep 0.25; done
echo "socket: $(ls -l "$WORK/swtpm.sock" 2>&1)"
echo "alive: $(kill -0 "$swtpm_pid" 2>/dev/null && echo yes || echo no)"

(
    # ARM virt places guest RAM at 1 GiB, so low memory is MMIO, not ACPI.
    sleep 12
    echo "pmemsave 0x40000000 0x20000000 \"$WORK/paused.bin\""
    sleep 1
    echo cont
    sleep 20
    # ARM virt places guest RAM at 1 GiB, so low memory is MMIO, not ACPI.
    echo "pmemsave 0x40000000 0x20000000 \"$WORK/mem.bin\""
    sleep 3
    echo quit
) | timeout 90 "$QEMU" -M virt,acpi=on,gic-version=3 -cpu cortex-a57 -m 512 -S \
    -bios "$FW" -display none -serial "file:$WORK/serial.log" -monitor stdio \
    -L "$SYS/usr/share/qemu" -L "$SYS/usr/lib/ipxe/qemu" \
    -chardev "socket,id=chr0,path=$WORK/swtpm.sock" \
    -tpmdev emulator,id=tpm0,chardev=chr0 \
    -device "tpm-tis-device,tpmdev=tpm0${PPI:+,ppi=on}" >"$WORK/qemu.log" 2>&1
kill "$swtpm_pid" 2>/dev/null

echo "== persistent state =="
echo "while paused: $(ls "$WORK/state" 2>/dev/null | tr '\n' ' ')"
echo "after cont:  $(ls "$WORK/state" 2>/dev/null | tr '\n' ' ')"
echo "== firmware console =="
tr -d '\r' <"$WORK/serial.log" | tail -5
echo "== swtpm log =="
tail -3 "$WORK/swtpm.log"
echo "== guest memory =="
ls -la "$WORK/mem.bin"
echo "TPM2 table: $(grep -a -c 'TPM2' "$WORK/mem.bin") occurrence(s)"
echo "DSDT _HID MSFT0101: $(strings "$WORK/mem.bin" | grep -c 'MSFT0101') occurrence(s)"
echo "== TPM2 table bytes =="
off=$(grep -a -b -o 'TPM2' "$WORK/mem.bin" | head -1 | cut -d: -f1)
if [[ -n "${off:-}" ]]; then
    echo "offset $off"
    dd if="$WORK/mem.bin" bs=1 skip="$off" count=64 2>/dev/null | od -An -tx1
    echo "start method at offset 48:"
    dd if="$WORK/mem.bin" bs=1 skip=$((off + 48)) count=4 2>/dev/null | od -An -tx1
fi
echo "== DSDT TPM0 =="
hid=$(grep -a -b -o 'MSFT0101' "$WORK/mem.bin" | head -1 | cut -d: -f1)
if [[ -n "${hid:-}" ]]; then
    dd if="$WORK/mem.bin" bs=1 skip=$((hid - 8)) count=96 2>/dev/null | od -An -tx1z
fi
