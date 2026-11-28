#!/usr/bin/env python3
"""Verify the `CHKS` checksum of every metadata record in an archive.

The trailer is written by the metadata writer itself (`FUN_144083410`, tail at
`0x14408371e`). After the `LRSC` block it stores, in this order:

    +0x00  "CHKS"
    +0x04  u32 BE  0x14                 chunk length
    +0x08  u32 BE  total record size    written after the hash
    +0x0c  u32 BE  checksum             written after the hash
    +0x10  u8      0x7a                 format version byte ('z')
    +0x11  3 bytes 0x70                 the buffer's fill, never written

and the checksum is `FUN_144dd1900(buffer, total_size, 0x3fac7125)`: Jenkins
one-at-a-time with seed `0x3fac7125` over the **whole record**, each byte
**sign-extended** (`movsx`), computed while the size and checksum words are
still zero. The trailer is conditional on a writer flag, but every record in the
shipped archives carries it.

    python3 tools/chks_verify.py script.rpf --index output/index/script.tsv
    python3 tools/chks_verify.py levels.rpf --index output/index/levels.tsv --limit 5000

Exit status 0 when every record with a trailer verifies, 1 otherwise.
"""

import argparse
import struct
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import script_meta as sm

SEED = 0x3FAC7125
TRAILER = 20
VERSION = 0x7A
MASK = 0xFFFFFFFF


def signed_joaat(data, seed=SEED):
    """Jenkins one-at-a-time with sign-extended bytes, as the executable does it."""
    value = seed
    for byte in np.frombuffer(data, dtype=np.int8).tolist():
        value = (value + byte) & MASK
        value = (value + (value << 10)) & MASK
        value ^= value >> 6
    value = (value + (value << 3)) & MASK
    value ^= value >> 11
    value = (value + (value << 15)) & MASK
    return value


def trailer(body):
    """Return (size, checksum, version) from the record's last 20 bytes, or None."""
    if len(body) < TRAILER or body[-TRAILER:-TRAILER + 4] != b"CHKS":
        return None
    length, size, checksum = struct.unpack_from(">III", body, len(body) - TRAILER + 4)
    if length != TRAILER:
        return None
    return size, checksum, body[-4]


def compute(body):
    """Checksum of a record as the writer computes it: size and checksum words zero."""
    blank = bytearray(body)
    blank[-12:-4] = bytes(8)
    return signed_joaat(bytes(blank))


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=0, help="stop after this many records")
    parser.add_argument("--show", type=int, default=3, help="records to print")
    args = parser.parse_args()

    records = with_trailer = size_ok = checksum_ok = 0
    versions = {}
    failures = []
    for position, body in sm.streams(args.archive, args.index):
        records += 1
        fields = trailer(body)
        if fields is None:
            continue
        with_trailer += 1
        size, stored, version = fields
        versions[version] = versions.get(version, 0) + 1
        computed = compute(body)
        size_ok += size == len(body)
        checksum_ok += computed == stored
        if computed != stored or size != len(body):
            failures.append((position, len(body), size, stored, computed))
        if with_trailer <= args.show:
            print(f"record {position}: {len(body)} bytes  size 0x{size:x}  "
                  f"stored 0x{stored:08x}  computed 0x{computed:08x}")
        if args.limit and records >= args.limit:
            break

    print("field\tcount")
    print(f"records\t{records}")
    print(f"with_chks\t{with_trailer}")
    print(f"size_matches\t{size_ok}")
    print(f"checksum_matches\t{checksum_ok}")
    for version, count in sorted(versions.items()):
        print(f"version_0x{version:02x}\t{count}")
    for position, length, size, stored, computed in failures[:10]:
        print(f"MISMATCH record {position}: {length} bytes  size 0x{size:x}  "
              f"stored 0x{stored:08x}  computed 0x{computed:08x}")
    return 0 if with_trailer and not failures else 1


if __name__ == "__main__":
    sys.exit(main())
