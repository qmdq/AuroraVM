"""Host file IO on the storage paths the app can put a disk image on, as the app UID.

Usage: disk_path_ab.py SERIAL [LOCATION ...]
Locations default to the shared storage the Settings screen offers and the
app's own files dir. Each case uses a dedicated test file that is removed afterwards.
"""
import json
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

PKG = "com.pxkf.qodroid.aurorajit"
CASES = [
    ("seqread", 1024, 1024, 1),
    ("seqreaddirect", 1024, 1024, 1),
    ("seqwrite", 1024, 1024, 1),
    ("randread", 4, 1024, 1),
    ("randreaddirect", 4, 1024, 1),
    ("randwritedirect", 4, 256, 1),
    ("randreaddirect", 4, 1024, 32),
]
FIELDS = ["mb_s", "avg_ms", "p95_ms", "p99_ms"]


def run(serial, location, case):
    mode, block, size, threads = case
    name = f"{location}/avm-iobench-{int(time.time())}.tmp"
    cmd = (f"cd files/win11 && ./diskbench {mode} {name} {block} {size} {threads}; "
           f"rm -f {name}")
    out = subprocess.run(
        ["adb", "-s", serial, "shell", "-T", "run-as " + PKG + " sh -c " + shlex.quote(cmd)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=900,
    ).stdout.decode(errors="replace")
    line = next((x for x in out.splitlines() if x.startswith("{")), None)
    if line is None:
        raise RuntimeError(out[-600:])
    return json.loads(line)


def main():
    serial = sys.argv[1]
    locations = sys.argv[2:] or ["/storage/emulated/0/Download", "."]
    rows = []
    for location in locations:
        for case in CASES:
            try:
                r = run(serial, location, case)
            except Exception as exc:  # keep going: one failing path is itself a result
                print(f"{location:34s} {case[0]:15s} FAILED {str(exc)[:200]}", flush=True)
                rows.append({"location": location, "case": case, "error": str(exc)[:200]})
                continue
            r["location"] = location
            r["case"] = case
            rows.append(r)
            values = "  ".join(f"{k}={r.get(k):.3f}" if isinstance(r.get(k), float) else f"{k}={r.get(k)}"
                               for k in FIELDS)
            print(f"{location:34s} {case[0]:15s} {case[1]:5d}KB x{case[3]:<2d} {values}", flush=True)
    out = Path("build/disk-io") / time.strftime("disk-path-%Y%m%d-%H%M%S.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, indent=1))
    print("saved", out)


if __name__ == "__main__":
    main()
