"""Diskless ARM64 system check. Run as the installed lab UID or on a standalone ELF."""
import argparse, base64, hashlib, subprocess, shlex
from build import HERE, LLVM, OUT, ROOT

parser=argparse.ArgumentParser()
parser.add_argument("serial")
parser.add_argument("--elf",help="Explicit local Android ELF for adb shell control")
parser.add_argument("--linux",action="store_true",help="Also boot a diskless ARM64 Linux PID 1")
parser.add_argument("--receipt", choices=("poll-qalign-v7","request-v8","stats-v9"), default="request-v8",
                    help="Expected AuroraJIT runtime marker in the installed lab APK")
parser.add_argument("--stats",action="store_true",help="Enable henge,stats=1 and require the aurora guest-insns line")
args=parser.parse_args()
adb=["adb","-s",args.serial]
package="com.pxkf.qodroid.aurorajit"
OUT.mkdir(parents=True,exist_ok=True)
payload=OUT/"smoke.bin"
subprocess.run([LLVM/"clang.exe","--target=aarch64-none-elf","-nostdlib","-Wl,--oformat=binary",
                "-Wl,-Ttext=0x40080000",HERE/"smoke.S","-o",payload],check=True)
def shell(command, data=None):
    result=subprocess.run([*adb,"shell","-T",command],input=data,stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT,timeout=110 if args.linux else 25)
    out=result.stdout.decode(errors="replace").strip()
    if result.returncode:
        raise RuntimeError(out)
    return out

if args.elf:
    from pathlib import Path
    binary=Path(args.elf)
    digest=hashlib.sha256(binary.read_bytes()).hexdigest()
    folder="/data/local/tmp/aurora-"+digest[:12]
    shell("mkdir -p "+folder)
    exe=folder+"/qemu"
    subprocess.run([*adb,"push",binary,exe],check=True)
    shell("chmod 755 "+exe)
    if shell("sha256sum "+exe).split()[0]!=digest:
        raise RuntimeError("Device ELF mismatch")
    def run(cmd,data=None):
        return shell("cd "+folder+" && "+cmd,data)
else:
    apk=shell("pm path "+package).splitlines()[0].removeprefix("package:")
    exe=shlex.quote(apk.rsplit("/",1)[0]+"/lib/arm64/libqemu-system-aarch64.so")
    def run(cmd,data=None):
        return shell("run-as "+package+" sh -c "+shlex.quote("mkdir -p cache/avm-smoke && cd cache/avm-smoke && "+cmd),data)
    print("Installed lab UID",run("id -u"))
    print("Engine SHA256",run("sha256sum "+exe).split()[0])
def upload(name, data):
    # Some Windows adb builds interpret byte 0x1a on stdin as end-of-file.
    run("base64 -d > "+name,base64.encodebytes(data))
    if run("sha256sum "+name).split()[0] != hashlib.sha256(data).hexdigest():
        raise RuntimeError("Device data mismatch: "+name)

upload("smoke.bin",payload.read_bytes())
print(run(exe+" --version"))
print(run(exe+" -accel help"))
for accel in ("tcg","henge"):
    accel_arg=accel+",stats=1" if (args.stats and accel=="henge") else accel
    output=run("HV_JIT_SPLIT=1 timeout -k 2 12 "+exe+" -accel "+accel_arg+
               " -M virt,gic-version=3 -cpu cortex-a53 -m 256M -nodefaults -display none"
               " -serial stdio -nic none -kernel smoke.bin")
    print(accel,output,flush=True)
    if "AURORA:PASS" not in output or "AURORA:FAIL" in output:
        raise RuntimeError("Guest exception/NEON/exclusive check failed")
    if args.stats and accel=="henge" and not args.linux and "aurora: guest-insns" not in output:
        raise RuntimeError("Missing aurora guest instruction counters")
    if not args.elf and accel=="henge" and f"executed {args.receipt} split-wx" not in output:
        raise RuntimeError(f"Missing AuroraJIT {args.receipt} execution receipt")

if args.linux:
    # Linux newc initramfs with only a console and a freestanding guest init.
    init=OUT/"init.arm64"
    subprocess.run([LLVM/"clang.exe","--target=aarch64-none-elf","-nostdlib",
                    "-Wl,-e,_start",HERE/"linux_init.S","-o",init],check=True)
    def entry(name, ino, mode, data=b"", major=0, minor=0):
        key=name.encode()+b"\0"
        fields=(ino,mode,0,0,1,0,len(data),0,0,major,minor,len(key),0)
        head=b"070701"+"".join(f"{x:08x}" for x in fields).encode()+key
        return head+bytes(-len(head)%4)+data+bytes(-len(data)%4)
    ramfs=(entry("dev",1,0o40755)+entry("dev/console",2,0o20600,b"",5,1)+
           entry("init",3,0o100755,init.read_bytes())+entry("TRAILER!!!",4,0))
    upload("ramfs",ramfs)
    upload("kernel",(ROOT/"app/src/main/assets/vmlinuz-virt").read_bytes())
    for accel in ("tcg","henge"):
        accel_arg=accel+",stats=1" if (args.stats and accel=="henge") else accel
        output=run("HV_JIT_SPLIT=1 timeout -k 2 90 "+exe+" -accel "+accel_arg+
                   " -M virt,gic-version=3,its=off,virtualization=off -cpu cortex-a53 -m 512M"
                   " -nodefaults -display none -serial stdio -nic none -kernel kernel -initrd ramfs"
                   " -append 'console=ttyAMA0 quiet panic=1' -no-reboot")
        print(accel,output[-500:],flush=True)
        if "AURORA_LINUX_ARM64_PID1_READY" not in output:
            raise RuntimeError("Linux did not reach PID 1")
        if args.stats and accel=="henge" and "aurora: guest-insns" not in output:
            raise RuntimeError("Missing aurora guest instruction counters")
