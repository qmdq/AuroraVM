"""Build the Windows ARM64 GPU lab client or graphics probe with LLVM."""

import argparse
import os
from pathlib import Path
import subprocess
import tempfile


def build(llvm_bin, output, vulkan_include=None):
    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    suffix = ".exe" if os.name == "nt" else ""

    def run(tool, *args):
        binary = llvm_bin / f"{tool}{suffix}" if llvm_bin else f"{tool}{suffix}"
        subprocess.run([binary, *args], check=True)

    imports = {
        "kernel32": ("GetCommandLineA", "GetStdHandle", "WriteFile", "Sleep", "ExitProcess",
                     "QueryPerformanceCounter", "QueryPerformanceFrequency"),
        "ws2_32": ("WSAStartup", "WSACleanup", "socket", "connect", "setsockopt", "send", "recv", "closesocket"),
    }
    source = Path(__file__).with_name("guest_gpu.c")
    compiler_options = []
    if vulkan_include:
        source = source.with_name("guest_graphics_probe.c")
        compiler_options = ["-isystem", vulkan_include]
        imports = {"kernel32": ("LoadLibraryW", "GetProcAddress", "GetLastError",
                                "GetStdHandle", "WriteFile", "ExitProcess")}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        libraries = []
        for name, symbols in imports.items():
            definition = root / f"{name}.def"
            library = root / f"{name}.lib"
            definition.write_text(f"LIBRARY {name}.dll\nEXPORTS\n" + "\n".join(symbols) + "\n", encoding="ascii")
            run("llvm-lib", f"/def:{definition}", "/machine:arm64", f"/out:{library}")
            libraries.append(library)
        obj = root / "guest_gpu.obj"
        run("clang", "--target=aarch64-pc-windows-msvc", "-std=c11", "-O2",
            "-ffreestanding", "-fno-stack-protector", "-Wall", "-Wextra", "-Werror",
            *compiler_options, "-c", source, "-o", obj)
        run("lld-link", "/nodefaultlib", "/entry:entry", "/subsystem:console",
            "/machine:arm64", "/timestamp:0", f"/out:{output}", obj, *libraries)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--llvm-bin", type=Path)
    parser.add_argument("--vulkan-include", type=Path,
                        help="Build the Windows graphics API probe using this Vulkan headers directory")
    args = parser.parse_args()
    build(args.llvm_bin, args.output, args.vulkan_include)
