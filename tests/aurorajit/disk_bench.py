"""Measure the app-UID F2FS storage path under the Windows disk directory.

Pauses the running guest through its QMP socket so the numbers describe the
storage device rather than competing guest traffic. Uses a dedicated test
file and never opens the Windows disk images.
"""
import argparse
import json
from pathlib import Path
import shlex
import subprocess
import time

ROOT = Path(__file__).resolve().parents[2]
PKG = "com.pxkf.qodroid.aurorajit"

CASES = [
    ("seqread", 1024, 1024, 1),
    ("seqwrite", 1024, 1024, 1),
    ("seqreaddirect", 1024, 1024, 1),
    ("seqwritedirect", 1024, 1024, 1),
    ("randread", 4, 1024, 1),
    ("randread", 4, 1024, 32),
    ("randwrite", 4, 1024, 1),
    ("randwrite", 4, 1024, 32),
    ("randreaddirect", 4, 1024, 1),
    ("randreaddirect", 4, 1024, 32),
    ("randwritedirect", 4, 1024, 1),
    ("randwritedirect", 4, 1024, 32),
    ("mmapread", 1024, 1024, 1),
]


def main(serial, pause=False):
    adb = ["adb", "-s", serial]
    out = ROOT / "build" / "bench-disk" / time.strftime("%Y%m%d-%H%M%S")
    out.mkdir(parents=True, exist_ok=True)

    def shell(cmd, timeout=180):
        return subprocess.check_output(
            [*adb, "shell", "-T", cmd], timeout=timeout
        ).decode(errors="replace").strip()

    def private(cmd):
        return "run-as " + PKG + " sh -c " + shlex.quote("cd files/win11 && " + cmd)

    def qmp(*ops):
        commands = [{"execute": "qmp_capabilities"}, *ops]
        data = "".join(json.dumps(c) + "\n" for c in commands).encode()
        result = subprocess.check_output(
            [*adb, "shell", "-T", private("nc -w 5 -q 1 -U monitor.sock")],
            input=data, timeout=30
        ).decode(errors="replace")
        return [json.loads(line) for line in result.splitlines() if line.startswith("{")]

    stopped = False
    results = []
    try:
        if pause:
            qmp({"execute": "stop"})
            stopped = True
        for mode, block, size, threads in CASES:
            cmd = private(
                "rm -f bench.tmp && ./diskbench %s bench.tmp %d %d %d" %
                (mode, block, size, threads)
            )
            raw = shell(cmd, timeout=600)
            line = next((x for x in raw.splitlines() if x.startswith("{")), None)
            if line is None:
                raise RuntimeError(raw[-1000:])
            row = json.loads(line)
            results.append(row)
            print(json.dumps(row), flush=True)
            (out / "results.json").write_text(json.dumps(results, indent=2))
    finally:
        if stopped:
            try:
                qmp({"execute": "cont"})
            except Exception as exc:
                print("resume failed:", exc, flush=True)
    print(out, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("serial")
    p.add_argument("--pause", action="store_true",
                   help="Pause the guest through QMP while measuring")
    args = p.parse_args()
    pause = args.pause
    main(args.serial, args.pause)
