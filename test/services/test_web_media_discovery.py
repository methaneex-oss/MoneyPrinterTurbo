import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.config import config
from app.models.schema import MaterialInfo, VideoAspect
from app.services import web_media_discovery as discovery


class TestAuthorizedWebMediaDiscovery(unittest.TestCase):
    def test_license_metadata_flags_restrictive_terms_for_review(self):
        self.assertEqual(
            discovery._license_restrictions("CC BY-NC-SA 4.0"),
            ["noncommercial", "share_alike"],
        )
        self.assertEqual(
            discovery._license_restrictions("CC BY-ND 4.0"),
            ["no_derivatives"],
        )
        self.assertEqual(
            discovery._license_rights_status(
                "CC BY-NC 4.0",
                "https://creativecommons.org/licenses/by-nc/4.0/",
            ),
            "license_restrictions_require_review",
        )
        self.assertEqual(
            discovery._license_rights_status("", ""),
            "rights_review_required",
        )
        self.assertTrue(
            discovery._attribution_required(
                "license metadata",
                "https://creativecommons.org/licenses/by/4.0/",
            )
        )
        self.assertEqual(
            discovery._license_restrictions(
                "unknown license",
                "https://creativecommons.org/licenses/by-nc/4.0/",
            ),
            ["noncommercial"],
        )

    def test_auto_use_requires_recognized_license_and_required_attribution(self):
        self.assertFalse(
            discovery._license_auto_use_eligible(
                "Unspecified free license",
                "https://example.org/license",
                "Creator Name",
            )
        )
        self.assertFalse(
            discovery._license_auto_use_eligible(
                "CC BY 4.0",
                "https://creativecommons.org/licenses/by/4.0/",
                "",
            )
        )
        self.assertTrue(
            discovery._license_auto_use_eligible(
                "CC BY 4.0",
                "https://creativecommons.org/licenses/by/4.0/",
                "Creator Name",
            )
        )
        self.assertFalse(
            discovery._license_auto_use_eligible(
                "CC BY 4.0",
                "https://example.org/licenses/by/4.0/",
                "Creator Name",
            )
        )
        self.assertFalse(
            discovery._license_auto_use_eligible(
                "CC BY 4.0",
                "https://creativecommons.org/licenses/by/3.0/",
                "Creator Name",
            )
        )
        self.assertFalse(
            discovery._license_auto_use_eligible(
                "CC BY 4.0",
                "https://creativecommons.org/licenses/by/not-a-version/",
                "Creator Name",
            )
        )
        self.assertFalse(
            discovery._license_auto_use_eligible(
                "Public Domain",
                "https://example.org/public-domain",
                "",
            )
        )
        self.assertFalse(
            discovery._license_auto_use_eligible(
                "CC BY 4.0",
                "https://creativecommons.org:bad/licenses/by/4.0/",
                "Creator Name",
            )
        )
        self.assertTrue(
            discovery._license_auto_use_eligible(
                "Public Domain Mark 1.0",
                "https://creativecommons.org/publicdomain/mark/1.0/",
                "",
            )
        )
        self.assertTrue(
            discovery._license_auto_use_eligible(
                "CC0 1.0",
                "https://creativecommons.org/publicdomain/zero/1.0/",
                "",
            )
        )

    def test_duration_parser(self):
        self.assertEqual(discovery._duration_seconds("0:00:12.500"), 12.5)
        self.assertEqual(discovery._duration_seconds("1:02:03"), 3723)
        self.assertEqual(discovery._duration_seconds("PT1H2M3.5S"), 3723.5)
        self.assertEqual(discovery._duration_seconds("12.5"), 12.5)
        self.assertIsNone(discovery._duration_seconds("unknown"))

    def test_commons_api_returns_matching_portrait_video(self):
        payload = {
            "query": {
                "pages": {
                    "42": {
                        "title": "File:Factory automation.mp4",
                        "imageinfo": [{
                            "mime": "video/mp4",
                            "url": "https://upload.wikimedia.org/example.mp4",
                            "width": 720,
                            "height": 1280,
                            "extmetadata": {
                                "Duration": {"value": "0:00:12.000"},
                                "LicenseShortName": {"value": "CC BY 4.0"},
                                "LicenseUrl": {"value": "https://creativecommons.org/licenses/by/4.0/"},
                                "Artist": {"value": "Example Author"},
                            },
                        }],
                    }
                }
            }
        }
        response = SimpleNamespace(
            status_code=200,
            json=lambda: payload,
            raise_for_status=lambda: None,
        )
        with patch.object(discovery.requests, "get", return_value=response):
            results = discovery.search_videos_wikimedia_commons(
                "factory automation", 5, VideoAspect.portrait
            )
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].provider, "wikimedia_commons")
        self.assertEqual(results[0].duration, 12.0)
        self.assertIn("commons.wikimedia.org/wiki/File:", results[0].source_info["source_page"])
        self.assertEqual(results[0].source_info["license_name"], "CC BY 4.0")
        self.assertEqual(
            results[0].source_info["license_url"],
            "https://creativecommons.org/licenses/by/4.0/",
        )
        self.assertTrue(results[0].source_info["attribution_required"])
        self.assertEqual(results[0].source_info["attribution_text"], "Example Author")
        self.assertTrue(results[0].source_info["rights_eligible_for_auto_use"])

    def test_authorized_web_search_excludes_assets_without_clear_license(self):
        licensed = MaterialInfo(
            provider="internet_archive",
            url="https://archive.org/download/sample/video.mp4",
            duration=12,
            source_info={"rights_eligible_for_auto_use": True},
        )
        unlicensed = MaterialInfo(
            provider="wikimedia_commons",
            url="https://upload.wikimedia.org/example.mp4",
            duration=12,
            source_info={"rights_eligible_for_auto_use": False},
        )
        with (
            patch.object(discovery, "search_videos_wikimedia_commons", return_value=[unlicensed]),
            patch.object(discovery, "search_videos_internet_archive", return_value=[licensed]),
            patch.object(discovery, "search_videos_official_pages", return_value=[unlicensed]),
        ):
            results = discovery.search_authorized_web_videos(
                "product demo", 5, VideoAspect.portrait
            )
        self.assertEqual(results, [licensed])

    def test_commons_api_rejects_nonvideo_and_wrong_aspect(self):
        payload = {
            "query": {
                "pages": {
                    "1": {"title": "File:image.jpg", "imageinfo": [{
                        "mime": "image/jpeg", "url": "https://upload.wikimedia.org/a.jpg",
                        "width": 720, "height": 1280,
                    }]},
                    "2": {"title": "File:landscape.mp4", "imageinfo": [{
                        "mime": "video/mp4", "url": "https://upload.wikimedia.org/b.mp4",
                        "width": 1280, "height": 720,
                        "extmetadata": {"Duration": {"value": "0:00:12"}},
                    }]},
                }
            }
        }
        response = SimpleNamespace(
            status_code=200,
            json=lambda: payload,
            raise_for_status=lambda: None,
        )
        with patch.object(discovery.requests, "get", return_value=response):
            results = discovery.search_videos_wikimedia_commons(
                "demo", 5, VideoAspect.portrait
            )
        self.assertEqual(results, [])


    def test_internet_archive_api_returns_dimensioned_public_mp4(self):
        search_response = SimpleNamespace(
            json=lambda: {"response": {"docs": [{
                "identifier": "sample-demo",
                "title": "Sample demo",
                "creator": "Archive creator",
            }]}},
            raise_for_status=lambda: None,
        )
        metadata_response = SimpleNamespace(
            json=lambda: {
                "metadata": {
                    "creator": "Archive creator",
                    "license": "Creative Commons Attribution 4.0",
                    "licenseurl": "https://creativecommons.org/licenses/by/4.0/",
                },
                "files": [
                    {"name": "demo.mp4", "length": "12.5", "width": "720", "height": "1280"},
                    {"name": "private.mp4", "length": "12", "width": "720", "height": "1280", "private": "true"},
                    {"name": "unknown-dimensions.mp4", "length": "12"},
                ],
            },
            raise_for_status=lambda: None,
        )
        with patch.object(
            discovery.requests, "get", side_effect=[search_response, metadata_response]
        ) as get:
            results = discovery.search_videos_internet_archive(
                "mobile banking demonstration", 5, VideoAspect.portrait
            )
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].provider, "internet_archive")
        self.assertEqual(results[0].duration, 12)
        self.assertEqual(results[0].source_info["rendition"], {"width": 720, "height": 1280})
        self.assertEqual(get.call_count, 2)
        self.assertEqual(
            results[0].source_info["license_url"],
            "https://creativecommons.org/licenses/by/4.0/",
        )
        self.assertEqual(
            results[0].source_info["license_name"],
            "Creative Commons Attribution 4.0",
        )
        self.assertTrue(results[0].source_info["rights_eligible_for_auto_use"])

    def test_official_page_extracts_only_allowlisted_direct_mp4(self):
        config.app["official_media_pages"] = ["https://product.example/demo"]
        config.app["official_media_domains"] = ["product.example"]
        html = """
        <html><head><title>Official App Demo</title>
        <meta property="og:video:duration" content="PT12S">
        </head><body><video width="720" height="1280">
          <source src="/assets/demo.mp4" type="video/mp4">
          <source src="https://evil.example/steal.mp4" type="video/mp4">
        </video></body></html>
        """
        response = SimpleNamespace(
            status_code=200,
            headers={"content-type": "text/html; charset=utf-8"},
            text=html,
        )
        try:
            with patch.object(discovery.requests, "get", return_value=response):
                results = discovery.search_videos_official_pages(
                    "official app demo", 5, VideoAspect.portrait
                )
        finally:
            config.app.pop("official_media_pages", None)
            config.app.pop("official_media_domains", None)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].url, "https://product.example/assets/demo.mp4")
        self.assertEqual(results[0].provider, "official_product_page")
        self.assertEqual(results[0].source_info["rights_status"], "rights_review_required")
        self.assertFalse(results[0].source_info["rights_eligible_for_auto_use"])



    def test_official_page_resolves_open_graph_metadata_regardless_of_tag_order(self):
        config.app["official_media_pages"] = ["https://product.example/demo"]
        config.app["official_media_domains"] = ["product.example"]
        html = """
        <html><head><title>Official Product Demonstration</title>
        <meta property="og:video" content="/assets/demo.mp4">
        <meta property="og:video:width" content="720">
        <meta property="og:video:height" content="1280">
        <meta property="og:video:duration" content="PT12S">
        </head><body></body></html>
        """
        response = SimpleNamespace(
            status_code=200,
            headers={"content-type": "text/html"},
            text=html,
        )
        try:
            with patch.object(discovery.requests, "get", return_value=response):
                results = discovery.search_videos_official_pages(
                    "official product demonstration", 5, VideoAspect.portrait
                )
        finally:
            config.app.pop("official_media_pages", None)
            config.app.pop("official_media_domains", None)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].duration, 12)
        self.assertEqual(results[0].url, "https://product.example/assets/demo.mp4")

    def test_official_page_rejects_video_without_real_duration(self):
        config.app["official_media_pages"] = ["https://product.example/demo"]
        config.app["official_media_domains"] = ["product.example"]
        html = """
        <html><head><title>Official App Demo</title></head>
        <body><video width="720" height="1280">
          <source src="/assets/demo.mp4" type="video/mp4">
        </video></body></html>
        """
        response = SimpleNamespace(
            status_code=200,
            headers={"content-type": "text/html"},
            text=html,
        )
        try:
            with patch.object(discovery.requests, "get", return_value=response):
                results = discovery.search_videos_official_pages(
                    "official app demo", 5, VideoAspect.portrait
                )
        finally:
            config.app.pop("official_media_pages", None)
            config.app.pop("official_media_domains", None)
        self.assertEqual(results, [])

    def test_official_page_skips_non_allowlisted_page_host(self):
        config.app["official_media_pages"] = ["https://untrusted.example/demo"]
        config.app["official_media_domains"] = ["product.example"]
        try:
            with patch.object(discovery.requests, "get") as get:
                results = discovery.search_videos_official_pages("demo", 5)
        finally:
            config.app.pop("official_media_pages", None)
            config.app.pop("official_media_domains", None)
        get.assert_not_called()
        self.assertEqual(results, [])


if __name__ == "__main__":
    unittest.main()
