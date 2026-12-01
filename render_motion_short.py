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
