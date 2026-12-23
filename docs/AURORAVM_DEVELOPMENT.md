# AuroraVM development: native differential build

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
