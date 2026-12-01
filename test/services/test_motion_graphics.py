import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.services.motion_graphics import clean_scene_title, render_scene_card


class TestPresenterFreeMotionGraphics(unittest.TestCase):
    def test_scene_title_is_cleaned_and_uppercase(self):
        self.assertEqual(
            clean_scene_title("client_brief_2026_01.mp4"),
            "CLIENT BRIEF",
        )

    def test_empty_or_generic_source_has_fallback_title(self):
        self.assertEqual(clean_scene_title(""), "VISUAL STORY")
        self.assertEqual(clean_scene_title("clip.mp4"), "VISUAL STORY")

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


if __name__ == "__main__":
    unittest.main()
