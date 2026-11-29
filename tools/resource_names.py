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
    python3 tools/resource_names.py textures.rpf data.rpf anim.rpf packs.rpf \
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


ROOT = Path(__file__).resolve().parent.parent


def resolve_index(archive, args):
    """The index for an archive: --index when a single archive is given, else
    <index-dir>/<stem>.tsv."""
    if args.index is not None:
        return args.index
    return args.index_dir / f"{archive.stem}.tsv"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("archives", type=Path, nargs="+")
    parser.add_argument("--index", type=Path,
                        help="index for a single archive; otherwise derived per archive")
    parser.add_argument("--index-dir", type=Path, default=ROOT / "output/index")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    if args.index is not None and len(args.archives) != 1:
        parser.error("--index applies to a single archive; use --index-dir for many")

    handle = None
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        handle = args.out.open("w", encoding="utf-8", newline="\n")
        handle.write("archive\tstream\tname\tjoaat\tjoaat_lower\n")

    grand_rows = grand_streams = 0
    all_names = set()
    for archive in args.archives:
        index = resolve_index(archive, args)
        if not archive.is_file() or not index.is_file():
            print(f"{archive.name}: skipped (missing archive or index)")
            continue
        rows = list(harvest(archive, index))
        distinct = {name for _, name in rows}
        streams_named = len({start for start, _ in rows})
        all_names |= distinct
        grand_rows += len(rows)
        grand_streams += streams_named
        print(f"{archive.name}: {len(rows):,} embedded names "
              f"({len(distinct):,} distinct) across {streams_named:,} streams")
        if handle is not None:
            for start, name in rows:
                handle.write(f"{archive.name}\t0x{start:x}\t{name}"
                             f"\t0x{script_tree.joaat(name):08x}"
                             f"\t0x{script_tree.joaat(name.lower()):08x}\n")

    if handle is not None:
        handle.close()
        print(f"wrote {args.out} ({grand_rows:,} rows, "
              f"{len(all_names):,} distinct, {grand_streams:,} streams)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
