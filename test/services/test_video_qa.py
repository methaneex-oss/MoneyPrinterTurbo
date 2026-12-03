import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.services import video_qa


class TestVideoQA(unittest.TestCase):
    def test_parse_srt_timeline_accepts_chronological_cues(self):
        with tempfile.TemporaryDirectory() as directory:
            subtitle = Path(directory) / "captions.srt"
            subtitle.write_text(
                "1\n00:00:00,000 --> 00:00:01,200\nHello\n\n"
                "2\n00:00:01,300 --> 00:00:02,000\nWorld\n",
                encoding="utf-8",
            )
            self.assertEqual(
                video_qa.parse_srt_timeline(str(subtitle)),
                [(0.0, 1.2), (1.3, 2.0)],
            )

    def test_parse_srt_timeline_rejects_reversed_or_overlapping_cues(self):
        with tempfile.TemporaryDirectory() as directory:
            subtitle = Path(directory) / "captions.srt"
            subtitle.write_text(
                "1\n00:00:01,000 --> 00:00:02,000\nOne\n\n"
                "2\n00:00:01,500 --> 00:00:03,000\nTwo\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "chronological"):
                video_qa.parse_srt_timeline(str(subtitle))

    def test_missing_or_empty_output_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            report = video_qa.inspect_rendered_video(str(Path(directory) / "missing.mp4"))
        self.assertFalse(report.passed)
        self.assertIn("rendered video is missing or empty", report.errors)

    def test_rendered_mp4_checks_streams_duration_resolution_and_subtitles(self):
        with tempfile.TemporaryDirectory() as directory:
            mp4 = Path(directory) / "final.mp4"
            mp4.write_bytes(b"fake-mp4")
            srt = Path(directory) / "captions.srt"
            srt.write_text(
                "1\n00:00:00,000 --> 00:00:04,500\nNarration\n",
                encoding="utf-8",
            )
            metadata = {
                "format": {"duration": "5.1", "format_name": "mov,mp4"},
                "streams": [
                    {"codec_type": "video", "codec_name": "h264", "width": 1080, "height": 1920},
                    {"codec_type": "audio", "codec_name": "aac"},
                ],
            }
            with patch.object(video_qa, "_probe", return_value=metadata), patch.object(
                video_qa, "_decode_video", return_value=True
            ):
                report = video_qa.inspect_rendered_video(
                    str(mp4),
                    expected_duration=5.0,
                    expected_resolution=(1080, 1920),
                    subtitle_path=str(srt),
                )
        self.assertTrue(report.passed, report.errors)
        self.assertEqual(report.checks["subtitle_cue_count"], 1)
        self.assertTrue(report.checks["audio_stream"])
        self.assertEqual(report.checks["resolution"], [1080, 1920])

    def test_rendered_mp4_rejects_wrong_aspect_and_missing_audio(self):
        with tempfile.TemporaryDirectory() as directory:
            mp4 = Path(directory) / "final.mp4"
            mp4.write_bytes(b"fake-mp4")
            metadata = {
                "format": {"duration": "5.0", "format_name": "mov,mp4"},
                "streams": [
                    {"codec_type": "video", "codec_name": "h264", "width": 1920, "height": 1080},
                ],
            }
            with patch.object(video_qa, "_probe", return_value=metadata), patch.object(
                video_qa, "_decode_video", return_value=True
            ):
                report = video_qa.inspect_rendered_video(
                    str(mp4),
                    expected_duration=5.0,
                    expected_resolution=(1080, 1920),
                )
        self.assertFalse(report.passed)
        self.assertTrue(any("no audio stream" in error for error in report.errors))
        self.assertTrue(any("resolution mismatch" in error for error in report.errors))


if __name__ == "__main__":
    unittest.main()
