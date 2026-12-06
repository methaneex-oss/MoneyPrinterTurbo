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

    def test_subtitle_readability_accepts_concise_timed_captions(self):
        with tempfile.TemporaryDirectory() as directory:
            subtitle = Path(directory) / "readable.srt"
            subtitle.write_text(
                "1\n00:00:00,000 --> 00:00:02,000\n"
                "A clear readable caption.\n\n"
                "2\n00:00:02,100 --> 00:00:04,000\n"
                "Another concise line.\n",
                encoding="utf-8",
            )
            report = video_qa.inspect_subtitle_readability(str(subtitle))

        self.assertTrue(report["passed"])
        self.assertEqual(report["cue_count"], 2)

    def test_subtitle_readability_rejects_fast_or_overlong_cues(self):
        with tempfile.TemporaryDirectory() as directory:
            subtitle = Path(directory) / "unreadable.srt"
            subtitle.write_text(
                "1\n00:00:00,000 --> 00:00:00,500\n"
                "This is a very long caption that is spoken far too quickly.\n\n"
                "2\n00:00:01,000 --> 00:00:06,000\n"
                + ("A" * 100)
                + "\n",
                encoding="utf-8",
            )
            report = video_qa.inspect_subtitle_readability(str(subtitle))

        self.assertFalse(report["passed"])
        self.assertTrue(any("reading speed" in item for item in report["violations"]))
        self.assertTrue(any("characters" in item for item in report["violations"]))

    def test_subtitle_readability_rejects_invalid_threshold_types_and_values(self):
        with tempfile.TemporaryDirectory() as directory:
            subtitle = Path(directory) / "readable.srt"
            subtitle.write_text(
                "1\\n00:00:00,000 --> 00:00:02,000\\n"
                "A clear readable caption.\\n",
                encoding="utf-8",
            )
            invalid_thresholds = (
                {"max_characters_per_second": float("nan")},
                {"max_words_per_second": 0},
                {"max_characters_per_cue": True},
                {"min_cue_duration": float("nan")},
                {"max_cue_duration": 0.1},
            )
            for kwargs in invalid_thresholds:
                with self.subTest(kwargs=kwargs):
                    with self.assertRaisesRegex(ValueError, "thresholds"):
                        video_qa.inspect_subtitle_readability(
                            str(subtitle), **kwargs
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
            with patch.object(video_qa, "_probe", return_value=metadata), patch.object(video_qa, "_decode_video", return_value=True
            ), patch.object(
                video_qa, "_measure_audio_levels",
                return_value={
                    "mean_volume_db": -20.0,
                    "peak_volume_db": -1.0,
                    "measurements_finite": True,
                },
            ):
                report = video_qa.inspect_rendered_video(
                    str(mp4),
                    expected_duration=5.0,
                    expected_resolution=(1080, 1920),
                    subtitle_path=str(srt),
                    strict_caption_readability=True,
                )
        self.assertTrue(report.passed, report.errors)
        self.assertTrue(report.checks["subtitle_readability"]["passed"])
        self.assertEqual(report.checks["subtitle_cue_count"], 1)
        self.assertTrue(report.checks["audio_stream"])
        self.assertEqual(report.checks["resolution"], [1080, 1920])



    def test_strict_render_qa_rejects_unreadable_subtitle_cues(self):
        with tempfile.TemporaryDirectory() as directory:
            mp4 = Path(directory) / "final.mp4"
            mp4.write_bytes(b"fake-mp4")
            srt = Path(directory) / "captions.srt"
            srt.write_text(
                "1\n00:00:00,000 --> 00:00:00,500\n"
                "This caption is much too fast to read comfortably.\n",
                encoding="utf-8",
            )
            metadata = {
                "format": {"duration": "5.1", "format_name": "mov,mp4"},
                "streams": [
                    {"codec_type": "video", "codec_name": "h264", "width": 1080, "height": 1920},
                    {"codec_type": "audio", "codec_name": "aac"},
                ],
            }
            with (
                patch.object(video_qa, "_probe", return_value=metadata),
                patch.object(video_qa, "_decode_video", return_value=True),
                patch.object(
                    video_qa,
                    "_measure_audio_levels",
                    return_value={
                        "mean_volume_db": -20.0,
                        "peak_volume_db": -1.0,
                        "measurements_finite": True,
                    },
                ),
            ):
                report = video_qa.inspect_rendered_video(
                    str(mp4),
                    expected_duration=5.0,
                    expected_resolution=(1080, 1920),
                    subtitle_path=str(srt),
                    strict_caption_readability=True,
                )

        self.assertFalse(report.passed)
        self.assertIn("subtitle readability failed", " ".join(report.errors))

    def test_scene_coverage_requires_every_expected_narration_scene(self):
        report = video_qa.inspect_scene_coverage(
            ["phone navigation", "medical imaging", "office automation"],
            [
                {"scene": "phone navigation"},
                {"scene": "medical imaging"},
                {"scene": "phone navigation"},
            ],
        )
        self.assertFalse(report["coverage_passed"])
        self.assertEqual(report["missing_scenes"], ["office automation"])

    def test_scene_coverage_passes_when_all_expected_scenes_are_present(self):
        report = video_qa.inspect_scene_coverage(
            ["phone navigation", "medical imaging"],
            [
                {"scene": "phone navigation"},
                {"scene": "medical imaging"},
            ],
        )
        self.assertTrue(report["coverage_passed"])
        self.assertEqual(report["missing_scenes"], [])

    def test_scene_coverage_rejects_timeline_scenes_outside_the_script(self):
        report = video_qa.inspect_scene_coverage(
            ["Hook", "Pricing"],
            [
                {"scene": "Hook"},
                {"scene": "unrelated product montage"},
                {"scene": "Pricing"},
            ],
        )
        self.assertFalse(report["coverage_passed"])
        self.assertEqual(report["unexpected_scenes"], ["unrelated product montage"])
        self.assertEqual(report["missing_scenes"], [])

    def test_scene_coverage_rejects_out_of_order_timeline_scenes(self):
        report = video_qa.inspect_scene_coverage(
            ["Hook", "Pricing", "CTA"],
            [
                {"scene": "Hook"},
                {"scene": "CTA"},
                {"scene": "Pricing"},
            ],
        )
        self.assertFalse(report["coverage_passed"])
        self.assertEqual(report["present_scene_order"], ["Hook", "CTA", "Pricing"])
        self.assertFalse(report["scene_order_matches"])

    def test_scene_coverage_rejects_unlabelled_timeline_segments(self):
        report = video_qa.inspect_scene_coverage(
            ["Hook", "Pricing"],
            [
                {"scene": "Hook"},
                {"scene": ""},
                {"scene": "Pricing"},
            ],
        )
        self.assertFalse(report["coverage_passed"])
        self.assertEqual(report["unlabelled_segments"], [1])

    def test_scene_coverage_rejects_empty_expected_scene_list(self):
        report = video_qa.inspect_scene_coverage([], [{"scene": "unrequested clip"}])
        self.assertFalse(report["coverage_passed"])
        self.assertEqual(report["expected_scenes"], [])

    def test_parse_srt_cues_preserves_caption_text(self):
        with tempfile.TemporaryDirectory() as directory:
            subtitle = Path(directory) / "captions.srt"
            subtitle.write_text(
                "1\n00:00:00,000 --> 00:00:01,000\nHello world\n\n"
                "2\n00:00:01,100 --> 00:00:02,000\nAgain today\n",
                encoding="utf-8",
            )
            self.assertEqual(
                video_qa.parse_srt_cues(str(subtitle)),
                [(0.0, 1.0, "Hello world"), (1.1, 2.0, "Again today")],
            )

    def test_local_asr_checks_caption_text_and_word_timing_without_downloading_model(self):
        import sys
        from types import SimpleNamespace

        class FakeWhisperModel:
            def __init__(self, model_path, **kwargs):
                self.model_path = model_path
                self.kwargs = kwargs

            def transcribe(self, audio_path, **kwargs):
                words = [
                    SimpleNamespace(word=" Hello", start=0.1, end=0.3),
                    SimpleNamespace(word=" world", start=0.4, end=0.7),
                    SimpleNamespace(word=" again", start=1.2, end=1.5),
                    SimpleNamespace(word=" today", start=1.6, end=1.9),
                ]
                return [SimpleNamespace(words=words)], SimpleNamespace(language="en")

        with tempfile.TemporaryDirectory() as directory:
            model_path = Path(directory) / "local-whisper"
            model_path.mkdir()
            audio = Path(directory) / "voice.mp3"
            audio.write_bytes(b"audio")
            subtitle = Path(directory) / "captions.srt"
            subtitle.write_text(
                "1\n00:00:00,000 --> 00:00:01,000\nHello world\n\n"
                "2\n00:00:01,100 --> 00:00:02,000\nAgain today\n",
                encoding="utf-8",
            )
            fake_module = SimpleNamespace(WhisperModel=FakeWhisperModel)
            with patch.dict(sys.modules, {"faster_whisper": fake_module}):
                report = video_qa.verify_subtitle_audio_alignment(
                    str(audio), str(subtitle), str(model_path)
                )
        self.assertTrue(report["passed"])
        self.assertEqual(report["text_coverage"], 1.0)
        self.assertEqual(report["timing_match_rate"], 1.0)

    def test_local_asr_rejects_caption_text_that_does_not_match_speech(self):
        import sys
        from types import SimpleNamespace

        class FakeWhisperModel:
            def __init__(self, model_path, **kwargs):
                pass

            def transcribe(self, audio_path, **kwargs):
                words = [
                    SimpleNamespace(word=" unrelated", start=0.1, end=0.3),
                    SimpleNamespace(word=" speech", start=0.4, end=0.7),
                ]
                return [SimpleNamespace(words=words)], SimpleNamespace(language="en")

        with tempfile.TemporaryDirectory() as directory:
            model_path = Path(directory) / "local-whisper"
            model_path.mkdir()
            audio = Path(directory) / "voice.mp3"
            audio.write_bytes(b"audio")
            subtitle = Path(directory) / "captions.srt"
            subtitle.write_text(
                "1\n00:00:00,000 --> 00:00:01,000\nA completely different caption\n",
                encoding="utf-8",
            )
            fake_module = SimpleNamespace(WhisperModel=FakeWhisperModel)
            with patch.dict(sys.modules, {"faster_whisper": fake_module}):
                report = video_qa.verify_subtitle_audio_alignment(
                    str(audio), str(subtitle), str(model_path)
                )
        self.assertFalse(report["passed"])
        self.assertLess(report["text_coverage"], 0.75)



    def test_required_speech_alignment_fails_when_local_model_is_not_configured(self):
        with tempfile.TemporaryDirectory() as directory:
            mp4 = Path(directory) / "final.mp4"
            mp4.write_bytes(b"fake-mp4")
            srt = Path(directory) / "captions.srt"
            srt.write_text(
                "1\n00:00:00,000 --> 00:00:01,000\nHello world\n",
                encoding="utf-8",
            )
            metadata = {
                "format": {"duration": "5.0", "format_name": "mov,mp4"},
                "streams": [
                    {"codec_type": "video", "codec_name": "h264", "width": 1080, "height": 1920},
                    {"codec_type": "audio", "codec_name": "aac"},
                ],
            }
            with patch.dict("os.environ", {}, clear=True), patch.object(
                video_qa, "_probe", return_value=metadata
            ), patch.object(video_qa, "_decode_video", return_value=True), patch.object(
                video_qa, "_measure_audio_levels",
                return_value={
                    "mean_volume_db": -20.0,
                    "peak_volume_db": -1.0,
                    "measurements_finite": True,
                },
            ):
                report = video_qa.inspect_rendered_video(
                    str(mp4),
                    expected_duration=5.0,
                    expected_resolution=(1080, 1920),
                    subtitle_path=str(srt),
                    audio_path=str(mp4),
                    require_subtitle_alignment=True,
                )
        self.assertFalse(report.passed)
        self.assertEqual(
            report.checks["subtitle_audio_alignment"]["status"], "not_configured"
        )
        self.assertTrue(any("alignment is required" in error for error in report.errors))

    def test_rejects_non_mp4_container_even_when_streams_exist(self):
        with tempfile.TemporaryDirectory() as directory:
            mp4 = Path(directory) / "final.mp4"
            mp4.write_bytes(b"not-really-mp4")
            metadata = {
                "format": {"duration": "5.0", "format_name": "matroska,webm"},
                "streams": [
                    {"codec_type": "video", "codec_name": "vp9", "width": 1080, "height": 1920},
                    {"codec_type": "audio", "codec_name": "opus"},
                ],
            }
            with patch.object(video_qa, "_probe", return_value=metadata), patch.object(video_qa, "_decode_video", return_value=True
            ), patch.object(
                video_qa, "_measure_audio_levels",
                return_value={
                    "mean_volume_db": -20.0,
                    "peak_volume_db": -1.0,
                    "measurements_finite": True,
                },
            ):
                report = video_qa.inspect_rendered_video(
                    str(mp4), expected_duration=5.0, expected_resolution=(1080, 1920)
                )
        self.assertFalse(report.passed)
        self.assertTrue(any("not an MP4-compatible container" in error for error in report.errors))


    def test_audio_level_qa_rejects_silent_and_clipped_rendered_audio(self):
        with tempfile.TemporaryDirectory() as directory:
            mp4 = Path(directory) / "final.mp4"
            mp4.write_bytes(b"fake-mp4")
            metadata = {
                "format": {"duration": "5.0", "format_name": "mov,mp4"},
                "streams": [
                    {"codec_type": "video", "codec_name": "h264", "width": 1080, "height": 1920},
                    {"codec_type": "audio", "codec_name": "aac"},
                ],
            }
            with patch.object(video_qa, "_probe", return_value=metadata), patch.object(
                video_qa, "_decode_video", return_value=True
            ), patch.object(
                video_qa, "_measure_audio_levels",
                return_value={
                    "mean_volume_db": -60.0,
                    "peak_volume_db": 0.0,
                    "measurements_finite": True,
                },
            ):
                report = video_qa.inspect_rendered_video(
                    str(mp4), expected_duration=5.0, expected_resolution=(1080, 1920)
                )
        self.assertFalse(report.passed)
        self.assertTrue(any("silent" in error for error in report.errors))
        self.assertTrue(any("clipped" in error for error in report.errors))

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
            with patch.object(video_qa, "_probe", return_value=metadata), patch.object(video_qa, "_decode_video", return_value=True
            ), patch.object(
                video_qa, "_measure_audio_levels",
                return_value={
                    "mean_volume_db": -20.0,
                    "peak_volume_db": -1.0,
                    "measurements_finite": True,
                },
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
