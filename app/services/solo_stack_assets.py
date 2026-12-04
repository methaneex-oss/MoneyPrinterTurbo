"""Evidence-first local asset library for Solo Stack episodes."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

MAX_ASSET_BYTES = 100 * 1024 * 1024
_ALLOWED = {".png", ".jpg", ".jpeg", ".webp", ".mp4", ".mov", ".webm"}
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


class SoloStackAssetError(ValueError):
    """Invalid asset or evidence record."""


def _safe_name(value: str) -> str:
    if not isinstance(value, str) or not _NAME.fullmatch(value):
        raise SoloStackAssetError("Name must use 1–80 letters, digits, dots, underscores or hyphens.")
    if value in {".", ".."}:
        raise SoloStackAssetError("Invalid name.")
    return value


def _safe_product(value: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 120:
        raise SoloStackAssetError("Product name must contain 1–120 characters.")
    if _CONTROL.search(value):
        raise SoloStackAssetError("Product name contains invalid control characters.")
    return value.strip()


def validate_source_url(value: str | None) -> str | None:
    if value in (None, ""):
        return None
    if not isinstance(value, str) or _CONTROL.search(value):
        raise SoloStackAssetError("Source URL contains invalid characters.")
    parsed = urlsplit(value.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise SoloStackAssetError("Source URL must be an absolute HTTP(S) URL.")
    if parsed.username is not None or parsed.password is not None:
        raise SoloStackAssetError("Credentials are not allowed in source URLs.")
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))


def _manifest_path(project_dir: Path) -> Path:
    return project_dir / "solo_stack_manifest.json"


def _load_manifest(project_dir: Path) -> dict:
    path = _manifest_path(project_dir)
    if not path.exists():
        return {"schema_version": 1, "assets": [], "evidence": [], "rights": []}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SoloStackAssetError("The Solo Stack manifest is unreadable.") from exc
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise SoloStackAssetError("Unsupported Solo Stack manifest schema.")
    if not isinstance(payload.get("assets"), list) or not isinstance(payload.get("evidence"), list):
        raise SoloStackAssetError("Malformed Solo Stack manifest collections.")
    if "rights" not in payload:
        payload["rights"] = []
    if not isinstance(payload.get("rights"), list):
        raise SoloStackAssetError("Malformed Solo Stack rights collection.")
    return payload


def _save_manifest(project_dir: Path, payload: dict) -> None:
    project_dir.mkdir(parents=True, exist_ok=True)
    destination = _manifest_path(project_dir)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=project_dir,
            prefix=".solo-stack-manifest-", suffix=".tmp", delete=False,
        ) as handle:
            temporary = Path(handle.name)
            handle.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def register_asset(
    source_path: str | Path,
    project_dir: str | Path,
    *,
    asset_id: str,
    product: str,
    asset_type: str,
    source_url: str | None = None,
    captured_at: str | None = None,
    notes: str = "",
) -> dict:
    """Copy one genuine local capture into the episode library and record provenance."""
    asset_id = _safe_name(asset_id)
    product = _safe_product(product)
    if asset_type not in {"screenshot", "screen_recording", "demo_media", "logo", "stock_b_roll"}:
        raise SoloStackAssetError("Unsupported asset type.")
    source = Path(source_path)
    if source.is_symlink() or not source.is_file():
        raise SoloStackAssetError("Asset must be a regular file, not a symlink.")
    suffix = source.suffix.lower()
    if suffix not in _ALLOWED:
        raise SoloStackAssetError("Unsupported asset format.")
    size = source.stat().st_size
    if size <= 0 or size > MAX_ASSET_BYTES:
        raise SoloStackAssetError("Asset must be between 1 byte and 100 MiB.")
    image_suffixes = {".png", ".jpg", ".jpeg", ".webp"}
    video_suffixes = {".mp4", ".mov", ".webm"}
    if suffix in image_suffixes:
        if asset_type not in {"screenshot", "logo"}:
            raise SoloStackAssetError(
                "Image files must be registered as screenshot or logo assets."
            )
        try:
            from PIL import Image
            with Image.open(source) as image:
                image.verify()
        except Exception as exc:
            raise SoloStackAssetError("Image asset is not a valid decodable image.") from exc
    elif suffix in video_suffixes:
        if asset_type not in {"screen_recording", "demo_media", "stock_b_roll"}:
            raise SoloStackAssetError(
                "Video files must be registered as screen_recording or demo_media assets."
            )
        with source.open("rb") as media:
            header = media.read(16)
        is_mp4 = suffix in {".mp4", ".mov"} and len(header) >= 8 and header[4:8] == b"ftyp"
        is_webm = suffix == ".webm" and header.startswith(bytes.fromhex("1a45dfa3"))
        if not (is_mp4 or is_webm):
            raise SoloStackAssetError("Video asset does not have a valid MP4/MOV or WebM container header.")
    if captured_at:
        try:
            date.fromisoformat(captured_at)
        except ValueError as exc:
            raise SoloStackAssetError("captured_at must be an ISO date (YYYY-MM-DD).") from exc
    source_url = validate_source_url(source_url)
    if asset_type == "stock_b_roll" and source_url is None:
        raise SoloStackAssetError("Third-party B-roll requires its original source URL.")
    if not isinstance(notes, str) or len(notes) > 2000 or _CONTROL.search(notes):
        raise SoloStackAssetError("Notes must be plain text of at most 2,000 characters.")
    project = Path(project_dir).resolve()
    assets_dir = project / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    target = assets_dir / f"{asset_id}{suffix}"
    if target.exists():
        raise SoloStackAssetError("An asset with this ID already exists; choose a new ID.")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    temporary = target.with_name(target.name + ".tmp")
    try:
        shutil.copyfile(source, temporary)
        os.replace(temporary, target)
        manifest = _load_manifest(project)
        if any(item.get("asset_id") == asset_id for item in manifest["assets"]):
            target.unlink(missing_ok=True)
            raise SoloStackAssetError("Asset ID already exists in the manifest.")
        record = {
            "asset_id": asset_id, "product": product, "asset_type": asset_type,
            "file": f"assets/{target.name}", "sha256": digest, "bytes": size,
            "source_url": source_url, "captured_at": captured_at,
            "notes": notes.strip(),
        }
        manifest["assets"].append(record)
        _save_manifest(project, manifest)
        return record
    except Exception:
        temporary.unlink(missing_ok=True)
        if target.exists():
            target.unlink(missing_ok=True)
        raise


def add_evidence(
    project_dir: str | Path,
    *,
    claim_id: str,
    product: str,
    claim: str,
    source_url: str,
    publisher: str,
    checked_at: str,
    value: str | None = None,
    currency: str | None = None,
    plan: str | None = None,
) -> dict:
    """Record a sourced claim; never treats an unverified assertion as evidence."""
    claim_id, product = _safe_name(claim_id), _safe_product(product)
    if not isinstance(claim, str) or not claim.strip() or len(claim) > 2000:
        raise SoloStackAssetError("Evidence claim must contain 1–2,000 characters.")
    if not isinstance(publisher, str) or not publisher.strip() or len(publisher) > 160:
        raise SoloStackAssetError("Publisher is required.")
    source_url = validate_source_url(source_url)
    if source_url is None:
        raise SoloStackAssetError("A source URL is required for every evidence claim.")
    if _CONTROL.search(claim) or _CONTROL.search(publisher):
        raise SoloStackAssetError("Evidence text contains invalid control characters.")
    try:
        date.fromisoformat(checked_at)
    except (TypeError, ValueError) as exc:
        raise SoloStackAssetError("checked_at must be an ISO date (YYYY-MM-DD).") from exc
    for field_name, field_value in (("value", value), ("currency", currency), ("plan", plan)):
        if field_value is not None and (
            not isinstance(field_value, str)
            or len(field_value) > 160
            or _CONTROL.search(field_value)
        ):
            raise SoloStackAssetError(f"{field_name} must be plain text of at most 160 characters.")
    project = Path(project_dir).resolve()
    manifest = _load_manifest(project)
    if any(item.get("claim_id") == claim_id for item in manifest["evidence"]):
        raise SoloStackAssetError("Evidence claim ID already exists.")
    record = {
        "claim_id": claim_id, "product": product, "claim": claim.strip(),
        "source_url": source_url, "publisher": publisher.strip(),
        "checked_at": checked_at, "value": value, "currency": currency, "plan": plan,
    }
    manifest["evidence"].append(record)
    _save_manifest(project, manifest)
    return record



def verified_assets_for_products(
    project_dir: str | Path,
    products: list[str] | tuple[str, ...],
) -> list[dict]:
    """Return intact, path-safe captures for the products in this episode.

    A manifest entry is only eligible when its product matches exactly (case
    insensitive), its file remains inside the asset library, its type/extension
    are supported, and its bytes still match the recorded SHA-256 digest.
    Corrupt or stale individual entries are skipped rather than poisoning a
    video-generation task.
    """
    project = Path(project_dir).resolve()
    manifest = _load_manifest(project)
    wanted = {
        value.strip().casefold()
        for value in products
        if isinstance(value, str) and value.strip()
    }
    if not wanted:
        return []

    verified = []
    for record in manifest["assets"]:
        if not isinstance(record, dict):
            continue
        product = record.get("product")
        if not isinstance(product, str) or product.casefold() not in wanted:
            continue
        if record.get("asset_type") not in {
            "screenshot", "screen_recording", "demo_media", "logo"
        }:
            continue
        relative_value = record.get("file")
        digest = record.get("sha256")
        if not isinstance(relative_value, str) or not isinstance(digest, str):
            continue
        relative = Path(relative_value)
        if (
            not relative.parts
            or relative.is_absolute()
            or ".." in relative.parts
            or relative.parts[0] != "assets"
        ):
            continue
        unresolved = project / relative
        if unresolved.is_symlink():
            continue
        target = unresolved.resolve()
        if project not in target.parents or not target.is_file():
            continue
        if target.suffix.lower() not in _ALLOWED:
            continue
        try:
            size = target.stat().st_size
            if size <= 0 or size > MAX_ASSET_BYTES:
                continue
            actual_digest = hashlib.sha256(target.read_bytes()).hexdigest()
        except OSError:
            continue
        if actual_digest != digest:
            continue
        verified.append({**record, "path": str(target)})
    return verified


def evidence_for_products(
    project_dir: str | Path,
    products: list[str] | tuple[str, ...],
    *,
    max_age_days: int = 30,
) -> list[dict]:
    """Return source-backed operator evidence with an explicit freshness flag.

    Records are not independently fact-checked here. A recent checked_at date
    means only that the channel operator recorded the source recently.
    """
    project = Path(project_dir).resolve()
    manifest = _load_manifest(project)
    wanted = {
        value.strip().casefold()
        for value in products
        if isinstance(value, str) and value.strip()
    }
    if not wanted:
        return []
    try:
        freshness_window = max(1, min(365, int(max_age_days)))
    except (TypeError, ValueError):
        freshness_window = 30

    today = date.today()
    result = []
    for record in manifest["evidence"]:
        if not isinstance(record, dict):
            continue
        product = record.get("product")
        if not isinstance(product, str) or product.casefold() not in wanted:
            continue
        source_url = record.get("source_url")
        publisher = record.get("publisher")
        claim = record.get("claim")
        checked_at = record.get("checked_at")
        if not all(isinstance(value, str) and value.strip() for value in (
            source_url, publisher, claim, checked_at
        )):
            continue
        try:
            checked_date = date.fromisoformat(checked_at)
            safe_url = validate_source_url(source_url)
        except (ValueError, SoloStackAssetError):
            continue
        age_days = (today - checked_date).days
        result.append({
            **record,
            "source_url": safe_url,
            "age_days": age_days,
            "is_current": 0 <= age_days <= freshness_window,
        })
    return result




def record_media_rights(
    project_dir: str | Path,
    *,
    asset_id: str,
    license_name: str | None,
    license_url: str | None,
    attribution: str,
    restrictions: str,
    checked_at: str,
    operator_confirmed: bool = False,
    confirmed_at: str | None = None,
) -> dict:
    """Record third-party B-roll terms; publication eligibility fails closed.

    A provider name or public download URL is not a licence. Eligibility is
    granted only after the operator records a specific licence URL, attribution
    and restrictions, then explicitly confirms review. This is an operator
    attestation, not a legal opinion or independent rights verification.
    """
    asset_id = _safe_name(asset_id)
    if not isinstance(operator_confirmed, bool):
        raise SoloStackAssetError("operator_confirmed must be a boolean.")
    try:
        date.fromisoformat(checked_at)
    except (TypeError, ValueError) as exc:
        raise SoloStackAssetError("checked_at must be an ISO date (YYYY-MM-DD).") from exc

    project = Path(project_dir).resolve()
    manifest = _load_manifest(project)
    asset = next(
        (item for item in manifest["assets"]
         if isinstance(item, dict) and item.get("asset_id") == asset_id),
        None,
    )
    if asset is None:
        raise SoloStackAssetError("B-roll asset ID was not found.")
    if asset.get("asset_type") != "stock_b_roll":
        raise SoloStackAssetError("Rights records are only accepted for stock_b_roll assets.")
    if not verify_asset(project, asset_id):
        raise SoloStackAssetError("B-roll asset failed integrity verification.")
    source_url = validate_source_url(asset.get("source_url"))
    if source_url is None:
        raise SoloStackAssetError("B-roll asset has no original source URL.")

    if license_name is not None and (
        not isinstance(license_name, str) or len(license_name.strip()) > 160
        or _CONTROL.search(license_name)
    ):
        raise SoloStackAssetError("license_name must be plain text of at most 160 characters.")
    if license_url not in (None, ""):
        license_url = validate_source_url(license_url)
        if license_url is None or urlsplit(license_url).scheme != "https":
            raise SoloStackAssetError("Licence URL must use HTTPS.")
    else:
        license_url = None
    for field_name, field_value in (
        ("attribution", attribution), ("restrictions", restrictions)
    ):
        if (
            not isinstance(field_value, str) or len(field_value) > 2000
            or _CONTROL.search(field_value)
        ):
            raise SoloStackAssetError(
                f"{field_name} must be plain text of at most 2,000 characters."
            )

    normalized_license = (license_name or "").strip()
    has_terms = bool(
        normalized_license
        and normalized_license.casefold() not in {"unknown", "not identified", "unverified"}
        and license_url
        and attribution.strip()
        and restrictions.strip()
    )
    if operator_confirmed and not has_terms:
        raise SoloStackAssetError(
            "Cannot confirm publication eligibility without a named licence, HTTPS licence URL, attribution and restrictions."
        )
    if operator_confirmed:
        try:
            date.fromisoformat(confirmed_at)
        except (TypeError, ValueError) as exc:
            raise SoloStackAssetError(
                "confirmed_at must be an ISO date when operator_confirmed is true."
            ) from exc
        rights_state = "operator_reviewed"
    else:
        confirmed_at = None
        rights_state = "pending_review"

    record = {
        "asset_id": asset_id,
        "asset_sha256": asset["sha256"],
        "source_url": source_url,
        "license_name": normalized_license or "Unknown",
        "license_url": license_url,
        "attribution": attribution.strip(),
        "restrictions": restrictions.strip(),
        "checked_at": checked_at,
        "rights_state": rights_state,
        "operator_confirmed": bool(operator_confirmed),
        "confirmed_at": confirmed_at,
        "eligible_for_publication": rights_state == "operator_reviewed",
    }
    manifest["rights"] = [
        item for item in manifest["rights"]
        if not isinstance(item, dict) or item.get("asset_id") != asset_id
    ]
    manifest["rights"].append(record)
    _save_manifest(project, manifest)
    return record


def media_rights_for_asset(project_dir: str | Path, asset_id: str) -> dict | None:
    """Return current rights metadata; stale/missing/tampered assets are ineligible."""
    asset_id = _safe_name(asset_id)
    project = Path(project_dir).resolve()
    manifest = _load_manifest(project)
    asset = next(
        (item for item in manifest["assets"]
         if isinstance(item, dict) and item.get("asset_id") == asset_id),
        None,
    )
    if asset is None or asset.get("asset_type") != "stock_b_roll":
        return None
    record = next(
        (item for item in manifest["rights"]
         if isinstance(item, dict) and item.get("asset_id") == asset_id),
        None,
    )
    if record is None:
        return None
    intact = verify_asset(project, asset_id)
    same_digest = record.get("asset_sha256") == asset.get("sha256")
    same_source = record.get("source_url") == asset.get("source_url")
    try:
        license_url = validate_source_url(record.get("license_url"))
        license_is_https = bool(
            license_url and urlsplit(license_url).scheme == "https"
        )
        date.fromisoformat(record.get("checked_at", ""))
        date.fromisoformat(record.get("confirmed_at", ""))
    except (TypeError, ValueError, SoloStackAssetError):
        license_is_https = False
    license_name = record.get("license_name")
    eligible = bool(
        intact and same_digest and same_source and license_is_https
        and record.get("rights_state") == "operator_reviewed"
        and record.get("operator_confirmed") is True
        and isinstance(license_name, str)
        and license_name.strip().casefold() not in {"", "unknown", "not identified", "unverified"}
        and isinstance(record.get("attribution"), str) and record["attribution"].strip()
        and isinstance(record.get("restrictions"), str) and record["restrictions"].strip()
    )
    return {**record, "eligible_for_publication": eligible}


def publication_eligible_b_roll(project_dir: str | Path) -> list[dict]:
    """Return only intact third-party B-roll with an explicit operator review."""
    project = Path(project_dir).resolve()
    manifest = _load_manifest(project)
    eligible = []
    for asset in manifest["assets"]:
        if not isinstance(asset, dict) or asset.get("asset_type") != "stock_b_roll":
            continue
        asset_id = asset.get("asset_id")
        if not isinstance(asset_id, str):
            continue
        rights = media_rights_for_asset(project, asset_id)
        if rights and rights["eligible_for_publication"]:
            eligible.append({**asset, "rights": rights, "path": str((project / asset["file"]).resolve())})
    return eligible

def verify_asset(project_dir: str | Path, asset_id: str) -> bool:
    """Verify stored asset bytes against their immutable manifest digest."""
    asset_id = _safe_name(asset_id)
    project = Path(project_dir).resolve()
    manifest = _load_manifest(project)
    record = next(
        (
            item for item in manifest["assets"]
            if isinstance(item, dict) and item.get("asset_id") == asset_id
        ),
        None,
    )
    if record is None:
        raise SoloStackAssetError("Asset ID was not found.")
    if not isinstance(record.get("file"), str) or not isinstance(record.get("sha256"), str):
        raise SoloStackAssetError("Manifest asset record is malformed.")
    relative = Path(record["file"])
    if not relative.parts or relative.is_absolute() or ".." in relative.parts or relative.parts[0] != "assets":
        raise SoloStackAssetError("Manifest contains an unsafe asset path.")
    unresolved = project / relative
    if unresolved.is_symlink():
        return False
    target = unresolved.resolve()
    if project not in target.parents or not target.is_file():
        return False
    if target.suffix.lower() not in _ALLOWED:
        return False
    try:
        if target.stat().st_size <= 0 or target.stat().st_size > MAX_ASSET_BYTES:
            return False
        actual_digest = hashlib.sha256(target.read_bytes()).hexdigest()
    except OSError:
        return False
    return actual_digest == record.get("sha256")
