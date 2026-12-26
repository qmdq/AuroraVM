"""Summarize the 0028 NVMe latency trace from a qemu.err captured with
`--trace enable=pci_nvme*`.

Usage: nvme_trace_table.py qemu.err
Also imported by windows_bench.py: summarize(lines).
"""
import re
import sys
from collections import defaultdict
from pathlib import Path


def pct(a, p):
    a = sorted(a)
    return a[min(len(a) - 1, int(p * len(a)))] if a else 0


def row(label, n, dev, post):
    print(f"{label:<22} n={n:>6}  dev us p50 {pct(dev, .5):>6} p95 {pct(dev, .95):>7} p99 {pct(dev, .99):>8}"
          f" | submit->cqe us p50 {pct(post, .5):>6} p95 {pct(post, .95):>7} p99 {pct(post, .99):>8}")


def summarize(lines):
    sq, io = defaultdict(list), defaultdict(list)
    for line in lines:
        m = re.search(r"pci_nvme_sq_latency\s+(.*)$", line)
        if m:
            v = re.findall(r"\d+", m.group(1))
            if len(v) >= 2:
                sq[int(v[0])].append(int(v[1]))
            continue
        m = re.search(r"pci_nvme_io_latency\s+(.*)$", line)
        if m:
            v = re.findall(r"0x[0-9a-f]+|\d+", m.group(1))
            if len(v) >= 4:
                io[(int(v[0]), int(v[1], 0))].append((int(v[2]), int(v[3])))
    print("doorbell -> SQ processed (main loop / iothread wake + BQL):")
    for qid, a in sorted(sq.items()):
        row(f"  sq{qid}", len(a), a, a)
    print("per completion queue / opcode (dev = submit -> completion queued):")
    for (cqid, opc), a in sorted(io.items()):
        row(f"  cq{cqid} opc 0x{opc:x}", len(a), [d for d, _ in a], [p for _, p in a])
    allv = [x for a in io.values() for x in a]
    if allv:
        row("  all", len(allv), [d for d, _ in allv], [p for _, p in allv])


if __name__ == "__main__":
    summarize(Path(sys.argv[1]).read_text(errors="replace").splitlines())
