"""`cipher_blocks` on synthetic data only.

    python3 tests/test_cipher_blocks.py
"""

import random
import sys
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import cipher_blocks


def layout(bodies):
    """Place each body at the next `page + 0x10`, zero-filled in between."""
    out = bytearray()
    for body in bodies:
        out += bytes(-len(out) % cipher_blocks.PAGE) + bytes(cipher_blocks.LEAD)
        out += body
    return bytes(out) + bytes(64)


def texts(count, rng):
    words = [b"alpha", b"bravo", b"charlie", b"delta", b"echo", b"foxtrot"]
    return [zlib.compress(b" ".join(rng.choice(words) for _ in range(400)), 9)
            for _ in range(count)]


class CipherBlocks(unittest.TestCase):
    def test_split_reports_archive_offsets(self):
        data = bytes(32) + b"\x01" * 8 + bytes(32) + b"\x02" * 4
        self.assertEqual(cipher_blocks.split(data, 0x100), [(0x120, 0x128), (0x148, 0x14c)])

    def test_keystream_classes_are_counted(self):
        rng = random.Random(7)
        keys = [bytes(rng.randrange(1, 256) for _ in range(4096)) for _ in range(3)]
        bodies = []
        for index, plain in enumerate(texts(30, rng)):
            key = keys[index % 3]
            bodies.append(bytes((a ^ b) or 1 for a, b in zip(plain, key)))
        result = cipher_blocks.measure(layout(bodies), 0)
        self.assertEqual(result["blocks"], 30)
        self.assertEqual(result["prefix_classes"], 3)
        self.assertEqual(result["third_byte_pairs"], 27)
        self.assertGreaterEqual(result["third_byte_low3_in_0_1"], 25)

    def test_unrelated_blocks_form_no_classes(self):
        rng = random.Random(11)
        bodies = [bytes(rng.randrange(1, 256) for _ in range(256)) for _ in range(30)]
        result = cipher_blocks.measure(layout(bodies), 0)
        self.assertGreaterEqual(result["prefix_classes"], 29)

    def test_ecb_style_repeats_are_counted(self):
        block = bytes(range(1, 17))
        result = cipher_blocks.measure(layout([block * 8]), 0)
        self.assertEqual(result["aligned_16_in_repeats"], 8)


if __name__ == "__main__":
    unittest.main()
