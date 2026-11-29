# Archive contents

What each of the 22 archives holds, how much of it is accounted for, and the names
recovered for the content inside it.

## How to read this

Two things are worth separating up front, because "file name" means two different
things here.

- **A payload's own file name/path** lives in the pack's table of contents, which is
  **encrypted**. It is not recovered. Every payload is therefore addressed by its
  **offset** in the archive, not by a name.
- **Names are still recovered**, from two places that are *not* the encrypted directory:
    - **Original asset paths** — the game's own content manifests (decompressed XML) list
      assets by full path, e.g. `$(common)/movies/ArcadeGames/BFYB_INTRO_BINK.bk2`. These
      are in [`handoff/asset-names.tsv`](../reference/names.md) (6,020 paths).
    - **Embedded content names** — a resource stores the names of what it *contains* in its
      own bytes (a texture dictionary lists its texture names). These are in
      `handoff/resource-names.tsv` (87,469 names across 62,311 streams), each tied to the
      stream offset it came from.

So a stream is known as, for example, *"a texture dictionary at offset `0x2170` containing
`blip_ambient_location_nightclub`, …"* — its contents are named, even though the
dictionary's own file path is not.

**Bytes decoded** is the share of an archive's bytes the index classifies (zlib streams
that decompress and verify, audio/video containers with a parsed layout, headers, padding).
**Exact packs** is the share of nested packs whose declared entry count is reproduced
exactly. Both come from the [corpus pass](corpus.md); neither asserts the content is
*identified*.

Embedded content names were harvested from the five resource archives present on the local
working copy (`textures`, `data`, `anim`, `packs`, `levels`). Archives not harvested are
marked as such — either not resource-name-bearing (audio, video, navmeshes) or not on the
local copy.

## Summary

| Archive | Size | Decoded | Exact packs | Role | Names |
| --- | ---: | ---: | ---: | --- | ---: |
| `levels.rpf` | 76.2 GB | 99.8 % | 728 / 2,044 | World map: props, vegetation, vehicles | 64,190 |
| `audio.rpf` | 28.5 GB | 99.7 % | 0 / 1 | ADAT audio banks (Opus/XMA2/PCM) | — |
| `story000.rpf` | 20.0 GB | 99.8 % | 125 / 419 | Story-mode assets | not on copy |
| `movies.rpf` | 8.8 GB | 99.9 % | — | Bink2 video (`.bk2`) | via manifests |
| `core_bvh4.rpf` | 8.3 GB | 99.9 % | 1,253 / 1,261 | BVH4 collision/bounds descriptors | — |
| `navmeshes.rpf` | 6.7 GB | 99.9 % | 14 / 28 | Navigation meshes | — |
| `packs.rpf` | 4.8 GB | 98.9 % | 20 / 59 | Ped/clothing/animal bounds, vehicles | 3,023 |
| `anim.rpf` | 4.4 GB | 99.7 % | 125 / 235 | Animation dictionaries | 83 |
| `core_restofworld.rpf` | 1.3 GB | 99.9 % | 5 / 10 | Core "rest of world" assets | not on copy |
| `shared_minigame000.rpf` | 810.6 MB | 99.9 % | 32 / 44 | Minigame assets | not on copy |
| `data.rpf` | 481.5 MB | 97.0 % | 16 / 40 | Game metadata: entities, weapons, vehicles, vfx | 17,563 |
| `shaders.rpf` | 411.7 MB | 33.4 % | 0 / 1 | `SGD5` shader data | — |
| `story000_restofworld.rpf` | 198.4 MB | 95.3 % | 9 / 16 | Story "rest of world" | not on copy |
| `textures.rpf` | 192.6 MB | 99.6 % | 17 / 20 | Texture dictionaries (UI, blips, vfx) | 2,992 |
| `story000_script.rpf` | 78.0 MB | 33.6 % | 0 / 1 | Story scripts (XOR-keyed blocks) | not on copy |
| `shared_minigame000_bvh4.rpf` | 62.0 MB | 99.9 % | 8 / 8 | Minigame BVH4 bounds | not on copy |
| `core_licenses_data.rpf` | 13.5 KB | 48.5 % | 1 / 1 | License data | — |
| `appdata0.rpf` | 8.9 KB | 10.4 % | — | App/user data | — |
| `script.rpf` | 4.4 MB | 91.8 % | 1 / 2 | Script container (`PSIN` metadata + blob) | — |
| `common.rpf` | 6.6 MB | 94.1 % | 0 / 1 | Content manifests and setup data | source of paths |
| `core_restofworld001.rpf` | 792.0 KB | 99.7 % | 0 / 1 | Core manifest pack | not on copy |
| `story000_bvh4.rpf` | 5.6 KB | 100.0 % | 1 / 1 | Story BVH4 bounds | not on copy |
| **all 22** | **161.3 GB** | **99.6 %** | **2,355 / 4,193** | | **87,469** |

## Archives with recovered content names

### `levels.rpf` — the world map

76.2 GB, 99.8 % decoded, 728 / 2,044 packs exact. The largest archive and the richest in
names: **64,190 distinct** content names across 56,230 streams. The content is the open
world — static props, vegetation, terrain and the vehicle catalogue, mostly as paged
resources (drawables, fragments, texture dictionaries) with per-LOD variants (`_hi`,
`_mid`, `_lo`).

Top categories: `prop_` (11,988), `veg_` (2,446), `cmn_` (common map, 2,009), plus large
per-vehicle families (`bison1800_`, `sandking_`, `rancher_`, `truckbeds_`) carrying damage
and mod parts. Examples:

- `prop_am_cs_jewel_bracelet_01a`, `prop_am_beach_bag_01a`
- `veg_tree_pine_white_sap_02`
- `carbonrs_fuel_tank_sprtbk_02_mid`, `sandking_4dr_tb_acc_offr_05_bar_lrg_mnt_x1_hi`
- `towtruck_dmg_fuel_tank_01`, `ss_22_structure_2_01_cloth`

### `data.rpf` — game metadata

481.5 MB, 97.0 % decoded, 16 / 40 packs exact. **17,563 distinct** names across 2,390
streams. This is the systems metadata: entity definitions, weapon and vehicle data,
particle/animation vfx, peds, explosions, collision.

Top categories: `ent_` (entities, 2,787), `anm_` (animated vfx, 2,099), `w_`/`weap_`
(weapons, 2,324), `veh_` (vehicles, 1,003), `scr_` (scripts, 816), `ped_` (670), `exp_`
(explosions, 627), `wheel_` (612), `col_` (collision, 439). Examples:

- `ent_amb_fire_campfire_embers`
- `anm_story0_com_kbos_bottle_splash_mist`
- `weap_core`, `w_me_golf_wedge_01`
- `veh_boat_exit_jetski_splash`, `digital_oil_pressure`

### `packs.rpf` — ped, clothing and animal bounds

4.8 GB, 98.9 % decoded, 20 / 59 packs exact. **3,023 distinct** names across 3,554 streams.
Dominated by character physics bounds and clothing: `char_` (1,832, mostly
`char_bipedbounds_…` for male/female clothing and body parts), animal archetypes
(`crm_`/`crf_`/`crb_`/`crc_`), weapons (`weapon_`, 104), vehicles and wheels. Examples:

- `char_bipedbounds_female_dresssun_fr1_004_slim_high_full`
- `char_bipedbounds_male_foot_boots`
- `char_sharkarchetype_shark_nurse_m_fullbody`
- `crc_crawfish_louisiana_m_00`

### `textures.rpf` — texture dictionaries

192.6 MB, 99.6 % decoded, 17 / 20 packs exact. **2,992 distinct** names across 55 streams
(each stream a texture dictionary holding many textures). Mostly UI and effects textures:
`blip_` (map blips, 1,198), `ptfx_` (particle fx, 547), `vfx_` (473), `photomode_`,
`filter_`, `player_`, overlays. Examples:

- `blip_ambient_location_nightclub`, `blip_store_food_chaceys`, `blip_emoji_heart_plus`
- `ptfx_veg_flowers_v1_nm`, `ptfx_model_debris_brick_v1_ma`
- `blip_collectible_kentons_treasure`

### `anim.rpf` — animation dictionaries

4.4 GB, 99.7 % decoded, 125 / 235 packs exact. Animation (clip) dictionaries. Only **83**
embedded names were recovered — animation payloads carry little readable text — so this
archive is well-covered by bytes but almost unnamed from content. A few readable tokens
(`bhand_fixup`, `default_candidate`) appear; most streams are binary clip data.

## Archives named from the content manifests

### `common.rpf` — the manifest source

6.6 MB, 94.1 % decoded. Not a resource archive but the most valuable for *paths*: its
streams are the game's content-definition XML (`CDataFileMgr__ContentChangeSetDef`, level
manifests, setup data), which list assets by full original path. These supply nearly all of
`handoff/asset-names.tsv` — **6,020 paths** by extension: `.rpf` (4,540 nested-pack paths),
`.bk2` (555 Bink movies), `.ityp` (496 map type definitions), `.meta` (139), `.xml` (90).
Examples:

- `$(common)/data/timecycle/TC_Files.meta`
- `$(common)/movies/ArcadeGames/BFYB_INTRO_BINK.bk2`

### `movies.rpf` — Bink2 video

8.8 GB, 99.9 % decoded. Bink2 video containers (`KB2…`), carved by offset and verified
frame-by-frame (see [the Bink notes](../reference/structures.md)). The files are not named
from their own bytes, but their original paths are listed in the `common.rpf` manifests
(the 555 `.bk2` paths above), e.g. arcade, cutscene and loading-screen movies.

## Archives accounted for but not named from content

These decode and verify but carry no readable content names (binary geometry, audio, or
shader data), so no names were harvested from them. Original paths for some appear in the
manifests.

- **`audio.rpf`** (28.5 GB) — `ADAT` audio banks: 93,344 Opus + 1,818 XMA2 + 73 PCM
  streams, every stream reaching its declared length. Addressed by bank/stream index.
- **`core_bvh4.rpf`** (8.3 GB) and the other `*_bvh4` archives — BVH4 collision/bounds
  descriptors; 1,253 / 1,261 packs exact in `core_bvh4`.
- **`navmeshes.rpf`** (6.7 GB) — navigation meshes.
- **`shaders.rpf`** (411.7 MB) — a single `SGD5` block, 33.4 % decoded; the high-entropy
  remainder has no boundary source and is not probed further. GPU work lives in the
  separate [`rdna2-spirv`](https://github.com/lynxnathan/rdna2-spirv) repository.

## Script and small archives

- **`script.rpf`** (4.4 MB, 91.8 %) — the script container: `PSIN` metadata (chunk chain
  `PSIN→LSCH→LENM→LSNS→LGID→LRSC→CHKS`, fully parsed) plus a 331,728-byte blob parked for a
  PC build. See the [script schema](../data/script-schema.md).
- **`story000_script.rpf`** (78.0 MB, 33.6 %) — story scripts as page-aligned blocks XORed
  with one of 32 keystreams; the zlib plaintext is reached per block.
- **`appdata0.rpf`**, **`core_licenses_data.rpf`** — tiny app/user and license data.

## Archives not on the local working copy

`story000.rpf`, `story000_restofworld.rpf`, `story000_bvh4.rpf`, `core_restofworld.rpf`,
`core_restofworld001.rpf`, `shared_minigame000.rpf` and `shared_minigame000_bvh4.rpf` have a
committed index (so their sizes and coverage are known and appear in the summary) but were
not present on the local copy when content names were harvested. Running
`tools/resource_names.py` on them would add their embedded names the same way.

## Reproducing this

```bash
# embedded content names, per archive
python3 tools/resource_names.py textures.rpf data.rpf anim.rpf packs.rpf levels.rpf \
    --out handoff/resource-names.tsv

# original asset paths from the manifests
python3 tools/asset_name_harvest.py common.rpf --index output/index/common.tsv \
    --out handoff/asset-names.tsv

# resolve any hash against both, plus the engine metadata vocabulary
python3 tools/name_registry.py --lookup 0x8e3d9a6b
```
