#!/usr/bin/env python3
"""Disassemble a virtual-address range of a PE image with capstone.

    uv run --with capstone python tools/pe_disasm.py --exe game.exe 0x144083410 0x14408376f
    uv run --with capstone python tools/pe_disasm.py --exe game.exe 0x144083410 --function

`--function` takes the end of the range from the `.pdata` entry that contains the
start address. RIP-relative operands are annotated with their absolute target, and
with the string or the eight bytes found there when the target is in the file.
capstone is not a project dependency; `uv run --with capstone` supplies it.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pe_xref


def describe(data, secs, target):
    offset = pe_xref.va_to_file(secs, target)
    if offset is None:
        return ""
    raw = data[offset:offset + 8]
    text = data[offset:offset + 48].split(b"\0")[0]
    if len(text) >= 4 and all(32 <= byte < 127 for byte in text):
        return f' "{text.decode()}"'
    return f" [{raw.hex(' ')}]"


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("start")
    parser.add_argument("end", nargs="?")
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--function", action="store_true")
    args = parser.parse_args()

    try:
        import capstone
        from capstone import x86_const
    except ImportError:
        raise SystemExit("capstone missing: run with `uv run --with capstone python ...`")

    data = args.exe.read_bytes()
    base, secs = pe_xref.sections(data)
    start = int(args.start, 16)
    if args.function:
        starts, ends = pe_xref.function_table(data, secs, base)
        span = pe_xref.enclosing(starts, ends, start)
        if span is None:
            raise SystemExit(f"0x{start:x} is not inside a .pdata function")
        start, end = span if args.end is None else (start, span[1])
    elif args.end:
        end = int(args.end, 16)
    else:
        end = start + 0x100
    offset = pe_xref.va_to_file(secs, start)
    if offset is None:
        raise SystemExit(f"0x{start:x} is not in a file-backed section")

    engine = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)
    engine.detail = True
    for ins in engine.disasm(data[offset:offset + end - start], start):
        note = ""
        for operand in ins.operands:
            if operand.type == x86_const.X86_OP_MEM and operand.mem.base == x86_const.X86_REG_RIP:
                target = ins.address + ins.size + operand.mem.disp
                note = f"   ; 0x{target:x}{describe(data, secs, target)}"
        print(f"0x{ins.address:x}  {ins.mnemonic:8s} {ins.op_str}{note}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
