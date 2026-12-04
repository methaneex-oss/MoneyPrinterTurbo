import unittest

from app.services import task


class TestTaskVideoSourceRegistry(unittest.TestCase):
    def test_free_multi_is_a_supported_video_source(self):
        self.assertIn("free_multi", task._SUPPORTED_VIDEO_SOURCES)


if __name__ == "__main__":
    unittest.main()
