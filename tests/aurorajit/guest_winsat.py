"""Open a Windows command prompt through QMP and run winsat disk.

Uses only QMP send-key and screendump, so it works while the app is in the
background. Saves the resulting screens for manual reading; no guest files
are modified.
"""
import argparse
import json
from pathlib import Path
import shlex
import subprocess
import time

ROOT = Path(__file__).resolve().parents[2]
PKG = "com.pxkf.qodroid.aurorajit"
FOLDER = "/data/user/0/" + PKG + "/files/win11"


def main(serial, command, wait):
    adb = ["adb", "-s", serial]
    out = ROOT / "build" / "windows" / ("winsat-" + time.strftime("%Y%m%d-%H%M%S"))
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

    def key(data, chord=None):
        keys = [{"type": "qcode", "data": x} for x in (chord or [data])]
        qmp({"execute": "send-key", "arguments": {"keys": keys, "hold-time": 40}})
        time.sleep(0.03)

    def type_text(text):
        for ch in text:
            if ch == " ":
                key("space")
            elif ch == "-":
                key("minus")
            elif ch == ".":
                key("dot")
            elif ch == "/":
                key("slash")
            elif ch.isupper():
                key(ch.lower(), ["shift", ch.lower()])
            else:
                key(ch)

    def shot(name):
        qmp({"execute": "screendump", "arguments": {"filename": FOLDER + "/frame.ppm"}})
        raw = subprocess.check_output(
            [*adb, "exec-out", "run-as", PKG, "cat", FOLDER + "/frame.ppm"], timeout=20
        )
        (out / name).write_bytes(raw)
        return len(raw)

    # Win+R, cmd, then the command.
    key("r", ["meta_l", "r"])
    time.sleep(1.0)
    type_text("cmd")
    key("ret")
    time.sleep(2.0)
    shot("01-cmd.ppm")
    type_text(command)
    key("ret")
    time.sleep(3.0)
    shot("02-start.ppm")
    for i in range(1, max(1, wait // 15)):
        time.sleep(15)
        shot(f"{i+2:02d}-wait.ppm")
    print(out, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("serial")
    p.add_argument("--command", default="winsat disk -drive c")
    p.add_argument("--wait", type=int, default=180)
    a = p.parse_args()
    main(a.serial, a.command, a.wait)
