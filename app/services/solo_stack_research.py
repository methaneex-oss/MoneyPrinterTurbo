"""Source-first product identity and official-page research for Solo Stack.

The service never invents product identity or pricing. An exact Wikidata match
with an official-site property may be resolved automatically; search-engine
fallbacks are returned as candidates requiring operator confirmation.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import socket
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, quote_plus, unquote, urljoin, urlsplit

import requests


_USER_AGENT = "SoloStackResearch/1.0 (+https://github.com/methaneex-oss/MoneyPrinterTurbo)"
_TIMEOUT = (8, 18)
_MAX_PAGES = 8
_MAX_TEXT_CHARS = 24000
_MAX_HTML_BYTES = 6 * 1024 * 1024
_BLOCKED_HOSTS = {
    "facebook.com", "instagram.com", "linkedin.com", "pinterest.com",
    "reddit.com", "tiktok.com", "wikipedia.org", "x.com", "youtube.com",
    "youtu.be",
}
_PAGE_KEYWORDS = {
    "pricing": ("pricing", "price", "plans", "plan", "billing", "cost"),
    "features": ("features", "feature", "capabilities", "product"),
    "documentation": ("docs", "documentation", "help", "support", "guide"),
    "limits": ("limits", "usage", "quota", "credits", "fair-use"),
    "release_notes": ("changelog", "release", "updates", "what-is-new"),
    "terms": ("terms", "legal", "license", "licence"),
}
_PRICE_PATTERN = re.compile(
    r"(?:[$€£₦¥₹]\s?\d[\d,.]*|\b\d[\d,.]*\s?(?:USD|EUR|GBP|NGN|CAD|AUD)\b|\b(?:free|freemium)\b|\b\d[\d,.]*\s?"
    r"(?:/\s?(?:month|year|user)|per\s+(?:month|year|user))\b)",
    re.I,
)
_NUMERIC_CLAIM_PATTERN = re.compile(
    r"(?:[$€£₦¥₹]\s?\d[\d,.]*|\b\d[\d,.]*\s?(?:USD|EUR|GBP|NGN|CAD|AUD)\b|\b\d[\d,.]*\s?"
    r"(?:%|credits?|minutes?|hours?|users?|seats?|GB|TB|tokens?|"
    r"requests?|images?|videos?|projects?|workspaces?|plans?|"
    r"/\s?(?:month|year|user)|per\s+(?:month|year|user))\b)",
    re.I,
)
_LIMIT_PATTERN = re.compile(
    r"\b\d[\d,.]*\s?(?:%|credits?|minutes?|hours?|users?|seats?|"
    r"GB|TB|tokens?|requests?|images?|videos?|projects?|workspaces?)\b",
    re.I,
)
_SOFTWARE_DESCRIPTION_MARKERS = (
    "software", "application", "platform", "productivity", "website",
    "artificial intelligence", "ai assistant", "chatbot", "language model",
    "web service", "online service", "developer tool", "business tool",
)



class ResearchError(RuntimeError):
    """A source could not be safely resolved or retrieved."""


class _PageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = []
        self.description = ""
        self.text = []
        self.links = []
        self._in_title = False
        self._skip_depth = 0
        self._anchor = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in {"script", "style", "noscript", "svg", "template"}:
            self._skip_depth += 1
            return
        if tag == "title":
            self._in_title = True
        if tag == "meta" and attrs.get("name", "").casefold() == "description":
            self.description = str(attrs.get("content") or "").strip()
        if tag == "a":
            self._anchor = {"href": str(attrs.get("href") or ""), "text": []}

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript", "svg", "template"}:
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if tag == "title":
            self._in_title = False
        if tag == "a" and self._anchor is not None:
            self._anchor["text"] = " ".join(self._anchor["text"]).strip()
            self.links.append(self._anchor)
            self._anchor = None

    def handle_data(self, data):
        value = str(data or "").strip()
        if not value or self._skip_depth:
            return
        if self._in_title:
            self.title.append(value)
        self.text.append(value)
        if self._anchor is not None:
            self._anchor["text"].append(value)


class _DuckDuckGoParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.results = []
        self._active = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = set(str(attrs.get("class") or "").split())
        if tag == "a" and "result__a" in classes:
            self._active = {"href": str(attrs.get("href") or ""), "title": []}

    def handle_data(self, data):
        if self._active is not None:
            self._active["title"].append(str(data or ""))

    def handle_endtag(self, tag):
        if tag == "a" and self._active is not None:
            self._active["title"] = " ".join(self._active["title"]).strip()
            self.results.append(self._active)
            self._active = None


def _checked_at() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_https_url(value: str) -> str | None:
    try:
        parsed = urlsplit(str(value or "").strip())
    except ValueError:
        return None
    if (
        parsed.scheme != "https" or not parsed.hostname
        or parsed.username is not None or parsed.password is not None
    ):
        return None
    return parsed._replace(fragment="").geturl()


def _assert_public_host(host: str) -> None:
    host = str(host or "").strip().casefold().rstrip(".")
    if (
        not host or host in {"localhost", "localhost.localdomain"}
        or host.endswith((".localhost", ".local", ".internal", ".test"))
    ):
        raise ResearchError("Refusing to fetch a local or non-public hostname.")
    try:
        literal = ipaddress.ip_address(host)
        addresses = {literal}
    except ValueError:
        try:
            resolved = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise ResearchError("Official source hostname could not be resolved.") from exc
        addresses = {
            ipaddress.ip_address(item[4][0])
            for item in resolved
        }
    if not addresses or any(not address.is_global for address in addresses):
        raise ResearchError("Refusing to fetch a hostname resolving to a non-public address.")


def _domain_root(host: str) -> str:
    host = str(host or "").casefold().removeprefix("www.")
    return host


def _same_official_domain(candidate: str, official_domain: str) -> bool:
    host = str(candidate or "").casefold().removeprefix("www.")
    root = _domain_root(official_domain)
    return bool(root and (host == root or host.endswith("." + root)))


def _fetch_html(url: str, *, official_domain: str) -> tuple[str, str]:
    current = _safe_https_url(url)
    if not current:
        raise ResearchError("Source URL must be a valid HTTPS URL.")
    headers = {"User-Agent": _USER_AGENT, "Accept": "text/html,application/xhtml+xml"}
    for _ in range(4):
        parsed = urlsplit(current)
        if not _same_official_domain(parsed.hostname, official_domain):
            raise ResearchError("Redirect left the resolved official product domain.")
        _assert_public_host(parsed.hostname)
        response = requests.get(
            current,
            headers=headers,
            timeout=_TIMEOUT,
            allow_redirects=False,
            stream=True,
        )
        try:
            if response.status_code in {301, 302, 303, 307, 308}:
                location = response.headers.get("Location")
                if not location:
                    raise ResearchError("Official source returned a redirect without a location.")
                current = _safe_https_url(urljoin(current, location))
                if not current:
                    raise ResearchError("Official source redirected to a non-HTTPS URL.")
                continue
            response.raise_for_status()
            content_type = str(response.headers.get("Content-Type") or "").casefold()
            if content_type and "html" not in content_type and "xhtml" not in content_type:
                raise ResearchError("Official source did not return an HTML page.")
            content_length = response.headers.get("Content-Length")
            if content_length and int(content_length) > _MAX_HTML_BYTES:
                raise ResearchError("Official source page exceeds the size limit.")
            chunks = []
            total_bytes = 0
            for chunk in response.iter_content(chunk_size=65536):
                if not chunk:
                    continue
                total_bytes += len(chunk)
                if total_bytes > _MAX_HTML_BYTES:
                    raise ResearchError("Official source page exceeds the size limit.")
                chunks.append(chunk)
            encoding = response.encoding or "utf-8"
            return b"".join(chunks).decode(encoding, errors="replace"), current
        finally:
            response.close()
    raise ResearchError("Official source exceeded the redirect limit.")


def _wikidata_identity_candidates(product: str) -> list[dict]:
    response = requests.get(
        "https://www.wikidata.org/w/api.php",
        params={
            "action": "wbsearchentities", "search": product, "language": "en",
            "format": "json", "type": "item", "limit": 8,
        },
        headers={"User-Agent": _USER_AGENT},
        timeout=_TIMEOUT,
    )
    response.raise_for_status()
    candidates = []
    for result in response.json().get("search", []):
        label = str(result.get("label") or "").strip()
        if label.casefold() != product.casefold():
            continue
        entity_id = str(result.get("id") or "").strip()
        if not entity_id:
            continue
        entity_response = requests.get(
            "https://www.wikidata.org/w/api.php",
            params={
                "action": "wbgetentities", "ids": entity_id,
                "props": "claims", "format": "json",
            },
            headers={"User-Agent": _USER_AGENT},
            timeout=_TIMEOUT,
        )
        entity_response.raise_for_status()
        entity = entity_response.json().get("entities", {}).get(entity_id, {})
        claims = entity.get("claims", {})
        official_urls = []
        for claim in claims.get("P856", []):
            value = claim.get("mainsnak", {}).get("datavalue", {}).get("value")
            safe = _safe_https_url(value) if isinstance(value, str) else None
            if safe:
                official_urls.append(safe)
        description = str(result.get("description") or "")[:300]
        description_tokens = set(re.findall(r"[a-z0-9]+", description.casefold()))
        is_software_candidate = (
            "app" in description_tokens
            or any(marker in description.casefold() for marker in _SOFTWARE_DESCRIPTION_MARKERS)
        )
        for official_url in dict.fromkeys(official_urls):
            candidates.append({
                "name": label,
                "description": description,
                "is_software_candidate": is_software_candidate,
                "wikidata_id": entity_id,
                "official_url": official_url,
                "domain": urlsplit(official_url).hostname or "",
                "discovery_method": "wikidata_exact_label_official_site",
            })
    return candidates


def _duckduckgo_candidates(product: str) -> list[dict]:
    query = quote_plus(f"{product} official website software")
    response = requests.get(
        f"https://html.duckduckgo.com/html/?q={query}",
        headers={"User-Agent": _USER_AGENT},
        timeout=_TIMEOUT,
    )
    response.raise_for_status()
    parser = _DuckDuckGoParser()
    parser.feed(response.text)
    tokens = {
        token.casefold()
        for token in re.findall(r"[a-z0-9]+", product)
        if len(token) > 1
    }
    candidates = []
    for item in parser.results:
        href = unquote(str(item.get("href") or ""))
        parsed = urlsplit(href)
        if "duckduckgo.com" in (parsed.hostname or ""):
            target = parse_qs(parsed.query).get("uddg", [])
            href = target[0] if target else ""
            parsed = urlsplit(href)
        safe = _safe_https_url(href)
        if not safe:
            continue
        host = urlsplit(safe).hostname or ""
        if any(host == blocked or host.endswith("." + blocked) for blocked in _BLOCKED_HOSTS):
            continue
        title = str(item.get("title") or "")
        host_label = _domain_root(host).split(".")[0].replace("-", " ")
        haystack_tokens = {
            token.casefold()
            for token in re.findall(r"[a-z0-9]+", title + " " + host_label)
        }
        overlap = len(tokens & haystack_tokens)
        score = overlap / len(tokens) if tokens else 0.0
        if score < 0.5:
            continue
        candidates.append({
            "name": title[:160] or product,
            "official_url": safe,
            "domain": host,
            "match_score": round(score, 3),
            "discovery_method": "search_result_candidate_requires_confirmation",
        })
    unique = {}
    for candidate in candidates:
        unique.setdefault(candidate["domain"], candidate)
    return list(unique.values())[:5]


def _secondary_candidates(product: str, official_domain: str) -> list[dict]:
    """Discover independent coverage; candidates remain unverified until fetched."""
    query = quote_plus(f"{product} independent review comparison software")
    response = requests.get(
        f"https://html.duckduckgo.com/html/?q={query}",
        headers={"User-Agent": _USER_AGENT},
        timeout=_TIMEOUT,
    )
    response.raise_for_status()
    parser = _DuckDuckGoParser()
    parser.feed(response.text)
    tokens = {token.casefold() for token in re.findall(r"[a-z0-9]+", product) if len(token) > 1}
    candidates = []
    seen_domains = {_domain_root(official_domain)}
    for item in parser.results:
        href = unquote(str(item.get("href") or ""))
        parsed = urlsplit(href)
        if "duckduckgo.com" in (parsed.hostname or ""):
            href = parse_qs(parsed.query).get("uddg", [""])[0]
        safe = _safe_https_url(href)
        if not safe:
            continue
        host = urlsplit(safe).hostname or ""
        root = _domain_root(host)
        official_root = _domain_root(official_domain)
        if (
            not root
            or root in seen_domains
            or root.endswith("." + official_root)
            or official_root.endswith("." + root)
        ):
            continue
        if any(host == blocked or host.endswith("." + blocked) for blocked in _BLOCKED_HOSTS):
            continue
        title = str(item.get("title") or "").strip()
        host_label = root.split(".")[0].replace("-", " ")
        haystack = {token.casefold() for token in re.findall(r"[a-z0-9]+", title + " " + host_label)}
        score = len(tokens & haystack) / len(tokens) if tokens else 0.0
        if score < 0.5:
            continue
        seen_domains.add(root)
        candidates.append({
            "title": title[:160], "url": safe, "domain": host,
            "match_score": round(score, 3), "source_type": "secondary",
            "verification": "search_candidate_not_independently_verified",
        })
        if len(candidates) >= 3:
            break
    return candidates


def normalize_product_query(value: str) -> str:
    """Remove common video-intent suffixes without guessing a product name."""
    query = re.sub(r"\s+", " ", str(value or "").strip())
    query = re.sub(
        r"\s+(?:review|pricing|price|features?|plans?|plan limits?|"
        r"usage limits?|worth it|alternatives?|comparison|compare)"
        r"(?:\s+20\d{2})?$",
        "",
        query,
        flags=re.I,
    )
    query = re.sub(r"^(?:review|pricing|price)\s+(?:of\s+)?", "", query, flags=re.I)
    return query.strip() or str(value or "").strip()


def resolve_product_identity(product: str) -> dict:
    """Resolve an exact product name or return candidates requiring confirmation."""
    query = str(product or "").strip()
    if not query or len(query) > 160:
        return {"status": "invalid_query", "query": query[:160], "candidates": []}
    normalized_query = normalize_product_query(query)
    try:
        candidates = _wikidata_identity_candidates(normalized_query)
    except (requests.RequestException, ValueError, TypeError, KeyError, ResearchError):
        candidates = []
    if len(candidates) == 1 and candidates[0].get("is_software_candidate"):
        return {
            "status": "resolved",
            "query": query,
            "selected": candidates[0],
            "candidates": candidates,
            "checked_at": _checked_at(),
        }
    if candidates:
        return {
            "status": "needs_confirmation",
            "query": query,
            "selected": None,
            "candidates": candidates,
            "checked_at": _checked_at(),
            "warning": (
                "More than one exact product identity has an official-site record."
                if len(candidates) > 1
                else "An exact name match was found, but its description does not establish that it is software."
            ),
        }
    try:
        fallback = _duckduckgo_candidates(normalized_query)
    except (requests.RequestException, ValueError, TypeError):
        fallback = []
    return {
        "status": "needs_confirmation" if fallback else "unresolved",
        "query": query,
        "selected": None,
        "candidates": fallback,
        "checked_at": _checked_at(),
        "warning": (
            "Search results are candidates, not verified product identity. "
            "Confirm the correct vendor before research."
            if fallback else "No exact official product identity could be resolved."
        ),
    }


def _classify_page(text: str, url: str) -> str:
    haystack = (str(text or "") + " " + str(url or "")).casefold()
    for page_type, keywords in _PAGE_KEYWORDS.items():
        if any(keyword in haystack for keyword in keywords):
            return page_type
    return "official_page"


def _discover_official_pages(homepage: str, domain: str) -> list[dict]:
    html, final_url = _fetch_html(homepage, official_domain=domain)
    parser = _PageParser()
    parser.feed(html)
    pages = [{
        "url": final_url,
        "page_type": "homepage",
        "label": "Official homepage",
    }]
    seen = {final_url}
    ranked = []
    for link in parser.links:
        href = _safe_https_url(urljoin(final_url, link.get("href", "")))
        if not href:
            continue
        parsed = urlsplit(href)
        if not _same_official_domain(parsed.hostname, domain):
            continue
        if href in seen:
            continue
        label = str(link.get("text") or "").strip()[:120]
        page_type = _classify_page(label, href)
        if page_type == "official_page":
            continue
        priority = {
            "pricing": 0, "features": 1, "limits": 2,
            "documentation": 3, "release_notes": 4, "terms": 5,
        }.get(page_type, 6)
        ranked.append((priority, href, page_type, label))
    for _priority, href, page_type, label in sorted(ranked)[:_MAX_PAGES - 1]:
        seen.add(href)
        pages.append({
            "url": href,
            "page_type": page_type,
            "label": label or page_type.replace("_", " ").title(),
        })
    return pages


def _pricing_evidence(text: str, *, url: str, page_type: str, checked_at: str) -> list[dict]:
    evidence = []
    patterns = []
    if page_type == "pricing":
        patterns.append(("price", _PRICE_PATTERN))
    patterns.append(("limit", _LIMIT_PATTERN))
    for kind, pattern in patterns:
        for match in pattern.finditer(text):
            start = max(0, match.start() - 110)
            end = min(len(text), match.end() + 150)
            snippet = re.sub(r"\s+", " ", text[start:end]).strip()
            evidence.append({
                "kind": kind,
                "matched_text": match.group(0)[:100],
                "snippet": snippet[:320],
                "source_url": url,
                "checked_at": checked_at,
            })
            if len(evidence) >= 80:
                return evidence
    return evidence



def build_research_prompt_context(research: dict, *, max_chars: int = 12000) -> str:
    """Format only retrieved evidence for a grounded script-generation prompt."""
    identity = research.get("identity", {}) if isinstance(research, dict) else {}
    if identity.get("status") != "resolved":
        candidates = identity.get("candidates", [])
        candidate_text = "; ".join(
            f"{item.get('name', 'Unknown')} ({item.get('domain', 'domain unknown')})"
            for item in candidates[:5] if isinstance(item, dict)
        )
        return (
            "\n\nSOLO STACK RESEARCH STATUS: PRODUCT IDENTITY IS NOT VERIFIED.\n"
            f"Query: {research.get('query', '')}\n"
            f"Unverified candidates: {candidate_text or 'none'}\n"
            "Do not select or assert a product identity from these candidates. "
            "Do not state current prices, plan limits, or product-specific feature "
            "claims. Discuss the general topic only, or explain that product "
            "identity needs confirmation. Never invent screenshots, test results, "
            "or first-hand experience."
        )

    selected = identity.get("selected", {})
    sections = [
        "\n\nSOLO STACK OFFICIAL RESEARCH EVIDENCE (retrieved source excerpts):",
        f"Resolved product: {selected.get('name', research.get('query', ''))}",
        f"Official website: {selected.get('official_url', '')}",
        "Use official source excerpts for current product facts and all prices/plan limits. Secondary sources are context and corroboration only; identify them as independent coverage, do not treat them as vendor statements, and never use them alone to assert current pricing or numeric limits. Every price or "
        "numeric plan limit must match an excerpt and be attributed to its source "
        "and checked date. If a value is missing, conflicting, region-dependent, "
        "or ambiguous, say it could not be verified. Never claim personal testing "
        "or use first-person test language. If the operator supplied test recordings "
        "or results, describe only what those materials actually demonstrate.",
    ]
    for source in research.get("sources", []):
        if not isinstance(source, dict):
            continue
        excerpt = str(source.get("text_excerpt") or "").strip()
        if not excerpt:
            continue
        sections.append(
            "\nSOURCE [{kind}] {title}\nURL: {url}\nChecked: {checked}\n"
            "Evidence: {excerpt}".format(
                kind=("secondary independent coverage" if source.get("source_type") == "secondary" else source.get("page_type", "official_page")),
                title=source.get("title", ""),
                url=source.get("url", ""),
                checked=source.get("checked_at", ""),
                excerpt=excerpt[:2200],
            )
        )
    for item in research.get("pricing_evidence", [])[:30]:
        if not isinstance(item, dict):
            continue
        sections.append(
            "\nPRICING/LIMIT REFERENCE: {match} | {url} | checked {checked} | {snippet}".format(
                match=item.get("matched_text", ""),
                url=item.get("source_url", ""),
                checked=item.get("checked_at", ""),
                snippet=item.get("snippet", ""),
            )
        )
    context = "\n".join(sections)
    if len(context) > max_chars:
        context = context[:max_chars] + "\n[Research context truncated; use only visible evidence.]"
    return context


def audit_numeric_claims(script: str, research: dict) -> list[str]:
    """Return price/limit tokens in a script that are absent from retrieved pages."""
    identity = research.get("identity", {}) if isinstance(research, dict) else {}
    if identity.get("status") != "resolved":
        source_text = ""
    else:
        source_text = re.sub(
            r"\s+",
            "",
            " ".join(
                str(source.get("text_excerpt") or "")
                for source in research.get("sources", [])
                if isinstance(source, dict)
                and source.get("source_type", "official") == "official"
            ),
        ).casefold()
    unsupported = []
    seen = set()
    for match in _NUMERIC_CLAIM_PATTERN.finditer(str(script or "")):
        token = re.sub(r"\s+", "", match.group(0)).casefold()
        if token not in source_text and token not in seen:
            seen.add(token)
            unsupported.append(match.group(0))
    return unsupported

def research_product(product: str, output_dir: str | Path | None = None) -> dict:
    """Fetch official product pages and retain dated, hash-addressed evidence.

    Search fallback candidates are never silently accepted. No prices or plan
    limits are invented when official pages are inaccessible or incomplete.
    """
    identity = resolve_product_identity(product)
    result = {
        "schema_version": 1,
        "query": str(product or "")[:160],
        "generated_at": _checked_at(),
        "identity": identity,
        "sources": [],
        "pricing_evidence": [],
        "warnings": [],
    }
    if identity.get("status") != "resolved":
        result["warnings"].append(identity.get("warning") or "Product identity is unresolved.")
    else:
        selected = identity["selected"]
        domain = selected["domain"]
        try:
            pages = _discover_official_pages(selected["official_url"], domain)
        except (requests.RequestException, ResearchError, ValueError, TypeError) as exc:
            pages = []
            result["warnings"].append(
                f"Official homepage could not be retrieved: {type(exc).__name__}."
            )
        for page in pages:
            checked_at = _checked_at()
            try:
                html, final_url = _fetch_html(page["url"], official_domain=domain)
                parser = _PageParser()
                parser.feed(html)
                text = re.sub(r"\s+", " ", " ".join(parser.text)).strip()
                snapshot = {
                    "source_type": "official",
                    "page_type": page["page_type"],
                    "label": page["label"],
                    "url": final_url,
                    "publisher": domain,
                    "title": " ".join(parser.title)[:240],
                    "description": parser.description[:500],
                    "checked_at": checked_at,
                    "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                    "text_excerpt": text[:_MAX_TEXT_CHARS],
                    "truncated": len(text) > _MAX_TEXT_CHARS,
                }
                result["sources"].append(snapshot)
                if len(text) < 80:
                    result["warnings"].append(
                        f"{page['page_type']} page returned very little readable text; "
                        "dynamic content may not be available to the research fetcher."
                    )
                result["pricing_evidence"].extend(
                    _pricing_evidence(
                        text,
                        url=final_url,
                        page_type=page["page_type"],
                        checked_at=checked_at,
                    )
                )
            except (requests.RequestException, ResearchError, ValueError, TypeError) as exc:
                result["warnings"].append(
                    f"{page['page_type']} source could not be retrieved: {type(exc).__name__}."
                )

        # Independent coverage broadens the brief but never authorizes pricing
        # or numeric plan-limit claims; those remain gated by official sources.
        try:
            candidates = _secondary_candidates(product, domain)
        except (requests.RequestException, ValueError, TypeError):
            candidates = []
            result["warnings"].append("Independent-source discovery was unavailable.")
        for candidate in candidates:
            checked_at = _checked_at()
            try:
                secondary_html, final_url = _fetch_html(
                    candidate["url"], official_domain=candidate["domain"]
                )
                parser = _PageParser()
                parser.feed(secondary_html)
                secondary_text = re.sub(r"\s+", " ", " ".join(parser.text)).strip()
                if len(secondary_text) < 160:
                    result["warnings"].append(
                        f"Independent source {candidate['domain']} returned too little readable text."
                    )
                    continue
                result["sources"].append({
                    "source_type": "secondary",
                    "page_type": "independent_review",
                    "label": "Independent coverage — corroboration only",
                    "url": final_url,
                    "publisher": candidate["domain"],
                    "title": " ".join(parser.title)[:240] or candidate["title"],
                    "description": parser.description[:500],
                    "checked_at": checked_at,
                    "sha256": hashlib.sha256(secondary_text.encode("utf-8")).hexdigest(),
                    "text_excerpt": secondary_text[:6000],
                    "truncated": len(secondary_text) > 6000,
                    "verification": candidate["verification"],
                })
            except (requests.RequestException, ResearchError, ValueError, TypeError) as exc:
                result["warnings"].append(
                    f"Independent source {candidate['domain']} could not be retrieved: {type(exc).__name__}."
                )

    if identity.get("status") == "resolved" and not any(
        source.get("source_type", "official") == "official"
        for source in result["sources"]
        if isinstance(source, dict)
    ):
        result["warnings"].append(
            "No official source content was retrieved; do not state current prices or plan limits."
        )
    if output_dir is not None:
        slug = re.sub(r"[^a-z0-9]+", "-", str(product or "").casefold()).strip("-")[:64] or "product"
        target = Path(output_dir) / "research" / slug / "research.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        result["research_file"] = str(target)
    return result
