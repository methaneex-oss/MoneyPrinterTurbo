"""Solo Stack free-only provider policy.

This module is intentionally fail-closed. A provider or model is not considered free
because its name sounds free or because a user supplied an API key.
"""
from __future__ import annotations

import ipaddress
import re
from urllib.parse import urlsplit


ALLOWED_VIDEO_SOURCES = frozenset({"free_multi", "local", "pexels", "pixabay", "coverr"})
ALLOWED_LLM_PROVIDERS = frozenset({"openrouter", "ollama"})
ALLOWED_BGM_SOURCES = frozenset({"", "random", "preset", "custom"})
ALLOWED_PUBLISH_PLATFORMS = frozenset({"youtube", "instagram"})


def _is_private_runtime_url(value: str) -> bool:
    try:
        parsed = urlsplit(str(value or "").strip())
        host = (parsed.hostname or "").lower().rstrip(".")
    except ValueError:
        return False

    if parsed.scheme not in {"http", "https"} or not host:
        return False
    if parsed.username or parsed.password:
        return False
    if host in {"localhost", "host.docker.internal"} or host.endswith(".local"):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_private or address.is_loopback or address.is_link_local


def validate_llm_route(provider_id: str, model_name: str, base_url: str) -> None:
    """Reject every LLM route except OpenRouter's explicit free tier or local Ollama."""
    provider = str(provider_id or "").strip().lower()
    model = str(model_name or "").strip()
    if provider not in ALLOWED_LLM_PROVIDERS:
        raise ValueError(
            "Solo Stack free-only policy blocked this LLM provider. "
            "Use an OpenRouter model ending in :free or a local Ollama server."
        )

    if provider == "openrouter":
        try:
            parsed = urlsplit(str(base_url or "").strip())
        except ValueError as exc:
            raise ValueError("OpenRouter base URL is invalid under the free-only policy.") from exc
        if (
            parsed.scheme != "https"
            or (parsed.hostname or "").lower() != "openrouter.ai"
            or not model.lower().endswith(":free")
        ):
            raise ValueError(
                "Solo Stack free-only policy requires the official OpenRouter endpoint "
                "and a model whose identifier ends in :free."
            )
        return

    if not _is_private_runtime_url(base_url):
        raise ValueError(
            "Solo Stack free-only policy permits Ollama only on a local/private network "
            "endpoint; public remote endpoints are blocked."
        )


def validate_video_source(source: str) -> None:
    """Allow only local material and free stock retrieval in production jobs."""
    normalized = str(source or "").strip().lower()
    if normalized not in ALLOWED_VIDEO_SOURCES:
        raise ValueError(
            "Solo Stack free-only policy blocked this video source. "
            "Use free_multi, Pexels, Pixabay, Coverr or local uploads."
        )


def is_free_edge_voice(voice_name: str) -> bool:
    """Recognize Edge TTS preset voices without accepting arbitrary provider IDs."""
    name = str(voice_name or "").strip()
    if ":" in name:
        return False
    name = name.removesuffix("-Female").removesuffix("-Male")
    return bool(
        re.fullmatch(
            r"[a-z]{2}-[A-Z]{2}-[A-Za-z0-9]+(?:Multilingual)?Neural",
            name,
        )
    )


def is_local_runtime_url(value: str) -> bool:
    """Return whether a service URL is restricted to a local/private runtime."""
    return _is_private_runtime_url(value)


def validate_tts_voice(voice_name: str, *, kokoro_base_url: str = "") -> None:
    """Allow free Edge TTS or self-hosted Kokoro; reject paid remote TTS providers."""
    normalized = str(voice_name or "").strip().lower()
    if normalized in {"none", "no_voice", "no-voice", "silent"}:
        return
    if normalized.startswith("kokoro:"):
        voice_id = str(voice_name).split(":", 1)[1].strip()
        if not voice_id or not is_local_runtime_url(kokoro_base_url):
            raise ValueError(
                "Solo Stack free-only policy allows Kokoro only through a "
                "self-hosted local/private endpoint."
            )
        return
    if not is_free_edge_voice(voice_name):
        raise ValueError(
            "Solo Stack free-only policy allows Edge TTS presets or self-hosted "
            "local Kokoro only. Paid or unverified remote TTS providers are blocked."
        )

def validate_bgm_source(source: str | None) -> None:
    """Allow only local/preset/user-uploaded background audio."""
    normalized = str(source or "").strip().lower()
    if normalized not in ALLOWED_BGM_SOURCES:
        raise ValueError(
            "Solo Stack free-only policy blocks paid AI music providers. "
            "Use random, preset, custom-uploaded or no background music."
        )


def validate_publish_platforms(platforms: list[str] | tuple[str, ...]) -> None:
    """Restrict Upload-Post publishing to networks available on its free plan."""
    requested = {str(platform or "").strip().lower() for platform in platforms}
    blocked = sorted(platform for platform in requested if platform and platform not in ALLOWED_PUBLISH_PLATFORMS)
    if blocked:
        raise ValueError(
            "Solo Stack free-only publishing supports YouTube and Instagram only. "
            f"Blocked platforms: {', '.join(blocked)}."
        )
