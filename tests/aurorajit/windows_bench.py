"""Boot WinPE with a second NVMe test disk and run the raw-disk benchmark.

Uses the existing WinPE USB image, a FAT volume holding diskbench.exe and a
2 GiB QCOW2 test disk. The guest writes its result to sector zero of the test
disk. Always use a disposable image because the benchmark overwrites its data.
"""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import queue
import re
import shlex
import struct
import subprocess
import threading
import time

from build import ROOT
from check_winpe import ready, png
from nvme_trace_table import summarize as summarize_nvme_trace

PKG = "com.pxkf.qodroid.aurorajit"


def send_keys(qmp_stdio, keys):
    qmp_stdio("send-key", keys=keys, **{"hold-time": 50})
    time.sleep(0.03)


def type_text(qmp_stdio, text):
    def key(qcode, chord=None):
        send_keys(qmp_stdio, [{"type": "qcode", "data": x} for x in (chord or [qcode])])

    for ch in text:
        if ch == " ":
            key("spc")
        elif ch == "-":
            key("minus")
        elif ch == ".":
            key("dot")
        elif ch == "\\":
            key("backslash")
        elif ch == "=":
            key("equal")
        elif ch == ":":
            key("semicolon", ["shift", "semicolon"])
        elif ch == "%":
            key("5", ["shift", "5"])
        elif ch == "@":
            key("2", ["shift", "2"])
        elif ch == "&":
            key("7", ["shift", "7"])
        elif ch == "(":
            key("9", ["shift", "9"])
        elif ch == ")":
            key("0", ["shift", "0"])
        elif ch.isupper():
            key(ch.lower(), ["shift", ch.lower()])
        else:
            key(ch)


def fat16_file(image, name):
    bps = struct.unpack_from("<H", image, 11)[0]
    spc = image[13]
    reserved = struct.unpack_from("<H", image, 14)[0]
    fats = image[16]
    roots = struct.unpack_from("<H", image, 17)[0]
    fat_sectors = struct.unpack_from("<H", image, 22)[0]
    root_off = (reserved + fats * fat_sectors) * bps
    data_off = root_off + roots * 32
    base, dot, ext = name.partition(".")
    want = ((base.upper() + " " * 8)[:8] + (ext.upper() + " " * 3)[:3]).encode()
    for i in range(roots):
        entry = image[root_off + i * 32:root_off + i * 32 + 32]
        if entry[:11] == want:
            cluster = struct.unpack_from("<H", entry, 26)[0]
            size = struct.unpack_from("<I", entry, 28)[0]
            off = data_off + (cluster - 2) * spc * bps
            return image[off:off + size].decode(errors="replace")
    return None


def cpu_temp(serial):
    """Hottest real CPU zone in C. thermalservice also reports stale virtual
    sensors stuck at 93.9 on this MEIZU, so read the kernel zones like the app."""
    script = ("for z in /sys/class/thermal/thermal_zone*; do t=$(cat $z/type 2>/dev/null); "
              "case \"$t\" in cpu-*) echo \"$(cat $z/temp 2>/dev/null)\";; esac; done")
    out = subprocess.check_output([*adb_shell(serial), script], timeout=20)
    temps = [int(x) / 1000.0 for x in re.findall(rb"\b(\d{4,6})\b", out) if 1000 <= int(x) <= 200000]
    return max(temps) if temps else None


def adb_shell(serial):
    return ["adb", "-s", serial, "shell", "-T"]


def main(serial, iothread, trace, disk="bench.qcow2", label="bench", nvme_opts="", fmt="qcow2",
         cool_to=0.0, its="on", stats=False, henge_cost=False, engine=None,
         lpi_byte_scan=False, shell_workdir=None, disk_cache="writeback",
         poll_max_ns=None, diskbench_exe=ROOT / "out/diskbench.exe",
         bench_seconds=240, latency_trace=False, read_nowait=False, trace_events=(),
         block_stats=False, host_metrics=False, vcpu_pin=None, wfi_poll_us=None,
         vcpus=2, nvme_io_core=None, nvme_io_queues=None,
         nvme_io_threads=1, nvme_io_cores=(), nvme_queue_thread=False):
    adb = ["adb", "-s", serial]
    out = ROOT / "build" / "windows" / (label + "-" + time.strftime("%Y%m%d-%H%M%S"))
    out.mkdir(parents=True, exist_ok=True)
    def shell(cmd, timeout=60):
        return subprocess.check_output([*adb, "shell", "-T", cmd],
                                       timeout=timeout).decode(errors="replace").strip()

    def bench_command(cmd):
        if shell_workdir:
            return f"cd {shlex.quote(shell_workdir + '/files')} && {cmd}"
        return f"run-as {PKG} sh -c " + shlex.quote(f"cd files && {cmd}")

    def read_bench_file(path, timeout=15):
        return subprocess.check_output(
            [*adb, "exec-out", bench_command(f"cat {shlex.quote(path)}")], timeout=timeout)

    # Back-to-back WinPE boots on a passively cooled phone throttle the second
    # run (measured: 84 s boot cool, 163 s hot, >220 s heat-soaked). Wait for the
    # big cores to cool below the threshold so runs are comparable.
    start_temp = None
    if cool_to > 0:
        deadline = time.monotonic() + 900
        while True:
            temp = cpu_temp(serial)
            print(f"cpu max temp {temp}", flush=True)
            if temp is None:
                break
            if temp <= cool_to:
                time.sleep(3)
                start_temp = cpu_temp(serial)
                if start_temp is None or start_temp <= cool_to:
                    break
            if time.monotonic() >= deadline:
                raise RuntimeError(f"Device remained above the requested {cool_to} C")
            time.sleep(15)
    else:
        start_temp = cpu_temp(serial)
    print("cpu max temp at start", start_temp, flush=True)

    apk = shell("pm path " + PKG).splitlines()[0].removeprefix("package:")
    engine = engine or apk.rsplit("/", 1)[0] + "/lib/arm64/libqemu-system-aarch64.so"
    shell(bench_command("mkdir -p win11/bench"))
    # Stale NVRAM boot options accumulate across runs and leave the firmware stuck
    # before its console comes up (measured: run 1 and 2 boot, every later run
    # black at 800x600). Start every run from the pristine variable store, as
    # windows_boot.py and the app's ISO boot do.
    shell(bench_command("cp AAVMF_VARS.fd win11/bench-vars.fd"
                        " && truncate -s 67108864 win11/bench-vars.fd"))
    fat_data = (ROOT / "out/bench.img").read_bytes()
    subprocess.run(
        [*adb, "shell", "-T", bench_command("base64 -d > win11/bench/avm-bench.img")],
        input=base64.encodebytes(fat_data), check=True)
    print(shell(bench_command("sha256sum win11/bench/avm-bench.img")), flush=True)
    # vvfat exposes the whole directory, so the guest runs the exe from here.
    exe_data = diskbench_exe.read_bytes()
    subprocess.run(
        [*adb, "shell", "-T", bench_command("base64 -d > win11/bench/diskbench.exe")],
        input=base64.encodebytes(exe_data), check=True)
    print(shell(bench_command("sha256sum win11/bench/diskbench.exe")), flush=True)
    nvme = "nvme,drive=benchdisk,serial=bench" + ("," + nvme_opts if nvme_opts else "")
    if nvme_io_queues is not None:
        nvme += f",max_ioqpairs={nvme_io_queues}"
    iothread_args = []
    if iothread:
        for index in range(nvme_io_threads):
            name = f"nvmeio{index}"
            obj = f"iothread,id={name}"
            if poll_max_ns is not None:
                obj += f",poll-max-ns={poll_max_ns}"
            iothread_args.extend(("-object", obj))
            prop = "iothread" if index == 0 else f"aurora-iothread{index + 1}"
            nvme += f",{prop}={name}"
    if nvme_queue_thread:
        iothread_args.extend(("-object", "iothread,id=nvmequeue,poll-max-ns=0"))
        nvme += ",aurora-queue-iothread=nvmequeue"
    cmd = [engine, "-no-user-config", "-nodefaults", "-M",
           # The app's Henge path runs the virt machine with its=on (MSI-X
           # capable); its=off is the INTx control used by the earlier rounds.
           f"virt,gic-version=3,its={its},virtualization=off,acpi=on",
           "-accel", "henge" + (",stats=1" if stats else ""), "-cpu", "cortex-a53",
           "-smp", str(vcpus), "-m", "1024",
           "-L", ".",
           "-drive", "if=pflash,unit=0,format=raw,readonly=on,file=../cache/AAVMF_CODE.fd.pad67108864",
           "-drive", "if=pflash,unit=1,format=raw,file=win11/bench-vars.fd",
           "-device", "ramfb", "-display", "none", "-nic", "none",
           "-device", "qemu-xhci,id=usb", "-device", "usb-kbd,bus=usb.0",
           "-drive", "if=none,id=boot,format=raw,readonly=on,file=win11/AuroraVM-Win11-ARM64-PE.img",
           "-device", "qemu-xhci,id=bootusb",
           "-device", "usb-storage,drive=boot,bus=bootusb.0,bootindex=1",
           "-drive", "if=none,id=benchmedia,format=vvfat,file=fat:win11/bench",
           "-device", "qemu-xhci,id=benchusb",
           "-device", "usb-storage,drive=benchmedia,bus=benchusb.0",
           "-drive", f"if=none,id=benchdisk,format={fmt},file=win11/{disk},cache={disk_cache}",
           *iothread_args, "-device", nvme,
           "-qmp", "stdio", "-serial", "file:win11/bench/serial.log"]
    if trace or latency_trace:
        cmd += ["--trace", "enable=pci_nvme*" if trace else "enable=pci_nvme_*latency"]
    for event in trace_events:
        cmd += ["--trace", f"enable={event}"]
    print(f"its={its} stats={stats} trace={trace} henge_cost={henge_cost}"
          f" lpi_byte_scan={lpi_byte_scan} cache={disk_cache} iothread={iothread}"
          f" poll_max_ns={poll_max_ns} latency_trace={latency_trace}"
          f" read_nowait={read_nowait}", flush=True)
    start = time.monotonic()
    env = "HV_JIT_SPLIT=1" + (" HENGE_COST=1" if henge_cost else "")
    if lpi_byte_scan:
        env += " HENGE_LPI_BYTE_SCAN=1"
    if read_nowait:
        env += " AURORA_FILE_READ_NOWAIT=1"
    if vcpu_pin is not None:
        env += " HV_VCPU_PIN=" + shlex.quote(vcpu_pin)
    if wfi_poll_us is not None:
        env += f" AURORA_WFI_POLL_US={wfi_poll_us}"
    if nvme_io_core is not None:
        nvme_io_cores = (nvme_io_core,)
    if nvme_io_cores:
        env += " AURORA_NVME_IO_CORES=" + ",".join(map(str, nvme_io_cores))
    remote = bench_command(
        f"{env} timeout -k 3 600 " + shlex.join(cmd) +
        " 2>win11/bench/qemu.err")
    proc = subprocess.Popen(
        [*adb, "shell", "-T", remote],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    messages = queue.Queue()

    def reader():
        for raw in proc.stdout:
            line = raw.decode(errors="replace").strip()
            try:
                messages.put(json.loads(line))
            except ValueError:
                print(line[:240], flush=True)
        messages.put(None)

    threading.Thread(target=reader, daemon=True).start()

    def qmp_stdio(op, **params):
        proc.stdin.write((json.dumps({"execute": op, "arguments": params}) + "\n").encode())
        proc.stdin.flush()
        while True:
            msg = messages.get(timeout=20)
            if msg is None or "error" in msg:
                raise RuntimeError(str(msg))
            if "return" in msg:
                return msg["return"]

    def host_sample(pid):
        fields = shell(bench_command(f"cat /proc/{pid}/stat")).rsplit(")", 1)[1].split()
        io_text = shell(bench_command(f"cat /proc/{pid}/io"))
        counters = dict(line.split(": ", 1) for line in io_text.splitlines())
        return {"at": time.monotonic(), "ticks": int(fields[11]) + int(fields[12]),
                "read_bytes": int(counters["read_bytes"]), "write_bytes": int(counters["write_bytes"])}

    matched = False
    process_usage = {}
    io_affinity = None
    worker_affinity = {}
    try:
        qmp_stdio("qmp_capabilities")
        version = qmp_stdio("query-version")
        print(version, flush=True)
        if iothread:
            io_threads = {t["id"]: t for t in qmp_stdio("query-iothreads")}
            if nvme_queue_thread and "nvmequeue" not in io_threads:
                raise RuntimeError("The separate NVMe queue thread is missing")
            for index in range(nvme_io_threads):
                name = f"nvmeio{index}"
                tid = int(io_threads[name]["thread-id"])
                status = shell(bench_command(f"cat /proc/{tid}/status"))
                mask = next(line.split(":", 1)[1].strip() for line in status.splitlines()
                            if line.startswith("Cpus_allowed_list:"))
                if index < len(nvme_io_cores) and mask != str(nvme_io_cores[index]):
                    raise RuntimeError(f"{name} affinity: wanted {nvme_io_cores[index]}, got {mask}")
                worker_affinity[name] = mask
            if nvme_io_core is not None:
                io_affinity = worker_affinity["nvmeio0"]
        next_shot = 3
        while time.monotonic() - start < 220:
            elapsed = time.monotonic() - start
            if elapsed >= next_shot:
                qmp_stdio("screendump", filename="win11/bench/frame.ppm")
                raw = read_bench_file("win11/bench/frame.ppm")
                (out / f"{elapsed:06.1f}.ppm").write_bytes(raw)
                if not matched and ready(raw):
                    matched = True
                    (out / "ready.png").write_bytes(png(raw))
                    print("WinPE ready at", elapsed, flush=True)
                    break
                next_shot += 8
            time.sleep(0.7)
        if not matched:
            raise RuntimeError("WinPE did not reach the ready marker")

        if block_stats:
            before_stats = qmp_stdio("query-blockstats")
        if host_metrics:
            tick_hz = int(shell("getconf CLK_TCK"))
            tid = int(qmp_stdio("query-cpus-fast")[0]["thread-id"])
            status = shell(bench_command(f"cat /proc/{tid}/status"))
            pid = int(next(line.split()[1] for line in status.splitlines() if line.startswith("Tgid:")))
            usage_before = host_sample(pid)
        # Run the benchmark from whichever drive holds the FAT image.
        type_text(qmp_stdio, "C:\\diskbench.exe")
        send_keys(qmp_stdio, [{"type": "qcode", "data": "ret"}])
        time.sleep(bench_seconds)
        if host_metrics:
            usage_after = host_sample(pid)
            delta = {key: usage_after[key] - usage_before[key] for key in usage_after}
            process_usage = {"window_s": round(delta["at"], 3),
                             "cpu_one_core_percent": round(delta["ticks"] * 100 / (tick_hz * delta["at"]), 1),
                             "read_bytes": delta["read_bytes"], "write_bytes": delta["write_bytes"]}
        if block_stats:
            after_stats = qmp_stdio("query-blockstats")
            stats_json = {"before": before_stats, "after": after_stats}
            (out / "blockstats.json").write_text(json.dumps(stats_json, indent=2), encoding="utf-8")
        qmp_stdio("screendump", filename="win11/bench/frame.ppm")
        raw = read_bench_file("win11/bench/frame.ppm")
        (out / "result.png").write_bytes(png(raw))
        print("result screen", out / "result.png", flush=True)
    finally:
        if proc.poll() is None:
            try:
                qmp_stdio("quit")
            except Exception:
                pass
        proc.wait(timeout=20)

    apk = shell("pm path " + PKG).splitlines()[0].removeprefix("package:")
    imgtool = apk.rsplit("/", 1)[0] + "/lib/arm64/libqemu-img.so"
    # qemu-img dd treats the input as raw unless the format is given, which
    # would read the qcow2 container header instead of guest sector 0.
    shell(bench_command(shlex.join([imgtool, "dd", "-f", fmt, f"if=win11/{disk}",
                                   "of=win11/bench/result.bin", "bs=4096", "count=1"])))
    result_raw = read_bench_file("win11/bench/result.bin", timeout=30)
    result = result_raw.decode(errors="replace")
    # The guest prefixes the result with disk-probe diagnostics.
    start = result.find('{"bench":"avm_qd1_v2",')
    if start < 0:
        start = result.find('{"seq_write_mb_s":')
    if start < 0:
        raise RuntimeError(f"No benchmark result in the test disk's first sector: {result!r}")
    measurements, _ = json.JSONDecoder().raw_decode(result, start)
    result_json = json.dumps(measurements)
    print(result_json, flush=True)
    (out / "result.json").write_text(result_json + "\n", encoding="utf-8")
    metadata = {"engine": version.get("package"), "winpe_ready_s": round(elapsed, 3),
                "start_temp_c": start_temp, "end_temp_c": cpu_temp(serial), "its": its,
                "disk_cache": disk_cache, "iothread": iothread, "poll_max_ns": poll_max_ns,
                "read_nowait": read_nowait, "vcpu_pin": vcpu_pin, "wfi_poll_us": wfi_poll_us,
                "vcpus": vcpus, "nvme_io_affinity": io_affinity,
                "nvme_io_queues": nvme_io_queues,
                "nvme_io_threads": nvme_io_threads if iothread else 0,
                "nvme_queue_thread": nvme_queue_thread,
                "nvme_worker_affinity": worker_affinity}
    if process_usage:
        metadata["host_usage"] = process_usage
    (out / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    if trace or latency_trace or stats or henge_cost or trace_events:
        # Keep the engine / trace log with the results: the latency split and
        # the MSI-X vs INTx count come out of it.
        log = read_bench_file("win11/bench/qemu.err", timeout=120).decode(errors="replace")
        (out / "qemu.err").write_text(log, encoding="utf-8")
        if trace:
            msix = log.count("pci_nvme_irq_msix")
            pin = log.count("pci_nvme_irq_pin")
            print(f"NVMe interrupts in the trace: MSI-X {msix}, INTx {pin}", flush=True)
        if (trace or latency_trace) and "pci_nvme_io_latency" in log:
            summarize_nvme_trace(log.splitlines())
    print(out, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("serial")
    p.add_argument("--iothread", action="store_true",
                   help="attach the benchmark NVMe disk to a dedicated iothread")
    p.add_argument("--nvme-io-core", type=int, help="pin and verify the dedicated NVMe IOThread")
    p.add_argument("--nvme-io-threads", type=int, choices=(1, 2, 4), default=1)
    p.add_argument("--nvme-queue-thread", action="store_true", help="use a separate NVMe SQ/CQ thread")
    p.add_argument("--nvme-io-cores", help="comma-separated host CPU IDs, one per NVMe IOThread")
    p.add_argument("--nvme-io-queues", type=int, choices=(1, 2, 4, 8),
                   help="maximum number of NVMe I/O queue pairs exposed to the guest")
    p.add_argument("--trace", action="store_true",
                   help="enable pci_nvme* QEMU trace events in qemu.err")
    p.add_argument("--latency-trace", action="store_true",
                   help="enable only NVMe queue latency events")
    p.add_argument("--trace-event", action="append", default=[], help="enable an additional QEMU trace event")
    p.add_argument("--block-stats", action="store_true", help="save QEMU block counters around diskbench")
    p.add_argument("--host-metrics", action="store_true", help="record QEMU process CPU and file I/O counters")
    p.add_argument("--disk", default="bench.qcow2",
                   help="test disk under files/win11 (created beforehand with libqemu-img.so)")
    p.add_argument("--label", default="bench", help="prefix of the output directory")
    p.add_argument("--nvme-opts", default="",
                   help="extra nvme device options, e.g. inline-io=off for the A/B control")
    p.add_argument("--format", default="qcow2", help="test image format: qcow2 or raw")
    p.add_argument("--cool-to", type=float, default=0.0,
                   help="wait until the hottest CPU zone is at or below this (C) before booting")
    p.add_argument("--its", choices=("on", "off"), default="on",
                   help="GIC ITS: on = the app's Henge path (MSI-X capable), off = INTx control")
    p.add_argument("--stats", action="store_true",
                   help="henge,stats=1: engine counters every second into qemu.err")
    p.add_argument("--henge-cost", action="store_true",
                   help="record HengE exit costs, including the ICC_IAR1 BQL and service times")
    p.add_argument("--engine", help="absolute device path of a standalone QEMU build")
    p.add_argument("--shell-workdir", help="device scratch directory with a staged files/ and cache/ layout")
    p.add_argument("--disk-cache", choices=("writeback", "none", "writethrough"), default="writeback")
    p.add_argument("--read-nowait", action="store_true", help="enable experimental host cached reads")
    p.add_argument("--poll-max-ns", type=int, help="maximum busy poll duration for the NVMe IOThread")
    p.add_argument("--diskbench-exe", type=Path, default=ROOT / "out/diskbench.exe")
    p.add_argument("--bench-seconds", type=float, default=240,
                   help="time allowed for the guest benchmark after WinPE boots")
    p.add_argument("--lpi-byte-scan", action="store_true",
                   help="use byte-by-byte GICv3 LPI table reads for the A/B control")
    p.add_argument("--vcpus", type=int, choices=(1, 2, 4), default=2)
    p.add_argument("--vcpu-pin", help="comma-separated host CPU IDs, e.g. 7,2")
    p.add_argument("--wfi-poll-us", type=int, help="bounded host IRQ poll after guest WFI")
    args = p.parse_args()
    if args.vcpu_pin is not None:
        if not re.fullmatch(r"[0-9]{1,2}(,[0-9]{1,2})*", args.vcpu_pin):
            p.error("--vcpu-pin must specify a list of host CPU IDs")
        cores = list(map(int, args.vcpu_pin.split(",")))
        if len(cores) != args.vcpus or len(set(cores)) != len(cores):
            p.error("--vcpu-pin must specify one distinct host CPU ID per vCPU")
    if args.poll_max_ns is not None and (not args.iothread or args.poll_max_ns < 0):
        p.error("--poll-max-ns requires --iothread and a non-negative duration")
    if args.nvme_io_core is not None and (not args.iothread or not 0 <= args.nvme_io_core <= 1023):
        p.error("--nvme-io-core requires --iothread and a CPU ID between 0 and 1023")
    if args.nvme_io_threads != 1 and not args.iothread:
        p.error("--nvme-io-threads requires --iothread")
    if args.nvme_queue_thread and args.nvme_io_threads == 1:
        p.error("--nvme-queue-thread requires two or four block IOThreads")
    cores = ()
    if args.nvme_io_cores is not None:
        if not args.iothread or args.nvme_io_core is not None:
            p.error("--nvme-io-cores requires --iothread and cannot be combined with --nvme-io-core")
        if not re.fullmatch(r"[0-9]{1,4}(,[0-9]{1,4})*", args.nvme_io_cores):
            p.error("--nvme-io-cores must specify a comma-separated list of host CPU IDs")
        cores = tuple(map(int, args.nvme_io_cores.split(",")))
        if len(cores) != args.nvme_io_threads or max(cores) > 1023:
            p.error("--nvme-io-cores must specify one CPU ID between 0 and 1023 per IOThread")
    if args.wfi_poll_us is not None and not 0 <= args.wfi_poll_us <= 100:
        p.error("--wfi-poll-us must be between 0 and 100")
    if not 0 < args.bench_seconds <= 300:
        p.error("--bench-seconds must be between 0 and 300")
    main(args.serial, args.iothread, args.trace, args.disk, args.label, args.nvme_opts, args.format,
         args.cool_to, args.its, args.stats, args.henge_cost, args.engine, args.lpi_byte_scan,
         args.shell_workdir, args.disk_cache, args.poll_max_ns, args.diskbench_exe,
         args.bench_seconds, args.latency_trace, args.read_nowait, args.trace_event,
         args.block_stats, args.host_metrics, args.vcpu_pin, args.wfi_poll_us, args.vcpus,
         args.nvme_io_core, args.nvme_io_queues, args.nvme_io_threads, cores,
         args.nvme_queue_thread)
