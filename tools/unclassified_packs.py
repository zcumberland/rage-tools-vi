"""How much of an archive's unclassified remainder is pack front regions?

The stream index marks the first pack's front region as `front` and leaves the front
regions of every later pack in `unclassified`. A front region is self-describing: its
header starts with the pack magic and `word_04` is its size (`tools/pack_layout.py`).

For every residual unclassified range (side indexes subtracted) this tool finds the
pack headers inside it, takes `header .. header + word_04` for each, and reports how
many unclassified bytes those front regions account for. A header counts only when its
front region lies inside the range it was found in, does not overlap the previous one,
and is consistent with itself: the four sections the loader's formula computes fit
inside `word_04`, and buffer B (`word_08`) starts after them and before the end.

    python3 tools/unclassified_packs.py levels.rpf --index output/index/levels.tsv
    python3 tools/unclassified_packs.py levels.rpf --index output/index/levels.tsv \
        --out output/index/levels-packfront.tsv
"""

import argparse
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pack_layout
import unclassified_signatures as us

MAGIC = b"9FPR"
MAX_READ = 1 << 30


def consistent(data, position):
    """True when the header at `position` describes a front region that closes."""
    header = data[position:position + 0x60]
    if len(header) < 0x60:
        return False
    words = struct.unpack_from("<12I", header, 0)
    fields = {"count": words[9], "p3": struct.unpack_from("<H", header, 0x1A)[0],
              "p4": struct.unpack_from("<I", header, 0x1C)[0],
              "p5": struct.unpack_from("<H", header, 0x20)[0],
              "p6": struct.unpack_from("<H", header, 0x22)[0],
              "p8": header[0x2C], "align": 16 if header[0x2D] & 1 else 4}
    if fields["p5"] < fields["p6"]:
        return False
    sections_end = pack_layout.layout(fields)[-1]
    return sections_end <= words[2] <= words[1]


def fronts(data, base):
    """(start, end) archive offsets of the pack front regions inside `data`."""
    found = []
    limit = base + len(data)
    position = data.find(MAGIC)
    while position >= 0:
        start = base + position
        if position + 8 <= len(data) and (not found or start >= found[-1][1]):
            size = struct.unpack_from("<I", data, position + 4)[0]
            if 0x60 <= size and start + size <= limit and consistent(data, position):
                found.append((start, start + size))
        position = data.find(MAGIC, position + 1)
    return found


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--out", type=Path, help="write the front regions as a side index")
    args = parser.parse_args(argv)
    for path in (args.archive, args.index):
        if not path.is_file():
            sys.exit(f"missing {path}")

    ranges = total = with_header = 0
    rows = []
    with args.archive.open("rb") as handle:
        for start, end in us.residual(args.index):
            ranges += 1
            total += end - start
            if end - start > MAX_READ:
                sys.exit(f"range 0x{start:x} is larger than {MAX_READ} bytes")
            handle.seek(start)
            found = fronts(handle.read(end - start), start)
            with_header += bool(found)
            rows.extend(found)
    explained = sum(end - start for start, end in rows)
    print(f"{args.archive.name}: residual ranges {ranges:,}, {total:,} B")
    print(f"  ranges holding a pack header {with_header:,}")
    print(f"  pack front regions {len(rows):,}, {explained:,} B "
          f"({explained / total:.2%} of the remainder)" if total else "  nothing left")
    print(f"  still unexplained {total - explained:,} B")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w", newline="\n") as handle:
            handle.write("kind\tstart\tend\tstored_bytes\tdecoded_bytes\tchain_start\n")
            for start, end in rows:
                handle.write(f"pack_front\t0x{start:x}\t0x{end:x}\t{end - start}\t\t\n")
        print(f"  wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
