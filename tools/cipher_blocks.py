"""Measure whether the page-aligned blocks in a range are encrypted, and how.

A range that neither decompresses nor shows structure is split at runs of 16 or more
zero bytes. Blocks that start at `page + 0x10` are then tested for three things:

- **Length.** A length that is a multiple of 16 where the plain streams of the same
  archive end at arbitrary offsets points at a cipher applied to a padded buffer.
- **Repeated 16-byte blocks.** A block cipher in ECB mode repeats a ciphertext block
  wherever the plaintext block repeats. A count near zero rules ECB out.
- **Prefix classes.** If every block starts with one of a few two-byte values while the
  following bytes differ, the blocks are XORed with one of a few keystreams and their
  plaintexts share a two-byte start. Inside one class the keystream cancels, so the XOR
  of two blocks' third bytes is the XOR of two plaintext bytes. For zlib plaintexts that
  byte is a deflate block header, whose low three bits are `BFINAL` and a fixed `BTYPE`:
  the XOR's low three bits are then 0 or 1, against 25 % by chance.

Only counts are printed; no archive bytes are written anywhere.

    python3 tools/cipher_blocks.py story000_script.rpf --start 0x265f0 --end 0x3127000
"""

import argparse
import collections
import re
import sys
from pathlib import Path

PAGE = 4096
LEAD = 0x10
GAP = re.compile(rb"\x00{16,}")


def split(data, base):
    """(start, end) archive offsets of the non-zero spans in `data`."""
    spans = []
    position = 0
    for match in GAP.finditer(data):
        if match.start() > position:
            spans.append((base + position, base + match.start()))
        position = match.end()
    if position < len(data):
        spans.append((base + position, base + len(data)))
    return spans


def measure(data, base):
    spans = split(data, base)
    blocks = [(s, e) for s, e in spans if s % PAGE == LEAD]
    view = lambda s, e: data[s - base:e - base]

    aligned = collections.Counter()
    for start, end in blocks:
        body = view(start, end)
        for index in range(0, len(body) - 15, 16):
            aligned[body[index:index + 16]] += 1

    classes = collections.defaultdict(list)
    for start, end in blocks:
        classes[view(start, start + 2)].append(start)
    pairs = low = 0
    for members in classes.values():
        first = data[members[0] - base + 2]
        for start in members[1:]:
            pairs += 1
            low += ((data[start - base + 2] ^ first) & 7) <= 1
    return {
        "spans": len(spans),
        "span_bytes": sum(e - s for s, e in spans),
        "blocks": len(blocks),
        "block_bytes": sum(e - s for s, e in blocks),
        "length_multiple_of_16": sum((e - s) % 16 == 0 for s, e in blocks),
        "distinct_first_16": len({view(s, s + 16) for s, e in blocks}),
        "aligned_16_blocks": sum(aligned.values()),
        "aligned_16_in_repeats": sum(c for c in aligned.values() if c > 1),
        "prefix_classes": len(classes),
        "class_sizes": sorted(len(m) for m in classes.values()),
        "third_byte_pairs": pairs,
        "third_byte_low3_in_0_1": low,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--start", type=lambda v: int(v, 0), default=0)
    parser.add_argument("--end", type=lambda v: int(v, 0), default=0)
    args = parser.parse_args(argv)
    if not args.archive.is_file():
        sys.exit(f"missing {args.archive}")
    end = args.end or args.archive.stat().st_size
    with args.archive.open("rb") as handle:
        handle.seek(args.start)
        data = handle.read(end - args.start)
    result = measure(data, args.start)
    print(f"{args.archive.name} 0x{args.start:x}..0x{end:x} ({len(data):,} B)")
    for key, value in result.items():
        if key == "class_sizes":
            value = f"min {value[0]} max {value[-1]}" if value else "-"
        print(f"{key}\t{value}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
