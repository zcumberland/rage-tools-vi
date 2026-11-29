"""Build the RPF9 archive explorer: a browsable page over the recovered findings.

A payload's own file name lives in the encrypted table of contents and is not recovered,
so the explorer shows, per archive, the *findings* instead: decode coverage, the kinds of
range the index tiles the archive with, and -- for the archives whose resources were
harvested -- every content name read from a stream's own bytes, tied to its offset.

Inputs are all committed/derived artifacts:
  - handoff/index-coverage.tsv   (size, classified bytes per archive)
  - handoff/corpus-pass.tsv      (packs / exact packs per archive)
  - output/index/<archive>.tsv   (per-range kinds and offsets)
  - handoff/resource-names.tsv   (embedded content names per stream)
  - handoff/asset-names.tsv      (original asset paths from the manifests)

Output (into --out, default output/explorer, untracked): index.html, index.json and one
<archive>.json per archive. Names are interned per archive so the largest file stays small.

    python3 tools/explorer_build.py
    python3 tools/explorer_build.py --out output/explorer
"""

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

ROLES = {
    "anim": "Animation dictionaries (clip dicts)",
    "appdata0": "App / user data",
    "audio": "ADAT audio banks (Opus / XMA2 / PCM)",
    "common": "Content manifests and setup data",
    "core_bvh4": "BVH4 collision / bounds descriptors",
    "core_licenses_data": "License data",
    "core_restofworld": "Core 'rest of world' assets",
    "core_restofworld001": "Core manifest pack",
    "data": "Game metadata: entities, weapons, vehicles, vfx",
    "levels": "World map: props, vegetation, vehicles",
    "movies": "Bink2 video (.bk2)",
    "navmeshes": "Navigation meshes",
    "packs": "Ped / clothing / animal bounds, vehicles",
    "script": "Script container (PSIN metadata + blob)",
    "shaders": "SGD5 shader data",
    "shared_minigame000": "Minigame assets",
    "shared_minigame000_bvh4": "Minigame BVH4 bounds",
    "story000": "Story-mode assets",
    "story000_bvh4": "Story BVH4 bounds",
    "story000_restofworld": "Story 'rest of world'",
    "story000_script": "Story scripts (XOR-keyed blocks)",
    "textures": "Texture dictionaries (UI, blips, vfx)",
}


def read_tsv(path):
    if not path.is_file():
        return []
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


def load_meta():
    """size + classified bytes + pack counts, per archive stem."""
    meta = {}
    for row in read_tsv(ROOT / "handoff/index-coverage.tsv"):
        meta[row["archive"]] = {
            "size": int(row["size"]),
            "classified": int(row["merged_classified"]),
        }
    for row in read_tsv(ROOT / "handoff/corpus-pass.tsv"):
        stem = row["archive"].removesuffix(".rpf")
        meta.setdefault(stem, {})
        meta[stem]["packs"] = int(row["packs"])
        meta[stem]["exact_packs"] = int(row["exact_packs"])
    return meta


def names_by_stream():
    """archive stem -> {stream_offset_int: [names]}."""
    out = defaultdict(lambda: defaultdict(list))
    for row in read_tsv(ROOT / "handoff/resource-names.tsv"):
        stem = row["archive"].removesuffix(".rpf")
        out[stem][int(row["stream"], 16)].append(row["name"])
    return out


def index_facts(stem):
    """kind counts and a {start_int: decoded_bytes} map for one archive index."""
    path = ROOT / "output/index" / f"{stem}.tsv"
    kinds = Counter()
    decoded = {}
    for row in read_tsv(path):
        kinds[row["kind"]] += 1
        if row["kind"] == "zlib":
            try:
                decoded[int(row["start"], 16)] = int(row["decoded_bytes"] or 0)
            except ValueError:
                pass
    return kinds, decoded


def build_archive(stem, meta, stream_names):
    kinds, decoded = index_facts(stem)
    names = sorted({n for ns in stream_names.get(stem, {}).values() for n in ns})
    name_index = {n: i for i, n in enumerate(names)}
    streams = []
    for offset in sorted(stream_names.get(stem, {})):
        ids = sorted(name_index[n] for n in stream_names[stem][offset])
        streams.append([offset, decoded.get(offset, 0), *ids])
    m = meta.get(stem, {})
    size = m.get("size", 0)
    return {
        "archive": f"{stem}.rpf",
        "size": size,
        "decoded_pct": round(100 * m.get("classified", 0) / size, 1) if size else 0,
        "packs": m.get("packs", 0),
        "exact_packs": m.get("exact_packs", 0),
        "role": ROLES.get(stem, ""),
        "kinds": kinds.most_common(),
        "names": names,
        "streams": streams,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=ROOT / "output/explorer")
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)

    meta = load_meta()
    stream_names = names_by_stream()
    # the canonical archive set is index-coverage (the 22 main archives), not every index
    # file -- output/index also holds side indexes (anim-zero, audio-adat, ...).
    stems = sorted(set(meta) | set(ROLES))

    summary = []
    for stem in stems:
        data = build_archive(stem, meta, stream_names)
        (args.out / f"{stem}.json").write_text(
            json.dumps(data, separators=(",", ":")), encoding="utf-8")
        summary.append({
            "archive": data["archive"], "size": data["size"],
            "decoded_pct": data["decoded_pct"], "packs": data["packs"],
            "exact_packs": data["exact_packs"], "role": data["role"],
            "named_streams": len(data["streams"]), "names": len(data["names"]),
        })

    # the asset-paths side panel: original paths from the manifests, by extension
    paths = defaultdict(list)
    for row in read_tsv(ROOT / "handoff/asset-names.tsv"):
        name = row["name"]
        ext = name.rsplit(".", 1)[-1].lower() if "." in name.rsplit("/", 1)[-1] else "(none)"
        paths[ext].append(name)
    asset = {ext: sorted(v) for ext, v in sorted(paths.items(), key=lambda kv: -len(kv[1]))}
    (args.out / "asset-paths.json").write_text(
        json.dumps(asset, separators=(",", ":")), encoding="utf-8")

    summary.sort(key=lambda a: -a["size"])
    (args.out / "index.json").write_text(
        json.dumps({"archives": summary, "asset_exts": {k: len(v) for k, v in asset.items()}},
                   separators=(",", ":")), encoding="utf-8")
    (args.out / "index.html").write_text(PAGE, encoding="utf-8")

    total_names = sum(a["names"] for a in summary)
    sizes = sorted((p.stat().st_size, p.name) for p in args.out.glob("*.json"))
    print(f"wrote {len(summary)} archives, {total_names:,} names -> {args.out}")
    print(f"largest data file: {sizes[-1][1]} ({sizes[-1][0] / 1e6:.1f} MB)")
    return 0


PAGE = r"""<title>RPF9 Explorer</title>
<meta name="claude:viewport-fit-sides" content="cover">
<style>
/* Layout: fixed sidebar of archives, a scrolling findings pane; terminal-ledger palette */
:root {
  --bg: #f4f5f3; --panel: #ffffff; --edge: #d9dcd6; --fg: #1b1e1a; --dim: #5c635a;
  --accent: #2f7d55; --accent-soft: #e3efe8; --chip: #eef0ec; --warn: #9a6b2f;
  --mono: "JetBrains Mono", ui-monospace, "SFMono-Regular", Menlo, Consolas, monospace;
  --sans: "Inter", system-ui, -apple-system, "Segoe UI", sans-serif;
}
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) {
  --bg: #14160f; --panel: #1b1e16; --edge: #30342a; --fg: #e7eae2;
  --dim: #9aa191; --accent: #6fcf97; --accent-soft: #1f3327; --chip: #262a20; --warn: #d6a35a;
  color-scheme: dark;
} }
:root[data-theme="dark"] {
  --bg: #14160f; --panel: #1b1e16; --edge: #30342a; --fg: #e7eae2;
  --dim: #9aa191; --accent: #6fcf97; --accent-soft: #1f3327; --chip: #262a20; --warn: #d6a35a;
  color-scheme: dark;
}
* { box-sizing: border-box; }
body { background: var(--bg); color: var(--fg); font-family: var(--sans); line-height: 1.45; }
h1, h2, h3 { font-family: var(--sans); text-wrap: balance; margin: 0; }
code, .mono { font-family: var(--mono); }
a { color: var(--accent); }

.wrap { display: grid; grid-template-columns: 300px 1fr; min-height: 100%; }
@media (max-width: 760px) { .wrap { grid-template-columns: 1fr; } }

/* Sidebar */
.side { border-right: 1px solid var(--edge); background: var(--panel);
  padding-block: 1rem; padding-left: max(16px, env(safe-area-inset-left, 0px));
  padding-right: 12px; position: sticky; top: env(safe-area-inset-top, 0px);
  align-self: start; max-height: 100vh; overflow: auto; }
@media (max-width: 760px) { .side { position: static; max-height: none; border-right: 0;
  border-bottom: 1px solid var(--edge); padding-right: max(16px, env(safe-area-inset-right,0px)); } }
.brand { font-weight: 700; font-size: 1.05rem; letter-spacing: .02em; }
.brand small { display: block; font-weight: 400; color: var(--dim); font-size: .72rem;
  letter-spacing: .04em; text-transform: uppercase; margin-top: 2px; }
.alist { list-style: none; margin: 1rem 0 0; padding: 0; display: flex; flex-direction: column; gap: 2px; }
.arow { width: 100%; text-align: left; background: none; border: 0; color: inherit;
  font: inherit; cursor: pointer; padding: 7px 8px; border-radius: 7px; display: grid;
  grid-template-columns: 1fr auto; gap: 2px 8px; }
.arow:hover { background: var(--chip); }
.arow[aria-current="true"] { background: var(--accent-soft); }
.arow .nm { font-family: var(--mono); font-size: .82rem; }
.arow .sz { color: var(--dim); font-size: .74rem; font-variant-numeric: tabular-nums; }
.arow .ct { grid-column: 1 / -1; color: var(--dim); font-size: .72rem; }
.arow .ct b { color: var(--accent); font-weight: 600; }

/* Main */
.main { padding-block: 1rem 3rem;
  padding-left: max(18px, env(safe-area-inset-left, 0px));
  padding-right: max(18px, env(safe-area-inset-right, 0px)); min-width: 0; }
.banner { background: var(--accent-soft); border: 1px solid var(--edge); border-radius: 10px;
  padding: 10px 14px; font-size: .82rem; color: var(--dim); margin-bottom: 1rem; }
.banner b { color: var(--fg); }
.ahead { display: flex; flex-wrap: wrap; align-items: baseline; gap: 6px 14px; }
.ahead h2 { font-family: var(--mono); font-size: 1.3rem; }
.ahead .role { color: var(--dim); font-size: .9rem; }
.stats { display: flex; flex-wrap: wrap; gap: 8px; margin: 12px 0; }
.stat { background: var(--panel); border: 1px solid var(--edge); border-radius: 9px;
  padding: 8px 12px; min-width: 92px; }
.stat .v { font-size: 1.1rem; font-weight: 700; font-variant-numeric: tabular-nums; }
.stat .k { color: var(--dim); font-size: .7rem; text-transform: uppercase; letter-spacing: .05em; }
.kinds { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 14px; }
.kind { background: var(--chip); border-radius: 20px; padding: 3px 10px; font-size: .74rem;
  font-family: var(--mono); color: var(--dim); }
.kind b { color: var(--fg); font-weight: 600; }

.search { width: 100%; max-width: 480px; font: inherit; font-family: var(--mono);
  padding: 9px 12px; border: 1px solid var(--edge); border-radius: 9px;
  background: var(--panel); color: var(--fg); }
.search:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
.count { color: var(--dim); font-size: .78rem; margin: 8px 2px; }

.finds { display: flex; flex-direction: column; gap: 8px; }
.find { border: 1px solid var(--edge); border-radius: 9px; background: var(--panel);
  padding: 9px 12px; min-width: 0; }
.find .off { font-family: var(--mono); font-size: .8rem; color: var(--accent);
  font-variant-numeric: tabular-nums; }
.find .meta { color: var(--dim); font-size: .72rem; margin-left: 8px; }
.chips { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 7px; }
.chip { background: var(--chip); border-radius: 6px; padding: 2px 8px; font-size: .76rem;
  font-family: var(--mono); word-break: break-all; }
.chip mark { background: var(--accent); color: var(--bg); border-radius: 3px; padding: 0 1px; }
.empty { color: var(--dim); padding: 2rem 0; }
.toggle { background: var(--panel); border: 1px solid var(--edge); color: var(--fg);
  border-radius: 7px; padding: 6px 10px; font: inherit; font-size: .78rem; cursor: pointer; }
.tabs { display: flex; gap: 6px; margin: 4px 0 12px; flex-wrap: wrap; }
.paths { display: flex; flex-direction: column; gap: 4px; }
.path { font-family: var(--mono); font-size: .78rem; word-break: break-all;
  padding: 5px 8px; border-bottom: 1px solid var(--edge); }
</style>

<div class="wrap">
  <nav class="side">
    <div class="brand">RPF9 Explorer
      <small>GTA VI / Leonida archives</small>
    </div>
    <button class="toggle" id="theme" style="margin-top:10px">Toggle theme</button>
    <ul class="alist" id="alist"></ul>
  </nav>
  <main class="main" id="main">
    <div class="empty">Loading…</div>
  </main>
</div>

<script>
const fmtBytes = n => {
  if (!n) return "0";
  const u = ["B","KB","MB","GB"]; let i = 0, v = n;
  while (v >= 1024 && i < u.length-1) { v /= 1024; i++; }
  return v.toFixed(v < 10 && i > 0 ? 1 : 0) + " " + u[i];
};
const esc = s => s.replace(/[&<>]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;"}[c]));
const hx = n => "0x" + n.toString(16);

const state = { index: null, archives: {}, current: null, tab: "findings" };
const CAP = 400;

document.getElementById("theme").onclick = () => {
  const r = document.documentElement;
  const dark = getComputedStyle(r).getPropertyValue("color-scheme").includes("dark");
  r.setAttribute("data-theme", dark ? "light" : "dark");
};

async function getJSON(name) {
  const res = await fetch(name);
  if (!res.ok) throw new Error(name);
  return res.json();
}

function renderSidebar() {
  const ul = document.getElementById("alist");
  ul.innerHTML = "";
  for (const a of state.index.archives) {
    const li = document.createElement("li");
    const b = document.createElement("button");
    b.className = "arow";
    b.setAttribute("data-a", a.archive);
    const named = a.names ? `<b>${a.names.toLocaleString()}</b> names` : "no content names";
    b.innerHTML = `<span class="nm">${esc(a.archive)}</span>` +
      `<span class="sz">${fmtBytes(a.size)}</span>` +
      `<span class="ct">${a.decoded_pct}% decoded · ${named}</span>`;
    b.onclick = () => select(a.archive);
    li.appendChild(b); ul.appendChild(li);
  }
}

async function select(archive) {
  state.current = archive;
  for (const el of document.querySelectorAll(".arow"))
    el.setAttribute("aria-current", el.getAttribute("data-a") === archive);
  if (!state.archives[archive]) {
    const stem = archive.replace(/\.rpf$/, "");
    state.archives[archive] = await getJSON(stem + ".json");
  }
  state.tab = "findings";
  render();
  try { location.hash = archive; } catch (e) {}
}

function render() {
  const d = state.archives[state.current];
  const m = document.getElementById("main");
  const packs = d.packs ? `${d.exact_packs.toLocaleString()} / ${d.packs.toLocaleString()}` : "—";
  const kinds = d.kinds.map(([k,n]) =>
    `<span class="kind">${esc(k)} <b>${n.toLocaleString()}</b></span>`).join("");
  const hasAssets = state.current === "common.rpf" && state.index.asset_exts &&
    Object.keys(state.index.asset_exts).length;
  const tabs = `
    <div class="tabs">
      <button class="toggle" data-tab="findings" ${state.tab==="findings"?'aria-current="true"':''}>Content names (${d.streams.length.toLocaleString()} streams)</button>
      ${hasAssets ? `<button class="toggle" data-tab="paths" ${state.tab==="paths"?'aria-current="true"':''}>Original paths (manifests)</button>` : ""}
    </div>`;
  m.innerHTML = `
    <div class="banner"><b>File names aren't stored in the clear.</b> Each pack's directory is
      encrypted, so payloads are addressed by <b>offset</b>. The names below are read from
      the game's own content (resource bytes and manifests), not from the directory.</div>
    <div class="ahead"><h2>${esc(d.archive)}</h2><span class="role">${esc(d.role)}</span></div>
    <div class="stats">
      <div class="stat"><div class="v">${fmtBytes(d.size)}</div><div class="k">Size</div></div>
      <div class="stat"><div class="v">${d.decoded_pct}%</div><div class="k">Decoded</div></div>
      <div class="stat"><div class="v">${packs}</div><div class="k">Exact packs</div></div>
      <div class="stat"><div class="v">${d.names.length.toLocaleString()}</div><div class="k">Names</div></div>
    </div>
    <div class="kinds">${kinds}</div>
    ${tabs}
    <div id="pane"></div>`;
  for (const t of m.querySelectorAll("[data-tab]"))
    t.onclick = () => { state.tab = t.getAttribute("data-tab"); render(); };
  if (state.tab === "paths") renderPaths();
  else renderFindings();
}

function renderFindings() {
  const d = state.archives[state.current];
  const pane = document.getElementById("pane");
  if (!d.streams.length) {
    pane.innerHTML = `<div class="empty">No content names were harvested from this archive —
      its payloads are binary (audio, geometry, bounds or shader data) or it was not on the
      local copy when names were harvested. Its coverage and range kinds are shown above.</div>`;
    return;
  }
  pane.innerHTML = `
    <input class="search" id="q" placeholder="filter names in ${esc(d.archive)}…" autocomplete="off">
    <div class="count" id="count"></div>
    <div class="finds" id="finds"></div>`;
  const q = document.getElementById("q");
  let timer;
  q.oninput = () => { clearTimeout(timer); timer = setTimeout(() => draw(q.value.trim().toLowerCase()), 120); };
  draw("");
}

function draw(term) {
  const d = state.archives[state.current];
  const finds = document.getElementById("finds");
  const count = document.getElementById("count");
  let matches = [];
  for (const s of d.streams) {
    const names = s.slice(2).map(i => d.names[i]);
    const hit = term ? names.filter(n => n.toLowerCase().includes(term)) : names;
    if (hit.length) matches.push([s[0], s[1], hit]);
  }
  const total = matches.length;
  const shown = matches.slice(0, CAP);
  count.textContent = term
    ? `${total.toLocaleString()} stream(s) match "${term}"` + (total > CAP ? ` — showing first ${CAP}` : "")
    : `${total.toLocaleString()} stream(s)` + (total > CAP ? ` — showing first ${CAP}, type to filter` : "");
  finds.innerHTML = shown.map(([off, dec, names]) => {
    const chips = names.map(n => `<span class="chip">${hl(n, term)}</span>`).join("");
    return `<div class="find"><span class="off">${hx(off)}</span>` +
      `<span class="meta">${fmtBytes(dec)} decoded · ${names.length} name(s)</span>` +
      `<div class="chips">${chips}</div></div>`;
  }).join("");
}

function hl(name, term) {
  const e = esc(name);
  if (!term) return e;
  const i = name.toLowerCase().indexOf(term);
  if (i < 0) return e;
  return esc(name.slice(0, i)) + "<mark>" + esc(name.slice(i, i+term.length)) +
    "</mark>" + esc(name.slice(i+term.length));
}

async function renderPaths() {
  const pane = document.getElementById("pane");
  pane.innerHTML = `<input class="search" id="q" placeholder="filter original paths…" autocomplete="off">
    <div class="count" id="count"></div><div class="paths" id="plist"></div>`;
  if (!state.assetPaths) state.assetPaths = await getJSON("asset-paths.json");
  const all = [].concat(...Object.values(state.assetPaths)).sort();
  const q = document.getElementById("q");
  const list = document.getElementById("plist");
  const count = document.getElementById("count");
  function drawP(term) {
    const hit = term ? all.filter(p => p.toLowerCase().includes(term)) : all;
    count.textContent = `${hit.length.toLocaleString()} path(s)` + (hit.length > CAP ? ` — showing first ${CAP}` : "");
    list.innerHTML = hit.slice(0, CAP).map(p => `<div class="path">${hl(p, term)}</div>`).join("");
  }
  let timer;
  q.oninput = () => { clearTimeout(timer); timer = setTimeout(() => drawP(q.value.trim().toLowerCase()), 120); };
  drawP("");
}

(async function init() {
  try {
    state.index = await getJSON("index.json");
    renderSidebar();
    const hash = decodeURIComponent((location.hash || "").replace(/^#/, ""));
    const first = state.index.archives.find(a => a.archive === hash) || state.index.archives[0];
    if (first) select(first.archive);
  } catch (e) {
    document.getElementById("main").innerHTML =
      '<div class="empty">Could not load the explorer data files.</div>';
  }
})();
</script>
"""


if __name__ == "__main__":
    sys.exit(main())
