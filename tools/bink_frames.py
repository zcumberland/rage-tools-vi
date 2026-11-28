"""Check every indexed Bink2 movie against its own frame table.

`tools/bink_index.py` accepts a container on its header fields and its extent. This
tool reads the next level down. After the 0x30-byte header a Bink2 container has:

```
+0x20  u32              frame-rate divider
+0x24  u32              video flags
+0x28  u32              audio track count N
+0x2c  u32              (one more word in revision 'n')
+0x30  u32[N] * 3       three per-track words (track size, rate and flags, id)
       u32[frames + 1]  frame offsets from the container start; bit 0 marks a keyframe
```

A movie passes when all of these hold:

- the first offset is exactly where the table ends,
- the offsets are strictly increasing,
- the last offset is `payload size + 8`, the end of the container,
- the largest gap between offsets equals the header's `largest frame size`,
- both frame counts in the header agree.

That checks the frames against the declared count and sizes. It does not decode a
picture: no Bink2 video decoder is assumed here.

    python3 tools/bink_frames.py story000.rpf --index output/index/story000-bink.tsv
"""

import argparse
import struct
import sys
from pathlib import Path

HEADER = 0x30
MAX_TRACKS = 256


def check(handle, start):
    """(fields, error) for the container at `start`."""
    handle.seek(start)
    head = handle.read(HEADER)
    if len(head) < HEADER or head[:3] != b"KB2":
        return None, "no magic"
    payload, frames, largest, frames2 = struct.unpack_from("<4I", head, 4)
    tracks = struct.unpack_from("<I", head, 0x28)[0]
    if frames != frames2:
        return None, "frame counts differ"
    if tracks > MAX_TRACKS:
        return None, "implausible track count"
    table_at = HEADER + 12 * tracks
    handle.seek(start + table_at)
    raw = handle.read(4 * (frames + 1))
    if len(raw) < 4 * (frames + 1):
        return None, "table past end of file"
    words = struct.unpack(f"<{frames + 1}I", raw)
    offsets = [word & ~1 for word in words]
    keyframes = sum(word & 1 for word in words[:-1])
    fields = {"frames": frames, "tracks": tracks, "keyframes": keyframes,
              "payload": payload, "revision": chr(head[3])}
    if offsets[0] != table_at + len(raw):
        return fields, "first frame not at table end"
    gaps = [b - a for a, b in zip(offsets, offsets[1:])]
    if any(gap <= 0 for gap in gaps):
        return fields, "offsets not increasing"
    if offsets[-1] != payload + 8:
        return fields, "last offset is not the container end"
    if max(gaps) != largest:
        return fields, "largest frame differs"
    return fields, None


def starts(index):
    with index.open() as handle:
        next(handle)
        for line in handle:
            cells = line.rstrip("\n").split("\t")
            if cells and cells[0] == "bink":
                yield int(cells[1], 16)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--index", type=Path, required=True,
                        help="side index written by bink_index.py")
    parser.add_argument("--show", action="store_true", help="list every failing movie")
    args = parser.parse_args(argv)

    for path in (args.archive, args.index):
        if not path.is_file():
            sys.exit(f"missing {path}")
    passed = frames = keyframes = total = 0
    errors = {}
    tracks = {}
    revisions = {}
    with args.archive.open("rb") as handle:
        for start in starts(args.index):
            total += 1
            fields, error = check(handle, start)
            if error:
                errors[error] = errors.get(error, 0) + 1
                if args.show:
                    print(f"  +0x{start:x}: {error}")
                continue
            passed += 1
            frames += fields["frames"]
            keyframes += fields["keyframes"]
            tracks[fields["tracks"]] = tracks.get(fields["tracks"], 0) + 1
            revisions[fields["revision"]] = revisions.get(fields["revision"], 0) + 1
    print(f"{args.archive.name}: movies {total:,}, frame table verified {passed:,}")
    print(f"  frames {frames:,}  keyframes {keyframes:,}")
    print("  audio tracks:", ", ".join(f"{k}={v}" for k, v in sorted(tracks.items())))
    print("  revisions:", ", ".join(f"{k}={v}" for k, v in sorted(revisions.items())))
    for key, value in sorted(errors.items(), key=lambda item: -item[1]):
        print(f"  failed: {key} x{value}")
    return 0 if passed == total and total else 1


if __name__ == "__main__":
    sys.exit(main())
