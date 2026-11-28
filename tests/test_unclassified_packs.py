"""Pack front regions inside a residual range, on synthetic headers only.

    python3 tests/test_unclassified_packs.py
"""

import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import unclassified_packs as up


def front(size=0x200, block=0x1c0, count=4, p3=2, p4=16, p5=3, p6=1, p8=1):
    """A front region whose header closes on itself."""
    header = bytearray(0x60)
    header[:4] = up.MAGIC
    struct.pack_into("<3I", header, 4, size, block, 0x40)
    struct.pack_into("<H", header, 0x1A, p3)
    struct.pack_into("<I", header, 0x1C, p4)
    struct.pack_into("<2H", header, 0x20, p5, p6)
    struct.pack_into("<I", header, 0x24, count)
    header[0x2C] = p8
    return bytes(header) + b"\x55" * (size - 0x60)


class Fronts(unittest.TestCase):
    def test_front_is_found_at_its_archive_offset(self):
        data = bytes(48) + front() + b"\x99" * 100
        self.assertEqual(up.fronts(data, 0x1000), [(0x1030, 0x1230)])

    def test_two_fronts_in_one_range(self):
        data = front() + bytes(32) + front(size=0x300, block=0x2c0)
        self.assertEqual(up.fronts(data, 0), [(0, 0x200), (0x220, 0x520)])

    def test_front_running_past_the_range_is_rejected(self):
        self.assertEqual(up.fronts(front()[:0x1f0], 0), [])

    def test_magic_inside_a_front_is_not_a_second_pack(self):
        data = bytearray(front())
        data[0x100:0x104] = up.MAGIC
        self.assertEqual(up.fronts(bytes(data), 0), [(0, 0x200)])

    def test_inconsistent_header_is_rejected(self):
        # the computed sections would end after buffer B starts
        self.assertEqual(up.fronts(front(count=4096, p8=4), 0), [])

    def test_bare_magic_is_rejected(self):
        self.assertEqual(up.fronts(up.MAGIC + bytes(0x200), 0), [])


if __name__ == "__main__":
    unittest.main()
