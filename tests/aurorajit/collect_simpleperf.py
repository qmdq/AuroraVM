#!/usr/bin/env python3
"""Collect five-second QEMU/Henge samples for Windows desktop actions."""

import argparse
from contextlib import contextmanager
import json
import pathlib
import shlex
import subprocess
import sys
import time

PACKAGE = "com.pxkf.qodroid.aurorajit"
ENGINE_NAMES = {"libqemu-system-aarch64.so", "libaurora-neptune-qemu.so"}
OUT_DIR = pathlib.Path(__file__).resolve().parents[2] / "build" / "simpleperf"
SCENARIOS = {
    "idle": ("Keep the Windows desktop idle and untouched", (), 0),
    "switch": ("Alt-tab or click between two windows repeatedly", ("alt", "tab"), 4),
    "settings": ("Start with Settings closed, then open it once", ("meta_l", "i"), 1),
    "start-menu": ("Start with the menu closed, then open it once", ("meta_l",), 1),
    "explorer": ("Start with Explorer windows closed, then open one", ("meta_l", "e"), 1),
    "task-manager": ("Start with Task Manager closed, then open it once", ("ctrl", "shift", "esc"), 1),
    "context-menu": ("Focus the desktop, then open the context menu once", ("shift", "f10"), 1),
}
DEFAULT_SCENES = ("idle", "switch", "settings")


def adb(*args: str, check: bool = True) -> str:
    result = subprocess.run(
        ["adb", *args], text=True, encoding="utf-8", errors="replace",
        capture_output=True, timeout=20,
    )
    if check and result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip())
    return result.stdout


def qemu_pid() -> str:
    pid = adb("shell", "run-as", PACKAGE, "cat", "files/qemu.pid").strip()
    if not pid.isdigit():
        raise RuntimeError("QEMU pid not found; start Windows first")
    cmd = private("cat", f"/proc/{pid}/cmdline").split("\0")
    if pathlib.PurePosixPath(cmd[0]).name not in ENGINE_NAMES:
        raise RuntimeError("QEMU pid is stale; restart the VM")
    print("Accelerator:", cmd[cmd.index("-accel") + 1] if "-accel" in cmd else "default")
    return pid


def private(*args):
    return adb("shell", "run-as", PACKAGE, *args)


def qmp(command, **args):
    data = [json.dumps({"execute": "qmp_capabilities"}),
            json.dumps({"execute": command, "arguments": args, "id": "perf"})]
    raw = subprocess.check_output(
        ["adb", "shell", "-T", "run-as", PACKAGE, "nc", "-w", "3", "-q", "1",
         "-U", "files/qmp.sock"], input=("\n".join(data) + "\n").encode(), timeout=6)
    for line in raw.splitlines():
        if line.strip():
            reply = json.loads(line)
            if reply.get("id") == "perf":
                if "error" in reply:
                    raise RuntimeError(reply["error"])
                return reply["return"]
    raise RuntimeError("QMP did not reply")


@contextmanager
def histogram(device, pid):
    if not device:
        yield
        return
    disk = next((d for d in qmp("query-blockstats") if d.get("device") == device), None)
    if not disk or not disk.get("qdev"):
        raise ValueError(f"No attached QEMU device for {device}")
    stats = disk["stats"]
    device = disk["qdev"]
    if any(k.endswith("_latency_histogram") for k in stats):
        yield
        return
    bounds = [base * step for base in (10000, 100000, 1000000, 10000000, 100000000)
              for step in (1, 2, 3, 4, 5, 6, 7, 8, 9)]
    qmp("block-latency-histogram-set", id=device, boundaries=bounds)
    try:
        yield
    finally:
        if qemu_pid() == pid:
            qmp("block-latency-histogram-set", id=device)


def summarize(start, end):
    elapsed = end["time_ns"] - start["time_ns"]
    print(f"Scheduler window {elapsed / 1e9:.3f}s")
    for tid, row in end["cpus"].items():
        run, wait, slices = [v - u for u, v in zip(start["cpus"][tid], row)]
        print(f"tid={tid} run_ms={run/1e6:.1f} runnable_wait_ms={wait/1e6:.1f} slices={slices}")
    old = {d["device"]: d["stats"] for d in start["disks"] if d.get("device")}
    for disk in end["disks"]:
        name = disk.get("device")
        if name not in old:
            continue
        stats = disk["stats"]
        for op in ("rd", "wr"):
            ops, size = (
                stats[key] - old[name][key]
                for key in (f"{op}_operations", f"{op}_bytes")
            )
            if ops or size:
                key = f"{op}_total_time_ns"
                duration = stats.get(key, 0) - old[name].get(key, 0)
                average = f" mean_us={duration / ops / 1000:.2f}" if ops > 0 and duration > 0 else ""
                print(f"{name} {op} operations={ops} bytes={size}{average}")
        for op in ("rd", "wr", "flush"):
            key = op + "_latency_histogram"
            a, b = old[name].get(key), disk["stats"].get(key)
            if not a or not b or a["boundaries"] != b["boundaries"]:
                continue
            bins = [v - u for u, v in zip(a["bins"], b["bins"])]
            if not sum(bins) or min(bins) < 0:
                continue
            for pct in (50, 95, 99):
                total = 0
                for count, upper in zip(bins, b["boundaries"] + [None]):
                    total += count
                    if total * 100 >= sum(bins) * pct:
                        limit = f"<= {upper/1000:g} us" if upper else "above last bucket"
                        print(f"{name} {op} n={sum(bins)} P{pct} {limit}")
                        break


def snapshot(pid):
    cpus = qmp("query-cpus-fast")
    cmd = f"cd /proc/{pid}/task || exit 1\n"
    for cpu in cpus:
        cmd += f"cat {int(cpu['thread-id'])}/schedstat || exit 1\n"
    before = time.monotonic_ns()
    rows = private("sh", "-c", shlex.quote(cmd)).splitlines()
    after = time.monotonic_ns()
    return dict(time_ns=(before + after) // 2, uncertainty_ns=(after - before) // 2,
                cpus={str(c["thread-id"]): list(map(int, row.split()))
                      for c, row in zip(cpus, rows)}, disks=qmp("query-blockstats"),
                freq_khz=adb("shell", "cat /sys/devices/system/cpu/cpufreq/policy*/scaling_cur_freq",
                             check=False).splitlines(),
                thermal=adb("shell", "dumpsys", "thermalservice", check=False))


def record(pid, label, remote, auto):
    _, keys, repetitions = SCENARIOS[label]
    with subprocess.Popen(["adb", "shell", "run-as", PACKAGE, "simpleperf", "record",
                           "-p", pid, "-e", "cpu-clock", "-f", "997", "--duration", "5",
                           "-o", remote]) as proc:
        if auto and repetitions:
            time.sleep(0.35)
            for _ in range(repetitions):
                if proc.poll() is not None:
                    raise RuntimeError("Recorder exited before input")
                qmp("send-key", keys=[dict(type="qcode", data=k) for k in keys],
                    **{"hold-time": 80})
                time.sleep(0.8)
        if proc.wait(timeout=12):
            raise RuntimeError("simpleperf failed")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--auto", action="store_true", help="Trigger the selected action via QMP")
    parser.add_argument("--scene", choices=SCENARIOS)
    parser.add_argument("--histogram", metavar="DRIVE", help="Enable scoped QMP block latency bins")
    parser.add_argument("--screens", action="store_true", help="Save private guest screenshots outside sampling")
    args = parser.parse_args()
    pid = qemu_pid()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = OUT_DIR / stamp
    out.mkdir(parents=True)
    print(out, flush=True)

    for label in (args.scene,) if args.scene else DEFAULT_SCENES:
        prompt, _, _ = SCENARIOS[label]
        if not args.auto:
            input(f"\n[{label}] {prompt}. Press Enter to sample for 5 seconds...")
        if qemu_pid() != pid or not qmp("query-status")["running"]:
            raise RuntimeError("VM changed or paused")
        remote = f"cache/{stamp}-{label}.data"
        with histogram(args.histogram, pid):
            start = snapshot(pid)
            record(pid, label, remote, args.auto)
            end = snapshot(pid)
        summarize(start, end)
        local = out / f"{label}.txt"
        tail = adb("shell", "run-as", PACKAGE, "tail", "-n", "2500",
                   "files/henge-stderr.log", check=False)
        metrics = ("miss", "flush", "translat", "wait", "kick", "irq", "mmio",
                   "insns", "mips", "entries ", "tlbi", "host mem", "retrans")
        local.with_suffix(".stats").write_text("\n".join(
            row for row in tail.splitlines() if any(k in row.lower() for k in metrics)
        ), encoding="utf-8")
        local.with_suffix(".json").write_text(json.dumps([start, end], indent=2))
        report = private("simpleperf", "report", "-i", remote, "--sort", "symbol")
        local.write_text(report, encoding="utf-8")
        raw = subprocess.check_output(["adb", "exec-out", "run-as", PACKAGE, "cat", remote])
        if not raw.startswith(b"PERFILE2") or len(raw) != int(private("stat", "-c", "%s", remote)):
            raise RuntimeError("Incomplete profile transfer")
        local.with_suffix(".data").write_bytes(raw)
        private("rm", remote)
        if args.screens:
            from PIL import Image
            from io import BytesIO
            shot = f"/data/user/0/{PACKAGE}/{remote}.ppm"
            qmp("screendump", filename=shot)
            with Image.open(BytesIO(subprocess.check_output(
                    ["adb", "exec-out", "run-as", PACKAGE, "cat", shot]))) as im:
                im.thumbnail((640, 400))
                im.save(local.with_suffix(".png"))
            private("rm", shot)
        top = [line for line in report.splitlines() if line.strip()][:26]
        print("\n".join(top))
        print(f"Saved: {local}")

    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
