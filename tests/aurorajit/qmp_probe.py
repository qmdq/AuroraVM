"""Read-only QMP probe for a running VM owned by a debuggable app."""
import json
import subprocess
import sys
import time

package = sys.argv[1] if len(sys.argv) > 1 else "com.pxkf.qodroid"
commands = [
    {"execute": "qmp_capabilities"},
    {"execute": "query-status"},
    {"execute": "query-blockstats"},
]
proc = subprocess.Popen(
    ["adb", "shell", "-T",
     "run-as " + package + " sh -c 'cd files && nc -w 5 -U qmp.sock'"],
    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
for command in commands:
    proc.stdin.write((json.dumps(command) + "\n").encode())
    proc.stdin.flush()
    time.sleep(0.3)
time.sleep(1.5)
proc.kill()
print(proc.stdout.read().decode(errors="replace"))
