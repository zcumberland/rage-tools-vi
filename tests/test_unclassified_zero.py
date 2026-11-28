"""Zero-run labelling inside a residual range, on synthetic bytes only.

    python3 tests/test_unclassified_zero.py
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import unclassified_zero as uz


class ZeroRuns(unittest.TestCase):
    def test_leading_and_trailing_runs_of_any_length(self):
        data = bytes(3) + b"\x07" * 10 + bytes(5)
        self.assertEqual(uz.zero_runs(data, 0x100), [(0x100, 0x103), (0x10d, 0x112)])

    def test_short_interior_run_is_content(self):
        data = b"\x01" + bytes(100) + b"\x02"
        self.assertEqual(uz.zero_runs(data, 0), [])

    def test_long_interior_run_is_labelled(self):
        data = b"\x01" + bytes(4096) + b"\x02"
        self.assertEqual(uz.zero_runs(data, 0), [(1, 4097)])

    def test_threshold_is_adjustable(self):
        data = b"\x01" + bytes(16) + b"\x02"
        self.assertEqual(uz.zero_runs(data, 0, min_run=16), [(1, 17)])

    def test_all_zero_range_is_one_run(self):
        self.assertEqual(uz.zero_runs(bytes(40), 8), [(8, 48)])

    def test_no_zeros(self):
        self.assertEqual(uz.zero_runs(b"\x09" * 32, 0), [])


if __name__ == "__main__":
    unittest.main()
