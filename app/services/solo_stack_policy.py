"""Fail-closed provider policy for Solo Stack's free-only operating mode."""
from __future__ import annotations

from urllib.parse import urlsplit

from app.config import config
from app.models.llm_provider import get_llm_provider
from app.services import voice


_FREE_VIDEO_SOURCES = {"local", "pexels", "pixabay", "coverr", "free_multi"}
_LOCAL_TTS_PROVIDERS = ("kokoro", "chatterbox", "voxcpm")


def enabled(settings: dict | None = None) -> bool:
    settings = settings if isinstance(settings, dict) else config.snapshot_config_with_pending(config.app)
    # Solo Stack mode itself activates the non-negotiable free-only guard.
    # An optional explicit free-only flag can also protect other workflows.
    return bool(settings.get("solo_stack_mode", False) or settings.get("solo_stack_free_only", False))


def is_loopback_http_url(value: str) -> bool:
    try:
        parsed = urlsplit(str(value or "").strip())
        _ = parsed.port
    except (TypeError, ValueError):
        return False
    return (
        parsed.scheme == "http"
        and parsed.hostname in {"127.0.0.1", "localhost", "::1"}
        and parsed.username is None
        and parsed.password is None
    )


def llm_error(settings: dict | None = None) -> str | None:
    """Allow only explicitly free OpenRouter models or local Ollama."""
    settings = settings if isinstance(settings, dict) else config.snapshot_config_with_pending(config.app)
    provider_id = str(settings.get("llm_provider") or "").strip().lower()
    provider = get_llm_provider(provider_id)
    if provider is None:
        return "Solo Stack free-only mode requires an approved free LLM provider."
    model_key = provider.config_key("model_name")
    configured_model = str(settings.get(model_key) or "").strip()
    model_name = str(provider.resolve_model_name(configured_model) or "").strip()
    base_url_key = provider.config_key("base_url")
    base_url = settings.get(base_url_key) or provider.default_base_url
    if provider_id == "openrouter" and model_name.lower().endswith(":free"):
        try:
            parsed = urlsplit(str(base_url or "").strip())
            official_openrouter_endpoint = (
                parsed.scheme == "https"
                and parsed.hostname == "openrouter.ai"
                and parsed.path.rstrip("/") == "/api/v1"
                and parsed.username is None
                and parsed.password is None
                and parsed.port in (None, 443)
            )
        except ValueError:
            official_openrouter_endpoint = False
        if official_openrouter_endpoint:
            return None
    if provider_id == "ollama" and is_loopback_http_url(base_url):
        return None
    return (
        "Solo Stack free-only mode allows only an OpenRouter model ending in "
        ":free or a local Ollama endpoint. No LLM request was sent."
    )


def video_error(params, settings: dict | None = None) -> str | None:
    """Reject paid video/image providers before their first request."""
    settings = settings if isinstance(settings, dict) else config.snapshot_config_with_pending(config.app)
    source = str(getattr(params, "video_source", "") or "").strip().lower()
    if source in _FREE_VIDEO_SOURCES:
        return None
    if source == "openai_image":
        base_url = settings.get("openai_image_base_url", "")
        if (
            bool(settings.get("solo_stack_local_image_ready", False))
            and is_loopback_http_url(base_url)
        ):
            return None
        return (
            "Solo Stack free-only mode allows the image provider only when it "
            "points to the verified local image server. No remote image request was sent."
        )
    return (
        f"Solo Stack free-only mode blocks video source '{source or '<empty>'}'. "
        "Use local media, Pexels, Pixabay, Coverr, free multi-source retrieval, "
        "or an explicitly configured local image server."
    )


def voice_error(params) -> str | None:
    """Allow free Edge TTS, local TTS servers, or operator-supplied audio."""
    if str(getattr(params, "custom_audio_file", "") or "").strip():
        return None
    name = voice.parse_voice_name(str(getattr(params, "voice_name", "") or ""))
    if voice.is_azure_v1_voice(name):
        # Edge TTS is the project's free Azure speech endpoint, not paid Azure v2.
        return None
    if voice.is_no_voice(name):
        return "Solo Stack requires narration or an operator-supplied voice recording."
    if voice.is_kokoro_voice(name):
        base_url = config.kokoro.get("base_url", "")
    elif voice.is_chatterbox_voice(name):
        base_url = config.chatterbox.get("base_url", "")
    elif voice.is_voxcpm_voice(name):
        base_url = config.voxcpm.get("base_url", "")
    else:
        return (
            "Solo Stack free-only mode blocks this external TTS provider. "
            "Use Edge TTS, a loopback-local Kokoro/Chatterbox/VoxCPM server, "
            "or upload your own narration."
        )
    if is_loopback_http_url(base_url):
        return None
    return (
        "Solo Stack free-only mode requires the selected Kokoro/Chatterbox/VoxCPM "
        "service to use a loopback-local URL. No external TTS request was sent."
    )


def bgm_error(params) -> str | None:
    """Block paid cloud music generation while retaining local/random BGM."""
    source = str(getattr(params, "bgm_type", "") or "").strip().lower()
    volume = getattr(params, "bgm_volume", 0)
    try:
        active = float(volume or 0) > 0
    except (TypeError, ValueError):
        active = False
    if active and source in {"elevenlabs", "sonilo"}:
        return (
            "Solo Stack free-only mode blocks external ElevenLabs/Sonilo music "
            "generation. Select local/random music or disable background music."
        )
    return None
