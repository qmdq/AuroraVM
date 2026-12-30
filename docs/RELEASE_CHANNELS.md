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

## GitHub Actions

Build-related changes pushed to a branch that carries the APK workflow
trigger an Android ARM64 lab build. From the default branch, **Build AuroraJIT
APK manually** builds the current `test` branch. A successful run publishes
the APK, SHA-256, and source commit in its artifacts for 14 days.

The workflow builds the patched QEMU and packages software TPM 2.0. The
Neptune lab renderer has its own native build recipe.

The runner uses a debug key by default. Overwrite installation requires the
same signing key as the installed APK. For consistent signing across runs,
the repository can set `AURORA_DEBUG_KEYSTORE_BASE64` to the Base64-encoded
Android debug keystore used for the AuroraJIT package. [Actions](https://github.com/qmdq/AuroraVM/actions)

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
