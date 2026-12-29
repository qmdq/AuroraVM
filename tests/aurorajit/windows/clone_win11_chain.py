"""Copy a Windows diagnostic chain into a standalone Android test workspace."""

import argparse
import json
from pathlib import Path, PurePosixPath
import shlex
import subprocess


PKG = "com.pxkf.qodroid.aurorajit"
GUEST_DIR = PurePosixPath("files/win11")
APP_DIR = PurePosixPath(f"/data/user/0/{PKG}")


def clone(serial, source, workdir, reuse=None):
    dest = PurePosixPath(workdir)
    if dest.parent != PurePosixPath("/data/local/tmp") or not dest.name.startswith("aurora-"):
        raise ValueError("Expected an Android scratch directory named /data/local/tmp/aurora-*")
    if PurePosixPath(source).name != source or not source.endswith(".qcow2"):
        raise ValueError("Pass a QCOW2 basename from the app's Windows test directory")

    adb = ["adb", "-s", serial, "shell", "-T"]

    def shell(cmd, seconds=30):
        return subprocess.check_output(adb + [cmd], text=True, timeout=seconds).strip()

    def app(*cmd):
        return shlex.join(["run-as", PKG, *map(str, cmd)])

    requested = GUEST_DIR / source
    apk = shell(f"pm path {PKG}").splitlines()[0].removeprefix("package:")
    img = apk.rsplit("/", 1)[0] + "/lib/arm64/libqemu-img.so"
    layers = json.loads(shell(app(img, "info", "--output=json", "--backing-chain", requested)))
    original = []
    for entry in layers:
        path = PurePosixPath(entry["filename"])
        path = path if path.is_absolute() else APP_DIR / path
        if path.parent != APP_DIR / GUEST_DIR or entry["format"] != "qcow2":
            raise RuntimeError(f"Unexpected layer in the diagnostic image chain: {path}")
        format_data = entry.get("format-specific", {}).get("data", {})
        if entry.get("encrypted") or format_data.get("data-file"):
            raise RuntimeError(f"Expected a plain file-backed QCOW2 layer: {path}")
        original.append(path)
    if len({p.name for p in original}) != len(original):
        raise RuntimeError("Duplicate layer basenames")
    clone_dir = dest / "windows-clone"
    copies = [clone_dir / path.name for path in original]
    manifest = []
    new_count = len(original)
    if reuse:
        saved = [json.loads(line) for line in reuse.read_text(encoding="utf-8-sig").splitlines()
                 if line.startswith('{"top":')]
        if not saved:
            raise RuntimeError("Previous clone manifest missing")
        previous = saved[-1]
        manifest = previous["layers"]
        new_count -= len(manifest)
        if (not manifest or new_count < 0 or
                [p.name for p in original[new_count:]] != [layer["name"] for layer in manifest] or
                previous["top"] != str(copies[new_count])):
            raise RuntimeError("Previous copy does not match the tail of this backing chain")
        tail = json.loads(shell(shlex.join([img, "info", "--output=json", "--backing-chain",
                                           previous["top"]])))
        if ([PurePosixPath(layer["filename"]) for layer in tail] != copies[new_count:] or
                shell(shlex.join(["stat", "-c", "%a", *map(str, copies[new_count:])])).split() !=
                ["444"] * len(manifest)):
            raise RuntimeError("Previous copy no longer has the expected read-only backing chain")
        for path, layer in zip(original[new_count:], manifest):
            if shell(app("sha256sum", path), seconds=120).split()[0] != layer["source_sha256"]:
                raise RuntimeError(f"Source layer changed since its verified copy: {path.name}")

    sizes = shell(app("stat", "-c", "%s", *original[:new_count])).split() if new_count else []
    needed = sum(map(int, sizes))
    free_kib = int(shell(shlex.join(["df", "-k", str(dest.parent)])).splitlines()[-1].split()[3])
    if free_kib * 1024 < needed + 3 * 1024**3:
        raise RuntimeError("Insufficient phone storage for the copied chain and a writable overlay")

    if not reuse:
        shell(shlex.join(["mkdir", str(clone_dir)]))
    new_manifest = []
    for path, copy in zip(original[:new_count], copies):
        print(f"Copying {path.name}", flush=True)
        target = shlex.quote(str(copy))
        shell(f"set -o pipefail; set -C; {app('cat', path)} > {target}", seconds=240)
        expected = shell(app("sha256sum", path), seconds=120).split()[0]
        actual = shell(shlex.join(["sha256sum", str(copy)]), seconds=120).split()[0]
        if actual != expected:
            raise RuntimeError(f"Clone checksum mismatch for {path.name}")
        new_manifest.append({"name": path.name, "source_sha256": expected})

    # The new parent of each copy was byte-identical to its original parent.
    # Rebase only the copied headers, bottom-up, to sever all original paths.
    for top, parent in reversed(list(zip(copies[:new_count], copies[1:]))):
        shell(shlex.join([img, "rebase", "-u", "-f", "qcow2", "-F", "qcow2",
                          "-b", str(parent), str(top)]))
    copied_layers = json.loads(shell(shlex.join([img, "info", "--output=json",
                                                 "--backing-chain", str(copies[0])])))
    if [PurePosixPath(layer["filename"]) for layer in copied_layers] != copies:
        raise RuntimeError("The cloned backing chain did not resolve entirely under the scratch directory")
    if new_count:
        shell(shlex.join(["chmod", "0444", *map(str, copies[:new_count])]))
    print(json.dumps({"top": str(copies[0]), "layers": new_manifest + manifest}), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("serial")
    p.add_argument("source", help="basename of an app-owned diagnostic QCOW2")
    p.add_argument("--workdir", required=True)
    p.add_argument("--reuse", type=Path, help="log from the previous verified read-only copy")
    args = p.parse_args()
    clone(args.serial, args.source, args.workdir, args.reuse)
