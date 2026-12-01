# -*- coding: utf-8 -*-
"""Reads the production Sheet (published CSV or local CSV) and downloads Drive audio.
No credentials are stored: the Sheet is read through a 'Publish to web' CSV link that you
put in config.json (or the SC_SHEET_CSV_URL environment variable)."""
from __future__ import annotations

import csv
import io
import re
import urllib.request
from pathlib import Path

UA = {"User-Agent": "Mozilla/5.0 SilentCapitalStudio"}


def fetch_rows(cfg: dict):
    url = (cfg.get("sheet_csv_url") or "").strip()
    if url:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
            text = r.read().decode("utf-8-sig")
    elif (cfg.get("local_sheet_csv") or "").strip():
        text = Path(cfg["local_sheet_csv"]).read_text(encoding="utf-8-sig")
    else:
        raise RuntimeError("No sheet source set. Put your Publish-to-web CSV link in config.json "
                           "(sheet_csv_url) or set the SC_SHEET_CSV_URL environment variable.")
    rd = csv.DictReader(io.StringIO(text))
    cols = cfg["columns"]
    headers = {(h or "").strip().lower(): h for h in (rd.fieldnames or [])}

    def header_for(key):
        names = cols.get(key, [])
        for n in ([names] if isinstance(names, str) else names):
            if n.strip().lower() in headers:
                return headers[n.strip().lower()]
        return None

    for need in ("id", "script"):
        if not header_for(need):
            raise RuntimeError(f"No column found for '{need}' (accepted: {cols[need]}). "
                               f"Sheet headers: {list(headers.values())}. Fix 'columns' in config.json.")

    def pick(row, key):
        h = header_for(key)
        return (row.get(h) or "").strip() if h else ""

    rows = []
    for raw in rd:
        sid, script = pick(raw, "id"), pick(raw, "script")
        if not sid or not script:
            continue
        rows.append(dict(id=sid, hook=pick(raw, "hook"), script=script, visual=pick(raw, "visual_prompts"),
                         status=pick(raw, "status"), audio_url=pick(raw, "audio_url")))
    return rows


def drive_id(url: str):
    m = re.search(r"/d/([\w-]{15,})", url) or re.search(r"[?&]id=([\w-]{15,})", url)
    return m.group(1) if m else None


def download_audio(url: str, dest: Path) -> Path:
    fid = drive_id(url)
    direct = f"https://drive.google.com/uc?export=download&id={fid}" if fid else url
    with urllib.request.urlopen(urllib.request.Request(direct, headers=UA), timeout=60) as r:
        ctype = r.headers.get("Content-Type", "")
        data = r.read()
    if "text/html" in ctype or data[:15].lower().startswith((b"<!doctype", b"<html")):
        raise RuntimeError("Drive returned a web page instead of audio. Make sure the file is shared as "
                           "'Anyone with the link', or copy the mp3 into the Day folder by hand.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return dest
