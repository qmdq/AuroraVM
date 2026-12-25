"""Small QMP helper for an app-owned VM: reset, type, or capture the display.

Usage:
  python qmp_vm.py reset PACKAGE SOCKET
  python qmp_vm.py type PACKAGE SOCKET TEXT
  python qmp_vm.py shot PACKAGE SOCKET OUTPUT.png
"""
import json
import subprocess
import sys
import time

from check_winpe import png


def session(package, socket):
    return subprocess.Popen(
        ["adb", "shell", "-T",
         "run-as " + package + " sh -c 'cd files && nc -w 5 -q 1 -U " + socket + "'"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def send(proc, command, arguments=None):
    if arguments is not None:
        command = {"execute": command, "arguments": arguments}
    else:
        command = {"execute": command}
    proc.stdin.write((json.dumps(command) + "\n").encode())
    proc.stdin.flush()


def key(proc, code, chord=None):
    keys = [{"type": "qcode", "data": item} for item in (chord or [code])]
    send(proc, "send-key", {"keys": keys, "hold-time": 50})
    time.sleep(0.06)


def main():
    action, package, socket = sys.argv[1], sys.argv[2], sys.argv[3]
    proc = session(package, socket)
    send(proc, "qmp_capabilities")
    time.sleep(0.2)
    if action == "reset":
        send(proc, "system_reset")
        time.sleep(1)
    elif action == "type":
        for char in sys.argv[4]:
            if char == ":":
                key(proc, "semicolon", ["shift", "semicolon"])
            elif char == "\\":
                key(proc, "backslash")
            elif char == ".":
                key(proc, "dot")
            elif char == " ":
                key(proc, "spc")
            elif char.isdigit():
                key(proc, char)
            else:
                key(proc, char.lower())
        key(proc, "ret")
        time.sleep(1)
    elif action == "key":
        chord = sys.argv[4].split("+")
        key(proc, chord[-1], chord[:-1] or None)
        time.sleep(0.5)
        proc.kill()
        return
    elif action == "click":
        x, y = int(sys.argv[4]), int(sys.argv[5])
        move = [
            {"type": "abs", "data": {"axis": "x", "value": x * 32767 // 1280}},
            {"type": "abs", "data": {"axis": "y", "value": y * 32767 // 720}},
        ]
        send(proc, "input-send-event",
             {"events": move + [{"type": "btn", "data": {"down": True, "button": "left"}}]})
        time.sleep(0.15)
        send(proc, "input-send-event",
             {"events": [{"type": "btn", "data": {"down": False, "button": "left"}}]})
        time.sleep(0.8)
        proc.kill()
        return
    elif action == "keyevent":
        chord = sys.argv[4].split("+")
        events = [{"type": "key", "data": {"down": True,
                                          "key": {"type": "qcode", "data": code}}}
                  for code in chord]
        events += [{"type": "key", "data": {"down": False,
                                           "key": {"type": "qcode", "data": code}}}
                   for code in reversed(chord)]
        send(proc, "input-send-event", {"events": events})
        time.sleep(1)
        proc.kill()
        return
    elif action == "typeevent":
        for char in sys.argv[4]:
            if char == " ":
                code, chord = "spc", []
            elif char == "\\":
                code, chord = "backslash", []
            elif char == "/":
                code, chord = "slash", []
            elif char == ":":
                code, chord = "semicolon", ["shift"]
            elif char == '"':
                code, chord = "apostrophe", ["shift"]
            elif char == "=":
                code, chord = "equal", []
            elif char == "_":
                code, chord = "minus", ["shift"]
            elif char.isdigit():
                code, chord = char, []
            elif char.isupper():
                code, chord = char.lower(), ["shift"]
            else:
                code, chord = char, []
            keys = chord + [code]
            events = [{"type": "key", "data": {"down": True,
                                              "key": {"type": "qcode", "data": c}}}
                      for c in keys]
            events += [{"type": "key", "data": {"down": False,
                                               "key": {"type": "qcode", "data": c}}}
                       for c in reversed(keys)]
            send(proc, "input-send-event", {"events": events})
            time.sleep(0.05)
        enter = [{"type": "key", "data": {"down": True, "key": {"type": "qcode", "data": "ret"}}},
                 {"type": "key", "data": {"down": False, "key": {"type": "qcode", "data": "ret"}}}]
        send(proc, "input-send-event", {"events": enter})
        time.sleep(1)
        proc.kill()
        return
    elif action == "shot":
        remote = f"/data/user/0/{package}/files/win11/now.ppm"
        send(proc, "screendump", {"filename": remote})
        time.sleep(2)
        proc.kill()
        frame = subprocess.check_output(
            ["adb", "exec-out", "run-as", package, "cat", remote], timeout=20)
        with open(sys.argv[4], "wb") as stream:
            stream.write(png(frame))
        print(sys.argv[4], len(frame), frame[:15])
        return
    elif action == "cmd":
        send(proc, "human-monitor-command", {"command-line": sys.argv[4]})
        time.sleep(2)
        proc.kill()
        print(proc.stdout.read().decode(errors="replace"))
        return
    elif action == "blockstats":
        send(proc, "query-blockstats")
        time.sleep(4)
        proc.kill()
        print(proc.stdout.read().decode(errors="replace"))
        return
    elif action == "stats":
        send(proc, "query-blockstats")
        time.sleep(4)
        proc.kill()
        for line in proc.stdout.read().decode(errors="replace").splitlines():
            if not line.startswith("{"):
                continue
            reply = json.loads(line)
            if not isinstance(reply.get("return"), list):
                continue
            for device in reply["return"]:
                stats = device.get("stats", {})
                print(device.get("device"), "rd", stats.get("rd_bytes"),
                      "wr", stats.get("wr_bytes"), "idle_ns", stats.get("idle_time_ns"))
        return
    time.sleep(0.5)
    proc.kill()


if __name__ == "__main__":
    main()
