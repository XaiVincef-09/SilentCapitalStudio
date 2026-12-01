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
