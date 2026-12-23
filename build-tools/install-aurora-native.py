"""Install a complete, hash-verified Android QEMU build into app/jniLibs."""
import argparse
import hashlib
import json
from pathlib import Path
import struct

ROOT = Path(__file__).resolve().parents[1]


def validate_elf(data):
    if len(data) < 64 or data[:6] != b"\x7fELF\x02\x01":
        raise ValueError("Expected an ELF64 little-endian executable, not a static archive")
    if struct.unpack_from("<HH", data, 16) != (3, 183):
        raise ValueError("Expected Android ARM64 PIE (ET_DYN, EM_AARCH64)")
    entry, phoff = struct.unpack_from("<QQ", data, 24)
    _, phentsize, phnum = struct.unpack_from("<HHH", data, 52)
    if phentsize != 56 or not phnum or phoff + phentsize * phnum > len(data):
        raise ValueError("Invalid program headers")
    executable_entry = False
    for i in range(phnum):
        kind, flags, offset, vaddr, _, size, mem_size, align = struct.unpack_from("<II6Q", data, phoff+i*phentsize)
        if kind == 1:
            if offset + size > len(data) or size > mem_size or align < 16384 or align & (align - 1) or (offset-vaddr) % align:
                raise ValueError("Invalid or non-16KB-aligned load segment")
            if flags & 3 == 3:
                raise ValueError("Writable executable ELF load segment")
            if flags & 1 and vaddr <= entry < vaddr + size:
                executable_entry = True
    if not executable_entry:
        raise ValueError("ELF has no file-backed executable entry point")


def install(recipe, binary, replace=False):
    meta = json.loads((recipe / "aurora-build.json").read_text(encoding="utf-8"))
    digest = hashlib.sha256(b"".join(p.read_bytes() for p in sorted((recipe / "patches").glob("*.patch")))).hexdigest()
    if digest != meta["recipe_sha256"]:
        raise ValueError("Recipe patches changed")
    data = binary.read_bytes()
    validate_elf(data)
    binary_hash = hashlib.sha256(data).hexdigest()
    if binary.with_name(binary.name + ".sha256").read_text().split()[0] != binary_hash:
        raise ValueError("Build checksum mismatch")
    if ("henge-11.1.3-" + digest[:10]).encode() not in data:
        raise ValueError("QEMU executable does not match the staged patch-version marker")
    target = ROOT / "app/src/main/jniLibs/arm64-v8a/libqemu-system-aarch64.so"
    if target.exists() and target.read_bytes() != data and not replace:
        raise FileExistsError("Existing engine: preserve it or explicitly use --replace")
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(".so.tmp")
    temp.write_bytes(data)
    temp.replace(target)
    meta.update(status="binary_installed_not_runtime_verified", binary_sha256=binary_hash)
    (recipe / "installed.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(target, binary_hash)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("recipe", type=Path)
    p.add_argument("binary", type=Path)
    p.add_argument("--replace", action="store_true")
    a = p.parse_args()
    install(a.recipe, a.binary, a.replace)
