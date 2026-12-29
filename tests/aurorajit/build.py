"""Build Android ARM64 benchmarks from the fork's pinned Henge sources."""
from pathlib import Path
import hashlib, importlib.util, os, re, subprocess, tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "build/bench"
SDK = Path(os.getenv("ANDROID_HOME", "D:/work/android"))
LLVM = SDK / "ndk/27.1.12297006/toolchains/llvm/prebuilt/windows-x86_64/bin"
VARIANTS = {"henge": 0, "before": 10, "indexed": 12, "poll": 13, "qalign": 14}
if os.environ.get("AURORA_BENCH") == "v8":
    OUT = ROOT / "build/bench-v8"
    VARIANTS = {"henge": 0, "qalign": 14, "request": 15}
if os.environ.get("AURORA_BENCH") == "pair":
    OUT = ROOT / "build/bench-pair"
    VARIANTS = {"r0039": 39}
if os.environ.get("AURORA_BENCH") == "interaction":
    OUT = ROOT / "build/desktop-interaction"
    VARIANTS = {"r0049": 49}
if os.environ.get("AURORA_BENCH") == "desktop":
    OUT = ROOT / "build/bench-desktop"
    VARIANTS = {"r0041": 41, "wake-experiment": 41}
if os.environ.get("AURORA_BENCH") == "cpu-perf":
    OUT = ROOT / "build/bench-cpu-perf"
    VARIANTS = {"r0045": 45, "r0047": 47}
if os.environ.get("AURORA_BENCH") == "chain":
    OUT = ROOT / "build/bench-chain"
    VARIANTS = {"r0025": 25, "r0026": 26, "r0027": 27, "r0033": 33}
spec = importlib.util.spec_from_file_location("recipe", ROOT / "build-tools/prepare-aurora-native.py")
recipe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(recipe)


def build(variant, race=False):
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUT) as temp:
        work = Path(temp)
        def source(name):
            return recipe.git(recipe.HENGE, "show", recipe.HENGE_PIN + ":patches/" + name)
        recipe.apply(work, source("0001-henge-engine.patch"))
        if variant != "henge":
            recipe.apply(work, b"".join(c for c in re.split(rb"(?m)(?=^--- a/)", source("0002-henge-accel.patch"))
                                        if c.startswith((b"--- a/accel/henge/", b"--- a/include/system/henge-"))))
            for path in sorted(recipe.OVERLAY.glob("[0-9][0-9][0-9][0-9]-*.patch")):
                # 0011 replaces a Henge patch via the recipe; 0018/0022 touch QEMU's NVMe device.
                if path.name.startswith(("0011-", "0018-", "0022-", "0028-", "0029-", "0030-", "0031-")) or int(path.name[:4]) > VARIANTS[variant]:
                    continue
                data = path.read_bytes().replace(b"\r\n", b"\n")
                if VARIANTS[variant] >= 39 and int(path.name[:4]) > 33:
                    data = b"".join(c for c in re.split(rb"(?m)(?=^--- a/)", data)
                                    if c.startswith(b"--- a/accel/henge/engine/"))
                    if not data:
                        continue
                recipe.apply(work, data)
            if variant == "wake-experiment":
                recipe.apply(work, (HERE / "wake-edge-experiment.patch").read_bytes().replace(b"\r\n", b"\n"))
        e = work / "accel/henge/engine"
        sources = sorted((e / "core").glob("*.c")) + [
            e / p for p in ("devices/gicv3.c", "compat/plat_linux.c", "host/jit_region_linux.c", "host/enter_elf.S")]
        compiler = [LLVM / "clang.exe", "--target=aarch64-linux-android30"]
        objects = []
        fixture = [HERE / "request_race.c"] if race else [HERE / "bench.c", HERE / "fixtures.S"]
        for src in sources + fixture:
            obj = work / (src.name + ".o")
            options = ["-include", e / "compat/hv_posix_compat.h"] if src.suffix == ".c" else []
            if src.name == "mmu.c":
                options.append("-mgeneral-regs-only")
            subprocess.run([*compiler, "-O2", "-g", "-ffixed-x18", "-fno-omit-frame-pointer", "-D_GNU_SOURCE",
                            *["-I"+str(e/p) for p in ("core","host","compat","devices")],
                            *options, "-c", src, "-o", obj], check=True)
            objects.append(obj)
        dest = OUT / (variant + ("-race" if race else ""))
        wrap = ["-Wl,--wrap=pthread_mutex_unlock,--wrap=hv_ijc_drop_code_page"] if race else []
        subprocess.run([*compiler, "-Wl,-z,max-page-size=16384", *wrap, *objects, "-ldl", "-pthread", "-o", dest], check=True)
        print(dest, hashlib.sha256(dest.read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    for name in VARIANTS:
        build(name)
        if "request" in VARIANTS:
            build(name, race=True)
