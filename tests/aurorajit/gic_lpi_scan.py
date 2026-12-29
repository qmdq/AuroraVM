"""Check pending LPI priority and tie-breaking on an Android test engine."""

import argparse
import re
import shlex
import subprocess


def check(serial, engine, byte_scan):
    cmd = [engine, "-no-user-config", "-nodefaults", "-M",
           "virt,gic-version=3,its=on,virtualization=off", "-accel", "henge",
           "-cpu", "cortex-a53", "-smp", "2", "-m", "128", "-display", "none",
           "-S", "-qtest", "stdio", "-monitor", "none", "-serial", "none",
           "-trace", "enable=gicv3_cpuif_update"]
    env = "HV_JIT_SPLIT=1 "
    if byte_scan:
        env += "HENGE_LPI_BYTE_SCAN=1 "
    # IRQs 8257 and 65535 tie at higher priority than IRQ 8192. Clear
    # each winner in turn and rescan, including a bit at the end of the table.
    commands = """writeq 0x80a0070 0x4100000f
writeq 0x80a0078 0x41010000
writel 0x8000000 0x12
writeb 0x41000000 0x81
writeb 0x41000041 0x41
writeb 0x4100dfff 0x41
writeb 0x41010400 0x01
writeb 0x41010408 0x02
writeb 0x41011fff 0x80
writel 0x80a0000 1
writel 0x80a0000 0
writeb 0x41010408 0
writel 0x80a0000 1
writel 0x80a0000 0
writeb 0x41011fff 0
writel 0x80a0000 1
"""
    remote = env + "timeout -k 1 3 " + shlex.join(cmd) + " >/dev/null"
    run = subprocess.run(["adb", "-s", serial, "shell", "-T", remote],
                         input=commands, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, timeout=10)
    priorities = re.findall(r"HPPI update: irq (\d+) group \d+ prio (\d+)", run.stdout)
    irqs = [int(irq) for irq, prio in priorities if int(prio) != 255]
    if run.returncode not in (0, 124, 137, 143) or irqs != [8257, 65535, 8192]:
        raise RuntimeError(f"Unexpected IRQ sequence {irqs} ({run.returncode})\n{run.stdout}")
    print(f"{'byte scan' if byte_scan else 'RAM scan'}: {irqs}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("serial")
    parser.add_argument("engine", help="device path of the standalone test engine")
    args = parser.parse_args()
    check(args.serial, args.engine, byte_scan=True)
    check(args.serial, args.engine, byte_scan=False)
