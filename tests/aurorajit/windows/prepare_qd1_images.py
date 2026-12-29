"""Create marked 2 GiB scratch images for the Windows Q1T1 format comparison."""

import argparse
import json
from pathlib import PurePosixPath
import shlex
import subprocess


PKG = "com.pxkf.qodroid.aurorajit"
MARKER_OFFSET = 1073741824


def prepare(serial, engine, workdir, tag):
    root = PurePosixPath(workdir)
    if root.parent != PurePosixPath("/data/local/tmp") or not root.name.startswith("aurora-"):
        raise ValueError("Use a scratch directory named /data/local/tmp/aurora-*")
    if not tag or not all(c.isascii() and (c.isalnum() or c == "-") for c in tag):
        raise ValueError("Use an ASCII alphanumeric test tag with optional hyphens")
    adb = ["adb", "-s", serial, "shell", "-T"]

    def shell(command, stdin=None):
        return subprocess.check_output(adb + [command], input=stdin, text=True, timeout=60)

    app_path = shell(f"pm path {PKG}").splitlines()[0].removeprefix("package:")
    img = app_path.rsplit("/", 1)[0] + "/lib/arm64/libqemu-img.so"
    disk_dir = root / "files/win11"
    shell(shlex.join(["mkdir", "-p", str(disk_dir)]))

    def create(name, fmt, options=(), backing=None):
        filename = str(disk_dir / f"{tag}-{name}.{fmt}")
        arguments = [img, "create", "-f", fmt]
        if backing:
            arguments += ["-F", "qcow2", "-b", backing]
        if options:
            arguments += ["-o", ",".join(options)]
        arguments += [filename, "2G"]
        shell(f"test ! -e {shlex.quote(filename)} && {shlex.join(arguments)}")
        return filename

    def mark(filename, fmt, populate):
        args = [engine, "-nodefaults", "-M", "virt,gic-version=3", "-accel", "henge",
                "-cpu", "cortex-a53", "-m", "128", "-display", "none", "-S", "-qmp", "stdio",
                "-blockdev",
                f"driver={fmt},node-name=scratch,file.driver=file,file.filename={filename}"]
        ops = [f"write -P 0x73 {MARKER_OFFSET} 4096"]
        if populate:
            ops.append("write -P 0x25 0 64m")
        ops += ["flush", f"read -P 0x73 {MARKER_OFFSET} 4096"]
        requests = [{"execute": "qmp_capabilities"}]
        requests.extend({"execute": "human-monitor-command",
                         "arguments": {"command-line": f'qemu-io scratch "{op}"'}}
                        for op in ops)
        requests.append({"execute": "quit"})
        result = shell(f"timeout -k 2 45 {shlex.join(args)}",
                       "".join(json.dumps(request) + "\n" for request in requests))
        if ('"error"' in result or "Pattern verification failed" in result or
                f"read 4096/4096 bytes at offset {MARKER_OFFSET}" not in result):
            raise RuntimeError(f"Could not verify the scratch image marker\n{result}")

    base = create("backing64", "qcow2", ("cluster_size=65536",))
    mark(base, "qcow2", populate=True)
    # All overlays inherit the same marker and initial data from the base.
    for name, options in (
        ("overlay64", ("cluster_size=65536",)),
        ("overlay-ext64", ("cluster_size=65536", "extended_l2=on")),
        ("overlay-ext128", ("cluster_size=131072", "extended_l2=on")),
    ):
        overlay = create(name, "qcow2", options, backing=base)
        print(PurePosixPath(overlay).name, flush=True)
    for name, fmt, options in (
        ("plain64", "qcow2", ("cluster_size=65536",)),
        ("ext64", "qcow2", ("cluster_size=65536", "extended_l2=on")),
        ("ext128", "qcow2", ("cluster_size=131072", "extended_l2=on")),
        ("raw", "raw", ()),
    ):
        path = create(name, fmt, options)
        mark(path, fmt, populate=False)
        print(PurePosixPath(path).name, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("serial")
    p.add_argument("--engine", required=True)
    p.add_argument("--workdir", required=True)
    p.add_argument("--tag", required=True)
    args = p.parse_args()
    prepare(args.serial, args.engine, args.workdir, args.tag)
