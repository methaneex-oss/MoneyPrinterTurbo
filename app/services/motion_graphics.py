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


@lru_cache(maxsize=8)
def _font(size: int, bold: bool = True):
    candidates = (
        os.path.join(os.path.dirname(__file__), "..", "..", "resource", "fonts", "BeVietnamPro-Bold.ttf"),
        os.path.join(os.path.dirname(__file__), "..", "_assets", "resource", "fonts", "BeVietnamPro-Bold.ttf"),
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
    name = re.sub(r"[_\-]+", " ", name)
    name = re.sub(r"\b\d+\b", "", name)
    name = re.sub(r"\s+", " ", name).strip()
    generic_names = r"(?:video|clip|temp|tmp|material|download|pexels|pixabay|commons|stock)(?:\s+\d+)?"
    opaque_provider_id = re.fullmatch(
        r"(?:vid|video|img|image|asset|material|clip)\s+[a-z0-9_-]{12,}",
        name,
        flags=re.IGNORECASE,
    )
    if (
        not name
        or opaque_provider_id
        or re.fullmatch(generic_names, name.lower())
        or re.fullmatch(r"[a-f0-9]{12,}", name.lower())
        or len(name) < 3
    ):
        return "VISUAL STORY"
    return name[:52].upper()


def _scene_motif(title: str) -> str:
    normalized = title.lower()
    if any(word in normalized for word in ("compare", "versus", "vs", "alternative")):
        return "compare"
    if any(word in normalized for word in ("timeline", "history", "roadmap")):
        return "timeline"
    if any(word in normalized for word in ("step", "workflow", "process", "guide")):
        return "process"
    if any(word in normalized for word in ("check", "review", "quality", "verify")):
        return "checklist"
    if any(word in normalized for word in ("data", "chart", "stat", "metric")):
        return "bars"
    return "spark"


def _draw_scene_motif(draw, motif: str, box, scale: float, progress: float = 1.0):
    progress = max(0.0, min(1.0, float(progress)))
    left, top, right, bottom = box
    stroke = max(2, int(3 * scale))
    if motif == "process":
        centers = [left + int((right-left)*fraction) for fraction in (0.18, 0.5, 0.82)]
        cy = (top + bottom) // 2
        for a, b in zip(centers, centers[1:]):
            draw.line((a, cy, b, cy), fill=(100, 165, 195, 220), width=stroke)
        for i, cx in enumerate(centers):
            if progress >= (i + 1) / len(centers):
                radius = max(5, int(9*scale))
                draw.ellipse((cx-radius, cy-radius, cx+radius, cy+radius), fill=_CYAN if i != 1 else _CORAL)
    elif motif == "compare":
        mid = (left + right) // 2
        draw.rounded_rectangle((left, top+int(10*scale), mid-int(4*scale), bottom-int(10*scale)), radius=5, outline=_CYAN, width=stroke)
        draw.rounded_rectangle((mid+int(4*scale), top+int(10*scale), right, bottom-int(10*scale)), radius=5, outline=_CORAL, width=stroke)
        draw.line((mid, top+int(8*scale), mid, bottom-int(8*scale)), fill=(150,170,195,170), width=1)
        sweep_x = left + int((right-left) * progress)
        draw.line((left, bottom-int(10*scale), sweep_x, bottom-int(10*scale)), fill=_WHITE, width=stroke)
    elif motif == "timeline":
        cy = (top+bottom)//2
        draw.line((left+int(8*scale),cy,right-int(8*scale),cy),fill=_CYAN,width=stroke)
        for i, fraction in enumerate((0.15,0.5,0.85)):
            if progress >= (i + 1) / 3:
                cx = left + int((right - left) * fraction)
                r = max(5, int(8 * scale))
                draw.ellipse((cx-r,cy-r,cx+r,cy+r),fill=_CORAL if i==1 else _CYAN)
    elif motif == "checklist":
        for i in range(3):
            yy=top+int((bottom-top)*(0.22+i*0.28))
            xx=left+int(12*scale)
            draw.ellipse((xx,yy,xx+int(12*scale),yy+int(12*scale)),outline=_CYAN,width=stroke)
            if progress >= (i + 1) / 3:
                draw.line((xx+int(3*scale),yy+int(6*scale),xx+int(5*scale),yy+int(9*scale),xx+int(10*scale),yy+int(3*scale)),fill=_WHITE,width=stroke)
            draw.line((xx+int(24*scale),yy+int(6*scale),right-int(8*scale),yy+int(6*scale)),fill=(130,160,195,210),width=stroke)
    elif motif == "bars":
        base = bottom - int(8 * scale)
        bar_w = max(5, int(10 * scale))
        gap = max(3, int(6 * scale))
        heights=[int((bottom-top)*0.25),int((bottom-top)*0.48),int((bottom-top)*0.72),int((bottom-top)*0.4)]
        total = 4 * bar_w + 3 * gap
        start = left + (right - left - total) // 2
        for i,h in enumerate(heights):
            h = int(h * progress)
            if h > 0:
                draw.rounded_rectangle((start+i*(bar_w+gap),base-h,start+i*(bar_w+gap)+bar_w,base),radius=2,fill=_CORAL if i==2 else _CYAN)
    else:
        points=[]
        for i,fraction in enumerate((0.08,0.3,0.48,0.67,0.9)):
            xx=left+int((right-left)*fraction)
            yy=bottom-int((bottom-top)*(0.18+0.58*((i*3)%5)/4))
            points.append((xx,yy))
        visible = max(2, min(len(points), int(round(1 + progress * (len(points)-1)))))
        draw.line(points[:visible],fill=_CYAN,width=stroke)
        for i,(xx,yy) in enumerate(points[:visible]):
            r=max(3,int(4*scale))
            draw.ellipse((xx-r,yy-r,xx+r,yy+r),fill=_CORAL if i==3 else _CYAN)


def _title_reveal_stages(title: str, max_words: int = 4) -> list[str]:
    words = title.split()
    if not words:
        return ["VISUAL STORY"]
    words = words[:max_words]
    return [" ".join(words[:index]) for index in range(1, len(words) + 1)]


def render_scene_card(title: str, width: int, height: int, motif_title: str | None = None, motif_progress: float = 1.0) -> Image.Image:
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
    motif = _scene_motif(motif_title or title)
    motif_box = (x + card_w - int(108 * scale), y + int(25 * scale), x + card_w - int(18 * scale), y + card_h - int(22 * scale))
    available_width = card_w - int(160 * scale)
    while title_size > 16 and draw.textbbox((0, 0), display_title, font=title_font)[2] > available_width:
        title_size -= 1
        title_font = _font(title_size)
    draw.text((x + int(28 * scale), y + int(47 * scale)), display_title, font=title_font, fill=_WHITE)
    _draw_scene_motif(draw, motif, motif_box, scale, motif_progress)
    # A short cyan line motif gives the card a designed, rather than template,
    # finish while remaining unobtrusive over footage.
    line_y = y + card_h - int(14 * scale)
    draw.rounded_rectangle((x + int(28 * scale), line_y, x + int(108 * scale), line_y + int(3 * scale)), radius=2, fill=_CORAL)
    draw.rounded_rectangle((x + int(116 * scale), line_y, x + int(180 * scale), line_y + int(3 * scale)), radius=2, fill=_CYAN)
    return image


def _graphic_scene_title(title: str) -> bool:
    words = ("workflow", "process", "compare", "versus", "timeline", "checklist", "steps", "data", "metrics", "guide", "review")
    return any(word in title.lower() for word in words)


def render_infographic_panel(title: str, width: int, height: int) -> Image.Image:
    """Render a larger semi-transparent infographic panel for matching scenes."""
    scale = max(0.55, min(width / 900.0, 1.25))
    panel_w, panel_h = int(width * 0.82), int(height * 0.34)
    x, y = (width-panel_w)//2, int(height*0.40)
    img = Image.new("RGBA", (width, height), (0,0,0,0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((x,y,x+panel_w,y+panel_h),radius=int(28*scale),
        fill=(8,18,38,222),outline=(70,150,180,200),width=max(2,int(2*scale)))
    draw.rounded_rectangle((x+int(22*scale),y+int(24*scale),x+int(30*scale),y+panel_h-int(24*scale)),
        radius=4,fill=_CYAN)
    motif=_scene_motif(title)
    header=title[:38].upper() or "VISUAL WORKFLOW"
    title_size=max(16,int(28*scale))
    f=_font(title_size)
    avail=max(20,panel_w-int(170*scale))
    while title_size > 16 and draw.textbbox((0,0),header,font=f)[2] > avail:
        title_size-=1
        f=_font(title_size)
    draw.text((x+int(52*scale),y+int(26*scale)),header,font=f,fill=_WHITE)
    box=(x+int(52*scale),y+int(82*scale),x+panel_w-int(38*scale),y+panel_h-int(24*scale))
    _draw_scene_motif(draw,motif,box,scale,1.0)
    # Three compact step labels are deliberately generic visual anchors;
    # they are decorative, not claims about the content of the narration.
    labels = ["INPUT", "PROCESS", "OUTPUT"] if motif=="process" else ["A", "B", "RESULT"]
    label_font=_font(max(11,int(14*scale)))
    if motif in ("process","timeline"):
        centers=[box[0]+int((box[2]-box[0])*p) for p in (0.18,0.5,0.82)]
        for cx,label in zip(centers,labels):
            draw.text((cx-int(18*scale),box[3]+int(2*scale)),label,font=label_font,fill=(175,200,220,255))
    return img


def add_motion_wipe(clip, duration: float = 0.28):
    """A lightweight branded accent wipe that doesn't cover the full scene."""
    if clip is None or not getattr(clip,"duration",0) or clip.duration < 0.08:
        return clip
    width,height=clip.size
    duration=min(float(duration),float(clip.duration))
    band_w=max(5,int(width*0.018))
    band_h=max(2,int(height*0.004))
    band=Image.new("RGBA",(band_w,band_h),(0,0,0,0))
    px=band.load()
    for x in range(band_w):
        f=x/max(1,band_w-1)
        for y in range(band_h):
            px[x,y]=(int(_CORAL[0]*(1-f)+_CYAN[0]*f),int(_CORAL[1]*(1-f)+_CYAN[1]*f),int(_CORAL[2]*(1-f)+_CYAN[2]*f),215)
    overlay=ImageClip(np.asarray(band),transparent=True).with_duration(duration)
    y=int(height*0.22)
    def pos(t):
        p=max(0.0,min(1.0,t/duration))
        return (int(-band_w+(width+band_w)*p),y)
    overlay=overlay.with_position(pos)
    return CompositeVideoClip([clip,overlay],size=clip.size).with_duration(clip.duration)

def add_infographic_scene(clip, title: str, display_seconds: float = 3.0):
    """Overlay a scene-matched panel for semantic filenames; never replace footage."""
    if clip is None or not getattr(clip,"duration",0) or not _graphic_scene_title(title):
        return clip
    width,height=clip.size
    duration=min(float(display_seconds),float(clip.duration))
    panel=ImageClip(np.asarray(render_infographic_panel(title,width,height)),transparent=True).with_duration(duration)
    start_y=int(height*0.40)
    def panel_pos(t):
        p=max(0.0,min(1.0,t/0.38))
        eased=1-(1-p)**3
        return (0,int(height*0.09*(1-eased))+start_y)
    panel=panel.with_position(panel_pos)
    return CompositeVideoClip([clip,panel],size=clip.size).with_duration(clip.duration)

def audit_overlay_canvas(image: Image.Image, safe_margin_ratio: float = 0.025) -> dict:
    """Lightweight render QA: dimensions, transparency, and safe-frame bounds."""
    if image.mode != "RGBA":
        return {"ok": False, "reason": "overlay must use RGBA", "mode": image.mode}
    alpha=image.getchannel("A")
    bounds=alpha.getbbox()
    if bounds is None:
        return {"ok": False, "reason": "overlay is fully transparent", "bounds": None}
    width,height=image.size
    margin_x=int(width*safe_margin_ratio)
    margin_y=int(height*safe_margin_ratio)
    x0,y0,x1,y1=bounds
    within_safe=(x0>=margin_x and y0>=margin_y and x1<=width-margin_x and y1<=height-margin_y)
    return {"ok": within_safe, "reason": "" if within_safe else "overlay touches unsafe frame edges",
            "bounds": bounds, "size": image.size, "safe_margin": (margin_x,margin_y)}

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
    # Avoid repeating a meaningless "VISUAL STORY" card on opaque stock filenames.
    if title == "VISUAL STORY":
        return clip
    overlay_duration = min(float(display_seconds), float(clip.duration))
    # Reveal the heading word-by-word. The blank card provides the moving base;
    # each title stage is a short, fixed-position replacement after the entrance.
    card = ImageClip(np.asarray(render_scene_card("", width, height, motif_title=title, motif_progress=0.0)), transparent=True)
    card = card.with_duration(overlay_duration)
    target_y = int(height * 0.075)
    start_y = -int(height * 0.16)
    def position(t):
        progress = max(0.0, min(1.0, t / 0.35))
        eased = 1.0 - (1.0 - progress) ** 3
        return (0, int(start_y * (1.0 - eased)))
    card = card.with_position(position)
    title_stages = _title_reveal_stages(title)
    stage_start = min(0.34, max(0.04, overlay_duration * 0.2))
    stage_step = min(0.16, max(0.04, (overlay_duration - stage_start) / max(1, len(title_stages))))
    title_layers = []
    for stage_index, phrase in enumerate(title_stages):
        start = stage_start + stage_index * stage_step
        if start >= overlay_duration:
            break
        stage_end = min(overlay_duration, start + stage_step if stage_index < len(title_stages)-1 else overlay_duration)
        stage_progress = (stage_index + 1) / len(title_stages)
        stage_image = ImageClip(np.asarray(render_scene_card(phrase, width, height, motif_title=title, motif_progress=stage_progress)), transparent=True)
        stage_image = stage_image.with_start(start).with_duration(max(0.01, stage_end-start))
        stage_image = stage_image.with_position((0, 0))
        title_layers.append(stage_image)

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
    return CompositeVideoClip([clip, card, *title_layers, accent], size=clip.size).with_duration(clip.duration)
