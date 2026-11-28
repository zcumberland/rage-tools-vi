#!/usr/bin/env python3
"""Sort every unclassified range by what surrounds it in the stream index.

Records longer than 64 KiB are stored as pages that are zlib streams or, when a
page does not compress, raw. If that holds for every kind of resource, a raw page
shows up in the index as an `unclassified` range that directly follows a zlib
stream decoding to exactly 64 KiB. This reads the indexes only (no archive) and
puts each unclassified range into one context:

  after_full_page    the previous classified range is a zlib stream of exactly
                     65,536 decoded bytes (ignoring a zero run in between)
  after_short_stream the previous one is a zlib stream that decodes to less
  after_other        the previous one is not a zlib stream (front, trailer, ...)

and, separately, records whether the range is long enough to hold at least one
whole 64 KiB page. Ranges already covered by a side index (`<name>-*.tsv`) are
subtracted first, so the audio, video and verified raw-page bytes are not counted.

    python3 tools/unclassified_context.py
    python3 tools/unclassified_context.py --out handoff/unclassified-context.tsv

This is a measurement of where the unclassified bytes sit. It does not show that
a range is a raw page: only a per-resource check can, as `CHKS` does for `PSIN`.
"""

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX = ROOT / "output" / "index"
PAGE = 65536


def load(path):
    with path.open(encoding="utf-8", newline="") as handle:
        return sorted((int(row["start"], 16), int(row["end"], 16), row["kind"],
                       int(row.get("decoded_bytes") or 0))
                      for row in csv.DictReader(handle, delimiter="\t"))


def subtract(start, end, covered):
    """Yield the parts of [start, end) not inside any sorted `covered` range."""
    cursor = start
    for c_start, c_end in covered:
        if c_end <= cursor:
            continue
        if c_start >= end:
            break
        if c_start > cursor:
            yield cursor, c_start
        cursor = max(cursor, c_end)
        if cursor >= end:
            return
    if cursor < end:
        yield cursor, end


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--index-dir", type=Path, default=INDEX)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()

    mains = sorted(path for path in args.index_dir.glob("*.tsv")
                   if not ("-" in path.stem
                           and (args.index_dir / f"{path.stem.split('-', 1)[0]}.tsv").is_file()))
    header = ("archive\tsize\tunclassified\tafter_full_page\tafter_short_stream\tafter_other"
              "\tat_least_one_page\tranges")
    lines = [header]
    totals = [0] * 7
    for path in mains:
        name = path.stem
        rows = load(path)
        size = max(end for _s, end, _k, _d in rows)
        covered = []
        for side in sorted(args.index_dir.glob(f"{name}-*.tsv")):
            covered.extend((start, end) for start, end, kind, _d in load(side)
                           if kind != "unclassified")
        covered.sort()
        counts = {"after_full_page": 0, "after_short_stream": 0, "after_other": 0}
        unclassified = whole_pages = ranges = 0
        previous = None  # the last classified range that is not a zero run
        for start, end, kind, decoded in rows:
            if kind == "unclassified":
                for part_start, part_end in subtract(start, end, covered):
                    length = part_end - part_start
                    ranges += 1
                    unclassified += length
                    if previous and previous[0] == "zlib":
                        context = ("after_full_page" if previous[1] == PAGE
                                   else "after_short_stream")
                    else:
                        context = "after_other"
                    counts[context] += length
                    if length >= PAGE:
                        whole_pages += length
            elif kind != "zero_run":
                previous = (kind, decoded)
        values = [size, unclassified, counts["after_full_page"], counts["after_short_stream"],
                  counts["after_other"], whole_pages, ranges]
        totals = [a + b for a, b in zip(totals, values)]
        lines.append(name + "\t" + "\t".join(str(value) for value in values))
    lines.append("total\t" + "\t".join(str(value) for value in totals))
    print("\n".join(lines))
    if args.out:
        args.out.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
