#!/usr/bin/env python3
"""Side index of the raw-stored pages of multi-page `PSIN` records.

A record longer than 64 KiB is stored as pages; a page that did not compress, and
sometimes the short last page, is stored raw. The main stream index reports those
bytes as `unclassified`. This writes `output/index/<archive>-psin.tsv` listing them,
in the same shape as the audio and video side indexes, so `index_coverage.py`
counts them.

Only pages of a record whose `CHKS` size word and checksum verify are listed
(`script_meta.join_pages`). The scan decompresses only streams the index says
decode to exactly 64 KiB, so it does not read the whole archive.

    python3 tools/psin_raw_index.py data.rpf --index output/index/data.tsv
    python3 tools/psin_raw_index.py data.rpf --index output/index/data.tsv \\
        --out output/index/data-psin.tsv

Prints the number of multi-page records, how many verify, and the raw bytes found.
"""

import argparse
import csv
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import script_meta as sm


UNVERIFIED = []  # first-page offsets of the records the last scan could not verify


def scan(archive, index):
    """Return (records, verified, spans) for the archive's multi-page records."""
    with index.open(encoding="utf-8", newline="") as handle:
        rows = [(int(row["start"], 16), int(row["end"], 16), int(row["decoded_bytes"] or 0))
                for row in csv.DictReader(handle, delimiter="\t") if row["kind"] == "zlib"]
    ends = {start: end for start, end, _decoded in rows}
    records = verified = 0
    spans = []
    del UNVERIFIED[:]
    with archive.open("rb") as handle:
        for start, end, decoded in sorted(rows):
            if decoded != sm.PAGE:
                continue
            handle.seek(start)
            try:
                body = zlib.decompress(handle.read(end - start))
            except zlib.error:
                continue
            if not body.startswith(b"PSIN"):
                continue
            records += 1
            found = []
            joined, _pages = sm.join_pages(handle, ends, end, body, found)
            if sm.chks_ok(joined):
                verified += 1
                spans.extend(found)
            else:
                UNVERIFIED.append(start)
    return records, verified, sorted(set(spans), key=lambda span: span[1])


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()

    records, verified, spans = scan(args.archive, args.index)
    pages = sum(1 for kind, _s, _e in spans if kind == "raw")
    tails = sum(1 for kind, _s, _e in spans if kind == "raw-tail")
    total = sum(end - start for _kind, start, end in spans)
    print("field\tcount")
    print(f"multi_page_records\t{records}")
    print(f"verified\t{verified}")
    print(f"raw_pages\t{pages}")
    print(f"raw_tails\t{tails}")
    print(f"raw_bytes\t{total}")
    for start in UNVERIFIED[:20]:
        print(f"UNVERIFIED first page at 0x{start:x}")
    if args.out:
        with args.out.open("w", encoding="utf-8", newline="\n") as out:
            out.write("kind\tstart\tend\tstored_bytes\n")
            for kind, start, end in spans:
                label = "psin_raw_page" if kind == "raw" else "psin_raw_tail"
                out.write(f"{label}\t0x{start:x}\t0x{end:x}\t{end - start}\n")
    return 0 if records == verified else 1


if __name__ == "__main__":
    sys.exit(main())
