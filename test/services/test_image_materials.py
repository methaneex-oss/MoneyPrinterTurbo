import io
import unittest
from unittest.mock import Mock, patch

from app.services import image_materials


class TestCommonsImageRetrieval(unittest.TestCase):
    def test_search_empty_query_does_not_request(self):
        with patch("app.services.image_materials.requests.get") as get:
            self.assertEqual(image_materials.search_commons_images("   "), [])
            get.assert_not_called()

    def test_search_filters_non_https_and_non_commons_urls(self):
        payload = {"query": {"pages": {
            "1": {"title": "File:ok.jpg", "imageinfo": [{"url": "https://upload.wikimedia.org/a.jpg", "extmetadata": {"LicenseShortName": {"value": "CC BY"}}}]},
            "2": {"title": "File:bad.jpg", "imageinfo": [{"url": "http://upload.wikimedia.org/b.jpg"}]},
            "3": {"title": "File:evil.jpg", "imageinfo": [{"url": "https://evil.example/c.jpg"}]},
        }}}
        response = Mock()
        response.json.return_value = payload
        response.raise_for_status.return_value = None
        with patch("app.services.image_materials.requests.get", return_value=response):
            results = image_materials.search_commons_images("test")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["license"], "CC BY")

    def test_download_rejects_untrusted_host_before_request(self):
        with patch("app.services.image_materials.requests.get") as get:
            result = image_materials.download_commons_image(
                {"url": "https://evil.example/image.jpg"}, "/tmp/commons-test"
            )
        self.assertEqual(result, "")
        get.assert_not_called()

    def test_download_rejects_non_image_response(self):
        response = Mock()
        response.headers = {"Content-Type": "text/html"}
        with patch("app.services.image_materials.requests.get", return_value=response):
            result = image_materials.download_commons_image(
                {"url": "https://upload.wikimedia.org/test.jpg"}, "/tmp/commons-test"
            )
        self.assertEqual(result, "")
        response.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
