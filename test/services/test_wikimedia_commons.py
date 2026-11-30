import hashlib
from unittest.mock import patch

import pytest

from app.models.schema import MaterialInfo, VideoAspect
from app.services import material, wikimedia_commons


def _page(pageid, *, duration=12.5, width=1920, height=1080, license_name="CC BY 4.0", license_url="https://creativecommons.org/licenses/by/4.0/"):
    return {
        "pageid": pageid,
        "title": f"File:clip-{pageid}.webm",
        "imageinfo": [
            {
                "url": f"https://upload.wikimedia.org/commons/video/{pageid}.webm",
                "descriptionurl": f"https://commons.wikimedia.org/wiki/File:clip-{pageid}.webm",
                "thumburl": f"https://upload.wikimedia.org/commons/thumb/{pageid}.jpg",
                "mediatype": "VIDEO",
                "mime": "video/webm",
                "duration": duration,
                "width": width,
                "height": height,
                "sha1": f"sha-{pageid}",
                "extmetadata": {
                    "LicenseShortName": {"value": license_name},
                    "LicenseUrl": {"value": license_url},
                    "UsageTerms": {"value": "Creative Commons Attribution 4.0"},
                    "Artist": {"value": "<a href=\"https://example.org/creator\">Creator &amp; Co.</a>"},
                    "Attribution": {"value": "Creator &amp; Co. / Commons"},
                    "AttributionRequired": {"value": "true"},
                    "Credit": {"value": "<b>Commons archive</b>"},
                    "Restrictions": {"value": ""},
                    "NonFree": {"value": "false"},
                    "ImageDescription": {"value": "A test clip"},
                },
            }
        ],
    }


def _payload(*pages):
    return {"query": {"pages": list(pages)}}


def test_parses_license_provenance_duration_and_safe_public_fields():
    items = wikimedia_commons.parse_search_response(
        _payload(_page(10)), "city at night", 5, VideoAspect.landscape
    )
    assert len(items) == 1
    item = items[0]
    assert isinstance(item, MaterialInfo)
    assert item.duration == 12
    assert item.source_info["creator"] == {"name": "Creator & Co."}
    assert item.source_info["license"] == {
        "name": "CC BY 4.0",
        "url": "https://creativecommons.org/licenses/by/4.0/",
        "usage_terms": "Creative Commons Attribution 4.0",
        "attribution": "Creator & Co. / Commons",
        "credit": "Commons archive",
        "attribution_required": True,
    }
    assert item.source_info["source_page"].startswith("https://commons.wikimedia.org/")
    assert item.source_info["preview_url"].startswith("https://upload.wikimedia.org/")
    assert item.source_info["retrieved_at"]


@pytest.mark.parametrize(
    "page",
    [
        _page(1, duration=2),
        _page(2, width=1920, height=1080),
        _page(3, license_name="", license_url=""),
        _page(4, license_url="http://creativecommons.org/licenses/by/4.0/"),
        {
            **_page(5),
            "imageinfo": [{**_page(5)["imageinfo"][0], "mediatype": "BITMAP"}],
        },
        {
            **_page(6),
            "imageinfo": [{**_page(6)["imageinfo"][0], "extmetadata": {
                **_page(6)["imageinfo"][0]["extmetadata"],
                "NonFree": {"value": "true"},
            }}],
        },
        {
            **_page(7),
            "imageinfo": [{**_page(7)["imageinfo"][0], "url": "https://example.org/clip.webm"}],
        },
    ],
)
def test_rejects_candidates_without_usable_video_rights_or_aspect(page):
    assert not wikimedia_commons.parse_search_response(
        _payload(page), "scene", 5, VideoAspect.portrait
    )


def test_deduplicates_api_results_by_content_hash():
    first = _page(8)
    duplicate = _page(9)
    duplicate["imageinfo"][0]["sha1"] = "sha-8"
    assert len(
        wikimedia_commons.parse_search_response(
            _payload(first, duplicate), "scene", 5, VideoAspect.landscape
        )
    ) == 1


def test_task_material_manifest_records_license_retrieval_and_content_hash(tmp_path):
    item = wikimedia_commons.parse_search_response(
        _payload(_page(11)), "forest", 5, VideoAspect.landscape
    )[0]
    local_file = tmp_path / "commons.webm"
    local_file.write_bytes(b"validated-video-bytes")

    record = material._material_source_record(item, str(local_file))

    assert record["provider"] == "wikimedia_commons"
    assert record["license"]["name"] == "CC BY 4.0"
    assert record["license"]["attribution_required"] is True
    assert record["retrieved_at"] == item.source_info["retrieved_at"]
    assert record["content_sha256"] == hashlib.sha256(b"validated-video-bytes").hexdigest()


def test_download_dispatch_uses_commons_api_without_credentials():
    with (
        patch.object(wikimedia_commons, "search_videos", return_value=[]) as search,
        patch.object(material.material_cache, "load_material_search_cache", return_value=None),
        patch.object(material.material_cache, "save_material_search_cache"),
    ):
        result = material.download_videos(
            task_id="commons-dispatch",
            search_terms=["river valley"],
            source="wikimedia_commons",
            audio_duration=8,
            max_clip_duration=5,
        )

    assert result == []
    search.assert_called_once_with(
        search_term="river valley",
        minimum_duration=5,
        video_aspect=VideoAspect.portrait,
    )


def test_search_calls_official_api_with_user_agent_and_returns_parsed_items():
    with patch("app.services.wikimedia_commons.trace_http_call") as request:
        request.return_value = type(
            "Response",
            (),
            {"raise_for_status": lambda self: None, "json": lambda self: _payload(_page(10))},
        )()
        items = wikimedia_commons.search_videos("city", 5, VideoAspect.landscape)

    assert len(items) == 1
    call = request.call_args
    assert call.args[0] == "GET"
    assert call.args[2] == wikimedia_commons.API_URL
    assert "MoneyPrinterTurbo" in call.kwargs["headers"]["User-Agent"]
    assert call.kwargs["params"]["iiextmetadatafilter"] == wikimedia_commons.EXTMETADATA_FIELDS
