"""Rotate storage configurations across repeated Windows ARM64 Q1T1 runs."""

import argparse
from pathlib import Path
import subprocess
import sys


MODES = {
    "main": (),
    "nowait": ("--read-nowait",),
    "io": ("--iothread", "--poll-max-ns", "0"),
    "both": ("--iothread", "--poll-max-ns", "0", "--read-nowait"),
    "cq-inline": ("--read-nowait", "--nvme-opts", "aurora-cq-inline=on"),
}


def run(args):
    harness = Path(__file__).resolve().parents[1] / "windows_bench.py"
    common = [sys.executable, "-u", str(harness), args.serial,
              "--engine", args.engine, "--shell-workdir", args.workdir,
              "--disk", args.disk, "--format", args.format,
              "--vcpus", str(args.vcpus),
              "--its", args.its, "--disk-cache", "writeback", "--cool-to", str(args.cool_to),
              "--stats", "--block-stats", "--host-metrics", "--diskbench-exe", str(args.exe.resolve()),
              "--bench-seconds", str(args.bench_seconds)]
    if args.nvme_io_queues is not None:
        common.extend(("--nvme-io-queues", str(args.nvme_io_queues)))
    for index in range(args.rounds):
        offset = index % len(args.modes)
        for mode in args.modes[offset:] + args.modes[:offset]:
            label = f"{args.prefix}-{mode}-{index + 1}"
            affinity = []
            if args.nvme_io_core is not None and "--iothread" in MODES[mode]:
                affinity = ["--nvme-io-core", str(args.nvme_io_core)]
            subprocess.run([*common, *MODES[mode], *affinity, "--label", label], check=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("serial")
    p.add_argument("--engine", required=True)
    p.add_argument("--workdir", required=True)
    p.add_argument("--disk", required=True, help="marked scratch image basename")
    p.add_argument("--format", choices=("qcow2", "raw"), default="qcow2")
    p.add_argument("--its", choices=("on", "off"), default="on")
    p.add_argument("--vcpus", type=int, choices=(1, 2, 4), default=2)
    p.add_argument("--nvme-io-queues", type=int, choices=(1, 2, 4, 8))
    p.add_argument("--nvme-io-core", type=int, choices=range(1024), metavar="CPU")
    p.add_argument("--exe", type=Path, required=True)
    p.add_argument("--prefix", default="q1t1-repeat")
    p.add_argument("--modes", nargs="+", choices=tuple(MODES),
                   default=["main", "nowait", "io", "both"])
    p.add_argument("--rounds", type=int, default=3)
    p.add_argument("--cool-to", type=float, default=40)
    p.add_argument("--bench-seconds", type=float, default=32)
    args = p.parse_args()
    if args.rounds <= 0:
        p.error("--rounds must be positive")
    if not args.prefix or not all(c.isascii() and (c.isalnum() or c == "-") for c in args.prefix):
        p.error("--prefix must use ASCII letters, digits or hyphens")
    if Path(args.disk).name != args.disk or any(c in args.disk for c in (",", "\\")):
        p.error("--disk must be a scratch basename")
    if not args.exe.is_file():
        p.error("--exe must exist")
    if len(set(args.modes)) != len(args.modes):
        p.error("--modes cannot contain duplicates")
    run(args)
