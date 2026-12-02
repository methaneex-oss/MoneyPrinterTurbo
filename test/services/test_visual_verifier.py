import json
import unittest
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


if __name__ == "__main__":
    unittest.main()
