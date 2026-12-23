"""Copy a shut-down lab system disk's changes next to the matching immutable base."""
import argparse
import hashlib
from pathlib import Path
import subprocess

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("serial")
p.add_argument("output", type=Path)
p.add_argument("--staged-sha256", help="Use the receipt from stage-disk.py for this read-only base")
args = p.parse_args()
adb = ["adb", "-s", args.serial]
uid = ["run-as", "com.pxkf.qodroid.aurorajit"]
disk = "files/win11/Win11-ARM64.qcow2"
base = "Win11-Pro-ARM64-base.qcow2"

def command(*cmd):
    return subprocess.check_output([*adb, "shell", *uid, *cmd], text=True, timeout=300).strip()

def digest(file):
    h = hashlib.sha256()
    with file.open("rb") as f:
        for block in iter(lambda: f.read(4 << 20), b""):
            h.update(block)
    return h.hexdigest()

def stopped():
    command("test", "!", "-S", "files/win11/monitor.sock")
    owner = command("id", "-u")
    for row in command("ps", "-A", "-o", "UID,NAME").splitlines():
        if row.split() == [owner, "libqemu-system-aarch64.so"]:
            raise SystemExit("Shut down the lab guest before export")

if args.output.exists() or args.output.suffix != ".qcow2":
    p.error("Use a new .qcow2 filename")
stopped()
command("test", "!", "-w", "files/win11/"+base)
remote_hash = args.staged_sha256 or command("sha256sum", "files/win11/"+base).split()[0]
if digest(args.output.parent/base) != remote_hash:
    raise SystemExit("Different backing file on phone")
stopped()
expected = command("sha256sum", disk).split()[0]
with args.output.open("xb") as f:
    subprocess.run([*adb, "exec-out", *uid, "cat", disk], stdout=f, check=True)
stopped()
if digest(args.output) != expected or command("sha256sum", disk).split()[0] != expected:
    raise SystemExit("Overlay is inconsistent. Do not use this export.")
print(args.output, expected)
