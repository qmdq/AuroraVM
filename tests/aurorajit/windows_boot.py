"""Read-only Windows installer/WinPE boot. Every run has disposable NVRAM."""
import argparse, hashlib, json, queue, shlex, subprocess, threading, time
from pathlib import Path
from build import ROOT
from check_winpe import ready, png

LAB_IMAGE = "AuroraVM-Win11-ARM64-PE.img"

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("serial")
p.add_argument("engine", type=Path, nargs="?", default=ROOT/"app/src/main/jniLibs/arm64-v8a/libqemu-system-aarch64.so")
p.add_argument("media", nargs="?", default="/sdcard/Download/"+LAB_IMAGE, help="Absolute path on the Android phone")
p.add_argument("--seconds", type=int, default=215)
p.add_argument("--ram", type=int, default=2048)
p.add_argument("--cores", type=int, default=2)
p.add_argument("--interval", type=int, default=8)
p.add_argument("--tcg", action="store_true")
p.add_argument("--stats",action="store_true",help="Enable henge,stats=1 so the engine prints its counters")
p.add_argument("--jit-pair-sync", choices=("0", "1", "2"), help="Select the HengE JIT publication experiment")
p.add_argument("--require-ready",action="store_true",help="Stop when the WinPE marker appears, fail on timeout")
a = p.parse_args()
if min(a.seconds,a.cores,a.ram,a.interval)<1:
    p.error("Time, CPU count and RAM must be positive")
if a.tcg and a.jit_pair_sync is not None:
    p.error("--jit-pair-sync requires HengE")
if not a.media.startswith(("/sdcard/Download/", "/data/local/tmp/")) or "," in a.media:
    p.error("Expected an absolute test media path without commas")
iso = a.media.lower().endswith(".iso")
digest = hashlib.sha256(a.engine.read_bytes()).hexdigest()
adb = ["adb", "-s", a.serial]
folder = "/data/local/tmp/aurora-"+digest[:12]
out = ROOT/"build/windows"/time.strftime("%Y%m%d-%H%M%S")
out.mkdir(parents=True)
print(out,flush=True)
def shell(cmd):
    return subprocess.check_output([*adb,"shell",cmd],text=True,timeout=60).strip()
def push(src, name):
    subprocess.run([*adb,"push",src,folder+"/"+name],check=True,stdout=subprocess.DEVNULL)
media_hash=None
if a.media=="/sdcard/Download/"+LAB_IMAGE:
    local=ROOT/"build/windows"/LAB_IMAGE
    media_hash=shell("sha256sum "+shlex.quote(a.media)).split()[0]
    if local.exists():
        h=hashlib.sha256()
        with local.open("rb") as stream:
            for block in iter(lambda: stream.read(1024*1024),b""):
                h.update(block)
        if h.hexdigest()!=media_hash:
            raise RuntimeError("Phone and local WinPE image differ")
    print("WinPE SHA256",media_hash,flush=True)
shell("mkdir -p "+folder)
push(a.engine,"qemu")
if shell(f"chmod 755 {folder}/qemu && sha256sum {folder}/qemu").split()[0]!=digest:
    raise RuntimeError("engine mismatch")
assets=ROOT/"app/src/main/assets/qemu"
for filename, target in (("AAVMF_CODE.fd","code.fd"),("AAVMF_VARS.fd","vars.fd"),("vgabios-ramfb.bin","vgabios-ramfb.bin")):
    push(assets/filename,target)
shell(f"cd {folder} && truncate -s 67108864 code.fd vars.fd")
cmd=["./qemu","-no-user-config","-nodefaults","-M","virt,gic-version=3,its=off,virtualization=off,acpi=on",
     "-accel","tcg" if a.tcg else ("henge,stats=1" if a.stats else "henge"),"-cpu","cortex-a53","-smp",str(a.cores),"-m",str(a.ram),
     "-L",".","-drive","if=pflash,unit=0,format=raw,readonly=on,file=code.fd",
     "-drive","if=pflash,unit=1,format=raw,file=vars.fd","-device","ramfb","-display","none",
     "-device","qemu-xhci,id=usb","-device","usb-kbd,bus=usb.0","-nic","none",
     "-drive","if=none,id=boot,format=raw,readonly=on,"+("media=cdrom," if iso else "")+"file="+a.media,
     "-device","qemu-xhci,id=mediausb","-device","usb-storage,drive=boot,bus=mediausb.0,bootindex=1",
     "-qmp","stdio","-serial","file:serial.log"]
start=time.monotonic()
env = ["HV_JIT_SPLIT=1"]
if a.jit_pair_sync is not None:
    env.append("HV_JIT_PAIR_SYNC=" + a.jit_pair_sync)
proc=subprocess.Popen([*adb,"shell","-T",f"cd {folder} && {' '.join(env)} timeout -k 3 {a.seconds+40} "+shlex.join(cmd)],
                      stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
messages=queue.Queue()
def reader():
    for raw in proc.stdout:
        line=raw.decode(errors="replace").strip()
        try:
            messages.put(json.loads(line))
        except ValueError:
            print(line[:240],flush=True)
    messages.put(None)
threading.Thread(target=reader,daemon=True).start()
def qmp(op, **params):
    proc.stdin.write((json.dumps({"execute":op,"arguments":params})+"\n").encode())
    proc.stdin.flush()
    while True:
        msg=messages.get(timeout=20)
        if msg is None or "error" in msg:
            raise RuntimeError(str(msg))
        if "return" in msg:
            return msg["return"]
matched = False
last_frame = None
seen = set()
try:
    qmp("qmp_capabilities")
    print(qmp("query-version"),flush=True)
    next_shot=3
    while time.monotonic()-start<a.seconds:
        elapsed=time.monotonic()-start
        if iso and 2 < elapsed < 35:
            qmp("send-key",keys=[{"type":"qcode","data":"spc"}])
        if elapsed>=next_shot:
            qmp("screendump",filename="frame.ppm")
            raw=subprocess.check_output([*adb,"exec-out","cat",folder+"/frame.ppm"],timeout=15)
            dest=out/f"{elapsed:06.1f}.ppm"
            frame_hash=hashlib.sha256(raw).hexdigest()
            if frame_hash not in seen:
                dest.write_bytes(raw)
                seen.add(frame_hash)
            stats=qmp("query-blockstats")
            read_bytes=sum(x["stats"]["rd_bytes"] for x in stats)
            print(dest.name,len(raw),frame_hash[:12],read_bytes,flush=True)
            if not matched and ready(raw):
                matched=True
                result={"previous_frame_s":last_frame,"ready_frame_s":elapsed,
                        "engine_sha256":digest,"media_sha256":media_hash,"frame_sha256":frame_hash,
                        "jit_pair_sync":a.jit_pair_sync,
                        "ram_mb":a.ram,"cores":a.cores,"accel":"tcg" if a.tcg else "henge"}
                (out/"ready.png").write_bytes(png(raw))
                (out/"ready.json").write_text(json.dumps(result,indent=2))
                print("WinPE ready",result,flush=True)
                if a.require_ready:
                    break
            last_frame=elapsed
            next_shot+=a.interval
        time.sleep(.7)
finally:
    if proc.poll() is None:
        try:
            qmp("quit")
        except (RuntimeError, BrokenPipeError, queue.Empty):
            pass
    proc.wait(timeout=15)
if a.require_ready and not matched:
    raise SystemExit("No WinPE ready marker observed. Inspect the QMP captures.")
