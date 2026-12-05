import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.services.video import (
    RequiredPresenterOverlayError,
    _apply_required_presenter_overlay,
    _require_presenter_scene_indices,
    _select_presenter_scene_indices,
)
from app.services.solo_stack_director import plan_performance


class TestPresenterStoryBeatSelection(unittest.TestCase):
    def test_enabled_presenter_fails_when_scene_labels_are_missing(self):
        items = [SimpleNamespace(source_file_path="/media/unlabelled.mp4")]
        with self.assertRaisesRegex(
            RequiredPresenterOverlayError, "no scene-labelled material groups"
        ):
            _require_presenter_scene_indices(items, {})

    def test_required_presenter_overlay_rejects_a_silent_noop(self):
        clip = object()
        for result in (clip, None):
            with patch(
                "app.services.solo_stack_presenter.add_presenter_overlay",
                return_value=result,
            ):
                with self.assertRaisesRegex(
                    RequiredPresenterOverlayError, "overlay was not applied"
                ):
                    _apply_required_presenter_overlay(clip)

    def test_required_presenter_overlay_propagates_render_failures(self):
        clip = object()
        with patch(
            "app.services.solo_stack_presenter.add_presenter_overlay",
            side_effect=ValueError("render failed"),
        ):
            with self.assertRaises(RequiredPresenterOverlayError) as raised:
                _apply_required_presenter_overlay(clip)
        self.assertIsInstance(raised.exception.__cause__, ValueError)

    def test_presenter_is_limited_to_hook_verdict_and_cta_scene_beats(self):
        items = [
            SimpleNamespace(source_file_path=f"/media/scene-{index}.mp4")
            for index in range(5)
        ]
        source_groups = {
            item.source_file_path: f"scene {index}"
            for index, item in enumerate(items)
        }

        self.assertEqual(
            _select_presenter_scene_indices(items, source_groups),
            {0, 3, 4},
        )

    def test_presenter_scene_selection_deduplicates_reused_source_clips(self):
        items = [
            SimpleNamespace(source_file_path="/media/hook.mp4"),
            SimpleNamespace(source_file_path="/media/hook.mp4"),
            SimpleNamespace(source_file_path="/media/body.mp4"),
            SimpleNamespace(source_file_path="/media/verdict.mp4"),
            SimpleNamespace(source_file_path="/media/cta.mp4"),
            SimpleNamespace(source_file_path="/media/cta.mp4"),
        ]
        source_groups = {
            "/media/hook.mp4": "Hook",
            "/media/body.mp4": "Evidence",
            "/media/verdict.mp4": "Verdict",
            "/media/cta.mp4": "Call to action",
        }

        self.assertEqual(
            _select_presenter_scene_indices(items, source_groups),
            {0, 3, 4},
        )

    def test_presenter_scene_selection_deduplicates_repeated_scene_labels(self):
        items = [
            SimpleNamespace(source_file_path=f"/media/{name}.mp4")
            for name in ("hook", "evidence", "verdict", "cta-a", "cta-b")
        ]
        source_groups = {
            "/media/hook.mp4": "Hook",
            "/media/evidence.mp4": "Evidence",
            "/media/verdict.mp4": "Verdict",
            "/media/cta-a.mp4": "Call to action",
            "/media/cta-b.mp4": "  call   TO action  ",
        }

        self.assertEqual(
            _select_presenter_scene_indices(items, source_groups),
            {0, 2, 3},
        )

    def test_presenter_wardrobe_varies_by_topic_but_is_deterministic(self):
        software = plan_performance(
            "This software saves time for a freelancer.", "AI software for freelancers"
        )
        design = plan_performance(
            "This design tool changes the visual workflow.", "Creative design software"
        )
        studio = plan_performance(
            "Record a useful video for your channel.",
            "YouTube creator studio workflow",
        )
        repeated_software = plan_performance(
            "This software saves time for a freelancer.", "AI software for freelancers"
        )

        self.assertEqual(software["wardrobe"], "smart")
        self.assertEqual(design["wardrobe"], "creative")
        self.assertEqual(studio["wardrobe"], "studio")
        self.assertEqual(repeated_software["wardrobe"], software["wardrobe"])
        self.assertEqual(
            len({software["wardrobe"], design["wardrobe"], studio["wardrobe"]}),
            3,
        )

    def test_neutral_scene_inherits_episode_wardrobe(self):
        episode = plan_performance(
            "This helps freelancers manage clients and pricing.",
            "Business software for freelancers",
        )
        scene = plan_scene_performance("Hook", 0, episode)
        self.assertEqual(episode["wardrobe"], "smart")
        self.assertEqual(scene["wardrobe"], "smart")

    def test_presenter_scene_selection_handles_one_or_two_available_scenes(self):
        one = [SimpleNamespace(source_file_path="/media/one.mp4")]
        two = [
            SimpleNamespace(source_file_path="/media/one.mp4"),
            SimpleNamespace(source_file_path="/media/two.mp4"),
        ]

        self.assertEqual(
            _select_presenter_scene_indices(one, {"/media/one.mp4": "Hook"}),
            {0},
        )
        self.assertEqual(
            _select_presenter_scene_indices(
                two,
                {"/media/one.mp4": "Hook", "/media/two.mp4": "CTA"},
            ),
            {0, 1},
        )
        self.assertEqual(_select_presenter_scene_indices(two, {}), set())


if __name__ == "__main__":
    unittest.main()
