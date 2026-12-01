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
