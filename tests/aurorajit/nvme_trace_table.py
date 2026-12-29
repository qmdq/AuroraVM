"""Summarize NVMe latency from a qemu.err captured with
`--trace enable=pci_nvme*`.

Usage: nvme_trace_table.py qemu.err
Also imported by windows_bench.py: summarize(lines).
"""
import argparse
import re
from collections import defaultdict
from pathlib import Path


SQ = re.compile(r"\bpci_nvme_sq_latency\s+sqid (\d+) doorbell->process (\d+) us\s*$")
IO = re.compile(
    r"\bpci_nvme_io_latency\s+cqid (\d+) opcode (0x[0-9a-fA-F]+) "
    r"submit->complete (\d+) (ns|us), submit->cqe (\d+) \4\s*$"
)


def percentiles(samples_ns):
    ordered = sorted(samples_ns)
    return " ".join(
        f"p{p} {ordered[p * len(ordered) // 100] / 1000:.2f}"
        for p in (50, 95, 99)
    )


def io_row(label, samples):
    dev = [d for d, _ in samples]
    post = [p for _, p in samples]
    cq_wait = [p - d for d, p in samples]
    print(f"{label:<22} n={len(samples):>6}  submit->complete {percentiles(dev)}"
          f" | complete->cqe {percentiles(cq_wait)} | submit->cqe {percentiles(post)}")


def summarize(lines):
    sq, io = defaultdict(list), defaultdict(list)
    for line in lines:
        m = SQ.search(line)
        if m:
            sq[int(m[1])].append(int(m[2]) * 1000)
            continue
        m = IO.search(line)
        if m:
            # r0028 labeled these nanosecond values "us". New builds use "ns".
            dev, post = int(m[3]), int(m[5])
            if 0 < dev <= post:
                io[(int(m[1]), int(m[2], 16))].append((dev, post))
    print("doorbell -> SQ processed (us):")
    for qid, a in sorted(sq.items()):
        print(f"  sq{qid:<18} n={len(a):>6}  {percentiles(a)}")
    print("per completion queue / opcode (us):")
    for (cqid, opc), a in sorted(io.items()):
        io_row(f"  cq{cqid} opc 0x{opc:x}", a)
    allv = [x for a in io.values() for x in a]
    if allv:
        io_row("  all", allv)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    with parser.parse_args().log.open(encoding="utf-8", errors="replace") as log:
        summarize(log)
