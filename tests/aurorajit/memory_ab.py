"""Device A/B for the guest-RAM huge page hint (0026): chase and memory benches,
THP default vs HV_NO_THP=1, with the host memory numbers of each run.

Usage: memory_ab.py SERIAL [BENCH=build/bench-chain/r0026] [DATA_KB=524288] [REPS=5]
"""
import json
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

serial = sys.argv[1]
bench = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("build/bench-chain/r0026")
data_kb = sys.argv[3] if len(sys.argv) > 3 else "524288"
reps = int(sys.argv[4]) if len(sys.argv) > 4 else 5
adb = ["adb", "-s", serial]
remote = "/data/local/tmp/aurora-mem-ab"


def shell(cmd, env=None, timeout=120):
    prefix = "".join(f"{k}={v} " for k, v in (env or {}).items())
    out = subprocess.run([*adb, "shell", "-T", f"cd {remote} && {prefix}{cmd}"],
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
    return out.stdout.decode(errors="replace")


subprocess.run([*adb, "shell", "mkdir -p " + remote], check=True)
subprocess.run([*adb, "push", str(bench), remote + "/bench"], check=True, stdout=subprocess.DEVNULL)
subprocess.run([*adb, "shell", "chmod 755 " + remote + "/bench"], check=True)
print("page size:", shell("getconf PAGE_SIZE").strip())
print("thp enabled:", shell("cat /sys/kernel/mm/transparent_hugepage/enabled 2>&1").strip())
print("thp defrag:", shell("cat /sys/kernel/mm/transparent_hugepage/defrag 2>&1").strip())


def run(mode, iters, no_thp):
    env = {"HV_BENCH_DATA_KB": data_kb}
    if no_thp:
        env["HV_NO_THP"] = "1"
    # Pin to logical CPU 7 as the v7 microbenchmarks did: an unpinned thread hops
    # between big and little cores and the run-to-run spread reaches 2x.
    text = shell(f"taskset 80 ./bench {mode} {iters}", env)
    host = re.search(r'\{"host_mem":(\{.*?\})\}', text)
    main = re.search(r'\{"mode":.*\}', text)
    if not main:
        raise RuntimeError(text[-600:])
    d = json.loads(main.group(0))
    d["host"] = json.loads(host.group(1)) if host else {}
    return d


rows = []
for mode, iters in (("chase", 512000), ("memory", 2000000)):
    for label, no_thp in (("thp", False), ("no-thp", True)):
        samples = []
        for _ in range(reps):
            d = run(mode, iters, no_thp)
            samples.append(d)
        guest = [d["guest_ns"] / d["iterations"] for d in samples]
        native = [d["native_ns"] / d["iterations"] for d in samples]
        huge = statistics.median(d["host"].get("anon_huge_mb", 0) for d in samples)
        rss = statistics.median(d["host"].get("rss_mb", 0) for d in samples)
        faults = statistics.median(d["host"].get("minflt", 0) for d in samples)
        rows.append((mode, label, statistics.median(guest), statistics.median(native), rss, huge, faults))
        print(f"{mode:8s} {label:7s} guest {statistics.median(guest):6.2f} ns/iter (native {statistics.median(native):5.2f})"
              f"  rss {rss:7.1f} MB  anon huge {huge:7.1f} MB  minflt {faults:9.0f}", flush=True)

print("\n| 负载 | 配置 | guest ns/轮 | 原生 ns/轮 | RSS MB | 大页 MB | minflt |")
print("|---|---|---:|---:|---:|---:|---:|")
for mode, label, g, n, rss, huge, faults in rows:
    print(f"| {mode} | {label} | {g:.2f} | {n:.2f} | {rss:.1f} | {huge:.1f} | {faults:.0f} |")
out = Path("build/memory-ab.json")
out.parent.mkdir(exist_ok=True)
out.write_text(json.dumps({"data_kb": data_kb, "rows": rows}, indent=1))
print("saved", out)
