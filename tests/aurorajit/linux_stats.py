"""Boot the lab Linux PID1 with henge stats and save the full engine output."""
import subprocess

serial = "461QNFD3XD43Q"
package = "com.pxkf.qodroid.aurorajit"
adb = ["adb", "-s", serial]
apk = subprocess.check_output([*adb, "shell", "pm path " + package]).decode().strip()
engine = apk.removeprefix("package:").rsplit("/", 1)[0] + "/lib/arm64/libqemu-system-aarch64.so"
command = (
    "run-as " + package + " sh -c 'cd cache/avm-smoke && HV_JIT_SPLIT=1 timeout -k 2 90 "
    + engine + " -accel henge,stats=1 -M virt,gic-version=3,its=off,virtualization=off"
    " -cpu cortex-a53 -m 512M -nodefaults -display none -serial stdio -nic none"
    " -kernel kernel -initrd ramfs -append \"console=ttyAMA0 quiet panic=1\" -no-reboot'"
)
output = subprocess.check_output([*adb, "shell", "-T", command], timeout=120)
with open("build/windows/linux-stats.txt", "wb") as stream:
    stream.write(output)
print(len(output))
