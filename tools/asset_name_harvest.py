"""Harvest original asset names from the game's own content manifests.

The payload streams are compressed, not encrypted, so they decode to plaintext. Many
are content-definition XML (`CDataFileMgr__ContentChangeSetDef`, level manifests, setup
files) that list assets by full original path, for example

    $(common)/movies/TV/SPRT/BSKT/R_GM_WIN_10_RP.bk2

This tool decodes an archive's zlib streams, pulls every `<filename>` value and every
path-like token that ends in a known asset extension, and writes the deduplicated names.
It never writes decoded payload bytes to disk — only the names, which are metadata.

With `--match` it JOAAT-hashes each name (full path, path without the `$(...)` mount,
basename, and basename without extension; each also lowercased) and reports how many
hashes are present in an existing registry and how many are new, so the value as a
naming source is measured, not assumed.

    python3 tools/asset_name_harvest.py common.rpf --index output/index/common.tsv \
        --out handoff/asset-names.tsv --match handoff/names.tsv
"""

import argparse
import csv
import re
import sys
import zlib
from pathlib import Path

FILENAME = re.compile(rb"<filename>([^<>\n]{1,300})</filename>", re.IGNORECASE)
EXTENSIONS = ("rpf", "ityp", "ymap", "ymt", "ymf", "ydr", "ydd", "ytd", "yft", "ybn",
              "ycd", "ynv", "yed", "ypt", "ild", "awc", "bk2", "dat", "meta", "xml",
              "pso", "gfx", "ugc", "cut", "nametable", "fxc", "dds", "png", "wav")
PATH = re.compile((r"[\w$()./\\-]+\.(?:" + "|".join(EXTENSIONS) + r")\b").encode(),
                  re.IGNORECASE)
CHUNK = 1 << 26


def joaat(text, lower=False):
    value = 0
    for byte in (text.lower() if lower else text).encode("utf-8", "ignore"):
        value = (value + byte) & 0xFFFFFFFF
        value = (value + (value << 10)) & 0xFFFFFFFF
        value ^= value >> 6
    value = (value + (value << 3)) & 0xFFFFFFFF
    value ^= value >> 11
    value = (value + (value << 15)) & 0xFFFFFFFF
    return value


def streams(index):
    with index.open(newline="") as handle:
        for row in csv.DictReader(handle, delimiter="\t"):
            if row["kind"] == "zlib":
                yield int(row["start"], 16), int(row["end"], 16)


def harvest(archive, index):
    names = set()
    with archive.open("rb") as handle:
        for start, end in streams(index):
            handle.seek(start)
            raw = handle.read(end - start)
            try:
                data = zlib.decompress(raw)
            except zlib.error:
                continue
            sample = data[:4096]
            printable = sum(1 for b in sample if 32 <= b < 127 or b in (9, 10, 13))
            if not sample or printable / len(sample) < 0.8:
                continue
            for match in FILENAME.finditer(data):
                names.add(match.group(1).strip().decode("utf-8", "ignore"))
            for match in PATH.finditer(data):
                names.add(match.group(0).decode("utf-8", "ignore"))
    return names


def variants(name):
    """Name forms a hash might have been taken over."""
    forms = {name}
    forms.add(re.sub(r"^\$\([^)]*\)[/\\]?", "", name))   # drop the $(mount) prefix
    for form in list(forms):
        base = re.split(r"[/\\]", form)[-1]
        forms.add(base)
        forms.add(base.rsplit(".", 1)[0])                # basename without extension
    return {f for f in forms if f}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--out", type=Path, help="write the harvested names, one per line")
    parser.add_argument("--match", type=Path, help="registry TSV to measure coverage against")
    args = parser.parse_args(argv)
    for path in (args.archive, args.index):
        if not path.is_file():
            sys.exit(f"missing {path}")

    names = sorted(harvest(args.archive, args.index))
    print(f"{args.archive.name}: {len(names):,} distinct asset names")
    exts = {}
    for name in names:
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else "(none)"
        exts[ext] = exts.get(ext, 0) + 1
    print("  by extension:", ", ".join(f"{k}={v}" for k, v in
                                        sorted(exts.items(), key=lambda i: -i[1])[:10]))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text("\n".join(names) + "\n", encoding="utf-8")
        print(f"  wrote {args.out}")
    if args.match and args.match.is_file():
        known = {int(row["hash"], 16) for row in
                 csv.DictReader(args.match.open(newline=""), delimiter="\t")}
        hashes = {}
        for name in names:
            for form in variants(name):
                for lower in (False, True):
                    hashes.setdefault(joaat(form, lower), form)
        present = sum(1 for h in hashes if h in known)
        print(f"  JOAAT forms {len(hashes):,}; already in {args.match.name}: {present:,}; "
              f"new: {len(hashes) - present:,}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
