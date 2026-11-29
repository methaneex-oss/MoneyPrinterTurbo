"""Free, license-aware image retrieval from Wikimedia Commons.

This module is deliberately isolated from the stock-video pipeline. It provides
validated candidates and downloads; callers decide when/how to use them.
"""
from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests
from PIL import Image, UnidentifiedImageError

API_URL = "https://commons.wikimedia.org/w/api.php"
_ALLOWED_HOSTS = {"upload.wikimedia.org"}
MAX_IMAGE_BYTES = 20 * 1024 * 1024
_TIMEOUT = (5, 20)
_USER_AGENT = "MoneyPrinterTurbo/1.0 (image retrieval; https://github.com/harry0703/MoneyPrinterTurbo)"


def _valid_image_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
        return parsed.scheme == "https" and parsed.hostname in _ALLOWED_HOSTS and not parsed.username and not parsed.password
    except (TypeError, ValueError):
        return False


def search_commons_images(query: str, limit: int = 8) -> list[dict[str, Any]]:
    """Search Commons for freely hosted images and retain license attribution."""
    query = (query or "").strip()
    if not query:
        return []
    limit = max(1, min(int(limit), 20))
    params = {
        "action": "query",
        "format": "json",
        "generator": "search",
        "gsrsearch": f"filetype:image {query}",
        "gsrnamespace": 6,
        "gsrlimit": limit,
        "prop": "imageinfo",
        "iiprop": "url|extmetadata",
        "iiurlwidth": 1600,
    }
    response = requests.get(API_URL, params=params, timeout=_TIMEOUT, headers={"User-Agent": _USER_AGENT})
    response.raise_for_status()
    payload = response.json()
    pages = payload.get("query", {}).get("pages", {})
    candidates = []
    for page in pages.values():
        info = (page.get("imageinfo") or [{}])[0]
        url = info.get("url", "")
        if not _valid_image_url(url):
            continue
        meta = info.get("extmetadata") or {}
        def field(name: str) -> str:
            value = meta.get(name, {}).get("value", "")
            return re.sub(r"<[^>]*>", "", str(value)).strip()
        candidates.append({
            "title": page.get("title", ""),
            "url": url,
            "thumbnail_url": info.get("thumburl", ""),
            "source_page": info.get("descriptionurl", ""),
            "license": field("LicenseShortName"),
            "license_url": field("LicenseUrl"),
            "artist": field("Artist"),
            "credit": field("Credit"),
            "search_query": query,
        })
    return candidates


def download_commons_image(candidate: dict[str, Any], destination: str | Path) -> str:
    """Download one validated image with strict size/type checks; return path or ''."""
    url = candidate.get("url", "")
    if not _valid_image_url(url):
        return ""
    response = requests.get(url, stream=True, timeout=_TIMEOUT, headers={"User-Agent": _USER_AGENT})
    response.raise_for_status()
    content_type = response.headers.get("Content-Type", "").split(";", 1)[0].lower()
    if not content_type.startswith("image/"):
        response.close()
        return ""
    declared_size = response.headers.get("Content-Length")
    if declared_size and int(declared_size) > MAX_IMAGE_BYTES:
        response.close()
        return ""
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:20]
    suffix = Path(urlparse(url).path).suffix.lower()
    if suffix not in {".jpg", ".jpeg", ".png", ".webp", ".gif", ".tif", ".tiff"}:
        suffix = ".img"
    target = destination / f"commons_{digest}{suffix}"
    temporary = target.with_suffix(target.suffix + ".part")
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
            image.verify()
        temporary.replace(target)
        return str(target)
    except (OSError, ValueError, UnidentifiedImageError):
        temporary.unlink(missing_ok=True)
        return ""
    finally:
        response.close()
