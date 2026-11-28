"""Attribute harvested asset names to the project's hash-addressed tables.

`handoff/asset-names.tsv` holds original asset names read from the game's content
manifests (`tools/asset_name_harvest.py`). The engine addresses things by hash, so to
turn a hash-addressed row into a named one we hash each harvested name the way the engine
does and look the hash up:

- **JOAAT32**, case-folded, over several forms of the name (the full path, the path
  without the `$(mount)` prefix, the basename, the basename without extension, and the
  path split on `/ \\ . -` into tokens);
- the **64-bit** low half of the engine's Murmur3 x64-128 name hash, over the same forms.

Each hash-bearing table is matched with the matching width: a 32-bit column against the
JOAAT set, a 64-bit column against the Murmur set. Only exact hash equality counts; no
name is invented. The report says, per table and column, how many distinct hash values a
harvested name now accounts for.

    python3 tools/name_attribute.py
    python3 tools/name_attribute.py --out handoff/asset-name-attribution.tsv
"""

import argparse
import csv
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import script_tree

ROOT = Path(__file__).resolve().parent.parent
NAMES = ROOT / "handoff/asset-names.tsv"
SPLIT = re.compile(r"[/\\.\-]")

# (table, column, width) for the hash columns worth matching.
TARGETS = [
    ("handoff/names.tsv", "hash", 32),
    ("handoff/psin-names.tsv", "hash", 32),
    ("handoff/rig-names-corpus.tsv", "hash", 32),
    ("handoff/bone-hash-names.tsv", "bone_hash", 32),
    ("handoff/script-string-hashes.tsv", "joaat", 32),
    ("handoff/script-string-hashes.tsv", "name_hash64", 64),
]


def forms(name):
    out = {name}
    out.add(re.sub(r"^\$\([^)]*\)[/\\]?", "", name))
    for value in list(out):
        parts = [p for p in SPLIT.split(value) if p]
        out.update(parts)
        base = re.split(r"[/\\]", value)[-1]
        out.add(base)
        out.add(base.rsplit(".", 1)[0])
    return {f for f in out if f}


def hash_sets(names):
    joaat, murmur = {}, {}
    for name in names:
        for form in forms(name):
            lower = form.lower()
            for value in {form, lower}:
                joaat.setdefault(script_tree.joaat(value), name)
                murmur.setdefault(script_tree.name_hash64(value), name)
    return joaat, murmur


def column_hashes(path, column):
    values = {}
    if not path.is_file():
        return values
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle, delimiter="\t"):
            cell = row.get(column, "").strip()
            if not cell:
                continue
            try:
                values[int(cell, 16)] = row
            except ValueError:
                continue
    return values


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--names", type=Path, default=NAMES)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    if not args.names.is_file():
        sys.exit(f"missing {args.names}")

    names = [row["name"] for row in
             csv.DictReader(args.names.open(encoding="utf-8", newline=""), delimiter="\t")]
    joaat, murmur = hash_sets(names)
    print(f"{len(names):,} names -> {len(joaat):,} JOAAT, {len(murmur):,} Murmur64 hashes")

    rows = []
    print("table\tcolumn\twidth\thashes\tnamed")
    for rel, column, width in TARGETS:
        table = column_hashes(ROOT / rel, column)
        source = joaat if width == 32 else murmur
        matched = {h: source[h] for h in table if h in source}
        print(f"{Path(rel).name}\t{column}\t{width}\t{len(table):,}\t{len(matched):,}")
        for value, name in sorted(matched.items()):
            rows.append((Path(rel).name, column, f"0x{value:x}", name))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write("table\tcolumn\thash\tname\n")
            for row in rows:
                handle.write("\t".join(row) + "\n")
        print(f"wrote {args.out} ({len(rows):,} attributions)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
