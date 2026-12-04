import unittest
from unittest.mock import patch

import numpy as np

from app.services import visual_verifier


class FakeClip:
    duration = 30.0

    def __init__(self):
        self.positions = []

    def get_frame(self, position):
        self.positions.append(position)
        return np.zeros((24, 24, 3), dtype=np.uint8)

    def close(self):
        pass


class TestFinalTimelineVisualVerification(unittest.TestCase):
    def test_verifies_frames_inside_exact_requested_segment(self):
        clip = FakeClip()
        expected = visual_verifier.VisualMatch(
            True, 0.93, "The final segment depicts the requested scene.",
            verifier="local-vision",
        )
        with patch.dict("os.environ", {
            "SOLO_STACK_VISION_VERIFY": "1",
            "SOLO_STACK_VISION_MODEL": "local-vision",
        }), patch.object(visual_verifier, "VideoFileClip", return_value=clip), patch.object(
            visual_verifier, "_request_scene_verdict", return_value=expected
        ) as request:
            result = visual_verifier.verify_video_segment(
                "/tmp/final.mp4", "robot arm assembling a device", 10.0, 20.0
            )
        self.assertTrue(result.accepted)
        self.assertEqual(clip.positions, [11.0, 12.5, 15.0, 17.5, 19.0])
        request.assert_called_once()
        self.assertEqual(len(request.call_args.args[0]), 5)
        self.assertEqual(request.call_args.args[1], "robot arm assembling a device")

    def test_rejects_segment_outside_final_video(self):
        clip = FakeClip()
        with patch.dict("os.environ", {
            "SOLO_STACK_VISION_VERIFY": "1",
            "SOLO_STACK_VISION_MODEL": "local-vision",
        }), patch.object(visual_verifier, "VideoFileClip", return_value=clip):
            with self.assertRaisesRegex(ValueError, "extends beyond"):
                visual_verifier.verify_video_segment(
                    "/tmp/final.mp4", "robot arm assembly", 25.0, 31.0
                )
        self.assertEqual(clip.positions, [])

    def test_rejects_empty_or_reversed_segment_bounds(self):
        with patch.dict("os.environ", {
            "SOLO_STACK_VISION_VERIFY": "1",
            "SOLO_STACK_VISION_MODEL": "local-vision",
        }), patch.object(visual_verifier, "VideoFileClip") as video:
            with self.assertRaisesRegex(ValueError, "positive increasing"):
                visual_verifier.verify_video_segment(
                    "/tmp/final.mp4", "robot arm assembly", 5.0, 5.0
                )
        video.assert_not_called()


if __name__ == "__main__":
    unittest.main()
