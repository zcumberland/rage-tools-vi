"""Bink2 frame-table check on synthetic containers only.

    python3 tests/test_bink_frames.py
"""

import io
import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import bink_frames


def container(sizes, tracks=0, keyframes=(0,), largest=None, payload=None, frames2=None):
    """A Bink2-shaped container whose frames have the given sizes."""
    table_end = 0x30 + 12 * tracks + 4 * (len(sizes) + 1)
    offsets = [table_end]
    for size in sizes:
        offsets.append(offsets[-1] + size)
    words = [offset | (1 if index in keyframes else 0)
             for index, offset in enumerate(offsets)]
    total = offsets[-1]
    head = b"KB2n" + struct.pack(
        "<11I", total - 8 if payload is None else payload, len(sizes),
        max(sizes) if largest is None else largest,
        len(sizes) if frames2 is None else frames2,
        1280, 720, 30, 1, 0, tracks, 0)
    body = head + bytes(12 * tracks) + struct.pack(f"<{len(words)}I", *words)
    return body + bytes(total - len(body))


class FrameTable(unittest.TestCase):
    def run_check(self, data, lead=0):
        return bink_frames.check(io.BytesIO(bytes(lead) + data), lead)

    def test_valid_container_passes(self):
        fields, error = self.run_check(container([40, 12, 64, 8], keyframes=(0, 2)))
        self.assertIsNone(error)
        self.assertEqual((fields["frames"], fields["keyframes"]), (4, 2))

    def test_offsets_are_relative_to_the_container(self):
        fields, error = self.run_check(container([16, 32], tracks=2), lead=0x800)
        self.assertIsNone(error)
        self.assertEqual(fields["tracks"], 2)

    def test_wrong_largest_frame_fails(self):
        _fields, error = self.run_check(container([40, 12], largest=41))
        self.assertEqual(error, "largest frame differs")

    def test_wrong_payload_fails(self):
        _fields, error = self.run_check(container([40, 12], payload=4))
        self.assertEqual(error, "last offset is not the container end")

    def test_disagreeing_frame_counts_fail(self):
        _fields, error = self.run_check(container([40, 12], frames2=3))
        self.assertEqual(error, "frame counts differ")

    def test_wrong_track_count_misplaces_the_table(self):
        data = bytearray(container([40, 12], tracks=1))
        struct.pack_into("<I", data, 0x28, 0)
        _fields, error = self.run_check(bytes(data))
        self.assertIsNotNone(error)

    def test_non_increasing_offsets_fail(self):
        data = bytearray(container([40, 12, 20]))
        first = struct.unpack_from("<I", data, 0x30)[0] & ~1
        struct.pack_into("<I", data, 0x38, first)
        _fields, error = self.run_check(bytes(data))
        self.assertEqual(error, "offsets not increasing")


if __name__ == "__main__":
    unittest.main()
