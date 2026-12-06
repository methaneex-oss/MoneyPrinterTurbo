"""Scene-level visual verification using an OpenAI-compatible local vision endpoint.

No model is downloaded and no paid API is called by this module. Configure a local
OpenAI-compatible vision server (for example Ollama) explicitly before enabling it.
When enabled, verifier failures reject candidates rather than silently accepting them.
"""
from __future__ import annotations

import base64
import io
import json
import math
import os
import re
from dataclasses import asdict, dataclass
from typing import Any
from urllib.parse import urlsplit

from loguru import logger
from moviepy.video.io.VideoFileClip import VideoFileClip
from openai import OpenAI
from PIL import Image
from app.config import config
from app.services.solo_stack_policy import validate_llm_route

DEFAULT_SAMPLE_COUNT = 3
DEFAULT_MIN_MATCH_SCORE = 0.65
MAX_FRAME_EDGE = 768


@dataclass(frozen=True)
class VisualMatch:
    accepted: bool
    score: float
    rationale: str
    observed_subjects: tuple[str, ...] = ()
    authenticity_hint: str = "unknown"
    verifier: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _vision_settings() -> dict[str, str] | None:
    """Resolve a free OpenRouter vision model or an explicitly local Ollama model."""
    env_base_url = os.getenv("SOLO_STACK_VISION_BASE_URL", "").strip()
    env_model = os.getenv("SOLO_STACK_VISION_MODEL", "").strip()
    env_api_key = os.getenv("SOLO_STACK_VISION_API_KEY", "").strip()

    if env_base_url or env_model or env_api_key:
        base_url = env_base_url
        model = env_model
        api_key = env_api_key
        try:
            host = (urlsplit(base_url).hostname or "").lower()
        except ValueError:
            return None
        provider_id = "openrouter" if host == "openrouter.ai" else "ollama"
    else:
        app_config = config.app
        api_key = str(app_config.get("openrouter_api_key", "") or "").strip()
        if api_key:
            provider_id = "openrouter"
            base_url = str(
                app_config.get("openrouter_base_url", "") or "https://openrouter.ai/api/v1"
            ).strip()
            model = str(
                app_config.get("openrouter_vision_model", "")
                or "nvidia/nemotron-3.5-super-vl:free"
            ).strip()
        elif str(app_config.get("ollama_vision_model", "") or "").strip():
            provider_id = "ollama"
            base_url = str(
                app_config.get("ollama_base_url", "")
                or config.get_default_ollama_base_url()
            ).strip()
            model = str(app_config.get("ollama_vision_model", "")).strip()
            api_key = "ollama"
        else:
            return None

    if provider_id == "ollama" and not api_key:
        api_key = "ollama"
    if not model or not base_url or not api_key:
        return None
    try:
        validate_llm_route(provider_id, model, base_url)
    except ValueError:
        return None
    return {
        "provider_id": provider_id,
        "base_url": base_url,
        "api_key": api_key if provider_id == "openrouter" else (api_key or "ollama"),
        "model": model,
    }


def verifier_configured() -> bool:
    """True only when enabled and a free/local vision route passes policy checks."""
    return (
        os.getenv("SOLO_STACK_VISION_VERIFY", "").strip().lower() in {"1", "true", "yes"}
        and _vision_settings() is not None
    )


def _sample_video_frames(path: str, sample_count: int = DEFAULT_SAMPLE_COUNT) -> list[str]:
    """Return a few temporally distributed JPEG frames as base64 strings."""
    frames: list[str] = []
    clip = VideoFileClip(path)
    try:
        duration = max(0.0, float(clip.duration or 0.0))
        if duration <= 0:
            return []
        # Avoid transition-only endpoints and sample across the usable clip.
        positions = [duration * fraction for fraction in (0.18, 0.5, 0.82)]
        for position in positions[:max(1, sample_count)]:
            frame = clip.get_frame(min(max(0.0, position), max(0.0, duration - 0.04)))
            image = Image.fromarray(frame).convert("RGB")
            image.thumbnail((MAX_FRAME_EDGE, MAX_FRAME_EDGE))
            buffer = io.BytesIO()
            image.save(buffer, format="JPEG", quality=78, optimize=True)
            frames.append(base64.b64encode(buffer.getvalue()).decode("ascii"))
    finally:
        clip.close()
    return frames


def _parse_verdict(content: str, model: str, min_score: float) -> VisualMatch:
    """Parse strict JSON while safely rejecting malformed or uncertain responses."""
    raw = content.strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I)
    try:
        payload = json.loads(raw)
    except (TypeError, ValueError):
        return VisualMatch(False, 0.0, "Vision model returned invalid JSON.", verifier=model)
    if not isinstance(payload, dict):
        return VisualMatch(False, 0.0, "Vision model response must be a JSON object.", verifier=model)
    score_value = payload.get("match_score")
    # Confidence is a protocol field, not free-form text. Reject booleans,
    # strings, non-finite values, and out-of-range scores rather than coercing
    # or clamping malformed model output into an apparently valid verdict.
    if (
        isinstance(score_value, bool)
        or not isinstance(score_value, (int, float))
        or not 0.0 <= score_value <= 1.0
    ):
        return VisualMatch(False, 0.0, "Vision model returned an invalid confidence score.", verifier=model)
    score = float(score_value)
    if (
        isinstance(min_score, bool)
        or not isinstance(min_score, (int, float))
        or not 0.0 <= min_score <= 1.0
    ):
        return VisualMatch(False, 0.0, "Visual verification threshold is invalid.", verifier=model)
    matched = payload.get("matches_scene") is True
    rationale = str(payload.get("rationale", ""))[:500]
    subjects = payload.get("observed_subjects", [])
    if not isinstance(subjects, list):
        subjects = []
    subjects = tuple(str(item)[:100] for item in subjects[:8])
    authenticity = str(payload.get("authenticity_hint", "unknown")).lower()
    if authenticity not in {"real_footage", "screen_recording", "generated_or_illustrative", "unknown"}:
        authenticity = "unknown"
    return VisualMatch(
        accepted=matched and score >= min_score,
        score=score,
        rationale=rationale or "No rationale supplied.",
        observed_subjects=subjects,
        authenticity_hint=authenticity,
        verifier=model,
    )


def _validate_scene_request(scene_description: str, min_score: float) -> None:
    """Reject empty scene requests and invalid confidence thresholds."""
    if not isinstance(scene_description, str) or not scene_description.strip():
        raise ValueError("A non-empty scene description is required for visual verification.")
    if (
        isinstance(min_score, bool)
        or not isinstance(min_score, (int, float))
        or not 0.0 <= min_score <= 1.0
    ):
        raise ValueError("Visual verification min_score must be a finite number between 0 and 1.")


def verify_video_scene(
    video_path: str,
    scene_description: str,
    *,
    min_score: float = DEFAULT_MIN_MATCH_SCORE,
) -> VisualMatch:
    """Verify sampled frames using the configured free OpenRouter or local Ollama route.

    Set SOLO_STACK_VISION_VERIFY=1. OpenRouter credentials and the default free
    vision model are read from config.toml; environment variables may override them.
    """

    _validate_scene_request(scene_description, min_score)
    if not verifier_configured():
        raise RuntimeError("Visual verifier is not configured; set SOLO_STACK_VISION_VERIFY=1 and SOLO_STACK_VISION_MODEL.")
    settings = _vision_settings()
    if settings is None:
        raise RuntimeError("No free/local vision route is configured.")
    model = settings["model"]
    frames = _sample_video_frames(video_path)
    if not frames:
        return VisualMatch(False, 0.0, "No readable video frames were available.", verifier=model)

    # Keep stock-video and generated-image verification on the same request path.
    # This avoids protocol drift and ensures the review context is always defined.
    return _request_scene_verdict(
        frames,
        scene_description,
        min_score=min_score,
        review_context=(
            "These frames are sampled across one retrieved stock video. "
            "Assess whether the visible footage depicts the requested scene; "
            "reject generic or decorative footage that does not match it."
        ),
    )


def _encode_image_file(path: str) -> str:
    """Encode one local image as a bounded JPEG for the vision endpoint."""
    with Image.open(path) as source:
        image = source.convert("RGB")
        image.thumbnail((MAX_FRAME_EDGE, MAX_FRAME_EDGE))
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=82, optimize=True)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def _request_scene_verdict(
    image_payloads: list[str],
    scene_description: str,
    *,
    min_score: float,
    review_context: str = "",
) -> VisualMatch:
    """Send image evidence to the explicitly configured OpenAI-compatible endpoint."""
    if not verifier_configured():
        raise RuntimeError("Visual verifier is not configured.")
    settings = _vision_settings()
    if settings is None:
        raise RuntimeError("No free/local vision route is configured.")
    base_url = settings["base_url"]
    api_key = settings["api_key"]
    model = settings["model"]
    prompt = (
        "You are a topic-agnostic visual relevance reviewer for an educational and "
        "practical short-form channel covering technology, software, freelancing, "
        "business, finance education, careers, productivity, marketing, design, "
        "science, lifestyle, and other subjects. Compare the supplied image(s) with "
        "the exact requested scene. Do not infer a subject merely from text overlays. "
        "Return ONLY JSON with keys: matches_scene (boolean), match_score (0..1), "
        "rationale (short string), observed_subjects (array of strings), "
        "authenticity_hint (real_footage|screen_recording|generated_or_illustrative|unknown). "
        "Authenticity is only a visual hint, never proof of provenance. Reject generic "
        "decorative imagery when narration asks for a specific subject, process, interface, "
        "action, or concept. A relevant explanatory illustration is acceptable.\n"
        f"REQUESTED SCENE: {scene_description[:1200]}"
        + (f"\nADDITIONAL REVIEW CONTEXT: {review_context[:600]}" if review_context else "")
    )
    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    content.extend(
        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{payload}", "detail": "low"}}
        for payload in image_payloads
    )
    client = OpenAI(base_url=base_url, api_key=api_key, timeout=45.0, max_retries=0)
    try:
        request_options = {}
        if settings["provider_id"] == "openrouter":
            request_options["extra_body"] = {
                "reasoning": {"enabled": False},
                "provider": {
                    "allow_fallbacks": False,
                    "max_price": {"prompt": 0, "completion": 0},
                },
            }
            request_options["response_format"] = {"type": "json_object"}
        response = client.chat.completions.create(
            model=model,
            temperature=0,
            messages=[{"role": "user", "content": content}],
            **request_options,
        )
        answer = response.choices[0].message.content or ""
        if isinstance(answer, list):
            answer = " ".join(str(part.get("text", "")) for part in answer if isinstance(part, dict))
        return _parse_verdict(str(answer), model, min_score)
    except Exception as exc:
        logger.warning("local visual verification failed: {}: {}", type(exc).__name__, exc)
        raise RuntimeError(f"Local visual verification failed ({type(exc).__name__}).") from exc


def verify_image_scene(
    image_path: str,
    scene_description: str,
    *,
    min_score: float = DEFAULT_MIN_MATCH_SCORE,
) -> VisualMatch:
    """Verify a generated or downloaded still image against its exact narration scene."""
    _validate_scene_request(scene_description, min_score)
    if not verifier_configured():
        raise RuntimeError("Visual verifier is not configured; set SOLO_STACK_VISION_VERIFY=1 and SOLO_STACK_VISION_MODEL.")
    settings = _vision_settings()
    if settings is None:
        raise RuntimeError("No free/local vision route is configured.")
    try:
        payload = _encode_image_file(image_path)
    except Exception as exc:
        logger.warning("could not read image for visual verification: {}: {}", type(exc).__name__, exc)
        return VisualMatch(
            False, 0.0, "Image could not be decoded for visual verification.",
            verifier=settings["model"],
        )
    return _request_scene_verdict([payload], scene_description, min_score=min_score)

def verify_video_segment(
    video_path: str,
    scene_description: str,
    start_seconds: float,
    end_seconds: float,
    *,
    min_score: float = DEFAULT_MIN_MATCH_SCORE,
) -> VisualMatch:
    """Verify frames from one exact final-timeline segment against its narration scene."""
    _validate_scene_request(scene_description, min_score)
    if not verifier_configured():
        raise RuntimeError(
            "Visual verifier is not configured; set SOLO_STACK_VISION_VERIFY=1 "
            "and SOLO_STACK_VISION_MODEL."
        )
    settings = _vision_settings()
    if settings is None:
        raise RuntimeError("No free/local vision route is configured.")
    if (
        isinstance(start_seconds, bool)
        or isinstance(end_seconds, bool)
        or not isinstance(start_seconds, (int, float))
        or not isinstance(end_seconds, (int, float))
    ):
        raise ValueError("video segment bounds must be a positive increasing range")
    try:
        start_seconds = float(start_seconds)
        end_seconds = float(end_seconds)
    except (OverflowError, ValueError):
        raise ValueError("video segment bounds must be a positive increasing range") from None
    if (
        not math.isfinite(start_seconds)
        or not math.isfinite(end_seconds)
        or start_seconds < 0
        or end_seconds <= start_seconds
    ):
        raise ValueError("video segment bounds must be a positive increasing range")
    clip = VideoFileClip(video_path)
    frames = []
    try:
        duration = float(clip.duration or 0.0)
        if end_seconds > duration + 0.1:
            raise ValueError("requested scene segment extends beyond the final video")
        usable_end = min(float(end_seconds), max(0.0, duration - 0.04))
        usable_start = min(float(start_seconds), usable_end)
        span = max(0.0, usable_end - usable_start)
        if span <= 0:
            return VisualMatch(
                False, 0.0, "Final timeline segment contains no sampleable frames.",
                verifier=settings["model"],
            )
        for fraction in (0.1, 0.25, 0.5, 0.75, 0.9):
            position = usable_start + span * fraction
            frame = clip.get_frame(position)
            image = Image.fromarray(frame).convert("RGB")
            image.thumbnail((MAX_FRAME_EDGE, MAX_FRAME_EDGE))
            buffer = io.BytesIO()
            image.save(buffer, format="JPEG", quality=78, optimize=True)
            frames.append(base64.b64encode(buffer.getvalue()).decode("ascii"))
    finally:
        clip.close()
    if not frames:
        return VisualMatch(
            False, 0.0, "No readable frames were available for this final scene.",
            verifier=os.environ["SOLO_STACK_VISION_MODEL"].strip(),
        )
    return _request_scene_verdict(
        frames,
        scene_description,
        min_score=min_score,
        review_context=(
            "These frames are sampled across one final edited clip, including its "
            "beginning and ending transition effects. Assess whether transition "
            "artifacts obscure the requested subject or action, and reject if the "
            "scene is materially obscured or the transition appears broken."
        ),
    )

