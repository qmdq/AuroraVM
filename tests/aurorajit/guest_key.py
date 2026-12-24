"""Send QMP key chords and capture the guest screen."""
import argparse
import json
from pathlib import Path
import shlex
import subprocess
import time

ROOT = Path(__file__).resolve().parents[2]
PKG = "com.pxkf.qodroid.aurorajit"
FOLDER = "/data/user/0/" + PKG + "/files/win11"


def main(serial, chords, wait, shot, click, screen):
    adb = ["adb", "-s", serial]
    out = ROOT / "build" / "windows" / ("keys-" + time.strftime("%Y%m%d-%H%M%S"))
    out.mkdir(parents=True, exist_ok=True)

    def private(cmd):
        return "run-as " + PKG + " sh -c " + shlex.quote("cd " + FOLDER + " && " + cmd)

    def qmp(*ops):
        commands = [{"execute": "qmp_capabilities"}, *ops]
        data = "".join(json.dumps(c) + "\n" for c in commands).encode()
        result = subprocess.check_output(
            [*adb, "shell", "-T", private("nc -w 5 -q 1 -U monitor.sock")],
            input=data, timeout=30
        ).decode(errors="replace")
        return [json.loads(line) for line in result.splitlines() if line.startswith("{")]

    for chord in chords:
        keys = [{"type": "qcode", "data": x} for x in chord.split("+")]
        qmp({"execute": "send-key", "arguments": {"keys": keys, "hold-time": 60}})
        time.sleep(0.2)
    if click:
        x = int(click[0] * 32767 / screen[0])
        y = int(click[1] * 32767 / screen[1])
        qmp({"execute": "input-send-event", "arguments": {"events": [
            {"type": "abs", "data": {"axis": "x", "value": x}},
            {"type": "abs", "data": {"axis": "y", "value": y}},
        ]}})
        time.sleep(0.2)
        qmp({"execute": "input-send-event", "arguments": {"events": [
            {"type": "btn", "data": {"down": True, "button": "left"}},
        ]}})
        time.sleep(0.15)
        qmp({"execute": "input-send-event", "arguments": {"events": [
            {"type": "btn", "data": {"down": False, "button": "left"}},
        ]}})
    time.sleep(wait)
    if shot:
        qmp({"execute": "screendump", "arguments": {"filename": FOLDER + "/frame.ppm"}})
        raw = subprocess.check_output(
            [*adb, "exec-out", "run-as", PKG, "cat", FOLDER + "/frame.ppm"], timeout=20
        )
        (out / "screen.ppm").write_bytes(raw)
        print(out / "screen.ppm", flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("serial")
    p.add_argument("chords", nargs="*", help="qcodes, e.g. esc ret meta_l+r")
    p.add_argument("--wait", type=float, default=1.0)
    p.add_argument("--shot", action="store_true")
    p.add_argument("--click", nargs=2, type=int, metavar=("X", "Y"))
    p.add_argument("--screen", nargs=2, type=int, default=[1280, 720])
    a = p.parse_args()
    main(a.serial, a.chords, a.wait, a.shot, a.click, a.screen)
