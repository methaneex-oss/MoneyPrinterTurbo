from app.models.schema import MaterialInfo
from app.services.material import _material_source_record


def test_persists_public_stock_license_metadata_but_never_clears_publication():
    item = MaterialInfo(
        provider="wikimedia_commons",
        url="https://upload.wikimedia.org/example.mp4",
        duration=12,
        source_info={
            "provider": "wikimedia_commons",
            "source_page": "https://commons.wikimedia.org/wiki/File:Example.mp4",
            "license_name": "CC BY 4.0",
            "license_url": "https://creativecommons.org/licenses/by/4.0/?tracking=private",
            "creator": "Example Creator",
            "attribution": "Example Creator / Wikimedia Commons",
            "attribution_required": True,
            "restrictions": "Attribution required",
            "rights_state": "metadata_available",
            "publication_eligible": True,
        },
    )

    record = _material_source_record(item, "/private/runtime/tasks/task/clip.mp4")

    assert record["local_file"] == "clip.mp4"
    assert record["source_page"] == "https://commons.wikimedia.org/wiki/File:Example.mp4"
    assert record["license_name"] == "CC BY 4.0"
    assert record["license_url"] == "https://creativecommons.org/licenses/by/4.0/"
    assert record["attribution"] == "Example Creator / Wikimedia Commons"
    assert record["attribution_required"] is True
    assert record["rights_state"] == "pending_review"
    assert record["publication_eligible"] is False
    assert "/private/" not in str(record)


def test_does_not_persist_untrusted_http_or_control_character_license_metadata():
    item = MaterialInfo(
        provider="internet_archive",
        url="https://archive.org/download/example/clip.mp4",
        duration=8,
        source_info={
            "source_page": "https://archive.org/details/example",
            "license_name": "CC BY 4.0\nInjected",
            "license_url": "http://example.com/license",
            "attribution": "Creator\nInjected",
            "restrictions": "Unknown",
        },
    )

    record = _material_source_record(item, "/tmp/clip.mp4")

    assert "license_name" not in record
    assert "license_url" not in record
    assert "attribution" not in record
    assert record["rights_state"] == "unknown"
    assert record["publication_eligible"] is False
