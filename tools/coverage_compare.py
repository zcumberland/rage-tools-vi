#!/usr/bin/env python3
"""Compare freshly built stream indexes with the committed coverage table.

`handoff/index-coverage.tsv` records, per archive, its size and the bytes the main
index classifies (`main_classified`: every range that is not `unclassified`). This
recomputes both from `output/index/<archive>.tsv` and prints one row per archive,
so the published numbers can be confirmed on another machine without rewriting
anything.

    python3 tools/coverage_compare.py
    python3 tools/coverage_compare.py --index-dir output/index

Only the main index is compared. `merged_classified`, which the README uses, also
needs the audio and video side indexes; an archive with a side index is marked.
Exit status 0 when every archive that has a fresh index matches exactly.
"""

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMMITTED = ROOT / "handoff" / "index-coverage.tsv"


def measure(path):
    size = classified = 0
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle, delimiter="\t"):
            start, end = int(row["start"], 16), int(row["end"], 16)
            size = max(size, end)
            if row["kind"] != "unclassified":
                classified += end - start
    return size, classified


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--index-dir", type=Path, default=ROOT / "output" / "index")
    args = parser.parse_args()

    with COMMITTED.open(encoding="utf-8", newline="") as handle:
        committed = list(csv.DictReader(handle, delimiter="\t"))

    print("archive\tcommitted_size\tmeasured_size\tcommitted_classified"
          "\tmeasured_classified\tdifference\tside_index\tresult")
    status = 0
    counts = {"match": 0, "differs": 0, "missing": 0}
    for row in committed:
        name = row["archive"]
        path = args.index_dir / f"{name}.tsv"
        side = row["sides"] if row["sides"] != "-" else ""
        if not path.is_file():
            counts["missing"] += 1
            print(f"{name}\t{row['size']}\t\t{row['main_classified']}\t\t\t{side}\tno fresh index")
            continue
        size, classified = measure(path)
        same = size == int(row["size"]) and classified == int(row["main_classified"])
        counts["match" if same else "differs"] += 1
        if not same:
            status = 1
        print(f"{name}\t{row['size']}\t{size}\t{row['main_classified']}\t{classified}\t"
              f"{classified - int(row['main_classified'])}\t{side}\t"
              f"{'match' if same else 'DIFFERS'}")
    print()
    for key, value in counts.items():
        print(f"{key}\t{value}")
    return status


if __name__ == "__main__":
    sys.exit(main())
