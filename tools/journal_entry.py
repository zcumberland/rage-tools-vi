#!/usr/bin/env python3
"""Append a prepared entry to `investigation.md` without touching existing text.

The journal is append-only and is checked out with CRLF line endings on Windows
and LF elsewhere. This appends a Markdown file to the end using whichever ending
the journal already has, and refuses an entry whose heading is already present,
so a repeated run cannot duplicate it.

    python3 tools/journal_entry.py path/to/entry.md
"""

import argparse
import sys
from pathlib import Path

JOURNAL = Path(__file__).resolve().parent.parent / "investigation.md"


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("entry", type=Path)
    parser.add_argument("--journal", type=Path, default=JOURNAL)
    args = parser.parse_args()

    entry = args.entry.read_bytes().decode("utf-8").replace("\r\n", "\n").strip("\n")
    headings = [line for line in entry.split("\n") if line.startswith("#")]
    if not headings:
        raise SystemExit("the entry has no heading")
    journal = args.journal.read_bytes().decode("utf-8")
    ending = "\r\n" if "\r\n" in journal else "\n"
    if headings[0] in journal.replace("\r\n", "\n").split("\n"):
        raise SystemExit(f"already in the journal: {headings[0]}")
    if not journal.endswith(ending):
        journal += ending
    journal += ending + entry.replace("\n", ending) + ending
    args.journal.write_bytes(journal.encode("utf-8"))
    print(f"appended {len(entry.splitlines())} lines: {headings[0]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
