#!/usr/bin/env python3
"""Find RIP-relative references to a virtual address in a PE image's `.text`.

A `lea`/`mov`/`call`/`jmp` that addresses its target RIP-relatively ends in a
32-bit displacement `target - (address_after_displacement)`. This scans every
byte offset of `.text` for a displacement that lands on the target, which finds
every such reference without a disassembler. A hit is a candidate: the four
bytes can also be an immediate that happens to match, so the instruction bytes
before each hit are printed for a decision.

    python3 tools/pe_xref.py --exe game.exe 0x14617a420
    python3 tools/pe_xref.py --exe game.exe 0x14617a420 --trailing 0 1 4

`--trailing` lists how many immediate bytes may follow the displacement (0 for a
plain `lea`, 1 or 4 for `cmp/mov [rip+x], imm`). `--function` prints the start of
the enclosing function from `.pdata` for each hit.
"""

import argparse
import struct
import sys
from pathlib import Path

import numpy as np


def sections(data):
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    count = struct.unpack_from("<H", data, pe + 6)[0]
    optional = struct.unpack_from("<H", data, pe + 20)[0]
    base = struct.unpack_from("<Q", data, pe + 24 + 24)[0]
    table = pe + 24 + optional
    out = []
    for index in range(count):
        entry = table + index * 40
        name = data[entry:entry + 8].rstrip(b"\0").decode("ascii", "replace")
        vsize, rva, rawsize, raw = struct.unpack_from("<IIII", data, entry + 8)
        out.append((name, base + rva, vsize, raw, rawsize))
    return base, out


def find_section(secs, name):
    for section in secs:
        if section[0] == name:
            return section
    raise SystemExit(f"no {name} section")


def xrefs(data, secs, target, trailing=(0,)):
    """Yield (va_of_displacement, trailing_bytes) for every RIP-relative hit."""
    _, va, vsize, raw, rawsize = find_section(secs, ".text")
    size = min(vsize, rawsize)
    blob = np.frombuffer(data, dtype=np.uint8, count=size, offset=raw).astype(np.int64)
    disp = blob[:-3] | (blob[1:-2] << 8) | (blob[2:-1] << 16) | (blob[3:] << 24)
    disp = np.where(disp >= 1 << 31, disp - (1 << 32), disp)
    address = va + np.arange(len(disp), dtype=np.int64)
    for extra in trailing:
        hits = np.nonzero(address + 4 + extra + disp == target)[0]
        for hit in hits:
            yield int(address[hit]), extra


def function_table(data, secs, base):
    _, va, vsize, raw, rawsize = find_section(secs, ".pdata")
    count = min(vsize, rawsize) // 12
    table = np.frombuffer(data, dtype="<u4", count=count * 3, offset=raw).reshape(-1, 3)
    return table[:, 0].astype(np.int64) + base, table[:, 1].astype(np.int64) + base


def enclosing(starts, ends, address):
    index = int(np.searchsorted(starts, address, side="right")) - 1
    if index >= 0 and address < ends[index]:
        return int(starts[index]), int(ends[index])
    return None


def va_to_file(secs, address):
    for _, va, vsize, raw, rawsize in secs:
        if va <= address < va + min(vsize, rawsize):
            return raw + address - va
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("targets", nargs="+", help="virtual addresses (hex)")
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--trailing", type=int, nargs="+", default=[0])
    parser.add_argument("--function", action="store_true",
                        help="print the enclosing function from .pdata")
    parser.add_argument("--context", type=int, default=8,
                        help="instruction bytes to print before the displacement")
    args = parser.parse_args()

    data = args.exe.read_bytes()
    base, secs = sections(data)
    starts = ends = None
    if args.function:
        starts, ends = function_table(data, secs, base)
    status = 1
    for text in args.targets:
        target = int(text, 16)
        print(f"target 0x{target:x}")
        for address, extra in sorted(xrefs(data, secs, target, args.trailing)):
            status = 0
            offset = va_to_file(secs, address)
            before = data[offset - args.context:offset].hex(" ")
            line = f"  disp at 0x{address:x}  trailing {extra}  bytes before: {before}"
            if args.function:
                span = enclosing(starts, ends, address)
                line += f"  function 0x{span[0]:x}..0x{span[1]:x}" if span else "  function ?"
            print(line)
    return status


if __name__ == "__main__":
    sys.exit(main())
