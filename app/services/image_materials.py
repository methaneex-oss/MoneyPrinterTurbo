"""Free, license-aware image retrieval from Wikimedia Commons.

This module is isolated from stock-video retrieval. It exposes metadata-rich
candidates and validated downloads; callers choose how to render/use them.
"""
from __future__ import annotations

import hashlib
import html
import re
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests
from PIL import Image, UnidentifiedImageError

API_URL = "https://commons.wikimedia.org/w/api.php"
_ALLOWED_HOSTS = {"upload.wikimedia.org"}
MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_IMAGE_PIXELS = 40_000_000
_TIMEOUT = (5, 20)
_USER_AGENT = (
    "MoneyPrinterTurbo/1.0 (image retrieval; "
    "https://github.com/harry0703/MoneyPrinterTurbo)"
)


def _valid_image_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
        return (
            parsed.scheme == "https"
            and parsed.hostname in _ALLOWED_HOSTS
            and not parsed.username
            and not parsed.password
        )
    except (TypeError, ValueError):
        return False


def search_commons_images(query: str, limit: int = 8) -> list[dict[str, Any]]:
    """Search Commons for image files and preserve license/source attribution."""
    query = (query or "").strip()
    if not query:
        return []
    limit = max(1, min(int(limit), 20))
    params = {
        "action": "query",
        "format": "json",
        "generator": "search",
        "gsrsearch": query,
        "gsrnamespace": 6,
        "gsrlimit": limit,
        "prop": "imageinfo",
        "iiprop": "url|extmetadata",
        "iiurlwidth": 1600,
    }
    response = requests.get(
        API_URL, params=params, timeout=_TIMEOUT, headers={"User-Agent": _USER_AGENT}
    )
    response.raise_for_status()
    pages = response.json().get("query", {}).get("pages", {})
    candidates = []
    for page in pages.values():
        info = (page.get("imageinfo") or [{}])[0]
        url = info.get("url", "")
        if not _valid_image_url(url):
            continue
        extension = Path(urlparse(url).path).suffix.lower()
        if extension not in {".jpg", ".jpeg", ".png", ".webp", ".gif", ".tif", ".tiff"}:
            continue
        metadata = info.get("extmetadata") or {}

        def field(name: str) -> str:
            value = metadata.get(name, {}).get("value", "")
            return html.unescape(re.sub(r"<[^>]*>", "", str(value))).strip()

        candidates.append(
            {
                "title": page.get("title", ""),
                "url": url,
                "thumbnail_url": info.get("thumburl", "")
                if _valid_image_url(info.get("thumburl", ""))
                else "",
                "source_page": info.get("descriptionurl", ""),
                "license": field("LicenseShortName"),
                "license_url": field("LicenseUrl"),
                "artist": field("Artist"),
                "credit": field("Credit"),
                "search_query": query,
            }
        )
    return candidates


def download_commons_image(
    candidate: dict[str, Any], destination: str | Path
) -> str:
    """Download a Commons image safely; return its path, or empty on invalid data."""
    url = candidate.get("url", "")
    if not _valid_image_url(url):
        return ""
    try:
        response = requests.get(
            url,
            stream=True,
            timeout=_TIMEOUT,
            headers={"User-Agent": _USER_AGENT},
            allow_redirects=False,
        )
    except requests.RequestException:
        return ""
    try:
        try:
            response.raise_for_status()
        except requests.RequestException:
            return ""
        # Refuse redirects rather than following an untrusted destination.
        if 300 <= response.status_code < 400:
            return ""
        content_type = response.headers.get("Content-Type", "").split(";", 1)[0].lower()
        if not content_type.startswith("image/"):
            return ""
        declared_size = response.headers.get("Content-Length")
        if declared_size:
            try:
                if int(declared_size) > MAX_IMAGE_BYTES:
                    return ""
            except ValueError:
                return ""

        try:
            directory = Path(destination)
            directory.mkdir(parents=True, exist_ok=True)
        except OSError:
            return ""
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:20]
        suffix = Path(urlparse(url).path).suffix.lower()
        if suffix not in {".jpg", ".jpeg", ".png", ".webp", ".gif", ".tif", ".tiff"}:
            suffix = ".img"
        target = directory / f"commons_{digest}{suffix}"
        temporary = target.with_name(
            f"{target.name}.{uuid.uuid4().hex}.part"
        )
        total = 0
        try:
            with temporary.open("wb") as file:
                for chunk in response.iter_content(chunk_size=64 * 1024):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > MAX_IMAGE_BYTES:
                        raise ValueError("image exceeds configured download limit")
                    file.write(chunk)
            with Image.open(temporary) as image:
                if image.width * image.height > MAX_IMAGE_PIXELS:
                    raise ValueError("image exceeds configured pixel limit")
                image.verify()
            temporary.replace(target)
            return str(target)
        except (OSError, ValueError, UnidentifiedImageError, requests.RequestException):
            temporary.unlink(missing_ok=True)
            return ""
    finally:
        response.close()
