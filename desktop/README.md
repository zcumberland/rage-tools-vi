# RPF9 Explorer (desktop)

A native Windows desktop explorer for GTA VI / Leonida `.rpf` archives, in the style of
OpenIV: a tree on the left, a details list on the right, and extraction. No Python runtime.

Open a `.rpf` and it scans the file live -- finds every zlib stream by scanning and verifying
it decompresses, classifies each (`resource (paged)` / `xml / text` / `text` / `binary`), and
reads the content names embedded in each stream's own bytes. A payload's own file name lives
in the encrypted table of contents and is not recovered, so streams are shown by **offset**
and named from their content.

- **Tree** (left): by kind, then grouped by the first token of each stream's content names
  (`prop`, `veg`, `char`, `vfx`, …), so the archive browses like a folder tree.
- **List** (right): a virtual list (handles the 50k+ streams in `levels.rpf`) with offset,
  kind, decoded size, name count and a name sample. Filter by name substring or `0x` offset.
- **Extract**: a selected stream to a file you choose, or **Export shown** to write every
  stream currently listed to a folder as `0x<offset>.<ext>` plus a `manifest.tsv`
  (offset, kind, decoded_bytes, names). Export to `E:\GTA6\GTA6-decompiled\…`, not into this
  repository or a pristine game copy.

The scan/extract engine is `RpfScanner.cs`, a port of `tools/stream_index.py` and
`tools/resource_names.py` using SharpZipLib's `Inflater` (its `TotalIn` gives each stream's
exact stored length). Results are close to, but not identical with, the offline pipeline's
index (a few edge streams differ between zlib implementations); the canonical index is still
the Python corpus pass.

## Build and run

```powershell
# run from source (needs the .NET SDK)
dotnet run --project desktop/RpfExplorer -c Release

# self-contained single-file exe (no .NET install needed to run it)
dotnet publish desktop/RpfExplorer/RpfExplorer.csproj -c Release -r win-x64 `
    --self-contained true -p:PublishSingleFile=true `
    -p:IncludeNativeLibrariesForSelfExtract=true -o desktop/dist
# -> desktop/dist/RPF9-Explorer.exe
```

`desktop/dist/`, `bin/` and `obj/` are gitignored; the committed artifact is the source.
