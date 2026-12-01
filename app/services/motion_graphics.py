"""Lightweight presenter-free motion graphics for Solo Stack scene clips.

Graphics are generated locally with Pillow and MoviePy. No external API, model,
or downloaded asset is required.
"""
from __future__ import annotations

import os
import re
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from moviepy import ImageClip, CompositeVideoClip

_NAVY = (10, 19, 39, 232)
_CYAN = (30, 220, 230, 255)
_CORAL = (255, 116, 100, 255)
_WHITE = (245, 248, 255, 255)
_MUTED = (165, 182, 207, 255)


@lru_cache(maxsize=8)
def _font(size: int, bold: bool = True):
    candidates = (
        os.path.join(os.path.dirname(__file__), "..", "..", "resource", "fonts", "BeVietnamPro-Bold.ttf"),
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    )
    for candidate in candidates:
        try:
            return ImageFont.truetype(candidate, size)
        except (OSError, IOError):
            continue
    return ImageFont.load_default()


def clean_scene_title(source_path: str) -> str:
    """Turn a source filename/query into a compact, readable scene heading."""
    name = os.path.splitext(os.path.basename(source_path or ""))[0]
    name = re.sub(r"\b\d{2,}\b", "", name)
    name = re.sub(r"[_\-]+", " ", name)
    name = re.sub(r"\s+", " ", name).strip()
    if not name or name.lower() in {"video", "clip", "temp"}:
        return "VISUAL STORY"
    return name[:52].upper()


def render_scene_card(title: str, width: int, height: int) -> Image.Image:
    """Render a transparent, mobile-safe chapter card scaled to the output."""
    scale = max(0.65, min(width / 1080.0, 1.35))
    card_w = int(width * 0.78)
    card_h = int(116 * scale)
    margin = int(width * 0.055)
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    y = int(height * 0.075)
    x = margin
    draw.rounded_rectangle(
        (x, y, x + card_w, y + card_h),
        radius=int(22 * scale),
        fill=_NAVY,
        outline=(70, 110, 145, 170),
        width=max(1, int(2 * scale)),
    )
    draw.rounded_rectangle(
        (x, y + int(14 * scale), x + int(7 * scale), y + card_h - int(14 * scale)),
        radius=int(4 * scale),
        fill=_CYAN,
    )
    label_font = _font(max(14, int(18 * scale)))
    title_size = max(16, int(30 * scale))
    title_font = _font(title_size)
    draw.text((x + int(28 * scale), y + int(15 * scale)), "SOLO STACK  /  SCENE", font=label_font, fill=_CYAN)
    display_title = title[:32]
    motif = _scene_motif(title)
    motif_box = (x + card_w - int(108 * scale), y + int(25 * scale), x + card_w - int(18 * scale), y + card_h - int(22 * scale))
    available_width = card_w - int(160 * scale)
    while title_size > 16 and draw.textbbox((0, 0), display_title, font=title_font)[2] > available_width:
        title_size -= 1
        title_font = _font(title_size)
    draw.text((x + int(28 * scale), y + int(47 * scale)), display_title, font=title_font, fill=_WHITE)
    _draw_scene_motif(draw, motif, motif_box, scale)
    # A short cyan line motif gives the card a designed, rather than template,
    # finish while remaining unobtrusive over footage.
    line_y = y + card_h - int(14 * scale)
    draw.rounded_rectangle((x + int(28 * scale), line_y, x + int(108 * scale), line_y + int(3 * scale)), radius=2, fill=_CORAL)
    draw.rounded_rectangle((x + int(116 * scale), line_y, x + int(180 * scale), line_y + int(3 * scale)), radius=2, fill=_CYAN)
    return image


def add_scene_motion_graphics(clip, source_path: str, display_seconds: float = 2.6):
    """Add a restrained animated chapter card to a scene clip.

    The card slides down into place over the opening 0.35 seconds, then holds.
    It is intentionally limited to the opening seconds to avoid clutter.
    """
    if clip is None or not getattr(clip, "duration", 0):
        return clip
    width, height = clip.size
    scale = max(0.65, min(width / 1080.0, 1.35))
    title = clean_scene_title(source_path)
    overlay_duration = min(float(display_seconds), float(clip.duration))
    card = ImageClip(np.asarray(render_scene_card(title, width, height)), transparent=True)
    card = card.with_duration(overlay_duration)
    target_y = int(height * 0.075)
    start_y = -int(height * 0.16)
    def position(t):
        progress = max(0.0, min(1.0, t / 0.35))
        eased = 1.0 - (1.0 - progress) ** 3
        return (int(width * 0.055), int(start_y + (target_y - start_y) * eased))
    card = card.with_position(position)

    # A small gradient accent sweeps across the card edge after the entrance.
    stroke_width = max(48, int(width * 0.16))
    stroke_height = max(3, int(4 * scale))
    stroke_image = Image.new("RGBA", (stroke_width, stroke_height), (0, 0, 0, 0))
    stroke_pixels = stroke_image.load()
    for px in range(stroke_width):
        ratio = px / max(1, stroke_width - 1)
        stroke_pixels[px, 0] = (
            int(_CORAL[0] * (1 - ratio) + _CYAN[0] * ratio),
            int(_CORAL[1] * (1 - ratio) + _CYAN[1] * ratio),
            int(_CORAL[2] * (1 - ratio) + _CYAN[2] * ratio),
            255,
        )
        for py in range(1, stroke_height):
            stroke_pixels[px, py] = stroke_pixels[px, 0]
    accent = ImageClip(np.asarray(stroke_image), transparent=True).with_duration(min(1.15, overlay_duration))
    accent_y = target_y + int(116 * scale) - int(14 * scale)
    def accent_position(t):
        progress = max(0.0, min(1.0, (t - 0.35) / 0.65))
        eased = progress * progress * (3 - 2 * progress)
        x_start = int(width * 0.055) - stroke_width
        x_end = int(width * 0.055) + int(width * 0.78)
        x = int(x_start + (x_end - x_start) * eased)
        return (x, accent_y)
    accent = accent.with_position(accent_position)
    return CompositeVideoClip([clip, card, accent], size=clip.size).with_duration(clip.duration)
