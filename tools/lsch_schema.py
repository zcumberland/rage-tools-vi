#!/usr/bin/env python3
"""Read `LSCH` as a structure schema and check it against the `PSIN` blocks.

Each `LSCH` row describes one structure type, and each `PSIN` block is an array of
instances of the type whose name hash is the block's tag:

    row  +0x00 u32  structure name hash   (= the PSIN block tag)
         +0x04 u32  second hash           (constant per structure)
         +0x08 u32  flags
         +0x10 u64  member pointer        (poisoned 0xAA on disk)
         +0x18 u32  structure size in bytes
         +0x1e u16  member count
    member (16 bytes)
         +0x00 u32  member name hash      (0x100 = array-element descriptor)
         +0x04 u32  zero
         +0x08 u32  type / offset word
         +0x0c u32  referenced structure name hash, or zero

The check is that every indexed block's byte length is an exact multiple of its
row's structure size; the quotient is the instance count.

    python3 tools/lsch_schema.py script.rpf --index output/index/script.tsv
    python3 tools/lsch_schema.py script.rpf --index output/index/script.tsv \\
        --out handoff/script-struct-schema.tsv

Exit status 0 when every indexed block is a whole number of instances.
"""

import argparse
import struct
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import script_meta as sm


def schema(body, chunk):
    """Yield (name, second, flags, size, members) for every LSCH row."""
    base = chunk["offset"] + 8
    count = chunk["count"]
    cursor = base + 32 * count
    for position in range(count):
        entry = base + 32 * position
        name, second, flags, _zero = struct.unpack_from("<IIII", body, entry)
        size = struct.unpack_from("<I", body, entry + 0x18)[0]
        members = struct.unpack_from("<H", body, entry + 0x1E)[0]
        rows = tuple(struct.unpack_from("<IIII", body, cursor + 16 * index)
                     for index in range(members))
        cursor += 16 * members
        yield name, second, flags, size, rows


def blocks(body):
    parsed = sm.parse_psin(body, 0)
    if not parsed:
        return []
    return [(descriptor["key"], descriptor["length"]) for descriptor in parsed["descriptors"]]


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--out", type=Path, help="write the distinct structures as TSV")
    args = parser.parse_args()

    records = indexed = whole = single = unindexed = unparsed = 0
    structures = Counter()
    instances = Counter()
    unindexed_tags = Counter()
    failures = []
    for position, body in sm.streams(args.archive, args.index):
        chunk = next((c for c in sm.walk(body) if c["magic"] == "LSCH"), None)
        if chunk is None or "count" not in chunk:
            continue
        try:
            described = list(schema(body, chunk))
        except struct.error:
            # a member list running past the record: not this row layout
            unparsed += 1
            continue
        records += 1
        sizes = {}
        for name, second, flags, size, rows in described:
            structures[(name, second, flags, size, rows)] += 1
            sizes[name] = size
        for tag, length in blocks(body):
            if tag not in sizes:
                unindexed += 1
                unindexed_tags[tag] += 1
                continue
            indexed += 1
            size = sizes[tag]
            if size and length % size == 0:
                whole += 1
                single += length == size
                instances[tag] += length // size
            elif len(failures) < 10:
                failures.append((position, tag, length, size))
        if args.limit and records >= args.limit:
            break

    print("field\tcount")
    print(f"records\t{records}")
    print(f"unparsed_records\t{unparsed}")
    print(f"indexed_blocks\t{indexed}")
    print(f"whole_instances\t{whole}")
    print(f"single_instance\t{single}")
    print(f"unindexed_blocks\t{unindexed}")
    print(f"distinct_structures\t{len(structures)}")
    for tag, count in sorted(unindexed_tags.items()):
        print(f"unindexed_tag_0x{tag:08x}\t{count}")
    print()
    for (name, second, flags, size, rows), count in sorted(structures.items(),
                                                           key=lambda item: -item[1]):
        print(f"structure 0x{name:08x}  second 0x{second:08x}  flags 0x{flags:x}  "
              f"size {size}  members {len(rows)}  records {count}  "
              f"instances {instances[name]}")
        for member, zero, word, reference in rows:
            print(f"    0x{member:08x}  0x{zero:x}  0x{word:08x}  0x{reference:08x}")
    for position, tag, length, size in failures:
        print(f"NOT WHOLE record {position}: tag 0x{tag:08x} length {length} size {size}")

    if args.out:
        with args.out.open("w", encoding="utf-8", newline="\n") as out:
            out.write("structure\tsecond_hash\tflags\tsize\trecords\tinstances\tmember_index"
                      "\tmember\tword\treference\n")
            for (name, second, flags, size, rows), count in sorted(structures.items()):
                for index, (member, _zero, word, reference) in enumerate(rows):
                    out.write(f"0x{name:08x}\t0x{second:08x}\t0x{flags:x}\t{size}\t{count}\t"
                              f"{instances[name]}\t{index}\t0x{member:08x}\t0x{word:08x}\t"
                              f"0x{reference:08x}\n")
    return 0 if indexed and whole == indexed else 1


if __name__ == "__main__":
    sys.exit(main())
