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
import shlex
import struct
import subprocess
import threading
import time

from build import ROOT
from check_winpe import ready, png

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


def main(serial, iothread, trace):
    adb = ["adb", "-s", serial]
    out = ROOT / "build" / "windows" / ("bench-" + time.strftime("%Y%m%d-%H%M%S"))
    out.mkdir(parents=True, exist_ok=True)
    def shell(cmd, timeout=60):
        return subprocess.check_output([*adb, "shell", "-T", cmd],
                                       timeout=timeout).decode(errors="replace").strip()

    apk = shell("pm path " + PKG).splitlines()[0].removeprefix("package:")
    engine = apk.rsplit("/", 1)[0] + "/lib/arm64/libqemu-system-aarch64.so"
    shell("run-as " + PKG + " mkdir -p " + BENCHDIR)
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
    nvme = "nvme,drive=benchdisk,serial=bench"
    cmd = [engine, "-no-user-config", "-nodefaults", "-M",
           "virt,gic-version=3,its=off,virtualization=off,acpi=on",
           "-accel", "henge", "-cpu", "cortex-a53", "-smp", "2", "-m", "1024",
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
           "-drive", "if=none,id=benchdisk,format=qcow2,file=win11/bench.qcow2",
           *(["-object", "iothread,id=iothread0"] if iothread else []),
           *(["-device", nvme + ",iothread=iothread0"] if iothread
             else ["-device", nvme]),
           "-qmp", "stdio", "-serial", "file:win11/bench/serial.log"]
    if trace:
        cmd += ["--trace", "enable=pci_nvme*"]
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
    shell(f"run-as {PKG} {imgtool} dd -f qcow2 if=files/win11/bench.qcow2 "
          f"of=files/win11/bench/result.bin bs=512 count=1")
    result_raw = subprocess.check_output(
        [*adb, "exec-out", "run-as", PKG, "cat", "files/win11/bench/result.bin"], timeout=30)
    result = result_raw.decode(errors="replace")
    result = result[:result.rfind("}") + 1] if "}" in result else result
    print(result.encode("ascii", "replace").decode("ascii"), flush=True)
    (out / "result.json").write_text(result or "", encoding="utf-8")
    print(out, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("serial")
    p.add_argument("--iothread", action="store_true",
                   help="attach the benchmark NVMe disk to a dedicated iothread")
    p.add_argument("--trace", action="store_true",
                   help="enable pci_nvme* QEMU trace events in qemu.err")
    args = p.parse_args()
    main(args.serial, args.iothread, args.trace)
