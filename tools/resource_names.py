"""Recover embedded resource names from decoded payloads, without the encrypted TOC.

A resource's own file path lives in the per-pack table of contents, which is encrypted,
so it cannot be recovered in-bounds. But the payload streams are compressed, not
encrypted, and decode to headerless RAGE *paged* resources (an 8-byte zeroed vtable slot
followed by a `0x5...`/`0x6...` system/graphics page pointer). Many of those resources
carry their own internal names in plaintext -- a texture dictionary lists its texture
names (`shotgun_glass_crack_decals`), a drawable names its models and shaders, and so on.

This reads each `zlib` stream in an archive index, decompresses it, and extracts the
readable names embedded in the bytes. It writes only the names (metadata) and the stream
offset they came from -- never payload bytes -- so a named-content view of each
offset-addressed stream is built from the stream itself, with the archive cipher untouched.

    python3 tools/resource_names.py textures.rpf --index output/index/textures.tsv
    python3 tools/resource_names.py textures.rpf --index output/index/textures.tsv \
        --out handoff/resource-names.tsv
"""

import argparse
import csv
import re
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import script_tree

# A readable run of bytes; RAGE internal names are ascii.
RUN = re.compile(rb"[ -~]{4,}")
# An internal name: a lowercase identifier. RAGE texture, model and shader names are
# lowercase, digits and underscores only. Insisting on lowercase (no uppercase, no
# punctuation) rejects the base64-ish ascii that random payload bytes produce.
NAME = re.compile(r"^[a-z][a-z0-9_]{3,63}$")
VOWEL = re.compile(r"[aeiou]")
# four or more consonants in a row: a word rarely has them, binary runs do (sgtlu)
CONSONANTS = re.compile(r"[bcdfghjklmnpqrstvwxyz]{4,}")


def is_word(token):
    """A real word token: >=4 letters, a vowel, no long consonant run."""
    return (sum(c.isalpha() for c in token) >= 4
            and VOWEL.search(token)
            and not CONSONANTS.search(token))


def paged(head):
    """True if the decoded head looks like a RAGE paged resource."""
    if len(head) < 12:
        return False
    if int.from_bytes(head[0:8], "little") != 0:
        return False
    return (int.from_bytes(head[8:12], "little") >> 28) in (5, 6, 0xD, 0xE)


def looks_like_name(text):
    if not NAME.match(text) or not VOWEL.search(text):
        return False
    # A deliberate name is several underscore-joined tokens (blip_ambient_bar,
    # vfx_pd_blood_splatter_ab). Requiring that structure rejects the lowercase runs that
    # random payload bytes produce (ogwggfvfh, z3u3u3u3), which have no word boundaries.
    tokens = text.split("_")
    if len(tokens) < 2 or any(not t for t in tokens):
        return False
    # at least one token is a real word (is_word); other tokens may be short
    # abbreviations (vfx, nm, tar, 01).
    if not any(is_word(t) for t in tokens):
        return False
    # reject a run dominated by one repeated character (aaaa, xxxx)
    return max(text.count(c) for c in set(text)) <= len(text) * 0.6


def names_in(data):
    out = set()
    for match in RUN.finditer(data):
        text = match.group().decode("latin1")
        if looks_like_name(text):
            out.add(text)
    return out


def streams(index):
    with index.open(newline="") as handle:
        for row in csv.DictReader(handle, delimiter="\t"):
            if row["kind"] == "zlib":
                yield int(row["start"], 16), int(row["end"], 16)


def harvest(archive, index):
    """Yield (stream_start, name) for every embedded name, stream by stream."""
    with archive.open("rb") as handle:
        for start, end in streams(index):
            handle.seek(start)
            try:
                data = zlib.decompress(handle.read(end - start))
            except zlib.error:
                continue
            for name in sorted(names_in(data)):
                yield start, name


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    if not args.archive.is_file():
        sys.exit(f"missing {args.archive}")
    if not args.index.is_file():
        sys.exit(f"missing {args.index}")

    rows = list(harvest(args.archive, args.index))
    streams_named = len({start for start, _ in rows})
    distinct = sorted({name for _, name in rows})
    print(f"{args.archive.name}: {len(rows):,} embedded names "
          f"({len(distinct):,} distinct) across {streams_named:,} streams")
    for name in distinct[:20]:
        print(f"  {name}")

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write("archive\tstream\tname\tjoaat\tjoaat_lower\n")
            for start, name in rows:
                handle.write(f"{args.archive.name}\t0x{start:x}\t{name}"
                             f"\t0x{script_tree.joaat(name):08x}"
                             f"\t0x{script_tree.joaat(name.lower()):08x}\n")
        print(f"wrote {args.out} ({len(rows):,} rows)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
