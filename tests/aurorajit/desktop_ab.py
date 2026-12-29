"""Run standalone Android Henge microbenchmarks; no VM control or disk access."""
import argparse
import hashlib
import json
import statistics
import subprocess
from pathlib import Path

CASES = {"ijc": ("HV_XJUMP_USER", 10000000),
         "walk": ("HV_WALK_RAM", 3000000),
         "wake": ("HV_WAKE_EDGE", 1000000)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("serial")
    parser.add_argument("binary", type=Path)
    parser.add_argument("--baseline", action="store_true")
    parser.add_argument("--mask", default="80")
    args = parser.parse_args()
    adb = ["adb", "-s", args.serial]
    digest = hashlib.sha256(args.binary.read_bytes()).hexdigest()
    remote = "/data/local/tmp/aurora-desktop-" + digest[:12]
    subprocess.run([*adb, "push", args.binary, remote], check=True)
    subprocess.run([*adb, "shell", "chmod", "700", remote], check=True)
    output = args.binary.with_suffix("." + digest[:12] + ".jsonl")
    samples = {}
    with output.open("w", encoding="utf8") as log:
        for case, (flag, count) in CASES.items():
            if not args.baseline and (case == "wake") != (args.binary.name == "wake-experiment"):
                continue
            for value in ([0] if args.baseline else [0, 1, 1, 0] * 2):
                raw = subprocess.check_output(
                    [*adb, "shell", f"{flag}={value}", "taskset", args.mask,
                     remote, case, str(count)], text=True, timeout=30)
                print(json.dumps(dict(sha256=digest, case=case, n=count, mask=args.mask,
                                      flag=flag, value=value, raw=raw)), file=log, flush=True)
                rows = [line.split(" ns/op=") for line in raw.splitlines() if " ns/op=" in line]
                if len(rows) != (4 if case == "ijc" else 1):
                    raise ValueError(raw)
                for name, ns in rows:
                    samples.setdefault((name, value), []).append(float(ns))
    for key, values in samples.items():
        print(*key, statistics.median(values), values)


if __name__ == "__main__":
    main()
