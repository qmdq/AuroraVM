"""Summarize Q1T1 measurements with medians and ranges across runs."""

import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
from statistics import median


def read_runs(root, prefix):
    groups = defaultdict(list)
    pattern = re.compile(rf"{re.escape(prefix)}-(.+)-\d+-\d{{8}}-\d{{6}}")
    for path in sorted(root.glob(f"{prefix}-*/result.json")):
        match = pattern.fullmatch(path.parent.name)
        if not match:
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("bench") != "avm_qd1_v2" or data.get("verified_blocks", 0) <= 0:
            raise ValueError(f"Unverified Q1T1 result in {path}")
        metadata = path.with_name("metadata.json")
        if metadata.is_file():
            data.update(json.loads(metadata.read_text(encoding="utf-8")))
        groups[match[1]].append(data)
    return groups


def mib_sec(nbytes, elapsed_us):
    return nbytes * 1000000 / (1048576 * elapsed_us)


def random_mib(run, direction):
    sample = run[direction]
    return mib_sec(sample["bytes"], sample["elapsed_us"])


def describe(samples, digits=0):
    if not samples:
        return "—"
    return (f"{median(samples):.{digits}f} "
            f"[{min(samples):.{digits}f}–{max(samples):.{digits}f}]")


def report(groups):
    print("Values are median [min–max] across completed runs.")
    print("| Mode | Runs | 4 KiB write MiB/s | 4 KiB read MiB/s |"
          " Read mean us | Read P50 us | Read P95 us | Read P99 us |"
          " Seq write MiB/s | Seq read MiB/s | Random flush ms | WinPE ready s |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for name, runs in sorted(groups.items()):
        cols = [name, str(len(runs))]
        cols += [describe([random_mib(r, d) for r in runs], 2) for d in ("write", "read")]
        cols += [describe([r["read"][metric] for r in runs])
                 for metric in ("mean_us", "p50_us", "p95_us", "p99_us")]
        cols += [describe([mib_sec(r["seq_bytes"], r[f"seq_{d}_us"]) for r in runs], 1)
                 for d in ("write", "read")]
        cols += [describe([r["random_flush_us"] / 1000 for r in runs], 1)]
        cols += [describe([r["winpe_ready_s"] for r in runs if "winpe_ready_s" in r], 1)]
        print("| " + " | ".join(cols) + " |")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--prefix", default="q1t1")
    args = parser.parse_args()
    results = read_runs(args.root, args.prefix)
    if not results:
        parser.error("no verified runs found")
    report(results)
