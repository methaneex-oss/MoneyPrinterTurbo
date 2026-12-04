import json
from datetime import date, timedelta

import pytest
from PIL import Image

from app.services.solo_stack_assets import (
    SoloStackAssetError,
    add_evidence,
    evidence_for_products,
    register_asset,
    validate_source_url,
    verified_assets_for_products,
    verify_asset,
)


def _image(path, color=(20, 40, 60)):
    Image.new("RGB", (16, 16), color).save(path)
    return path


def test_registers_real_capture_and_returns_only_intact_product_assets(tmp_path):
    source = _image(tmp_path / "capture.png")
    project = tmp_path / "episode"
    record = register_asset(
        source,
        project,
        asset_id="chatgpt-home",
        product="ChatGPT",
        asset_type="screenshot",
        source_url="https://chatgpt.com/overview/?campaign=private",
        captured_at="2026-12-04",
        notes="Operator-captured product page",
    )

    assert record["file"] == "assets/chatgpt-home.png"
    assert record["source_url"] == "https://chatgpt.com/overview/"
    assert verify_asset(project, "chatgpt-home") is True
    assert len(verified_assets_for_products(project, ["chatgpt"])) == 1
    assert verified_assets_for_products(project, ["Canva"]) == []


def test_rejects_fake_images_invalid_urls_and_media_type_mismatch(tmp_path):
    fake = tmp_path / "fake.png"
    fake.write_bytes(b"not an image")
    with pytest.raises(SoloStackAssetError, match="decodable image"):
        register_asset(
            fake, tmp_path / "episode", asset_id="fake",
            product="Tool", asset_type="screenshot",
        )

    real = _image(tmp_path / "real.png")
    with pytest.raises(SoloStackAssetError, match="Image files"):
        register_asset(
            real, tmp_path / "episode", asset_id="wrong-type",
            product="Tool", asset_type="screen_recording",
        )

    for url in ("file:///etc/passwd", "https://user:pass@example.com/", "javascript:alert(1)"):
        with pytest.raises(SoloStackAssetError):
            validate_source_url(url)


def test_rejects_symlinked_uploads_and_duplicate_asset_ids(tmp_path):
    source = _image(tmp_path / "capture.png")
    link = tmp_path / "link.png"
    link.symlink_to(source)
    project = tmp_path / "episode"

    with pytest.raises(SoloStackAssetError, match="symlink"):
        register_asset(
            link, project, asset_id="linked",
            product="Tool", asset_type="screenshot",
        )

    register_asset(
        source, project, asset_id="one",
        product="Tool", asset_type="screenshot",
    )
    with pytest.raises(SoloStackAssetError, match="already exists"):
        register_asset(
            source, project, asset_id="one",
            product="Tool", asset_type="screenshot",
        )


def test_detects_asset_tampering_and_symlink_replacement(tmp_path):
    source = _image(tmp_path / "capture.png")
    project = tmp_path / "episode"
    register_asset(
        source, project, asset_id="one",
        product="Tool", asset_type="screenshot",
    )
    stored = project / "assets" / "one.png"
    _image(stored, color=(90, 80, 70))

    assert verify_asset(project, "one") is False
    assert verified_assets_for_products(project, ["Tool"]) == []

    stored.unlink()
    replacement = project / "assets" / "replacement.png"
    _image(replacement)
    stored.symlink_to(replacement)
    assert verify_asset(project, "one") is False
    assert verified_assets_for_products(project, ["Tool"]) == []


def test_records_source_backed_evidence_and_marks_stale_claims(tmp_path):
    project = tmp_path / "episode"
    today = date.today()
    add_evidence(
        project,
        claim_id="current-price",
        product="ChatGPT",
        claim="Current price shown on the official pricing page.",
        source_url="https://chatgpt.com/pricing/",
        publisher="OpenAI",
        checked_at=today.isoformat(),
        value="$20",
        currency="USD",
        plan="Plus",
    )
    add_evidence(
        project,
        claim_id="stale-limit",
        product="ChatGPT",
        claim="Previously observed plan limit.",
        source_url="https://help.openai.com/",
        publisher="OpenAI Help Center",
        checked_at=(today - timedelta(days=31)).isoformat(),
        value="Old limit",
        plan="Free",
    )
    add_evidence(
        project,
        claim_id="other-product",
        product="Canva",
        claim="Canva claim.",
        source_url="https://www.canva.com/pricing/",
        publisher="Canva",
        checked_at=today.isoformat(),
    )

    records = evidence_for_products(project, ["chatgpt"])
    assert {item["claim_id"] for item in records} == {"current-price", "stale-limit"}
    current = next(item for item in records if item["claim_id"] == "current-price")
    stale = next(item for item in records if item["claim_id"] == "stale-limit")
    assert current["is_current"] is True
    assert current["age_days"] == 0
    assert stale["is_current"] is False


def test_evidence_requires_valid_source_publisher_and_checked_date(tmp_path):
    project = tmp_path / "episode"
    common = {
        "project_dir": project,
        "claim_id": "claim-one",
        "product": "Tool",
        "claim": "A sourced claim.",
        "source_url": "https://example.com/pricing",
        "publisher": "Example",
        "checked_at": "2026-12-04",
    }
    with pytest.raises(SoloStackAssetError, match="source URL"):
        add_evidence(**{**common, "source_url": ""})
    with pytest.raises(SoloStackAssetError, match="checked_at"):
        add_evidence(**{**common, "checked_at": "yesterday"})
    with pytest.raises(SoloStackAssetError, match="publisher"):
        add_evidence(**{**common, "publisher": ""})
    with pytest.raises(SoloStackAssetError, match="plain text"):
        add_evidence(**{**common, "value": "bad\nvalue"})


def test_manifest_schema_corruption_fails_closed(tmp_path):
    project = tmp_path / "episode"
    project.mkdir()
    (project / "solo_stack_manifest.json").write_text(
        json.dumps({"schema_version": 99, "assets": [], "evidence": []}),
        encoding="utf-8",
    )
    with pytest.raises(SoloStackAssetError, match="schema"):
        evidence_for_products(project, ["Tool"])
