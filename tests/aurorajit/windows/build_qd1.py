"""Build the freestanding Windows ARM64 Q1T1 workload with LLVM."""

import argparse
import os
from pathlib import Path
import subprocess
import tempfile


def build(llvm_bin, output, depth=1):
    source = Path(__file__).with_name("qd1.c")
    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    suffix = ".exe" if os.name == "nt" else ""

    def run(tool, *args):
        binary = llvm_bin / f"{tool}{suffix}" if llvm_bin else f"{tool}{suffix}"
        subprocess.run([binary, *args], check=True)

    symbols = [
        "CreateFileW", "CloseHandle", "DeviceIoControl", "SetFilePointerEx",
        "ReadFile", "WriteFile", "FlushFileBuffers", "QueryPerformanceCounter",
        "QueryPerformanceFrequency", "GetStdHandle", "ExitProcess",
    ]
    if depth > 1:
        symbols.extend(("CreateIoCompletionPort", "GetQueuedCompletionStatus", "GetLastError", "GetOverlappedResult"))
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        obj = root / "qd1.obj"
        imports = root / "kernel32.lib"
        definition = root / "kernel32.def"
        definition.write_text("LIBRARY kernel32.dll\nEXPORTS\n    " +
                              "\n    ".join(symbols) + "\n", encoding="ascii")
        run("clang", "--target=aarch64-pc-windows-msvc", "-std=c11", "-O2",
            f"-DAVM_DEPTH={depth}",
            "-ffreestanding", "-fno-stack-protector", "-Wall", "-Wextra", "-Werror",
            "-c", source, "-o", obj)
        run("llvm-lib", f"/def:{definition}", "/machine:arm64", f"/out:{imports}")
        run("lld-link", "/nodefaultlib", "/entry:entry", "/subsystem:console",
            "/machine:arm64", "/timestamp:0", f"/out:{output}", obj, imports)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--llvm-bin", type=Path)
    parser.add_argument("--depth", type=int, choices=(1, 4, 32), default=1)
    args = parser.parse_args()
    build(args.llvm_bin, args.output, args.depth)
