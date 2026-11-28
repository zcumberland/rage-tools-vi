#!/usr/bin/env python3
"""Name script strings from candidate text, confirmed on 96 bits.

`handoff/script-string-hashes.tsv` lists every distinct string attribute value of
`script.rpf` with two independent hashes of the same text: joaat (32 bits) and the
engine name hash (Murmur3 x64-128, low half, 64 bits). A candidate that matches
the first is only a guess; one that matches both is the string.

Candidates are printable runs taken from the sources (the executable, text dumps,
or the decoded zlib streams of an archive) plus their sub-tokens split on
separators. Each is lower-cased, hashed with joaat, and looked up; a hit is then
checked against the 64-bit value.

    python3 tools/script_string_names.py game.exe other.bin \\
        --out handoff/script-string-names.tsv
    python3 tools/script_string_names.py data.rpf --index output/index/data.tsv \\
        --out handoff/script-string-names.tsv --keep
    python3 tools/script_string_names.py --words handoff/names.tsv:name \\
        --out handoff/script-string-names.tsv --keep

The output holds confirmed names only: `hash, name_hash64, name, source`. With
`--keep` the names already in the output file are kept, so runs over different
sources accumulate. The names are lower-cased: both hashes fold case, so the
original capitalisation is not recoverable from them.
"""

import argparse
import csv
import re
import sys
import zlib
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import script_tree

TABLE = Path(__file__).resolve().parent.parent / "handoff" / "script-string-hashes.tsv"
RUN = re.compile(rb"[A-Za-z0-9_./\\:@ +\-]{2,96}")
SPLIT = re.compile(rb"[./\\:@ +\-]+")
CHUNK = 64 << 20


def joaat_batch(tokens):
    """joaat of many byte strings at once; tokens are grouped by length."""
    out = {}
    by_length = {}
    for token in tokens:
        by_length.setdefault(len(token), []).append(token)
    for length, group in by_length.items():
        block = np.frombuffer(b"".join(group), dtype=np.uint8).reshape(len(group), length)
        value = np.zeros(len(group), dtype=np.uint32)
        for column in range(length):
            value += block[:, column]
            value += value << np.uint32(10)
            value ^= value >> np.uint32(6)
        value += value << np.uint32(3)
        value ^= value >> np.uint32(11)
        value += value << np.uint32(15)
        for token, hashed in zip(group, value.tolist()):
            out[token] = hashed
    return out


def tokens(data):
    """Distinct lower-cased candidates in a block: printable runs and their parts."""
    found = set()
    for run in RUN.findall(data):
        run = run.strip().lower()
        if len(run) < 2:
            continue
        found.add(run)
        parts = [part for part in SPLIT.split(run) if len(part) >= 2]
        if len(parts) > 1:
            found.update(parts)
    return found


def blocks(path, index=None):
    """Yield blocks of bytes: the file itself, or its decoded zlib streams."""
    if index is None:
        with path.open("rb") as handle:
            while True:
                data = handle.read(CHUNK)
                if not data:
                    return
                yield data
        return
    with index.open(encoding="utf-8", newline="") as handle:
        ranges = sorted((int(row["start"], 16), int(row["end"], 16))
                        for row in csv.DictReader(handle, delimiter="\t")
                        if row["kind"] == "zlib")
    pending, size = [], 0
    with path.open("rb") as handle:
        for start, end in ranges:
            handle.seek(start)
            try:
                decoded = zlib.decompress(handle.read(end - start))
            except zlib.error:
                continue
            pending.append(decoded)
            size += len(decoded)
            if size >= CHUNK:
                yield b"\0".join(pending)
                pending, size = [], 0
    if pending:
        yield b"\0".join(pending)


def word_column(spec):
    """Candidates from one column of a TSV, given as `path:column`."""
    path, _, column = spec.rpartition(":")
    found = set()
    with Path(path).open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle, delimiter="\t"):
            try:
                found |= tokens(row[column].encode("ascii"))
            except UnicodeEncodeError:
                continue
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("sources", type=Path, nargs="*")
    parser.add_argument("--index", type=Path,
                        help="stream index of the single source: scan its decoded zlib "
                             "streams instead of the raw file")
    parser.add_argument("--words", action="append", default=[], metavar="TSV:COLUMN",
                        help="take candidates from one column of a table")
    parser.add_argument("--table", type=Path, default=TABLE)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--keep", action="store_true",
                        help="keep the names already present in --out")
    args = parser.parse_args()
    if args.index and len(args.sources) != 1:
        parser.error("--index goes with exactly one source")

    wanted = {}
    with args.table.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle, delimiter="\t"):
            wanted.setdefault(int(row["joaat"], 16), set()).add(int(row["name_hash64"], 16))
    targets = np.array(sorted(wanted), dtype=np.uint32)

    confirmed = {}
    if args.keep and args.out and args.out.is_file():
        with args.out.open(encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle, delimiter="\t"):
                confirmed[(int(row["hash"], 16), int(row["name_hash64"], 16))] = (
                    row["name"], row["source"])

    seen = set()
    counts = {"tested": 0, "joaat": 0, "rejected": 0}

    def test(found, label):
        found -= seen
        seen.update(found)
        counts["tested"] += len(found)
        hashes = joaat_batch(found)
        values = np.fromiter(hashes.values(), dtype=np.uint32, count=len(hashes))
        hits = np.isin(values, targets)
        for token, hit in zip(hashes, hits.tolist()):
            if not hit:
                continue
            counts["joaat"] += 1
            text = token.decode("ascii")
            wide = script_tree.name_hash64(text)
            if wide in wanted[hashes[token]]:
                confirmed.setdefault((hashes[token], wide), (text, label))
            else:
                counts["rejected"] += 1

    for spec in args.words:
        before = len(confirmed)
        label = Path(spec.rpartition(":")[0]).name
        test(word_column(spec), label)
        print(f"{label}\tnew_names\t{len(confirmed) - before}")
    for source in args.sources:
        before = len(confirmed)
        for data in blocks(source, args.index):
            test(tokens(data), source.name)
        print(f"{source.name}\tnew_names\t{len(confirmed) - before}")

    total = sum(len(values) for values in wanted.values())
    print(f"candidates_tested\t{counts['tested']}")
    print(f"joaat_matches\t{counts['joaat']}")
    print(f"rejected_by_64_bit_hash\t{counts['rejected']}")
    print(f"strings_in_table\t{total}")
    print(f"strings_confirmed\t{len(confirmed)}")
    if args.out:
        with args.out.open("w", encoding="utf-8", newline="\n") as out:
            out.write("hash\tname_hash64\tname\tsource\n")
            for (short, wide), (text, source) in sorted(confirmed.items()):
                out.write(f"0x{short:08x}\t0x{wide:016x}\t{text}\t{source}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
