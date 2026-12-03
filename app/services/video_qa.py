"""Deterministic technical QA for rendered Solo Stack MP4 files.

This module checks container/stream integrity, duration, audio presence, frame size,
and subtitle timing bounds. It does not claim to prove editorial quality or scene
relevance; those require scene-level vision verification and human review.
"""
from __future__ import annotations

import json
import re
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


_TIMESTAMP = re.compile(
    r"(?P<h>\d{2}):(?P<m>\d{2}):(?P<s>\d{2})[,.](?P<ms>\d{3})"
)


@dataclass(frozen=True)
class VideoQAReport:
    passed: bool
    checks: dict[str, Any]
    errors: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _seconds(value: str) -> float:
    match = _TIMESTAMP.fullmatch(value.strip())
    if not match:
        raise ValueError(f"invalid subtitle timestamp: {value!r}")
    return (
        int(match.group("h")) * 3600
        + int(match.group("m")) * 60
        + int(match.group("s"))
        + int(match.group("ms")) / 1000
    )


def parse_srt_timeline(subtitle_path: str) -> list[tuple[float, float]]:
    """Parse SRT cue bounds; malformed cues are rejected rather than ignored."""
    path = Path(subtitle_path)
    text = path.read_text(encoding="utf-8-sig")
    cues = []
    for block in re.split(r"\r?\n\s*\r?\n", text.strip()):
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        timing = next((line for line in lines if "-->" in line), None)
        if timing is None:
            continue
        left, right = timing.split("-->", 1)
        start = _seconds(left.split()[0])
        end = _seconds(right.split()[0])
        if end <= start:
            raise ValueError("subtitle cue end must be after its start")
        cues.append((start, end))
    if not cues:
        raise ValueError("subtitle file contains no timed cues")
    previous_end = -1.0
    for start, end in cues:
        if start < previous_end - 0.05:
            raise ValueError("subtitle cues are not in chronological order")
        previous_end = end
    return cues


def _probe(path: str, ffprobe: str = "ffprobe") -> dict[str, Any]:
    result = subprocess.run(
        [
            ffprobe, "-v", "error", "-show_entries",
            "format=duration,format_name:stream=codec_type,width,height,codec_name,duration,bit_rate",
            "-of", "json", path,
        ],
        check=True, capture_output=True, text=True, timeout=45,
    )
    payload = json.loads(result.stdout)
    if not isinstance(payload, dict) or not isinstance(payload.get("streams"), list):
        raise ValueError("ffprobe returned an invalid stream description")
    return payload


def _decode_video(path: str, ffmpeg: str = "ffmpeg") -> bool:
    """Decode all streams to a null sink to catch truncated/corrupt output."""
    subprocess.run(
        [ffmpeg, "-v", "error", "-i", path, "-f", "null", "-"],
        check=True, capture_output=True, text=True, timeout=180,
    )
    return True


def inspect_rendered_video(
    video_path: str,
    *,
    expected_duration: float | None = None,
    expected_resolution: tuple[int, int] | None = None,
    subtitle_path: str | None = None,
    duration_tolerance: float = 1.25,
    ffprobe: str = "ffprobe",
) -> VideoQAReport:
    """Run deterministic final-file checks; raises only for invalid QA arguments."""
    if duration_tolerance < 0:
        raise ValueError("duration_tolerance must be non-negative")
    path = Path(video_path)
    errors: list[str] = []
    checks: dict[str, Any] = {"file_exists": path.is_file(), "file_size": path.stat().st_size if path.is_file() else 0}
    if not path.is_file() or path.stat().st_size <= 0:
        return VideoQAReport(False, checks, ("rendered video is missing or empty",))

    try:
        metadata = _probe(str(path), ffprobe=ffprobe)
    except (OSError, subprocess.SubprocessError, ValueError, json.JSONDecodeError) as exc:
        return VideoQAReport(False, checks, (f"ffprobe failed: {type(exc).__name__}: {exc}",))

    try:
        checks["full_decode"] = _decode_video(str(path))
    except (OSError, subprocess.SubprocessError) as exc:
        checks["full_decode"] = False
        errors.append(f"full media decode failed: {type(exc).__name__}: {exc}")

    streams = metadata["streams"]
    video_streams = [stream for stream in streams if stream.get("codec_type") == "video"]
    audio_streams = [stream for stream in streams if stream.get("codec_type") == "audio"]
    checks["video_stream"] = bool(video_streams)
    checks["audio_stream"] = bool(audio_streams)
    if not video_streams:
        errors.append("MP4 has no video stream")
    if not audio_streams:
        errors.append("MP4 has no audio stream")

    video = video_streams[0] if video_streams else {}
    width, height = video.get("width"), video.get("height")
    checks["resolution"] = [width, height]
    checks["video_codec"] = video.get("codec_name")
    checks["audio_codec"] = audio_streams[0].get("codec_name") if audio_streams else None
    if audio_streams and video_streams:
        try:
            audio_stream_duration = float(audio_streams[0].get("duration"))
            video_stream_duration = float(video.get("duration"))
        except (TypeError, ValueError):
            audio_stream_duration = video_stream_duration = 0.0
        if audio_stream_duration > 0 and video_stream_duration > 0:
            delta = abs(audio_stream_duration - video_stream_duration)
            checks["audio_video_duration_delta"] = delta
            if delta > duration_tolerance:
                errors.append(
                    f"audio/video stream duration mismatch: {delta:.2f}s"
                )
    if expected_resolution and (width, height) != tuple(expected_resolution):
        errors.append(
            f"resolution mismatch: expected {tuple(expected_resolution)}, got {(width, height)}"
        )

    try:
        duration = float(metadata.get("format", {}).get("duration"))
    except (TypeError, ValueError):
        duration = 0.0
    checks["duration_seconds"] = duration
    if duration <= 0:
        errors.append("MP4 duration is missing or non-positive")
    if expected_duration is not None and abs(duration - expected_duration) > duration_tolerance:
        errors.append(
            f"duration mismatch: expected about {expected_duration:.2f}s, got {duration:.2f}s"
        )

    if subtitle_path:
        try:
            cues = parse_srt_timeline(subtitle_path)
            last_end = max(end for _, end in cues)
            checks["subtitle_cue_count"] = len(cues)
            checks["subtitle_end_seconds"] = last_end
            checks["subtitle_timeline_within_video"] = last_end <= duration + 0.5
            if last_end > duration + 0.5:
                errors.append("subtitle timeline extends beyond the rendered video")
            if expected_duration is not None and last_end > expected_duration + duration_tolerance:
                errors.append("subtitle timeline extends beyond the narration duration")
        except (OSError, UnicodeError, ValueError) as exc:
            checks["subtitle_error"] = str(exc)
            errors.append(f"subtitle timeline check failed: {exc}")

    checks["container"] = metadata.get("format", {}).get("format_name")
    checks["video_bitrate"] = video.get("bit_rate")
    checks["audio_bitrate"] = audio_streams[0].get("bit_rate") if audio_streams else None
    return VideoQAReport(not errors, checks, tuple(errors))
