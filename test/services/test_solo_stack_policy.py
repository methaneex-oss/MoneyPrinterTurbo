import unittest

from app.services import solo_stack_policy as policy


class TestSoloStackPolicy(unittest.TestCase):
    def test_openrouter_explicit_free_model_is_allowed(self):
        policy.validate_llm_route(
            "openrouter",
            "nvidia/nemotron-3.5-super-vl:free",
            "https://openrouter.ai/api/v1",
        )

    def test_openrouter_paid_or_custom_route_is_blocked(self):
        with self.assertRaisesRegex(ValueError, "ends in :free"):
            policy.validate_llm_route(
                "openrouter",
                "openai/gpt-5.5",
                "https://openrouter.ai/api/v1",
            )
        with self.assertRaisesRegex(ValueError, "official OpenRouter endpoint"):
            policy.validate_llm_route(
                "openrouter",
                "nvidia/nemotron-3.5-super-vl:free",
                "https://api.example.com/v1",
            )

    def test_non_allowlisted_llm_provider_is_blocked(self):
        with self.assertRaisesRegex(ValueError, "blocked this LLM provider"):
            policy.validate_llm_route(
                "openai",
                "gpt-5.5",
                "https://api.openai.com/v1",
            )

    def test_ollama_requires_local_or_private_endpoint(self):
        policy.validate_llm_route(
            "ollama",
            "qwen3:4b",
            "http://127.0.0.1:11434/v1",
        )
        policy.validate_llm_route(
            "ollama",
            "qwen3:4b",
            "http://192.168.1.20:11434/v1",
        )
        with self.assertRaisesRegex(ValueError, "local/private network"):
            policy.validate_llm_route(
                "ollama",
                "qwen3:4b",
                "https://public-ollama.example.com/v1",
            )

    def test_only_free_or_local_video_sources_are_allowed(self):
        for source in ("free_multi", "local", "pexels", "pixabay", "coverr"):
            with self.subTest(source=source):
                policy.validate_video_source(source)
        for source in ("wavespeed", "aigei", "metaso_minimax", "codex_image"):
            with self.subTest(source=source):
                with self.assertRaisesRegex(ValueError, "blocked this video source"):
                    policy.validate_video_source(source)

    def test_paid_music_generation_is_blocked(self):
        for source in ("", "random", "preset", "custom"):
            with self.subTest(source=source):
                policy.validate_bgm_source(source)
        with self.assertRaisesRegex(ValueError, "blocks paid AI music"):
            policy.validate_bgm_source("elevenlabs")

    def test_free_publishing_destinations_are_limited_to_youtube_and_instagram(self):
        policy.validate_publish_platforms(["youtube", "instagram"])
        with self.assertRaisesRegex(ValueError, "YouTube and Instagram only"):
            policy.validate_publish_platforms(["tiktok", "instagram"])

    def test_only_edge_tts_presets_are_allowed(self):
        self.assertTrue(policy.is_free_edge_voice("en-US-AriaNeural-Female"))
        self.assertTrue(policy.is_free_edge_voice("en-US-AndrewMultilingualNeural-Male"))
        policy.validate_tts_voice("en-US-AriaNeural-Female")
        policy.validate_tts_voice("silent")
        with self.assertRaisesRegex(ValueError, "Edge TTS preset voices only"):
            policy.validate_tts_voice("elevenlabs:Rachel")
        with self.assertRaisesRegex(ValueError, "Edge TTS preset voices only"):
            policy.validate_tts_voice("gemini:Kore-Female")

    def test_self_hosted_kokoro_is_allowed_only_on_local_or_private_endpoints(self):
        policy.validate_tts_voice(
            "kokoro:am_michael",
            kokoro_base_url="http://127.0.0.1:8880/v1",
        )
        policy.validate_tts_voice(
            "kokoro:am_michael",
            kokoro_base_url="http://192.168.1.20:8880/v1",
        )
        self.assertTrue(policy.is_local_runtime_url("http://127.0.0.1:8880/v1"))
        self.assertFalse(policy.is_local_runtime_url("https://api.example.com/v1"))
        with self.assertRaisesRegex(ValueError, "local/private endpoint"):
            policy.validate_tts_voice(
                "kokoro:am_michael",
                kokoro_base_url="https://api.example.com/v1",
            )
        with self.assertRaisesRegex(ValueError, "local/private endpoint"):
            policy.validate_tts_voice("kokoro:am_michael", kokoro_base_url="")

    def test_standard_moneyprinterturbo_defaults_are_preserved(self):
        from app.models.llm_provider import DEFAULT_LLM_PROVIDER_ID
        from app.models.schema import DEFAULT_REQUEST_VOICE_NAME, VideoParams, VideoTermsParams

        params = VideoParams(video_subject="")
        self.assertEqual(DEFAULT_LLM_PROVIDER_ID, "moonshot")
        self.assertEqual(params.video_source, "pexels")
        self.assertFalse(params.match_materials_to_script)
        self.assertFalse(VideoTermsParams.match_materials_to_script)
        self.assertEqual(params.voice_name, "")
        self.assertEqual(
            DEFAULT_REQUEST_VOICE_NAME,
            "zh-CN-XiaoxiaoNeural-Female",
        )


if __name__ == "__main__":
    unittest.main()
