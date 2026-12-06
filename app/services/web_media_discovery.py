"""Authorized web-media discovery through public media APIs and curated official pages.

This module deliberately avoids arbitrary search-result scraping. It queries the
Wikimedia Commons API and only inspects official pages explicitly configured by
the operator, extracting direct MP4 sources hosted on allowlisted domains.
"""
from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from html import unescape
from html.parser import HTMLParser
from typing import Any
from urllib.parse import quote, urljoin, urlsplit

import requests
from loguru import logger

from app.config import config
from app.models.schema import MaterialInfo, VideoAspect
from app.services.material import _get_tls_verify, _matches_video_aspect

_COMMONS_API = "https://commons.wikimedia.org/w/api.php"
_DURATION = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})(?:\.(\d+))?")
_ISO_DURATION = re.compile(
    r"^PT(?:(\d+(?:\.\d+)?)H)?(?:(\d+(?:\.\d+)?)M)?(?:(\d+(?:\.\d+)?)S)?$",
    re.IGNORECASE,
)


def _metadata_text(value: Any) -> str:
    """Convert MediaWiki metadata values to bounded plain text."""
    if isinstance(value, dict):
        value = value.get("value", "")
    text = unescape(str(value or ""))
    text = re.sub(r"<[^>]*>", " ", text)
    return re.sub(r"\s+", " ", text).strip()[:2000]


def _safe_metadata_url(value: Any) -> str:
    raw = _metadata_text(value)
    try:
        parsed = urlsplit(raw)
    except ValueError:
        return ""
    if parsed.scheme not in {"https", "http"} or not parsed.hostname:
        return ""
    if parsed.username or parsed.password:
        return ""
    return raw


def _source_retrieved_at() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _license_restrictions(license_name: str, license_url: str = "") -> list[str]:
    normalized = f"{license_name or ''} {license_url or ''}".casefold()
    restrictions = []
    if "noncommercial" in normalized or re.search(r"\b(?:nc)\b", normalized):
        restrictions.append("noncommercial")
    if "no derivatives" in normalized or re.search(r"\bnd\b", normalized):
        restrictions.append("no_derivatives")
    if "share alike" in normalized or re.search(r"\bsa\b", normalized):
        restrictions.append("share_alike")
    return restrictions


def _license_rights_status(license_name: str, license_url: str) -> str:
    """Recognize only explicitly supported permissive licenses; unknown is not clearance."""
    if _license_restrictions(license_name, license_url):
        return "license_restrictions_require_review"
    normalized_name = re.sub(r"[^a-z0-9]+", " ", str(license_name or "").casefold()).strip()
    try:
        parsed_license_url = urlsplit(str(license_url or ""))
        license_port = parsed_license_url.port
    except ValueError:
        return "rights_review_required"
    license_host = (parsed_license_url.hostname or "").casefold().rstrip(".")
    license_path = parsed_license_url.path.casefold()
    if (
        parsed_license_url.scheme != "https"
        or license_host != "creativecommons.org"
        or parsed_license_url.username
        or parsed_license_url.password
        or license_port not in (None, 443)
    ):
        return "rights_review_required"
    # Accept only canonical versioned Creative Commons URLs, not arbitrary
    # paths on the right host. If the source label includes a version, it must
    # agree with the URL version.
    source_version_match = re.search(
        r"(?<!\d)(1\.0|2\.0|2\.5|3\.0|4\.0)(?!\d)",
        str(license_name or "").casefold(),
    )
    source_version = source_version_match.group(1) if source_version_match else None
    zero_match = re.fullmatch(r"/publicdomain/zero/(1\.0)/?", license_path)
    mark_match = re.fullmatch(r"/publicdomain/mark/(1\.0)/?", license_path)
    by_match = re.fullmatch(
        r"/licenses/by/(1\.0|2\.0|2\.5|3\.0|4\.0)/?",
        license_path,
    )
    is_public_domain_name = (
        bool(re.search(r"\bcc0(?:\s|$)", normalized_name))
        or "public domain" in normalized_name
    )
    is_cc_by_name = (
        bool(re.search(r"\bcc by(?:\s|$)", normalized_name))
        or "creative commons attribution" in normalized_name
    )
    public_domain_match = zero_match or mark_match
    if (
        is_public_domain_name
        and public_domain_match
        and (source_version is None or source_version == public_domain_match.group(1))
    ) or (
        is_cc_by_name
        and by_match
        and (source_version is None or source_version == by_match.group(1))
    ):
        return "asset_license_metadata_present"
    return "rights_review_required"


def _license_auto_use_eligible(
    license_name: str, license_url: str, attribution_text: str
) -> bool:
    """Require a recognized permissive license and its required attribution data."""
    if _license_rights_status(license_name, license_url) != "asset_license_metadata_present":
        return False
    attribution_required = _attribution_required(license_name, license_url)
    if attribution_required is False:
        return True
    return attribution_required is True and bool(str(attribution_text or "").strip())


def _attribution_required(license_name: str, license_url: str = "") -> bool | None:
    normalized = f"{license_name or ''} {license_url or ''}".casefold()
    if "cc0" in normalized or "public domain" in normalized or "/zero/" in normalized:
        return False
    if (
        "cc by" in normalized
        or "creative commons attribution" in normalized
        or "/licenses/by/" in normalized
        or "/licenses/by-" in normalized
    ):
        return True
    return None


def _duration_seconds(value: str) -> float | None:
    raw = str(value or "").strip()
    iso = _ISO_DURATION.fullmatch(raw)
    if iso:
        hours, minutes, seconds = (float(part or 0) for part in iso.groups())
        total = hours * 3600 + minutes * 60 + seconds
        return total if math.isfinite(total) and total > 0 else None
    match = _DURATION.fullmatch(raw)
    if not match:
        try:
            numeric = float(raw)
            return numeric if math.isfinite(numeric) and numeric > 0 else None
        except (TypeError, ValueError, OverflowError):
            return None
    hours = int(match.group(1) or 0)
    minutes = int(match.group(2) or 0)
    seconds = int(match.group(3) or 0)
    fraction = float("0." + (match.group(4) or "0"))
    total = hours * 3600 + minutes * 60 + seconds + fraction
    return total if math.isfinite(total) and total > 0 else None


def search_videos_wikimedia_commons(
    search_term: str,
    minimum_duration: int,
    video_aspect: VideoAspect = VideoAspect.portrait,
) -> list[MaterialInfo]:
    """Search the Commons API for direct video files with usable metadata."""
    response = requests.get(
        _COMMONS_API,
        params={
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrsearch": search_term,
            "gsrnamespace": 6,
            "gsrlimit": 30,
            "prop": "imageinfo",
            "iiprop": "url|size|mime|extmetadata",
        },
        headers={"User-Agent": "SoloStackMediaDiscovery/1.0 (authorized API client)"},
        timeout=(10, 30),
        verify=_get_tls_verify(),
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        return []
    query_data = payload.get("query", {})
    pages = query_data.get("pages", {}) if isinstance(query_data, dict) else {}
    if not isinstance(pages, dict):
        return []
    aspect = VideoAspect(video_aspect)
    results = []
    for page in pages.values():
        if not isinstance(page, dict):
            continue
        infos = page.get("imageinfo")
        if not isinstance(infos, list) or not infos or not isinstance(infos[0], dict):
            continue
        info = infos[0]
        mime = str(info.get("mime", "")).lower()
        direct_url = info.get("url")
        width, height = info.get("width"), info.get("height")
        metadata = info.get("extmetadata") or {}
        if not isinstance(metadata, dict):
            metadata = {}
        duration_field = metadata.get("Duration", {})
        duration = _duration_seconds(duration_field.get("value", "") if isinstance(duration_field, dict) else "")
        if (
            not mime.startswith("video/")
            or not isinstance(direct_url, str)
            or not direct_url.startswith("https://")
            or duration is None
            or duration < minimum_duration
            or not _matches_video_aspect(width, height, aspect)
        ):
            continue
        title = str(page.get("title", ""))
        results.append(MaterialInfo(
            provider="wikimedia_commons",
            url=direct_url,
            duration=int(duration),
            source_info={
                "provider": "wikimedia_commons",
                "search_term": search_term,
                "asset_id": title,
                "source_page": "https://commons.wikimedia.org/wiki/" + quote(title.replace(" ", "_"), safe=":/"),
                "license_name": _metadata_text(metadata.get("LicenseShortName")),
                "license_url": _safe_metadata_url(metadata.get("LicenseUrl")),
                "license_restrictions": _license_restrictions(
                    _metadata_text(metadata.get("LicenseShortName")),
                    _safe_metadata_url(metadata.get("LicenseUrl")),
                ),
                "attribution_text": (
                    _metadata_text(metadata.get("Attribution"))
                    or _metadata_text(metadata.get("Artist"))
                ),
                "attribution_required": _attribution_required(
                    _metadata_text(metadata.get("LicenseShortName")),
                    _safe_metadata_url(metadata.get("LicenseUrl")),
                ),
                "rights_status": _license_rights_status(
                    _metadata_text(metadata.get("LicenseShortName")),
                    _safe_metadata_url(metadata.get("LicenseUrl")),
                ),
                "rights_eligible_for_auto_use": _license_auto_use_eligible(
                    _metadata_text(metadata.get("LicenseShortName")),
                    _safe_metadata_url(metadata.get("LicenseUrl")),
                    _metadata_text(metadata.get("Attribution"))
                    or _metadata_text(metadata.get("Artist")),
                ),
                "source_retrieved_at": _source_retrieved_at(),
                "third_party_rights_review_required": True,
                "rendition": {"width": width, "height": height},
            },
        ))
    return results


def search_videos_internet_archive(
    search_term: str,
    minimum_duration: int,
    video_aspect: VideoAspect = VideoAspect.portrait,
) -> list[MaterialInfo]:
    """Search the Internet Archive public metadata API for dimensioned MP4 videos."""
    response = requests.get(
        "https://archive.org/advancedsearch.php",
        params={
            "q": f"({search_term}) AND mediatype:movies",
            "fl[]": ["identifier", "title", "creator", "description"],
            "rows": 10,
            "output": "json",
        },
        headers={"User-Agent": "SoloStackMediaDiscovery/1.0"},
        timeout=(10, 30),
        verify=_get_tls_verify(),
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        return []
    response_data = payload.get("response", {})
    documents = response_data.get("docs", []) if isinstance(response_data, dict) else []
    if not isinstance(documents, list):
        return []
    aspect = VideoAspect(video_aspect)
    results = []
    for document in documents[:10]:
        if not isinstance(document, dict):
            continue
        identifier = document.get("identifier")
        if not isinstance(identifier, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,120}", identifier):
            continue
        try:
            metadata_response = requests.get(
                f"https://archive.org/metadata/{quote(identifier, safe='')}",
                headers={"User-Agent": "SoloStackMediaDiscovery/1.0"},
                timeout=(10, 30),
                verify=_get_tls_verify(),
            )
            metadata_response.raise_for_status()
            metadata_payload = metadata_response.json()
            if not isinstance(metadata_payload, dict):
                continue
        except (requests.RequestException, ValueError) as exc:
            logger.warning(
                "Internet Archive item metadata skipped: "
                f"identifier={identifier}, error={type(exc).__name__}"
            )
            continue
        item_metadata = metadata_payload.get("metadata")
        if not isinstance(item_metadata, dict):
            item_metadata = {}
        files = metadata_payload.get("files", [])
        if not isinstance(files, list):
            continue
        for item in files:
            if not isinstance(item, dict):
                continue
            filename = str(item.get("name", ""))
            private_value = item.get("private")
            if (
                not filename.lower().endswith(".mp4")
                or private_value is True
                or str(private_value).lower() in {"true", "1"}
            ):
                continue
            duration = _duration_seconds(str(item.get("length") or item.get("duration") or ""))
            width = _positive_int(item.get("width"))
            height = _positive_int(item.get("height"))
            if (
                duration is None
                or duration < minimum_duration
                or not _matches_video_aspect(width, height, aspect)
            ):
                continue
            results.append(MaterialInfo(
                provider="internet_archive",
                url=f"https://archive.org/download/{quote(identifier, safe='')}/{quote(filename, safe='/')}",
                duration=int(duration),
                source_info={
                    "provider": "internet_archive",
                    "search_term": search_term,
                    "asset_id": identifier,
                    "source_page": f"https://archive.org/details/{quote(identifier, safe='')}",
                    "license_name": (
                        _metadata_text(item_metadata.get("license"))
                        or "License name not specified"
                    ),
                    "license_url": _safe_metadata_url(
                        item_metadata.get("licenseurl")
                    ),
                    "license_restrictions": _license_restrictions(
                        _metadata_text(item_metadata.get("license")),
                        _safe_metadata_url(item_metadata.get("licenseurl")),
                    ),
                    "attribution_text": _metadata_text(
                        item_metadata.get("creator")
                        or document.get("creator")
                    ),
                    "attribution_required": _attribution_required(
                        _metadata_text(item_metadata.get("license")),
                        _safe_metadata_url(item_metadata.get("licenseurl")),
                    ),
                    "rights_status": _license_rights_status(
                        _metadata_text(item_metadata.get("license")),
                        _safe_metadata_url(
                            item_metadata.get("licenseurl")
                        ),
                    ),
                    "rights_eligible_for_auto_use": _license_auto_use_eligible(
                        _metadata_text(item_metadata.get("license")),
                        _safe_metadata_url(item_metadata.get("licenseurl")),
                        _metadata_text(
                            item_metadata.get("creator")
                            or document.get("creator")
                        ),
                    ),
                    "source_retrieved_at": _source_retrieved_at(),
                    "third_party_rights_review_required": True,
                    "rendition": {"width": width, "height": height},
                },
            ))
            if len(results) >= 5:
                return results
    return results


class _OfficialPageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self.in_title = False
        self.media: list[tuple[str, int | None, int | None, float | None]] = []
        self.video_size: tuple[int | None, int | None] = (None, None)
        self.video_duration: float | None = None
        self.page_duration: float | None = None
        self.page_size: tuple[int | None, int | None] = (None, None)

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "title":
            self.in_title = True
        if tag == "video":
            self.video_size = (
                _positive_int(values.get("width")),
                _positive_int(values.get("height")),
            )
            self.video_duration = (
                _duration_seconds(values.get("duration") or values.get("data-duration") or "")
                or self.page_duration
            )
            if self.video_size == (None, None):
                self.video_size = self.page_size
            src = values.get("src")
            if src:
                self.media.append((src, *self.video_size, self.video_duration))
        elif tag == "source":
            src = values.get("src")
            mime = str(values.get("type", "")).lower()
            if src and (not mime or mime in {"video/mp4", "video/quicktime"}):
                self.media.append((src, *self.video_size, self.video_duration))
        elif tag == "meta":
            key = str(
                values.get("property") or values.get("name") or values.get("itemprop") or ""
            ).lower()
            content = values.get("content", "")
            if key in {"og:video:duration", "video:duration", "duration"}:
                self.page_duration = _duration_seconds(content)
                if self.video_duration is None:
                    self.video_duration = self.page_duration
            if key in {"og:video:width", "video:width", "width"}:
                width = _positive_int(content)
                if width:
                    self.page_size = (width, self.page_size[1])
            if key in {"og:video:height", "video:height", "height"}:
                height = _positive_int(content)
                if height:
                    self.page_size = (self.page_size[0], height)
            if key in {"og:title", "twitter:title", "og:description", "description"} and content:
                self.title_parts.append(str(content))
            if key in {"og:video", "og:video:url", "og:video:secure_url"} and content:
                self.media.append((
                    content,
                    *(self.video_size if self.video_size != (None, None) else self.page_size),
                    self.video_duration or self.page_duration,
                ))

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.in_title and data.strip():
            self.title_parts.append(data.strip())


def _positive_int(value: Any) -> int | None:
    try:
        result = int(value)
        return result if result > 0 else None
    except (TypeError, ValueError, OverflowError):
        return None


def search_videos_official_pages(
    search_term: str,
    minimum_duration: int,
    video_aspect: VideoAspect = VideoAspect.portrait,
) -> list[MaterialInfo]:
    """Extract direct MP4 files from operator-curated official product/demo pages."""
    pages = config.app.get("official_media_pages", []) or []
    if isinstance(pages, str):
        pages = [entry.strip() for entry in pages.splitlines() if entry.strip()]
    allowed_hosts = config.app.get("official_media_domains", []) or []
    if isinstance(allowed_hosts, str):
        allowed_hosts = [entry.strip().lower() for entry in allowed_hosts.split(",") if entry.strip()]
    allowed_hosts = {str(host).lower() for host in allowed_hosts if str(host).strip()}
    aspect = VideoAspect(video_aspect)
    results = []
    terms = {token.lower() for token in re.findall(r"[a-z0-9]{3,}", search_term)}
    for page_url in pages[:10]:
        if not isinstance(page_url, str):
            continue
        parsed = urlsplit(page_url)
        if parsed.scheme != "https" or not parsed.hostname:
            continue
        page_host = parsed.hostname.lower()
        if allowed_hosts and page_host not in allowed_hosts:
            continue
        try:
            response = requests.get(
                page_url,
                headers={"User-Agent": "SoloStackMediaDiscovery/1.0"},
                timeout=(10, 25),
                verify=_get_tls_verify(),
                allow_redirects=False,
            )
            if response.status_code != 200 or "text/html" not in response.headers.get("content-type", "").lower():
                continue
            parser = _OfficialPageParser()
            parser.feed(response.text[:2_000_000])
        except (requests.RequestException, ValueError) as exc:
            logger.warning(f"official media page skipped: host={page_host}, error={type(exc).__name__}")
            continue
        searchable = " ".join([page_url, *parser.title_parts]).lower()
        if terms and not any(term in searchable for term in terms):
            continue
        for source_url, width, height, duration in parser.media:
            # OpenGraph tags are not required to appear in a particular order;
            # resolve metadata after parsing the entire document so a video URL
            # declared before its dimensions/duration can still be validated.
            width = width or parser.page_size[0]
            height = height or parser.page_size[1]
            duration = duration or parser.page_duration
            media_url = urljoin(page_url, source_url)
            media = urlsplit(media_url)
            # Never fabricate duration or dimensions. The downloader's clip
            # selection depends on real metadata; unknown duration is not evidence
            # that a clip satisfies the requested minimum.
            if (
                media.scheme != "https"
                or not media.hostname
                or (media.hostname.lower() != page_host and media.hostname.lower() not in allowed_hosts)
                or not media.path.lower().endswith(".mp4")
                or not _matches_video_aspect(width, height, aspect)
                or duration is None
                or duration < minimum_duration
            ):
                continue
            results.append(MaterialInfo(
                provider="official_product_page",
                url=media_url,
                duration=int(duration),
                source_info={
                    "provider": "official_product_page",
                    "search_term": search_term,
                    "source_page": page_url,
                    "license_name": "Not stated on source page",
                    "rights_status": "rights_review_required",
                    "rights_eligible_for_auto_use": False,
                    "source_retrieved_at": _source_retrieved_at(),
                    "third_party_rights_review_required": True,
                    "rendition": {"width": width, "height": height},
                },
            ))
    return results


def search_authorized_web_videos(
    search_term: str,
    minimum_duration: int,
    video_aspect: VideoAspect = VideoAspect.portrait,
) -> list[MaterialInfo]:
    """Combine API-discovered Commons videos and explicitly allowlisted official media."""
    results = []
    for provider in (
        search_videos_wikimedia_commons,
        search_videos_internet_archive,
        search_videos_official_pages,
    ):
        try:
            candidates = provider(search_term, minimum_duration, video_aspect)
            for item in candidates:
                source_info = item.source_info if isinstance(item.source_info, dict) else {}
                if source_info.get("rights_eligible_for_auto_use") is not True:
                    logger.warning(
                        "authorized web media skipped because its asset license "
                        f"could not be cleared for automatic use: provider={provider.__name__}"
                    )
                    continue
                results.append(item)
        except Exception as exc:
            logger.warning(
                "authorized web media source failed; continuing: "
                f"provider={provider.__name__}, error={type(exc).__name__}, detail={exc}"
            )
    return results
