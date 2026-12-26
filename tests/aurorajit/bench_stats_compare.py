"""Per-CPU interrupt/kick picture from a henge,stats=1 log over the bench window.

Usage: bench_stats_compare.py LOG READY_S [LOG READY_S ...]
The window is READY_S+10 .. READY_S+230 (the 240 s diskbench after WinPE is up).
"""
import re
import statistics as st
import sys


def load(path, t0, t1):
    blocks, cur = [], None
    for line in open(path, errors="replace"):
        m = re.match(r"stats\s+(\d+)s:.*?irq (\d+)/s", line)
        if m:
            cur = {"t": int(m.group(1)), "irq": int(m.group(2)), "kicks": {}, "wake": None, "mmio": 0.0, "gins": 0.0}
            blocks.append(cur)
            continue
        if cur is None:
            continue
        s = line.strip()
        if s.startswith("kicks consumed/s"):
            for c, a, i, r, n in re.findall(r"cpu(\d+) (\d+) \((\d+)/(\d+)/(\d+)\)", s):
                cur["kicks"][int(c)] = (int(a), int(i), int(r), int(n))
        elif s.startswith("exit requests/s"):
            m = re.search(r"wakes (\d+)", s)
            cur["wake"] = int(m.group(1)) if m else None
        elif s.startswith("mmio region total"):
            m = re.search(r"total: ([0-9.]+)K/s", s)
            cur["mmio"] = float(m.group(1)) * 1e3 if m else 0.0
        elif s.startswith("aurora: guest-insns"):
            m = re.search(r"guest-insns ([0-9.]+)([KM]?)", s)
            if m:
                cur["gins"] = float(m.group(1)) * {"": 1, "K": 1e3, "M": 1e6}[m.group(2)]
    return [b for b in blocks if t0 <= b["t"] <= t1]


def med(vals):
    return st.median(vals) if vals else float("nan")


args = sys.argv[1:]
for path, ready in zip(args[::2], args[1::2]):
    b = load(path, int(ready) + 10, int(ready) + 230)
    print(f"== {path} ({len(b)} bench seconds) ==")
    for c in sorted({c for x in b for c in x["kicks"]}):
        rows = [x["kicks"][c] for x in b if c in x["kicks"]]
        print(f"  cpu{c}: kicks/s {med([r[0] for r in rows]):.0f}  ended-in-IRQ/s {med([r[1] for r in rows]):.0f}"
              f"  request/s {med([r[2] for r in rows]):.0f}  nothing/s {med([r[3] for r in rows]):.0f}")
    print(f"  engine irq/s {med([x['irq'] for x in b]):.0f}  wakes/s {med([x['wake'] for x in b if x['wake'] is not None]):.0f}"
          f"  mmio/s {med([x['mmio'] for x in b]):.0f}  guest Mins/s {med([x['gins'] for x in b]) / 1e6:.2f}")
