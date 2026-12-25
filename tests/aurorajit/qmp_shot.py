"""Capture the display of a running app-owned VM through its QMP socket."""
import json
import subprocess
import sys

from check_winpe import png

package = sys.argv[1]
socket = sys.argv[2]
output = sys.argv[3]
remote = f"/data/user/0/{package}/files/win11/now.ppm"
commands = [
    {"execute": "qmp_capabilities"},
    {"execute": "screendump", "arguments": {"filename": remote}},
]
raw = subprocess.check_output(
    ["adb", "shell", "-T",
     "run-as " + package + " sh -c 'cd files && nc -w 5 -q 1 -U " + socket + "'"],
    input=b"".join(json.dumps(c).encode() + b"\n" for c in commands),
    timeout=25)
print(raw.decode(errors="replace")[:400])
frame = subprocess.check_output(
    ["adb", "exec-out", "run-as", package, "cat", remote], timeout=20)
with open(output, "wb") as stream:
    stream.write(png(frame))
print(output, len(frame), frame[:16])
