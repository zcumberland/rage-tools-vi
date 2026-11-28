"""`CHKS` checksum regressions on synthetic records only.

    python3 tests/test_chks.py
"""

import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import chks_verify
import psin_raw_index
import script_meta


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


class StreamJoinTests(unittest.TestCase):
    """`script_meta.streams` joins 64 KiB pages only into a record that verifies."""

    def archive(self, tmp, pieces):
        # every page starts at a 16-aligned offset; a ("raw", bytes) piece is
        # stored as it is and gets no index row, like an unclassified range
        blob, rows = b"", ["kind\tstart\tend\tdecoded_bytes"]
        for piece in pieces:
            blob += bytes(-len(blob) % 16)
            if isinstance(piece, tuple):
                blob += piece[1]
                continue
            packed = zlib.compress(piece)
            rows.append(f"zlib\t0x{len(blob):x}\t0x{len(blob) + len(packed):x}\t{len(piece)}")
            blob += packed
        archive, index = Path(tmp) / "a.bin", Path(tmp) / "a.tsv"
        archive.write_bytes(blob)
        index.write_text("\n".join(rows) + "\n", encoding="utf-8")
        return archive, index

    def filler(self, size, salt):
        return b"PSIN" + bytes((index * 7 + salt) & 0xFF for index in range(size - 4))

    def test_pure_python_check_agrees_with_the_verifier(self):
        body = record(self.filler(5000, 1))
        self.assertTrue(script_meta.chks_ok(body))
        self.assertFalse(script_meta.chks_ok(body[:-1] + b"\x00"))
        self.assertFalse(script_meta.chks_ok(body[:100]))

    def test_three_page_record_is_reassembled(self):
        whole = record(self.filler(150000 - 20, 2))
        pages = [whole[:65536], whole[65536:131072], whole[131072:]]
        with tempfile.TemporaryDirectory() as tmp:
            archive, index = self.archive(tmp, pages)
            bodies = [body for _position, body in script_meta.streams(archive, index)]
        self.assertEqual(bodies, [whole])

    def test_page_followed_by_an_unrelated_record_is_not_joined(self):
        fragment = self.filler(65536, 3)
        other = record(self.filler(3000, 4))
        with tempfile.TemporaryDirectory() as tmp:
            archive, index = self.archive(tmp, [fragment, other])
            bodies = [body for _position, body in script_meta.streams(archive, index)]
        self.assertEqual(bodies, [fragment, other])

    def test_short_last_page_stored_raw_is_joined(self):
        whole = record(self.filler(65536 + 1700 - 20, 5))
        with tempfile.TemporaryDirectory() as tmp:
            archive, index = self.archive(tmp, [whole[:65536], ("raw", whole[65536:])])
            bodies = [body for _position, body in script_meta.streams(archive, index)]
        self.assertEqual(bodies, [whole])

    def test_full_page_stored_raw_in_the_middle_is_joined(self):
        whole = record(self.filler(3 * 65536 + 900 - 20, 6))
        pages = [whole[:65536], ("raw", whole[65536:131072]), whole[131072:196608],
                 whole[196608:]]
        with tempfile.TemporaryDirectory() as tmp:
            archive, index = self.archive(tmp, pages)
            bodies = [body for _position, body in script_meta.streams(archive, index)]
        self.assertEqual(bodies, [whole])

    def test_trailer_straddling_the_page_boundary_is_joined(self):
        # 2 pages + 8 bytes: "CHKS", length and size end page two, the checksum
        # and version byte are an 8-byte raw tail
        whole = record(self.filler(2 * 65536 + 8 - 20, 10))
        pieces = [whole[:65536], whole[65536:131072], ("raw", whole[131072:])]
        with tempfile.TemporaryDirectory() as tmp:
            archive, index = self.archive(tmp, pieces)
            bodies = [body for _position, body in script_meta.streams(archive, index)]
        self.assertEqual(len(whole) - 131072, 8)
        self.assertEqual(bodies, [whole])

    def test_raw_side_index_lists_only_pages_of_verified_records(self):
        good = record(self.filler(2 * 65536 + 900 - 20, 8))
        fragment = self.filler(65536, 9)
        pieces = [good[:65536], ("raw", good[65536:131072]), ("raw", good[131072:]),
                  fragment, ("raw", bytes(range(256)) * 4)]
        with tempfile.TemporaryDirectory() as tmp:
            archive, index = self.archive(tmp, pieces)
            records, verified, spans = psin_raw_index.scan(archive, index)
            data = archive.read_bytes()
        self.assertEqual((records, verified), (2, 1))
        self.assertEqual([kind for kind, _start, _end in spans], ["raw", "raw-tail"])
        self.assertEqual(data[spans[0][1]:spans[0][2]], good[65536:131072])
        self.assertEqual(data[spans[1][1]:spans[1][2]], good[131072:])

    def test_raw_bytes_that_do_not_verify_leave_the_page_alone(self):
        fragment = self.filler(65536, 7)
        junk = bytes(range(256)) * 8 + b"CHKS" + bytes(16)
        with tempfile.TemporaryDirectory() as tmp:
            archive, index = self.archive(tmp, [fragment, ("raw", junk)])
            bodies = [body for _position, body in script_meta.streams(archive, index)]
        self.assertEqual(bodies, [fragment])


if __name__ == "__main__":
    unittest.main()
