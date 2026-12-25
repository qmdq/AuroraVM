"""Diagnose Windows ARM64 setup using a read-only source or a disposable overlay.

Stage setup-logs.img, the lab WinPE image and/or setup-{henge,tcg}.qcow2
with the matching read-only standalone base in the lab app's win11 directory.
This harness runs the engine installed in the lab APK, without launching its UI.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shlex
import subprocess
import time

from check_winpe import HEADER, png

PACKAGE = "com.pxkf.qodroid.aurorajit"
FOLDER = f"/data/user/0/{PACKAGE}/files/win11"
SOCKET = f"{FOLDER}/setup.sock"
KEY_CODES = dict(zip(" :./\\%&|_=-()+", (
    "spc", "shift+semicolon", "dot", "slash", "backslash", "shift+5",
    "shift+7", "shift+backslash", "shift+minus", "equal", "minus",
    "shift+9", "shift+0", "shift+equal",
)))
KEY_CODES.update({"$": "shift+4", '"': "shift+apostrophe", "~": "shift+grave"})


class Harness:
    def __init__(self, serial):
        self.adb = ["adb", "-s", serial]

    def shell(self, cmd):
        return subprocess.check_output([*self.adb, "shell", "-T", cmd],
                                       timeout=35).decode(errors="replace").strip()

    def private(self, cmd):
        return f"run-as {PACKAGE} sh -c " + shlex.quote(f"cd {FOLDER} && {cmd}")

    def qmp(self, command, arguments=None):
        data = [{"execute": "qmp_capabilities"}, {"execute": command}]
        if arguments:
            data[-1]["arguments"] = arguments
        raw = subprocess.check_output([*self.adb, "shell", "-T",
                                      self.private(f"nc -w 5 -q 1 -U {SOCKET}")],
                                      input=b"".join(json.dumps(x).encode() + b"\n" for x in data),
                                      timeout=25)
        replies = [json.loads(line) for line in raw.splitlines() if line.startswith(b"{")]
        results = [row["return"] for row in replies if "return" in row]
        if len(results) != 2:
            raise RuntimeError(raw.decode(errors="replace"))
        return results[1]

    def shot(self, output):
        remote = f"{FOLDER}/setup-frame.ppm"
        self.qmp("screendump", {"filename": remote})
        frame = subprocess.check_output([*self.adb, "exec-out", "run-as", PACKAGE, "cat", remote],
                                        timeout=20)
        if not frame.startswith(HEADER) or len(frame) != len(HEADER) + 1280 * 720 * 3:
            raise RuntimeError(f"Unexpected frame {frame[:22]!r} ({len(frame)} bytes)")
        with output.open("xb") as stream:
            stream.write(png(frame))
        print(hashlib.sha256(frame).hexdigest(), output)

    def snapshot(self, label):
        """Rotate the writable diagnostic disk and print the frozen layer."""
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", label):
            raise ValueError("Use a lowercase alphanumeric snapshot label")
        devices = self.qmp("query-block")
        drive = next(device["inserted"] for device in devices if device["device"] == "win")
        source = drive["image"]["filename"]
        name = Path(source).name
        if (source not in (name, f"{FOLDER}/{name}") or drive["ro"]
                or drive["drv"] != "qcow2" or drive["backing_file_depth"] < 1
                or not re.fullmatch(r"setup-(?:henge|tcg)(?:-[a-z0-9]+)*\.qcow2", name)):
            raise RuntimeError(f"Expected a writable diagnostic overlay, found {source}")
        target = f"{FOLDER}/setup-{label}.qcow2"
        self.shell(self.private(f"test ! -e {shlex.quote(target)} && test ! -L {shlex.quote(target)}"))
        self.qmp("blockdev-snapshot-sync", {
            "node-name": drive["node-name"],
            "snapshot-file": target,
            "snapshot-node-name": f"setup-{label}",
            "format": "qcow2",
        })
        devices = self.qmp("query-block")
        active = next(device["inserted"] for device in devices if device["device"] == "win")
        if active["image"]["filename"] != target or active["ro"]:
            raise RuntimeError(f"Snapshot did not become the active layer: {active['image']['filename']}")
        return f"{FOLDER}/{name}"

    def launch_iso(self, tpm=False):
        """Start Windows Setup from the user's ISO on the isolated test disk."""
        iso = "setup-iso.iso"
        disk = "setup-iso.raw"
        variables = "setup-iso-tpm-vars.fd" if tpm else "setup-iso-cdrom-vars.fd"
        self.shell(self.private(
            "! pidof libqemu-system-aarch64.so >/dev/null 2>&1 && test -r "
            + shlex.quote(iso)
            + ' && test "$(stat -c%s '
            + disk
            + ')" = 68719476736 && if test -S setup.sock; then rm setup.sock; fi'
            + " && test ! -e setup.sock"
        ))
        if not tpm:
            self.shell(self.private("test ! -e setup-iso-tpm2.bound"))
        package = self.shell(f"pm path {PACKAGE}").splitlines()[0].removeprefix("package:")
        native = package.rsplit("/", 1)[0] + "/lib/arm64"
        args = [
            native + "/libqemu-system-aarch64.so", "-no-user-config", "-nodefaults",
            "-M", "virt,gic-version=3,its=on,virtualization=off,acpi=on",
            "-accel", "tcg,thread=multi", "-cpu", "max", "-smp", "2", "-m", "4096", "-L", "..",
            "-drive", "if=pflash,unit=0,format=raw,readonly=on,file=code.fd",
            "-drive", f"if=pflash,unit=1,format=raw,file={variables}",
            "-drive", f"if=none,id=win,format=raw,file={disk},cache=writeback,aio=threads",
            "-device", "nvme,drive=win,serial=qodroid_nvme,bootindex=2",
            "-drive", f"if=none,id=iso,media=cdrom,format=raw,readonly=on,file={iso}",
            "-device", "qemu-xhci,id=usb",
            "-device", "usb-kbd,bus=usb.0", "-device", "usb-tablet,bus=usb.0",
            "-device", "usb-storage,drive=iso,bus=usb.0,bootindex=1",
            "-device", "ramfb", "-display", "none", "-nic", "none",
            "-qmp", f"unix:{SOCKET},server=on,wait=off",
            "-serial", "file:setup-iso.serial.log",
        ]
        setup = ["test -s code.fd", (
            f"if test ! -e {variables}; then cp ../AAVMF_VARS.fd {variables} && "
            f"truncate -s 67108864 {variables}; fi"
        ), f'test "$(stat -c%s {variables})" = 67108864']
        if tpm:
            self.launch_iso_tpm(native, disk, args, setup)
            return
        setup.append(f"HV_JIT_SPLIT=1 exec {shlex.join(args)} >setup-iso.engine.log 2>&1")
        subprocess.run([*self.adb, "shell", "-T", self.private(" && ".join(setup))],
                       stdin=subprocess.DEVNULL, check=True)

    def launch_iso_tpm(self, native, disk, args, setup):
        state = "../../no_backup/setup-iso-tpm2"
        permanent = state + "/tpm2-00.permall"
        binding = "setup-iso-tpm2.bound"
        identity = self.shell(self.private(f"test ! -L {disk} && stat -c '%d:%i' {disk}"))
        if not re.fullmatch(r"\d+:\d+", identity):
            raise RuntimeError("Unable to identify the ISO installation disk")
        helper = shlex.join([native + "/libswtpm.so", "socket", "--tpm2",
                             "--tpmstate", f"dir={state},mode=0600,lock", "--ctrl"])
        helper += ' "type=unixio,path=$runtime/ctrl,mode=0600,terminate"'
        setup.extend([
            "umask 077",
            f"test ! -L {state} && test ! -L {binding}",
            f'if test -e {binding}; then test "$(cat {binding})" = {identity} && test -s {permanent}; fi',
            f"mkdir -p {state}",
            'runtime=$(mktemp -d ../../cache/setup-tpm.XXXXXX)',
            "export LD_LIBRARY_PATH=" + shlex.quote(native),
            f'{{ {helper} >setup-iso-tpm.swtpm.log 2>&1 & helper_pid=$!; }}',
            "trap 'kill $helper_pid 2>/dev/null; wait $helper_pid 2>/dev/null; "
            'rm -f "$runtime/ctrl"; rmdir "$runtime"' + "' EXIT",
            'for attempt in $(seq 1 50); do test -S "$runtime/ctrl" && break; '
            'kill -0 "$helper_pid" || exit 1; sleep 0.1; done',
            'test -S "$runtime/ctrl" && test "$(stat -c %a "$runtime/ctrl")" = 600',
            f"HV_JIT_SPLIT=1 {shlex.join(args)} -S "
            '-chardev "socket,id=desktopTpmCtrl,path=$runtime/ctrl" '
            "-tpmdev emulator,id=desktopTpm,chardev=desktopTpmCtrl "
            "-device tpm-tis-device,tpmdev=desktopTpm,ppi=on >setup-iso-tpm.engine.log 2>&1",
        ])
        with subprocess.Popen([*self.adb, "shell", "-T", self.private(" && ".join(setup))],
                              stdin=subprocess.DEVNULL) as process:
            try:
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline and process.poll() is None:
                    if self.shell(self.private("test ! -S setup.sock || echo ready")) == "ready":
                        break
                    time.sleep(0.2)
                else:
                    raise RuntimeError("QEMU did not open QMP for the ISO TPM session")
                devices = self.qmp("query-tpm")
                expected = {"id": "desktopTpm", "model": "tpm-tis", "options": {
                    "type": "emulator", "data": {"chardev": "desktopTpmCtrl"},
                }}
                if devices != [expected]:
                    raise RuntimeError(f"Unexpected QEMU TPM configuration: {devices}")
                self.shell(self.private(f"test -s {permanent} && "
                                        f'test "$(stat -c \'%d:%i\' {disk})" = {identity} && '
                                        f"if test ! -e {binding}; then (set -C; echo {identity} > {binding}); fi && "
                                        f'test "$(cat {binding})" = {identity}'))
                self.qmp("cont")
                print("Attached persistent ISO TPM 2.0", devices, flush=True)
            except Exception:
                if self.shell(self.private("test ! -S setup.sock || echo ready")) == "ready":
                    self.qmp("quit")
                raise
            if process.wait():
                raise RuntimeError("QEMU exited with an error. See setup-iso-tpm.engine.log")

    def type_text(self, line):
        """A US keyboard in the lab WinPE environment."""
        keys = [KEY_CODES.get(ch, ch) if not ch.isupper() else f"shift+{ch.lower()}" for ch in line]
        with subprocess.Popen([*self.adb, "shell", "-T", self.private(f"nc -U {SOCKET}")],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
            try:
                if "QMP" not in proc.stdout.readline().decode():
                    raise RuntimeError("Cannot connect to QMP")
                commands = [{"execute": "qmp_capabilities"}]
                commands.extend({"execute": "send-key", "arguments": {
                    "keys": [{"type": "qcode", "data": k} for k in code.split("+")],
                    "hold-time": 60,
                }} for code in [*keys, "ret"])
                for cmd in commands:
                    proc.stdin.write(json.dumps(cmd).encode() + b"\n")
                    proc.stdin.flush()
                    for entry in proc.stdout:
                        reply = json.loads(entry)
                        if "error" in reply:
                            raise RuntimeError(reply)
                        if "return" in reply:
                            break
                    else:
                        raise RuntimeError("QMP closed")
                    time.sleep(0.1)
            finally:
                proc.terminate()

    def launch(self, mode, disk, ram, cores, cpu, its):
        package = self.shell(f"pm path {PACKAGE}").splitlines()[0].removeprefix("package:")
        binary = package.rsplit("/", 1)[0] + "/lib/arm64/libqemu-system-aarch64.so"
        print(self.shell(self.private("sha256sum " + shlex.quote(binary))), flush=True)
        logs = "setup-logs.img"
        base = "AuroraVM-Win11-ARM64-Slim.qcow2"
        media = "AuroraVM-Win11-ARM64-PE.img"
        readonly = mode == "logs"
        if readonly:
            if disk not in ("Win11-ARM64.broken.qcow2", "Win11-RAW.raw"):
                raise ValueError("Expected the known failed QCOW2 or the RAW test disk")
        elif disk != f"setup-{mode}{'-its' if its else ''}.qcow2":
            raise ValueError("Expected an isolated overlay")
        format_name = "raw" if disk.endswith(".raw") else "qcow2"
        args = [binary, "-no-user-config", "-nodefaults", "-M",
                f"virt,gic-version=3,its={'on' if its else 'off'},virtualization=off,acpi=on",
                "-accel", "tcg,thread=multi" if mode == "tcg" else "henge,jit-mb=512",
                "-cpu", cpu, "-smp", str(cores), "-m", str(ram), "-L", "..",
                "-drive", "if=pflash,unit=0,format=raw,readonly=on,file=code.fd",
                "-drive", "if=pflash,unit=1,format=raw,file=setup-vars.fd",
                "-drive", f"if=none,id=win,format={format_name},file={disk}" +
                (",readonly=on" if readonly else ",cache=writeback,aio=threads"),
                "-device", "nvme,drive=win,serial=qodroid_nvme,bootindex=" + ("2" if readonly else "1"),
                "-device", "ramfb", "-display", "none", "-nic", "none",
                "-device", "qemu-xhci,id=usb", "-device", "usb-kbd,bus=usb.0",
                "-device", "usb-tablet,bus=usb.0", "-qmp", f"unix:{SOCKET},server=on,wait=off",
                "-serial", f"file:setup-{mode}.serial.log"]
        if readonly:
            args.extend(["-drive", f"if=none,id=pe,format=raw,readonly=on,file={media}",
                         "-device", "usb-storage,drive=pe,bus=usb.0,bootindex=1",
                         "-drive", f"if=none,id=results,format=raw,file={logs}",
                         "-device", "usb-storage,drive=results,bus=usb.0"])
            dependencies = (disk, media, logs)
        else:
            dependencies = (disk, base)
        setup = ["test ! -S setup.sock", "test -s code.fd",
                 *(f"test -s {shlex.quote(f)}" for f in dependencies),
                 "cp ../AAVMF_VARS.fd setup-vars.fd", "truncate -s 67108864 setup-vars.fd",
                 f"HV_JIT_SPLIT=1 exec {shlex.join(args)} >setup-{mode}.engine.log 2>&1"]
        subprocess.run([*self.adb, "shell", "-T", self.private(" && ".join(setup))],
                       stdin=subprocess.DEVNULL, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("serial")
    parser.add_argument("operation", choices=("logs", "henge", "tcg", "iso", "shot", "snapshot", "type", "status", "quit"))
    parser.add_argument("argument", nargs="?")
    parser.add_argument("--ram", type=int, default=4096)
    parser.add_argument("--cores", type=int, default=2)
    parser.add_argument("--cpu", choices=("cortex-a53", "max"), default="cortex-a53")
    parser.add_argument("--its", action="store_true", help="TCG-only GICv3 ITS/MSI test")
    parser.add_argument("--tpm", action="store_true", help="Use the persistent TPM 2.0 for the ISO disk")
    args = parser.parse_args()
    harness = Harness(args.serial)
    mode = args.operation
    if args.its and mode != "tcg":
        parser.error("--its requires tcg")
    if args.tpm and mode != "iso":
        parser.error("--tpm requires iso")
    if mode == "iso":
        if args.argument is not None or args.its or args.cpu != "cortex-a53" or args.cores != 2 or args.ram != 4096:
            parser.error("iso uses the fixed TCG/ITS setup profile")
        harness.launch_iso(tpm=args.tpm)
    elif mode in ("logs", "henge", "tcg"):
        harness.launch(mode, args.argument or (f"setup-{mode}{'-its' if args.its else ''}.qcow2" if mode != "logs"
                                               else "Win11-ARM64.broken.qcow2"), args.ram, args.cores,
                       args.cpu, args.its)
    elif mode == "shot":
        harness.shot(Path(args.argument))
    elif mode == "snapshot":
        if args.argument is None:
            parser.error("snapshot requires a label")
        print(harness.snapshot(args.argument))
    elif mode == "type":
        harness.type_text(args.argument)
    elif mode == "status":
        print(harness.qmp("query-status"))
        for disk in harness.qmp("query-blockstats"):
            print(disk["device"], {key: disk["stats"].get(key) for key in
                                   ("rd_bytes", "wr_bytes", "invalid_rd_operations",
                                    "failed_rd_operations", "failed_wr_operations", "idle_time_ns")})
    else:
        harness.qmp("quit")


if __name__ == "__main__":
    main()
