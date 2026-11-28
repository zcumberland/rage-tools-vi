"""String-hash helpers behind the script tree decode, on literals only.

    python3 tests/test_script_strings.py
"""

import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import script_string_names
import script_tree


class StringHashTests(unittest.TestCase):
    def test_joaat_known_values(self):
        self.assertEqual(script_tree.joaat("a"), 0xCA2E9442)
        self.assertEqual(script_tree.joaat("true"), 0xB2F35C25)
        self.assertEqual(script_tree.joaat("false"), 0xFE25EF42)
        self.assertEqual(script_tree.joaat("300000"), 0x1FB160F9)

    def test_batch_joaat_equals_scalar(self):
        words = [b"law", b"none", b"region_ambrosia", b"x", b"http://www.w3.org/2001/xmlschema"]
        batch = script_string_names.joaat_batch(words)
        for word in words:
            self.assertEqual(batch[word], script_tree.joaat(word.decode()))

    def test_name_hash_folds_case_and_matches_a_stored_pair(self):
        # joaat 0x11ca4541 and this 64-bit value sit side by side in the records
        self.assertEqual(script_tree.joaat("law"), 0x11CA4541)
        self.assertEqual(script_tree.name_hash64("law"), 0xA91A3CF1D67E551D)
        self.assertEqual(script_tree.name_hash64("LAW"), script_tree.name_hash64("law"))

    def test_tokens_split_and_lower(self):
        found = script_string_names.tokens(b"\x00Vehicles/Car.WFT\x00\x01ab\x00")
        self.assertIn(b"vehicles/car.wft", found)
        self.assertIn(b"vehicles", found)
        self.assertIn(b"car", found)
        self.assertIn(b"wft", found)
        self.assertIn(b"ab", found)

    def test_value_word_conversions(self):
        self.assertEqual(script_tree.as_int(0xFFFFFFFF), -1)
        self.assertEqual(script_tree.as_int(300000), 300000)
        self.assertEqual(script_tree.as_float(struct.unpack("<I", struct.pack("<f", 2.5))[0]), 2.5)


if __name__ == "__main__":
    unittest.main()
