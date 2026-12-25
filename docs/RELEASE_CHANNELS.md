# AuroraVM Release Channels

Two long-lived branches carry the lab build (`-PauroraLab=true`, package
`com.pxkf.qodroid.aurorajit`):

| Branch   | Engine patches              | versionName                    |
----------|-----------------------------|--------------------------------|
| `test`   | newest                      | `2.0.7-AuroraJIT-rNNNN-Test`   |
| `stable` | verified on the target phone| `2.0.7-AuroraJIT`              |

Both branches keep the same applicationId and versionCode, so a test APK
installs over a stable one with `adb install -r` (and back again) without
`-d`, and the VM disks and settings are preserved.

## Rules

- `auroraChannel` / `auroraEngineRev` in `app/build.gradle.kts` and the set of
  engine patches present in `build-tools/aurorajit/` are the only differences
  between the two branches.
- `prepare-aurora-native.py` stages every `*.patch` in `build-tools/aurorajit/`
  into the full QEMU build. Its `page8` regex only selects patches for the
  isolated engine-side compile check, so it cannot keep a patch out of the
  engine. Stable therefore must not carry the patch file at all; test adds it,
  and the merge back to stable brings it along.
- Engine patches are selected when the native engine is built, not when the
  APK is assembled. After switching branches, run
  `build-tools/build-wsl-native.sh` before `assembleDebug`, otherwise the APK
  silently ships whatever engine binary is already in
  `app/src/main/jniLibs/arm64-v8a/`.
- Before shipping, compare the SHA-256 of `lib/arm64-v8a/libqemu-system-aarch64.so`
  inside the APK with the engine that was built for that channel.

## Promoting test to stable

1. Confirm the test APK boots the guest on the target phone.
2. `git checkout stable && git merge test`.
3. Set `auroraChannel = "stable"` in `app/build.gradle.kts` and commit
   ("Promote rNNNN to stable"). Keep the patch selector regex from `test`.
4. Rebuild the APK. The engine hash inside it must equal the tested test APK.
