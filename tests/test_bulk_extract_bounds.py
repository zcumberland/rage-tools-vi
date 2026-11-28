"""Bulk extraction regressions using generated zlib streams only.

    python3 tests/test_bulk_extract_bounds.py
"""

import hashlib
import sys
import tempfile
import tracemalloc
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import bulk_extract


class BulkExtractBoundsTests(unittest.TestCase):
    def extract(self, payload, expected, outdir):
        packed = zlib.compress(payload)
        prefix = b"synthetic-prefix"
        with patch.object(bulk_extract, "MM", prefix + packed + b"suffix"):
            return bulk_extract.extract_one(
                (len(prefix), len(prefix) + len(packed), expected, outdir))

    def test_exact_decoded_length_writes_content_and_digest(self):
        payload = b"synthetic-content" * 50
        with tempfile.TemporaryDirectory() as tmp:
            result = self.extract(payload, len(payload), tmp)
            self.assertEqual(result[2], len(zlib.compress(payload)))
            self.assertEqual(result[3], len(payload))
            self.assertEqual(result[4], hashlib.sha256(payload).hexdigest())
            self.assertEqual(Path(result[5]).read_bytes(), payload)

    def test_zero_expected_length_preserves_unknown_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self.extract(b"unknown length", 0, tmp)
            self.assertEqual(Path(result[5]).read_bytes(), b"unknown length")

    def test_smaller_and_larger_lengths_are_rejected_before_writing(self):
        for expected in (3, 40):
            with self.subTest(expected=expected), tempfile.TemporaryDirectory() as tmp:
                with self.assertRaises(ValueError):
                    self.extract(b"synthetic-content", expected, tmp)
                self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_large_expansion_stays_bounded_by_indexed_length(self):
        packed = zlib.compress(b"x" * (8 << 20))
        with tempfile.TemporaryDirectory() as tmp, patch.object(bulk_extract, "MM", packed):
            tracemalloc.start()
            try:
                with self.assertRaises(ValueError):
                    bulk_extract.extract_one((0, len(packed), 16, tmp))
                _, peak = tracemalloc.get_traced_memory()
            finally:
                tracemalloc.stop()
            self.assertLess(peak, 512 << 10)
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_truncated_stream_is_rejected_before_writing(self):
        payload = b"synthetic-content"
        packed = zlib.compress(payload)[:-1]
        with tempfile.TemporaryDirectory() as tmp, patch.object(bulk_extract, "MM", packed):
            with self.assertRaises((ValueError, zlib.error)):
                bulk_extract.extract_one((0, len(packed), len(payload), tmp))
            self.assertEqual(list(Path(tmp).iterdir()), [])


class BulkExtractRejectPolicyTests(unittest.TestCase):
    """A rejected stream is counted, listed and skipped; the batch continues."""

    PAYLOADS = [b"first-stream" * 20, b"second-stream" * 30, b"third-stream" * 40]

    def build(self, tmp, declared):
        tmp = Path(tmp)
        blob, rows = b"", ["archive\tkind\tstart\tend\tdecoded_bytes"]
        for payload, size in zip(self.PAYLOADS, declared):
            packed = zlib.compress(payload)
            rows.append(f"synthetic\tzlib\t0x{len(blob):x}\t0x{len(blob) + len(packed):x}\t{size}")
            blob += packed
        (tmp / "archive.bin").write_bytes(blob)
        (tmp / "index.tsv").write_text("\n".join(rows) + "\n", encoding="utf-8")
        return [str(tmp / "archive.bin"), str(tmp / "index.tsv"), str(tmp / "out"),
                "--workers", "2"]

    def table(self, path):
        lines = path.read_text(encoding="utf-8").splitlines()
        return [line.split("\t") for line in lines[1:]]

    def run_main(self, argv):
        with patch("sys.stdout"), patch("sys.stderr"):
            return bulk_extract.main(argv)

    def test_clean_run_exits_zero_without_rejects_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            argv = self.build(tmp, [len(p) for p in self.PAYLOADS])
            self.assertEqual(self.run_main(argv), 0)
            out = Path(tmp) / "out"
            self.assertEqual(len(self.table(out / "manifest.tsv")), 3)
            self.assertFalse((out / "manifest.rejects.tsv").exists())

    def test_bad_length_is_skipped_listed_and_signalled(self):
        with tempfile.TemporaryDirectory() as tmp:
            sizes = [len(p) for p in self.PAYLOADS]
            sizes[1] = 7
            argv = self.build(tmp, sizes)
            self.assertEqual(self.run_main(argv), 1)
            out = Path(tmp) / "out"
            manifest = self.table(out / "manifest.tsv")
            rejects = self.table(out / "manifest.rejects.tsv")
            self.assertEqual(len(manifest), 2)
            self.assertEqual(len(rejects), 1)
            self.assertEqual(rejects[0][3], "7")
            self.assertNotIn(rejects[0][0], [row[0] for row in manifest])
            self.assertEqual(len(list(out.rglob("*.bin"))), 2)

    def test_corrupt_stream_of_unknown_length_is_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            argv = self.build(tmp, [0, 0, 0])
            archive = Path(argv[0])
            data = bytearray(archive.read_bytes())
            data[0] ^= 0xFF  # break the first stream's zlib header
            archive.write_bytes(bytes(data))
            self.assertEqual(self.run_main(argv), 1)
            out = Path(tmp) / "out"
            self.assertEqual(len(self.table(out / "manifest.tsv")), 2)
            self.assertEqual(self.table(out / "manifest.rejects.tsv")[0][0], "0x0")

    def test_fail_fast_stops_the_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            sizes = [len(p) for p in self.PAYLOADS]
            sizes[0] = 7
            argv = self.build(tmp, sizes) + ["--fail-fast"]
            with self.assertRaises(ValueError):
                self.run_main(argv)
            self.assertFalse((Path(tmp) / "out" / "manifest.rejects.tsv").exists())

    def test_stale_rejects_table_is_removed_by_a_clean_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            sizes = [len(p) for p in self.PAYLOADS]
            argv = self.build(tmp, [sizes[0], 7, sizes[2]])
            self.assertEqual(self.run_main(argv), 1)
            self.build(tmp, sizes)
            self.assertEqual(self.run_main(argv), 0)
            self.assertFalse((Path(tmp) / "out" / "manifest.rejects.tsv").exists())


if __name__ == "__main__":
    unittest.main()
