"""Run a disposable Windows 11 overlay with the Android GPU lab."""

import argparse
import json
from pathlib import Path, PurePosixPath
import secrets
import shlex
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check_winpe import png
from windows_bench import send_keys, type_text

PKG = "com.pxkf.qodroid.aurorajit"
ACTIVITY = f"{PKG}/com.pxkf.qodroid.gpu.GuestGpuLabActivity"


def console(adb, root, output, cpu, venus, results_disk, neptune=False,
            neptune_fence_trace=False, vnc_port=None, installed_neptune=False):
    output.mkdir(parents=True, exist_ok=True)
    root = PurePosixPath(root)
    private_files = PurePosixPath(f"/data/user/0/{PKG}/files")
    if root.parent not in (PurePosixPath("/data/local/tmp"), private_files) or not root.name.startswith("aurora-gpu-e2e-"):
        raise ValueError("Expected a dedicated GPU test directory")
    app_identity = ["run-as", PKG] if root.parent == private_files else []

    def shell(*args):
        return subprocess.check_output([*adb, "shell", shlex.join(args)], text=True,
                                       encoding="utf-8", timeout=20).strip()

    apk = shell("pm", "path", PKG).splitlines()[0].removeprefix("package:")
    native = PurePosixPath(apk).parent / "lib/arm64"
    engine = str(native / "libqemu-system-aarch64.so")
    environment = []
    if venus:
        engine = str(root / ("q-henge-neptune" if neptune else "q-henge-venus"))
        render = root / ("neptune" if neptune else "render")
        log = render
        runner = "virgl_render_server"
        if installed_neptune:
            if not app_identity:
                raise ValueError("The installed Neptune test requires the app-private workspace")
            engine = str(native / "libaurora-neptune-qemu.so")
            render = native
            log = root
            runner = "libaurora-neptune-render.so"
        environment = ["env", f"LD_LIBRARY_PATH={render}",
                       f"AURORA_VENUS_DRIVER_PATH={render / 'libturnip.so'}",
                       f"RENDER_SERVER_EXEC_PATH={render / runner}"]
        if neptune:
            environment += [f"NPT_D3D11_LIBRARY_PATH={render / 'libdxvk_d3d11.so'}",
                            f"NPT_DXGI_LIBRARY_PATH={render / 'libdxvk_dxgi.so'}",
                            f"DXVK_LOG_PATH={log}", "DXVK_WSI_DRIVER=Headless"]
            if neptune_fence_trace:
                environment += ["NPT_DEBUG=fence_trace"]
        shell(*app_identity, "test", "-x", engine)
    cmd = [engine, "-no-user-config", "-nodefaults", "-M",
           "virt,gic-version=3,its=on,virtualization=off,acpi=on", "-accel", "henge,jit-mb=512",
           "-cpu", cpu, "-smp", "4", "-m", "4096",
           "-drive", "if=pflash,unit=0,format=raw,readonly=on,file=code.fd",
           "-drive", "if=pflash,unit=1,format=raw,file=vars.fd",
           "-device", "ramfb", "-display", "none",
           "-device", "qemu-xhci,id=usb", "-device", "usb-kbd,bus=usb.0",
           "-device", "usb-tablet,bus=usb.0",
           "-drive", "if=none,id=tools,format=vvfat,file=fat:tools,readonly=on",
           "-device", "usb-storage,id=toolsusb,drive=tools,bus=usb.0",
           "-drive", "if=none,id=win,format=qcow2,file=windows.qcow2,aio=threads,cache=writeback",
           "-device", "nvme,drive=win,serial=qodroid_nvme,bootindex=1",
           "-qmp", "stdio", "-serial", "file:serial.log"]
    if venus:
        device = "virtio-gpu-rutabaga-pci,id=venus,venus=on,hostmem=512M,wsi=surfaceless"
        if neptune:
            device += ",neptune=on"
        cmd += ["-device", device]
    else:
        cmd += ["-netdev", "user,id=lan", "-device", "virtio-net-pci,netdev=lan,romfile="]
    if vnc_port is not None:
        shell(*app_identity, "test", "-f", str(private_files / "keymaps/en-us"))
        cmd += ["-L", str(private_files), "-vnc",
                f"127.0.0.1:{vnc_port - 5900},display=venus,head=0,share=force-shared"]
    if results_disk:
        shell(*app_identity, "test", "-f", str(root / "results-mbr.img"))
        cmd += ["-drive", "if=none,id=results,format=raw,file=results-mbr.img",
                "-device", "usb-storage,id=resultsusb,drive=results,bus=usb.0,removable=on"]
    timeout = 2400 if venus else 1200
    # Android installation directories can contain '='. Pass the program as
    # a shell argument so env cannot mistake its absolute path for a variable.
    launch_args = [*environment, "sh", "-c", 'exec "$@"', "sh", *cmd] if environment else cmd
    command = shlex.join(["timeout", "-k", "5", str(timeout), *launch_args])
    remote = f"cd {shlex.quote(str(root))} && umask 077 && {command} 2>engine.log"
    launch = shlex.join([*app_identity, "sh", "-c", remote]) if app_identity else remote
    process = subprocess.Popen([*adb, "shell", "-T", launch], stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, text=True, encoding="utf-8")
    token = None

    def qmp(execute, **arguments):
        process.stdin.write(json.dumps({"execute": execute, "arguments": arguments}) + "\n")
        process.stdin.flush()
        for line in process.stdout:
            if not line.strip():
                continue
            reply = json.loads(line)
            if "error" in reply:
                raise RuntimeError(reply["error"])
            if "return" in reply:
                return reply["return"]
        raise RuntimeError(shell(*app_identity, "tail", "-20", str(root / "engine.log")))

    def key(*codes):
        send_keys(qmp, [{"type": "qcode", "data": code} for code in codes])

    def text_input(value):
        mapping = {"/": ("slash",), ">": ("shift", "dot"), "|": ("shift", "backslash"),
                   '"': ("shift", "apostrophe"), "_": ("shift", "minus"), ",": ("comma",)}
        for ch in value:
            if ch in mapping:
                key(*mapping[ch])
            else:
                type_text(qmp, ch)

    def fileshot(name, device=None):
        if not name.isascii() or not name.replace("-", "").isalnum():
            raise ValueError("Screenshot name must be ASCII alphanumeric or hyphen")
        remote_frame = str(root / "frame.ppm")
        options = {"device": device, "head": 0} if device else {}
        qmp("screendump", filename=remote_frame, **options)
        data = subprocess.check_output([*adb, "exec-out", *app_identity, "cat", remote_frame], timeout=20)
        path = output / (name + ".png")
        path.write_bytes(png(data))
        print(path.resolve(), flush=True)

    try:
        qmp("qmp_capabilities")
        blocks = qmp("query-named-block-nodes")
        print(json.dumps([{"file": b.get("file"), "readonly": b["ro"]} for b in blocks
                          if b.get("file", "").endswith(("qodroid-32g.raw", "windows.qcow2",
                                                        "setup-tcg-its-desktop.qcow2"))]),
              flush=True)
        print("QMP ready", flush=True)
        for line in sys.stdin:
            op, _, value = line.strip().partition(" ")
            try:
                if op == "shot":
                    name, _, device = value.partition(" ")
                    fileshot(name, device or None)
                elif op == "key":
                    key(*value.split())
                elif op == "type":
                    text_input(value)
                    key("ret")
                elif op == "qmp":
                    request = json.loads(value)
                    print(json.dumps(qmp(request["execute"], **request.get("arguments", {}))), flush=True)
                elif op == "lab":
                    if "mIsShowing=true" in shell("dumpsys", "window", "policy"):
                        raise RuntimeError("Unlock the Android device before launching the GPU lab")
                    # Wait for the previous Surface to release port 41987.
                    for attempt in range(5):
                        focus = shell("dumpsys", "window")
                        if not any("mCurrentFocus=" in line and ACTIVITY in line
                                   for line in focus.splitlines()):
                            break
                        if attempt == 4:
                            raise RuntimeError("The previous GPU lab activity is still open")
                        shell("input", "keyevent", "KEYCODE_BACK")
                        time.sleep(0.5)
                    token = secrets.token_hex(16)
                    print(shell("am", "start", "-W", "-f", "0x18000000", "-n", ACTIVITY, "--es", "token", token,
                                "--ez", "profile", "true"), flush=True)
                elif op == "demo":
                    if token is None:
                        raise RuntimeError("Start the lab before running the guest client")
                    if (len(value) != 1 or value.upper() not in "DEFGHIJKLMNOPQRSTUVWXYZ"):
                        raise ValueError("Specify the guest tools drive letter")
                    text_input(f"set AURORA_GPU_TOKEN={token}")
                    key("ret")
                    time.sleep(0.3)
                    text_input(f"cls & {value}:\\GUESTGPU.EXE %AURORA_GPU_TOKEN% & set AURORA_GPU_TOKEN=")
                    key("ret")
                elif op == "quit":
                    break
                elif op:
                    raise ValueError(f"Unknown command {op}")
            except (ValueError, RuntimeError, subprocess.SubprocessError) as error:
                print(error, flush=True)
    finally:
        if process.poll() is None:
            try:
                qmp("quit")
                process.wait(timeout=8)
            except (OSError, RuntimeError, subprocess.TimeoutExpired):
                process.terminate()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("device_workspace")
    parser.add_argument("output", type=Path)
    parser.add_argument("--adb", default="adb")
    parser.add_argument("--serial")
    parser.add_argument("--cpu", choices=("qcom-oryon", "cortex-a76"), default="qcom-oryon")
    parser.add_argument("--venus", action="store_true", help="Use a staged experimental Venus engine")
    parser.add_argument("--neptune", action="store_true",
                        help="Use the staged Neptune and Venus experimental engine")
    parser.add_argument("--installed-neptune", action="store_true",
                        help="Test the actual native engine and libraries from the installed APK")
    parser.add_argument("--neptune-fence-trace", action="store_true",
                        help="Trace Neptune renderer fence events to engine.log")
    parser.add_argument("--virtio-vnc-port", type=int,
                        help="Mirror the VirtIO output on an Android loopback-only VNC socket")
    parser.add_argument("--results-disk", action="store_true",
                        help="Attach the dedicated writable results-mbr.img from the test directory")
    args = parser.parse_args()
    args.neptune |= args.installed_neptune
    if args.neptune_fence_trace and not args.neptune:
        parser.error("--neptune-fence-trace requires --neptune")
    if args.virtio_vnc_port is not None and (
            not (args.venus or args.neptune) or not 5900 <= args.virtio_vnc_port <= 65535):
        parser.error("--virtio-vnc-port requires Venus or Neptune and a port in 5900..65535")
    console([args.adb, *(["-s", args.serial] if args.serial else [])],
            args.device_workspace, args.output, args.cpu, args.venus or args.neptune,
            args.results_disk, args.neptune, args.neptune_fence_trace, args.virtio_vnc_port,
            args.installed_neptune)
