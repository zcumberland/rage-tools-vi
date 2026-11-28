#!/usr/bin/env python3
"""Find `PSIN` records that are stored raw from their first byte.

`psin_raw_index.py` starts from zlib streams, so it cannot see a record whose
first page is stored uncompressed. This reads only the ranges the stream index
reports as `unclassified` and looks for a plain-text `PSIN` at a 16-aligned
archive offset. A hit is a record only if a `CHKS` trailer follows such that

  * the trailer's size word equals the distance from that `PSIN` to the end of
    the trailer, and
  * the checksum over those bytes verifies (`script_meta.chks_ok`).

Only records stored raw and contiguously are found this way; a raw first page
followed by zlib pages is reported as a candidate, not as a record.

    python3 tools/psin_raw_records.py data.rpf --index output/index/data.tsv
    python3 tools/psin_raw_records.py data.rpf --index output/index/data.tsv \\
        --out output/index/data-psinraw.tsv

Prints the unclassified bytes read, the aligned `PSIN` candidates and the records
that verify.
"""

import argparse
import csv
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import script_meta as sm

LOOKAHEAD = 64 << 20  # a raw record longer than this is not searched for


def records_in(handle, start, end, limit):
    """Yield (offset, length, verified) for aligned `PSIN` hits in [start, end)."""
    handle.seek(start)
    data = handle.read(end - start)
    position = data.find(b"PSIN")
    while position >= 0:
        offset = start + position
        if offset % 16 == 0:
            handle.seek(offset)
            raw = handle.read(min(limit, LOOKAHEAD))
            verified = 0
            marker = raw.find(b"CHKS", 8)
            while marker >= 0:
                length = marker + 20
                if length <= len(raw):
                    chunk, size = struct.unpack_from(">II", raw, marker + 4)
                    if chunk == 20 and size == length and sm.chks_ok(raw[:length]):
                        verified = length
                        break
                marker = raw.find(b"CHKS", marker + 1)
            yield offset, verified
        position = data.find(b"PSIN", position + 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()

    with args.index.open(encoding="utf-8", newline="") as handle:
        ranges = sorted((int(row["start"], 16), int(row["end"], 16))
                        for row in csv.DictReader(handle, delimiter="\t")
                        if row["kind"] == "unclassified")
    size = args.archive.stat().st_size
    scanned = candidates = 0
    found = []
    unverified = []
    with args.archive.open("rb") as handle:
        for start, end in ranges:
            scanned += end - start
            for offset, length in records_in(handle, start, end, size - start):
                candidates += 1
                if length:
                    found.append((offset, offset + length))
                elif len(unverified) < 10:
                    unverified.append(offset)

    print("field\tcount")
    print(f"unclassified_ranges\t{len(ranges)}")
    print(f"unclassified_bytes\t{scanned}")
    print(f"aligned_psin_candidates\t{candidates}")
    print(f"verified_raw_records\t{len(found)}")
    print(f"verified_raw_bytes\t{sum(end - start for start, end in found)}")
    for offset in unverified:
        print(f"UNVERIFIED candidate at 0x{offset:x}")
    if args.out and found:
        with args.out.open("w", encoding="utf-8", newline="\n") as out:
            out.write("kind\tstart\tend\tstored_bytes\n")
            for start, end in found:
                out.write(f"psin_raw_record\t0x{start:x}\t0x{end:x}\t{end - start}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
