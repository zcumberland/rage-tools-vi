#!/usr/bin/env python3
"""Render the per-archive decode table in `README.md` from committed tables.

The table sits between `<!-- archives:begin -->` and `<!-- archives:end -->` and is
built only from `handoff/index-coverage.tsv` and `handoff/corpus-pass.tsv`, so it
contains archive names and measured numbers and nothing else: no game bytes and
no paths.

Columns:

  Size            archive size
  Bytes decoded   share of the archive's bytes that the index classifies: zlib
                  streams that decompress and verify, audio and video containers
                  with a parsed layout, headers, trailers and padding. The rest is
                  `unclassified`.
  Exact packs     packs whose declared entry count an entry model reproduces
                  exactly, out of the packs found; these are the packs with exact
                  entry boundaries.

Percentages are rounded down, so 100.0 % is printed only when nothing is left.

    python3 tools/readme_archives.py            # rewrite the table
    python3 tools/readme_archives.py --check    # fail if the README is out of date
"""

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
COVERAGE = ROOT / "handoff" / "index-coverage.tsv"
PASS = ROOT / "handoff" / "corpus-pass.tsv"
BEGIN, END = "<!-- archives:begin -->", "<!-- archives:end -->"


def read(path):
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


def size_text(size):
    for unit, scale in (("GB", 1e9), ("MB", 1e6), ("KB", 1e3)):
        if size >= scale:
            return f"{size / scale:.1f} {unit}"
    return f"{size} B"


def percent(part, whole):
    """Rounded down to one decimal, so a remainder is never hidden."""
    if not whole:
        return "—"
    return f"{(1000 * part // whole) / 10:.1f} %"


def render():
    packs = {row["archive"].removesuffix(".rpf"): row for row in read(PASS)}
    lines = ["| Archive | Size | Bytes decoded | Exact packs |",
             "| --- | ---: | ---: | ---: |"]
    total = decoded = found = exact = 0
    for row in sorted(read(COVERAGE), key=lambda item: item["archive"]):
        name = row["archive"]
        size, classified = int(row["size"]), int(row["merged_classified"])
        entry = packs.get(name, {})
        pack_count = int(entry.get("packs") or 0)
        exact_count = int(entry.get("exact_packs") or 0)
        total += size
        decoded += classified
        found += pack_count
        exact += exact_count
        pack_text = (f"{exact_count:,} of {pack_count:,} ({percent(exact_count, pack_count)})"
                     if pack_count else "—")
        lines.append(f"| `{name}.rpf` | {size_text(size)} | {percent(classified, size)} "
                     f"| {pack_text} |")
    lines.append(f"| **all {len(read(COVERAGE))}** | **{size_text(total)}** "
                 f"| **{percent(decoded, total)}** "
                 f"| **{exact:,} of {found:,} ({percent(exact, found)})** |")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()

    raw = README.read_bytes().decode("utf-8")
    ending = "\r\n" if "\r\n" in raw else "\n"
    text = raw.replace("\r\n", "\n")
    if BEGIN not in text or END not in text:
        raise SystemExit(f"README.md has no {BEGIN} ... {END} block")
    head, rest = text.split(BEGIN, 1)
    _old, tail = rest.split(END, 1)
    updated = f"{head}{BEGIN}\n{render()}\n{END}{tail}"
    if args.check:
        if updated != text:
            print("README.md archive table is out of date; run tools/readme_archives.py")
            return 1
        print("README.md archive table is current")
        return 0
    README.write_bytes(updated.replace("\n", ending).encode("utf-8"))
    print("wrote the archive table in README.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
