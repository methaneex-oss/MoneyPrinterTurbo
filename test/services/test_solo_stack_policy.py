from types import SimpleNamespace

from app.config import config
from app.services import solo_stack_policy as policy


def test_loopback_policy_accepts_custom_local_ports_and_rejects_remote_hosts():
    assert policy.is_loopback_http_url("http://127.0.0.1:43210/v1")
    assert policy.is_loopback_http_url("http://localhost:9999")
    assert not policy.is_loopback_http_url("https://127.0.0.1:8880")
    assert not policy.is_loopback_http_url("http://192.168.1.20:8880")
    assert not policy.is_loopback_http_url("http://user:pass@localhost:8880")


def test_free_only_llm_allows_openrouter_free_model_and_local_ollama():
    free_settings = {
        "llm_provider": "openrouter",
        "openrouter_model_name": "nvidia/nemotron-3.5-super-vl:free",
    }
    assert policy.llm_error(free_settings) is None

    local_settings = {
        "llm_provider": "ollama",
        "ollama_model_name": "qwen3:4b",
        "ollama_base_url": "http://127.0.0.1:11434/v1",
    }
    assert policy.llm_error(local_settings) is None


def test_free_only_llm_blocks_paid_or_unknown_provider_models():
    paid_settings = {
        "llm_provider": "openrouter",
        "openrouter_model_name": "openai/gpt-4.1",
    }
    assert policy.llm_error(paid_settings)

    custom_gateway = {
        "llm_provider": "openrouter",
        "openrouter_model_name": "nvidia/nemotron-3.5-super-vl:free",
        "openrouter_base_url": "https://gateway.example/v1",
    }
    assert policy.llm_error(custom_gateway)

    remote_ollama = {
        "llm_provider": "ollama",
        "ollama_model_name": "qwen3:4b",
        "ollama_base_url": "https://remote.example/v1",
    }
    assert policy.llm_error(remote_ollama)

    assert policy.llm_error({"llm_provider": "moonshot"})


def test_free_only_video_policy_allows_free_stock_and_local_sources():
    for source in ("local", "pexels", "pixabay", "coverr", "free_multi"):
        assert policy.video_error(SimpleNamespace(video_source=source), {}) is None


def test_free_only_video_policy_blocks_paid_sources_and_remote_image_api():
    assert policy.video_error(SimpleNamespace(video_source="wavespeed"), {})
    assert policy.video_error(SimpleNamespace(video_source="openai_image"), {})

    local_image = {
        "solo_stack_local_image_ready": True,
        "openai_image_base_url": "http://127.0.0.1:7777/v1",
    }
    assert policy.video_error(
        SimpleNamespace(video_source="openai_image"), local_image
    ) is None


def test_free_only_voice_policy_allows_edge_tts_and_uploaded_voiceover():
    edge = SimpleNamespace(
        voice_name="en-US-AriaNeural-Female",
        custom_audio_file="",
    )
    assert policy.voice_error(edge) is None

    uploaded = SimpleNamespace(
        voice_name="elevenlabs:paid-id:Paid Voice",
        custom_audio_file="/task/custom-audio.mp3",
    )
    assert policy.voice_error(uploaded) is None


def test_free_only_voice_policy_requires_local_servers_for_local_tts(monkeypatch):
    monkeypatch.setitem(config.kokoro, "base_url", "http://127.0.0.1:18880/v1")
    kokoro = SimpleNamespace(voice_name="kokoro:af_heart", custom_audio_file="")
    assert policy.voice_error(kokoro) is None

    monkeypatch.setitem(config.chatterbox, "base_url", "http://localhost:14123/v1")
    chatterbox = SimpleNamespace(voice_name="chatterbox:default-Female", custom_audio_file="")
    assert policy.voice_error(chatterbox) is None

    monkeypatch.setitem(config.voxcpm, "base_url", "https://api.modelbest.cn/v1")
    voxcpm = SimpleNamespace(voice_name="voxcpm:default", custom_audio_file="")
    assert policy.voice_error(voxcpm)


def test_free_only_voice_policy_blocks_paid_remote_tts_and_silent_output():
    paid = SimpleNamespace(voice_name="elevenlabs:voice-id:Voice", custom_audio_file="")
    silent = SimpleNamespace(voice_name="no-voice", custom_audio_file="")
    assert policy.voice_error(paid)
    assert policy.voice_error(silent)


def test_free_only_bgm_policy_blocks_external_music_only_when_enabled():
    assert policy.bgm_error(SimpleNamespace(bgm_type="elevenlabs", bgm_volume=0.2))
    assert policy.bgm_error(SimpleNamespace(bgm_type="sonilo", bgm_volume=0.2))
    assert policy.bgm_error(SimpleNamespace(bgm_type="elevenlabs", bgm_volume=0)) is None
    assert policy.bgm_error(SimpleNamespace(bgm_type="random", bgm_volume=0.2)) is None


def test_free_only_mode_defaults_to_existing_solo_stack_mode(monkeypatch):
    monkeypatch.setitem(config.app, "solo_stack_mode", True)
    monkeypatch.delitem(config.app, "solo_stack_free_only", raising=False)
    assert policy.enabled()
    monkeypatch.setitem(config.app, "solo_stack_free_only", False)
    assert policy.enabled()  # Solo Stack mode cannot disable its free-only guard.
    monkeypatch.setitem(config.app, "solo_stack_mode", False)
    assert not policy.enabled()
    monkeypatch.setitem(config.app, "solo_stack_free_only", True)
    assert policy.enabled()
