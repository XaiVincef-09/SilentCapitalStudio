# -*- coding: utf-8 -*-
"""
SILENT CAPITAL STUDIO - desktop app (Windows, Python 3.12)

  GUI :  python studio.py
  CLI :  python studio.py --cli list
         python studio.py --cli folders  Day01_Short1
         python studio.py --cli download Day01_Short1
         python studio.py --cli fetch    Day01_Short1 [--force]   (Pexels / Veo clips from Visual Prompts)
         python studio.py --cli render   Day01_Short1 [--limit 8] [--dry]
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import queue
import subprocess
import sys
import threading
import traceback
from pathlib import Path

if sys.stdout is None:  # --windowed PyInstaller builds
    sys.stdout = open(os.devnull, "w")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")

import clips
import engine
import sheet

APP_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
CFG_PATH = APP_DIR / "config.json"


def ensure_config():
    if not CFG_PATH.exists():
        CFG_PATH.write_text(json.dumps(engine.DEFAULT_CONFIG, indent=2), encoding="utf-8")


def open_path(p: Path):
    p = Path(p)
    p.mkdir(parents=True, exist_ok=True) if not p.suffix else None
    if os.name == "nt":
        os.startfile(str(p))  # noqa
    else:
        subprocess.Popen(["xdg-open", str(p)])


def row_state(cfg, row):
    try:
        P = engine.short_paths(cfg, row["id"])
    except ValueError:
        return dict(voice="bad id", assets="-", rendered="-")
    return dict(voice="yes" if engine.find_voice(cfg, row["id"]) else ("link" if row["audio_url"] else "no"),
                assets=str(len(engine.list_assets(P))),
                rendered="yes" if P["out"].exists() else "no")


def get_audio(cfg, row, log):
    if engine.find_voice(cfg, row["id"]):
        return True
    if not row["audio_url"]:
        log(f"[{row['id']}] no voiceover file and no Audio Output Link yet (run the Apps Script first)")
        return False
    dest = engine.voice_target(cfg, row["id"])
    log(f"[{row['id']}] downloading voiceover from Drive ...")
    sheet.download_audio(row["audio_url"], dest)
    log(f"[{row['id']}] saved {dest}")
    return True


# =============================================================================
# CLI
# =============================================================================
def run_cli(args):
    ensure_config()
    cfg = engine.load_config(CFG_PATH)
    rows = sheet.fetch_rows(cfg)
    if args.cli == "list":
        for r in rows:
            st = row_state(cfg, r)
            print(f"{r['id']:<16} status={r['status']:<12} voice={st['voice']:<5} assets={st['assets']:<3} "
                  f"rendered={st['rendered']:<3} | {r['hook'][:50]}")
        return
    row = next((r for r in rows if r["id"].lower() == (args.short_id or "").lower()), None)
    if not row:
        sys.exit(f"Short ID '{args.short_id}' not found in the sheet.")
    if args.cli == "folders":
        print("created:", engine.prepare_folders(cfg, row["id"])["clips"].parent)
    elif args.cli == "download":
        get_audio(cfg, row, print)
    elif args.cli == "fetch":
        clips.fetch_for_short(cfg, row["id"], row["visual"], log=print, force=args.force)
    elif args.cli == "render":
        if not args.dry and not get_audio(cfg, row, print):
            sys.exit(1)
        engine.render_short(cfg, row["id"], row["script"], log=print, limit=args.limit, dry=args.dry,
                            visual_prompts=row["visual"],
                            progress=lambda f: print(f"\r{f * 100:5.1f}%", end="", flush=True))
        print()


# =============================================================================
# GUI
# =============================================================================
class QueueWriter(io.TextIOBase):
    def __init__(self, q):
        self.q = q

    def write(self, s):
        if s and s.strip():
            self.q.put(("log", s.rstrip()))
        return len(s)

    def flush(self):
        pass


def run_gui():
    import tkinter as tk
    from tkinter import messagebox, ttk

    ensure_config()

    class App:
        def __init__(self, root):
            self.root = root
            root.title("Silent Capital Studio")
            root.geometry("1100x720")
            root.configure(bg="#0b0d0e")
            self.q = queue.Queue()
            self.rows = []
            self.busy = False
            self.cfg = engine.load_config(CFG_PATH)
            style = ttk.Style()
            try:
                style.theme_use("clam")
            except tk.TclError:
                pass
            style.configure("Treeview", background="#12161a", fieldbackground="#12161a", foreground="#e8e3d0",
                            rowheight=28, borderwidth=0)
            style.configure("Treeview.Heading", background="#1d2327", foreground="#D4AF37")
            style.map("Treeview", background=[("selected", "#2a3a2f")])
            style.configure("TButton", padding=6)
            style.configure("Horizontal.TProgressbar", troughcolor="#12161a", background="#D4AF37")

            bar = tk.Frame(root, bg="#0b0d0e")
            bar.pack(fill="x", padx=10, pady=(10, 4))
            self.buttons = []
            for text, cmd in (("Refresh from Sheet", self.refresh), ("Prepare folders", self.on_folders),
                              ("Download voiceover", self.on_download), ("Fetch clips", self.on_fetch),
                              ("Render selected", self.on_render),
                              ("Render all pending", self.on_render_all), ("Open Output", self.on_open_output),
                              ("Edit config", self.on_config)):
                b = ttk.Button(bar, text=text, command=cmd)
                b.pack(side="left", padx=3)
                self.buttons.append(b)

            cols = ("id", "hook", "status", "voice", "assets", "rendered")
            self.tree = ttk.Treeview(root, columns=cols, show="headings", selectmode="extended", height=11)
            for c, w in zip(cols, (140, 470, 110, 70, 70, 90)):
                self.tree.heading(c, text=c.upper())
                self.tree.column(c, width=w, anchor="w")
            self.tree.pack(fill="x", padx=10, pady=6)

            self.pb = ttk.Progressbar(root, mode="determinate", maximum=100)
            self.pb.pack(fill="x", padx=10, pady=(2, 6))
            self.log = tk.Text(root, bg="#080a0b", fg="#bfb99a", insertbackground="#D4AF37", relief="flat",
                               font=("Consolas", 10))
            self.log.pack(fill="both", expand=True, padx=10, pady=(0, 10))
            self.write("Ready. Click 'Refresh from Sheet'.")
            root.after(100, self.pump)
            if self.cfg["sheet_csv_url"] or self.cfg["local_sheet_csv"] or os.environ.get("SC_SHEET_CSV_URL"):
                self.refresh()
            else:
                self.write("Set sheet_csv_url in config.json first (README step 3).")

        # ---- plumbing
        def write(self, s):
            self.log.insert("end", s + "\n")
            self.log.see("end")

        def set_busy(self, b):
            self.busy = b
            for x in self.buttons:
                x.state(["disabled"] if b else ["!disabled"])

        def pump(self):
            try:
                while True:
                    kind, val = self.q.get_nowait()
                    if kind == "log":
                        self.write(val)
                    elif kind == "progress":
                        self.pb["value"] = val * 100
                    elif kind == "rows":
                        self.fill(val)
                    elif kind == "done":
                        self.set_busy(False)
                        self.pb["value"] = 0
                        self.fill(self.rows)
            except queue.Empty:
                pass
            self.root.after(100, self.pump)

        def bg(self, fn):
            if self.busy:
                return
            self.set_busy(True)

            def work():
                try:
                    with contextlib.redirect_stdout(QueueWriter(self.q)), contextlib.redirect_stderr(QueueWriter(self.q)):
                        fn()
                except Exception as exc:  # noqa
                    self.q.put(("log", f"ERROR: {exc}"))
                    self.q.put(("log", traceback.format_exc(limit=3)))
                finally:
                    self.q.put(("done", None))
            threading.Thread(target=work, daemon=True).start()

        def selected(self):
            ids = set(self.tree.selection())
            return [r for r in self.rows if r["id"] in ids]

        def fill(self, rows):
            self.rows = rows
            sel = set(self.tree.selection())
            self.tree.delete(*self.tree.get_children())
            for r in rows:
                st = row_state(self.cfg, r)
                self.tree.insert("", "end", iid=r["id"], values=(r["id"], r["hook"], r["status"], st["voice"],
                                                                 st["assets"], st["rendered"]))
            for i in sel:
                if self.tree.exists(i):
                    self.tree.selection_add(i)

        # ---- actions
        def refresh(self):
            def job():
                self.cfg = engine.load_config(CFG_PATH)
                rows = sheet.fetch_rows(self.cfg)
                self.q.put(("rows", rows))
                print(f"Loaded {len(rows)} short(s) from the sheet.")
            self.bg(job)

        def on_folders(self):
            rows = self.selected()
            if not rows:
                return messagebox.showinfo("Select a row", "Select one or more shorts first.")

            def job():
                for r in rows:
                    P = engine.prepare_folders(self.cfg, r["id"])
                    print(f"[{r['id']}] folders ready: {P['clips'].parent}")
            self.bg(job)
            if rows:
                open_path(engine.short_paths(self.cfg, rows[0]["id"])["day"])

        def on_download(self):
            rows = self.selected()
            if not rows:
                return messagebox.showinfo("Select a row", "Select one or more shorts first.")

            def job():
                for r in rows:
                    try:
                        get_audio(self.cfg, r, print)
                    except Exception as exc:  # noqa
                        print(f"[{r['id']}] ERROR: {exc}")
            self.bg(job)

        def on_fetch(self):
            rows = self.selected()
            if not rows:
                return messagebox.showinfo("Select a row", "Select one or more shorts first.")

            def job():
                for r in rows:
                    try:
                        clips.fetch_for_short(self.cfg, r["id"], r["visual"], log=print)
                    except Exception as exc:  # noqa
                        print(f"[{r['id']}] ERROR: {exc}")
            self.bg(job)

        def _render(self, rows):
            def job():
                for n, r in enumerate(rows, 1):
                    try:
                        print(f"=== {r['id']} ({n}/{len(rows)}) ===")
                        if not get_audio(self.cfg, r, print):
                            continue
                        engine.render_short(self.cfg, r["id"], r["script"], log=print,
                                            visual_prompts=r["visual"],
                                            progress=lambda f: self.q.put(("progress", f)))
                    except Exception as exc:  # noqa
                        print(f"[{r['id']}] ERROR: {exc}")
                        print(traceback.format_exc(limit=3))
            self.bg(job)

        def on_render(self):
            rows = self.selected()
            if not rows:
                return messagebox.showinfo("Select a row", "Select one or more shorts first.")
            self._render(rows)

        def on_render_all(self):
            rows = [r for r in self.rows if row_state(self.cfg, r)["rendered"] == "no"
                    and row_state(self.cfg, r)["voice"] in ("yes", "link")]
            if not rows:
                return messagebox.showinfo("Nothing pending", "No shorts with a voiceover are waiting to render.")
            self._render(rows)

        def on_open_output(self):
            open_path(Path(self.cfg["base_dir"]) / self.cfg["output_dir"])

        def on_config(self):
            open_path(CFG_PATH)

    root = tk.Tk()
    App(root)
    root.mainloop()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cli", choices=["list", "folders", "download", "fetch", "render"])
    ap.add_argument("short_id", nargs="?")
    ap.add_argument("--limit", type=float)
    ap.add_argument("--dry", action="store_true", help="render without audio (fake 29s timeline)")
    ap.add_argument("--force", action="store_true", help="fetch: replace previously fetched clips")
    args = ap.parse_args()
    if args.cli:
        run_cli(args)
    else:
        run_gui()


if __name__ == "__main__":
    main()
