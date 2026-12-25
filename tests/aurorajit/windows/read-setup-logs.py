"""Read setup logs through a local read-only QEMU NBD export (no NTFS mount).

Usage: qemu-nbd --read-only --socket=/path/socket --persistent --fork disk.qcow2
       python read-setup-logs.py /path/socket new-log-directory
Requires libnbd bindings and dissect.ntfs.
"""
import argparse
from pathlib import Path
import shutil
import struct
import uuid

import nbd
from dissect.ntfs import NTFS
from dissect.ntfs.exceptions import BrokenIndexError
from dissect.util.stream import AlignedStream


class Partition(AlignedStream):
    def __init__(self, handle, offset, size):
        super().__init__(size, align=65536)
        self.handle = handle
        self.offset = offset

    def _read(self, offset, length):
        return self.handle.pread(length, self.offset + offset)


def find_windows(handle):
    header = handle.pread(512, 512)
    if header[:8] != b"EFI PART":
        raise ValueError("Expected GPT with 512-byte logical sectors")
    entries_lba, count, size = struct.unpack_from("<QII", header, 72)
    if not (0 < count <= 128 and size == 128):
        raise ValueError("Unexpected GPT entry format")
    entries = handle.pread(count * size, entries_lba * 512)
    basic_data = uuid.UUID("ebd0a0a2-b9e5-4433-87c0-68b6b72699c7").bytes_le
    windows = []
    for index in range(count):
        entry = entries[index * size:(index + 1) * size]
        if entry[:16] != basic_data:
            continue
        first, last = struct.unpack_from("<QQ", entry, 32)
        if not (0 < first <= last < handle.get_size() // 512):
            raise ValueError("Invalid partition sector range")
        if handle.pread(512, first * 512)[3:11] != b"NTFS    ":
            continue
        ntfs = NTFS(Partition(handle, first * 512, (last - first + 1) * 512))
        windows.append(ntfs)
    if len(windows) != 1:
        raise ValueError(f"Expected one NTFS system volume, found {len(windows)}")
    return windows[0]


def setup_records(ntfs, names):
    try:
        records = {}
        for name in names:
            try:
                records[name] = ntfs.mft.get("\\" + name)
            except FileNotFoundError:
                pass
        return records
    except BrokenIndexError:
        # Use active MFT records for a diagnostic copy when directory lookup
        # fails. Never run repair or replay the NTFS log on this source.
        print("Directory index lookup failed. Scanning active NTFS records.", flush=True)
    by_path = {name.casefold(): name for name in names}
    basenames = {name.rsplit("\\", 1)[1] for name in by_path}
    records = {}
    for record in ntfs.mft.segments():
        if not int(record.header.Flags) & 1:
            continue
        if not any(filename.casefold() in basenames for filename in record.filenames()):
            continue
        for path in record.full_paths():
            name = by_path.get(path.lstrip("\\").casefold())
            if name is not None:
                records[name] = record
        if len(records) == len(names):
            break
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("socket", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    handle = nbd.NBD()
    handle.connect_unix(str(args.socket))
    try:
        if not handle.is_read_only():
            raise ValueError("The NBD export must be read-only")
        ntfs = find_windows(handle)
        names = (
            r"Windows\Panther\setupact.log", r"Windows\Panther\setuperr.log",
            r"Windows\Panther\UnattendGC\setupact.log", r"Windows\Panther\UnattendGC\setuperr.log",
            r"Windows\System32\Sysprep\Panther\setupact.log",
            r"Windows\System32\Sysprep\Panther\setuperr.log",
            r"Windows\INF\setupapi.dev.log",
            r"Windows\System32\winevt\Logs\Application.evtx",
            r"Windows\System32\winevt\Logs\Setup.evtx",
            r"Windows\System32\winevt\Logs\System.evtx",
            r"Windows\System32\winevt\Logs\Microsoft-Windows-AppModel-Runtime%4Admin.evtx",
            r"Windows\System32\winevt\Logs\Microsoft-Windows-AppReadiness%4Admin.evtx",
            r"Windows\System32\winevt\Logs\Microsoft-Windows-AppXDeploymentServer%4Operational.evtx",
            r"Windows\System32\winevt\Logs\Microsoft-Windows-User Profile Service%4Operational.evtx",
            r"Windows\System32\winevt\Logs\Microsoft-Windows-Winlogon%4Operational.evtx",
        )
        records = setup_records(ntfs, names)
        if not records:
            raise ValueError("No setup logs found on the NTFS volume")
        args.output.mkdir()
        for name, record in records.items():
            output = args.output / name.replace("\\", "-")
            with record.open() as source, output.open("xb") as dest:
                shutil.copyfileobj(source, dest)
            print(output.name, output.stat().st_size)
    finally:
        handle.shutdown()


if __name__ == "__main__":
    main()
