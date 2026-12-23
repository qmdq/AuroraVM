"""Stage a new file in the private lab app. Never replace a guest disk."""
import argparse
import hashlib
from pathlib import Path
import re
import secrets
import shlex
import subprocess

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("serial")
p.add_argument("source", type=Path)
p.add_argument("--readonly", action="store_true")
args = p.parse_args()
adb = ["adb", "-s", args.serial]
pkg = "com.pxkf.qodroid.aurorajit"
name = args.source.name
if not re.fullmatch(r"[a-zA-Z0-9_-]+\.(qcow2|img)", name):
    p.error("Expected a QCOW2 or raw image with a simple filename")

def shell(cmd):
    return subprocess.check_output([*adb, "shell", "-T", cmd], text=True).strip()

def private(cmd):
    return f"run-as {pkg} sh -c " + shlex.quote("mkdir -p files/win11 && cd files/win11 && " + cmd)

shell(private("test ! -e " + name))
free = int(shell("df -k /data").splitlines()[-1].split()[3]) * 1024
if free < 2 * args.source.stat().st_size + (5 << 30):
    raise SystemExit("Insufficient space for staging and a 5 GiB reserve")
h = hashlib.sha256()
with args.source.open("rb") as f:
    for block in iter(lambda: f.read(4 << 20), b""):
        h.update(block)
print(name, h.hexdigest(), flush=True)
temp = "avm-stage-" + secrets.token_hex(10)
remote = "/data/local/tmp/" + temp
shell("mkdir -m 700 " + remote)
try:
    subprocess.run([*adb, "push", "-Z", args.source, remote + "/disk"], check=True)
    shell("cat " + remote + "/disk | " + private("umask 077 && cat > " + temp))
    if shell(private("sha256sum " + temp)).split()[0] != h.hexdigest():
        raise RuntimeError("Phone copy failed verification")
    mode = "400" if args.readonly else "600"
    shell(private(f"chmod {mode} {temp} && mv -n {temp} {name} && test ! -e {temp}"))
    print("Verified", shell(private("ls -l " + name)), flush=True)
finally:
    shell(private("rm -f " + temp))
    shell("rm -f " + remote + "/disk && rmdir " + remote)
