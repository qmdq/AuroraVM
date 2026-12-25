"""Print per-device QEMU block statistics for an app-owned VM."""
import json
import subprocess
import sys
import time

package, socket = sys.argv[1], sys.argv[2]
proc = subprocess.Popen(
    ["adb", "shell", "-T",
     "run-as " + package + " sh -c 'cd files && nc -w 8 -q 2 -U " + socket + "'"],
    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
for command in ({"execute": "qmp_capabilities"}, {"execute": "query-blockstats"}):
    proc.stdin.write((json.dumps(command) + "\n").encode())
    proc.stdin.flush()
    time.sleep(0.5)
time.sleep(5)
proc.kill()
raw = proc.stdout.read().decode(errors="replace")
for line in raw.splitlines():
    line = line.strip()
    if not line.startswith("{"):
        continue
    try:
        reply = json.loads(line)
    except ValueError:
        continue
    if not isinstance(reply.get("return"), list):
        continue
    for device in reply["return"]:
        stats = device.get("stats", {})
        print(device.get("device"), "rd", stats.get("rd_bytes"),
              "wr", stats.get("wr_bytes"), "idle_ns", stats.get("idle_time_ns"))
