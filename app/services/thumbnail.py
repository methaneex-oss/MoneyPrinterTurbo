"""Generate truthful Solo Stack thumbnails from actual rendered video frames.

The background is always extracted from the finished MP4. This module adds only
branding and editorial headline text; it never synthesizes product-interface
screenshots or claims that an illustrative image is a real product UI.
"""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import math
import os
from pathlib import Path
import subprocess
import tempfile

from imageio_ffmpeg import get_ffmpeg_exe
from PIL import Image, ImageDraw, ImageFont, ImageOps

THUMBNAIL_WIDTH = 1080
THUMBNAIL_HEIGHT = 1920
THUMBNAIL_MAX_BYTES = 2 * 1024 * 1024
THUMBNAIL_RENDERER_VERSION = "solo-stack-frame-cover-v1"
DEFAULT_FRAME_OFFSET_SECONDS = 0.5
_MAX_HEADLINE_CHARS = 100


class ThumbnailError(ValueError):
    """The source frame or thumbnail could not be safely produced."""


def _digest(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    root = Path(__file__).resolve().parents[2]
    path = root / "resource" / "fonts" / "BeVietnamPro-Bold.ttf"
    try:
        return ImageFont.truetype(str(path), size=size)
    except OSError:
        return ImageFont.load_default()


def _wrap_headline(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if draw.textbbox((0, 0), candidate, font=font)[2] <= max_width:
            current = candidate
        elif current:
            lines.append(current)
            current = word
        else:
            # A single long token must not overflow the canvas.
            token = ""
            for char in word:
                candidate_token = token + char
                if token and draw.textbbox((0, 0), candidate_token, font=font)[2] > max_width:
                    lines.append(token)
                    token = char
                else:
                    token = candidate_token
            current = token
    if current:
        lines.append(current)
    return lines


def _render_cover(frame: Image.Image, headline: str) -> Image.Image:
    image = ImageOps.fit(
        frame.convert("RGB"),
        (THUMBNAIL_WIDTH, THUMBNAIL_HEIGHT),
        method=Image.Resampling.LANCZOS,
        centering=(0.5, 0.5),
    ).convert("RGBA")

    # Preserve the source frame while adding a restrained dark gradient that
    # keeps white editorial text readable on varied footage.
    alpha = Image.new("L", (1, THUMBNAIL_HEIGHT))
    alpha.putdata(
        [
            int(24 + 176 * max(0.0, min(1.0, (y - 520) / 1400)))
            for y in range(THUMBNAIL_HEIGHT)
        ]
    )
    alpha = alpha.resize(
        (THUMBNAIL_WIDTH, THUMBNAIL_HEIGHT),
        resample=Image.Resampling.BILINEAR,
    )
    gradient = Image.new("RGBA", image.size, (5, 12, 22, 0))
    gradient.putalpha(alpha)
    image = Image.alpha_composite(image, gradient)
    draw = ImageDraw.Draw(image)

    tag_font = _font(42)
    draw.rounded_rectangle((76, 100, 420, 174), radius=24, fill=(20, 190, 160, 235))
    draw.text((104, 111), "SOLO STACK", font=tag_font, fill=(5, 18, 24, 255))

    clean_headline = " ".join(str(headline or "").split())[:_MAX_HEADLINE_CHARS]
    if not clean_headline:
        raise ThumbnailError("A non-empty thumbnail headline is required.")

    selected_font = _font(100)
    lines = _wrap_headline(draw, clean_headline, selected_font, 920)
    for size in range(100, 55, -6):
        selected_font = _font(size)
        lines = _wrap_headline(draw, clean_headline, selected_font, 920)
        if len(lines) <= 3:
            break
    if len(lines) > 3:
        lines = lines[:3]
        last = lines[-1]
        while last and draw.textbbox((0, 0), last + "…", font=selected_font)[2] > 920:
            last = last[:-1]
        lines[-1] = last.rstrip() + "…"

    line_height = selected_font.getbbox("Ag")[3] - selected_font.getbbox("Ag")[1]
    total_height = len(lines) * int(line_height * 1.15)
    y = max(THUMBNAIL_HEIGHT - 360 - total_height, 820)
    draw.rounded_rectangle((76, y - 34, 1004, y + total_height + 50), radius=28, fill=(5, 12, 22, 75))
    for line in lines:
        draw.text((104, y + 5), line, font=selected_font, fill=(0, 0, 0, 230), stroke_width=2)
        draw.text((96, y - 3), line, font=selected_font, fill=(255, 255, 255, 255), stroke_width=1, stroke_fill=(5, 12, 22, 230))
        y += int(line_height * 1.15)

    return image.convert("RGB")


def generate_solo_stack_thumbnail(
    video_path: str | Path,
    output_path: str | Path,
    headline: str,
    *,
    frame_offset_seconds: float = DEFAULT_FRAME_OFFSET_SECONDS,
) -> dict:
    """Extract a real frame and produce a 1080x1920 JPEG cover with provenance."""
    source = Path(video_path).resolve()
    destination = Path(output_path).resolve()
    if not source.is_file():
        raise ThumbnailError("The finished source video does not exist.")
    if source == destination:
        raise ThumbnailError("Thumbnail output must not overwrite the source video.")
    if (
        isinstance(frame_offset_seconds, bool)
        or not isinstance(frame_offset_seconds, (int, float))
        or not math.isfinite(float(frame_offset_seconds))
        or not 0 <= float(frame_offset_seconds) <= 3600
    ):
        raise ThumbnailError("Frame offset must be finite and between 0 and 3600 seconds.")

    command = [
        get_ffmpeg_exe(),
        "-hide_banner",
        "-loglevel",
        "error",
        "-ss",
        str(float(frame_offset_seconds)),
        "-i",
        str(source),
        "-frames:v",
        "1",
        "-f",
        "image2pipe",
        "-vcodec",
        "mjpeg",
        "pipe:1",
    ]
    try:
        result = subprocess.run(
            command,
            check=True,
            capture_output=True,
            timeout=45,
        )
        with Image.open(BytesIO(result.stdout)) as opened:
            frame = opened.convert("RGB")
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise ThumbnailError("Could not extract a usable frame from the finished video.") from exc

    cover = _render_cover(frame, headline)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary_name = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            suffix=".jpg",
            prefix=".solo-stack-thumbnail-",
            dir=destination.parent,
            delete=False,
        ) as handle:
            temporary_name = handle.name
            cover.save(handle, format="JPEG", quality=90, optimize=True, progressive=True)
            handle.flush()
            os.fsync(handle.fileno())
        if Path(temporary_name).stat().st_size > THUMBNAIL_MAX_BYTES:
            compressed = BytesIO()
            cover.save(compressed, format="JPEG", quality=78, optimize=True)
            with open(temporary_name, "wb") as handle:
                handle.write(compressed.getvalue())
                handle.flush()
                os.fsync(handle.fileno())
        if Path(temporary_name).stat().st_size > THUMBNAIL_MAX_BYTES:
            raise ThumbnailError("Generated thumbnail exceeds the 2 MiB upload safety limit.")
        os.replace(temporary_name, destination)
        temporary_name = None
    finally:
        if temporary_name:
            try:
                os.unlink(temporary_name)
            except OSError:
                pass

    return {
        "path": str(destination),
        "source_video": str(source),
        "source_video_sha256": _digest(source),
        "thumbnail_sha256": _digest(destination),
        "headline": " ".join(str(headline).split())[:_MAX_HEADLINE_CHARS],
        "frame_offset_seconds": float(frame_offset_seconds),
        "width": THUMBNAIL_WIDTH,
        "height": THUMBNAIL_HEIGHT,
        "size_bytes": destination.stat().st_size,
        "mime_type": "image/jpeg",
        "renderer_version": THUMBNAIL_RENDERER_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
