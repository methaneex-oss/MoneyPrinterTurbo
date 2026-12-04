import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from app.services.video import _write_scene_timeline_manifest


class TestSceneTimelineManifest(unittest.TestCase):
    def test_manifest_preserves_post_transition_order_and_clips_to_final_duration(self):
        with tempfile.TemporaryDirectory() as directory:
            output = str(Path(directory) / "combined.mp4")
            first = SimpleNamespace(duration=3.5, source_file_path="/tmp/first.mp4")
            second = SimpleNamespace(duration=4.0, source_file_path="/tmp/second.mp4")
            third = SimpleNamespace(duration=2.0, source_file_path="/tmp/third.mp4")
            manifest = _write_scene_timeline_manifest(
                output,
                [first, second, third],
                {
                    "/tmp/first.mp4": "first narration scene",
                    "/tmp/second.mp4": "second narration scene",
                    "/tmp/third.mp4": "third narration scene",
                },
                max_duration=6.0,
            )
            payload = json.loads(Path(manifest).read_text(encoding="utf-8"))
        self.assertEqual(payload["duration_seconds"], 6.0)
        self.assertEqual(len(payload["segments"]), 2)
        self.assertEqual(payload["segments"][0]["start_seconds"], 0.0)
        self.assertEqual(payload["segments"][0]["end_seconds"], 3.5)
        self.assertEqual(payload["segments"][1]["start_seconds"], 3.5)
        self.assertEqual(payload["segments"][1]["end_seconds"], 6.0)
        self.assertEqual(payload["segments"][1]["duration_seconds"], 2.5)
        self.assertEqual(payload["segments"][1]["scene"], "second narration scene")

    def test_manifest_does_not_create_timeline_for_zero_duration(self):
        with tempfile.TemporaryDirectory() as directory:
            output = str(Path(directory) / "combined.mp4")
            manifest = _write_scene_timeline_manifest(
                output, [SimpleNamespace(duration=2.0, source_file_path="/tmp/a.mp4")],
                {"/tmp/a.mp4": "scene"}, max_duration=0.0,
            )
            payload = json.loads(Path(manifest).read_text(encoding="utf-8"))
        self.assertEqual(payload["segments"], [])
        self.assertEqual(payload["duration_seconds"], 0.0)


if __name__ == "__main__":
    unittest.main()
