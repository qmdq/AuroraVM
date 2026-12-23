"""Run only standalone test code. No access to guest files or app settings."""
import hashlib, json, subprocess, sys, statistics
from build import OUT, VARIANTS

adb = ["adb", "-s", sys.argv[1]]
remote = "/data/local/tmp/avm-v5"
variants = list(VARIANTS)
def shell(cmd):
    return subprocess.check_output([*adb,"shell",cmd],text=True,timeout=120)

shell("mkdir -p "+remote)
if "request" in VARIANTS:
    results = {}
    for v in variants:
        name = v + "-race"
        subprocess.run([*adb,"push",OUT/name,remote+"/"+name],check=True)
        output = shell(f"cd {remote} && chmod 755 {name} && (./{name}; echo status=$?)")
        print(v, output, flush=True)
        expected = "0x41000 0x81000 ack 1 2\nstatus=0" if v == "request" else "0x81000 0x81000 ack 1 2\nstatus=1"
        if expected not in output:
            raise RuntimeError("Unexpected IJC invalidation sequence")
        results[v] = output
    (OUT/"race.json").write_text(json.dumps(results, indent=2))
for name in variants:
    subprocess.run([*adb,"push",OUT/name,remote+"/"+name],check=True)
    digest = hashlib.sha256((OUT/name).read_bytes()).hexdigest()
    if shell(f"cd {remote} && chmod 755 {name} && sha256sum {name}").split()[0] != digest:
        raise RuntimeError("ELF mismatch")
rows=[]
def batch(phase, commands):
    lines = ["set -e", "cd "+remote]
    for name,args in commands:
        mask="60" if args.startswith(("smp","kicks")) else "80"
        lines.append(f"taskset {mask} ./{name} {args} 2>&1")
    raw=shell("\n".join(lines))
    data=[json.loads(line) for line in raw.splitlines() if line.startswith("{")]
    if len(data)!=len(commands) or not all(row["correct"] and row["split"] for row in data):
        raise RuntimeError(raw[-2048:])
    for (name,args), row in zip(commands,data):
        rows.append(dict(variant=name,phase=phase,**row))
    (OUT/"measurements.json").write_text(json.dumps(rows,indent=1))
    print(phase,len(rows),flush=True)

batch("validate",[(v,case) for v in variants for case in (
    "validate 1","boundary 8192","narrow-boundary 8192","pair-boundary 8192","vec-boundary 8192","kicks 1")])
batch("stats",[(v,case+" stats") for v in variants for case in (
    "memory 100000","pageend 100000","compute 100000","straight 10000")])
for workload in ("memory 50000000","smp-memory 25000000 2","compute 100000000",
                 "smp-compute 75000000 2","pageend 30000000","straight 500000","vec-boundary 80000"):
    for i in range(len(variants)):
        order=variants[i:]+variants[:i]
        batch("timing",[(v,workload) for v in order+order[::-1]])
    for v in variants:
        group=[row for row in rows if row["phase"]=="timing" and row["variant"]==v and row["mode"]==workload.split()[0]]
        print(workload,v,*[round(statistics.median(row[k] for row in group)/1e6,3) for k in ("guest_ns","native_ns")],flush=True)
for v in variants:
    for case in ("memory 600000000","straight 30000000"):
        result=shell(f"cd {remote} && taskset 80 ./{v} {case} profile 2>&1")
        (OUT/(v+"-"+case.split()[0]+".txt")).write_text(result)
