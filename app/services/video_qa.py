"""Deterministic technical QA for rendered Solo Stack MP4 files.

This module checks container/stream integrity, duration, audio presence, frame size,
and subtitle timing bounds. It does not claim to prove editorial quality or scene
relevance; those require scene-level vision verification and human review.
"""
from __future__ import annotations

import difflib
import json
import math
import os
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


def parse_srt_cues(subtitle_path: str) -> list[tuple[float, float, str]]:
    """Parse cue bounds and caption text for speech-alignment comparison."""
    path = Path(subtitle_path)
    text = path.read_text(encoding="utf-8-sig")
    cues = []
    for block in re.split(r"\r?\n\s*\r?\n", text.strip()):
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        timing_index = next(
            (index for index, line in enumerate(lines) if "-->" in line), None
        )
        if timing_index is None:
            continue
        left, right = lines[timing_index].split("-->", 1)
        start = _seconds(left.split()[0])
        end = _seconds(right.split()[0])
        caption = " ".join(lines[timing_index + 1:]).strip()
        if end <= start or not caption:
            raise ValueError("subtitle cue must contain text and a positive time range")
        cues.append((start, end, caption))
    if not cues:
        raise ValueError("subtitle file contains no text-bearing timed cues")
    previous_end = -1.0
    for start, end, _ in cues:
        if start < previous_end - 0.05:
            raise ValueError("subtitle cues are not in chronological order")
        previous_end = end
    return cues


def inspect_scene_coverage(
    expected_scenes: list[str],
    timeline_segments: list[dict[str, Any]],
) -> dict[str, Any]:
    """Ensure every requested narration scene appears in the final edited timeline."""
    expected = list(dict.fromkeys(
        scene.strip()
        for scene in expected_scenes
        if isinstance(scene, str) and scene.strip()
    ))
    present = list(dict.fromkeys(
        segment["scene"].strip()
        for segment in timeline_segments
        if isinstance(segment, dict)
        and isinstance(segment.get("scene"), str)
        and segment.get("scene", "").strip()
    ))
    expected_set = set(expected)
    present_set = set(present)
    missing = [scene for scene in expected if scene not in present_set]
    unexpected_scenes = [scene for scene in present if scene not in expected_set]
    present_scene_order = []
    for segment in timeline_segments:
        if (
            isinstance(segment, dict)
            and isinstance(segment.get("scene"), str)
            and segment.get("scene", "").strip()
        ):
            scene = segment["scene"].strip()
            if not present_scene_order or present_scene_order[-1] != scene:
                present_scene_order.append(scene)
    scene_order_matches = present_scene_order == expected
    unlabelled_segments = [
        index
        for index, segment in enumerate(timeline_segments)
        if (
            not isinstance(segment, dict)
            or not isinstance(segment.get("scene"), str)
            or not segment.get("scene", "").strip()
        )
    ]
    return {
        "expected_scenes": expected,
        "present_scenes": present,
        "missing_scenes": missing,
        "unexpected_scenes": unexpected_scenes,
        "present_scene_order": present_scene_order,
        "scene_order_matches": scene_order_matches,
        "unlabelled_segments": unlabelled_segments,
        "coverage_passed": (
            bool(expected)
            and not missing
            and not unexpected_scenes
            and scene_order_matches
            and not unlabelled_segments
        ),
    }


def _text_tokens(value: str) -> list[str]:
    return re.findall(r"[a-z0-9]+(?:'[a-z0-9]+)?", value.lower())


def inspect_subtitle_readability(
    subtitle_path: str,
    *,
    max_characters_per_second: float = 24.0,
    max_words_per_second: float = 4.5,
    max_characters_per_cue: int = 84,
    min_cue_duration: float = 0.45,
    max_cue_duration: float = 9.0,
) -> dict[str, Any]:
    """Apply deterministic reading-speed and cue-duration checks to SRT captions."""
    numeric_thresholds = (
        max_characters_per_second,
        max_words_per_second,
        min_cue_duration,
        max_cue_duration,
    )
    if (
        any(
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(float(value))
            for value in numeric_thresholds
        )
        or max_characters_per_second <= 0
        or max_words_per_second <= 0
        or isinstance(max_characters_per_cue, bool)
        or not isinstance(max_characters_per_cue, int)
        or max_characters_per_cue < 1
        or min_cue_duration <= 0
        or max_cue_duration < min_cue_duration
    ):
        raise ValueError("invalid subtitle readability thresholds")
    cues = parse_srt_cues(subtitle_path)
    violations = []
    measurements = []
    for index, (start, end, caption) in enumerate(cues, start=1):
        clean_caption = re.sub(r"<[^>]*>|\{[^}]*\}", "", caption).strip()
        duration = end - start
        character_count = len(clean_caption)
        word_count = len(_text_tokens(clean_caption))
        cps = character_count / duration
        wps = word_count / duration
        measurements.append(
            {
                "cue": index,
                "duration_seconds": round(duration, 3),
                "characters": character_count,
                "words": word_count,
                "characters_per_second": round(cps, 2),
                "words_per_second": round(wps, 2),
            }
        )
        if duration < min_cue_duration or duration > max_cue_duration:
            violations.append(
                f"cue {index} duration {duration:.2f}s is outside "
                f"{min_cue_duration:.2f}-{max_cue_duration:.2f}s"
            )
        if character_count > max_characters_per_cue:
            violations.append(
                f"cue {index} has {character_count} characters "
                f"(limit {max_characters_per_cue})"
            )
        if cps > max_characters_per_second:
            violations.append(
                f"cue {index} reading speed {cps:.1f} chars/s "
                f"(limit {max_characters_per_second:.1f})"
            )
        if wps > max_words_per_second:
            violations.append(
                f"cue {index} reading speed {wps:.1f} words/s "
                f"(limit {max_words_per_second:.1f})"
            )
    return {
        "passed": not violations,
        "cue_count": len(cues),
        "measurements": measurements,
        "violations": violations,
        "thresholds": {
            "max_characters_per_second": max_characters_per_second,
            "max_words_per_second": max_words_per_second,
            "max_characters_per_cue": max_characters_per_cue,
            "min_cue_duration": min_cue_duration,
            "max_cue_duration": max_cue_duration,
        },
    }


def verify_subtitle_audio_alignment(
    audio_path: str,
    subtitle_path: str,
    model_path: str,
    *,
    timing_tolerance: float = 1.25,
) -> dict[str, Any]:
    """Compare local Whisper word recognition and word times with SRT captions.

    The model must already exist on disk. local_files_only prevents an implicit
    model download or network request during a video-generation task.
    """
    if not model_path or not Path(model_path).is_dir():
        raise ValueError("configured local ASR model path does not exist")
    if not Path(audio_path).is_file():
        raise ValueError("narration audio file is missing")
    from faster_whisper import WhisperModel

    model = WhisperModel(
        model_path,
        device="cpu",
        compute_type="int8",
        cpu_threads=4,
        local_files_only=True,
    )
    segments, _ = model.transcribe(
        audio_path,
        word_timestamps=True,
        vad_filter=True,
    )
    spoken_words = []
    for segment in segments:
        for word in segment.words or []:
            token = _text_tokens(word.word)
            if token:
                spoken_words.append({
                    "token": token[0],
                    "start": float(word.start),
                    "end": float(word.end),
                })
    cues = parse_srt_cues(subtitle_path)
    caption_words = []
    for cue_index, (start, end, caption) in enumerate(cues):
        for token in _text_tokens(caption):
            caption_words.append({
                "token": token,
                "cue_index": cue_index,
                "start": start,
                "end": end,
            })
    if not spoken_words or not caption_words:
        raise ValueError("ASR or subtitle text contains no usable words")
    matcher = difflib.SequenceMatcher(
        a=[word["token"] for word in caption_words],
        b=[word["token"] for word in spoken_words],
        autojunk=False,
    )
    matched_pairs = []
    for block in matcher.get_matching_blocks():
        for offset in range(block.size):
            matched_pairs.append((caption_words[block.a + offset], spoken_words[block.b + offset]))
    coverage = len(matched_pairs) / len(caption_words)
    timed_matches = sum(
        1
        for caption, spoken in matched_pairs
        if caption["start"] - timing_tolerance
        <= (spoken["start"] + spoken["end"]) / 2
        <= caption["end"] + timing_tolerance
    )
    timing_rate = timed_matches / len(matched_pairs) if matched_pairs else 0.0
    return {
        "status": "checked",
        "caption_word_count": len(caption_words),
        "recognized_word_count": len(spoken_words),
        "matched_word_count": len(matched_pairs),
        "text_coverage": round(coverage, 4),
        "timing_match_rate": round(timing_rate, 4),
        "timing_tolerance_seconds": timing_tolerance,
        "passed": coverage >= 0.75 and timing_rate >= 0.80,
    }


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


def _measure_audio_levels(path: str, ffmpeg: str = "ffmpeg") -> dict[str, float]:
    """Measure rendered audio mean and peak levels with FFmpeg volumedetect."""
    result = subprocess.run(
        [
            ffmpeg, "-hide_banner", "-nostats", "-i", path, "-vn",
            "-af", "volumedetect", "-f", "null", "-",
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )
    output = result.stderr or ""
    mean_match = re.search(r"mean_volume:\s*(-?inf|-?\d+(?:\.\d+)?) dB", output)
    peak_match = re.search(r"max_volume:\s*(-?inf|-?\d+(?:\.\d+)?) dB", output)
    if not mean_match or not peak_match:
        raise ValueError("FFmpeg did not return audio mean/peak measurements")
    mean_value = float(mean_match.group(1))
    peak_value = float(peak_match.group(1))
    mean_finite = math.isfinite(mean_value)
    peak_finite = math.isfinite(peak_value)
    return {
        "mean_volume_db": mean_value if mean_finite else None,
        "peak_volume_db": peak_value if peak_finite else None,
        "measurements_finite": mean_finite and peak_finite,
    }


def inspect_rendered_video(
    video_path: str,
    *,
    expected_duration: float | None = None,
    expected_resolution: tuple[int, int] | None = None,
    subtitle_path: str | None = None,
    duration_tolerance: float = 1.25,
    ffprobe: str = "ffprobe",
    audio_path: str | None = None,
    require_subtitle_alignment: bool = False,
    strict_caption_readability: bool = False,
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
    else:
        try:
            levels = _measure_audio_levels(str(path))
            checks["audio_levels"] = levels
            mean_level = levels.get("mean_volume_db")
            peak_level = levels.get("peak_volume_db")
            if (
                not isinstance(mean_level, (int, float))
                or not math.isfinite(mean_level)
                or mean_level <= -50.0
            ):
                errors.append("rendered audio is silent or below the minimum audible level")
            if (
                not isinstance(peak_level, (int, float))
                or not math.isfinite(peak_level)
                or peak_level >= -0.1
            ):
                errors.append("rendered audio peak is clipped or lacks headroom")
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            checks["audio_levels"] = {"status": "error", "error": f"{type(exc).__name__}: {exc}"}
            errors.append(f"audio level analysis failed: {type(exc).__name__}: {exc}")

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

    if strict_caption_readability and not subtitle_path:
        errors.append("strict caption readability requires a subtitle file")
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

    if strict_caption_readability and subtitle_path:
        try:
            readability = inspect_subtitle_readability(subtitle_path)
            checks["subtitle_readability"] = readability
            if not readability["passed"]:
                errors.append(
                    "subtitle readability failed: "
                    + "; ".join(readability["violations"][:5])
                )
        except (OSError, UnicodeError, ValueError) as exc:
            checks["subtitle_readability"] = {
                "passed": False,
                "error": f"{type(exc).__name__}: {exc}",
            }
            errors.append(f"subtitle readability could not be verified: {exc}")

    if subtitle_path and audio_path:
        model_path = os.getenv("SOLO_STACK_ASR_MODEL_PATH", "").strip()
        if model_path:
            try:
                alignment = verify_subtitle_audio_alignment(
                    audio_path, subtitle_path, model_path
                )
                checks["subtitle_audio_alignment"] = alignment
                if not alignment["passed"]:
                    errors.append(
                        "subtitle/audio alignment failed: "
                        f"text_coverage={alignment['text_coverage']:.2f}, "
                        f"timing_match_rate={alignment['timing_match_rate']:.2f}"
                    )
            except Exception as exc:
                checks["subtitle_audio_alignment"] = {
                    "status": "error",
                    "error": f"{type(exc).__name__}: {exc}",
                }
                errors.append(
                    "subtitle/audio alignment could not be verified: "
                    f"{type(exc).__name__}: {exc}"
                )
        else:
            checks["subtitle_audio_alignment"] = {"status": "not_configured"}
            if require_subtitle_alignment:
                errors.append(
                    "subtitle/audio alignment is required but "
                    "SOLO_STACK_ASR_MODEL_PATH is not configured"
                )
    elif require_subtitle_alignment:
        errors.append(
            "subtitle/audio alignment is required but audio or subtitle input is missing"
        )

    container_name = str(metadata.get("format", {}).get("format_name") or "")
    checks["container"] = container_name
    if not any(name in container_name.lower() for name in ("mp4", "mov")):
        errors.append(f"rendered file is not an MP4-compatible container: {container_name or 'unknown'}")
    checks["video_bitrate"] = video.get("bit_rate")
    checks["audio_bitrate"] = audio_streams[0].get("bit_rate") if audio_streams else None
    return VideoQAReport(not errors, checks, tuple(errors))
