#!/usr/bin/env python3
"""Stage the Meizu 21 validated ARM64 Neptune binaries for a local debug APK."""

import argparse
import hashlib
from pathlib import Path


# Inputs from the scanout test documented in 2026-12-28-venus-win11.md.
# These exact digests also constrain the ELF string substitutions below.
INPUTS = {
    "q-henge-neptune-scanout": ("libaurora-neptune-qemu.so", "ea5eed3e00480b555d70a8ede1b1b9c8c681ea386ecb5d94381ba14f1dcfb236"),
    "librutabaga-gfx-aligned.so": ("librutabaga_gfx_ffi.so", "a96931b10b2dbdd01a5e0181576a419c1595ada615da4899a5cc98d7297cd821"),
    "libvirglrenderer.so": ("libavmvirgl.so", "d09f3bdcbb54d7da1b5ab2c85594c044a17d4a3619d619e4f12d34cde04307af"),
    "virgl_render_server": ("libaurora-neptune-render.so", "826b750d8093a5d80bb5906bd8fdc432ae0480023734068ddb2acc724c8ca32a"),
    "libdxvk_d3d11.so": ("libdxvk_d3d11.so", "fe0b7e85791ca05e46529ca3d15b626ba95da2ea3596be282d490b5485c8772c"),
    "libdxvk_dxgi.so": ("libdxvk_dxgi.so", "6abf269d5fb87ed6315fc7d333237e6c648fd67e3ecd42e2e9a432de7bbd1d5e"),
    "libc++_shared.so": ("libc++_shared.so", "f9992c4ba6b7c5a716e3a202fceb1ce029d6a2b0605838ac6b3219f489dd7970"),
    "libturnip.so": ("libturnip.so", "fdd378520022f88b0363dd1f77f6989332730271712621523075fe4eb4de2a09"),
    "libvulkan.so.1": ("libavmvk.so", "e69953668e0959ccc55dfd694d43728c0119b87c3734d13e747858885e91a576"),
}

PRIVATE_NAMES = (
    (b"libvirglrenderer.so", b"libavmvirgl.so", {
        "q-henge-neptune-scanout", "librutabaga-gfx-aligned.so", "libvirglrenderer.so",
    }),
    (b"libvulkan.so.1", b"libavmvk.so", {
        "libvirglrenderer.so", "virgl_render_server", "libdxvk_d3d11.so", "libdxvk_dxgi.so", "libvulkan.so.1",
    }),
    (b"libvulkan.so", b"libavmvk.so", {
        "libvirglrenderer.so", "virgl_render_server", "libdxvk_d3d11.so", "libdxvk_dxgi.so",
    }),
)


def stage(source, destination):
    outputs = {}
    for name, (target, expected) in INPUTS.items():
        data = (source / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"Unexpected SHA-256 for {name}")
        # Keep offsets and segment sizes intact, including DT_NEEDED and SONAME
        # offsets. Both renderers now open a private loader and libvirglrenderer
        # in the normal app remains independent from the lab's Neptune build.
        for old, new, users in PRIVATE_NAMES:
            if name in users:
                needle = old + b"\0"
                occurrences = data.count(needle)
                if len(new) > len(old) or occurrences > 1:
                    raise ValueError(f"Unexpected occurrences of {old!r} in {name}")
                if occurrences == 1:
                    data = data.replace(needle, new.ljust(len(needle), b"\0"))
        outputs[target] = data

    destination.mkdir(parents=True, exist_ok=True)
    for target, data in outputs.items():
        (destination / target).write_bytes(data)
        print(f"{hashlib.sha256(data).hexdigest()}  {target}")


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=root / "build/venus-lab/neptune")
    parser.add_argument("--destination", type=Path, default=root / "build/neptune-apk/jniLibs/arm64-v8a")
    args = parser.parse_args()
    stage(args.source, args.destination)
