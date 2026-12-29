"""Measure F2FS write accounting for first writes and overwrites of scratch images."""

import argparse
import json
from pathlib import PurePosixPath
import queue
import shlex
import subprocess
import threading


BLOCK = 4096
STRIDE = 128 * 1024
OFFSETS = [i * STRIDE + BLOCK for i in range(128)]
MARKER = 1073741824


def measure(serial, engine, workdir, image):
    root = PurePosixPath(workdir)
    if root.parent != PurePosixPath("/data/local/tmp") or not root.name.startswith("aurora-"):
        raise ValueError("Expected a disposable /data/local/tmp/aurora-* workspace")
    name = PurePosixPath(image)
    if name.name != image or name.suffix not in (".qcow2", ".raw"):
        raise ValueError("Pass a scratch image basename from prepare_qd1_images.py")
    disk = root / "files/win11" / name
    fmt = name.suffix[1:]
    adb = ["adb", "-s", serial, "shell", "-T"]
    command = [engine, "-M", "virt,gic-version=3", "-accel", "henge", "-cpu", "cortex-a53",
               "-m", "128", "-S", "-no-user-config", "-nodefaults", "-display", "none",
               "-qmp", "stdio", "-drive", f"if=none,id=scratch,file={disk},format={fmt},cache=writeback"]
    process = subprocess.Popen(adb + ["timeout -k 2 60 " + shlex.join(command)],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                               errors="replace")
    messages = queue.Queue()

    def read_qmp():
        for line in process.stdout:
            messages.put(line)
        messages.put(None)

    threading.Thread(target=read_qmp, daemon=True).start()

    def call(operation, arguments=None):
        message = {"execute": operation}
        if arguments is not None:
            message["arguments"] = arguments
        process.stdin.write(json.dumps(message) + "\n")
        process.stdin.flush()
        while True:
            line = messages.get(timeout=15)
            if line is None:
                raise RuntimeError("QEMU monitor closed")
            try:
                reply = json.loads(line)
            except ValueError:
                if any(word in line.lower() for word in (" failed", "error", "invalid")):
                    raise RuntimeError(line.strip())
                continue
            if "error" in reply:
                raise RuntimeError(reply["error"])
            if "return" in reply:
                return reply["return"]

    def qemu_io(cmd):
        result = call("human-monitor-command", {"command-line": f'qemu-io scratch "{cmd}"'})
        if result and any(word in result.lower() for word in ("failed", "error", "invalid")):
            raise RuntimeError(result.strip())

    try:
        call("qmp_capabilities")
        tid = int(call("query-cpus-fast")[0]["thread-id"])
        status = subprocess.check_output(adb + [f"cat /proc/{tid}/status"], text=True, timeout=10)
        pid = int(next(s.split()[1] for s in status.splitlines() if s.startswith("Tgid:")))

        def io_counters():
            data = subprocess.check_output(adb + [f"cat /proc/{pid}/io"], text=True, timeout=10)
            values = dict(line.split(": ", 1) for line in data.splitlines())
            return {key: int(values[key]) for key in ("write_bytes", "cancelled_write_bytes", "read_bytes")}

        # qemu-io prints verification failures to its console. call() checks
        # the command output before accepting its QMP reply.
        qemu_io(f"read -P 0x73 {MARKER} {BLOCK}")
        base_byte = 0x25 if "-overlay" in image else 0
        qemu_io(f"read -P {base_byte} {2 * BLOCK} {BLOCK}")
        measurements = {}
        for phase, pattern in (("first", 0x5a), ("overwrite", 0xa9)):
            before = io_counters()
            for off in OFFSETS:
                qemu_io(f"write -q -P {pattern} {off} {BLOCK}")
            qemu_io("flush")
            after = io_counters()
            measurements[phase] = {key: after[key] - before[key] for key in before}
            qemu_io(f"read -P {pattern} {OFFSETS[-1]} {BLOCK}")
            qemu_io(f"read -P {base_byte} {OFFSETS[-1] + BLOCK} {BLOCK}")
        call("quit")
        if process.wait(timeout=10):
            raise RuntimeError("QEMU scratch engine exited with an error")
    finally:
        if process.poll() is None:
            try:
                call("quit")
            finally:
                process.wait(timeout=15)

    logical_bytes = len(OFFSETS) * BLOCK
    return {"image": image, "logical_bytes_per_phase": logical_bytes,
            "linux_io_accounting": measurements,
            "write_accounting_ratio": {k: round(v["write_bytes"] / logical_bytes, 3)
                                       for k, v in measurements.items()}}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("serial")
    p.add_argument("--engine", required=True)
    p.add_argument("--workdir", required=True)
    p.add_argument("image", nargs="+")
    args = p.parse_args()
    for image in args.image:
        print(json.dumps(measure(args.serial, args.engine, args.workdir, image)), flush=True)
