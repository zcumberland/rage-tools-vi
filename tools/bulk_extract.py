#!/usr/bin/env python3
"""Parallel extraction of zlib spans, bounded by known decoded sizes.

A stream that fails to decode, or that does not match its indexed decoded length, is
rejected: nothing is written for it, it is listed in the rejects table next to the
manifest, the run continues, and the exit status is 1 when any stream was rejected.
`--fail-fast` stops at the first rejection instead.
"""
import argparse
import csv
import hashlib
import mmap
import sys
import time
import zlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

MM = None


def extract_one(task):
    start, end, expected, outdir = task
    if expected > 0:
        decoder = zlib.decompressobj()
        decoded = decoder.decompress(MM[start:end], expected + 1)
        if len(decoded) != expected or not decoder.eof:
            raise ValueError(
                f"zlib stream at 0x{start:x} does not match indexed decoded length {expected}")
    else:
        decoded = zlib.decompress(MM[start:end])
    digest = hashlib.sha256(decoded).hexdigest()
    shard = Path(outdir) / f"{start >> 24:02x}"
    shard.mkdir(parents=True, exist_ok=True)
    path = shard / f"{start:016x}.bin"
    path.write_bytes(decoded)
    return start, end, end - start, len(decoded), digest, str(path)


def rejects_path(manifest):
    return manifest.with_name(manifest.stem + ".rejects.tsv")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("archive", type=Path)
    parser.add_argument("index", type=Path)
    parser.add_argument("out_dir", type=Path)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--archive-name")
    parser.add_argument("--batch", type=int, default=4096)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--fail-fast", action="store_true",
                        help="stop at the first rejected stream instead of skipping it")
    parser.add_argument("--rejects", type=Path,
                        help="rejects table (default: <manifest stem>.rejects.tsv)")
    args = parser.parse_args(argv)

    rows = []
    with args.index.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle, delimiter="\t"):
            if row["kind"] != "zlib":
                continue
            if args.archive_name and row.get("archive") and row["archive"] != args.archive_name:
                continue
            rows.append((int(row["start"], 16), int(row["end"], 16), int(row["decoded_bytes"] or 0)))
    if args.limit:
        rows = rows[: args.limit]

    global MM
    manifest = args.manifest or (args.out_dir / "manifest.tsv")
    manifest.parent.mkdir(parents=True, exist_ok=True)
    rejects = args.rejects or rejects_path(manifest)
    rejected = []
    started = time.monotonic()
    done = 0
    skipped = 0
    decoded_total = 0
    stored_total = 0
    with args.archive.open("rb") as handle, \
            mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as MM:
        if hasattr(MM, "madvise"):
            try:
                MM.madvise(mmap.MADV_RANDOM)
            except OSError:
                pass
        with manifest.open("w", newline="", encoding="utf-8") as output:
            writer = csv.writer(output, delimiter="\t", lineterminator="\n")
            writer.writerow(["start", "end", "stored_bytes", "decoded_bytes", "sha256", "path"])
            with ThreadPoolExecutor(max_workers=args.workers) as pool:
                for offset in range(0, len(rows), args.batch):
                    batch = rows[offset:offset + args.batch]
                    futures = []
                    submitted = {}
                    for start, end, expected in batch:
                        path = args.out_dir / f"{start >> 24:02x}" / f"{start:016x}.bin"
                        if args.resume and path.is_file() and path.stat().st_size == expected:
                            digest = hashlib.sha256(path.read_bytes()).hexdigest()
                            writer.writerow([f"0x{start:x}", f"0x{end:x}", end - start, expected, digest, str(path)])
                            decoded_total += expected
                            stored_total += end - start
                            done += 1
                            skipped += 1
                        else:
                            future = pool.submit(extract_one, (start, end, expected, str(args.out_dir)))
                            futures.append(future)
                            submitted[future] = (start, end, expected)
                    for future in as_completed(futures):
                        try:
                            start, end, stored, decoded, digest, path = future.result()
                        except (ValueError, zlib.error) as error:
                            if args.fail_fast:
                                for pending in futures:
                                    pending.cancel()
                                raise
                            rejected.append((*submitted[future], str(error)))
                            continue
                        writer.writerow([f"0x{start:x}", f"0x{end:x}", stored, decoded, digest, path])
                        stored_total += stored
                        decoded_total += decoded
                        done += 1
                    output.flush()
                    if hasattr(MM, "madvise"):
                        try:
                            MM.madvise(mmap.MADV_DONTNEED)
                        except OSError:
                            pass
    rejected.sort()
    if rejected:
        with rejects.open("w", newline="", encoding="utf-8") as output:
            writer = csv.writer(output, delimiter="\t", lineterminator="\n")
            writer.writerow(["start", "end", "stored_bytes", "indexed_decoded_bytes", "reason"])
            for start, end, expected, reason in rejected:
                writer.writerow([f"0x{start:x}", f"0x{end:x}", end - start, expected, reason])
    elif rejects.is_file():
        rejects.unlink()
    elapsed = time.monotonic() - started
    print(
        f"streams={done} skipped={skipped} rejected={len(rejected)} stored={stored_total} "
        f"decoded={decoded_total} elapsed={elapsed:.2f}s workers={args.workers} manifest={manifest}"
    )
    if rejected:
        print(f"rejected {len(rejected)} stream(s), not written; see {rejects}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
