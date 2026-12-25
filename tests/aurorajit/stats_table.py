"""Summarize henge,stats=1 output: one row per stats block.

Usage: stats_table.py LOG [--sysreg N]
"""
import re
import sys
from pathlib import Path

text = Path(sys.argv[1]).read_text(errors="replace").splitlines()
top = int(sys.argv[sys.argv.index("--sysreg") + 1]) if "--sysreg" in sys.argv else 6


def num(pattern, line, group=1):
    m = re.search(pattern, line)
    return float(m.group(group)) if m else None


def rate(line, key):
    """`key 12.3K/s`, `key 4/s`, `key 1.5M/s` -> per second."""
    m = re.search(rf"\b{re.escape(key)} ([0-9.]+)([KM]?)/s", line)
    if not m:
        return None
    scale = {"": 1, "K": 1e3, "M": 1e6}[m.group(2)]
    return float(m.group(1)) * scale


def unit_rate(line, key, unit):
    """`<header> K/s: key 12, other 3` -> per second, the unit given once."""
    m = re.search(rf"\b{re.escape(key)} ([0-9.]+)(?![\d.])", line)
    return float(m.group(1)) * {"": 1, "K": 1e3, "M": 1e6}[unit] if m else None


blocks = []
cur = None
for line in text:
    m = re.match(r"stats\s+(\d+)s: blocks ([0-9.]+)([KM]?)/s", line)
    if m:
        cur = {"t": int(m.group(1)), "blocks": float(m.group(2)) * {"": 1, "K": 1e3, "M": 1e6}[m.group(3)]}
        blocks.append(cur)
        for key in ("translated", "slow mem", "mrs", "msr", "sys", "exc", "irq", "tlb flush", "fetch walks", "wfi", "flushes"):
            cur[key] = rate(line, key)
        continue
    if cur is None:
        continue
    if line.startswith("aurora: guest-insns"):
        cur["guest-insns"] = rate(line, "guest-insns")
        cur["indirect"] = rate(line, "indirect")
    elif line.startswith("slow mem causes"):
        for key in ("mmio", "code-page write", "page end", "tlb miss", "other", "entry-but-tag"):
            cur["sm:" + key] = unit_rate(line, key, "K")
    elif line.startswith("slow mem K/s"):
        for key in ("single", "pair", "literal", "excl", "cas", "atomic", "vec"):
            cur["kind:" + key] = unit_rate(line, key, "K")
    elif line.startswith("misses at"):
        cur["miss:BR/BLR"] = rate(line, "BR/BLR")
        cur["miss:RET"] = rate(line, "RET")
    elif line.startswith("entries "):
        cur["entries"] = rate(line, "entries")
        m = re.search(r"chain fill (\d+)%.*kick (\d+)%.*interrupt (\d+)%.*cached target (\d+)%.*cache miss (\d+)%", line)
        if m:
            cur["ent:chain%"], cur["ent:kick%"], cur["ent:irq%"], cur["ent:cached%"], cur["ent:miss%"] = map(int, m.groups())
    elif line.startswith("cache drops/s"):
        cur["drop:full"] = unit_rate(line, "full", "")
        cur["drop:code"] = unit_rate(line, "code", "")
    elif line.startswith("exit requests/s"):
        cur["req:tlbi"] = unit_rate(line, "TLBI posts", "")
        cur["req:wakes"] = unit_rate(line, "wakes", "")
        cur["req:kickall"] = unit_rate(line, "kick all", "")
    elif line.startswith("tlb misses K/s"):
        cur["tlb:el1"] = unit_rate(line, "el1 empty", "K")
        cur["tlb:el1conf"] = unit_rate(line, "el1 conflict", "K")
    elif line.startswith("refill:"):
        cur["refill:calls"] = rate(line, "calls")
        cur["refill:walks"] = rate(line, "walks")
    elif line.startswith("walks/s by caller"):
        for key in ("refill", "ijc_resolve", "cross_addend", "mem_slow", "other"):
            cur["walk:" + key] = unit_rate(line, key, "K")
    elif line.startswith("cpu0 take"):
        m = re.search(r"ready=(\d+) delivered=(\d+)", line)
        if m:
            cur["irq:ready"], cur["irq:delivered"] = int(m.group(1)), int(m.group(2))
    elif line.startswith("ijc:"):
        m = re.search(r"fills \d+ \(([0-9.]+)/s\)", line)
        cur["ijc:fills"] = float(m.group(1)) if m else None
    elif line.startswith("mmio region ") and not line.startswith("mmio region total"):
        m = re.match(r"mmio region (\S+): reads ([0-9.]+)K/s writes ([0-9.]+)K/s(.*)", line)
        if m:
            cur.setdefault("mmio", {})[m.group(1)] = (float(m.group(2)), float(m.group(3)), m.group(4).strip())
            cur["mmio_total"] = cur.get("mmio_total", 0) + (float(m.group(2)) + float(m.group(3))) * 1e3
    elif re.match(r"\s*S[13]_\d_C[0-9A-F]+_C\d_\d:", line):
        m = re.match(r"\s*(S[13]_\d_C[0-9A-F]+_C\d_\d): (\d+) reads (\d+) writes", line)
        if m:
            cur.setdefault("sysreg", []).append((m.group(1), int(m.group(2)), int(m.group(3))))

if not blocks:
    sys.exit("no stats blocks found")

def deltas(key):
    out = []
    prev = None
    for b in blocks:
        v = b.get(key)
        if v is None:
            out.append(None)
        elif prev is None or b["t"] - prev[0] <= 0:
            out.append(None)
        else:
            out.append((v - prev[1]) / (b["t"] - prev[0]))
        prev = (b["t"], v) if v is not None else prev
    return out


irq = deltas("irq:delivered")
print("t  blocks/s  guestM/s  slowmem  mmio  pgend  other  tlbmiss | sysreg/s  BR/BLRmiss  entries  miss%  chain% | kicks/s tlbi  wakes  kickall | refillwalks  ijc fills  irq/s")
for b, i in zip(blocks, irq):
    g = b.get("guest-insns")
    sysr = sum(r + w for _, r, w in b.get("sysreg", []))
    print(f"{b['t']:>3} {b['blocks']/1e3:7.0f}K {((g or 0)/1e6):7.2f}M {(b.get('slow mem') or 0)/1e3:6.0f}K {(b.get('sm:mmio') or 0)/1e3:5.0f}K "
          f"{(b.get('sm:page end') or 0)/1e3:5.0f}K {(b.get('sm:other') or 0)/1e3:5.0f}K {(b.get('sm:tlb miss') or 0)/1e3:5.0f}K | {sysr/1e3:7.1f}K "
          f"{(b.get('miss:BR/BLR') or 0)/1e3:9.0f}K {(b.get('entries') or 0)/1e6:6.2f}M {b.get('ent:miss%')!s:>5} {b.get('ent:chain%')!s:>6} | "
          f"{(b.get('req:kickall') or 0):>6.0f} {(b.get('req:tlbi') or 0):>5.0f} {(b.get('req:wakes') or 0):>6.0f} {(b.get('req:kickall') or 0):>7.0f} | "
          f"{(b.get('refill:walks') or 0)/1e3:9.0f}K {(b.get('ijc:fills') or 0)/1e3:9.1f}K {('-' if i is None else f'{i:.0f}'):>6}")

if any(b.get("mmio") for b in blocks):
    print("\nMMIO by region (K/s reads+writes, summed over blocks that reported):")
    regions = {}
    for b in blocks:
        for name, (r, w, tag) in b.get("mmio", {}).items():
            agg_r, agg_w, tag0, n = regions.get(name, (0.0, 0.0, tag, 0))
            regions[name] = (agg_r + r, agg_w + w, tag0, n + 1)
    for name, (r, w, tag, n) in sorted(regions.items(), key=lambda kv: -(kv[1][0] + kv[1][1])):
        print(f"  {name:<16} reads {r/len(blocks):>7.1f}K/s  writes {w/len(blocks):>7.1f}K/s  ({tag or 'QEMU'})")

print("\nsysreg histogram (reads+writes per second, summed over blocks):")
agg = {}
for b in blocks:
    for name, r, w in b.get("sysreg", []):
        agg[name] = agg.get(name, 0) + r + w
for name, v in sorted(agg.items(), key=lambda kv: -kv[1])[:top]:
    print(f"  {name:<16} {v/len(blocks):>10.0f}/s avg")
