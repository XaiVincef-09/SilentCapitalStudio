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
