import io
import tempfile
import unittest
from pathlib import Path

import requests
from unittest.mock import Mock, patch

from PIL import Image

from app.services import image_materials


class TestCommonsImageRetrieval(unittest.TestCase):
    def test_search_empty_query_does_not_request(self):
        with patch("app.services.image_materials.requests.get") as get:
            self.assertEqual(image_materials.search_commons_images("   "), [])
            get.assert_not_called()

    def test_search_preserves_license_and_source_metadata(self):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {"query": {"pages": {
            "1": {"title": "File:Example.jpg", "imageinfo": [{
                "url": "https://upload.wikimedia.org/example.jpg",
                "thumburl": "https://upload.wikimedia.org/thumb.jpg",
                "descriptionurl": "https://commons.wikimedia.org/wiki/File:Example.jpg",
                "extmetadata": {
                    "LicenseShortName": {"value": "CC BY-SA 4.0"},
                    "LicenseUrl": {
                        "value": "https://creativecommons.org/licenses/by-sa/4.0/"
                    },
                    "Artist": {"value": "<a>Example Author</a>"},
                },
            }]},
        }}}
        with patch(
            "app.services.image_materials.requests.get", return_value=response
        ) as get:
            results = image_materials.search_commons_images("example", limit=99)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["license"], "CC BY-SA 4.0")
        self.assertEqual(results[0]["artist"], "Example Author")
        self.assertEqual(results[0]["search_query"], "example")
        params = get.call_args.kwargs["params"]
        self.assertEqual(params["gsrlimit"], 20)
        self.assertEqual(params["gsrsearch"], "example")

    def test_search_filters_untrusted_urls(self):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {"query": {"pages": {
            "1": {"title": "File:ok.jpg", "imageinfo": [{
                "url": "https://upload.wikimedia.org/a.jpg",
            }]},
            "2": {"title": "File:bad.jpg", "imageinfo": [{
                "url": "http://upload.wikimedia.org/b.jpg",
            }]},
            "3": {"title": "File:evil.jpg", "imageinfo": [{
                "url": "https://evil.example/c.jpg",
            }]},
        }}}
        with patch("app.services.image_materials.requests.get", return_value=response):
            results = image_materials.search_commons_images("test")
        self.assertEqual([item["title"] for item in results], ["File:ok.jpg"])

    def test_download_rejects_untrusted_url_before_request(self):
        with patch("app.services.image_materials.requests.get") as get:
            result = image_materials.download_commons_image(
                {"url": "https://evil.example/image.jpg"}, "/tmp/commons-test"
            )
        self.assertEqual(result, "")
        get.assert_not_called()

    def test_download_rejects_non_image_response(self):
        response = Mock()
        response.headers = {"Content-Type": "text/html"}
        response.status_code = 200
        with patch("app.services.image_materials.requests.get", return_value=response):
            result = image_materials.download_commons_image(
                {"url": "https://upload.wikimedia.org/test.jpg"}, "/tmp/commons-test"
            )
        self.assertEqual(result, "")
        response.close.assert_called_once()

    def test_download_http_failure_is_skipped(self):
        response = Mock()
        response.raise_for_status.side_effect = requests.HTTPError("404")
        response.headers = {}
        with patch(
            "app.services.image_materials.requests.get", return_value=response
        ):
            self.assertEqual(
                image_materials.download_commons_image(
                    {"url": "https://upload.wikimedia.org/test.jpg"},
                    "/tmp/commons-test",
                ),
                "",
            )
        response.close.assert_called_once()

    def test_download_rejects_images_over_pixel_limit(self):
        buffer = io.BytesIO()
        Image.new("RGB", (4, 3), "red").save(buffer, format="JPEG")
        data = buffer.getvalue()
        response = Mock()
        response.headers = {
            "Content-Type": "image/jpeg",
            "Content-Length": str(len(data)),
        }
        response.status_code = 200
        response.iter_content.return_value = iter([data])
        oversized_image = Mock()
        oversized_image.width = image_materials.MAX_IMAGE_PIXELS + 1
        oversized_image.height = 1
        oversized_image.verify.return_value = None
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch(
                    "app.services.image_materials.requests.get",
                    return_value=response,
                ),
                patch(
                    "app.services.image_materials.Image.open",
                    return_value=oversized_image,
                ),
            ):
                result = image_materials.download_commons_image(
                    {"url": "https://upload.wikimedia.org/test.jpg"}, directory
                )
            self.assertEqual(result, "")
            self.assertEqual(list(Path(directory).iterdir()), [])
        response.close.assert_called_once()

    def test_download_network_error_is_skipped(self):
        with patch(
            "app.services.image_materials.requests.get",
            side_effect=requests.RequestException("offline"),
        ):
            self.assertEqual(
                image_materials.download_commons_image(
                    {"url": "https://upload.wikimedia.org/test.jpg"},
                    "/tmp/commons-test",
                ),
                "",
            )

    def test_download_refuses_redirects(self):
        response = Mock()
        response.status_code = 302
        response.headers = {
            "Content-Type": "image/jpeg",
            "Location": "https://evil.example/",
        }
        with patch(
            "app.services.image_materials.requests.get", return_value=response
        ) as get:
            result = image_materials.download_commons_image(
                {"url": "https://upload.wikimedia.org/test.jpg"}, "/tmp/commons-test"
            )
        self.assertEqual(result, "")
        self.assertFalse(get.call_args.kwargs["allow_redirects"])
        response.close.assert_called_once()

    def test_download_verifies_actual_image_and_saves(self):
        buffer = io.BytesIO()
        Image.new("RGB", (4, 3), "red").save(buffer, format="JPEG")
        data = buffer.getvalue()
        response = Mock()
        response.headers = {
            "Content-Type": "image/jpeg",
            "Content-Length": str(len(data)),
        }
        response.status_code = 200
        response.iter_content.return_value = iter([data])
        with tempfile.TemporaryDirectory() as directory:
            with patch(
                "app.services.image_materials.requests.get", return_value=response
            ):
                path = image_materials.download_commons_image(
                    {"url": "https://upload.wikimedia.org/test.jpg"}, directory
                )
            self.assertTrue(path)
            self.assertTrue(Path(path).exists())
            with Image.open(path) as image:
                self.assertEqual(image.size, (4, 3))
        response.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
