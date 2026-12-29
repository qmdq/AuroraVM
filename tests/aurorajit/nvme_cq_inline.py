"""Exercise NVMe completion posting on a disposable Android QEMU disk."""

import argparse
import re
import shlex
import struct
import subprocess
import time


BAR = 0x10000000
ECAM = 0x3F000000
ADMIN_SQ = 0x41000000
ADMIN_CQ = 0x41001000
IO_SQ = 0x41002000
IO_CQ = 0x41003000
DATA = 0x41004000
SECOND_IO_SQ = 0x4100A000
ENTRIES = 4


class QTest:
    def __init__(self, proc):
        self.proc = proc

    def request(self, request):
        self.proc.stdin.write(request + "\n")
        self.proc.stdin.flush()
        reply = self.proc.stdout.readline().strip().split()
        if not reply or reply[0] != "OK":
            raise RuntimeError(f"{request}: {reply}")
        return reply[1] if len(reply) > 1 else None

    def readl(self, address):
        return int(self.request(f"readl {address:#x}"), 16)

    def writel(self, address, value):
        self.request(f"writel {address:#x} {value:#x}")

    def read(self, address, length):
        return bytes.fromhex(self.request(f"read {address:#x} {length:#x}")[2:])

    def write(self, address, data):
        self.request(f"write {address:#x} {len(data):#x} 0x{data.hex()}")


class Queue:
    def __init__(self, client, qid, sq, cq):
        self.client = client
        self.sq = sq
        self.cq = cq
        self.doorbell = BAR + 0x1000 + qid * 8
        self.tail = 0
        self.completed = 0

    def submit(self, *commands):
        for command in commands:
            self.client.write(self.sq + 64 * self.tail, struct.pack("<16I", *command))
            self.tail = (self.tail + 1) % ENTRIES
        self.client.writel(self.doorbell, self.tail)

    def complete(self):
        index = self.completed % ENTRIES
        phase = 1 ^ ((self.completed // ENTRIES) & 1)
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            cqe = self.client.read(self.cq + 16 * index, 16)
            cid, status = struct.unpack_from("<HH", cqe, 12)
            if status & 1 == phase:
                if status >> 1:
                    raise RuntimeError(f"NVMe command {cid} failed: {status:#x}")
                self.completed += 1
                self.client.writel(self.doorbell + 4, self.completed % ENTRIES)
                return cid
        raise RuntimeError("Timed out reading CQE")


def command(opcode, cid, nsid=0, prp=0, prp2=0, cdw10=0, cdw11=0, cdw12=0):
    return [opcode | cid << 16, nsid, 0, 0, 0, 0, prp, 0, prp2, 0,
            cdw10, cdw11, cdw12, 0, 0, 0]


def nvme_slot(client):
    return next(address for address in range(ECAM, ECAM + 32 * 0x8000, 0x8000)
                if client.readl(address + 8) >> 8 == 0x010802)


def start_controller(client):
    slot = nvme_slot(client)
    client.writel(slot + 0x10, BAR)
    client.writel(slot + 0x14, 0)
    client.writel(slot + 4, 6)
    client.writel(BAR + 0x24, (ENTRIES - 1) * 0x10001)
    client.writel(BAR + 0x28, ADMIN_SQ)
    client.writel(BAR + 0x30, ADMIN_CQ)
    client.writel(BAR + 0x14, 0x00460001)
    if client.readl(BAR + 0x1C) & 3 != 1:
        raise RuntimeError("NVMe controller is not ready")
    return Queue(client, 0, ADMIN_SQ, ADMIN_CQ)


def exercise(client, fua=False, shared_cq=False):
    admin = start_controller(client)
    queue_flags = 1 | (ENTRIES - 1) << 16
    admin.submit(command(0x05, 100, prp=IO_CQ, cdw10=queue_flags, cdw11=1))
    assert admin.complete() == 100
    admin.submit(command(0x01, 101, prp=IO_SQ, cdw10=queue_flags, cdw11=0x10001))
    assert admin.complete() == 101

    io = Queue(client, 1, IO_SQ, IO_CQ)
    pattern = b"\x29\x71\x96\xd3" * 1024
    client.write(DATA, pattern)
    io.submit(command(0x01, 1, 1, DATA, cdw12=7 | (1 << 30 if fua else 0)))
    assert io.complete() == 1
    io.submit(command(0x00, 2, 1))
    assert io.complete() == 2
    io.submit(command(0x02, 3, 1, DATA + 0x1000, cdw12=7))
    assert io.complete() == 3
    assert client.read(DATA + 0x1000, 4096) == pattern
    io.submit(command(0x02, 4, 1, DATA + 0x2000, DATA + 0x3000, cdw12=15))
    assert io.complete() == 4
    assert client.read(DATA + 0x2000, 8192) == pattern + bytes(4096)
    io.submit(command(0x02, 5, 1, DATA + 0x1000, cdw12=7),
              command(0x02, 6, 1, DATA + 0x2000, cdw12=7))
    assert {io.complete(), io.complete()} == {5, 6}
    assert client.read(DATA + 0x1000, 8192) == pattern * 2
    if shared_cq:
        admin.submit(command(0x01, 102, prp=SECOND_IO_SQ,
                             cdw10=queue_flags + 1, cdw11=0x10001))
        assert admin.complete() == 102
        second = Queue(client, 2, SECOND_IO_SQ, IO_CQ)
        io.submit(command(0x02, 7, 1, DATA + 0x1000, cdw12=7))
        second.submit(command(0x02, 8, 1, DATA + 0x2000, cdw12=7))
        assert {io.complete(), io.complete()} == {7, 8}
        assert client.read(DATA + 0x1000, 8192) == pattern * 2
        for sqid in (2, 1):
            admin.submit(command(0x00, 103 + sqid, cdw10=sqid))
            assert admin.complete() == 103 + sqid
        admin.submit(command(0x04, 106, cdw10=1))
        assert admin.complete() == 106
        client.writel(BAR + 0x14, 0)
        assert client.readl(BAR + 0x1C) & 3 == 0


def exercise_workers(client, count, queue_thread=False):
    admin = start_controller(client)
    status_register = nvme_slot(client) + 4

    def wait_irq(asserted):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if bool(client.readl(status_register) & (1 << 19)) == asserted:
                return
        raise RuntimeError(f"Timed out waiting for INTx asserted={asserted}")

    def create_queue(sqid, cqid, base):
        flags = (ENTRIES - 1) << 16
        if sqid == cqid:
            admin.submit(command(0x05, 100 + cqid, prp=base + 0x1000,
                                 cdw10=flags | cqid, cdw11=3 if queue_thread else 1))
            assert admin.complete() == 100 + cqid
        admin.submit(command(0x01, 110 + sqid, prp=base,
                             cdw10=flags | sqid, cdw11=(cqid << 16) | 1))
        assert admin.complete() == 110 + sqid
        return Queue(client, sqid, base, base + 0x1000)

    queues = [create_queue(qid, qid, 0x41010000 + qid * 0x2000)
              for qid in range(1, count + 1)]
    for index, queue in enumerate(queues):
        lba = index * 8
        pattern = bytes([index + 1]) * 4096
        client.write(DATA, pattern)
        if queue_thread:
            wait_irq(False)
        queue.submit(command(0x01, 1, 1, DATA, cdw10=lba, cdw12=7 | (1 << 30)))
        if queue_thread:
            wait_irq(True)
        assert queue.complete() == 1
        if queue_thread:
            wait_irq(False)
        queue.submit(command(0x00, 2, 1))
        assert queue.complete() == 2
        queue.submit(command(0x02, 3, 1, DATA + 0x1000, cdw10=lba, cdw12=7))
        assert queue.complete() == 3
        assert client.read(DATA + 0x1000, 4096) == pattern

    shared = create_queue(count + 1, 1, 0x4101C000)
    shared.submit(command(0x02, 4, 1, DATA + 0x1000, cdw12=7))
    assert queues[0].complete() == 4
    assert client.read(DATA + 0x1000, 4096) == bytes([1]) * 4096

    # Ring every SQ before consuming any completion.
    for index, queue in enumerate(queues):
        queue.submit(command(0x02, 5, 1, 0x41030000 + index * 0x1000,
                             cdw10=index * 8, cdw12=7))
    if queue_thread:
        admin.submit(command(0x0A, 115, cdw10=7))  # Get Features, Number of Queues
        assert admin.complete() == 115
    for index, queue in enumerate(queues):
        assert queue.complete() == 5
        assert client.read(0x41030000 + index * 0x1000, 4096) == bytes([index + 1]) * 4096

    for sqid in reversed(range(1, count + 2)):
        admin.submit(command(0x00, 120 + sqid, cdw10=sqid))
        assert admin.complete() == 120 + sqid
    for cqid in range(1, count + 1):
        admin.submit(command(0x04, 130 + cqid, cdw10=cqid))
        assert admin.complete() == 130 + cqid
    queue = create_queue(1, 1, 0x41028000)
    queue.submit(command(0x02, 6, 1, DATA, cdw12=7))
    client.writel(BAR + 0x14, 0)
    assert client.readl(BAR + 0x1C) & 3 == 0
    client.write(ADMIN_CQ, bytes(ENTRIES * 16))
    admin = start_controller(client)
    admin.submit(command(0x06, 140, prp=DATA, cdw10=1))
    assert admin.complete() == 140


def check_worker_trace(log, count, queue_thread=False):
    tids = [int(tid) for tid in re.findall(r"aurora_blk_aio_worker tid (\d+)", log)]
    expected_per_queue = 4  # Write, FUA flush, explicit Flush, read.
    sequential_end = count * expected_per_queue
    assert len(tids) >= sequential_end + 1 + count, log
    owners = tids[:sequential_end:expected_per_queue]
    assert len(set(owners)) == count, log
    for index, owner in enumerate(owners):
        begin = index * expected_per_queue
        assert tids[begin:begin + expected_per_queue] == [owner] * expected_per_queue, log
    assert tids[sequential_end] == owners[0], log
    assert set(tids[sequential_end + 1:sequential_end + 1 + count]) == set(owners), log
    if queue_thread:
        sq = re.findall(r"aurora_nvme_queue_sq sq (\d+) tid (\d+)", log)
        cq = re.findall(r"aurora_nvme_queue_cq cq (\d+) tid (\d+)", log)
        assert {int(qid) for qid, _ in sq} == set(range(1, count + 2)), log
        assert {int(qid) for qid, _ in cq} == set(range(1, count + 1)), log
        queue_owners = {int(tid) for _, tid in sq + cq}
        assert len(queue_owners) == 1 and queue_owners.isdisjoint(owners), log


def check(serial, engine, enabled, fua=False, iothread=False, workers=None, queue_thread=False):
    args = [engine, "-no-user-config", "-nodefaults", "-M",
            "virt,highmem=off,gic-version=3,its=on", "-accel", "henge",
            "-cpu", "cortex-a53", "-m", "64", "-S", "-display", "none",
            "-monitor", "none", "-serial", "none", "-qtest", "stdio",
            "-qtest-log", "/dev/null", "-trace", "enable=aurora_nvme_cq_inline"]
    nvme = f"nvme,drive=nvm,serial=cqtest,aurora-cq-inline={enabled}"
    if workers:
        for index in range(workers):
            args += ["-object", f"iothread,id=nvmeio{index},poll-max-ns=0"]
            prop = "iothread" if index == 0 else f"aurora-iothread{index + 1}"
            nvme += f",{prop}=nvmeio{index}"
        nvme += f",max_ioqpairs={workers + 1}"
        args += ["-trace", "enable=aurora_blk_aio_worker"]
        if queue_thread:
            args += ["-object", "iothread,id=nvmequeue,poll-max-ns=0",
                     "-trace", "enable=aurora_nvme_queue_*"]
            nvme += ",aurora-queue-iothread=nvmequeue"
    elif iothread:
        args += ["-object", "iothread,id=nvmeio0,poll-max-ns=0"]
        nvme += ",iothread=nvmeio0,max_ioqpairs=4"
    args += ["-device", nvme]
    if fua:
        args += ["-trace", "enable=aurora_nvme_fua_flush"]
    remote = ('set -e; disk=$(mktemp /data/local/tmp/aurora-cq-test.XXXXXXXX); '
              'trap \'rm -f "$disk"\' EXIT; truncate -s 8M "$disk"; '
              + "timeout -k 1 12 " + shlex.join(args) +
              ' -drive "file=$disk,format=raw,if=none,id=nvm,cache=writeback"')
    with subprocess.Popen(["adb", "-s", serial, "shell", "-T", remote], text=True,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as proc:
        try:
            if workers:
                exercise_workers(QTest(proc), workers, queue_thread)
            else:
                exercise(QTest(proc), fua, shared_cq=iothread)
        except Exception as error:
            _, log = proc.communicate(timeout=16)
            raise RuntimeError(f"CQ test {enabled}: {log}") from error
        _, log = proc.communicate(timeout=16)
    if workers:
        check_worker_trace(log, workers, queue_thread)
        print(f"{workers} NVMe workers: distinct CQ assignments, shared CQ, FUA, Flush, deletion and reset passed")
        if queue_thread:
            print("SQ/CQ owner: distinct queue thread and INTx assert/deassert passed")
        return
    for cid in range(1, 5):
        hit = f"aurora_nvme_cq_inline cq 1 cid {cid}\n" in log
        assert hit == (enabled == "on" and not iothread and cid in (1, 3)), log
    if fua:
        assert log.count("aurora_nvme_fua_flush cid 1\n") == 1, log
        if enabled == "on" and not iothread:
            assert log.index("aurora_nvme_fua_flush cid 1\n") < log.index("aurora_nvme_cq_inline cq 1 cid 1\n"), log
    print(f"CQ inline {enabled}: 4 KiB read/write, flush, 8 KiB fallback and queue wrap passed")
    if iothread:
        print("IOThread: two SQs sharing a CQ, queue deletion and controller reset passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("serial")
    parser.add_argument("engine", help="device path of the standalone test engine")
    parser.add_argument("--fua", action="store_true", help="verify FUA flush dispatch before write completion")
    parser.add_argument("--iothread", action="store_true", help="test shared CQ on the dedicated IOThread")
    parser.add_argument("--workers", type=int, choices=(2, 4), help="verify CQ-based block I/O distribution")
    parser.add_argument("--queue-thread", action="store_true", help="verify the separate SQ/CQ owner")
    args = parser.parse_args()
    if args.queue_thread and not args.workers:
        parser.error("--queue-thread requires --workers")
    if args.workers:
        check(args.serial, args.engine, "off", workers=args.workers, queue_thread=args.queue_thread)
    else:
        check(args.serial, args.engine, "off", args.fua, args.iothread)
        check(args.serial, args.engine, "on", args.fua, args.iothread)
