"""The pack-header guard of the audio-bank scan, on synthetic tables only.

    python3 tests/test_adat_guard.py
"""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import adat_index


class Guard(unittest.TestCase):
    def test_header_inside_extent(self):
        self.assertTrue(adat_index.holds_header([0x5000], 0x4000, 0x6000))

    def test_header_at_bank_end_is_outside(self):
        self.assertFalse(adat_index.holds_header([0x6000], 0x4000, 0x6000))

    def test_header_at_bank_start_is_outside(self):
        self.assertFalse(adat_index.holds_header([0x4000], 0x4000, 0x6000))

    def test_no_headers(self):
        self.assertFalse(adat_index.holds_header([], 0, 1 << 40))

    def test_census_table_is_filtered_by_archive_and_skips_the_root(self):
        with tempfile.TemporaryDirectory() as folder:
            table = Path(folder) / "census.tsv"
            table.write_text("archive\toffset\tcount\n"
                             "a.rpf\t0x0\t3\n"
                             "a.rpf\t0x9000\t1\n"
                             "a.rpf\t0x3000\t1\n"
                             "b.rpf\t0x7000\t1\n")
            self.assertEqual(adat_index.pack_headers(table, "a.rpf"), [0x3000, 0x9000])


if __name__ == "__main__":
    unittest.main()
