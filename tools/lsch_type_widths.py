#!/usr/bin/env python3
"""Infer the byte width of each `LSCH` member type code from member offsets.

A member sub-record is `{u32 name, u32 offset, u32 type, u32 reference}`. The
schema does not state a type's width, but the layout bounds it: a member can be no
wider than the gap to the next member's offset (or to the end of the structure).
Over thousands of structures the smallest gap seen for a type code is its width,
and larger gaps are alignment padding.

The type word's low byte is the type code and the next byte is a per-type
parameter (non-zero only for a few codes); for an array member the high 16 bits
hold the index of the `0x100` member that describes its element. `0x100` members
carry no offset of their own and are left out of the gaps.

    python3 tools/lsch_type_widths.py data.rpf --index output/index/data.tsv
    python3 tools/lsch_type_widths.py data.rpf --index output/index/data.tsv \\
        --out handoff/lsch-type-widths.tsv

Columns: type code, members seen, smallest gap, most common gap and its share,
how many of the members reference a structure, how many are array elements, and
how many distinct parameter bytes the code appears with.
"""

import argparse
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lsch_schema
import script_meta as sm

DESCRIPTOR = 0x100


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("archives", type=Path, nargs="+")
    parser.add_argument("--index", type=Path, action="append", required=True,
                        help="one index per archive, in the same order")
    parser.add_argument("--limit", type=int, default=0, help="records per archive")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if len(args.index) != len(args.archives):
        parser.error("give one --index per archive")

    structures = set()
    for archive, index in zip(args.archives, args.index):
        records = 0
        for _position, body in sm.streams(archive, index):
            chunk = next((c for c in sm.walk(body) if c["magic"] == "LSCH"), None)
            if chunk is None or "count" not in chunk:
                continue
            try:
                structures.update(lsch_schema.schema(body, chunk))
            except Exception:  # not this row layout
                continue
            records += 1
            if args.limit and records >= args.limit:
                break

    gaps = defaultdict(Counter)
    referenced = Counter()
    elements = Counter()
    parameters = defaultdict(set)
    out_of_order = 0
    for _name, _second, _flags, size, rows in structures:
        placed = []
        for member, offset, word, reference in rows:
            code = word & 0xFF
            parameters[code].add((word >> 8) & 0xFF)
            if member == DESCRIPTOR:
                elements[code] += 1
                continue
            placed.append((offset, code))
            if reference:
                referenced[code] += 1
        if placed != sorted(placed, key=lambda item: item[0]):
            out_of_order += 1
            placed.sort(key=lambda item: item[0])
        for position, (offset, code) in enumerate(placed):
            following = placed[position + 1][0] if position + 1 < len(placed) else size
            gaps[code][following - offset] += 1

    print(f"distinct_structures\t{len(structures)}")
    print(f"structures_with_members_out_of_offset_order\t{out_of_order}")
    print()
    header = ("type\tmembers\tsmallest_gap\tcommon_gap\tcommon_share\twith_reference"
              "\tas_array_element\tparameter_values")
    lines = [header]
    for code in sorted(set(gaps) | set(elements)):
        counter = gaps.get(code, Counter())
        total = sum(counter.values())
        positive = [gap for gap in counter if gap > 0]
        smallest = min(positive) if positive else ""
        common, count = counter.most_common(1)[0] if counter else ("", 0)
        share = f"{count / total:.3f}" if total else ""
        lines.append(f"0x{code:02x}\t{total}\t{smallest}\t{common}\t{share}\t"
                     f"{referenced[code]}\t{elements[code]}\t{len(parameters[code])}")
    print("\n".join(lines))
    if args.out:
        args.out.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
