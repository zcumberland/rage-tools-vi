"""Label the zero padding that sits inside unclassified ranges.

`tools/stream_index.py` calls a gap between two streams `zero_run` only when the whole
gap is zero. A gap that holds a few non-zero bytes and is otherwise padding stays
`unclassified` in full. This tool reads every residual unclassified range (side indexes
subtracted) and writes its zero runs as a side index of kind `zero_run`:

- the leading run of a range, of any length (alignment padding after the previous range),
- the trailing run, of any length (padding up to the next range),
- any interior run of at least `--min-run` zero bytes (default 4096, a whole page).

Shorter interior runs are left alone: zeros inside content may be content.

What is left of each range is its non-zero content. The summary also counts the ranges
whose content is short (`--small`, default 128 bytes), since a range of one small raw
record plus padding is the common case in the large archives.

    python3 tools/unclassified_zero.py levels.rpf --index output/index/levels.tsv \
        --out output/index/levels-zero.tsv
"""

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import unclassified_signatures as us

MAX_READ = 1 << 30


def zero_runs(data, base, min_run=4096):
    """(start, end) archive offsets of the zero runs in `data` that qualify."""
    runs = []
    size = len(data)
    pattern = re.compile(rb"\x00+")
    for match in pattern.finditer(data):
        start, end = match.span()
        if start == 0 or end == size or end - start >= min_run:
            runs.append((base + start, base + end))
    return runs


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--min-run", type=int, default=4096)
    parser.add_argument("--small", type=int, default=128)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    for path in (args.archive, args.index):
        if not path.is_file():
            sys.exit(f"missing {path}")

    rows = []
    ranges = total = empty = small = small_bytes = 0
    with args.archive.open("rb") as handle:
        for start, end in us.residual(args.index):
            if end - start > MAX_READ:
                sys.exit(f"range 0x{start:x} is larger than {MAX_READ} bytes")
            ranges += 1
            total += end - start
            handle.seek(start)
            found = zero_runs(handle.read(end - start), start, args.min_run)
            rows.extend(found)
            content = (end - start) - sum(b - a for a, b in found)
            if content == 0:
                empty += 1
            elif content <= args.small:
                small += 1
                small_bytes += content
    zero = sum(end - start for start, end in rows)
    print(f"{args.archive.name}: residual ranges {ranges:,}, {total:,} B")
    if total:
        print(f"  zero runs {len(rows):,}, {zero:,} B ({zero / total:.2%} of the remainder)")
    print(f"  content left {total - zero:,} B")
    print(f"  ranges that are all zero {empty:,}")
    print(f"  ranges with 1..{args.small} content bytes {small:,} ({small_bytes:,} B)")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w", newline="\n") as handle:
            handle.write("kind\tstart\tend\tstored_bytes\tdecoded_bytes\tchain_start\n")
            for start, end in rows:
                handle.write(f"zero_run\t0x{start:x}\t0x{end:x}\t{end - start}\t\t\n")
        print(f"  wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
