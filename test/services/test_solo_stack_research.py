import json

import pytest

from app.services import solo_stack_research as research


class FakeResponse:
    def __init__(self, *, payload=None, text="", status_code=200, headers=None, chunks=None):
        self._payload = payload
        self.text = text
        self.status_code = status_code
        self.headers = headers or {}
        self._chunks = chunks if chunks is not None else [text.encode("utf-8")]
        self.encoding = "utf-8"
        self.closed = False

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise research.requests.HTTPError(f"HTTP {self.status_code}")

    def iter_content(self, chunk_size=65536):
        yield from self._chunks

    def close(self):
        self.closed = True


def _wikidata_entity(entity_id, official_url):
    return FakeResponse(payload={
        "entities": {
            entity_id: {
                "claims": {
                    "P856": [{
                        "mainsnak": {
                            "datavalue": {"value": official_url}
                        }
                    }]
                }
            }
        }
    })


def test_safe_https_url_rejects_http_credentials_and_invalid_hosts():
    assert research._safe_https_url("https://example.com/path") == "https://example.com/path"
    assert research._safe_https_url("https://example.com/path#fragment") == "https://example.com/path"
    assert research._safe_https_url("http://example.com/path") is None
    assert research._safe_https_url("https://user:pass@example.com/path") is None


def test_public_host_guard_rejects_private_and_accepts_public_dns(monkeypatch):
    monkeypatch.setattr(
        research.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [(None, None, None, None, ("10.0.0.2", 443))],
    )
    with pytest.raises(research.ResearchError, match="non-public"):
        research._assert_public_host("internal.example")

    monkeypatch.setattr(
        research.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [(None, None, None, None, ("8.8.8.8", 443))],
    )
    research._assert_public_host("public.example")


def test_exact_wikidata_identity_resolves_only_with_official_site(monkeypatch):
    responses = iter([
        FakeResponse(payload={"search": [{
            "id": "Q123", "label": "Acme AI", "description": "AI software"
        }]}),
        _wikidata_entity("Q123", "https://acme.example/"),
    ])
    monkeypatch.setattr(research.requests, "get", lambda *args, **kwargs: next(responses))

    result = research.resolve_product_identity("Acme AI")

    assert result["status"] == "resolved"
    assert result["selected"]["wikidata_id"] == "Q123"
    assert result["selected"]["official_url"] == "https://acme.example/"


def test_multiple_exact_wikidata_matches_require_confirmation(monkeypatch):
    responses = iter([
        FakeResponse(payload={"search": [
            {"id": "Q1", "label": "Acme", "description": "First product"},
            {"id": "Q2", "label": "Acme", "description": "Second product"},
        ]}),
        _wikidata_entity("Q1", "https://one.example/"),
        _wikidata_entity("Q2", "https://two.example/"),
    ])
    monkeypatch.setattr(research.requests, "get", lambda *args, **kwargs: next(responses))

    result = research.resolve_product_identity("Acme")

    assert result["status"] == "needs_confirmation"
    assert result["selected"] is None
    assert len(result["candidates"]) == 2


def test_search_fallback_returns_candidates_but_never_auto_selects(monkeypatch):
    responses = iter([
        FakeResponse(payload={"search": []}),
        FakeResponse(text=(
            '<a class="result__a" href="https://duckduckgo.com/l/?uddg='
            'https%3A%2F%2Facme.example%2F">Acme AI Official Website</a>'
        )),
    ])
    monkeypatch.setattr(research.requests, "get", lambda *args, **kwargs: next(responses))

    result = research.resolve_product_identity("Acme AI")

    assert result["status"] == "needs_confirmation"
    assert result["selected"] is None
    assert result["candidates"][0]["domain"] == "acme.example"
    assert "requires_confirmation" in result["candidates"][0]["discovery_method"]


def test_fetch_html_allows_same_domain_redirect_and_bounds_content(monkeypatch):
    monkeypatch.setattr(research, "_assert_public_host", lambda host: None)
    responses = iter([
        FakeResponse(status_code=301, headers={"Location": "https://www.acme.example/home"}),
        FakeResponse(
            text="<html><title>Acme</title></html>",
            headers={"Content-Type": "text/html", "Content-Length": "33"},
            chunks=[b"<html><title>Acme</title></html>"],
        ),
    ])
    monkeypatch.setattr(research.requests, "get", lambda *args, **kwargs: next(responses))

    html, final_url = research._fetch_html(
        "https://acme.example/", official_domain="acme.example"
    )

    assert "<title>Acme</title>" in html
    assert final_url == "https://www.acme.example/home"


def test_fetch_html_rejects_cross_domain_redirect(monkeypatch):
    monkeypatch.setattr(research, "_assert_public_host", lambda host: None)
    response = FakeResponse(
        status_code=302, headers={"Location": "https://evil.example/landing"}
    )
    monkeypatch.setattr(research.requests, "get", lambda *args, **kwargs: response)

    with pytest.raises(research.ResearchError, match="left the resolved official"):
        research._fetch_html("https://acme.example/", official_domain="acme.example")
    assert response.closed


def test_research_product_saves_dated_official_pricing_evidence(monkeypatch, tmp_path):
    monkeypatch.setattr(research, "resolve_product_identity", lambda name: {
        "status": "resolved",
        "query": name,
        "selected": {
            "name": "Acme AI",
            "official_url": "https://acme.example/",
            "domain": "acme.example",
        },
        "candidates": [],
    })
    monkeypatch.setattr(research, "_secondary_candidates", lambda product, domain: [])
    monkeypatch.setattr(research, "_discover_official_pages", lambda homepage, domain: [
        {"url": "https://acme.example/", "page_type": "homepage", "label": "Homepage"},
        {"url": "https://acme.example/pricing", "page_type": "pricing", "label": "Pricing"},
    ])

    def fake_fetch(url, *, official_domain):
        if url.endswith("/pricing"):
            return (
                "<html><title>Pricing</title><body>Starter $10/month. "
                "Pro $25/month. Includes 100 credits.</body></html>",
                url,
            )
        return (
            "<html><title>Acme AI</title><body>AI workflow software.</body></html>",
            url,
        )

    monkeypatch.setattr(research, "_fetch_html", fake_fetch)
    result = research.research_product("Acme AI", tmp_path)

    assert len(result["sources"]) == 2
    assert result["pricing_evidence"]
    assert any(item["matched_text"] == "$10" for item in result["pricing_evidence"])
    assert all(item["source_url"].startswith("https://acme.example/") for item in result["pricing_evidence"])
    saved = tmp_path / "research" / "acme-ai" / "research.json"
    assert saved.is_file()
    assert json.loads(saved.read_text(encoding="utf-8"))["identity"]["status"] == "resolved"


def test_unresolved_product_does_not_invent_sources_or_prices(monkeypatch):
    monkeypatch.setattr(research, "resolve_product_identity", lambda name: {
        "status": "unresolved",
        "query": name,
        "candidates": [],
        "warning": "No official product identity.",
    })

    result = research.research_product("Unknown Tool")

    assert result["sources"] == []
    assert result["pricing_evidence"] == []
    assert result["warnings"]


def test_product_query_normalization_removes_only_common_intent_suffixes():
    assert research.normalize_product_query("Canva review 2026") == "Canva"
    assert research.normalize_product_query("Pricing of Canva") == "Canva"
    assert research.normalize_product_query("Notion AI") == "Notion AI"


def test_numeric_claim_audit_requires_values_in_retrieved_source_text():
    evidence = {
        "identity": {"status": "resolved"},
        "sources": [{
            "text_excerpt": "Starter costs $10/month and includes 100 credits.",
        }],
    }
    assert research.audit_numeric_claims(
        "Starter costs $10/month and includes 100 credits.", evidence
    ) == []
    assert research.audit_numeric_claims(
        "Starter costs $20/month.", evidence
    ) == ["$20"]


def test_numeric_claim_audit_blocks_numbers_when_product_identity_is_unresolved():
    unresolved = {"identity": {"status": "needs_confirmation"}, "sources": []}
    assert research.audit_numeric_claims("Plans start at $9/month.", unresolved) == ["$9"]


def test_research_prompt_context_marks_unresolved_product_identity():
    prompt = research.build_research_prompt_context({
        "query": "AI meeting tools",
        "identity": {
            "status": "needs_confirmation",
            "candidates": [{"name": "Candidate Tool", "domain": "candidate.example"}],
        },
    })
    assert "PRODUCT IDENTITY IS NOT VERIFIED" in prompt
    assert "Do not state current prices" in prompt
    assert "Candidate Tool" in prompt



def test_secondary_sources_are_context_only_and_cannot_authorize_numeric_claims(monkeypatch, tmp_path):
    monkeypatch.setattr(research, "resolve_product_identity", lambda name: {
        "status": "resolved",
        "query": name,
        "selected": {
            "name": "Acme AI",
            "official_url": "https://acme.example/",
            "domain": "acme.example",
        },
        "candidates": [],
    })
    monkeypatch.setattr(research, "_discover_official_pages", lambda homepage, domain: [
        {"url": "https://acme.example/", "page_type": "homepage", "label": "Homepage"},
    ])
    monkeypatch.setattr(research, "_secondary_candidates", lambda product, domain: [{
        "title": "Acme AI independent review",
        "url": "https://reviewer.example/acme",
        "domain": "reviewer.example",
        "verification": "search_candidate_not_independently_verified",
    }])

    def fake_fetch(url, *, official_domain):
        if official_domain == "acme.example":
            return "<html><title>Acme</title><body>Official product description.</body></html>", url
        return (
            "<html><title>Independent review</title><body>"
            "Reviewer reports Acme AI costs $99 per month in their experience. "
            "This is independent commentary and not an official price statement."
            "</body></html>",
            url,
        )

    monkeypatch.setattr(research, "_fetch_html", fake_fetch)
    result = research.research_product("Acme AI", tmp_path)

    secondary = [item for item in result["sources"] if item.get("source_type") == "secondary"]
    assert len(secondary) == 1
    assert secondary[0]["publisher"] == "reviewer.example"
    assert "$99" in secondary[0]["text_excerpt"]
    assert research.audit_numeric_claims("Acme AI costs $99 per month.", result) == ["$99"]
    prompt = research.build_research_prompt_context(result)
    assert "Secondary sources are context and corroboration only" in prompt
    assert "secondary independent coverage" in prompt


def test_secondary_source_cannot_satisfy_numeric_audit_without_official_support():
    research_data = {
        "identity": {"status": "resolved"},
        "sources": [{
            "source_type": "secondary",
            "text_excerpt": "Independent reviewer says the plan costs $99/month.",
        }],
    }
    assert research.audit_numeric_claims("The plan costs $99/month.", research_data) == ["$99"]



def test_secondary_discovery_excludes_official_domain_and_blocked_publishers(monkeypatch):
    response = FakeResponse(text=(
        '<a class="result__a" href="https://www.acme.example/blog">Acme AI official blog</a>'
        '<a class="result__a" href="https://reddit.com/r/acme">Acme AI discussion</a>'
        '<a class="result__a" href="https://review-acme.example/acme">Acme AI independent review</a>'
    ))
    monkeypatch.setattr(research.requests, "get", lambda *args, **kwargs: response)

    candidates = research._secondary_candidates("Acme AI", "acme.example")

    assert len(candidates) == 1
    assert candidates[0]["domain"] == "review-acme.example"
    assert candidates[0]["source_type"] == "secondary"



def test_secondary_only_research_still_warns_that_official_sources_are_missing(monkeypatch):
    monkeypatch.setattr(research, "resolve_product_identity", lambda name: {
        "status": "resolved",
        "query": name,
        "selected": {
            "name": "Acme AI",
            "official_url": "https://acme.example/",
            "domain": "acme.example",
        },
        "candidates": [],
    })
    monkeypatch.setattr(research, "_discover_official_pages", lambda homepage, domain: [])
    monkeypatch.setattr(research, "_secondary_candidates", lambda product, domain: [{
        "title": "Independent review",
        "url": "https://reviewer.example/acme",
        "domain": "reviewer.example",
        "verification": "search_candidate_not_independently_verified",
    }])
    monkeypatch.setattr(
        research,
        "_fetch_html",
        lambda url, *, official_domain: (
            "<html><title>Independent review</title><body>"
            + ("Independent review content " * 20)
            + "</body></html>",
            url,
        ),
    )

    result = research.research_product("Acme AI")

    assert any("No official source content was retrieved" in warning for warning in result["warnings"])
    assert all(item.get("source_type") == "secondary" for item in result["sources"])
