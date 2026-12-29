"""Cross-build the standalone bench for ARM64 Linux to run under qemu-aarch64.

Variants: pre (engine patches through 0022, CNTVCT through the helper) and
post (through 0023, CNTVCT inline). No Android device is needed.
"""
import importlib.util
from pathlib import Path
import re
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "build/bench-linux"
spec = importlib.util.spec_from_file_location(
    "recipe", ROOT / "build-tools/prepare-aurora-native.py")
recipe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(recipe)


def build(name, max_patch):
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUT) as temp:
        work = Path(temp)

        def source(patch):
            return recipe.git(recipe.HENGE, "show", recipe.HENGE_PIN + ":patches/" + patch)

        recipe.apply(work, source("0001-henge-engine.patch"))
        bridge = source("0002-henge-accel.patch")
        recipe.apply(work, b"".join(
            chunk for chunk in re.split(rb"(?m)(?=^--- a/)", bridge)
            if chunk.startswith((b"--- a/accel/henge/", b"--- a/include/system/henge-"))))
        for path in sorted(recipe.OVERLAY.glob("[0-9][0-9][0-9][0-9]-*.patch")):
            # 0011/0018/0022/0028/0029/0030/0031 touch QEMU-side files
            # (NVMe, GIC, block layer) that the engine-only bench tree has not.
            if (path.name.startswith(("0011-", "0018-", "0022-", "0028-", "0029-", "0030-", "0031-"))
                    or int(path.name[:4]) > max_patch):
                continue
            data = path.read_bytes().replace(b"\r\n", b"\n")
            if int(path.name[:4]) > 33:
                data = b"".join(chunk for chunk in re.split(rb"(?m)(?=^--- a/)", data)
                                if chunk.startswith(b"--- a/accel/henge/engine/"))
            if data:
                recipe.apply(work, data)

        engine = work / "accel/henge/engine"
        sources = sorted((engine / "core").glob("*.c")) + [
            engine / "devices/gicv3.c", engine / "compat/plat_linux.c",
            engine / "host/jit_region_linux.c", engine / "host/enter_elf.S",
            HERE / "bench.c", HERE / "fixtures.S"]
        compiler = "aarch64-linux-gnu-gcc"
        objects = []
        for src in sources:
            obj = work / (src.name + ".o")
            options = ["-include", engine / "compat/hv_posix_compat.h"] if src.suffix == ".c" else []
            if src.name == "mmu.c":
                options.append("-mgeneral-regs-only")
            subprocess.run(
                [compiler, "-O2", "-g", "-ffixed-x18", "-fno-omit-frame-pointer",
                 "-D_GNU_SOURCE", "-Wno-unused-function",
                 *["-I" + str(engine / part) for part in ("core", "host", "compat", "devices")],
                 *options, "-c", src, "-o", obj], check=True)
            objects.append(obj)
        dest = OUT / name
        subprocess.run([compiler, *objects, "-ldl", "-pthread", "-latomic", "-o", dest], check=True)
        print(dest, flush=True)


if __name__ == "__main__":
    import sys
    if len(sys.argv) == 3:
        build(sys.argv[1], int(sys.argv[2]))
    else:
        build("pre", 22)
        build("post", 23)
