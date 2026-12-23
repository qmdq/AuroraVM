"""Offline validation tests; no real QEMU binary or app assets are modified."""
import importlib.util
from pathlib import Path
import struct
import unittest

spec = importlib.util.spec_from_file_location("installer", Path(__file__).with_name("install-aurora-native.py"))
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


def image(flags=5, alignment=16384, entry=128):
    data = bytearray(256)
    data[:6] = b"\x7fELF\x02\x01"
    struct.pack_into("<HHIQQQ", data, 16, 3, 183, 1, entry, 64, 0)
    struct.pack_into("<HHH", data, 52, 64, 56, 1)
    struct.pack_into("<II6Q", data, 64, 1, flags, 0, 0, 0, 256, 256, alignment)
    return data


class ElfTests(unittest.TestCase):
    def test_compatible_header(self):
        installer.validate_elf(image())

    def test_static_archive(self):
        with self.assertRaises(ValueError):
            installer.validate_elf(b"!<arch>\n" + b" " * 256)

    def test_writable_executable(self):
        with self.assertRaises(ValueError):
            installer.validate_elf(image(flags=7))

    def test_alignment(self):
        for alignment in (4096, 32769):
            with self.assertRaises(ValueError):
                installer.validate_elf(image(alignment=alignment))

    def test_entry_outside_load(self):
        with self.assertRaises(ValueError):
            installer.validate_elf(image(entry=1024))

    def test_truncated(self):
        with self.assertRaises(ValueError):
            installer.validate_elf(image()[:120])


if __name__ == "__main__":
    unittest.main()
