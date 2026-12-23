"""Build the actual AuroraVM app with the experimental CPU-efficient ARM engine.

Requires a Linux cross-build environment and the original non-ARM-QEMU app
assets/native components. Never deploys, uninstalls or modifies guest data.
"""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "build-tools"
LIBS = ROOT / "app/src/main/jniLibs/arm64-v8a"
ASSETS = ROOT / "app/src/main/assets"
ENGINE = LIBS / "libqemu-system-aarch64.so"
APK = ROOT / "app/build/outputs/apk/debug/app-debug.apk"


def run(*args, env=None, capture=False):
    return subprocess.run([str(a) for a in args], cwd=ROOT, env=env,
                          check=True, text=True, capture_output=capture)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def verify_apk(apk, engine):
    with zipfile.ZipFile(apk) as package:
        payload = package.read("lib/arm64-v8a/libqemu-system-aarch64.so")
        if digest(payload) != digest(engine.read_bytes()):
            raise RuntimeError("APK does not contain the just-built Aurora engine")
        for name in ("libqemu-system-x86_64.so", "libpodroid-launcher.so",
                     "libpodroid-bridge.so", "libslirp.so"):
            package.getinfo("lib/arm64-v8a/" + name)
    return digest(payload)


def main(qemu, replace):
    if sys.platform != "linux":
        raise RuntimeError("Full QEMU/Android cross-build requires a Linux builder")
    for key in ("DEPS", "NDK_TOOLCHAIN", "WRAPS"):
        if not os.environ.get(key):
            raise RuntimeError("Set " + key + " for the pinned Henge cross-build")
    required = [ASSETS / n for n in ("vmlinuz-virt", "initrd.img", "alpine-rootfs.squashfs")]
    required += [LIBS / n for n in ("libqemu-system-x86_64.so", "libpodroid-launcher.so",
                                  "libpodroid-bridge.so", "libslirp.so")]
    missing = [str(p.relative_to(ROOT)) for p in required if not p.is_file()]
    if missing:
        raise RuntimeError("Build the original supporting app components first: " + ", ".join(missing))
    if ENGINE.exists() and not replace:
        raise RuntimeError("Existing ARM engine: pass --replace to preserve a copy and replace it")
    result = run(sys.executable, TOOLS / "prepare-aurora-native.py", "page8", "--qemu", qemu,
                 capture=True)
    recipe = Path(result.stdout.strip().splitlines()[-1]).resolve(strict=True)
    env = dict(os.environ, BUILD=str(recipe / "native-build"))
    run("bash", recipe / "build.sh", env=env)
    binary = recipe / "native-build/q-henge"
    if ENGINE.exists():
        (recipe / "previous-arm-engine.so").write_bytes(ENGINE.read_bytes())
    args = [sys.executable, TOOLS / "install-aurora-native.py", recipe, binary]
    if replace:
        args.append("--replace")
    run(*args)
    run("bash", ROOT / "gradlew", "assembleDebug")
    print("AuroraVM APK:", APK)
    print("Verified ARM engine SHA256:", verify_apk(APK, ENGINE))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qemu", required=True, type=Path)
    parser.add_argument("--replace", action="store_true")
    args = parser.parse_args()
    main(args.qemu.resolve(strict=True), args.replace)
