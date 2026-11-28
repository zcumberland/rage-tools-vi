"""`CHKS` checksum regressions on synthetic records only.

    python3 tests/test_chks.py
"""

import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import chks_verify


def unsigned_joaat(data, seed):
    value = seed
    for byte in data:
        value = (value + byte) & 0xFFFFFFFF
        value = (value + (value << 10)) & 0xFFFFFFFF
        value ^= value >> 6
    value = (value + (value << 3)) & 0xFFFFFFFF
    value ^= value >> 11
    return (value + (value << 15)) & 0xFFFFFFFF


def record(payload):
    """A body ending in a trailer laid out the way the writer leaves it."""
    body = bytearray(payload + b"CHKS" + struct.pack(">I", 20) + bytes(8) + b"\x7a\x70\x70\x70")
    checksum = chks_verify.signed_joaat(bytes(body))
    struct.pack_into(">II", body, len(body) - 12, len(body), checksum)
    return bytes(body)


class ChksTests(unittest.TestCase):
    def test_ascii_input_equals_the_published_jenkins_value(self):
        self.assertEqual(chks_verify.signed_joaat(b"a", 0), 0xCA2E9442)

    def test_high_bytes_are_sign_extended(self):
        data = bytes([0x80, 0xAA, 0xEE, 0xFF])
        self.assertNotEqual(chks_verify.signed_joaat(data), unsigned_joaat(data, chks_verify.SEED))
        self.assertEqual(chks_verify.signed_joaat(b"plain"),
                         unsigned_joaat(b"plain", chks_verify.SEED))

    def test_trailer_fields_and_round_trip(self):
        body = record(b"PSIN" + bytes([0xAA]) * 60)
        size, stored, version = chks_verify.trailer(body)
        self.assertEqual(size, len(body))
        self.assertEqual(version, 0x7A)
        self.assertEqual(chks_verify.compute(body), stored)

    def test_a_changed_byte_changes_the_checksum(self):
        body = bytearray(record(b"PSIN" + bytes(range(200))))
        _, stored, _ = chks_verify.trailer(bytes(body))
        body[10] ^= 1
        self.assertNotEqual(chks_verify.compute(bytes(body)), stored)

    def test_body_without_trailer_is_reported_as_such(self):
        self.assertIsNone(chks_verify.trailer(b"PSIN" + bytes(64)))
        self.assertIsNone(chks_verify.trailer(b"short"))


if __name__ == "__main__":
    unittest.main()
