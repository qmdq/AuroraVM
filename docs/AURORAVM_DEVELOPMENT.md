# AuroraVM development: native differential build

## Current ARM64 lab build

The opt-in `-PauroraLab=true` debug build installs as
`com.pxkf.qodroid.aurorajit` alongside the upstream app. The launcher still
uses the Henge accelerator name. Verify the executable hash and the
`executed poll-qalign-v7 split-wx` receipt. See the
[device report](benchmarks/2026-12-24/README.md) and
[repeatable test commands](../tests/aurorajit/README.md).
The earlier staging and ADPF notes below describe intermediate builds.

This fork retains the Qodroid application ID and data layout. Its display name
is AuroraVM. The upstream Qodroid and Henge copyright and license remain in
place. Do not redistribute proprietary Windows images or keys.

## Source identity and changes

* Henge is pinned to `28d4e2906703e241d50eb184437dcea0d062da09` via the submodule.
* Its `build.sh`/`apply.sh` require QEMU v11.1.3, exactly
  `005c61c0ef6f6ae615283440b4bb7be51b2c6ddd`. Do not substitute current QEMU main.
* `qemu-henge/patches/0001-henge-engine.patch` creates the actual engine, including
  `accel/henge/engine/core/{translate.c,dispatch.c,mmu.c,hv.h}`. The 0002 patch
  integrates engine and QEMU accelerator/vCPU threads. Henge already uses
  direct ARM64 emission, software TLB guards, direct chaining and AOT records;
  do not duplicate those facilities or assume translation is single-threaded.
* `build-tools/aurorajit/0006-aurorajit-page8.patch` changes the TLB tag bias
  to seven bytes and computes the additional width guard for scalar and grouped
  accesses. `0007` removes the redundant eight-byte recheck, separates the AOT
  format version, requires split JIT mappings and emits a thread-local receipt
  after an actual translated block returns. These are experimental changes,
  not a validated production optimization. Stock Henge is the control.
* The Android status screen detects actual named Henge/TCG vCPU threads from
  procfs. Unreadable or unrecognized names are unknown; a thread name does not
  prove that guest code has executed. Page8 execution receipt is a separate
  native log marker. The UI does not yet distinguish Page8 from stock Henge.

## Build separately

On a Linux native build host, initialize the submodule over HTTPS, obtain
the exact upstream QEMU source with its required subprojects (including slirp),
and prepare Android NDK and ARM64 static cross-dependencies/wrappers as required
by `qemu-henge/build.sh`. The upstream dependency environment must be supplied;
the following is not a complete dependency installer.

```sh
git submodule sync --recursive
git submodule update --init --recursive
git clone --depth 1 --branch v11.1.3 --recurse-submodules https://github.com/qemu/qemu.git ../qemu-upstream
git -C ../qemu-upstream rev-parse HEAD
python3 build-tools/prepare-aurora-native.py henge --qemu ../qemu-upstream
python3 build-tools/prepare-aurora-native.py page8 --qemu ../qemu-upstream
```

The prepare script prints a unique recipe directory under `build/aurora-native`.
For each recipe, with `DEPS`, `NDK_TOOLCHAIN`, and `WRAPS` configured for the
upstream script, run the following. Use separate freshly allocated output
directories for each variant; never point BUILD at a shared or valuable directory.

```sh
# Set RECIPE to the directory printed by prepare-aurora-native.py.
BUILD="$RECIPE/native-build" bash "$RECIPE/build.sh"
python3 build-tools/install-aurora-native.py "$RECIPE" "$RECIPE/native-build/q-henge"
```

The install script verifies the local build checksum, recipe version marker,
ELF architecture, entry point, 16 KB alignment and absence of W+X load
segments. It is not a cryptographic signature or trust mechanism for third-party
binaries. Use only your own trusted build. A differing app binary requires
explicit `--replace`. Install one variant at a time, retaining both original
native outputs for comparison. Build the remaining original Qodroid native
components and assets according to `build-all.sh`, taking care not to replace
the selected QEMU binary. Audit the APK contents before installing it.

## Verification record (2026-12-23)

* Both recipe stages applied the engine patches on isolated extracted source.
* Page8 actual engine and engine-side QEMU bridge compiled to a static Android
  ARM64 archive with NDK 27.1.12297006. This is not a linked QEMU executable.
* QEMU source tree and Linux native builder dependencies are not available in
  the current workspace. Full QEMU linking, Gradle build, APK and device tests
  remain pending. The app's Kotlin tests are not yet executed.
* `python build-tools/test-install-aurora-native.py` exercises synthetic ELF
  validation only, not a real executable.

## Next acceptance gates

1. Link both variants and verify version and vCPU receipt on the same device.
2. Run instruction/MMU differential tests versus stock Henge and TCG, including
   cross-page vector/atomic access, page faults, ASID invalidation, executable
   page writes and multiple vCPUs. No production default change until these pass.
3. Compare matched CPU, memory, Windows boot, app launch, input latency, power
   and thermal measurements, at least five runs per configuration; record median
   and P95 and 30-minute/2-hour stability. Current production measurements: N/A.
4. Profile actual execution and identify hotspots before selecting the next
   optimization. Async tiered JIT, new fastmem/shadow pages, GPU, TPM backend
   and hardware AVF/Gunyah acceleration are not delivered by this patch set.

## CPU efficiency overlay (2026-12-24)

`0008-aurorajit-cpu-efficiency.patch` is part of the **actual ARM64 QEMU**
Page8 recipe, not the standalone JIT diagnostic. It caches the diagnostic
switches per vCPU, avoids unconditional timing and sysreg classification on
normal external exits, and moves wake/park counters off the normal path. It
also defaults halt polling to zero: the existing vCPU loop enters this path
with BQL held, so polling can delay other vCPUs and device work. A bounded
`HENGE_HALT_POLL_NS=100000` remains available for debug A/B (0–100 us).
Per-thread diagnostic class counters avoid shared writes. The guest run,
interrupt handling, BQL handoff and blocking wait paths are unchanged.

The design follows the game optimization principle of reducing unnecessary
CPU work rather than forcing maximum clocks. The native ADPF follow-up below
uses a measured execution batch rather than a guest frame deadline;
reporting a fabricated frame workload would not be a valid performance hint.
The Android UI process also cannot create a hint session for arbitrary QEMU
subprocess threads: a native session would need to be created in QEMU itself.

To build the actual optimized Fork APK on a configured Linux cross-build host:

```sh
# Build/restore the original supporting assets and non-ARM native binaries first.
# Set DEPS, NDK_TOOLCHAIN, WRAPS to your known pinned Henge build environment.
./build-all.sh aurora --qemu ../qemu-upstream --replace
```

The command stages a fresh Page8+CPU recipe, builds the actual ARM64 QEMU,
keeps a copy of the previous ARM executable when replacing it, installs the
verified ELF into app/jniLibs, builds the ordinary app debug APK and checks
that its embedded ARM binary exactly matches the freshly built executable.
It does not install anything on the phone or overwrite x86 QEMU. The older
`qemu` build command is still the original control and can overwrite the ARM
binary, so do not run it after `aurora` unless that is intentional.

Current verification: the complete overlay applies to the pinned Henge engine
and QEMU bridge source; the engine-side archive compiles. The modified
`henge-accel-ops.c` requires the configured QEMU build to compile/link. Full APK
and performance validation are pending (missing slirp source, Linux build
access and supporting APK components on the current host). No speedup is
claimed before an actual VM A/B result.

## Hot JIT compilation and Android performance hints (2026-12-24)

`0009-aurorajit-jit-coalesce.patch` operates in the actual Henge dispatcher,
not the diagnostic APK. Existing live block lookup and chaining remain the
source of truth. On an SMP cold miss, a small per-machine advisory atomic
claim table lets a competing vCPU defer at most twice through the normal
dispatch loop (which services interrupts, TLBI and stop-the-world requests).
No translation mutex is held while deferring; the ordinary translation path
remains the bounded fallback. A claim owner rechecks the authoritative block
hash before compilation; a contended fallback rechecks before placing code,
so it can avoid consuming additional JIT arena space when another vCPU won.
A newly published block also immediately populates its existing per-vCPU jump
cache. The existing PA, flags, RAM epoch, page-generation and W^X checks are
retained. No new persistent AOT format or cross-address replay is introduced.

The experiment can be disabled using `HV_NO_TRANSLATE_COALESCE=1` in the debug
engine environment. `HV_STATS` emits `aurora-jit: deferred, reacquired,
late_reuse, duplicate` cumulative counters for the new build. Counter values
are evidence of individual code paths, not a percentage speed increase. A
full VM comparison must evaluate cold Windows boot, retranslation rate,
JIT arena consumption, SMP throughput, WFI latency, and stability.

`RenderPerformanceHints.kt` integrates Android Performance Hint Manager (API
31+) in the actual X11 renderer's dedicated HandlerThread. A successfully
posted frame reports measured elapsed work, including the damage bitmap copy
and present, with the target from the configured frame cap. The target is
updated when that cap changes. API 35+ requests power efficiency when the
app or system is saving power; older versions suspend hints in that mode.
Severe thermal status closes the session until safe again, and surface
teardown closes it on the owning render thread. Unsupported devices and API
failures retain ordinary rendering. No CPU frequencies, affinity, thermal
limits, or thread priorities are forced. See Android developer documentation:
https://developer.android.com/reference/android/os/PerformanceHintManager
and https://developer.android.com/ndk/reference/group/a-performance-hint.

This session optimizes the app's frame-rendering CPU work and **does not**
claim to hint the QEMU child-process vCPU threads. QEMU has no reliable
frame deadline for arbitrary guest code, and Android sessions must target
threads in their own process group. The separate native vCPU integration is described below; it does not
reuse this rendering session.

Local validation: overlay applies in sequence and NDK compilation of the
engine-side static archive passes. The modified renderer and ADPF classes
compile together against Android SDK 36.1 using local Kotlin 2.1.21 and a
minimal BuildConfig stub; this is not a full Gradle app build. Full QEMU
linkage, APK build and MEIZU 21 runtime profiling remain pending. Gradle's
default cache is not writable in the current execution environment.

## Native vCPU ADPF (2026-12-24)

The Page8 recipe now includes `0010-aurorajit-vcpu-adpf.patch`. It registers
the real Linux TID at QEMU's Henge vCPU thread creation and unregisters it
on exit. Each VM owns an optional native worker and per-vCPU mailboxes. No
Android binder or session calls run on the translating/executing vCPU or
under QEMU's BQL. Non-Android builds use inert stubs.

Measurement: a work unit is a contiguous batch of 32 returns from
`hv_enter` (not 32 guest instructions or 32 unique translated blocks:
chaining can execute several blocks per return). Measure CLOCK_MONOTONIC
and CLOCK_THREAD_CPUTIME_ID only at the boundaries. This includes dispatcher
and JIT work between returns. Discard incomplete batches on WFI, powered-off
or stop-the-world paths, flush, compile-contention retry, and return from
hv_run; reject wall times over 100 ms or CPU time below half of elapsed time.
This filter reduces idle contamination, but cannot classify every possible
guest wait and can exclude heavily preempted useful work. There is no
guest FPS claim.

The worker takes the latest completed batch per vCPU at the Android
preferred update rate (at least 20 ms between polls). It calibrates from
eight observed samples in one active burst, then targets 90% of the measured
median, clamped to 50 us–100 ms. This is an experimental performance goal,
not a deadline provided by the guest. Each session reports subsequent actual
elapsed batch duration; the thread CPU time is used as a validity filter.
Bounded mailboxes coalesce samples, and generation tags reject stale samples
from earlier thread lifetimes. Sessions close after inactivity (at least
500 ms, or three polling intervals), unbind, severe/unknown thermal state,
report failure or VM destruction. Thermal status is polled once per second.
The detached helper owns its lifetime separately from the engine, so VM
teardown does not wait for a binder call. There is no affinity pinning,
forced frequency, priority change, or thermal bypass in this feature.

In debug builds, Henge with app low-power mode disabled enables the experiment
by default. In `files/henge-debug.conf`:

```properties
HV_ADPF_VCPU=1
# HV_ADPF_VCPU=0       # A/B control; restart VM
# HV_ADPF_TARGET_US=2000  # optional fixed target: 50–100000 us
```

Release and other native callers default off unless explicitly enabled in
the engine environment. The Android API is resolved dynamically from
libandroid.so; missing APIs, a missing manager, or rejected sessions fall
back to normal guest execution. Android can still choose not to boost,
depending on OS/device policy. Log markers `aurora-adpf: vcpu=... tid=...
target_ns=...` and `actual_ns=... report accepted` distinguish successful
session creation from a successful report; neither proves a frequency
change or a speedup.

Validation on the current host: staged overlay sequence including 0010
applies, and NDK r27.1 compiles the actual engine-side ARM64 archive with
both vCPU bridge symbols and sampler symbols present. Symbol inspection
shows no hard import of APerformanceHint/AThermal. QEMU-side compilation,
full APK installation and on-device measurements are still pending. For
A/B, restart identical VMs with HV_ADPF_VCPU=0 and 1, confirm accepted
reports and real vCPU TIDs, compare CPU workload throughput, P95 latency,
idle power, temperature and sustained performance, including pause/resume
and vCPU teardown. Do not infer a benefit from session creation alone.

### MEIZU 21 native smoke test (2026-12-24)

ADB detected MEIZU 21 (SM8650, Android API 36). Its performance hint
service reported support and a preferred update rate of 16,666,666 ns.
A diagnostic executable linked the exact patched ARM64 engine archive,
ran the real Henge guest dispatcher and registered its execution thread
using the new native bind function. The diagnostic disabled chaining
and reproduced the normal QEMU 1 ms kicker to exercise the dispatcher
sampling path. It is not an installed QEMU/Windows VM benchmark; the
existing four-vCPU VM was left running unchanged.

- ADPF enabled: session TID 11730, target 32,859,750 ns; an actual
  work duration of 37,316,250 ns was accepted by Android.
- `dumpsys performance_hint` independently confirmed the active session
  from shell UID 2000 on that TID, allowed by process state and not
  force-paused. After exit the session disappeared.
- Guest differential result correct for 2 billion synthetic loop iterations.
- One matched 1-billion-iteration pair: off 1,256,009,010 ns; on
  1,255,190,207 ns; both correct. This single pair does not establish
  a speedup (and the diagnostic workload and UID differ from the app).
- Device thermal status 0 after the run. The temporary device executable
  was removed; installed apps and guest storage were not modified.

The subsequent WSL build resolved the earlier slirp and SDK issues.
The APK and ARM64 app-UID checks passed. The ADPF probe alone establishes
neither a production performance gain nor sustained Windows throughput.

## Guest instruction counters and monitoring (2026-12-24)

`0016-aurorajit-guest-insns.patch` adds `guest_insns` and per-vCPU
`guest_insns_n` to the HengE dispatcher. The counter is incremented at block
entry from the block's guest instruction count and only while
`-accel henge,stats=N` is active, so a normal launch does not pay for it.
The engine prints an `aurora:` line with the estimated guest instruction
rate, per-vCPU rates, indirect branch misses, translation-lock waits and
average translation latency. The execution receipt is now `stats-v9`.

The app parses that block in `HengeStats.kt`, keeps the last 60 samples and
shows a 60-second guest-MIPS curve plus JIT, MMU, interrupt, WFI and AOT
counters on the Status screen. The interval is user-selectable (off/1/2/5 s)
and applies after a VM restart. JSON and CSV exports contain counters only.
Guest MIPS is a block-entry estimate, not retired instructions; TLB hit rate,
lock wait and context switches remain unavailable and are shown as such.

Build identity: recipe `page8-e2143de8c1`, engine
`henge-11.1.3-e2143de8c1`, SHA-256
`ce0fedea046122eabc87193eb507f362034b226f7a42d7d4224917b8cbdf9e8a`,
APK `2c5fec816ad3cfaca0b6ba3d39d746101c5820ae86878ed7bc81322bf7a7ef9f`.
The engine and APK were rebuilt and checked (16 KiB alignment, v2 signature,
APK payload hash), and the parser unit tests pass. On MEIZU 21 the installed
app-UID engine reached Linux PID 1 under TCG and Henge, printed the
`stats-v9` receipt and the `aurora: guest-insns` line, rendered the counter
panel, and booted the existing Windows 11 ARM64 WinPE image to
`AURORA_WINPE_ARM64_READY` at 115.3 s (2 vCPU / 2048 MiB). A Status-screen
crash was fixed: `readPidFile()` now returns null when `qemu.pid` is missing
instead of throwing `FileNotFoundException`. See
`docs/benchmarks/2026-12-24-stats-v9/README.md`.
