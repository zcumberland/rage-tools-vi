"""Why do more pack headers exist than the corpus pass counts packs?

Three counts of "packs" exist per archive and they differ:

- `handoff/header-census-full.tsv`: every pack header found in the archive,
- `output/index/<name>-packfront.tsv`: front regions found in the unclassified remainder
  (`tools/unclassified_packs.py`), which excludes the first pack, already labelled `front`,
- `handoff/corpus-pass/pack-model-<name>.tsv`: packs the model fit reports. That fit
  skips a pack whose window holds no stream or whose declared count is zero.

This tool lines the three up by offset and says, for each census header without a
model row, which of the two skip conditions applies. The window of a pack runs from its
front end to the next header, as in `tools/pack_model_fit.py`. A census header that the
front finder did not see is looked up in the indexes, and the kind of the classified
range that contains its whole front region is reported. No archive is read.

    python3 tools/pack_census_gap.py
    python3 tools/pack_census_gap.py --out handoff/pack-census-gap.tsv
"""

import argparse
import bisect
import csv
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CENSUS = ROOT / "handoff/header-census-full.tsv"
MODELS = ROOT / "handoff/corpus-pass"
INDEX = ROOT / "output/index"


def rows(path):
    with path.open(newline="") as handle:
        yield from csv.DictReader(handle, delimiter="\t")


def census():
    packs = defaultdict(list)
    for row in rows(CENSUS):
        name = row["archive"].removesuffix(".rpf")
        packs[name].append((int(row["offset"], 16), int(row["count"]),
                            int(row["front_end"])))
    return {name: sorted(items) for name, items in packs.items()}


def offsets(path, column, kind=None):
    if not path.is_file():
        return None
    return {int(row[column], 16) for row in rows(path)
            if kind is None or row["kind"] == kind}


def stream_starts(name):
    path = INDEX / f"{name}.tsv"
    if not path.is_file():
        return None
    return sorted(int(row["start"], 16) for row in rows(path) if row["kind"] == "zlib")


def covering(name, spans):
    """Count, per kind, the (start, end) spans lying wholly inside one classified range."""
    ranges = []
    for path in [INDEX / f"{name}.tsv", *sorted(INDEX.glob(f"{name}-*.tsv"))]:
        for row in rows(path):
            if row["kind"] != "unclassified":
                ranges.append((int(row["start"], 16), int(row["end"], 16), row["kind"]))
    ranges.sort()
    starts = [start for start, _e, _k in ranges]
    kinds = defaultdict(int)
    for start, end in spans:
        position = bisect.bisect_right(starts, start) - 1
        inside = position >= 0 and ranges[position][1] >= end
        kinds[ranges[position][2] if inside else "not inside one range"] += 1
    return dict(kinds)


def classify(name, packs):
    """Yield (offset, reason) for every census header without a model row."""
    modelled = offsets(MODELS / f"pack-model-{name}.tsv", "pack") or set()
    starts = stream_starts(name)
    for position, (offset, declared, front_end) in enumerate(packs):
        if offset in modelled:
            continue
        if declared <= 0:
            yield offset, "declares no entries"
            continue
        if starts is None:
            yield offset, "no index"
            continue
        low = offset + front_end
        high = packs[position + 1][0] if position + 1 < len(packs) else float("inf")
        count = bisect.bisect_left(starts, high) - bisect.bisect_left(starts, low)
        yield offset, "no stream in window" if count == 0 else "has streams, not modelled"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    if not CENSUS.is_file():
        sys.exit(f"missing {CENSUS}")

    table = []
    totals = defaultdict(int)
    print("archive\tcensus\tfronts+1\tmodelled\tunmodelled\treasons")
    for name, packs in sorted(census().items()):
        fronts = offsets(INDEX / f"{name}-packfront.tsv", "start", "pack_front")
        modelled = offsets(MODELS / f"pack-model-{name}.tsv", "pack") or set()
        reasons = defaultdict(int)
        for offset, reason in classify(name, packs):
            reasons[reason] += 1
            table.append((name, f"0x{offset:x}", reason))
        census_offsets = {offset for offset, _c, _f in packs}
        unseen = [] if fronts is None else [
            (offset, offset + front_end) for offset, _c, front_end in packs
            if offset and offset not in fronts]
        missing = len(unseen)
        extra = "" if fronts is None else len(fronts - census_offsets)
        totals["census"] += len(packs)
        totals["modelled"] += len(modelled)
        for reason, count in reasons.items():
            totals[reason] += count
        text = ", ".join(f"{reason} {count}" for reason, count in sorted(reasons.items()))
        shown = "-" if fronts is None else len(fronts) + 1
        print(f"{name}\t{len(packs)}\t{shown}\t{len(modelled)}\t"
              f"{sum(reasons.values())}\t{text}"
              + (f"\t[census only {missing}, inside {covering(name, unseen)}; "
                 f"fronts only {extra}]" if missing or extra else ""))
    print("total\t" + "\t".join(f"{key}={value}" for key, value in totals.items()))
    if args.out:
        with args.out.open("w", newline="\n") as handle:
            handle.write("archive\tpack\treason\n")
            for row in table:
                handle.write("\t".join(row) + "\n")
        print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
