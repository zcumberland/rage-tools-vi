"""RPF9 Explorer -- a modern desktop app to open, explore and extract from a .rpf.

Pick a `.rpf`; the app scans it live (find every zlib stream, verify it decompresses),
classifies each stream, reads the content names embedded in its own bytes, and lets you
extract any stream -- or every stream shown -- to a folder you choose, with a manifest.

A payload's own file name lives in the encrypted table of contents and is not recovered, so
streams are addressed by offset and named from their content.

Built on customtkinter so the window looks modern; packages to a single .exe:

    pyinstaller --onefile --windowed --collect-all customtkinter \
        --name RPF9-Explorer tools/rpf_app.py

Run from source:  python3 tools/rpf_app.py
"""

import os
import sys
import threading
import zlib

import customtkinter as ctk
from tkinter import filedialog

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rpf_explorer import scan, human_bytes  # live scan + byte formatting

CAP = 80  # result cards rendered at once (search narrows beyond this)

KIND_COLOR = {
    "resource (paged)": ("#2f7d55", "#6fcf97"),
    "xml / text": ("#2d6cb0", "#6aa6e0"),
    "text": ("#2a8f88", "#5fd0c6"),
    "binary": ("#7a7f74", "#9aa191"),
}
EXT = {"xml / text": ".xml", "text": ".txt"}


def ext_for(kind):
    return EXT.get(kind, ".bin")


def decode_full(path, offset, stored):
    with open(path, "rb") as handle:
        handle.seek(offset)
        return zlib.decompress(handle.read(stored))


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("green")
        self.title("RPF9 Explorer")
        self.geometry("1180x760")
        self.minsize(900, 560)

        self.findings = []
        self.queue = []
        self.scanning = False
        self.stop_flag = False
        self.path = None
        self.summary = None
        self._card_rows = []

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_sidebar()
        self._build_main()
        self._render_cards()

    # ---------------------------------------------------------------- sidebar
    def _build_sidebar(self):
        side = ctk.CTkFrame(self, width=300, corner_radius=0)
        side.grid(row=0, column=0, sticky="nsw")
        side.grid_propagate(False)
        side.grid_rowconfigure(8, weight=1)

        ctk.CTkLabel(side, text="RPF9 Explorer",
                     font=ctk.CTkFont(size=22, weight="bold")).grid(
            row=0, column=0, padx=22, pady=(24, 0), sticky="w")
        ctk.CTkLabel(side, text="GTA VI / Leonida archives", text_color=("#5c635a", "#9aa191"),
                     font=ctk.CTkFont(size=12)).grid(row=1, column=0, padx=22, sticky="w")

        ctk.CTkButton(side, text="Open .rpf…", height=42, command=self.choose,
                      font=ctk.CTkFont(size=15, weight="bold")).grid(
            row=2, column=0, padx=22, pady=(18, 10), sticky="ew")

        self.file_lbl = ctk.CTkLabel(side, text="No archive open", anchor="w",
                                     text_color=("#5c635a", "#9aa191"))
        self.file_lbl.grid(row=3, column=0, padx=22, sticky="ew")

        stats = ctk.CTkFrame(side, fg_color="transparent")
        stats.grid(row=4, column=0, padx=16, pady=14, sticky="ew")
        stats.grid_columnconfigure((0, 1), weight=1)
        self.stat = {}
        for i, (key, label) in enumerate(
                [("size", "Size"), ("streams", "Streams"),
                 ("named", "Named"), ("decoded", "Decoded")]):
            tile = ctk.CTkFrame(stats, corner_radius=10)
            tile.grid(row=i // 2, column=i % 2, padx=5, pady=5, sticky="ew")
            v = ctk.CTkLabel(tile, text="—", font=ctk.CTkFont(size=18, weight="bold"))
            v.pack(padx=12, pady=(10, 0), anchor="w")
            ctk.CTkLabel(tile, text=label, text_color=("#5c635a", "#9aa191"),
                         font=ctk.CTkFont(size=11)).pack(padx=12, pady=(0, 8), anchor="w")
            self.stat[key] = v

        self.progress = ctk.CTkProgressBar(side)
        self.progress.set(0)
        self.progress.grid(row=5, column=0, padx=22, pady=(4, 6), sticky="ew")
        self.stop_btn = ctk.CTkButton(side, text="Stop scan", height=32, state="disabled",
                                      fg_color="transparent", border_width=1,
                                      command=self.stop)
        self.stop_btn.grid(row=6, column=0, padx=22, sticky="ew")

        self.export_btn = ctk.CTkButton(side, text="Export all shown…", height=38,
                                        state="disabled", command=self.export_shown)
        self.export_btn.grid(row=7, column=0, padx=22, pady=(14, 0), sticky="ew")

        appearance = ctk.CTkOptionMenu(side, values=["System", "Light", "Dark"],
                                       command=lambda m: ctk.set_appearance_mode(m.lower()))
        appearance.set("Dark")
        appearance.grid(row=9, column=0, padx=22, pady=20, sticky="ew")

    # ------------------------------------------------------------------- main
    def _build_main(self):
        main = ctk.CTkFrame(self, fg_color="transparent")
        main.grid(row=0, column=1, sticky="nsew", padx=(0, 0))
        main.grid_columnconfigure(0, weight=1)
        main.grid_rowconfigure(3, weight=1)

        head = ctk.CTkFrame(main, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=24, pady=(22, 0))
        head.grid_columnconfigure(0, weight=1)
        self.search = ctk.CTkEntry(head, height=40, placeholder_text="Filter names or 0x offset…",
                                   font=ctk.CTkFont(size=14))
        self.search.grid(row=0, column=0, sticky="ew")
        self.search.bind("<KeyRelease>", lambda _: self._debounced_render())
        self.count_lbl = ctk.CTkLabel(head, text="", text_color=("#5c635a", "#9aa191"))
        self.count_lbl.grid(row=0, column=1, padx=(14, 0))

        self.banner = ctk.CTkLabel(
            main, justify="left", anchor="w", text_color=("#5c635a", "#9aa191"),
            font=ctk.CTkFont(size=12),
            text="File names are not stored in the clear — each pack's directory is encrypted, "
                 "so streams are shown by offset. The names below are read from each stream's "
                 "own content.")
        self.banner.grid(row=1, column=0, sticky="ew", padx=24, pady=(10, 0))

        self.results = ctk.CTkScrollableFrame(main, label_text="")
        self.results.grid(row=3, column=0, sticky="nsew", padx=16, pady=16)
        self.results.grid_columnconfigure(0, weight=1)

        self._timer = None

    # --------------------------------------------------------------- scanning
    def choose(self):
        path = filedialog.askopenfilename(
            title="Open an RPF9 archive",
            filetypes=[("RPF archives", "*.rpf"), ("All files", "*.*")])
        if path:
            self.start_scan(path)

    def start_scan(self, path):
        if self.scanning:
            return
        self.path = path
        self.findings = []
        self.queue = []
        self.summary = None
        self.stop_flag = False
        self.scanning = True
        self.file_lbl.configure(text=os.path.basename(path))
        self.progress.set(0)
        self.stop_btn.configure(state="normal")
        self.export_btn.configure(state="disabled")
        for key in self.stat:
            self.stat[key].configure(text="—")
        self.stat["size"].configure(text=human_bytes(os.path.getsize(path)))
        self._render_cards()

        def worker():
            try:
                scan(path, on_finding=self.queue.append,
                     on_progress=lambda d, t: self.progress.set(d / t if t else 1),
                     should_stop=lambda: self.stop_flag)
            finally:
                self.scanning = False

        threading.Thread(target=worker, daemon=True).start()
        self.after(150, self._drain)

    def _drain(self):
        moved = 0
        while self.queue and moved < 800:
            self.findings.append(self.queue.pop(0))
            moved += 1
        named = sum(1 for f in self.findings if f["names"])
        self.stat["streams"].configure(text=f"{len(self.findings):,}")
        self.stat["named"].configure(text=f"{named:,}")
        if moved and not self.search.get().strip():
            self._debounced_render()
        self._update_count()
        if self.scanning or self.queue:
            self.after(200, self._drain)
        else:
            self.progress.set(1)
            self.stop_btn.configure(state="disabled")
            self.export_btn.configure(state="normal" if self.findings else "disabled")
            self.stat["decoded"].configure(
                text=f"{sum(f['decoded'] for f in self.findings) / 1e9:.1f} GB"
                if self.findings else "—")
            self._render_cards()

    def stop(self):
        self.stop_flag = True
        self.stop_btn.configure(state="disabled")

    # ---------------------------------------------------------------- display
    def _visible(self):
        term = self.search.get().strip().lower()
        if not term:
            return self.findings
        hexq = term[2:] if term.startswith("0x") else term
        out = []
        for f in self.findings:
            if any(term in n for n in f["names"]) or f"{f['offset']:x}".startswith(hexq):
                out.append(f)
        return out

    def _debounced_render(self):
        if self._timer:
            self.after_cancel(self._timer)
        self._timer = self.after(180, self._render_cards)

    def _update_count(self):
        rows = self._visible()
        extra = f" · showing first {CAP}" if len(rows) > CAP else ""
        self.count_lbl.configure(text=f"{len(rows):,} stream(s){extra}")

    def _render_cards(self):
        for w in self._card_rows:
            w.destroy()
        self._card_rows = []
        rows = self._visible()
        self._update_count()
        if not rows:
            msg = ("Open a .rpf to begin." if not self.path
                   else "No streams match. Clear the filter, or this archive has no content names "
                        "(binary payloads such as audio, geometry or bounds).")
            lbl = ctk.CTkLabel(self.results, text=msg, text_color=("#5c635a", "#9aa191"))
            lbl.grid(row=0, column=0, padx=16, pady=24, sticky="w")
            self._card_rows.append(lbl)
            return
        for i, f in enumerate(rows[:CAP]):
            self._card_rows.append(self._card(i, f))

    def _card(self, row, f):
        card = ctk.CTkFrame(self.results, corner_radius=12)
        card.grid(row=row, column=0, sticky="ew", padx=6, pady=5)
        card.grid_columnconfigure(0, weight=1)

        top = ctk.CTkFrame(card, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=14, pady=(12, 4))
        top.grid_columnconfigure(3, weight=1)
        ctk.CTkLabel(top, text=f"0x{f['offset']:x}", font=ctk.CTkFont(family="Consolas", size=14),
                     text_color=("#2f7d55", "#6fcf97")).grid(row=0, column=0, sticky="w")
        badge = ctk.CTkLabel(top, text=f" {f['kind']} ", fg_color=KIND_COLOR.get(f["kind"]),
                             corner_radius=6, font=ctk.CTkFont(size=11, weight="bold"),
                             text_color="#ffffff")
        badge.grid(row=0, column=1, padx=10)
        ctk.CTkLabel(top, text=f"{human_bytes(f['decoded'])} · {len(f['names'])} name(s)",
                     text_color=("#5c635a", "#9aa191"),
                     font=ctk.CTkFont(size=12)).grid(row=0, column=2, sticky="w")
        ctk.CTkButton(top, text="Extract", width=78, height=28,
                      command=lambda ff=f: self.extract_one(ff)).grid(row=0, column=4, sticky="e")

        body = f["names"][:14]
        text = "   ".join(body) + (f"   +{len(f['names']) - 14} more" if len(f["names"]) > 14 else "")
        if not f["names"]:
            text = f["preview"] or "(binary payload — no content names)"
        ctk.CTkLabel(card, text=text, justify="left", anchor="w", wraplength=760,
                     font=ctk.CTkFont(family="Consolas", size=12),
                     text_color=("#1b1e1a", "#c9cec3")).grid(
            row=1, column=0, sticky="ew", padx=14, pady=(0, 12))
        return card

    # -------------------------------------------------------------- extraction
    def extract_one(self, f):
        ext = ext_for(f["kind"])
        hint = f["names"][0] if f["names"] else f"0x{f['offset']:x}"
        out = filedialog.asksaveasfilename(
            title="Extract stream", defaultextension=ext,
            initialfile=f"0x{f['offset']:x}{ext}")
        if not out:
            return
        try:
            data = decode_full(self.path, f["offset"], f["stored"])
            with open(out, "wb") as handle:
                handle.write(data)
            self._toast(f"Extracted {human_bytes(len(data))} → {os.path.basename(out)}")
        except Exception as exc:
            self._toast(f"Extract failed: {exc}", error=True)

    def export_shown(self):
        rows = self._visible()
        if not rows:
            return
        folder = filedialog.askdirectory(title="Export all shown streams to…")
        if not folder:
            return
        self.export_btn.configure(state="disabled", text="Exporting…")
        self.update_idletasks()

        def worker():
            ok = 0
            manifest = [("offset", "kind", "decoded_bytes", "names")]
            for f in rows:
                try:
                    data = decode_full(self.path, f["offset"], f["stored"])
                    name = f"0x{f['offset']:x}{ext_for(f['kind'])}"
                    with open(os.path.join(folder, name), "wb") as handle:
                        handle.write(data)
                    manifest.append((f"0x{f['offset']:x}", f["kind"], str(len(data)),
                                     ";".join(f["names"])))
                    ok += 1
                except Exception:
                    pass
            with open(os.path.join(folder, "manifest.tsv"), "w", encoding="utf-8") as handle:
                handle.write("\n".join("\t".join(r) for r in manifest) + "\n")
            self.after(0, lambda: self._export_done(ok, len(rows)))

        threading.Thread(target=worker, daemon=True).start()

    def _export_done(self, ok, total):
        self.export_btn.configure(state="normal", text="Export all shown…")
        self._toast(f"Exported {ok:,} of {total:,} streams + manifest.tsv")

    def _toast(self, text, error=False):
        self.count_lbl.configure(text=text,
                                 text_color="#d66" if error else ("#2f7d55", "#6fcf97"))
        self.after(4000, self._update_count)


def main():
    App().mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
