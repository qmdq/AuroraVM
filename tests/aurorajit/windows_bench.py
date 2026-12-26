"""Boot WinPE with a second NVMe test disk and run the raw-disk benchmark.

Uses the existing WinPE USB image, a FAT16 image holding diskbench.exe and a
2 GiB QCOW2 test disk. The benchmark writes RESULT.JSON to the FAT image; this
script pulls the image, parses FAT16 and prints the JSON. The user's Windows
disk is never attached.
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
WORK = "/data/user/0/" + PKG + "/files/win11"
BENCHDIR = WORK + "/bench"
WINPE = WORK + "/AuroraVM-Win11-ARM64-PE.img"
FAT = BENCHDIR + "/avm-bench.img"
BENCH = WORK + "/bench.qcow2"
FOLDER = "/data/local/tmp/avm-winbench"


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
         cool_to=0.0, its="on", stats=False):
    adb = ["adb", "-s", serial]
    out = ROOT / "build" / "windows" / (label + "-" + time.strftime("%Y%m%d-%H%M%S"))
    out.mkdir(parents=True, exist_ok=True)
    def shell(cmd, timeout=60):
        return subprocess.check_output([*adb, "shell", "-T", cmd],
                                       timeout=timeout).decode(errors="replace").strip()

    # Back-to-back WinPE boots on a passively cooled phone throttle the second
    # run (measured: 84 s boot cool, 163 s hot, >220 s heat-soaked). Wait for the
    # big cores to cool below the threshold so runs are comparable.
    if cool_to > 0:
        deadline = time.monotonic() + 900
        while True:
            temp = cpu_temp(serial)
            print(f"cpu max temp {temp}", flush=True)
            if temp is None or temp <= cool_to or time.monotonic() > deadline:
                break
            time.sleep(20)
    print("cpu max temp at start", cpu_temp(serial), flush=True)

    apk = shell("pm path " + PKG).splitlines()[0].removeprefix("package:")
    engine = apk.rsplit("/", 1)[0] + "/lib/arm64/libqemu-system-aarch64.so"
    shell("run-as " + PKG + " mkdir -p " + BENCHDIR)
    # Stale NVRAM boot options accumulate across runs and leave the firmware stuck
    # before its console comes up (measured: run 1 and 2 boot, every later run
    # black at 800x600). Start every run from the pristine variable store, as
    # windows_boot.py and the app's ISO boot do.
    shell("run-as " + PKG + " sh -c 'cd cache && cp ../files/AAVMF_VARS.fd AAVMF_VARS.fd.pad67108864"
          " && truncate -s 67108864 AAVMF_VARS.fd.pad67108864'")
    fat_data = (ROOT / "out/bench.img").read_bytes()
    subprocess.run(
        [*adb, "shell", "-T",
         "run-as " + PKG + " sh -c 'base64 -d > " + BENCHDIR + "/avm-bench.img'"],
        input=base64.encodebytes(fat_data), check=True)
    print(shell("run-as " + PKG + " sha256sum " + BENCHDIR + "/avm-bench.img"), flush=True)
    # vvfat exposes the whole directory, so the guest runs the exe from here.
    exe_data = (ROOT / "out/diskbench.exe").read_bytes()
    subprocess.run(
        [*adb, "shell", "-T",
         "run-as " + PKG + " sh -c 'base64 -d > " + BENCHDIR + "/diskbench.exe'"],
        input=base64.encodebytes(exe_data), check=True)
    print(shell("run-as " + PKG + " sha256sum " + BENCHDIR + "/diskbench.exe"), flush=True)
    nvme = "nvme,drive=benchdisk,serial=bench" + ("," + nvme_opts if nvme_opts else "")
    cmd = [engine, "-no-user-config", "-nodefaults", "-M",
           # The app's Henge path runs the virt machine with its=on (MSI-X
           # capable); its=off is the INTx control used by the earlier rounds.
           f"virt,gic-version=3,its={its},virtualization=off,acpi=on",
           "-accel", "henge" + (",stats=1" if stats else ""), "-cpu", "cortex-a53", "-smp", "2", "-m", "1024",
           "-L", ".",
           "-drive", "if=pflash,unit=0,format=raw,readonly=on,file=../cache/AAVMF_CODE.fd.pad67108864",
           "-drive", "if=pflash,unit=1,format=raw,file=../cache/AAVMF_VARS.fd.pad67108864",
           "-device", "ramfb", "-display", "none", "-nic", "none",
           "-device", "qemu-xhci,id=usb", "-device", "usb-kbd,bus=usb.0",
           "-drive", "if=none,id=boot,format=raw,readonly=on,file=win11/AuroraVM-Win11-ARM64-PE.img",
           "-device", "qemu-xhci,id=bootusb",
           "-device", "usb-storage,drive=boot,bus=bootusb.0,bootindex=1",
           "-drive", "if=none,id=benchmedia,format=vvfat,file=fat:win11/bench",
           "-device", "qemu-xhci,id=benchusb",
           "-device", "usb-storage,drive=benchmedia,bus=benchusb.0",
           "-drive", f"if=none,id=benchdisk,format={fmt},file=win11/{disk}",
           *(["-object", "iothread,id=iothread0"] if iothread else []),
           *(["-device", nvme + ",iothread=iothread0"] if iothread
             else ["-device", nvme]),
           "-qmp", "stdio", "-serial", "file:win11/bench/serial.log"]
    if trace:
        cmd += ["--trace", "enable=pci_nvme*"]
    print(f"its={its} stats={stats} trace={trace}", flush=True)
    start = time.monotonic()
    remote = "run-as " + PKG + " sh -c " + shlex.quote(
        "cd files && HV_JIT_SPLIT=1 timeout -k 3 600 " + shlex.join(cmd) +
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

    matched = False
    try:
        qmp_stdio("qmp_capabilities")
        print(qmp_stdio("query-version"), flush=True)
        next_shot = 3
        while time.monotonic() - start < 220:
            elapsed = time.monotonic() - start
            if elapsed >= next_shot:
                qmp_stdio("screendump", filename="win11/bench/frame.ppm")
                raw = subprocess.check_output(
                    [*adb, "exec-out", "run-as", PKG, "cat", "files/win11/bench/frame.ppm"], timeout=15)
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

        # Run the benchmark from whichever drive holds the FAT image.
        type_text(qmp_stdio, "C:\\diskbench.exe")
        send_keys(qmp_stdio, [{"type": "qcode", "data": "ret"}])
        time.sleep(240)
        qmp_stdio("screendump", filename="win11/bench/frame.ppm")
        raw = subprocess.check_output([*adb, "exec-out", "run-as", PKG, "cat", "files/win11/bench/frame.ppm"], timeout=15)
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
    shell(f"run-as {PKG} {imgtool} dd -f {fmt} if=files/win11/{disk} "
          f"of=files/win11/bench/result.bin bs=512 count=1")
    result_raw = subprocess.check_output(
        [*adb, "exec-out", "run-as", PKG, "cat", "files/win11/bench/result.bin"], timeout=30)
    result = result_raw.decode(errors="replace")
    result = result[:result.rfind("}") + 1] if "}" in result else result
    print(result.encode("ascii", "replace").decode("ascii"), flush=True)
    (out / "result.json").write_text(result or "", encoding="utf-8")
    if trace or stats:
        # Keep the engine / trace log with the results: the latency split and
        # the MSI-X vs INTx count come out of it.
        log = subprocess.run(
            [*adb, "exec-out", "run-as", PKG, "cat", "files/win11/bench/qemu.err"],
            capture_output=True, timeout=120).stdout.decode(errors="replace")
        (out / "qemu.err").write_text(log, encoding="utf-8")
        msix = len(re.findall(r"pci_nvme_irq_msix", log))
        pin = len(re.findall(r"pci_nvme_irq_pin", log))
        print(f"NVMe interrupts in the trace: MSI-X {msix}, INTx {pin}", flush=True)
        if trace and "pci_nvme_io_latency" in log:
            summarize_nvme_trace(log.splitlines())
    print(out, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("serial")
    p.add_argument("--iothread", action="store_true",
                   help="attach the benchmark NVMe disk to a dedicated iothread")
    p.add_argument("--trace", action="store_true",
                   help="enable pci_nvme* QEMU trace events in qemu.err")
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
    args = p.parse_args()
    main(args.serial, args.iothread, args.trace, args.disk, args.label, args.nvme_opts, args.format,
         args.cool_to, args.its, args.stats)
