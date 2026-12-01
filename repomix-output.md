This file is a merged representation of the entire codebase, combined into a single document by Repomix.

# File Summary

## Purpose
This file contains a packed representation of the entire repository's contents.
It is designed to be easily consumable by AI systems for analysis, code review,
or other automated processes.

## File Format
The content is organized as follows:
1. This summary section
2. Repository information
3. Directory structure
4. Repository files (if enabled)
5. Multiple file entries, each consisting of:
  a. A header with the file path (## File: path/to/file)
  b. The full contents of the file in a code block

## Usage Guidelines
- This file should be treated as read-only. Any changes should be made to the
  original repository files, not this packed version.
- When processing this file, use the file path to distinguish
  between different files in the repository.
- Be aware that this file may contain sensitive information. Handle it with
  the same level of security as you would the original repository.

## Notes
- Some files may have been excluded based on .gitignore rules and Repomix's configuration
- Binary files are not included in this packed representation. Please refer to the Repository Structure section for a complete list of file paths, including binary files
- Files matching patterns in .gitignore are excluded
- Files matching default ignore patterns are excluded
- Files are sorted by Git change count (files with more changes are at the bottom)

# Directory Structure
```
apps_script/
  Code.gs
build_exe.bat
clips.py
config.json
engine.py
README.md
render_motion_short.py
requirements.txt
sheet.py
studio.py
veo_hook.py
```

# Files

## File: apps_script/Code.gs
```
/**
 * SILENT CAPITAL - Sheet -> ElevenLabs -> Drive voiceover generator
 *
 * Credentials are NEVER in this file. Set them in:
 *   Apps Script editor -> Project Settings -> Script properties
 *     ELEVENLABS_API_KEY   = (your key)
 *     ELEVENLABS_VOICE_ID  = (voice id from ElevenLabs)
 *
 * Columns are found by their header name in Row 1, so column ORDER does not matter.
 * Each header accepts several names (first one found wins). Edit SHEET_NAME / HEADERS to match your tab.
 */
const CONFIG = {
  SHEET_NAME: 'Content_Plan',           // <-- your exact tab name
  HEADERS: {
    id: ['Short ID'],                   // e.g. Day01_Short1
    script: ['Script', 'Voiceover Script'],
    status: ['Status'],
    audioUrl: ['Audio Link', 'Audio Output Link'],
    voiceSettings: ['Voice Settings']   // optional column: JSON, e.g. {"stability":0.3,"speed":1.08}
  },
  STATUS_READY: 'READY',
  STATUS_WORKING: 'GENERATING',
  STATUS_DONE: 'AUDIO_DONE',
  DRIVE_FOLDER: 'Shorts_Audio',
  MODEL_ID: 'eleven_multilingual_v2',
  OUTPUT_FORMAT: 'mp3_44100_128',
  // Energetic, high-conviction delivery (lower stability = more expressive, higher style = more drive)
  DEFAULT_VOICE_SETTINGS: {
    stability: 0.40, similarity_boost: 0.80, style: 0.45, use_speaker_boost: true, speed: 1.05
  },
  MAX_ROWS_PER_RUN: 8,                  // keeps each run under Apps Script's 6-minute limit
  MAX_CHARS: 2500
};

function onOpen() {
  SpreadsheetApp.getUi()
    .createMenu('Silent Capital')
    .addItem('Generate voiceovers (READY rows)', 'generateReadyVoiceovers')
    .addToUi();
}

function generateReadyVoiceovers() {
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(30000)) { notify_('Another run is in progress.'); return; }
  try {
    const props = PropertiesService.getScriptProperties();
    const apiKey = props.getProperty('ELEVENLABS_API_KEY');
    const voiceId = props.getProperty('ELEVENLABS_VOICE_ID');
    if (!apiKey || !voiceId) {
      notify_('Set ELEVENLABS_API_KEY and ELEVENLABS_VOICE_ID in Project Settings -> Script properties.');
      return;
    }
    const sheet = SpreadsheetApp.getActive().getSheetByName(CONFIG.SHEET_NAME);
    if (!sheet) {
      const tabs = SpreadsheetApp.getActive().getSheets().map(function (s) { return s.getName(); }).join(', ');
      notify_('Tab "' + CONFIG.SHEET_NAME + '" not found. Tabs in this file: ' + tabs + '. Edit CONFIG.SHEET_NAME.');
      return;
    }

    const data = sheet.getDataRange().getValues();
    const col = headerIndex_(data[0]);
    const folder = getFolder_(CONFIG.DRIVE_FOLDER);
    let done = 0, failed = 0;

    for (let r = 1; r < data.length && done + failed < CONFIG.MAX_ROWS_PER_RUN; r++) {
      const status = String(data[r][col.status] || '').trim().toUpperCase();
      if (status !== CONFIG.STATUS_READY) continue;
      const id = String(data[r][col.id] || '').trim();
      const text = cleanText_(data[r][col.script]);
      const row = r + 1;
      if (!id || !text) { sheet.getRange(row, col.status + 1).setValue('ERROR: missing ID or script'); failed++; continue; }
      if (text.length > CONFIG.MAX_CHARS) { sheet.getRange(row, col.status + 1).setValue('ERROR: script too long'); failed++; continue; }

      sheet.getRange(row, col.status + 1).setValue(CONFIG.STATUS_WORKING);
      SpreadsheetApp.flush();
      try {
        const settings = parseSettings_(col.voiceSettings >= 0 ? data[r][col.voiceSettings] : '');
        const blob = synthesize_(apiKey, voiceId, text, settings).setName(id + '_voice.mp3');
        const url = saveToDrive_(folder, blob);
        sheet.getRange(row, col.audioUrl + 1).setValue(url);
        sheet.getRange(row, col.status + 1).setValue(CONFIG.STATUS_DONE);
        done++;
      } catch (err) {
        sheet.getRange(row, col.status + 1).setValue('ERROR: ' + String(err.message || err).slice(0, 180));
        failed++;
      }
      Utilities.sleep(400);
    }
    notify_('Voiceovers done: ' + done + ' | failed: ' + failed);
  } finally {
    lock.releaseLock();
  }
}

function synthesize_(apiKey, voiceId, text, voiceSettings) {
  const url = 'https://api.elevenlabs.io/v1/text-to-speech/' + encodeURIComponent(voiceId) +
              '?output_format=' + CONFIG.OUTPUT_FORMAT;
  const res = UrlFetchApp.fetch(url, {
    method: 'post',
    contentType: 'application/json',
    headers: { 'xi-api-key': apiKey, 'Accept': 'audio/mpeg' },
    payload: JSON.stringify({ text: text, model_id: CONFIG.MODEL_ID, voice_settings: voiceSettings }),
    muteHttpExceptions: true
  });
  const code = res.getResponseCode();
  if (code !== 200) throw new Error('ElevenLabs HTTP ' + code + ': ' + res.getContentText().slice(0, 150));
  return res.getBlob();
}

function saveToDrive_(folder, blob) {
  const old = folder.getFilesByName(blob.getName());
  while (old.hasNext()) old.next().setTrashed(true);          // replace, don't duplicate
  const file = folder.createFile(blob);
  try {
    file.setSharing(DriveApp.Access.ANYONE_WITH_LINK, DriveApp.Permission.VIEW); // lets the Windows app download it
  } catch (e) { /* Workspace policy may block link sharing: copy the mp3 into the Day folder by hand */ }
  return file.getUrl();
}

function getFolder_(name) {
  const it = DriveApp.getFoldersByName(name);
  return it.hasNext() ? it.next() : DriveApp.createFolder(name);
}

function headerIndex_(headerRow) {
  const lower = headerRow.map(function (h) { return String(h).trim().toLowerCase(); });
  const out = {};
  Object.keys(CONFIG.HEADERS).forEach(function (k) {
    out[k] = -1;
    CONFIG.HEADERS[k].some(function (name) {
      const i = lower.indexOf(name.toLowerCase());
      if (i >= 0) { out[k] = i; return true; }
      return false;
    });
  });
  ['id', 'script', 'status', 'audioUrl'].forEach(function (k) {
    if (out[k] < 0) throw new Error('No header found for ' + k + ' (accepted: ' + CONFIG.HEADERS[k].join(' / ') + ') in Row 1');
  });
  return out;
}

function cleanText_(v) {
  return String(v || '').replace(/\r/g, '').replace(/[ \t]+/g, ' ').trim();
}

function parseSettings_(cell) {
  const base = JSON.parse(JSON.stringify(CONFIG.DEFAULT_VOICE_SETTINGS));
  if (!cell) return base;
  try { return Object.assign(base, JSON.parse(String(cell))); } catch (e) { return base; }
}

function notify_(msg) {
  try { SpreadsheetApp.getActive().toast(msg, 'Silent Capital', 8); } catch (e) {}
  console.log(msg);
}
```

## File: build_exe.bat
```batch
@echo off
REM Builds dist\SilentCapitalStudio\SilentCapitalStudio.exe (untested on your machine - see README)
py -3.12 -m pip install -r requirements.txt pyinstaller
py -3.12 -m PyInstaller --noconfirm --clean --windowed --name SilentCapitalStudio ^
  --collect-all faster_whisper --collect-all ctranslate2 --collect-all av ^
  --collect-all tokenizers --collect-all onnxruntime --collect-all huggingface_hub ^
  --collect-all moviepy --collect-all imageio --collect-all imageio_ffmpeg ^
  studio.py
copy /Y config.json dist\SilentCapitalStudio\config.json
echo.
echo Done. Run dist\SilentCapitalStudio\SilentCapitalStudio.exe
pause
```

## File: clips.py
```python
# -*- coding: utf-8 -*-
"""
Automatic scene-clip sourcing for Silent Capital Studio.

Each Short gets scene "slots" 01..N. For every slot the first source that has a clip wins:

  1. YOUR OWN FILE   Dayxx\\shortN_clips\\03_anything.mp4        (a file starting with the slot number)
  2. VEO DROP-IN     Dayxx\\shortN_veo\\hook.mp4 | ending.mp4 | scene03.mp4
                     (clips you generated in Google AI Studio and downloaded by hand)
  3. VEO API HOOK    veo_hook.generate_clip()  - only if config veo.enabled and the slot is in veo.slots
  4. PEXELS          free portrait stock video found from the 'Visual Prompts' keywords

Fetched files are copied into shortN_clips as  NN_pexels_<id>.mp4 / NN_veo_<name>.mp4,
so the renderer picks them up like any other clip and re-runs reuse them (no re-download).
"""
from __future__ import annotations

import json
import re
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import engine

UA = {"User-Agent": "Mozilla/5.0 SilentCapitalStudio"}
PEXELS_BASES = ("https://api.pexels.com/v1/videos/search",   # current path
                "https://api.pexels.com/videos/search")      # legacy path (being deprecated)
STOP = set("""a an the of with in on and to at for by as from into over under is are be being its it
this that these those 9:16 vertical image video prompt shot visual hyper specific hyperspecific cinematic
moody high contrast highcontrast emerald accent accents rim lit lighting light edit cue frame camera
slow zoom punch bass hit caption highlight glow glowing neon macro extreme""".split())


# =============================================================================
# VISUAL PROMPTS -> scene prompts -> search queries
# =============================================================================
def parse_visual_prompts(text: str):
    t = (text or "").replace("\r", "")
    parts = [p.strip() for p in re.split(r"\n+|\s*\|\s*|;", t) if p.strip()]
    parts = [re.sub(r"^\s*(?:scene|shot|beat)?\s*\d+\s*[:.)\-]\s*", "", p, flags=re.I).strip() for p in parts]
    parts = [p for p in parts if p]
    if len(parts) < 2 and parts:                      # one blob: try sentences, then commas
        blob = parts[0]
        s = [x.strip() for x in re.split(r"(?<=[.!?])\s+", blob) if x.strip()]
        if len(s) < 3:
            s = [x.strip() for x in blob.split(",") if x.strip()]
        if len(s) >= 3:
            parts = s
    return parts


def pick_even(items, n):
    if len(items) <= n:
        return items
    return [items[round(i * (len(items) - 1) / (n - 1))] for i in range(n)] if n > 1 else items[:1]


def queries_for(prompt: str):
    words = [w for w in re.findall(r"[a-zA-Z][a-zA-Z'\-]+", (prompt or "").lower()) if w not in STOP and len(w) > 2]
    qs = []
    for k in (4, 3, 2):
        q = " ".join(words[:k])
        if q and q not in qs:
            qs.append(q)
    return qs


def slot_name(i: int, n: int) -> str:
    return "hook" if i == 1 else ("ending" if i == n else f"scene{i:02d}")


# =============================================================================
# PEXELS
# =============================================================================
class Pexels:
    def __init__(self, key: str, base_url: str = ""):
        self.key = key
        self.bases = (base_url,) if base_url else PEXELS_BASES
        self.remaining = None

    def search(self, query: str, per_page: int = 15):
        params = urllib.parse.urlencode(dict(query=query, orientation="portrait", per_page=per_page))
        for base in self.bases:
            req = urllib.request.Request(f"{base}?{params}", headers={"Authorization": self.key, **UA})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    self.remaining = r.headers.get("X-Ratelimit-Remaining")
                    return json.loads(r.read().decode("utf-8")).get("videos", [])
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    continue
                if e.code in (401, 403):
                    raise RuntimeError("Pexels rejected the API key (check pexels_api_key in config.json).")
                if e.code == 429:
                    raise RuntimeError("Pexels rate limit reached - wait a while and run Fetch again.")
                raise
        return []

    @staticmethod
    def best_file(video: dict):
        files = [f for f in video.get("video_files", [])
                 if f.get("link") and f.get("width") and f.get("height")
                 and (f.get("file_type") or "video/mp4") == "video/mp4"]
        portrait = [f for f in files if f["height"] >= f["width"]] or files
        good = [f for f in portrait if 1280 <= f["height"] <= 2600]
        if good:
            return min(good, key=lambda f: abs(f["height"] - 1920))
        return max(portrait, key=lambda f: f["height"]) if portrait else None

    def download(self, url: str, dest: Path):
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_suffix(dest.suffix + ".part")
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r, open(part, "wb") as f:
            shutil.copyfileobj(r, f)
        part.replace(dest)
        return dest


# =============================================================================
# MAIN ENTRY
# =============================================================================
def _existing(clips_dir: Path, i: int):
    pre = f"{i:02d}_"
    return [f for f in sorted(clips_dir.glob(pre + "*")) if f.suffix.lower() in engine.VID_EXT | engine.IMG_EXT]


def _dropin(veo_dir: Path, i: int, n: int):
    if not veo_dir.exists():
        return None
    for name in (slot_name(i, n), f"scene{i:02d}", f"scene{i}"):
        for ext in engine.VID_EXT:
            f = veo_dir / (name + ext)
            if f.exists():
                return f
    return None


def fetch_for_short(cfg: dict, short_id: str, visual_prompts: str, log=print, force: bool = False):
    P = engine.prepare_folders(cfg, short_id)
    cc = cfg["clips"]
    clips_dir = P["clips"]
    veo_dir = clips_dir.parent / clips_dir.name.replace("_clips", "_veo")
    veo_dir.mkdir(parents=True, exist_ok=True)

    prompts = parse_visual_prompts(visual_prompts)
    n = len(prompts) if len(prompts) >= 3 else int(cc.get("default_scenes", 7))
    n = max(3, min(n, int(cc.get("max_scenes", 8))))
    prompts = pick_even(prompts, n) if len(prompts) > n else prompts
    log(f"[clips] {short_id}: {n} scene slot(s)")

    others = [f for f in engine.list_assets(P) if not re.match(r"^\d{2}_", f.name)]
    if others:
        log(f"[clips] note: {len(others)} file(s) in {clips_dir.name} have no 01_/02_ prefix - they will be "
            "used as EXTRA scenes. Rename them to 01_, 02_ ... to replace a slot instead.")

    key = cfg.get("pexels_api_key", "").strip()
    pexels = Pexels(key, cc.get("pexels_base_url", "")) if key else None
    veo_cfg = cfg.get("veo", {})
    used_ids, credits, results = set(), [], []
    for f in clips_dir.glob("*_pexels_*"):                 # never reuse a stock clip already in this Short
        m = re.search(r"_pexels_(\d+)", f.name)
        if m:
            used_ids.add(int(m.group(1)))

    for i in range(1, n + 1):
        prompt = prompts[i - 1] if i - 1 < len(prompts) else ""
        name = slot_name(i, n)
        have = _existing(clips_dir, i)
        if have and force:
            for f in have:
                if re.match(rf"^{i:02d}_(pexels|veo)_", f.name):
                    f.unlink()
            have = _existing(clips_dir, i)
        if have:
            log(f"[clips] {i:02d} {name}: keeping {have[0].name}")
            results.append(have[0])
            continue

        drop = _dropin(veo_dir, i, n)                                           # 2) manual Veo drop-in
        if drop:
            dest = clips_dir / f"{i:02d}_veo_{drop.stem}{drop.suffix.lower()}"
            shutil.copy2(drop, dest)
            log(f"[clips] {i:02d} {name}: Veo drop-in {drop.name}")
            results.append(dest)
            credits.append(f"Scene {i:02d}: AI-generated (Google Veo) - {drop.name}")
            continue

        if veo_cfg.get("enabled") and (name in veo_cfg.get("slots", []) or f"scene{i:02d}" in veo_cfg.get("slots", [])):
            try:                                                                  # 3) Veo API hook
                import veo_hook
                full = (prompt or "dark cinematic money and power scene") + ". " + veo_cfg.get("style_suffix", "")
                dest = clips_dir / f"{i:02d}_veo_{name}.mp4"
                out = veo_hook.generate_clip(full, dest, cfg, log)
                if out and Path(out).exists():
                    log(f"[clips] {i:02d} {name}: generated with Veo")
                    results.append(Path(out))
                    credits.append(f"Scene {i:02d}: AI-generated (Google Veo)")
                    continue
            except Exception as exc:  # noqa
                log(f"[clips] {i:02d} {name}: Veo hook failed ({exc}); trying Pexels")

        if not pexels:                                                            # 4) Pexels
            log(f"[clips] {i:02d} {name}: no clip (set pexels_api_key, or drop a file into {clips_dir.name})")
            continue
        queries = queries_for(prompt) + [cc["fallback_queries"][(i - 1) % len(cc["fallback_queries"])]]
        got = False
        for q in queries:
            vids = [v for v in pexels.search(q)
                    if v.get("id") not in used_ids and float(v.get("duration") or 0) >= cc.get("min_clip_seconds", 3)]
            time.sleep(0.4)
            if not vids:
                continue
            vids.sort(key=lambda v: (abs(float(v.get("duration") or 0) - 10), 0))
            for v in vids:
                f = pexels.best_file(v)
                if not f:
                    continue
                dest = clips_dir / f"{i:02d}_pexels_{v['id']}.mp4"
                pexels.download(f["link"], dest)
                used_ids.add(v["id"])
                u = v.get("user") or {}
                credits.append(f"Scene {i:02d} ('{q}'): video by {u.get('name', 'unknown')} "
                               f"({u.get('url', '')}) on Pexels - {v.get('url', '')}")
                log(f"[clips] {i:02d} {name}: '{q}' -> {dest.name}")
                results.append(dest)
                got = True
                break
            if got:
                break
        if not got:
            log(f"[clips] {i:02d} {name}: nothing found for {queries}")

    credit_path = None
    if credits:
        credit_path = P["out_dir"] / "credits" / f"{short_id}_credits.txt"
        credit_path.parent.mkdir(parents=True, exist_ok=True)
        credit_path.write_text("Footage from Pexels (https://www.pexels.com)\n" + "\n".join(credits) + "\n",
                               encoding="utf-8")
        log(f"[clips] credits saved: {credit_path}")
    if pexels and pexels.remaining:
        log(f"[clips] Pexels requests left this month: {pexels.remaining}")
    return dict(clips=results, credits=credit_path)
```

## File: config.json
```json
{
  "base_dir": "C:/SilentCapital",
  "output_dir": "Output",
  "ambient_file": "dark_ambient.mp3",
  "voice_file_pattern": "{id}_voice.mp3",
  "sheet_csv_url": "",
  "local_sheet_csv": "",
  "columns": {
    "id": [
      "Short ID"
    ],
    "hook": [
      "Hook"
    ],
    "script": [
      "Script",
      "Voiceover Script"
    ],
    "visual_prompts": [
      "Visual Prompts"
    ],
    "status": [
      "Status"
    ],
    "audio_url": [
      "Audio Link",
      "Audio Output Link"
    ]
  },
  "whisper_model": "small.en",
  "sfx": true,
  "bitrate": "12M",
  "pexels_api_key": "",
  "google_ai_studio_api_key": "",
  "clips": {
    "auto_fetch_on_render": false,
    "max_scenes": 8,
    "default_scenes": 7,
    "min_clip_seconds": 3,
    "fallback_queries": [
      "luxury city night",
      "money cash dark",
      "businessman silhouette",
      "gold particles dark",
      "stock market screen",
      "dark office window"
    ],
    "pexels_base_url": ""
  },
  "veo": {
    "enabled": false,
    "slots": [
      "hook",
      "ending"
    ],
    "model": "veo-3.0-fast-generate-001",
    "style_suffix": "vertical 9:16, cinematic, dark moody lighting, gold and emerald accents, no text, no logos"
  }
}
```

## File: engine.py
```python
# -*- coding: utf-8 -*-
"""
Silent Capital Studio - render engine.

Turns (script text + ElevenLabs voiceover + optional clips/images) into a
1080x1920 motion Short. Visual building blocks live in render_motion_short.py.

Per-Short folder layout (Short ID "Day01_Short1"):
  <base>\\Day01\\Day01_Short1_voice.mp3
  <base>\\Day01\\short1_clips\\*.mp4|mov|webm     (optional, natural-sorted)
  <base>\\Day01\\short1_images\\*.jpg|png|webp    (optional, natural-sorted)
  <base>\\Output\\Day01_Short1_MOTION.mp4
"""
from __future__ import annotations

import json
import math
import os
import re
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageOps

import render_motion_short as R

try:
    from moviepy import VideoFileClip
except ImportError:  # moviepy 1.x
    from moviepy.editor import VideoFileClip

W, H = R.W, R.H
IMG_EXT = {".jpg", ".jpeg", ".png", ".webp"}
VID_EXT = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}
AUDIO_EXT = (".mp3", ".wav", ".m4a")
PRESETS = {"day01_short1": "short1"}   # hand-built scene set (used only when no assets exist)

DEFAULT_CONFIG = {
    "base_dir": "C:/SilentCapital",
    "output_dir": "Output",
    "ambient_file": "dark_ambient.mp3",
    "voice_file_pattern": "{id}_voice.mp3",
    "sheet_csv_url": "",
    "local_sheet_csv": "",
    # Each column accepts one header name or a list of accepted names (first match wins).
    "columns": {
        "id": ["Short ID"],
        "hook": ["Hook"],
        "script": ["Script", "Voiceover Script"],
        "visual_prompts": ["Visual Prompts"],
        "status": ["Status"],
        "audio_url": ["Audio Link", "Audio Output Link"],
    },
    "whisper_model": "small.en",
    "sfx": True,
    "bitrate": "12M",
    # Keys are optional. Leave empty to skip that provider (env vars SC_PEXELS_API_KEY /
    # SC_GOOGLE_API_KEY override these).
    "pexels_api_key": "",
    "google_ai_studio_api_key": "",
    "clips": {
        "auto_fetch_on_render": False,   # fetch missing scene clips automatically when rendering
        "max_scenes": 8,
        "default_scenes": 7,
        "min_clip_seconds": 3,
        "fallback_queries": ["luxury city night", "money cash dark", "businessman silhouette",
                             "gold particles dark", "stock market screen", "dark office window"],
        "pexels_base_url": "",           # leave empty (testing hook)
    },
    "veo": {
        "enabled": False,                # paid API - see veo_hook.py
        "slots": ["hook", "ending"],     # which scenes to generate with Veo
        "model": "veo-3.0-fast-generate-001",
        "style_suffix": "vertical 9:16, cinematic, dark moody lighting, gold and emerald accents, no text, no logos",
    },
}


# =============================================================================
# CONFIG / PATHS
# =============================================================================
def load_config(path: Path) -> dict:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if path.exists():
        user = json.loads(path.read_text(encoding="utf-8-sig"))
        for key in ("columns", "clips", "veo"):
            cfg[key].update(user.pop(key, {}))
        cfg.update(user)
    for var, key in (("SC_SHEET_CSV_URL", "sheet_csv_url"), ("SC_PEXELS_API_KEY", "pexels_api_key"),
                     ("SC_GOOGLE_API_KEY", "google_ai_studio_api_key")):
        if os.environ.get(var):
            cfg[key] = os.environ[var]
    return cfg


def short_paths(cfg: dict, short_id: str) -> dict:
    m = re.match(r"^(day\d+)[_\-\s]*(short\d+)", short_id.strip(), re.I)
    if not m:
        raise ValueError(f"Short ID '{short_id}' must look like Day01_Short1")
    day, sh = m.group(1), m.group(2).lower()
    base = Path(cfg["base_dir"])
    day_dir = base / day
    out_dir = base / cfg["output_dir"]
    return dict(base=base, day=day_dir, images=day_dir / f"{sh}_images", clips=day_dir / f"{sh}_clips",
                out_dir=out_dir, out=out_dir / f"{short_id}_MOTION.mp4",
                cache=out_dir / "cache" / f"{short_id}_words.json")


def voice_target(cfg: dict, short_id: str) -> Path:
    return short_paths(cfg, short_id)["day"] / cfg["voice_file_pattern"].format(id=short_id)


def find_voice(cfg: dict, short_id: str):
    P = short_paths(cfg, short_id)
    name = cfg["voice_file_pattern"].format(id=short_id)
    stem = Path(name).stem
    for d in (P["day"], P["base"]):
        for ext in (Path(name).suffix,) + AUDIO_EXT:
            f = d / (stem + ext)
            if f.exists():
                return f
    if P["day"].exists():
        for f in sorted(P["day"].glob(f"{short_id}*")):
            if f.suffix.lower() in AUDIO_EXT:
                return f
    return None


def prepare_folders(cfg: dict, short_id: str):
    P = short_paths(cfg, short_id)
    for k in ("images", "clips", "out_dir"):
        P[k].mkdir(parents=True, exist_ok=True)
    return P


def natural_key(p: Path):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", p.name)]


def list_assets(P: dict):
    files = []
    for d in (P["clips"], P["images"]):
        if d.exists():
            files += [f for f in d.iterdir() if f.suffix.lower() in IMG_EXT | VID_EXT]
    return sorted(files, key=natural_key)


# =============================================================================
# SCRIPT TEXT
# =============================================================================
def clean_script(text: str) -> str:
    t = re.sub(r"<[^>]+>", " ", text or "")          # <break time="0.3s"/> etc.
    t = re.sub(r"\[[^\]]*\]", " ", t)                # [pause] cues
    t = t.replace("\u2026", "...")
    t = re.sub(r"\s*[\u2014\u2013]\s*", ", ", t)
    return re.sub(r"\s+", " ", t).strip()


def tokenize(text: str):
    toks = []
    for part in clean_script(text).split():
        if re.search(r"[A-Za-z0-9]", part) or not toks:
            toks.append(part)
        else:
            toks[-1] += part
    return toks


# =============================================================================
# SCENES BUILT FROM ASSETS / GENERIC MOTION
# =============================================================================
def grade(img: Image.Image) -> Image.Image:
    """Brand grade: darker, slightly desaturated, warm-emerald shadows."""
    a = np.asarray(img, np.float32)
    g = a.mean(2, keepdims=True)
    a = g * 0.30 + a * 0.70
    a = a * np.array([0.80, 0.76, 0.66], np.float32) + np.array([5, 8, 7], np.float32)
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


class ImageScene:
    def __init__(self, path: Path):
        img = Image.open(path).convert("RGB")
        self.img = grade(ImageOps.fit(img, (W, H), Image.BICUBIC))

    def __call__(self, p, t, dur):
        return self.img

    def close(self):
        pass


class ClipScene:
    def __init__(self, path: Path):
        self.clip = VideoFileClip(str(path), audio=False)
        self.length = max(float(self.clip.duration) - 0.05, 0.2)

    def __call__(self, p, t, dur):
        frame = self.clip.get_frame(t % self.length)
        return grade(ImageOps.fit(Image.fromarray(frame), (W, H), Image.BILINEAR))

    def close(self):
        try:
            self.clip.close()
        except Exception:
            pass


class GenericScene:
    """Procedural fallback: drifting gold dust, sweeping emerald light, pulsing rings."""

    def __init__(self, seed: int):
        rng = np.random.default_rng(100 + seed)
        n = 110
        self.seed = seed
        self.x = rng.uniform(0, W, n)
        self.y0 = rng.uniform(0, H, n)
        self.sp = rng.uniform(20, 90, n)
        self.r = rng.uniform(10, 34, n)
        self.ph = rng.random(n)
        palettes = [((2, 4, 5), (2, 16, 12), R.EMERALD), ((5, 4, 2), (20, 15, 4), R.GOLD),
                    ((2, 3, 4), (6, 10, 12), R.EMERALD)]
        top, bot, self.accent = palettes[seed % 3]
        self.bg = R.make_bg(W, H, top, bot, glows=[(540, 1500, 900, self.accent, 0.22)])
        self.cx = 540 + (-140 if seed % 2 else 140)

    def __call__(self, p, t, dur):
        arr = R.to_arr(self.bg)
        bx = R.lerp(120, 960, (p + self.seed * 0.23) % 1.0)
        R.add_glow(arr, bx, 760, 620, self.accent, 0.30)
        for i in range(len(self.x)):
            y = (self.y0[i] - t * self.sp[i]) % H
            x = self.x[i] + 26 * math.sin(t * 0.8 + self.ph[i] * 9)
            tw = 0.5 + 0.5 * math.sin(t * 2.2 + self.ph[i] * 12)
            R.add_glow(arr, x, y, self.r[i], R.GOLD, 0.35 * tw)
        img = R.to_img(arr)
        d = ImageDraw.Draw(img)
        for k in range(4):
            u = ((t * 0.35 + k * 0.25) % 1.0)
            r = 160 + u * 620
            c = tuple(int(v * (1 - u) * 0.55) for v in R.GOLD)
            d.ellipse((self.cx - r, 900 - r, self.cx + r, 900 + r), outline=c, width=4)
        return img

    def close(self):
        pass


def kb_cam(i: int, strength: float):
    """Ken-Burns style camera; alternates push-in / pull-out and drift direction."""
    d = 1 if i % 2 == 0 else -1
    push = (i % 3 != 2)

    def f(p, t, dur):
        u = R.ease_in_out(p)
        z = R.lerp(1.0 + 0.04 * strength / 0.2, 1.0 + strength, u) if push else R.lerp(1.0 + strength, 1.04, u)
        return z, 540 + d * R.lerp(-40, 40, p), 960 + R.lerp(-30, 30, p) * (-d), 0
    return f


# =============================================================================
# TIMELINE
# =============================================================================
def build_timeline(tokens, vo_dur, words, n_scenes, want_preset):
    times = R.align_times(tokens, words, vo_dur)
    times = [(s + R.LEAD, e + R.LEAD) for s, e in times]
    total = R.LEAD + vo_dur + R.TAIL
    norm = [R.norm_tok(t) for t in tokens]
    starts, used_preset = None, False
    if want_preset:
        idxs = [0 if ph is None else R.find_phrase(norm, ph) for ph in R.SCENE_PHRASES]
        if all(i is not None for i in idxs):
            starts = [0.0 if k == 0 else times[i][0] - 0.05 for k, i in enumerate(idxs)]
            used_preset = True
    if starts is None:
        n = max(1, n_scenes)
        starts = [0.0] + [times[min(len(tokens) - 1, round(k * len(tokens) / n))][0] - 0.05 for k in range(1, n)]
    for k in range(1, len(starts)):
        starts[k] = max(starts[k], starts[k - 1] + 0.8)
    return starts, total, R.build_groups(tokens, times), used_preset


# =============================================================================
# RENDER
# =============================================================================
def render_short(cfg, short_id, script, log=print, progress=None, limit=None, dry=False, force_whisper=False,
                 visual_prompts=""):
    P = short_paths(cfg, short_id)
    tokens = tokenize(script)
    if len(tokens) < 5:
        raise ValueError("Script is empty or too short - check the Voiceover Script column.")
    P["out_dir"].mkdir(parents=True, exist_ok=True)
    assets = list_assets(P)
    if not assets and not dry and cfg["clips"].get("auto_fetch_on_render"):
        try:
            import clips
            clips.fetch_for_short(cfg, short_id, visual_prompts, log=log)
            assets = list_assets(P)
        except Exception as exc:  # noqa - rendering continues with generic scenes
            log(f"[clips] auto-fetch skipped: {exc}")

    vo, words, vp = None, None, None
    if dry:
        vo_dur = 29.0
    else:
        vp = find_voice(cfg, short_id)
        if not vp:
            raise FileNotFoundError(f"Voiceover not found. Expected: {voice_target(cfg, short_id)}")
        log(f"[audio] {vp.name}")
        vo = R.load_audio(vp)
        vo_dur = len(vo) / R.SR
        words = R.transcribe_words(vp, P["cache"], force_whisper, cfg.get("whisper_model", "small.en"))

    total = R.LEAD + vo_dur + R.TAIL
    max_n = max(1, int(total // 1.0))
    want_preset = PRESETS.get(short_id.lower()) == "short1" and not assets
    if want_preset:
        n = len(R.SCENES)
    elif assets:
        n = min(len(assets), max_n)
        if len(assets) > n:
            log(f"[scenes] {len(assets)} assets but only {n} fit the voiceover; using the first {n}")
    else:
        n = min(7, max_n)

    starts, total, groups, used_preset = build_timeline(tokens, vo_dur, words, n, want_preset)
    n = len(starts)

    closers = []
    if used_preset:
        scenes = R.SCENES
        log("[scenes] built-in Day01_Short1 motion scenes")
    elif assets:
        scenes = []
        for i, a in enumerate(assets[:n]):
            if a.suffix.lower() in VID_EXT:
                sc = ClipScene(a)
                cam = kb_cam(i, 0.10)
            else:
                sc = ImageScene(a)
                cam = kb_cam(i, 0.22)
            closers.append(sc)
            scenes.append((sc, cam))
        log(f"[scenes] {len(scenes)} scene(s) from your clips/images")
    else:
        scenes = []
        for i in range(n):
            sc = GenericScene(i)
            scenes.append((sc, kb_cam(i, 0.12)))
        log(f"[scenes] no assets found - using {n} generic motion scenes")
    log("[timeline] total %.1fs | starts: %s" % (total, ", ".join(f"{s:.1f}" for s in starts)))

    R._CAP_CACHE.clear()
    last = [-1]

    def on_frame(t):
        k = int(t * 2)
        if progress and k != last[0]:
            last[0] = k
            progress(min(1.0, t / max(dur, 0.1)))

    rend = R.Renderer(starts, total, groups, scenes=scenes, on_frame=on_frame)
    dur = min(total, limit) if limit else total
    clip = R.VideoClip(rend, duration=dur)

    out = P["out"]
    if limit or dry:
        out = out.with_name(out.stem + ("_DRY" if dry else "_PREVIEW") + out.suffix)
    try:
        if vo is not None:
            amb_path = P["base"] / cfg["ambient_file"]
            ambient = R.load_audio(amb_path) if amb_path.exists() else None
            if ambient is None:
                log(f"[audio] ambient not found ({amb_path}); mixing voice + SFX only")
            wav = Path(tempfile.gettempdir()) / f"sc_mix_{short_id}.wav"
            R.build_mix(vo, ambient, total, starts, wav, sfx=bool(cfg.get("sfx", True)))
            audio = R.AudioFileClip(str(wav))
            if limit:
                audio = audio.subclipped(0, dur) if hasattr(audio, "subclipped") else audio.subclip(0, dur)
            clip = clip.with_audio(audio) if hasattr(clip, "with_audio") else clip.set_audio(audio)
        log(f"[render] writing {out.name} ...")
        clip.write_videofile(
            str(out), fps=R.FPS, codec="libx264", audio_codec="aac", audio_bitrate="192k",
            bitrate=cfg.get("bitrate", "12M"), preset="medium", threads=os.cpu_count() or 4,
            logger=None, ffmpeg_params=["-pix_fmt", "yuv420p", "-movflags", "+faststart"])
    finally:
        for sc in closers:
            sc.close()
    if progress:
        progress(1.0)
    log(f"[done] {out}")
    return out
```

## File: README.md
```markdown
# Silent Capital Studio

Sheet -> ElevenLabs (Apps Script) -> Drive -> Windows app -> 1080x1920 motion Short.

## Folder layout
    C:\SilentCapital\
      dark_ambient.mp3
      Day01\
        Day01_Short1_voice.mp3          (downloaded automatically from the Drive link)
        short1_clips\   01_*.mp4 ...    (optional, sorted by name)
        short1_images\  01_*.jpg ...    (optional, sorted by name)
      Output\Day01_Short1_MOTION.mp4

If a Short has no clips/images, the app uses generic motion scenes (Day01_Short1 uses its
hand-built scenes). Name files 01_, 02_, 03_ ... to control scene order across both folders.
Scenes are split evenly across the script by word count.

## Setup
1. **Apps Script:** Sheet -> Extensions -> Apps Script -> paste apps_script/Code.gs.
   Set `SHEET_NAME` and `HEADERS` to match your tab. Project Settings -> Script properties:
   `ELEVENLABS_API_KEY`, `ELEVENLABS_VOICE_ID`. Set a row's Status to `READY`, then
   menu **Silent Capital -> Generate voiceovers**. It writes the Drive link and `AUDIO_DONE`.
2. **Windows:** `py -3.12 -m pip install -r requirements.txt`
3. **Sheet link for the app:** Sheet -> File -> Share -> Publish to web -> pick your tab ->
   CSV -> Publish. Paste the link into `config.json` (`sheet_csv_url`) or set the environment
   variable `SC_SHEET_CSV_URL`. (Anyone with that link can read the tab - don't publish
   secrets. Alternative: export the tab to CSV and set `local_sheet_csv`.)
4. Match `columns` in `config.json` to your header names.
5. Run `python studio.py`: Refresh -> select a row -> Render selected.

## Automatic clips (optional)
Put a free Pexels API key in `config.json` -> `pexels_api_key` (or env var `SC_PEXELS_API_KEY`).
Then select a row -> **Fetch clips** (or `python studio.py --cli fetch Day01_Short1`).
- One scene per line of the **Visual Prompts** cell (a `1.` / `Scene 1:` prefix is fine; also `|` or `;`).
  Keep each line to keywords like `dark boardroom golden chess pieces`.
- Clips are saved as `01_pexels_<id>.mp4 ...` in `short1_clips`. Your own file named `03_mine.mp4` replaces slot 3.
- Credits are written to `Output\credits\<id>_credits.txt` - paste them in your video description
  (Pexels asks you to credit them and the creator where you can).
- Free limits: 200 requests/hour, 20,000/month (a Short uses roughly 7-20).
- Set `clips.auto_fetch_on_render` to `true` to fetch automatically when a Short has no clips.

**Veo / Google AI Studio:** easiest is manual - generate in AI Studio, download, and save as
`Day01\short1_veo\hook.mp4` and `ending.mp4` (or `scene03.mp4`). Fetch copies them into place.
For API generation, edit `veo_hook.py`, `pip install google-genai`, set `google_ai_studio_api_key`
and `veo.enabled: true` (paid, billed per generation).
Keep keys out of anything you share: config.json holds them in plain text on your laptop.

## Standalone .exe (optional)
Run `build_exe.bat`, then use `dist\SilentCapitalStudio\SilentCapitalStudio.exe` (keep
config.json next to it). faster-whisper downloads its model on first render.
```

## File: render_motion_short.py
```python
# -*- coding: utf-8 -*-
"""
SILENT CAPITAL (@SilentCapitalHQ) - Day 01 / Short #1 - MOTION RENDERER
Windows / Python 3.12 / moviepy + pillow + numpy + faster-whisper

Place in : C:\\SilentCapital\\render_motion_short.py
Needs    : C:\\SilentCapital\\Day01_Short1_VO.mp3   (ElevenLabs voiceover of SCRIPT below)
           C:\\SilentCapital\\dark_ambient.mp3
Output   : C:\\SilentCapital\\Output\\Day01_Short1_MOTION.mp4

Run      : python render_motion_short.py
Preview  : python render_motion_short.py --dry --still 3.0 --png still.png
Quick cut: python render_motion_short.py --limit 6

pip install moviepy pillow numpy faster-whisper
(faster-whisper downloads the small.en model on first run; if it fails, the
 script falls back to even word timing so you still get a render.)
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import tempfile
import wave
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

try:  # moviepy 2.x
    from moviepy import AudioFileClip, VideoClip
except ImportError:  # moviepy 1.x
    from moviepy.editor import AudioFileClip, VideoClip

# =============================================================================
# CONFIG
# =============================================================================
BASE_DIR = Path(r"C:\SilentCapital")
VO_NAME = "Day01_Short1_VO.mp3"
AMBIENT_NAME = "dark_ambient.mp3"
OUT_NAME = "Day01_Short1_MOTION.mp4"

W, H, FPS = 1080, 1920, 30
SR = 44100
LEAD = 0.08          # seconds of video before the voice starts
TAIL = 0.45          # seconds after the last word (loop breathing room)
TRANS = 0.13         # transition half-width in seconds

GOLD = (212, 175, 55)        # #D4AF37 antique gold
GOLD_HI = (255, 226, 130)
EMERALD = (16, 185, 129)
RED = (205, 45, 45)

# Paste exactly this into ElevenLabs.
SCRIPT = (
    "Luxury brands don't want rich customers. They want insecure ones. "
    "A rich person buys quality. An insecure person buys proof. "
    "That's why a handbag costs dozens of times its materials. "
    "Economists call it a Veblen good. Raise the price... and demand RISES. "
    "Hide the discounts. Burn the unsold stock. "
    "Scarcity creates desire. Desire creates shame. Shame opens wallets. "
    "Every logo you wear is a confession. "
    "You're not buying leather. You're renting respect. "
    "So ask yourself... who are they really chasing?"
)

KEY_WORDS = {
    "luxury", "rich", "insecure", "quality", "proof", "dozens", "veblen", "price",
    "demand", "rises", "burn", "scarcity", "desire", "shame", "wallets", "logo",
    "confession", "renting", "respect", "chasing", "discounts", "stock",
}

# A scene starts at the first occurrence of these phrases (scene 1 starts at 0).
SCENE_PHRASES = [None, "a rich person", "that's why", "economists call",
                 "hide the", "every logo", "so ask"]
FALLBACK_FRACS = [0.0, 0.125, 0.25, 0.36, 0.51, 0.71, 0.89]
TRANSITIONS = ["whip", "flash", "glitch", "whip", "flash", "glitch"]


# =============================================================================
# SMALL HELPERS
# =============================================================================
def clamp(x, a=0.0, b=1.0):
    return max(a, min(b, x))


def lerp(a, b, u):
    return a + (b - a) * u


def lerp_col(a, b, u):
    return tuple(int(round(lerp(x, y, u))) for x, y in zip(a, b))


def ease_out(u):
    u = clamp(u)
    return 1 - (1 - u) ** 3


def ease_in_out(u):
    u = clamp(u)
    return u * u * (3 - 2 * u)


def back_out(u):
    u = clamp(u)
    c1 = 1.70158
    c3 = c1 + 1
    return 1 + c3 * (u - 1) ** 3 + c1 * (u - 1) ** 2


def norm_tok(s: str) -> str:
    return re.sub(r"[^a-z0-9']", "", s.lower())


@lru_cache(maxsize=None)
def font(size: int, impact: bool = True):
    cands = []
    if impact:
        cands.append(r"C:\Windows\Fonts\impact.ttf")
    cands += [r"C:\Windows\Fonts\arialbd.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]
    for c in cands:
        try:
            return ImageFont.truetype(c, size)
        except OSError:
            continue
    return ImageFont.load_default()


def to_img(arr) -> Image.Image:
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))


def to_arr(img: Image.Image):
    return np.array(img, dtype=np.float32)


# =============================================================================
# LIGHT / GLOW PRIMITIVES
# =============================================================================
_GLOW = {}


def glow_sprite(r: int):
    s = _GLOW.get(r)
    if s is None:
        y, x = np.mgrid[-r:r, -r:r].astype(np.float32)
        d2 = (x * x + y * y) / float(r * r)
        s = (np.exp(-3.5 * d2) * np.clip(1 - d2, 0, 1)).astype(np.float32)
        _GLOW[r] = s
    return s


def add_glow(arr, cx, cy, r, color, k=1.0):
    r = max(8, int(round(r / 8.0)) * 8)
    s = glow_sprite(r)
    x0, y0 = int(cx) - r, int(cy) - r
    ax0, ay0 = max(x0, 0), max(y0, 0)
    ax1, ay1 = min(x0 + 2 * r, arr.shape[1]), min(y0 + 2 * r, arr.shape[0])
    if ax0 >= ax1 or ay0 >= ay1:
        return
    sub = s[ay0 - y0:ay1 - y0, ax0 - x0:ax1 - x0, None]
    arr[ay0:ay1, ax0:ax1] += sub * (np.array(color, np.float32) * k)


def add_beam(arr, x0, x1, w0, w1, color, k=1.0):
    h, w = arr.shape[:2]
    ys = np.linspace(0, 1, h, dtype=np.float32)[:, None]
    cx = x0 + (x1 - x0) * ys
    wd = w0 + (w1 - w0) * ys
    xs = np.arange(w, dtype=np.float32)[None, :]
    m = np.exp(-(((xs - cx) / wd) ** 2)) * (1 - ys * 0.85)
    arr += m[..., None] * (np.array(color, np.float32) * k)


def make_bg(w, h, top, bottom, glows=(), beams=()):
    y = np.linspace(0, 1, h, dtype=np.float32)[:, None, None]
    arr = np.array(top, np.float32) * (1 - y) + np.array(bottom, np.float32) * y
    arr = np.broadcast_to(arr, (h, w, 3)).copy()
    for g in glows:
        add_glow(arr, *g)
    for b in beams:
        add_beam(arr, *b)
    return to_img(arr)


# =============================================================================
# SPRITES: gold bag + chess king (shade maps, 0 = transparent)
# =============================================================================
@lru_cache(maxsize=None)
def bag_sprite(s: int):
    sz = int(s * 1.3)
    m = Image.new("L", (sz, sz), 0)
    d = ImageDraw.Draw(m)
    cx, top = sz / 2, sz * 0.40
    bw, bh = s * 0.95, s * 0.62
    d.arc((cx - bw * 0.28, top - bh * 0.55, cx + bw * 0.28, top + bh * 0.35), 180, 360,
          fill=200, width=max(5, int(s * 0.05)))
    d.rounded_rectangle((cx - bw / 2, top, cx + bw / 2, top + bh), radius=int(s * 0.08), fill=215)
    d.polygon([(cx - bw / 2, top), (cx + bw / 2, top), (cx, top + bh * 0.52)], fill=140)
    d.ellipse((cx - s * 0.05, top + bh * 0.42, cx + s * 0.05, top + bh * 0.42 + s * 0.1), fill=255)
    return np.asarray(m, np.float32) / 255.0


@lru_cache(maxsize=None)
def king_sprite(hk: int):
    u = hk / 900.0
    wk = int(hk * 0.62)
    m = Image.new("L", (wk, hk), 0)
    d = ImageDraw.Draw(m)
    cx, base = wk / 2, hk - 2
    d.rounded_rectangle((cx - 190 * u, base - 70 * u, cx + 190 * u, base), radius=int(20 * u), fill=150)
    d.rectangle((cx - 150 * u, base - 110 * u, cx + 150 * u, base - 70 * u), fill=190)
    d.polygon([(cx - 125 * u, base - 110 * u), (cx + 125 * u, base - 110 * u),
               (cx + 75 * u, base - 420 * u), (cx - 75 * u, base - 420 * u)], fill=225)
    d.rounded_rectangle((cx - 135 * u, base - 470 * u, cx + 135 * u, base - 420 * u),
                        radius=int(18 * u), fill=245)
    d.ellipse((cx - 105 * u, base - 640 * u, cx + 105 * u, base - 455 * u), fill=235)
    d.rectangle((cx - 95 * u, base - 690 * u, cx + 95 * u, base - 640 * u), fill=250)
    d.rectangle((cx - 17 * u, base - 880 * u, cx + 17 * u, base - 690 * u), fill=255)
    d.rectangle((cx - 70 * u, base - 820 * u, cx + 70 * u, base - 786 * u), fill=255)
    return np.asarray(m, np.float32) / 255.0


def blit_gold(arr, shade, cx, cy, glint, col=GOLD):
    h, w = shade.shape
    x0, y0 = int(round(cx - w / 2)), int(round(cy - h / 2))
    ax0, ay0 = max(x0, 0), max(y0, 0)
    ax1, ay1 = min(x0 + w, arr.shape[1]), min(y0 + h, arr.shape[0])
    if ax0 >= ax1 or ay0 >= ay1:
        return
    sh = shade[ay0 - y0:ay1 - y0, ax0 - x0:ax1 - x0]
    m = (sh > 0)[..., None]
    xx = np.arange(ax0 - x0, ax1 - x0, dtype=np.float32)[None, :] / w
    yy = np.arange(ay0 - y0, ay1 - y0, dtype=np.float32)[:, None] / h
    band = np.exp(-(((xx + yy * 0.35) - glint) * 7.0) ** 2)[..., None]
    c = (np.array(col, np.float32) * sh[..., None] * 1.15
         + band * np.array((255, 240, 190), np.float32) * 0.6)
    reg = arr[ay0:ay1, ax0:ax1]
    reg[:] = np.where(m, c, reg)


def draw_person(d, cx, base, h, col, hunch=0.0, bags=False, bag_col=GOLD):
    r = h * 0.075
    hx = cx + hunch * h * 0.07
    hy = base - h * 0.86 + hunch * h * 0.05
    sh_y = base - h * 0.74 + hunch * h * 0.06
    sw = h * 0.17
    off = hunch * h * 0.05
    d.rectangle((hx - r * 0.4, hy + r * 0.6, hx + r * 0.4, sh_y + 6), fill=col)
    d.ellipse((hx - r, hy - r, hx + r, hy + r), fill=col)
    d.polygon([(cx - sw + off, sh_y), (cx + sw + off, sh_y),
               (cx + sw * 1.25, base - h * 0.1), (cx - sw * 1.25, base - h * 0.1)], fill=col)
    d.rectangle((cx - sw * 0.7, base - h * 0.12, cx - sw * 0.1, base), fill=col)
    d.rectangle((cx + sw * 0.1, base - h * 0.12, cx + sw * 0.7, base), fill=col)
    if bags:
        for side in (-1, 1):
            bx = cx + side * sw * 1.45
            d.line((bx, base - h * 0.36, bx, base - h * 0.30), fill=bag_col, width=5)
            d.rectangle((bx - h * 0.055, base - h * 0.30, bx + h * 0.055, base - h * 0.13), fill=bag_col)


# =============================================================================
# BACKGROUNDS (built lazily, cached)
# =============================================================================
_BG = {}


def _build_bg(name):
    if name == "s1":
        img = make_bg(W, H, (2, 4, 5), (1, 16, 13),
                      glows=[(90, 900, 520, EMERALD, 0.45), (990, 900, 520, EMERALD, 0.45),
                             (540, 150, 800, GOLD, 0.22)])
        d = ImageDraw.Draw(img)
        d.rectangle((120, 260, 960, 1560), outline=(150, 120, 40), width=6)
        d.rectangle((140, 280, 940, 1540), outline=(60, 50, 20), width=2)
        d.line((120, 1560, 960, 1560), fill=GOLD, width=3)
        d.polygon([(300, 1560), (780, 1560), (720, 1400), (360, 1400)], fill=(10, 10, 12))
        return img
    if name == "s2L":
        return make_bg(540, H, (6, 5, 2), (26, 20, 5),
                       glows=[(270, 900, 560, GOLD, 0.6), (270, 300, 500, GOLD, 0.25)])
    if name == "s2R":
        return make_bg(540, H, (2, 6, 5), (2, 24, 17),
                       glows=[(270, 950, 560, EMERALD, 0.55)])
    if name == "s3":
        return make_bg(W, H, (3, 3, 4), (10, 10, 6),
                       glows=[(540, 800, 800, GOLD, 0.18), (540, 1500, 600, EMERALD, 0.2)])
    if name == "s4":
        return make_bg(W, H, (2, 3, 4), (4, 12, 10), glows=[(540, 1100, 900, EMERALD, 0.22)])
    if name == "s5":
        return make_bg(W, H, (2, 2, 3), (14, 6, 2), glows=[(540, 1500, 900, (255, 120, 30), 0.30)])
    if name == "s6a":
        return make_bg(W, H, (3, 3, 4), (3, 12, 10), glows=[(540, 820, 800, GOLD, 0.30)])
    if name == "s6b":
        return make_bg(W, H, (2, 3, 3), (2, 10, 8),
                       glows=[(540, 1000, 900, EMERALD, 0.25), (540, 300, 600, GOLD, 0.2)])
    if name == "s7":
        return make_bg(W, H, (2, 3, 3), (3, 10, 8),
                       glows=[(540, 1400, 700, GOLD, 0.35)],
                       beams=[(540, 540, 60, 380, EMERALD, 0.5)])
    raise KeyError(name)


def bg(name):
    if name not in _BG:
        _BG[name] = _build_bg(name)
    return _BG[name].copy()


# =============================================================================
# SCENES  -  fn(p, t, dur) -> PIL image (W x H); p = 0..1 progress, t = local seconds
# =============================================================================
def s1_hook(p, t, dur):
    arr = to_arr(bg("s1"))
    flick = 0.88 + 0.12 * math.sin(t * 9) + 0.05 * math.sin(t * 23)
    add_glow(arr, 540, 930, 560, GOLD, 0.55 * flick)
    mx = lerp(1320, 800, ease_out(p / 0.65))
    add_glow(arr, mx, 1150, 380, EMERALD, 0.35)
    blit_gold(arr, bag_sprite(440), 540, 1040, lerp(-0.3, 1.5, ease_in_out(p * 1.15)))
    img = to_img(arr)
    d = ImageDraw.Draw(img)
    moving = p < 0.65
    bob = abs(math.sin(t * 7)) * 9 if moving else 0
    draw_person(d, mx, 1555 - bob, 760, (3, 3, 4), hunch=0.35)
    return img


def s2_split(p, t, dur):
    L, R = bg("s2L"), bg("s2R")
    dl, dr = ImageDraw.Draw(L), ImageDraw.Draw(R)
    sway = math.sin(t * 3) * 6
    draw_person(dl, 270 + sway, 1500, 940, (3, 3, 3), hunch=0.0)
    draw_person(dr, 270, 1500, 820, (2, 3, 3), hunch=1.0, bags=True, bag_col=(150, 120, 35))
    dl.text((270, 330), "QUALITY", font=font(84), fill=GOLD_HI, anchor="mm")
    flick = 1.0 if (int(t * 14) % 5) else 0.45
    dr.text((270, 330), "PROOF", font=font(84), fill=lerp_col((0, 0, 0), EMERALD, flick), anchor="mm")
    e = ease_out(t / 0.4)
    canvas = Image.new("RGB", (W, H), (2, 4, 4))
    canvas.paste(L, (0, int(-H * (1 - e))))
    canvas.paste(R, (540, int(H * (1 - e))))
    ImageDraw.Draw(canvas).line((540, 0, 540, H), fill=GOLD_HI, width=4)
    return canvas


def s3_scale(p, t, dur):
    img = bg("s3")
    d = ImageDraw.Draw(img)
    px, py, Lb, hang = 540, 760, 380, 270
    d.rectangle((px - 16, py, px + 16, 1560), fill=(52, 42, 14))
    d.polygon([(px - 260, 1600), (px + 260, 1600), (px + 170, 1535), (px - 170, 1535)], fill=(70, 56, 18))
    e = back_out(p / 0.5)
    ang = math.radians(-3 + 19 * e) + math.sin(t * 2.2) * 0.006
    ca, sa = math.cos(ang), math.sin(ang)
    lx, ly = px - Lb * ca, py - Lb * sa
    rx, ry = px + Lb * ca, py + Lb * sa
    d.line((lx, ly, rx, ry), fill=GOLD, width=16)
    d.ellipse((px - 30, py - 30, px + 30, py + 30), fill=GOLD_HI)
    for ex, ey in ((lx, ly), (rx, ry)):
        d.line((ex, ey, ex - 125, ey + hang), fill=(150, 120, 40), width=4)
        d.line((ex, ey, ex + 125, ey + hang), fill=(150, 120, 40), width=4)
        d.ellipse((ex - 150, ey + hang - 16, ex + 150, ey + hang + 22), fill=(90, 72, 22), outline=GOLD, width=4)
    by = ly + hang - 14
    for ox, sz in ((-80, 34), (-25, 28), (35, 38), (85, 26), (0, 22)):
        d.polygon([(lx + ox, by - sz * 1.6), (lx + ox + sz, by - sz * 0.6),
                   (lx + ox + sz * 0.5, by), (lx + ox - sz, by - sz * 0.4)], fill=(120, 96, 30))
    arr = to_arr(img)
    add_glow(arr, rx, ry + hang - 150, 330, GOLD, 0.45)
    blit_gold(arr, bag_sprite(300), rx, ry + hang - 165, lerp(-0.2, 1.4, p))
    img = to_img(arr)
    d = ImageDraw.Draw(img)
    price = int(lerp(120, 4000, ease_out(p / 0.7)))
    d.text((540, 330), f"${price:,}", font=font(130), fill=GOLD_HI, anchor="mm")
    d.text((540, 440), "VS.  MATERIALS  $120", font=font(46), fill=(170, 150, 90), anchor="mm")
    return img


def _curve_y(u, s):
    dv = 1.0 / (1.0 + 4.0 * u)
    return 980 - s * (dv - 0.6) * 1000


def s4_veblen(p, t, dur):
    img = bg("s4")
    d = ImageDraw.Draw(img)
    L, R, T, B = 150, 930, 560, 1400
    for i in range(1, 5):
        yy = B - (B - T) * i / 4
        d.line((L, yy, R, yy), fill=(22, 36, 32), width=2)
    d.line((L, B, R, B), fill=(120, 96, 30), width=5)
    d.line((L, T - 40, L, B), fill=(120, 96, 30), width=5)
    d.text((L, B + 50), "PRICE  >", font=font(46), fill=(150, 150, 140), anchor="lm")
    d.text((L, T - 80), "DEMAND", font=font(46), fill=(150, 150, 140), anchor="lm")
    fl = ease_in_out((p - 0.40) / 0.22)
    s = 1 - 2 * fl
    frac = ease_out(p / 0.38) if p < 0.4 else 1.0
    col = lerp_col(RED, GOLD, fl)
    n = 70
    pts = [(L + 30 + (R - L - 60) * (i / n), _curve_y(i / n, s)) for i in range(int(n * frac) + 1)]
    if len(pts) > 1:
        d.line(pts, fill=tuple(int(c) for c in col), width=14, joint="curve")
    arr = to_arr(img)
    for i in range(0, len(pts), 6):
        add_glow(arr, pts[i][0], pts[i][1], 60, col, 0.35)
    if p > 0.62:
        u2 = ease_out((p - 0.62) / 0.38)
        for k in range(8):
            uu = max(0.0, u2 - k * 0.025)
            x = L + 30 + (R - L - 60) * uu
            add_glow(arr, x, _curve_y(uu, -1), 70 - k * 6, GOLD_HI, 0.8 - k * 0.09)
    if 0.40 < p < 0.46:
        arr += 40
    img = to_img(arr)
    if p > 0.62:
        d = ImageDraw.Draw(img)
        k = clamp((p - 0.62) / 0.12)
        d.text((540, 400), "VEBLEN GOOD", font=font(124), fill=lerp_col((0, 0, 0), GOLD_HI, k), anchor="mm")
    return img


_FIRE = None


def _fire():
    global _FIRE
    if _FIRE is None:
        rng = np.random.default_rng(7)
        n = 150
        _FIRE = dict(n=n, xo=rng.normal(0, 140, n), ph=rng.random(n), sp=rng.uniform(.55, 1.1, n),
                     sz=rng.uniform(36, 95, n), em=rng.random(40), emx=rng.normal(0, 200, 40))
    return _FIRE


def s5_burn(p, t, dur):
    img = bg("s5")
    d = ImageDraw.Draw(img)
    boxes = [(240, 1420, 0.70), (540, 1420, 0.74), (840, 1420, 0.70),
             (390, 1220, 0.55), (690, 1220, 0.55), (540, 1020, 0.35)]
    for i, (cx, cy, th) in enumerate(boxes):
        hs = 1 - clamp((p - th) / 0.35)
        if hs <= 0.03:
            continue
        w, h = 280, 200
        jx = 3 * math.sin(t * 60 + i)
        bottom = cy + h / 2
        char = clamp((p - th + 0.2) / 0.4)
        fill = tuple(int(c) for c in lerp_col((26, 24, 28), (8, 6, 6), char))
        d.rectangle((cx - w / 2 + jx, bottom - h * hs, cx + w / 2 + jx, bottom), fill=fill, outline=(120, 96, 30), width=4)
        d.rectangle((cx - 14 + jx, bottom - h * hs, cx + 14 + jx, bottom), fill=(150, 120, 35))
    arr = to_arr(img)
    f = 0.25 + 0.75 * ease_out(p * 1.6)
    flick = 0.85 + 0.15 * math.sin(t * 31)
    add_glow(arr, 540, 1300, 650, (255, 140, 40), 0.6 * f * flick)
    F = _fire()
    for i in range(F["n"]):
        life = (t * F["sp"][i] * 0.9 + F["ph"][i]) % 1.0
        x = 540 + F["xo"][i] * (0.55 + life * 0.9) + 45 * math.sin(life * 8 + F["ph"][i] * 40)
        y = 1380 - life * 900 * F["sp"][i]
        r = F["sz"][i] * (1 - 0.6 * life)
        inten = (1 - life) ** 1.5 * f
        if i % 4 == 0:
            add_glow(arr, x, y - 120 * life, r * 1.8, (20, 120, 90), 0.10 * f)
        else:
            add_glow(arr, x, y, r, lerp_col((255, 200, 70), (255, 90, 20), life), 0.55 * inten)
    for i in range(40):
        life = (t * 0.7 + F["em"][i]) % 1.0
        add_glow(arr, 540 + F["emx"][i] + 60 * math.sin(life * 12 + i), 1350 - life * 1300, 10, GOLD_HI, 1.0 * (1 - life) * f)
    return to_img(arr)


def _draw_eye(d, cx, cy, hw, hh, look, blink):
    hh = hh * blink
    us = np.linspace(-1, 1, 32)
    up = [(cx + hw * u, cy - hh * (1 - u * u)) for u in us]
    lo = [(cx + hw * u, cy + hh * 0.85 * (1 - u * u)) for u in us[::-1]]
    d.polygon(up + lo, fill=(232, 228, 214))
    ir = hh * 0.78
    ix = cx + look * hw * 0.35
    d.ellipse((ix - ir, cy - ir, ix + ir, cy + ir), fill=(14, 120, 88))
    d.ellipse((ix - ir * .45, cy - ir * .45, ix + ir * .45, cy + ir * .45), fill=(2, 2, 2))
    d.ellipse((ix - ir * .3, cy - ir * .7, ix - ir * .05, cy - ir * .45), fill=(255, 255, 255))
    d.line(up, fill=(30, 24, 10), width=10)
    d.line(lo + [lo[0]], fill=(30, 24, 10), width=8)


_COINS = None


def s6_logo(p, t, dur):
    global _COINS
    SPLIT = 0.58
    if p < SPLIT:
        img = bg("s6a")
        d = ImageDraw.Draw(img)
        for dx in (-120, 120):
            d.ellipse((540 + dx - 290, 760 - 290, 540 + dx + 290, 760 + 290), outline=GOLD, width=46)
        d.ellipse((540 - 90, 760 - 90, 540 + 90, 760 + 90), outline=(120, 96, 30), width=14)
        bt = t % 1.9
        blink = 1 - 0.92 * max(0.0, 1 - abs(bt - 1.2) / 0.09)
        _draw_eye(d, 540, 1160, 230, 90, math.sin(t * 2.3), blink)
        arr = to_arr(img)
        a = t * 2.0
        add_glow(arr, 540 + 410 * math.cos(a), 760 + 290 * math.sin(a), 150, GOLD_HI, 0.7)
        add_glow(arr, 540, 1160, 380, EMERALD, 0.25)
        return to_img(arr)
    tb = (p - SPLIT) * dur
    img = bg("s6b")
    d = ImageDraw.Draw(img)
    if _COINS is None:
        rng = np.random.default_rng(11)
        m = 70
        _COINS = dict(m=m, x=rng.uniform(40, 1040, m), ph=rng.random(m), sp=rng.uniform(500, 900, m),
                      r=rng.uniform(24, 44, m), spin=rng.uniform(5, 11, m))
    C = _COINS
    for i in range(C["m"]):
        y = ((tb * C["sp"][i] + C["ph"][i] * (H + 300)) % (H + 300)) - 150
        x = C["x"][i] + 30 * math.sin(tb * 2 + C["ph"][i] * 10)
        r = C["r"][i]
        w = max(3.0, r * abs(math.cos(tb * C["spin"][i] + C["ph"][i] * 6)))
        d.ellipse((x - w, y - r, x + w, y + r), fill=GOLD, outline=(140, 110, 25), width=4)
        if w > r * 0.5:
            d.ellipse((x - w * .6, y - r * .6, x + w * .6, y + r * .6), fill=(190, 155, 40))
    cy = lerp(1700, 900, ease_out(tb / 0.5))
    a = math.radians(-4 + 3 * math.sin(tb * 2))
    ca, sa = math.cos(a), math.sin(a)
    pts = [(540 + x * ca - y * sa, cy + x * sa + y * ca) for x, y in ((-380, -235), (380, -235), (380, 235), (-380, 235))]
    d.polygon(pts, fill=(10, 10, 12), outline=GOLD)
    d.line(pts + [pts[0]], fill=GOLD, width=6)
    d.rounded_rectangle((540 - 330, cy - 160, 540 - 230, cy - 90), radius=12, fill=GOLD)
    d.text((540, cy + 40), "RENT", font=font(170), fill=GOLD_HI, anchor="mm")
    arr = to_arr(img)
    arr += GOLD_HI[0] * 0 + np.array(GOLD, np.float32) * 0.5 * clamp(1 - tb * 9)
    return to_img(arr)


def s7_king(p, t, dur):
    te = min(t, dur * 0.9)
    img = bg("s7")
    d = ImageDraw.Draw(img)
    for r, (y, sp) in enumerate(((330, 70), (470, -90), (610, 60))):
        x0 = (te * sp + r * 90) % 280 - 280
        for k in range(0, 6):
            x = x0 + k * 280
            d.rounded_rectangle((x, y - 40, x + 220, y + 40), radius=14, outline=(110, 88, 26), width=3)
            d.ellipse((x + 14, y - 8, x + 30, y + 8), outline=(110, 88, 26), width=3)
            d.text((x + 125, y), f"${(k + r * 3) * 1900 + 4900:,}", font=font(34), fill=(120, 98, 30), anchor="mm")
    arr = to_arr(img)
    add_glow(arr, 540, 900, 650, GOLD, 0.30)
    blit_gold(arr, king_sprite(1000), 540, 1060, lerp(-0.2, 1.3, (te * 0.45) % 1.0))
    return to_img(arr)


def cam1(p, t, dur):
    return 1.0 + 0.28 * ease_in_out(p) + 0.10 * math.exp(-t * 9), 540 + 4 * math.sin(t * 17), lerp(980, 1060, p) + 3 * math.sin(t * 23), 0


def cam2(p, t, dur):
    return lerp(1.28, 1.14, ease_in_out(p)), lerp(430, 650, ease_in_out((p - 0.35) / 0.4)), 960, 0


def cam3(p, t, dur):
    imp = math.exp(-max(0.0, p - 0.5) * 14) * math.sin(p * 260)
    return lerp(1.0, 1.16, ease_in_out(p)), 540 + 16 * imp, lerp(900, 1000, p) + 22 * imp, 0


def cam4(p, t, dur):
    return lerp(1.06, 1.2, p), 540 + 20 * math.sin(p * 3), lerp(1000, 900, p), 1.4 * math.sin(p * 2.2)


def cam5(p, t, dur):
    return lerp(1.04, 1.18, p), 540 + 5 * math.sin(t * 31), 1000 + 6 * math.sin(t * 27 + 1), 0


def cam6(p, t, dur):
    if p < 0.58:
        u = ease_in_out(p / 0.58)
        return lerp(1.0, 1.38, u), 540, lerp(960, 1150, u), 0
    return lerp(1.35, 1.05, ease_out((p - 0.58) / 0.42)), 540, 960, 0


def cam7(p, t, dur):
    return lerp(1.0, 1.22, ease_in_out(p)), 540, lerp(960, 820, p), 0


SCENES = [(s1_hook, cam1), (s2_split, cam2), (s3_scale, cam3), (s4_veblen, cam4),
          (s5_burn, cam5), (s6_logo, cam6), (s7_king, cam7)]


# =============================================================================
# CAMERA + POST FX
# =============================================================================
def apply_camera(img, zoom, cx, cy, rot=0.0):
    zoom = max(zoom, 1.0)
    if abs(rot) > 1e-3:
        img = img.rotate(rot, resample=Image.BILINEAR)
    cw, ch = W / zoom, H / zoom
    l = clamp(cx - cw / 2, 0, W - cw)
    tp = clamp(cy - ch / 2, 0, H - ch)
    return img.resize((W, H), Image.BILINEAR, box=(l, tp, l + cw, tp + ch))


def blur_x(arr, length):
    if length < 2:
        return arr
    out = np.zeros_like(arr)
    K = 6
    for k in range(K):
        out += np.roll(arr, int(length * (k / (K - 1) - 0.5)), axis=1)
    return out / K


_VIG = None
_GRAIN = None


def vignette():
    global _VIG
    if _VIG is None:
        y, x = np.mgrid[0:H, 0:W].astype(np.float32)
        nx, ny = (x - W / 2) / (W / 2), (y - H / 2) / (H / 2)
        r = np.sqrt(nx * nx * 0.8 + ny * ny * 0.55)
        _VIG = (1 - 0.78 * np.clip(r - 0.35, 0, 1) ** 1.6)[..., None].astype(np.float32)
    return _VIG


def grain(idx):
    global _GRAIN
    if _GRAIN is None:
        rng = np.random.default_rng(3)
        _GRAIN = (rng.normal(0, 1, (10, H // 2, W // 2)) * 26).astype(np.int8)
    tile = _GRAIN[(idx * 7) % 10]
    return np.repeat(np.repeat(tile, 2, 0), 2, 1)[..., None].astype(np.float32)


def blend_rgba(arr, layer: Image.Image, cx, cy, opacity=1.0):
    w, h = layer.size
    x0, y0 = int(cx - w / 2), int(cy - h / 2)
    ax0, ay0 = max(x0, 0), max(y0, 0)
    ax1, ay1 = min(x0 + w, arr.shape[1]), min(y0 + h, arr.shape[0])
    if ax0 >= ax1 or ay0 >= ay1:
        return
    lay = np.asarray(layer, np.float32)[ay0 - y0:ay1 - y0, ax0 - x0:ax1 - x0]
    a = (lay[..., 3:4] / 255.0) * opacity
    reg = arr[ay0:ay1, ax0:ax1]
    reg[:] = reg * (1 - a) + lay[..., :3] * a


# =============================================================================
# CAPTIONS
# =============================================================================
def chunk_sentence(n):
    k = math.ceil(n / 3)
    base, extra = divmod(n, k)
    return [base + 1 if i < extra else base for i in range(k)]


def build_groups(tokens, times):
    """-> list of dict(words=[(text,is_key)], start, end)"""
    sentences, cur = [], []
    for i, tok in enumerate(tokens):
        cur.append(i)
        if tok.endswith((".", "?", "!", "...", "\u2026")):
            sentences.append(cur)
            cur = []
    if cur:
        sentences.append(cur)
    groups = []
    for sent in sentences:
        pos = 0
        for size in chunk_sentence(len(sent)):
            idxs = sent[pos:pos + size]
            pos += size
            groups.append(dict(
                words=[(tokens[i].upper(), norm_tok(tokens[i]) in KEY_WORDS) for i in idxs],
                start=times[idxs[0]][0], end=times[idxs[-1]][1]))
    for i, g in enumerate(groups):
        nxt = groups[i + 1]["start"] if i + 1 < len(groups) else g["end"] + 0.4
        g["end"] = max(g["end"], min(nxt, g["end"] + 0.35))
    return groups


def render_caption(words):
    size = 124
    while True:
        f = font(size)
        space = size * 0.28
        widths = [f.getlength(w) for w, _ in words]
        total = sum(widths) + space * (len(words) - 1)
        if total <= 900 or size <= 60:
            break
        size -= 6
    pad = 60
    cw, ch = int(total + pad * 2), int(size * 1.5 + pad)
    text = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    glowl = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    dt, dg = ImageDraw.Draw(text), ImageDraw.Draw(glowl)
    x = pad
    for (w, key), wd in zip(words, widths):
        fill = GOLD + (255,) if key else (255, 255, 255, 255)
        dt.text((x, ch / 2), w, font=f, fill=fill, anchor="lm", stroke_width=11, stroke_fill=(0, 0, 0, 255))
        if key:
            dg.text((x, ch / 2), w, font=f, fill=GOLD + (255,), anchor="lm", stroke_width=6)
        x += wd + space
    glow = glowl.filter(ImageFilter.GaussianBlur(18))
    ga = np.asarray(glow).copy()
    ga[..., 3] = np.clip(ga[..., 3].astype(np.int32) * 1.2, 0, 255).astype(np.uint8)
    return Image.alpha_composite(Image.fromarray(ga), text)


def pop_scale(dt):
    if dt < 0.10:
        return 0.70 + 0.45 * (dt / 0.10)
    if dt < 0.20:
        return 1.15 - 0.15 * ((dt - 0.10) / 0.10)
    return 1.0 + 0.02 * min(dt - 0.2, 1.0)


_CAP_CACHE = {}
_WM = None


def watermark():
    global _WM
    if _WM is None:
        text = "SILENT CAPITAL"
        f = font(36)
        lay = Image.new("RGBA", (520, 70), (0, 0, 0, 0))
        d = ImageDraw.Draw(lay)
        x = 20
        for ch in text:
            d.text((x, 35), ch, font=f, fill=GOLD + (255,), anchor="lm")
            x += f.getlength(ch) + 7
        _WM = lay.crop((0, 0, int(x + 20), 70))
    return _WM


# =============================================================================
# TIMING (faster-whisper + alignment)
# =============================================================================
def transcribe_words(vo_path: Path, cache: Path, force=False, model_name="small.en"):
    stamp = f"{vo_path.stat().st_size}-{int(vo_path.stat().st_mtime)}"
    if cache.exists() and not force:
        try:
            data = json.loads(cache.read_text(encoding="utf-8"))
            if data.get("stamp") == stamp:
                print("[whisper] using cached word timings")
                return data["words"]
        except Exception:
            pass
    try:
        from faster_whisper import WhisperModel
        print("[whisper] transcribing for word timings...")
        model = WhisperModel(model_name, device="cpu", compute_type="int8")
        segs, _ = model.transcribe(str(vo_path), language="en", word_timestamps=True, beam_size=5)
        words = [dict(w=w.word.strip(), s=float(w.start), e=float(w.end)) for s in segs for w in s.words]
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(dict(stamp=stamp, words=words), indent=1), encoding="utf-8")
        return words
    except Exception as exc:  # noqa
        print(f"[whisper] unavailable ({exc!r}); using even word timing instead")
        return None


def align_times(tokens, words, vo_dur):
    n = len(tokens)
    times = [None] * n
    if words:
        a = [norm_tok(t) for t in tokens]
        b = [norm_tok(w["w"]) for w in words]
        sm = SequenceMatcher(a=a, b=b, autojunk=False)
        for i, j, size in sm.get_matching_blocks():
            for k in range(size):
                times[i + k] = (words[j + k]["s"], words[j + k]["e"])
    if not any(times):
        weights = []
        for tok in tokens:
            w = len(norm_tok(tok)) + 2.0
            if tok.endswith((".", "?", "!")):
                w += 3
            elif tok.endswith("..."):
                w += 2
            weights.append(w)
        tot, acc, out = sum(weights), 0.0, []
        for w in weights:
            out.append((acc / tot * vo_dur, (acc + w * 0.85) / tot * vo_dur))
            acc += w
        return out
    i = 0
    while i < n:
        if times[i] is None:
            j = i
            while j < n and times[j] is None:
                j += 1
            lo = times[i - 1][1] if i > 0 else 0.0
            hi = times[j][0] if j < n else vo_dur
            cnt = j - i
            for k in range(cnt):
                s = lo + (hi - lo) * k / cnt
                times[i + k] = (s, lo + (hi - lo) * (k + 0.85) / cnt)
            i = j
        else:
            i += 1
    return times


def find_phrase(norm_tokens, phrase):
    ph = [norm_tok(x) for x in phrase.split()]
    for i in range(len(norm_tokens) - len(ph) + 1):
        if norm_tokens[i:i + len(ph)] == ph:
            return i
    return None


# =============================================================================
# AUDIO
# =============================================================================
def load_audio(path: Path):
    clip = AudioFileClip(str(path))
    a = np.asarray(clip.to_soundarray(fps=SR), dtype=np.float32)
    try:
        clip.close()
    except Exception:
        pass
    if a.ndim == 1:
        a = np.stack([a, a], 1)
    elif a.shape[1] == 1:
        a = np.repeat(a, 2, 1)
    return a[:, :2]


def sfx_whoosh(dur=0.45, seed=0):
    n = int(SR * dur)
    x = np.random.default_rng(seed).standard_normal(n).astype(np.float32)
    out = np.empty(n, np.float32)
    y = 0.0
    for i in range(n):
        al = 0.02 + 0.5 * (i / n) ** 2
        y += al * (x[i] - y)
        out[i] = y
    env = np.sin(np.pi * np.linspace(0, 1, n)) ** 2
    out = out * env
    return out / (np.max(np.abs(out)) + 1e-6) * 0.5


def sfx_bass(dur=0.9):
    n = int(SR * dur)
    t = np.arange(n) / SR
    f = 38 + 90 * np.exp(-t * 18)
    sig = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 5)
    sig[:200] += np.linspace(0.6, 0, 200)
    return (sig * 0.9).astype(np.float32)


def put(mix, mono, at_s, gain):
    i = int(at_s * SR)
    if i < 0 or i >= len(mix):
        return
    seg = mono[:len(mix) - i] * gain
    mix[i:i + len(seg), 0] += seg
    mix[i:i + len(seg), 1] += seg


def build_mix(vo, ambient, total, boundaries, out_wav: Path, sfx=True):
    n = int(total * SR)
    mix = np.zeros((n, 2), np.float32)
    pk = float(np.max(np.abs(vo))) + 1e-6
    vo = vo * (0.9 / pk)
    i0 = int(LEAD * SR)
    seg = vo[:max(0, n - i0)]
    mix[i0:i0 + len(seg)] += seg
    if ambient is not None and len(ambient):
        reps = int(math.ceil(n / len(ambient)))
        amb = np.tile(ambient, (reps, 1))[:n]
        mono = np.zeros(n, np.float32)
        mono[i0:i0 + len(seg)] = np.abs(seg).mean(1)
        win = int(0.05 * SR)
        env = np.sqrt(np.convolve(mono ** 2, np.ones(win) / win, "same"))
        env = np.convolve(env, np.ones(int(0.15 * SR)) / int(0.15 * SR), "same")
        env = np.clip(env / (np.percentile(env, 95) + 1e-6), 0, 1)
        gain = (1 - 0.7 * env)[:, None]
        fade = np.ones(n, np.float32)
        fi, fo = int(0.3 * SR), int(0.3 * SR)
        fade[:fi] = np.linspace(0, 1, fi)
        fade[-fo:] = np.linspace(1, 0, fo)
        mix += amb * 0.45 * gain * fade[:, None]
    if sfx:
        put(mix, sfx_bass(), 0.0, 0.55)
        for k, tb in enumerate(boundaries[1:]):
            put(mix, sfx_whoosh(0.45, k), max(0.0, tb - 0.30), 0.35)
    mix = np.tanh(mix * 1.1) / np.tanh(1.1)
    mix *= 0.95 / (np.max(np.abs(mix)) + 1e-6)
    pcm = (np.clip(mix, -1, 1) * 32767).astype("<i2")
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())


# =============================================================================
# FRAME COMPOSITOR
# =============================================================================
class Renderer:
    def __init__(self, starts, total, groups, scenes=None, on_frame=None):
        self.scenes = scenes
        self.on_frame = on_frame
        self.starts = starts
        self.ends = starts[1:] + [total]
        self.total = total
        self.groups = groups

    def scene_at(self, t):
        for i in range(len(self.starts) - 1, -1, -1):
            if t >= self.starts[i]:
                return i
        return 0

    def __call__(self, t):
        i = self.scene_at(t)
        fn, cam = (self.scenes or SCENES)[i]
        if self.on_frame:
            self.on_frame(t)
        dur = max(self.ends[i] - self.starts[i], 0.1)
        tl = t - self.starts[i]
        p = clamp(tl / dur)

        # transition strength around the nearest boundary
        strength, after, kind, sign = 0.0, False, None, 1
        for b in range(1, len(self.starts)):
            s = max(0.0, 1 - abs(t - self.starts[b]) / TRANS)
            if s > strength:
                strength, after = s, t >= self.starts[b]
                kind, sign = TRANSITIONS[(b - 1) % len(TRANSITIONS)], 1 if b % 2 else -1

        z, cx, cy, rot = cam(p, tl, dur)
        if after and strength > 0:
            z *= 1 + 0.07 * strength
        frame = apply_camera(fn(p, tl, dur), z, cx, cy, rot)
        arr = np.asarray(frame, np.float32).copy()

        if strength > 0 and kind:
            if kind == "whip":
                arr = blur_x(arr, int(220 * strength) * sign)
                arr += 22 * strength
            elif kind == "flash":
                arr += np.array(GOLD, np.float32) * 0.55 * strength
            elif kind == "glitch":
                sh = int(28 * strength)
                arr[..., 0] = np.roll(arr[..., 0], sh, axis=1)
                arr[..., 2] = np.roll(arr[..., 2], -sh, axis=1)
                rng = np.random.default_rng(int(t * FPS))
                for _ in range(4):
                    y0 = int(rng.integers(0, H - 140))
                    hh = int(rng.integers(30, 140))
                    arr[y0:y0 + hh] = np.roll(arr[y0:y0 + hh], int(rng.integers(-70, 70) * strength), axis=1)

        fidx = int(round(t * FPS))
        arr = arr * vignette() * (0.97 + 0.03 * math.sin(t * 40)) + grain(fidx) * 0.55

        # captions
        for gi, g in enumerate(self.groups):
            if g["start"] <= t < g["end"]:
                if gi not in _CAP_CACHE:
                    _CAP_CACHE[gi] = render_caption(g["words"])
                base = _CAP_CACHE[gi]
                dt = t - g["start"]
                sc = pop_scale(dt)
                lay = base.resize((max(2, int(base.width * sc)), max(2, int(base.height * sc))), Image.BILINEAR)
                blend_rgba(arr, lay, W / 2, 1290, opacity=min(1.0, dt / 0.05 + 0.15))
                break
        wm = watermark()
        blend_rgba(arr, wm, W / 2, 150, opacity=0.4)
        return np.clip(arr, 0, 255).astype(np.uint8)


# =============================================================================
# MAIN
# =============================================================================
def build_timeline(vo_dur, words):
    tokens = SCRIPT.split()
    times = align_times(tokens, words, vo_dur)
    times = [(s + LEAD, e + LEAD) for s, e in times]
    norm = [norm_tok(t) for t in tokens]
    total = LEAD + vo_dur + TAIL
    starts = []
    for k, ph in enumerate(SCENE_PHRASES):
        if ph is None:
            starts.append(0.0)
            continue
        idx = find_phrase(norm, ph)
        starts.append(times[idx][0] - 0.05 if idx is not None else FALLBACK_FRACS[k] * total)
    for k in range(1, len(starts)):
        starts[k] = max(starts[k], starts[k - 1] + 0.8)
    return starts, total, build_groups(tokens, times)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=str(BASE_DIR))
    ap.add_argument("--vo", default=None)
    ap.add_argument("--ambient", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--dry", action="store_true", help="no audio needed (fake 29s timeline)")
    ap.add_argument("--still", type=float, default=None, help="save one frame at this second")
    ap.add_argument("--png", default="still.png")
    ap.add_argument("--limit", type=float, default=None, help="only render the first N seconds")
    ap.add_argument("--retranscribe", action="store_true")
    ap.add_argument("--no-sfx", action="store_true")
    args = ap.parse_args()

    base = Path(args.base)
    vo_path = Path(args.vo) if args.vo else base / VO_NAME
    amb_path = Path(args.ambient) if args.ambient else base / AMBIENT_NAME
    out_path = Path(args.out) if args.out else base / "Output" / OUT_NAME
    out_path.parent.mkdir(parents=True, exist_ok=True)

    vo = None
    if vo_path.exists() and not args.dry:
        vo = load_audio(vo_path)
        vo_dur = len(vo) / SR
        words = transcribe_words(vo_path, out_path.parent / "Day01_Short1_words.json", args.retranscribe)
    elif args.dry:
        vo_dur, words = 29.0, None
    else:
        sys.exit(f"Voiceover not found: {vo_path}\nGenerate it in ElevenLabs from SCRIPT and save it there (or pass --vo).")

    starts, total, groups = build_timeline(vo_dur, words)
    print(f"[timeline] total {total:.2f}s | scene starts: " + ", ".join(f"{s:.2f}" for s in starts))
    r = Renderer(starts, total, groups)

    if args.still is not None:
        Image.fromarray(r(args.still)).save(args.png)
        print("saved", args.png)
        return

    dur = min(total, args.limit) if args.limit else total
    clip = VideoClip(r, duration=dur)

    tmp_wav = None
    if vo is not None:
        ambient = load_audio(amb_path) if amb_path.exists() else None
        if ambient is None:
            print(f"[audio] ambient not found at {amb_path}; mixing voice + SFX only")
        tmp_wav = Path(tempfile.gettempdir()) / "silentcapital_mix.wav"
        build_mix(vo, ambient, total, starts, tmp_wav, sfx=not args.no_sfx)
        audio = AudioFileClip(str(tmp_wav))
        if args.limit:
            audio = audio.subclipped(0, dur) if hasattr(audio, "subclipped") else audio.subclip(0, dur)
        clip = clip.with_audio(audio) if hasattr(clip, "with_audio") else clip.set_audio(audio)

    clip.write_videofile(
        str(out_path), fps=FPS, codec="libx264", audio_codec="aac", audio_bitrate="192k",
        bitrate="12M", preset="medium", threads=os.cpu_count() or 4,
        ffmpeg_params=["-pix_fmt", "yuv420p", "-movflags", "+faststart"])
    print("DONE ->", out_path)


if __name__ == "__main__":
    main()
```

## File: requirements.txt
```
moviepy>=2.0
pillow
numpy
faster-whisper
```

## File: sheet.py
```python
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
```

## File: studio.py
```python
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
```

## File: veo_hook.py
```python
# -*- coding: utf-8 -*-
"""
VEO HOOK - plug Google AI Studio / Gemini API video generation into Silent Capital Studio.

clips.py calls generate_clip() for the scene slots listed in config.json -> veo.slots
(default: "hook" and "ending") when veo.enabled is true.

Contract
--------
generate_clip(prompt, dest, cfg, log) -> Path | None
    prompt : scene description from your 'Visual Prompts' + veo.style_suffix
    dest   : where to save the .mp4 (e.g. ...\\short1_clips\\01_veo_hook.mp4)
    return : dest on success, or None to let the Pexels fallback handle this scene

Setup (only if you want automatic generation)
---------------------------------------------
  pip install google-genai
  config.json -> "google_ai_studio_api_key": "<your key>"   (or env var SC_GOOGLE_API_KEY)
  config.json -> "veo": {"enabled": true, ...}

NOTE: Veo through the Gemini API is a PAID, billed-per-generation service and its model names
change often - check Google's current Veo docs/pricing and set veo.model in config.json.
This function follows Google's published google-genai example but is UNTESTED here.

No API / no budget? Skip all of this: generate clips in the AI Studio web UI, download the .mp4
and drop them into  Day01\\short1_veo\\  as  hook.mp4 / ending.mp4 / scene03.mp4 ...
"""
from __future__ import annotations

import os
import time
from pathlib import Path


def generate_clip(prompt: str, dest: Path, cfg: dict, log=print):
    key = (cfg.get("google_ai_studio_api_key") or os.environ.get("SC_GOOGLE_API_KEY") or "").strip()
    if not key:
        log("[veo] no google_ai_studio_api_key set - skipping API generation")
        return None
    try:
        from google import genai
        from google.genai import types
    except ImportError:
        log("[veo] run: pip install google-genai")
        return None

    model = cfg.get("veo", {}).get("model", "veo-3.0-fast-generate-001")
    client = genai.Client(api_key=key)
    log(f"[veo] generating ({model}) - this can take a few minutes ...")
    operation = client.models.generate_videos(
        model=model,
        prompt=prompt,
        config=types.GenerateVideosConfig(aspect_ratio="9:16"),
    )
    waited = 0
    while not operation.done:
        time.sleep(10)
        waited += 10
        if waited > 600:
            log("[veo] timed out after 10 minutes")
            return None
        operation = client.operations.get(operation)

    videos = getattr(operation.response, "generated_videos", None) if operation.response else None
    if not videos:
        log("[veo] no video returned (the prompt may have been blocked)")
        return None
    video = videos[0]
    client.files.download(file=video.video)
    dest.parent.mkdir(parents=True, exist_ok=True)
    video.video.save(str(dest))
    return dest

# ---------------------------------------------------------------------------
# Want a different provider (Runway, Luma, a local ComfyUI server ...)? Keep the same
# generate_clip(prompt, dest, cfg, log) signature, write the .mp4 to `dest`, return dest.
# ---------------------------------------------------------------------------
```
