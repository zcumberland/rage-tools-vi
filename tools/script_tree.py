#!/usr/bin/env python3
"""Decode a script metadata record as the tree its own schema describes.

`LSCH` is a structure schema (see `lsch_schema.py`), and with it a `script.rpf`
record is a flattened element tree in five arrays held by one root structure:

    root   0xde396fe2  80 B   five arrays `{u32 count, u32 capacity, u32 block, u32 0}`:
                              attributes, (unused, type 0x44), vectors, hashes, nodes
    node   0x01393259  16 B   u32 Name, u16 parentIndex, u16 firstChild,
                              u16 nextSibling, u16 prevSibling, u16 firstAttribute,
                              u8 attributeCount, u8 flag            (0xffff = none)
    attr   0x85b4c631  16 B   u32 Name, u32 valueHash, u32 value, u8 type, u8 flag
    vector 0xaeb623d8  12 B   f32 X, Y, Z
    hash   0x16         8 B   u64

    type 1 vector  value = index into the vectors;  valueHash = joaat("%f,%f,%f")
    type 2 float   value = the float bits;          valueHash = joaat("%f")
    type 3 int     value = the signed integer;      valueHash = joaat("%d")
    type 4 bool    value = 0 or 1;                  valueHash = joaat("false"/"true")
    type 5 string  value = index into the hashes;   valueHash = joaat(string),
                   hashes[value] = low half of Murmur3 x64-128 over the lower-cased
                   string (the engine name hash, `name_hash_game.py`)

`--verify` checks every one of those statements on every record and prints one
table; the exit status is 0 only if all of them hold everywhere.

    python3 tools/script_tree.py script.rpf --index output/index/script.tsv --verify
    python3 tools/script_tree.py script.rpf --index output/index/script.tsv --show 42
    python3 tools/script_tree.py script.rpf --index output/index/script.tsv \\
        --strings handoff/script-string-hashes.tsv
"""

import argparse
import csv
import struct
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import name_hash_game
import script_meta as sm

ROOT, NODE, ATTR, VECTOR, HASHES = 0xDE396FE2, 0x01393259, 0x85B4C631, 0xAEB623D8, 0x16
NONE = 0xFFFF
TYPES = {1: "vector", 2: "float", 3: "int", 4: "bool", 5: "string"}
REGISTRY = "registry name agrees with the 64-bit hash (informational)"
CONFIRMED = Path(__file__).resolve().parent.parent / "handoff" / "script-string-names.tsv"
NAMES = Path(__file__).resolve().parent.parent / "handoff" / "names.tsv"


def joaat(text):
    value = 0
    for byte in text.encode("utf-8"):
        value = (value + byte) & 0xFFFFFFFF
        value = (value + (value << 10)) & 0xFFFFFFFF
        value ^= value >> 6
    value = (value + (value << 3)) & 0xFFFFFFFF
    value ^= value >> 11
    return (value + (value << 15)) & 0xFFFFFFFF


def name_hash64(text):
    """Low half of the engine's Murmur3 x64-128 name hash."""
    return name_hash_game.murmur3_x64_128(name_hash_game.substitute(text.encode("utf-8")))[0]


def load_names(path=NAMES):
    names = {}
    if path.is_file():
        with path.open(encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle, delimiter="\t"):
                names.setdefault(int(row["hash"], 16), row["name"])
    return names


def decode(body):
    """Return {root, nodes, attrs, vectors, hashes} for one record, or None."""
    parsed = sm.parse_psin(body, 0)
    if not parsed:
        return None
    blocks = {}
    cursor = parsed["first_payload"]
    for descriptor in parsed["descriptors"]:
        blocks[descriptor["key"]] = body[cursor:cursor + descriptor["length"]]
        cursor += sm.align16(descriptor["length"])
    if ROOT not in blocks or NODE not in blocks or ATTR not in blocks:
        return None
    raw = blocks
    return {
        "root": [struct.unpack_from("<IIII", raw[ROOT], 16 * i) for i in range(5)],
        "nodes": [struct.unpack_from("<IHHHHHBB", raw[NODE], i)
                  for i in range(0, len(raw[NODE]), 16)],
        "attrs": [struct.unpack_from("<IIIBB", raw[ATTR], i)
                  for i in range(0, len(raw[ATTR]), 16)],
        "vectors": [struct.unpack_from("<fff", raw.get(VECTOR, b""), i)
                    for i in range(0, len(raw.get(VECTOR, b"")), 12)],
        "hashes": [struct.unpack_from("<Q", raw.get(HASHES, b""), i)[0]
                   for i in range(0, len(raw.get(HASHES, b"")), 8)],
    }


def as_float(word):
    return struct.unpack("<f", struct.pack("<I", word))[0]


def as_int(word):
    return word - (1 << 32) if word >= 1 << 31 else word


def check(tree, names, counts, disputed):
    """Add one record's results to `counts`; every key is `(passed, tested)`.

    `disputed` collects registry names whose 64-bit hash does not match.
    """
    def tally(key, passed, tested=1):
        done, total = counts.get(key, (0, 0))
        counts[key] = (done + passed, total + tested)

    nodes, attrs, vectors, hashes = tree["nodes"], tree["attrs"], tree["vectors"], tree["hashes"]
    root = tree["root"]
    tally("root counts equal the array lengths",
          (root[0][0], root[2][0], root[3][0], root[4][0])
          == (len(attrs), len(vectors), len(hashes), len(nodes)))
    tally("root array 1 (type 0x44) is empty", root[1][0] == 0)
    tally("node 0 is the only root", nodes[0][1] == NONE
          and all(node[1] != NONE for node in nodes[1:]))
    tally("every parent precedes its child",
          all(node[1] == NONE or node[1] < index for index, node in enumerate(nodes)))

    links = True
    for index, (_name, parent, first, following, previous, _fa, _ac, _flag) in enumerate(nodes):
        if first != NONE and (nodes[first][1] != index or nodes[first][4] != NONE):
            links = False
        if following != NONE and (nodes[following][1] != parent or nodes[following][4] != index):
            links = False
        if previous != NONE and nodes[previous][3] != index:
            links = False
    tally("child and sibling links are consistent", links)

    cursor = 0
    tiled = True
    for first, count in sorted((node[5], node[6]) for node in nodes if node[6]):
        tiled = tiled and first == cursor
        cursor = first + count
    tally("attribute runs tile the attribute array", tiled and cursor == len(attrs))

    used_vectors, used_hashes = set(), set()
    for _name, value_hash, value, kind, _flag in attrs:
        tally("attribute type is 1..5", kind in TYPES)
        if kind == 1:
            inside = value < len(vectors)
            tally("vector index is in range", inside)
            if inside:
                used_vectors.add(value)
                text = "%f,%f,%f" % vectors[value]
                tally("vector valueHash = joaat('%f,%f,%f')", joaat(text) == value_hash)
        elif kind == 2:
            tally("float valueHash = joaat('%f')", joaat("%f" % as_float(value)) == value_hash)
        elif kind == 3:
            tally("int valueHash = joaat('%d')", joaat("%d" % as_int(value)) == value_hash)
        elif kind == 4:
            tally("bool valueHash = joaat('true'/'false')",
                  value in (0, 1) and joaat(("false", "true")[value & 1]) == value_hash)
        elif kind == 5:
            inside = value < len(hashes)
            tally("string index is in range", inside)
            if inside:
                used_hashes.add(value)
                tally("empty string: valueHash 0 and hash 0 together",
                      (value_hash == 0) == (hashes[value] == 0))
                if value_hash in names and value_hash:
                    # Not a format check: a registry name is only a 32-bit match, and
                    # the 64-bit hash is what tells a real name from a collision.
                    agrees = name_hash64(names[value_hash]) == hashes[value]
                    tally(REGISTRY, agrees)
                    if not agrees:
                        disputed.add((value_hash, hashes[value], names[value_hash]))
    tally("every vector is referenced", used_vectors == set(range(len(vectors))))
    tally("every 64-bit hash is referenced", used_hashes == set(range(len(hashes))))


def show(tree, names):
    def label(value):
        return names.get(value, f"0x{value:08x}")

    nodes, attrs = tree["nodes"], tree["attrs"]

    def walk(index, depth):
        name, _parent, first, following, _previous, first_attr, count, _flag = nodes[index]
        parts = []
        for attr_name, value_hash, value, kind, _f in attrs[first_attr:first_attr + count]:
            if kind == 1:
                text = "(%g, %g, %g)" % tree["vectors"][value]
            elif kind == 2:
                text = "%g" % as_float(value)
            elif kind == 3:
                text = str(as_int(value))
            elif kind == 4:
                text = ("false", "true")[value & 1]
            else:
                text = f'"{names[value_hash]}"' if value_hash in names else (
                    f"#0x{value_hash:08x}/{tree['hashes'][value]:016x}")
            parts.append(f"{label(attr_name)}={text}")
        print("  " * depth + f"<{label(name)}> " + " ".join(parts))
        child = first
        while child != NONE:
            walk(child, depth + 1)
            child = nodes[child][3]

    walk(0, 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--show", type=int, help="print the tree of this record index")
    parser.add_argument("--strings", type=Path,
                        help="write every distinct string attribute value as TSV")
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()

    names = load_names()
    counts = {}
    records = undecoded = 0
    kinds = Counter()
    strings = {}
    disputed = set()
    for position, body in sm.streams(args.archive, args.index):
        tree = decode(body)
        if tree is None:
            undecoded += 1
            continue
        records += 1
        for attr_name, value_hash, value, kind, _flag in tree["attrs"]:
            kinds[kind] += 1
            if kind == 5 and value < len(tree["hashes"]) and value_hash:
                key = (value_hash, tree["hashes"][value])
                entry = strings.setdefault(key, [0, Counter()])
                entry[0] += 1
                entry[1][attr_name] += 1
        if args.verify:
            check(tree, names, counts, disputed)
        if args.show is not None and position == args.show:
            # for display only: add the names confirmed on both hashes
            display = dict(names)
            if CONFIRMED.is_file():
                with CONFIRMED.open(encoding="utf-8", newline="") as handle:
                    for row in csv.DictReader(handle, delimiter="\t"):
                        display[int(row["hash"], 16)] = row["name"]
            show(tree, display)
        if args.limit and records >= args.limit:
            break

    print(f"records\t{records}")
    print(f"undecoded\t{undecoded}")
    for kind, count in sorted(kinds.items()):
        print(f"attributes_{TYPES.get(kind, kind)}\t{count}")
    print(f"distinct_strings\t{len(strings)}")
    print(f"distinct_strings_named\t{sum(1 for key in strings if key[0] in names)}")

    status = 0
    if args.verify:
        print()
        print("check\tpassed\ttested")
        for key, (passed, tested) in counts.items():
            print(f"{key}\t{passed}\t{tested}")
            if passed != tested and key != REGISTRY:
                status = 1
        for value_hash, wide, name in sorted(disputed):
            print(f"registry collision: 0x{value_hash:08x} is not '{name}' "
                  f"(stored 64-bit hash 0x{wide:016x})")
    if args.strings:
        with args.strings.open("w", encoding="utf-8", newline="\n") as out:
            out.write("joaat\tname_hash64\tuses\ttop_attribute\tname\n")
            for (value_hash, wide), (uses, attributes) in sorted(strings.items()):
                top = attributes.most_common(1)[0][0]
                # a registry name is written only when the 64-bit hash confirms it
                name = names.get(value_hash, "")
                if name and name_hash64(name) != wide:
                    name = ""
                out.write(f"0x{value_hash:08x}\t0x{wide:016x}\t{uses}\t"
                          f"{names.get(top, f'0x{top:08x}')}\t{name}\n")
    return status


if __name__ == "__main__":
    sys.exit(main())
