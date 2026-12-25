# Repository Guidelines

## Project Structure

AuroraVM is an Android app (Kotlin/Compose, `app/`) that runs QEMU 11 with the
HengE ARM64 translator (no KVM, no root). Native engine changes do not edit a
QEMU checkout directly: they are patch series in `build-tools/aurorajit/NNNN-*.patch`
applied by `build-tools/prepare-aurora-native.py`. `0018`/`0022` touch QEMU's NVMe
device, the rest touch `accel/henge/engine`. Docs live in `docs/` with measured
results under `docs/benchmarks/`; tooling and on-device harnesses are in
`tests/aurorajit/`. Two long-lived branches: `stable` (device-verified engine) and
`test` (newer patches), see `docs/RELEASE_CHANNELS.md`.

## Build, Test, and Development Commands

- `wsl -e bash -lc 'cd <repo> && JOBS=10 bash build-tools/build-wsl-native.sh'`
  cross-builds the engine into `app/src/main/jniLibs/arm64-v8a/`. Pass
  `AURORA_REPLACE_SHA256=<current .so hash>` to replace an existing binary.
- `python build-tools/prepare-aurora-native.py page8 --check-ndk-bin <ndk>` runs
  the engine-side compile check only.
- `.\gradlew.bat -PauroraLab=true :app:assembleDebug` builds the lab APK
  (`com.pxkf.qodroid.aurorajit`). Unit tests: `:app:testDebugUnitTest`.
- Device: `python tests/aurorajit/windows_bench.py <serial> --disk ... --cool-to 60`
  (WinPE disk benchmark), `tests/aurorajit/build.py` + `build_linux.py` (engine bench),
  `adb shell content call --uri content://<pkg>.control --method qemu-get`.

## Coding Style

Kotlin follows the existing Compose patterns (`Podroid*` components, DataStore via
`SettingsRepository.pref`). Engine C is kernel style: 4-space indent, `snake_case`,
comments explain why, not what. Every engine change needs an A/B switch (env var or
device property) and a regression in `tests/aurorajit/bench.c` when it touches
translation, TLB, JIT or SMC. Never invent numbers: a benchmark result is only
recorded after it ran on the device or under `qemu-aarch64`.

## Testing Guidelines

Run the bench regression (`validate`, `kicks`, `smp-memory`, `boundary`, `counter`,
`chained_smc`) on the phone and in WSL before promoting. Windows/WinPE boot is the
gate for firmware-visible changes; reset AAVMF VARS between harness runs.

## Commits and Pull Requests

Use an imperative subject that states the change and, when useful, the measured
effect; explain root cause and verification in the body. Keep each patch module in
its own commit with its doc under `docs/benchmarks/`.

## Agent Notes

The workspace path contains non-ASCII characters: run Gradle from `X:` via `subst`
for unit tests (the test worker fails otherwise), and delete
`app/build/kspCaches` + `app/build/kotlin` when switching roots. Never edit
`qemu-henge/` (pinned upstream clone) or the user's disk images.
