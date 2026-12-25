#!/usr/bin/env bash
# Exercise the patched Henge engine with Linux ARM64 guest code running under TCG.
set -euo pipefail

if [[ $# != 2 ]]; then
    echo "Usage: bash $0 /path/to/patched/qemu-source /path/to/output" >&2
    exit 2
fi
fixture_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
engine=$(cd -- "$1/accel/henge/engine" && pwd)
mkdir -p -- "$2"
output=$(cd -- "$2" && pwd)
compiler=${AURORA_REGMAP_CC:-aarch64-linux-gnu-gcc}
tcg=${AURORA_REGMAP_TCG:-qemu-aarch64}
common=(-O2 -g -march=armv8.1-a -ffixed-x18 -D_GNU_SOURCE
        -I"$engine/core" -I"$engine/host" -I"$engine/compat" -I"$engine/devices")
objects=()
for file in "$engine/core/"*.c "$engine/devices/gicv3.c" "$engine/compat/plat_linux.c" \
            "$engine/host/jit_region_linux.c"; do
    object="$output/$(basename "${file%.c}").o"
    extra=()
    if [[ $(basename "$file") == mmu.c ]]; then extra=(-mgeneral-regs-only); fi
    "$compiler" "${common[@]}" "${extra[@]}" -include "$engine/compat/hv_posix_compat.h" \
        -c "$file" -o "$object"
    objects+=("$object")
done
"$compiler" "${common[@]}" -c "$engine/host/enter_elf.S" -o "$output/enter_elf.o"
objects+=("$output/enter_elf.o")
"$compiler" "${common[@]}" -static "$fixture_dir/regmap_diff.c" "$fixture_dir/regmap_diff.S" \
    "${objects[@]}" -pthread -ldl -latomic -o "$output/regmap-diff"
"$compiler" "${common[@]}" -static "$fixture_dir/bench.c" "$fixture_dir/fixtures.S" \
    "${objects[@]}" -pthread -ldl -latomic -o "$output/regmap-existing-checks"

for enabled in 0 1; do
    export HV_AURORA_REGMAP=$enabled
    "$tcg" "$output/regmap-diff" | tee "$output/regmap-$enabled.txt"
    for fixture in 'validate 1' 'boundary 8192' 'narrow-boundary 8192' 'pair-boundary 8192' \
                   'vec-boundary 8192' 'smp-compute 10000 2' 'smp-memory 10000 2' 'kicks 1'; do
        read -r -a args <<< "$fixture"
        "$tcg" "$output/regmap-existing-checks" "${args[@]}"
    done | tee "$output/regression-$enabled.txt"
done
