"""Rights-aware video search for Wikimedia Commons."""

from __future__ import annotations

from datetime import datetime, timezone
from html.parser import HTMLParser
import math
from typing import Any
from urllib.parse import urlsplit

import requests
from loguru import logger

from app.models.schema import MaterialInfo, VideoAspect
from app.utils.request_logging import trace_http_call

API_URL = "https://commons.wikimedia.org/w/api.php"
USER_AGENT = "MoneyPrinterTurbo/1.0 (https://github.com/harry0703/MoneyPrinterTurbo)"
MAX_RESULTS = 20
EXTMETADATA_FIELDS = (
    "LicenseShortName|LicenseUrl|UsageTerms|Artist|Credit|Attribution|"
    "AttributionRequired|Restrictions|NonFree|Copyrighted|ImageDescription"
)


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def _plain_text(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    parser = _TextExtractor()
    try:
        parser.feed(value)
        parser.close()
    except Exception:
        return ""
    return " ".join(" ".join(parser.parts).split())


def _public_url(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = urlsplit(value.strip())
    except ValueError:
        return None
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        return None
    return value.strip()


def _metadata_value(metadata: dict, key: str) -> str:
    value = metadata.get(key)
    if isinstance(value, dict):
        value = value.get("value")
    return _plain_text(value)


def _truthy_metadata(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "yes"}


def _parse_page(page: Any, search_term: str, minimum_duration: int, aspect: VideoAspect):
    if not isinstance(page, dict):
        return None
    imageinfo = page.get("imageinfo")
    if not isinstance(imageinfo, list) or not imageinfo or not isinstance(imageinfo[0], dict):
        return None
    info = imageinfo[0]
    if str(info.get("mediatype", "")).upper() != "VIDEO":
        return None
    mime = str(info.get("mime", "")).lower()
    if not mime.startswith("video/"):
        return None
    try:
        duration = float(info.get("duration"))
        width = int(info.get("width"))
        height = int(info.get("height"))
    except (OverflowError, TypeError, ValueError):
        return None
    if not math.isfinite(duration) or duration < max(1, minimum_duration) or width <= 0 or height <= 0:
        return None
    if aspect == VideoAspect.portrait and height <= width:
        return None
    if aspect == VideoAspect.landscape and width <= height:
        return None
    if aspect == VideoAspect.square and width != height:
        return None

    download_url = _public_url(info.get("url"))
    if not download_url or urlsplit(download_url).hostname != "upload.wikimedia.org":
        return None
    source_page = _public_url(info.get("descriptionurl"))
    if not source_page or urlsplit(source_page).hostname != "commons.wikimedia.org":
        return None

    raw_metadata = info.get("extmetadata")
    metadata = raw_metadata if isinstance(raw_metadata, dict) else {}
    license_name = _metadata_value(metadata, "LicenseShortName")
    license_url = _public_url(
        metadata.get("LicenseUrl", {}).get("value")
        if isinstance(metadata.get("LicenseUrl"), dict)
        else metadata.get("LicenseUrl")
    )
    usage_terms = _metadata_value(metadata, "UsageTerms")
    if not license_name or not license_url or _truthy_metadata(_metadata_value(metadata, "NonFree")):
        return None

    artist = _metadata_value(metadata, "Artist")
    attribution = _metadata_value(metadata, "Attribution")
    credit = _metadata_value(metadata, "Credit")
    restrictions = _metadata_value(metadata, "Restrictions")
    license_info = {
        "name": license_name,
        "url": license_url,
        "usage_terms": usage_terms,
        "attribution": attribution,
        "credit": credit,
        "attribution_required": _truthy_metadata(
            _metadata_value(metadata, "AttributionRequired")
        ),
    }
    if restrictions:
        license_info["restrictions"] = restrictions

    source_info = {
        "provider": "wikimedia_commons",
        "search_term": search_term,
        "asset_id": str(page.get("pageid") or page.get("title") or ""),
        "file_title": str(page.get("title") or ""),
        "source_page": source_page,
        "creator": {"name": artist} if artist else None,
        "license": license_info,
        "description": _metadata_value(metadata, "ImageDescription"),
        "retrieved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sha1": str(info.get("sha1") or ""),
        "preview_url": _public_url(info.get("thumburl")),
        "rendition": {"width": width, "height": height, "id": "original"},
    }
    source_info = {key: value for key, value in source_info.items() if value not in (None, "")}
    return MaterialInfo(
        provider="wikimedia_commons",
        url=download_url,
        duration=max(1, int(math.floor(duration))),
        source_info=source_info,
    )


def parse_search_response(
    payload: Any,
    search_term: str,
    minimum_duration: int,
    video_aspect: VideoAspect,
) -> list[MaterialInfo]:
    """Parse API responses into validated, licensed, deduplicated video candidates."""
    query = payload.get("query") if isinstance(payload, dict) else None
    pages = query.get("pages") if isinstance(query, dict) else None
    if isinstance(pages, dict):
        page_items = pages.values()
    elif isinstance(pages, list):
        page_items = pages
    else:
        return []

    results = []
    seen: set[str] = set()
    for page in page_items:
        item = _parse_page(page, search_term, minimum_duration, VideoAspect(video_aspect))
        if item is None:
            continue
        source = item.source_info or {}
        identity = source.get("sha1") or source.get("asset_id") or item.url
        if identity in seen:
            continue
        seen.add(identity)
        results.append(item)
    return results


def search_videos(
    search_term: str,
    minimum_duration: int,
    video_aspect: VideoAspect = VideoAspect.portrait,
) -> list[MaterialInfo]:
    """Search Commons' public Action API; no API key or third-party account required."""
    params = {
        "action": "query",
        "format": "json",
        "formatversion": "2",
        "generator": "search",
        "gsrsearch": f"{search_term} filetype:video",
        "gsrnamespace": "6",
        "gsrlimit": str(MAX_RESULTS),
        "prop": "imageinfo",
        "iiprop": "url|size|sha1|mime|mediatype|extmetadata",
        "iiurlwidth": "320",
        "iiextmetadatalanguage": "en",
        "iiextmetadatafilter": EXTMETADATA_FIELDS,
    }
    try:
        response = trace_http_call(
            "GET",
            requests.get,
            API_URL,
            params=params,
            headers={"User-Agent": USER_AGENT},
            timeout=(15, 45),
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict) or "error" in payload:
            logger.warning("Wikimedia Commons returned an unsupported search response")
            return []
        return parse_search_response(
            payload, search_term, minimum_duration, VideoAspect(video_aspect)
        )
    except (requests.RequestException, ValueError, TypeError) as exc:
        logger.warning(
            "Wikimedia Commons video search failed: "
            f"error={type(exc).__name__}, detail={exc}"
        )
        return []
