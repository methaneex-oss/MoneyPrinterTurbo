import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from app.services import thumbnail


class TestSoloStackThumbnail(unittest.TestCase):
    def _frame_bytes(self):
        image = Image.new("RGB", (540, 960), (48, 92, 130))
        output = io.BytesIO()
        image.save(output, format="JPEG")
        return output.getvalue()

    def test_thumbnail_uses_an_extracted_real_frame_and_records_provenance(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "final-1.mp4"
            source.write_bytes(b"finished video bytes")
            destination = root / "solo-stack-thumbnail-1.jpg"

            with (
                patch.object(thumbnail, "get_ffmpeg_exe", return_value="ffmpeg"),
                patch.object(
                    thumbnail.subprocess,
                    "run",
                    return_value=SimpleNamespace(stdout=self._frame_bytes()),
                ) as run,
            ):
                result = thumbnail.generate_solo_stack_thumbnail(
                    source,
                    destination,
                    "AI tools that save real time",
                    frame_offset_seconds=1.25,
                )

            self.assertTrue(destination.is_file())
            with Image.open(destination) as image:
                self.assertEqual(image.size, (1080, 1920))
                self.assertEqual(image.format, "JPEG")
            self.assertEqual(result["source_video_sha256"], thumbnail._digest(source))
            self.assertEqual(result["thumbnail_sha256"], thumbnail._digest(destination))
            self.assertEqual(result["frame_offset_seconds"], 1.25)
            self.assertEqual(result["mime_type"], "image/jpeg")
            self.assertLessEqual(result["size_bytes"], thumbnail.THUMBNAIL_MAX_BYTES)
            self.assertEqual(run.call_args.args[0][0], "ffmpeg")
            self.assertIn("1.25", run.call_args.args[0])

    def test_missing_source_video_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(thumbnail.ThumbnailError, "does not exist"):
                thumbnail.generate_solo_stack_thumbnail(
                    Path(directory) / "missing.mp4",
                    Path(directory) / "cover.jpg",
                    "A truthful headline",
                )

    def test_non_finite_or_out_of_range_frame_offset_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "final.mp4"
            source.write_bytes(b"video")
            for value in (float("nan"), float("inf"), -0.1, 3601, True):
                with self.subTest(value=value):
                    with self.assertRaisesRegex(thumbnail.ThumbnailError, "Frame offset"):
                        thumbnail.generate_solo_stack_thumbnail(
                            source,
                            Path(directory) / "cover.jpg",
                            "A truthful headline",
                            frame_offset_seconds=value,
                        )

    def test_empty_headline_is_rejected_without_writing_a_cover(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "final.mp4"
            source.write_bytes(b"video")
            with (
                patch.object(thumbnail, "get_ffmpeg_exe", return_value="ffmpeg"),
                patch.object(
                    thumbnail.subprocess,
                    "run",
                    return_value=SimpleNamespace(stdout=self._frame_bytes()),
                ),
            ):
                with self.assertRaisesRegex(thumbnail.ThumbnailError, "headline"):
                    thumbnail.generate_solo_stack_thumbnail(
                        source,
                        Path(directory) / "cover.jpg",
                        "   ",
                    )
            self.assertFalse((Path(directory) / "cover.jpg").exists())


if __name__ == "__main__":
    unittest.main()
