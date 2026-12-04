from pathlib import Path

import pytest

from app.services.solo_stack_assets import (
    SoloStackAssetError,
    media_rights_for_asset,
    publication_eligible_b_roll,
    record_media_rights,
    register_asset,
)


def _register_broll(tmp_path: Path, *, source_url="https://media.example/clip.mp4"):
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"\x00\x00\x00\x18ftypisom0000" + b"x" * 128)
    project = tmp_path / "episode"
    register_asset(
        source,
        project,
        asset_id="licensed-clip",
        product="Generic",
        asset_type="stock_b_roll",
        source_url=source_url,
        notes="Third-party supporting footage",
    )
    return project, source


def test_third_party_broll_requires_original_source_url(tmp_path):
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"\x00\x00\x00\x18ftypisom0000" + b"x" * 128)
    with pytest.raises(SoloStackAssetError, match="original source URL"):
        register_asset(
            source,
            tmp_path / "episode",
            asset_id="clip",
            product="Generic",
            asset_type="stock_b_roll",
        )


def test_unknown_or_unreviewed_license_is_not_publication_eligible(tmp_path):
    project, _source = _register_broll(tmp_path)
    pending = record_media_rights(
        project,
        asset_id="licensed-clip",
        license_name=None,
        license_url=None,
        attribution="",
        restrictions="",
        checked_at="2026-12-04",
    )
    assert pending["rights_state"] == "pending_review"
    assert pending["eligible_for_publication"] is False
    assert publication_eligible_b_roll(project) == []


def test_operator_cannot_clear_broll_without_specific_license_terms(tmp_path):
    project, _source = _register_broll(tmp_path)
    with pytest.raises(SoloStackAssetError, match="Cannot confirm publication eligibility"):
        record_media_rights(
            project,
            asset_id="licensed-clip",
            license_name="Unknown",
            license_url=None,
            attribution="Creator",
            restrictions="Commercial reuse",
            checked_at="2026-12-04",
            operator_confirmed=True,
            confirmed_at="2026-12-04",
        )


def test_explicitly_reviewed_broll_records_license_attribution_and_restrictions(tmp_path):
    project, _source = _register_broll(tmp_path)
    record = record_media_rights(
        project,
        asset_id="licensed-clip",
        license_name="Creative Commons Attribution 4.0",
        license_url="https://creativecommons.org/licenses/by/4.0/",
        attribution="Creator Name",
        restrictions="Credit creator and link to the licence",
        checked_at="2026-12-04",
        operator_confirmed=True,
        confirmed_at="2026-12-04",
    )
    assert record["rights_state"] == "operator_reviewed"
    assert record["eligible_for_publication"] is True
    assert record["source_url"] == "https://media.example/clip.mp4"

    eligible = publication_eligible_b_roll(project)
    assert len(eligible) == 1
    assert eligible[0]["rights"]["license_name"] == "Creative Commons Attribution 4.0"
    assert eligible[0]["rights"]["attribution"] == "Creator Name"


def test_broll_rights_become_ineligible_if_asset_bytes_change(tmp_path):
    project, source = _register_broll(tmp_path)
    record_media_rights(
        project,
        asset_id="licensed-clip",
        license_name="Creative Commons Attribution 4.0",
        license_url="https://creativecommons.org/licenses/by/4.0/",
        attribution="Creator Name",
        restrictions="Credit creator",
        checked_at="2026-12-04",
        operator_confirmed=True,
        confirmed_at="2026-12-04",
    )
    source_copy = project / "assets" / "licensed-clip.mp4"
    source_copy.write_bytes(b"tampered")

    rights = media_rights_for_asset(project, "licensed-clip")
    assert rights is not None
    assert rights["eligible_for_publication"] is False
    assert publication_eligible_b_roll(project) == []


def test_broll_rights_require_https_license_url(tmp_path):
    project, _source = _register_broll(tmp_path)
    with pytest.raises(SoloStackAssetError, match="HTTPS"):
        record_media_rights(
            project,
            asset_id="licensed-clip",
            license_name="Some licence",
            license_url="http://example.com/licence",
            attribution="Creator",
            restrictions="Restrictions",
            checked_at="2026-12-04",
        )
