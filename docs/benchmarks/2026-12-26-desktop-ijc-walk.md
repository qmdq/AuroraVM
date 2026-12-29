# Desktop Henge experiments: 0040 and 0041

MEIZU 21 (SM8650), Android ARM64 standalone NDK bench, taskset 80.
This is not a Windows or Snapdragon 8 Elite result. Frequency was not locked.
The prior window-switch profile attributed 5.93% self samples to
hv_xjump_thunk and 4.34% to hv_mmu_walk. These samples do not tell us
the proportion of unchecked EL0 sites or descriptors in main RAM.

## Changes

- HV_XJUMP_USER=1: put_xjump selects a dedicated thunk at translation time
  only for zero flags and no exit check. It uses the padding before ret_salt,
  with a layout assertion. Both ways and miss resolution remain shared.
  A runtime flags branch had regressed kernel way 0 from 1.792 to 2.151 ns;
  that prototype was discarded.
- HV_WALK_RAM=1: check for earlier overlapping slots on RAM registration,
  then reuse main RAM bounds and host base within hv_mmu_walk. Always reload
  each descriptor atomically. Other addresses still use read_desc.
- Unset either variable and restart to disable it. Both default off.
  For exact original machine code use the r0039 build. In particular, r0041
  with the walk switch off measured 20.6505 ns vs 16.293 on in a separate
  run. Do not use that difference as a speedup over r0039.

## Cross-build ABBA

Raw ns/op, A = r0039 (474c2d998d5d), B = r0041 (6e1b97aa63ff).
Each invocation enables only its own switch. 3 million four-level walks
over hot 4 KiB tables in the third RAM slot, 10 million same-site branches
per case. The branch fixture seeds hits, not misses or real JIT hit rates.

    build  walk    EL0-0 EL0-1 EL1-0 EL1-1
    A      17.988  1.793 2.153 1.791 2.150
    B      16.335  1.433 1.791 1.794 2.148
    B      16.235  1.435 1.792 1.791 2.150
    A      17.963  1.792 2.152 1.791 2.147
    A      18.034  1.793 2.151 1.790 2.154
    B      16.302  1.433 1.790 1.791 2.153
    B      16.331  1.500 1.759 1.707 2.088
    A      17.143  1.701 1.997 1.679 2.074

Median reductions: walk 9.2%, EL0 20.0% / 16.8%; EL1 essentially flat.
The rejected wake experiment (c707d8f8866c) took 21.419 vs 21.1895 ns
off for repeated notifications without a sleeping waiter. Across binaries
in a separate slower run, A = 53.269/53.244/52.875/52.082 and experimental
B = 59.185/59.481/59.525/59.974. This does not measure scheduler wakeups.
The experiment is isolated under tests and absent from the final engine.

## Reproduction

    $env:AURORA_BENCH='desktop'
    python tests/aurorajit/build.py
    python tests/aurorajit/desktop_ab.py SERIAL build/bench-desktop/r0041
    python tests/aurorajit/desktop_ab.py SERIAL build/bench-desktop/wake-experiment

For original A, set AURORA_BENCH to pair and build again. Alternate the
two pushed binaries with adb shell HV_WALK_RAM=1 taskset 80 PATH walk
3000000 or HV_XJUMP_USER=1 taskset 80 PATH ijc 10000000.

Both switches off and both on passed validate (TLBI, PAN, faults, SMC,
chained SMC), boundary, counter, kicks and two-vCPU smp-memory at 10000.
Full WSL build succeeded. Pending: actual EL0 miss/SMC stress, mapping
replacement, Windows boot, per-switch desktop traces, idle CPU, frame
pacing and 30-minute soak. No APK deployed.
