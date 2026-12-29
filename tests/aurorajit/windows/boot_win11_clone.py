"""Boot a fresh overlay of a copied Win11 diagnostic image and capture evidence."""

import argparse
import json
from pathlib import Path, PurePosixPath
import queue
import shlex
import subprocess
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check_winpe import png
from windows_bench import cpu_temp


def run(serial, root, engine, base, label, seconds, iothread, read_nowait, cpu):
    root = PurePosixPath(root)
    base = PurePosixPath(base)
    if (root.parent != PurePosixPath("/data/local/tmp") or
            not root.name.startswith("aurora-") or base.parent != root / "windows-clone"):
        raise ValueError("Expected a standalone scratch workspace and its cloned backing image")
    if not label or not all(c.isascii() and (c.isalnum() or c == "-") for c in label):
        raise ValueError("Invalid boot label")

    adb = ["adb", "-s", serial]
    out = Path(__file__).resolve().parents[3] / "build/windows" / label
    out.mkdir()
    remote = root / label

    def shell(cmd):
        return subprocess.check_output([*adb, "shell", "-T", cmd], text=True, timeout=35).strip()

    apk = shell("pm path com.pxkf.qodroid.aurorajit").splitlines()[0].removeprefix("package:")
    img = apk.rsplit("/", 1)[0] + "/lib/arm64/libqemu-img.so"
    disk = remote / "windows.qcow2"
    uefi = remote / "vars.fd"
    shell(" && ".join(shlex.join(args) for args in [
        ["mkdir", str(remote)],
        ["cp", str(root / "files/AAVMF_VARS.fd"), str(uefi)],
        ["truncate", "-s", "67108864", str(uefi)],
        [img, "create", "-f", "qcow2", "-F", "qcow2", "-b", str(base),
         "-o", "extended_l2=on", str(disk)],
    ]))
    cool_deadline = time.monotonic() + 300
    while (temp := cpu_temp(serial)) is not None and temp > 40:
        if time.monotonic() >= cool_deadline:
            raise RuntimeError(f"Device remained above 40 C at {temp} C")
        time.sleep(15)
    print(f"boot start temperature {temp}", flush=True)

    args = [engine, "-no-user-config", "-nodefaults", "-M",
            "virt,gic-version=3,its=on,virtualization=off,acpi=on", "-accel", "henge,jit-mb=512",
            "-cpu", cpu, "-smp", "4", "-m", "4096", "-L", str(root / "files"),
            "-drive", f"if=pflash,unit=0,format=raw,readonly=on,file={root}/cache/AAVMF_CODE.fd.pad67108864",
            "-drive", f"if=pflash,unit=1,format=raw,file={uefi}", "-device", "ramfb",
            "-display", "none", "-nic", "none", "-serial", "none",
            "-device", "qemu-xhci,id=usb", "-device", "usb-kbd,bus=usb.0",
            "-device", "usb-tablet,bus=usb.0",
            "-drive", f"if=none,id=win,format=qcow2,file={disk},cache=writeback,aio=threads",
            "-qmp", "stdio"]
    nvme = "nvme,drive=win,serial=qodroid_nvme,bootindex=1"
    if iothread:
        args += ["-object", "iothread,id=winio,poll-max-ns=0"]
        nvme += ",iothread=winio"
    args += ["-device", nvme]
    env = "HV_JIT_SPLIT=1" + (" AURORA_FILE_READ_NOWAIT=1" if read_nowait else "")
    cmd = f"{env} timeout -k 2 {seconds + 30} {shlex.join(args)} 2>{shlex.quote(str(remote / 'qemu.err'))}"
    proc = subprocess.Popen([*adb, "shell", "-T", cmd], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace")
    messages = queue.Queue()

    def reader():
        for line in proc.stdout:
            messages.put(line)
        messages.put(None)

    threading.Thread(target=reader, daemon=True).start()

    def qmp(op, **params):
        proc.stdin.write(json.dumps({"execute": op, "arguments": params}) + "\n")
        proc.stdin.flush()
        while True:
            line = messages.get(timeout=15)
            if line is None:
                raise RuntimeError("Win11 diagnostic QMP closed")
            try:
                reply = json.loads(line)
            except ValueError:
                continue
            if "error" in reply:
                raise RuntimeError(reply["error"])
            if "return" in reply:
                return reply["return"]

    started = time.monotonic()
    try:
        qmp("qmp_capabilities")
        version = qmp("query-version")
        print(version, flush=True)
        frame = str(remote / "frame.ppm")

        def capture(path):
            qmp("screendump", filename=frame)
            raw = subprocess.check_output([*adb, "exec-out", "cat", frame], timeout=15)
            path.write_bytes(png(raw))

        explored = False
        while (elapsed := time.monotonic() - started) < seconds:
            capture(out / f"{elapsed:06.1f}.png")
            # An operator can create this marker after visually confirming
            # that the copy has reached its unlocked Windows desktop.
            if not explored and (out / "open-explorer").is_file():
                explored = True
                explorer = out / "explorer"
                explorer.mkdir()
                origin = time.monotonic()
                qmp("send-key", keys=[{"type": "qcode", "data": "meta_l"},
                                      {"type": "qcode", "data": "e"}], **{"hold-time": 60})
                while (since_key := time.monotonic() - origin) < 10:
                    capture(explorer / f"{since_key:06.2f}.png")
                    time.sleep(0.35)
            time.sleep(12)
        data = {"engine": version["package"], "cpu": cpu, "iothread": iothread,
                "read_nowait": read_nowait,
                "start_temp_c": temp, "blockstats": qmp("query-blockstats")}
        (out / "boot.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    finally:
        if proc.poll() is None:
            try:
                qmp("quit")
            except (OSError, RuntimeError):
                pass
            finally:
                proc.wait(timeout=30)
        (out / "qemu.err").write_text(shell(shlex.join(["cat", str(remote / "qemu.err")])),
                                     encoding="utf-8")
    print(out, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("serial")
    p.add_argument("--workdir", required=True)
    p.add_argument("--engine", required=True)
    p.add_argument("--base", required=True)
    p.add_argument("--label", required=True)
    p.add_argument("--seconds", type=int, default=240)
    p.add_argument("--cpu", default="qcom-oryon")
    p.add_argument("--iothread", action="store_true")
    p.add_argument("--read-nowait", action="store_true")
    args = p.parse_args()
    run(args.serial, args.workdir, args.engine, args.base, args.label,
        args.seconds, args.iothread, args.read_nowait, args.cpu)
