"""Check a complete run and summarize per-workload medians and nearest-rank P95."""
from collections import Counter
import csv
import hashlib
import json
from math import ceil
from statistics import median

from build import OUT, VARIANTS

rows = json.loads((OUT / "measurements.json").read_text())
expected = {"validate": ["validate","boundary","narrow-boundary","pair-boundary","vec-boundary","kicks"],
            "stats": ["memory","pageend","compute","straight"],
            "timing": ["memory","smp-memory","compute","smp-compute","pageend","straight","vec-boundary"]}
counts = Counter((r["variant"],r["phase"],r["mode"]) for r in rows)
required = Counter({(v, phase, mode): 2*len(VARIANTS) if phase=="timing" else 1
                    for v in VARIANTS for phase, modes in expected.items() for mode in modes})
if counts != required or not all(r["correct"] and r["split"] for r in rows):
    raise ValueError("Incomplete, mixed or failed differential run")
for row in rows:
    if row["mode"]=="kicks" and (row["posted"]!=2000 or row["ticks"]<2000):
        raise ValueError("Kick stress did not finish")
    if row["mode"]=="validate" and not all(row[k] for k in ("pan_fault","translation_fault","smc","tlbi")):
        raise ValueError("Incomplete MMU test")
report=[]
for mode in expected["timing"]:
    sizes=set()
    for v in VARIANTS:
        runs=[r for r in rows if r["variant"]==v and r["mode"]==mode and r["phase"]=="timing"]
        guest=sorted(r["guest_ns"] for r in runs)
        native=median(r["native_ns"] for r in runs)
        n=runs[0]["iterations"]
        sizes.update((r["iterations"],r.get("vcpus",1)) for r in runs)
        if len(sizes)!=1:
            raise ValueError("Mismatched workload size")
        report.append(dict(mode=mode,variant=v,runs=len(runs),iterations_per_cpu=n,
            vcpus=runs[0].get("vcpus",1),median_ms=round(median(guest)/1e6,4),
            p95_ms=round(guest[ceil(.95*len(guest))-1]/1e6,4),native_ms=round(native/1e6,4),
            extra_ns_per_access=round((median(guest)-native)/n,4) if mode in ("memory","pageend") else None))
with (OUT/"summary.csv").open("w",newline="",encoding="utf8") as f:
    writer=csv.DictWriter(f,fieldnames=list(report[0]))
    writer.writeheader()
    writer.writerows(report)
metadata={"rows":len(rows),"elf_sha256":{v:hashlib.sha256((OUT/v).read_bytes()).hexdigest() for v in VARIANTS},
          "retired_instructions":None,"guest_desktop_boot_ms":None,"guest_app_launch_ms":None,
          "power_w":None,"sustained_30min":None}
(OUT/"coverage.json").write_text(json.dumps(metadata,indent=2))
print("Validated",len(rows),"records and",len(report),"timing groups")
