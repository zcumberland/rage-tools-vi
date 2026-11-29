"""RPF9 Explorer -- a desktop app that opens a .rpf and lists its findings.

Pick a `.rpf` file; the app scans it the way the pipeline does (find every zlib stream by
scanning and verifying it decompresses), classifies each stream, and reads the content
names embedded in the stream's own bytes. A payload's own file name lives in the encrypted
table of contents and is not recovered, so streams are shown by **offset** with the names
read from their content.

The GUI uses only the standard library (tkinter), so it packages to a single .exe with
PyInstaller:

    pyinstaller --onefile --windowed --name RPF9-Explorer tools/rpf_explorer.py

Run the GUI directly, or scan from the command line (useful for testing, no display needed):

    python3 tools/rpf_explorer.py                 # open the window
    python3 tools/rpf_explorer.py --scan file.rpf # scan and print a summary
"""

import argparse
import mmap
import os
import re
import struct
import sys
import threading
import zlib
from collections import Counter

# Reuse the project's name filter when available (running from the repo); fall back to a
# vendored copy so the frozen .exe is self-contained.
try:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from resource_names import names_in, paged  # type: ignore
except Exception:  # pragma: no cover - exercised only in a stripped build
    RUN = re.compile(rb"[ -~]{4,}")
    NAME = re.compile(r"^[a-z][a-z0-9_]{3,63}$")
    VOWEL = re.compile(r"[aeiou]")
    CONSONANTS = re.compile(r"[bcdfghjklmnpqrstvwxyz]{4,}")

    def _is_word(t):
        return (sum(c.isalpha() for c in t) >= 4 and VOWEL.search(t)
                and not CONSONANTS.search(t))

    def _looks(text):
        if not NAME.match(text) or not VOWEL.search(text):
            return False
        tok = text.split("_")
        if len(tok) < 2 or any(not t for t in tok) or not any(_is_word(t) for t in tok):
            return False
        return max(text.count(c) for c in set(text)) <= len(text) * 0.6

    def names_in(data):
        return {m.group().decode("latin1") for m in RUN.finditer(data)
                if _looks(m.group().decode("latin1"))}

    def paged(head):
        if len(head) < 12 or int.from_bytes(head[0:8], "little") != 0:
            return False
        return (int.from_bytes(head[8:12], "little") >> 28) in (5, 6, 0xD, 0xE)


PATTERN = re.compile(rb"\x78[\x01\x5e\x9c\xda]")
CHUNK = 65536
NAME_CAP = 1 << 18  # bytes of decompressed output scanned for names per stream


def word(buf, off):
    return struct.unpack_from("<I", buf, off)[0]


def decode_sample(mm, start, limit, cap=NAME_CAP):
    """Decompress the stream at `start`; return (stored, decoded, head) or None.

    `head` is the first `cap` decompressed bytes, for name and kind detection."""
    obj = zlib.decompressobj()
    consumed = decoded = 0
    head = bytearray()
    while not obj.eof:
        block = mm[start + consumed:min(limit, start + consumed + CHUNK)]
        if not block:
            return None
        try:
            out = obj.decompress(block)
        except zlib.error:
            return None
        decoded += len(out)
        if len(head) < cap:
            head += out[:cap - len(head)]
        if obj.eof:
            consumed += len(block) - len(obj.unused_data)
            break
        consumed += len(block)
    return consumed, decoded, bytes(head)


def classify(head):
    if paged(head):
        return "resource (paged)"
    sample = head[:512]
    if sample[:5] in (b"<?xml", b"<?XML") or sample.lstrip()[:1] == b"<":
        return "xml / text"
    printable = sum(32 <= b < 127 or b in (9, 10, 13) for b in sample)
    if sample and printable / len(sample) > 0.9:
        return "text"
    return "binary"


def preview(head, kind):
    if kind.startswith(("xml", "text")):
        text = head[:400].decode("latin1")
        return " ".join(text.split())[:300]
    return ""


def scan(path, on_finding=None, on_progress=None, should_stop=None):
    """Scan an archive. Returns (findings, summary). Calls back as it goes.

    finding = {offset, stored, decoded, kind, names (sorted list), preview}."""
    findings = []
    counts = Counter()
    with open(path, "rb") as handle:
        mm = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        try:
            size = len(mm)
            front_end = word(mm, 4) if size >= 16 else 0
            trailer_bytes = word(mm, 12) if size >= 16 else 0
            trailer_start = max(front_end, size - trailer_bytes)
            cursor = pos = front_end
            while pos < trailer_start:
                if should_stop and should_stop():
                    break
                match = PATTERN.search(mm, pos)
                if not match:
                    break
                start = match.start()
                if start % 16 or start < cursor:
                    pos = start + 1
                    continue
                result = decode_sample(mm, start, trailer_start)
                if result is None:
                    pos = start + 1
                    continue
                stored, decoded, head = result
                end = start + stored
                if end > trailer_start:
                    pos = start + 1
                    continue
                if start > cursor:
                    counts["gap"] += 1
                kind = classify(head)
                counts[kind] += 1
                counts["zlib"] += 1
                names = sorted(names_in(head))
                finding = {
                    "offset": start, "stored": stored, "decoded": decoded,
                    "kind": kind, "names": names, "preview": preview(head, kind),
                }
                findings.append(finding)
                if on_finding:
                    on_finding(finding)
                if on_progress and counts["zlib"] % 64 == 0:
                    on_progress(end, trailer_start)
                cursor = end
                pos = end
            if on_progress:
                on_progress(trailer_start, trailer_start)
        finally:
            mm.close()
    summary = {
        "size": os.path.getsize(path),
        "front_end": front_end,
        "streams": counts["zlib"],
        "names": sum(len(f["names"]) for f in findings),
        "kinds": dict(counts),
    }
    return findings, summary


def human_bytes(n):
    v = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if v < 1024 or unit == "TB":
            return f"{v:.1f} {unit}" if unit != "B" else f"{int(v)} B"
        v /= 1024


# --------------------------------------------------------------------------- CLI

def run_cli(path):
    found = {"n": 0}

    def progress(done, total):
        pct = 100 * done / total if total else 100
        print(f"\r  scanning… {pct:5.1f}%  ({found['n']:,} streams)", end="", file=sys.stderr)

    def finding(_):
        found["n"] += 1

    findings, summary = scan(path, on_finding=finding, on_progress=progress)
    print(file=sys.stderr)
    print(f"{os.path.basename(path)}: {human_bytes(summary['size'])}")
    print(f"  streams: {summary['streams']:,}   names: {summary['names']:,}")
    print(f"  kinds: {summary['kinds']}")
    with_names = [f for f in findings if f["names"]]
    print(f"  streams with names: {len(with_names):,}")
    for f in with_names[:5]:
        print(f"    0x{f['offset']:x}  {f['kind']:16}  {', '.join(f['names'][:6])}")
    return 0


# --------------------------------------------------------------------------- GUI

def run_gui(initial=None):
    import tkinter as tk
    from tkinter import ttk, filedialog

    MAX_ROWS = 3000

    root = tk.Tk()
    root.title("RPF9 Explorer")
    root.geometry("1040x680")

    state = {"findings": [], "thread": None, "stop": False, "path": None}

    bar = ttk.Frame(root, padding=8)
    bar.pack(fill="x")
    open_btn = ttk.Button(bar, text="Open .rpf…")
    open_btn.pack(side="left")
    stop_btn = ttk.Button(bar, text="Stop", state="disabled")
    stop_btn.pack(side="left", padx=(6, 0))
    file_lbl = ttk.Label(bar, text="No archive open")
    file_lbl.pack(side="left", padx=12)
    prog = ttk.Progressbar(bar, length=180, mode="determinate")
    prog.pack(side="right")

    search_row = ttk.Frame(root, padding=(8, 0))
    search_row.pack(fill="x")
    ttk.Label(search_row, text="Filter names:").pack(side="left")
    query = tk.StringVar()
    entry = ttk.Entry(search_row, textvariable=query)
    entry.pack(side="left", fill="x", expand=True, padx=6, pady=6)
    count_lbl = ttk.Label(search_row, text="")
    count_lbl.pack(side="right")

    panes = ttk.Panedwindow(root, orient="vertical")
    panes.pack(fill="both", expand=True, padx=8, pady=(0, 8))

    cols = ("offset", "kind", "decoded", "names")
    tree = ttk.Treeview(panes, columns=cols, show="headings", height=18)
    for c, w, a in (("offset", 120, "w"), ("kind", 140, "w"),
                    ("decoded", 110, "e"), ("names", 70, "e")):
        tree.heading(c, text=c.capitalize())
        tree.column(c, width=w, anchor=a)
    vsb = ttk.Scrollbar(panes, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=vsb.set)
    tree_wrap = ttk.Frame(panes)
    tree.pack(in_=tree_wrap, side="left", fill="both", expand=True)
    vsb.pack(in_=tree_wrap, side="right", fill="y")
    panes.add(tree_wrap, weight=3)

    detail = tk.Text(panes, height=8, wrap="word", state="disabled")
    panes.add(detail, weight=1)

    status = ttk.Label(root, text="Open a .rpf to begin.", relief="sunken", anchor="w", padding=4)
    status.pack(fill="x")

    def visible_findings():
        term = query.get().strip().lower()
        if not term:
            return state["findings"]
        out = []
        for f in state["findings"]:
            if any(term in n for n in f["names"]) or f"{f['offset']:x}".startswith(term.replace("0x", "")):
                out.append(f)
        return out

    def refresh_tree():
        tree.delete(*tree.get_children())
        rows = visible_findings()
        for i, f in enumerate(rows[:MAX_ROWS]):
            tree.insert("", "end", iid=str(i), values=(
                f"0x{f['offset']:x}", f["kind"], human_bytes(f["decoded"]), len(f["names"])))
        extra = f" — showing first {MAX_ROWS}" if len(rows) > MAX_ROWS else ""
        count_lbl.config(text=f"{len(rows):,} stream(s){extra}")
        tree._rows = rows[:MAX_ROWS]

    def on_select(_):
        sel = tree.selection()
        if not sel:
            return
        f = tree._rows[int(sel[0])]
        detail.config(state="normal")
        detail.delete("1.0", "end")
        detail.insert("end", f"offset 0x{f['offset']:x}   stored {human_bytes(f['stored'])}   "
                             f"decoded {human_bytes(f['decoded'])}   kind {f['kind']}\n\n")
        if f["names"]:
            detail.insert("end", "names (" + str(len(f["names"])) + "):\n")
            detail.insert("end", "  " + "\n  ".join(f["names"]))
        elif f["preview"]:
            detail.insert("end", "preview:\n" + f["preview"])
        else:
            detail.insert("end", "No content names recovered from this stream (binary payload).")
        detail.config(state="disabled")

    tree.bind("<<TreeviewSelect>>", on_select)
    query.trace_add("write", lambda *_: refresh_tree())

    def poll(queue, done_flag):
        drained = 0
        while queue and drained < 400:
            state["findings"].append(queue.pop(0))
            drained += 1
        if drained:
            if not query.get().strip():
                refresh_tree()
            else:
                count_lbl.config(text=f"{len(visible_findings()):,} stream(s)")
        status.config(text=f"{len(state['findings']):,} streams found"
                           + ("" if done_flag[0] else " — scanning…"))
        if not done_flag[0] or queue:
            root.after(120, lambda: poll(queue, done_flag))
        else:
            prog["value"] = 100
            stop_btn.config(state="disabled")
            open_btn.config(state="normal")
            s = done_flag[1]
            if s:
                status.config(text=f"{os.path.basename(state['path'])}: "
                    f"{human_bytes(s['size'])} · {s['streams']:,} streams · "
                    f"{s['names']:,} names · kinds {s['kinds']}")

    def start_scan(path):
        state["findings"] = []
        state["stop"] = False
        state["path"] = path
        tree.delete(*tree.get_children())
        tree._rows = []
        file_lbl.config(text=os.path.basename(path))
        prog["value"] = 0
        open_btn.config(state="disabled")
        stop_btn.config(state="normal")
        queue = []
        done_flag = [False, None]

        def worker():
            def on_finding(f):
                queue.append(f)
            def on_progress(done, total):
                prog["value"] = 100 * done / total if total else 100
            try:
                _, summary = scan(path, on_finding=on_finding, on_progress=on_progress,
                                  should_stop=lambda: state["stop"])
                done_flag[1] = summary
            except Exception as exc:  # surface errors in the status bar
                done_flag[1] = {"size": 0, "streams": 0, "names": 0, "kinds": {"error": str(exc)}}
            finally:
                done_flag[0] = True

        state["thread"] = threading.Thread(target=worker, daemon=True)
        state["thread"].start()
        root.after(120, lambda: poll(queue, done_flag))

    def choose():
        path = filedialog.askopenfilename(
            title="Open an RPF9 archive",
            filetypes=[("RPF archives", "*.rpf"), ("All files", "*.*")])
        if path:
            start_scan(path)

    def stop():
        state["stop"] = True
        stop_btn.config(state="disabled")

    open_btn.config(command=choose)
    stop_btn.config(command=stop)

    if initial and os.path.isfile(initial):
        root.after(200, lambda: start_scan(initial))

    root.mainloop()
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("archive", nargs="?", help="open this .rpf on launch")
    parser.add_argument("--scan", metavar="FILE", help="scan and print a summary (no GUI)")
    args = parser.parse_args(argv)
    if args.scan:
        return run_cli(args.scan)
    return run_gui(args.archive)


if __name__ == "__main__":
    sys.exit(main())
