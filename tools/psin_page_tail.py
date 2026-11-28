#!/usr/bin/env python3
"""Report how the pages of multi-page `PSIN` records are stored.

A record longer than 64 KiB is written as 64 KiB pages, each starting at a
16-aligned offset. `script_meta.join_pages` reassembles them and keeps the result
only when the record's `CHKS` size word and checksum verify. A page is one of:

  zlib      a zlib stream (the usual case)
  raw       64 KiB stored uncompressed, when the page did not compress
  raw-tail  the last, short page stored uncompressed, ending in the trailer

This walks every record whose first page is exactly 64 KiB and counts the layouts,
so "every long record reassembles" is a measured statement and the pages that do
not are listed by offset.

    python3 tools/psin_page_tail.py data.rpf --index output/index/data.tsv
    python3 tools/psin_page_tail.py levels.rpf --index output/index/levels.tsv --limit 500

Exit status 0 when every such record verifies.
"""

import argparse
import csv
import sys
import zlib
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import script_meta as sm


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=0,
                        help="stop after this many multi-page records")
    args = parser.parse_args()

    with args.index.open(encoding="utf-8", newline="") as handle:
        ranges = sorted((int(row["start"], 16), int(row["end"], 16))
                        for row in csv.DictReader(handle, delimiter="\t")
                        if row["kind"] == "zlib")
    ends = dict(ranges)

    records = verified = 0
    layouts = Counter()
    page_kinds = Counter()
    largest = (0, 0)
    unjoined = []
    with args.archive.open("rb") as handle:
        for start, end in ranges:
            handle.seek(start)
            try:
                body = zlib.decompress(handle.read(end - start))
            except zlib.error:
                continue
            if len(body) != sm.PAGE or not body.startswith(b"PSIN"):
                continue
            records += 1
            joined, pages = sm.join_pages(handle, ends, end, body)
            if sm.chks_ok(joined):
                verified += 1
                page_kinds.update(pages)
                shape = "zlib only"
                if "raw" in pages and "raw-tail" in pages:
                    shape = "raw page and raw tail"
                elif "raw" in pages:
                    shape = "raw page"
                elif "raw-tail" in pages:
                    shape = "raw tail"
                layouts[shape] += 1
                largest = max(largest, (len(joined), len(pages)))
            else:
                unjoined.append(start)
            if args.limit and records >= args.limit:
                break

    print("field\tcount")
    print(f"multi_page_records\t{records}")
    print(f"verified\t{verified}")
    print(f"unjoined\t{len(unjoined)}")
    for shape, count in sorted(layouts.items()):
        print(f"layout: {shape}\t{count}")
    for kind, count in sorted(page_kinds.items()):
        print(f"pages: {kind}\t{count}")
    print(f"largest_record_bytes\t{largest[0]}")
    print(f"largest_record_pages\t{largest[1]}")
    for start in unjoined[:20]:
        print(f"UNJOINED page at 0x{start:x}")
    return 0 if records == verified else 1


if __name__ == "__main__":
    sys.exit(main())
