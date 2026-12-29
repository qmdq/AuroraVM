"""Stage a reproducible complete QEMU/Henge Android build recipe, offline.

The upstream submodule is never edited. A Page8 build has an independent
patch hash/pkgversion, so it cannot silently reuse the stock build cache.
Run the staged build.sh on a Linux builder with the pinned QEMU checkout,
Android NDK, wrappers and cross-compiled dependencies described upstream.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
HENGE = ROOT / "qemu-henge"
OVERLAY = ROOT / "build-tools/aurorajit"
HENGE_PIN = "28d4e2906703e241d50eb184437dcea0d062da09"
QEMU_PIN = "005c61c0ef6f6ae615283440b4bb7be51b2c6ddd"


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args])


def sha(data):
    return hashlib.sha256(data).hexdigest()


def apply(work, data):
    subprocess.run(["git", "apply", "--no-index", "--whitespace=nowarn", "-"],
                   cwd=work, input=data, check=True)


def verify_core(work, files, llvm, dest):
    """Compile the actual engine-side bridge, not a substitute QEMU binary."""
    h = work / "accel/henge"
    e = h / "engine"
    sources = [*sorted((e / "core").glob("*.c")), e / "devices/gicv3.c",
               e / "compat/plat_linux.c", e / "host/jit_region_linux.c",
               e / "host/enter_elf.S", h / "henge-engine.c"]
    suffix = ".exe" if (llvm / "clang.exe").is_file() else ""
    objects = []
    for src in sources:
        obj = work / (src.name + ".o")
        flags = ["--target=aarch64-linux-android30", "-O2", "-fPIC", "-ffixed-x18",
                 "-D_GNU_SOURCE", "-D__BIONIC_NO_PAGE_SIZE_MACRO",
                 *["-I" + str(e/d) for d in ("core", "devices", "host", "compat")]]
        if src.suffix == ".c":
            flags.extend(["-include", str(e / "compat/hv_posix_compat.h")])
        if src.name == "mmu.c":
            flags.append("-mgeneral-regs-only")
        subprocess.run([llvm / ("clang" + suffix), *flags, "-c", src, "-o", obj], check=True)
        objects.append(obj)
    archive = dest / "libaurora-engine-check.a"
    subprocess.run([llvm / ("llvm-ar" + suffix), "rcsD", archive, *objects], check=True)
    names = subprocess.check_output([llvm / ("llvm-nm" + suffix), "--defined-only", archive])
    symbols = [b"hv_engine_machine_new", b"hv_translate_emit", b"hv_run", b"hv_enter"]
    if "patches/0010-aurorajit-vcpu-adpf.patch" in files:
        symbols.extend((b"hv_engine_adpf_bind", b"hv_engine_adpf_unbind",
                        b"hv_adpf_batch_begin", b"hv_adpf_batch_end"))
    for symbol in symbols:
        if not re.search(rb"(?m) T " + symbol + rb"\s*$", names):
            raise RuntimeError("Missing engine symbol " + symbol.decode())
    return sha(archive.read_bytes())


def stage(variant, qemu=None, llvm=None):
    if git(HENGE, "rev-parse", "HEAD").decode().strip() != HENGE_PIN:
        raise RuntimeError("Wrong Henge revision; do not apply a patch to unknown sources")
    if qemu is not None:
        qemu = Path(qemu).resolve(strict=True)
        if git(qemu, "rev-parse", "HEAD").decode().strip() != QEMU_PIN:
            raise RuntimeError("QEMU must be pinned to v11.1.3 / " + QEMU_PIN)
        if git(qemu, "status", "--porcelain").strip():
            raise RuntimeError("QEMU source must be clean")
    # Copy tracked bytes from the pinned commit rather than CRLF-modified
    # checkout files. Shell scripts and upstream patches require LF.
    names = git(HENGE, "ls-tree", "-r", "--name-only", HENGE_PIN).decode().splitlines()
    files = {n: git(HENGE, "show", f"{HENGE_PIN}:{n}") for n in names
             if n in ("apply.sh", "build.sh", "LICENSE", "THIRD_PARTY_NOTICES.md") or n.startswith("patches/")}
    if variant == "henge-android":
        # Android link fix only. No translator, accelerator or ABI changes.
        files["patches/0006-android-librt.patch"] = (OVERLAY / "0011-aurora-android-librt.patch").read_bytes().replace(b"\r\n", b"\n")
    if variant == "page8":
        old_glob = b"patches/000[0-9]-*.patch"
        if old_glob not in files["apply.sh"]:
            raise RuntimeError("Unexpected upstream apply.sh patch glob")
        files["apply.sh"] = files["apply.sh"].replace(old_glob, b"patches/00[0-9][0-9]-*.patch")
        for path in sorted(OVERLAY.glob("*.patch")):
            files["patches/" + path.name] = path.read_bytes().replace(b"\r\n", b"\n")
    if not {"apply.sh", "build.sh", "patches/0001-henge-engine.patch"} <= files.keys():
        raise RuntimeError("Incomplete Henge recipe")
    recipe_hash = sha(b"".join(files[n] for n in sorted(files) if n.startswith("patches/")))
    base = ROOT / "build/aurora-native"
    base.mkdir(parents=True, exist_ok=True)
    dest = Path(tempfile.mkdtemp(prefix=f"{variant}-{recipe_hash[:10]}-", dir=base))
    for name, data in files.items():
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        if target.suffix == ".sh":
            target.chmod(0o755)
    if qemu is not None:
        (dest / "qemu").symlink_to(qemu, target_is_directory=True)
    # The original build.sh hashes patches for its version. Preserve all
    # source and patch identities; a staged recipe is NOT a compiled binary.
    manifest = {"variant": variant, "henge_commit": HENGE_PIN, "qemu_commit": QEMU_PIN,
                "recipe_sha256": recipe_hash, "files": {n: sha(b) for n, b in files.items()},
                "qemu_linked": qemu is not None, "status": "staged_not_built"}
    # Validate core patches on an isolated extraction before any full build.
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        work = Path(tmp)
        apply(work, files["patches/0001-henge-engine.patch"])
        bridge = files["patches/0002-henge-accel.patch"]
        apply(work, b"".join(c for c in re.split(rb"(?m)(?=^--- a/)", bridge)
                            if c.startswith((b"--- a/accel/henge/", b"--- a/include/system/henge-"))))
        for name, data in sorted(files.items()):
            # NVMe (0018, 0022, 0028) and QEMU GIC (0029) touch device
            # models that are only present during the full QEMU build.
            # 0032/0033 are engine-side again (cheap host memory stats, the
            # bounded TLBI drop spin).
            if variant == "page8" and re.match(r"patches/(000[6-9]|0010|001[2-7]|0019|002[013-7]|003[239]|004[01679])-", name):
                if name.startswith("patches/0047-"):
                    data = b"".join(chunk for chunk in re.split(rb"(?m)(?=^--- a/)", data)
                                    if chunk.startswith(b"--- a/accel/henge/engine/"))
                apply(work, data)
        if llvm is not None:
            manifest["engine_side_static_check_sha256"] = verify_core(work, files, llvm.resolve(strict=True), dest)
    (dest / "aurora-build.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return dest


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("variant", choices=("henge", "henge-android", "page8"))
    p.add_argument("--qemu", type=Path, help="Path to clean pinned QEMU source including submodules")
    p.add_argument("--check-ndk-bin", type=Path, help="Compile engine-side archive with local LLVM bin directory")
    a = p.parse_args()
    print(stage(a.variant, a.qemu, a.check_ndk_bin))
