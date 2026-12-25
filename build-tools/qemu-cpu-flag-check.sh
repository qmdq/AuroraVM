#!/usr/bin/env bash
# Check whether the bundled QEMU accepts -cpu <model>,lse=on for the ARMv8.0
# cores the app exposes. Windows 11 ARM64 requires the ARMv8.1 atomics.
set -uo pipefail
SYS="$HOME/qemu-host/root"
export LD_LIBRARY_PATH="$SYS/usr/lib/x86_64-linux-gnu:$SYS/usr/lib/x86_64-linux-gnu/swtpm"
echo "== cortex-a53 properties =="
"$SYS/usr/bin/qemu-system-aarch64" -M virt -cpu cortex-a53,help 2>&1 | head -40
echo "== flag probes =="
for model in cortex-a53 cortex-a57; do
    for flag in lse=on aarch64-lse=on; do
        out=$("$SYS/usr/bin/qemu-system-aarch64" -M virt -cpu "$model,$flag" \
            -display none -S -monitor none -serial none 2>&1 & sleep 1; kill %1 2>/dev/null; wait 2>/dev/null)
        if [[ -z "$out" ]]; then
            echo "$model,$flag: accepted"
        else
            echo "$model,$flag: $out"
        fi
    done
done
