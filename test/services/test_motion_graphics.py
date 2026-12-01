import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from moviepy import ImageClip
import numpy as np

from app.services.motion_graphics import (
    add_scene_motion_graphics, clean_scene_title, render_scene_card, _scene_motif, _title_reveal_stages
)


class TestPresenterFreeMotionGraphics(unittest.TestCase):
    def test_scene_title_is_cleaned_and_uppercase(self):
        self.assertEqual(
            clean_scene_title("client_brief_2026_01.mp4"),
            "CLIENT BRIEF",
        )

    def test_empty_or_generic_source_has_fallback_title(self):
        self.assertEqual(clean_scene_title(""), "VISUAL STORY")
        self.assertEqual(clean_scene_title("clip.mp4"), "VISUAL STORY")
        self.assertEqual(clean_scene_title("video_1.mp4"), "VISUAL STORY")
        self.assertEqual(clean_scene_title("download_123456.mp4"), "VISUAL STORY")
        self.assertEqual(clean_scene_title("pexels_987654.mp4"), "VISUAL STORY")
        self.assertEqual(clean_scene_title("abcdef1234567890abcdef.mp4"), "VISUAL STORY")

    def test_scene_card_is_transparent_canvas_at_requested_size(self):
        card = render_scene_card("WORKFLOW OVERVIEW", 720, 1280)
        self.assertEqual(card.size, (720, 1280))
        self.assertEqual(card.mode, "RGBA")
        self.assertGreater(card.getbbox()[2], 0)
        self.assertGreater(card.getbbox()[3], 0)

    def test_scene_card_handles_wide_landscape_output(self):
        card = render_scene_card("A VERY LONG SCENE LABEL FOR A VIDEO", 1920, 1080)
        self.assertEqual(card.size, (1920, 1080))
        self.assertEqual(card.mode, "RGBA")

    def test_motion_graphics_composes_with_clip_and_keeps_duration(self):
        base = ImageClip(np.full((96, 64, 3), 35, dtype=np.uint8)).with_duration(0.8)
        self.addCleanup(base.close)
        result = add_scene_motion_graphics(base, "client_workflow.mp4")
        self.addCleanup(result.close)
        self.assertEqual(result.size, base.size)
        self.assertEqual(result.duration, base.duration)
        frame = result.get_frame(0.4)
        self.assertEqual(frame.shape, (96, 64, 3))
        self.assertGreater(np.abs(frame.astype(int) - base.get_frame(0.4).astype(int)).max(), 0)

    def test_scene_motif_selection_uses_title_keywords(self):
        cases = {
            "workflow steps": "process",
            "compare tools": "compare",
            "product timeline": "timeline",
            "quality review": "checklist",
            "data metrics": "bars",
            "client story": "spark",
        }
        for title, expected in cases.items():
            with self.subTest(title=title):
                self.assertEqual(_scene_motif(title), expected)

    def test_title_reveal_progressively_adds_words(self):
        self.assertEqual(
            _title_reveal_stages("BUILD BETTER CLIENT WORKFLOWS"),
            ["BUILD", "BUILD BETTER", "BUILD BETTER CLIENT", "BUILD BETTER CLIENT WORKFLOWS"],
        )
        self.assertEqual(_title_reveal_stages(""), ["VISUAL STORY"])

    def test_overlay_disappears_after_display_window(self):
        base = ImageClip(np.full((120, 80, 3), 42, dtype=np.uint8)).with_duration(3.0)
        self.addCleanup(base.close)
        result = add_scene_motion_graphics(base, "review_checklist.mp4", display_seconds=0.6)
        self.addCleanup(result.close)
        np.testing.assert_array_equal(result.get_frame(1.0), base.get_frame(1.0))

    def test_motif_progress_changes_rendered_frame(self):
        early = render_scene_card("", 720, 1280, motif_title="workflow", motif_progress=0.0)
        late = render_scene_card("", 720, 1280, motif_title="workflow", motif_progress=1.0)
        self.assertNotEqual(early.tobytes(), late.tobytes())


if __name__ == "__main__":
    unittest.main()
