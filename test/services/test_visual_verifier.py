import json
import unittest
from unittest.mock import MagicMock
from unittest.mock import patch

from app.services import visual_verifier


class TestVisualVerifier(unittest.TestCase):
    def test_verifier_requires_explicit_opt_in_and_model(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertFalse(visual_verifier.verifier_configured())
        with patch.dict("os.environ", {"SOLO_STACK_VISION_VERIFY": "1"}, clear=True):
            self.assertFalse(visual_verifier.verifier_configured())
        with patch.dict("os.environ", {
            "SOLO_STACK_VISION_VERIFY": "true",
            "SOLO_STACK_VISION_MODEL": "llava",
            "SOLO_STACK_VISION_BASE_URL": "http://localhost:11434/v1",
            "SOLO_STACK_VISION_API_KEY": "ollama",
        }, clear=True):
            self.assertTrue(visual_verifier.verifier_configured())

    def test_rejects_mismatch_and_low_confidence(self):
        mismatch = visual_verifier._parse_verdict(json.dumps({
            "matches_scene": False, "match_score": 0.99,
            "rationale": "Only generic office footage.",
        }), "test-model", 0.65)
        low_score = visual_verifier._parse_verdict(json.dumps({
            "matches_scene": True, "match_score": 0.4,
            "rationale": "Possibly relevant.",
        }), "test-model", 0.65)
        self.assertFalse(mismatch.accepted)
        self.assertFalse(low_score.accepted)

    def test_accepts_strong_match_and_sanitizes_authenticity_hint(self):
        result = visual_verifier._parse_verdict(json.dumps({
            "matches_scene": True,
            "match_score": 0.91,
            "rationale": "Frames show a robotic arm performing assembly.",
            "observed_subjects": ["industrial robot", "assembly line"],
            "authenticity_hint": "real_footage",
        }), "local-vision", 0.65)
        self.assertTrue(result.accepted)
        self.assertEqual(result.authenticity_hint, "real_footage")
        self.assertEqual(result.observed_subjects[0], "industrial robot")

    def test_boolean_confidence_is_rejected(self):
        result = visual_verifier._parse_verdict(json.dumps({
            "matches_scene": True, "match_score": True,
        }), "local-vision", 0.65)
        self.assertFalse(result.accepted)
        self.assertEqual(result.score, 0.0)

    def test_non_finite_confidence_is_rejected(self):
        for value in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=value):
                result = visual_verifier._parse_verdict(json.dumps({
                    "matches_scene": True, "match_score": value,
                }), "local-vision", 0.65)
                self.assertFalse(result.accepted)
                self.assertEqual(result.score, 0.0)

    def test_numeric_string_confidence_is_rejected(self):
        result = visual_verifier._parse_verdict(json.dumps({
            "matches_scene": True, "match_score": "0.99",
        }), "local-vision", 0.65)
        self.assertFalse(result.accepted)
        self.assertEqual(result.score, 0.0)

    def test_out_of_range_confidence_is_rejected_not_clamped(self):
        for value in (-0.01, 1.01):
            with self.subTest(value=value):
                result = visual_verifier._parse_verdict(json.dumps({
                    "matches_scene": True, "match_score": value,
                }), "local-vision", 0.65)
                self.assertFalse(result.accepted)
                self.assertEqual(result.score, 0.0)

    def test_extremely_large_integer_confidence_is_rejected_without_overflow(self):
        result = visual_verifier._parse_verdict(
            json.dumps({"matches_scene": True, "match_score": 10 ** 400}),
            "local-vision",
            0.65,
        )
        self.assertFalse(result.accepted)
        self.assertEqual(result.score, 0.0)

    def test_extremely_large_threshold_is_rejected_without_overflow(self):
        result = visual_verifier._parse_verdict(
            json.dumps({"matches_scene": True, "match_score": 0.99}),
            "local-vision",
            10 ** 400,
        )
        self.assertFalse(result.accepted)
        self.assertEqual(result.score, 0.0)

    def test_invalid_threshold_and_empty_scene_are_rejected_before_endpoint_call(self):
        with patch.dict("os.environ", {
            "SOLO_STACK_VISION_VERIFY": "1",
            "SOLO_STACK_VISION_MODEL": "llava",
            "SOLO_STACK_VISION_BASE_URL": "http://localhost:11434/v1",
            "SOLO_STACK_VISION_API_KEY": "ollama",
        }):
            with self.assertRaisesRegex(ValueError, "non-empty scene"):
                visual_verifier.verify_image_scene("/does/not/matter.png", "  ")
            with self.assertRaisesRegex(ValueError, "between 0 and 1"):
                visual_verifier.verify_image_scene(
                    "/does/not/matter.png", "robotic surgery", min_score=float("nan")
                )

    def test_scene_match_flag_must_be_boolean_true(self):
        for value in ("true", 1, {"yes": True}, None):
            with self.subTest(value=value):
                result = visual_verifier._parse_verdict(json.dumps({
                    "matches_scene": value, "match_score": 0.99,
                }), "local-vision", 0.65)
                self.assertFalse(result.accepted)

    def test_invalid_json_fails_closed(self):
        result = visual_verifier._parse_verdict("not json", "local-vision", 0.65)
        self.assertFalse(result.accepted)
        self.assertEqual(result.score, 0.0)

    def test_json_array_is_rejected_as_invalid_verdict_shape(self):
        result = visual_verifier._parse_verdict("[1, 2, 3]", "local-vision", 0.65)
        self.assertFalse(result.accepted)
        self.assertEqual(result.score, 0.0)

    def test_untrusted_authenticity_claim_becomes_unknown(self):
        result = visual_verifier._parse_verdict(json.dumps({
            "matches_scene": True, "match_score": 0.9,
            "authenticity_hint": "definitely_real_verified",
        }), "local-vision", 0.65)
        self.assertEqual(result.authenticity_hint, "unknown")


    def test_image_encoder_bounds_and_encodes_local_image(self):
        from PIL import Image
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "scene.png"
            Image.new("RGB", (1600, 900), (20, 40, 60)).save(path)
            encoded = visual_verifier._encode_image_file(str(path))
        self.assertTrue(encoded)
        self.assertLess(len(encoded), 20000)

    @patch.object(visual_verifier, "_vision_settings", return_value={
        "provider_id": "openrouter",
        "base_url": "https://openrouter.ai/api/v1",
        "api_key": "test-key",
        "model": "nvidia/nemotron-3.5-super-vl:free",
    })
    @patch("app.services.visual_verifier.OpenAI")
    def test_openrouter_vision_request_has_zero_price_cap(
        self, mock_openai, _settings
    ):
        create = mock_openai.return_value.chat.completions.create
        create.return_value.choices[0].message.content = (
            '{"matches_scene":true,"match_score":0.99,"rationale":"relevant",'
            '"observed_subjects":["software interface"],'
            '"authenticity_hint":"screen_recording"}'
        )
        with patch.dict("os.environ", {"SOLO_STACK_VISION_VERIFY": "1"}):
            result = visual_verifier._request_scene_verdict(
                ["c2FtcGxl"],
                "A genuine software pricing page",
                min_score=0.65,
            )
        self.assertTrue(result.accepted)
        request = create.call_args.kwargs
        provider_policy = request["extra_body"]["provider"]
        self.assertFalse(provider_policy["allow_fallbacks"])
        self.assertEqual(
            provider_policy["max_price"],
            {"prompt": 0, "completion": 0},
        )

    def test_image_scene_uses_configured_local_verifier(self):
        from PIL import Image
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "scene.png"
            Image.new("RGB", (320, 180), (20, 40, 60)).save(path)
            expected = visual_verifier.VisualMatch(
                True, 0.9, "Image depicts the requested scene.", verifier="local-vision"
            )
            with patch.dict("os.environ", {
                "SOLO_STACK_VISION_VERIFY": "1",
                "SOLO_STACK_VISION_MODEL": "local-vision",
            "SOLO_STACK_VISION_BASE_URL": "http://localhost:11434/v1",
            "SOLO_STACK_VISION_API_KEY": "ollama",
            }, clear=True), patch.object(
                visual_verifier, "_request_scene_verdict", return_value=expected
            ) as request:
                result = visual_verifier.verify_image_scene(str(path), "robotic arm assembly")
        self.assertTrue(result.accepted)
        request.assert_called_once()
        self.assertEqual(request.call_args.args[1], "robotic arm assembly")

    def test_review_context_is_included_in_the_vision_prompt(self):
        client = MagicMock()
        client.chat.completions.create.return_value.choices[0].message.content = json.dumps({
            "matches_scene": True,
            "match_score": 0.9,
            "rationale": "Relevant footage.",
        })
        with patch.dict("os.environ", {
            "SOLO_STACK_VISION_VERIFY": "1",
            "SOLO_STACK_VISION_MODEL": "local-vision",
            "SOLO_STACK_VISION_BASE_URL": "http://localhost:11434/v1",
            "SOLO_STACK_VISION_API_KEY": "ollama",
        }, clear=True), patch.object(
            visual_verifier, "OpenAI", return_value=client
        ):
            result = visual_verifier._request_scene_verdict(
                ["encoded-frame"],
                "robot assembling a device",
                min_score=0.65,
                review_context="Check that the transition does not obscure the subject.",
            )

        self.assertTrue(result.accepted)
        prompt = client.chat.completions.create.call_args.kwargs["messages"][0]["content"][0]["text"]
        self.assertIn(
            "ADDITIONAL REVIEW CONTEXT: Check that the transition does not obscure the subject.",
            prompt,
        )

    def test_video_segment_rejects_non_finite_bounds_before_opening_video(self):
        invalid_bounds = (
            (float("nan"), 1.0),
            (0.0, float("nan")),
            (float("inf"), 2.0),
            (0.0, float("inf")),
            (float("-inf"), 1.0),
            (10 ** 400, 10 ** 401),
            (0, 10 ** 400),
        )
        with patch.dict("os.environ", {
            "SOLO_STACK_VISION_VERIFY": "1",
            "SOLO_STACK_VISION_MODEL": "local-vision",
            "SOLO_STACK_VISION_BASE_URL": "http://localhost:11434/v1",
            "SOLO_STACK_VISION_API_KEY": "ollama",
        }, clear=True), patch.object(
            visual_verifier, "VideoFileClip"
        ) as video_clip:
            for start, end in invalid_bounds:
                with self.subTest(start=start, end=end):
                    with self.assertRaisesRegex(ValueError, "positive increasing range"):
                        visual_verifier.verify_video_segment(
                            "/does/not/matter.mp4",
                            "robot assembling a device",
                            start,
                            end,
                        )
        video_clip.assert_not_called()

    def test_image_scene_rejects_unreadable_image(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "broken.png"
            path.write_bytes(b"not an image")
            with patch.dict("os.environ", {
                "SOLO_STACK_VISION_VERIFY": "1",
                "SOLO_STACK_VISION_MODEL": "local-vision",
            "SOLO_STACK_VISION_BASE_URL": "http://localhost:11434/v1",
            "SOLO_STACK_VISION_API_KEY": "ollama",
            }, clear=True):
                result = visual_verifier.verify_image_scene(str(path), "specific scene")
        self.assertFalse(result.accepted)
        self.assertEqual(result.score, 0.0)


    def test_image_decode_failure_uses_configured_model_without_model_environment_variable(self):
        settings = {
            "openrouter_api_key": "test-key",
            "openrouter_base_url": "https://openrouter.ai/api/v1",
            "openrouter_vision_model": "nvidia/nemotron-3.5-super-vl:free",
        }
        with (
            patch.dict("os.environ", {"SOLO_STACK_VISION_VERIFY": "1"}, clear=True),
            patch.dict(visual_verifier.config.app, settings, clear=True),
            patch.object(visual_verifier, "_encode_image_file", side_effect=OSError("broken image")),
        ):
            result = visual_verifier.verify_image_scene("/broken/image.png", "software pricing page")

        self.assertFalse(result.accepted)
        self.assertEqual(result.verifier, "nvidia/nemotron-3.5-super-vl:free")

    def test_empty_video_segment_uses_configured_model_without_model_environment_variable(self):
        settings = {
            "openrouter_api_key": "test-key",
            "openrouter_base_url": "https://openrouter.ai/api/v1",
            "openrouter_vision_model": "nvidia/nemotron-3.5-super-vl:free",
        }

        class EmptySegmentClip:
            duration = 2.0

            def close(self):
                return None

        with (
            patch.dict("os.environ", {"SOLO_STACK_VISION_VERIFY": "1"}, clear=True),
            patch.dict(visual_verifier.config.app, settings, clear=True),
            patch.object(visual_verifier, "VideoFileClip", return_value=EmptySegmentClip()),
        ):
            result = visual_verifier.verify_video_segment(
                "/unused/final.mp4", "software pricing page", 1.99, 2.0
            )

        self.assertFalse(result.accepted)
        self.assertEqual(result.verifier, "nvidia/nemotron-3.5-super-vl:free")

    def test_video_scene_uses_shared_scene_verification_request(self):
        expected = visual_verifier.VisualMatch(
            True, 0.9, "Frames depict the requested scene.", verifier="local-vision"
        )
        with patch.dict("os.environ", {
            "SOLO_STACK_VISION_VERIFY": "1",
            "SOLO_STACK_VISION_MODEL": "local-vision",
            "SOLO_STACK_VISION_BASE_URL": "http://localhost:11434/v1",
            "SOLO_STACK_VISION_API_KEY": "ollama",
        }, clear=True), patch.object(
            visual_verifier, "_sample_video_frames", return_value=["encoded-frame"]
        ), patch.object(
            visual_verifier, "_request_scene_verdict", return_value=expected
        ) as request:
            result = visual_verifier.verify_video_scene(
                "/tmp/retrieved.mp4", "robotic arm assembling a device"
            )

        self.assertIs(result, expected)
        request.assert_called_once()
        self.assertEqual(request.call_args.args[0], ["encoded-frame"])
        self.assertEqual(
            request.call_args.args[1], "robotic arm assembling a device"
        )
        self.assertIn("retrieved stock video", request.call_args.kwargs["review_context"])



if __name__ == "__main__":
    unittest.main()
