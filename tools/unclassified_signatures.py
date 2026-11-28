#!/usr/bin/env python3
"""Group an archive's residual unclassified ranges by how they begin.

After the side indexes are subtracted, each remaining unclassified range is read
at its first 16-aligned offset and described by:

  signature   the first four bytes, shown as text when printable, else as hex
  entropy     Shannon entropy in bits per byte over the first 64 KiB
  size        the range's length

Ranges are grouped by signature, and for each group the table gives the number of
ranges, their total bytes, the median size and the mean entropy. High entropy
(near 8) means compressed or encrypted payload; a repeated printable signature
means a container.

    python3 tools/unclassified_signatures.py story000.rpf --index output/index/story000.tsv
    python3 tools/unclassified_signatures.py story000.rpf --index output/index/story000.tsv \\
        --min-bytes 4096 --out handoff/story000-unclassified-signatures.tsv

Side indexes are found next to the main index as `<name>-*.tsv`.
"""

import argparse
import csv
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import unclassified_context as uc

SAMPLE = 65536


def entropy(data):
    if not data:
        return 0.0
    counts = [0] * 256
    for byte in data:
        counts[byte] += 1
    total = len(data)
    return -sum(count / total * math.log2(count / total) for count in counts if count)


def label(head):
    if len(head) == 4 and all(32 <= byte < 127 for byte in head):
        return head.decode("ascii")
    return head.hex()


def residual(index):
    """Unclassified ranges of the main index minus the side indexes' coverage."""
    rows = uc.load(index)
    covered = []
    for side in sorted(index.parent.glob(f"{index.stem}-*.tsv")):
        covered.extend((start, end) for start, end, kind, _d in uc.load(side)
                       if kind != "unclassified")
    covered.sort()
    for start, end, kind, _decoded in rows:
        if kind == "unclassified":
            yield from uc.subtract(start, end, covered)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--min-bytes", type=int, default=64,
                        help="ignore ranges shorter than this")
    parser.add_argument("--top", type=int, default=25, help="groups to print")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()

    groups = defaultdict(lambda: {"sizes": [], "entropy": [], "first": None})
    skipped = skipped_bytes = 0
    with args.archive.open("rb") as handle:
        for start, end in residual(args.index):
            if end - start < args.min_bytes:
                skipped += 1
                skipped_bytes += end - start
                continue
            at = min(-(-start // 16) * 16, end - 4)
            handle.seek(at)
            data = handle.read(min(SAMPLE, end - at))
            group = groups[label(data[:4])]
            group["sizes"].append(end - start)
            group["entropy"].append(entropy(data))
            if group["first"] is None:
                group["first"] = start

    total = sum(sum(group["sizes"]) for group in groups.values())
    ranges = sum(len(group["sizes"]) for group in groups.values())
    print(f"ranges\t{ranges}")
    print(f"bytes\t{total}")
    print(f"skipped_short_ranges\t{skipped}")
    print(f"skipped_short_bytes\t{skipped_bytes}")
    print(f"distinct_signatures\t{len(groups)}")
    print()
    header = "signature\tranges\tbytes\tshare\tmedian_size\tmean_entropy\tfirst_offset"
    lines = [header]
    ordered = sorted(groups.items(), key=lambda item: -sum(item[1]["sizes"]))
    for name, group in ordered:
        size = sum(group["sizes"])
        lines.append(f"{name}\t{len(group['sizes'])}\t{size}\t{size / total:.4f}\t"
                     f"{int(statistics.median(group['sizes']))}\t"
                     f"{statistics.fmean(group['entropy']):.2f}\t0x{group['first']:x}")
    print("\n".join(lines[:args.top + 1]))
    # entropy bands over everything, weighted by bytes
    bands = defaultdict(int)
    for group in groups.values():
        for size, value in zip(group["sizes"], group["entropy"]):
            band = "7.9+" if value >= 7.9 else "7.0-7.9" if value >= 7 else "below 7.0"
            bands[band] += size
    print()
    for band in ("7.9+", "7.0-7.9", "below 7.0"):
        print(f"entropy_{band}\t{bands[band]}\t{bands[band] / total:.4f}")
    if args.out:
        args.out.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
