"""Launch the installed AuroraJIT APK, capture its private QMP display, or prepare the ESP."""
import argparse
import hashlib
import json
from pathlib import Path
import shlex
import subprocess
import time
from build import ROOT
from check_winpe import HEADER, png

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("serial")
p.add_argument("action", choices=["provision", "configure", "start", "watch", "shot", "enter", "status"])
p.add_argument("--interval", type=int, default=15)
p.add_argument("--seconds", type=int, default=1800)
a = p.parse_args()
if min(a.seconds, a.interval) <= 0:
    p.error("Time values must be positive")
pkg = "com.pxkf.qodroid.aurorajit"
adb = ["adb", "-s", a.serial]
folder = "/data/user/0/" + pkg + "/files/win11"
disk = "Win11-ARM64.qcow2"
monitor = folder + "/monitor.sock"
out = ROOT / "build/windows" / time.strftime("desktop-%Y%m%d-%H%M%S")

def shell(cmd, data=None, timeout=30):
    return subprocess.check_output([*adb, "shell", "-T", cmd], input=data,
                                   timeout=timeout).decode(errors="replace").strip()

def private(cmd):
    return "run-as " + pkg + " sh -c " + shlex.quote("cd " + folder + " && " + cmd)

def qmp(*ops):
    commands = [{"execute": "qmp_capabilities"}, *ops]
    data = "".join(json.dumps(cmd)+"\n" for cmd in commands).encode()
    result = shell(private("nc -w 5 -q 1 -U " + monitor), data)
    replies = [json.loads(line) for line in result.splitlines() if line.startswith("{")]
    answers = [msg["return"] for msg in replies if "return" in msg]
    if len(answers) != len(commands):
        raise RuntimeError(result[-800:])
    return answers[1:]

def capture():
    state, stats, _ = qmp({"execute": "query-status"}, {"execute": "query-blockstats"},
        {"execute": "screendump", "arguments": {"filename": folder + "/frame.ppm"}})
    raw = subprocess.check_output([*adb, "exec-out", "run-as", pkg, "cat", folder + "/frame.ppm"], timeout=20)
    if not raw.startswith(HEADER) or len(raw) != len(HEADER) + 1280*720*3:
        raise ValueError(f"Unexpected capture {raw[:30]!r}, size {len(raw)}")
    info = {"status": state["status"], "sha256": hashlib.sha256(raw).hexdigest(),
            "drives": {x["device"]: [x["stats"]["rd_bytes"], x["stats"]["wr_bytes"]] for x in stats}}
    return raw, info

def watch(start):
    out.mkdir(parents=True, exist_ok=True)
    print(out, flush=True)
    last = None
    while time.monotonic()-start < a.seconds:
        now = time.monotonic()
        try:
            raw, info = capture()
        except (RuntimeError, subprocess.SubprocessError) as e:
            if a.action == "shot" or (last is None and now-start > 45):
                raise
            print(str(e)[:200], flush=True)
            if last is not None and not shell(private("test -S monitor.sock && echo ok || echo ''")):
                break
        else:
            info["seconds"] = round(now-start, 2)
            if last != info["sha256"]:
                path = out / f"{now-start:07.1f}.png"
                path.write_bytes(png(raw))
                last = info["sha256"]
                info["file"] = path.name
            with (out/"samples.jsonl").open("a", encoding="utf8") as f:
                print(json.dumps(info), file=f)
            print(info, flush=True)
            if a.action == "shot":
                return
        time.sleep(max(.25, a.interval-(time.monotonic()-now)))

def provision():
    apk = shell("pm path "+pkg).splitlines()[0].removeprefix("package:")
    exe = apk.rsplit("/", 1)[0]+"/lib/arm64/libqemu-system-aarch64.so"
    print(shell(private("sha256sum " + shlex.quote(exe))), flush=True)
    # Only the newly created overlay and the one-time read-only provisioning
    # medium. No Android shared storage, guest network or other guest disks.
    cmd = [exe, "-no-user-config", "-nodefaults", "-M",
           "virt,gic-version=3,its=off,virtualization=off,acpi=on", "-accel", "henge",
           "-cpu", "cortex-a53", "-smp", "2", "-m", "2048", "-L", "..",
           "-drive", "if=pflash,unit=0,format=raw,readonly=on,file=code.fd",
           "-drive", "if=pflash,unit=1,format=raw,file=vars.fd",
           "-device", "ramfb", "-display", "none", "-nic", "none",
           "-device", "qemu-xhci,id=usb", "-device", "usb-kbd,bus=usb.0",
           "-drive", "if=none,id=pe,format=raw,readonly=on,file=AVM-BCD.img",
           "-device", "usb-storage,drive=pe,bus=usb.0,bootindex=1",
           "-drive", "if=none,id=desktop,format=qcow2,file="+disk,
           "-device", "nvme,drive=desktop,serial=qodroid_nvme,bootindex=2",
           "-qmp", "unix:"+monitor+",server=on,wait=off"]
    out.mkdir(parents=True)
    print(out, flush=True)
    setup = ("test -f Win11-Pro-ARM64-base.qcow2 && test -f AVM-BCD.img && "
             "test -f "+disk+" && test ! -S monitor.sock && "
             "cp ../AAVMF_CODE.fd code.fd && cp ../AAVMF_VARS.fd vars.fd && "
             "truncate -s 67108864 code.fd vars.fd && HV_JIT_SPLIT=1 exec "+shlex.join(cmd))
    with (out/"provision.log").open("wb") as log:
        subprocess.run([*adb,"shell","-T",private(setup)], stdout=log, stderr=subprocess.STDOUT,
                       stdin=subprocess.DEVNULL, check=True)

if a.action == "provision":
    provision()
elif a.action == "configure":
    result = shell(f"content call --uri content://{pkg}.control --method lab-desktop")
    print(result)
    if "ok offline ARM64 desktop" not in result:
        raise SystemExit(1)
elif a.action == "enter":
    # Used only after inspecting AURORA_BCDBOOT_OK and its pause prompt.
    print(qmp({"execute": "send-key", "arguments": {"keys": [{"type":"qcode","data":"ret"}]}}))
elif a.action == "status":
    print(qmp({"execute": "query-status"}, {"execute": "query-blockstats"}))
else:
    start = time.monotonic()
    if a.action == "start":
        print(shell(f"am start -W -a com.pxkf.qodroid.action.START_VM -n {pkg}/com.pxkf.qodroid.MainActivity"))
    watch(start)
