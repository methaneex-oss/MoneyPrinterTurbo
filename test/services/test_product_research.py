import hashlib
import json
import socket
import tempfile
from concurrent.futures import ThreadPoolExecutor
import unittest
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, patch

import requests
from PIL import Image
from requests.adapters import HTTPAdapter

from app.services.product_research import (
    EvidenceClaim,
    ProductIdentity,
    ProductResearchReport,
    ProductResearchService,
    record_script_evidence_review,
    record_official_visual_review,
    ResearchSource,
    SearchResult,
    _PageParser,
    build_script_traceability,
    _SearchResultsParser,
    _safe_public_url,
)


class TestScriptEvidenceReview(unittest.TestCase):
    def _trace_file(self, directory):
        path = Path(directory) / "script_evidence_trace.json"
        path.write_text(
            json.dumps({
                "schema_version": 1,
                "paragraphs": [{
                    "paragraph_index": 1,
                    "paragraph_text": "The Pro plan includes ten projects.",
                    "candidate_claims": [{
                        "claim_id": "claim-pro-1",
                        "claim_text": "The Pro plan includes ten projects.",
                    }],
                }],
            }),
            encoding="utf-8",
        )
        return path

    def test_records_operator_assessment_with_trace_and_text_fingerprints(self):
        with tempfile.TemporaryDirectory() as directory:
            trace_path = self._trace_file(directory)
            record = record_script_evidence_review(
                trace_path,
                1,
                "claim-pro-1",
                verdict="supports_paragraph",
                rationale="The cited source explicitly states the same plan limit.",
            )
            ledger = json.loads(
                (Path(directory) / "script_evidence_review.json").read_text(encoding="utf-8")
            )
        self.assertEqual(record["review_type"], "operator_attestation")
        self.assertEqual(record["verdict"], "supports_paragraph")
        self.assertEqual(len(record["trace_sha256"]), 64)
        self.assertEqual(len(record["paragraph_sha256"]), 64)
        self.assertEqual(len(ledger["reviews"]), 1)
        self.assertIn("not automated semantic verification", ledger["interpretation"])

    def test_updates_existing_assessment_instead_of_duplicating_it(self):
        with tempfile.TemporaryDirectory() as directory:
            trace_path = self._trace_file(directory)
            arguments = {
                "trace_path": trace_path,
                "paragraph_index": 1,
                "claim_id": "claim-pro-1",
            }
            record_script_evidence_review(
                **arguments,
                verdict="supports_paragraph",
                rationale="The source wording matches the statement.",
            )
            record_script_evidence_review(
                **arguments,
                verdict="requires_script_revision",
                rationale="The source is narrower than the script paragraph.",
            )
            ledger = json.loads(
                (Path(directory) / "script_evidence_review.json").read_text(encoding="utf-8")
            )
        self.assertEqual(len(ledger["reviews"]), 1)
        self.assertEqual(ledger["reviews"][0]["verdict"], "requires_script_revision")

    def test_rejects_missing_candidate_and_invalid_review_values(self):
        with tempfile.TemporaryDirectory() as directory:
            trace_path = self._trace_file(directory)
            with self.assertRaises(ValueError):
                record_script_evidence_review(
                    trace_path, 2, "claim-pro-1",
                    verdict="supports_paragraph", rationale="Valid review rationale.",
                )
            with self.assertRaises(ValueError):
                record_script_evidence_review(
                    trace_path, 1, "claim-pro-1",
                    verdict="approved", rationale="Valid review rationale.",
                )
            with self.assertRaises(ValueError):
                record_script_evidence_review(
                    trace_path, 1, "claim-pro-1",
                    verdict="supports_paragraph", rationale=" ",
                )

    def test_rejects_review_when_trace_changed_after_ui_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            trace_path = self._trace_file(directory)
            first_record = record_script_evidence_review(
                trace_path,
                1,
                "claim-pro-1",
                verdict="supports_paragraph",
                rationale="The original displayed trace matched the source.",
            )
            ledger_path = Path(directory) / "script_evidence_review.json"
            original_ledger = ledger_path.read_bytes()
            trace = json.loads(trace_path.read_text(encoding="utf-8"))
            trace["paragraphs"][0]["paragraph_text"] = (
                "The Pro plan includes ten projects and shared workspaces."
            )
            trace_path.write_text(json.dumps(trace), encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "changed after it was displayed"):
                record_script_evidence_review(
                    trace_path,
                    1,
                    "claim-pro-1",
                    verdict="requires_script_revision",
                    rationale="The displayed source no longer matches the trace.",
                    expected_trace_sha256=first_record["trace_sha256"],
                )

            self.assertEqual(ledger_path.read_bytes(), original_ledger)

    def test_changed_trace_refreshes_fingerprints_for_reassessment(self):
        with tempfile.TemporaryDirectory() as directory:
            trace_path = self._trace_file(directory)
            first = record_script_evidence_review(
                trace_path, 1, "claim-pro-1",
                verdict="supports_paragraph",
                rationale="The source wording matches the paragraph.",
            )
            trace = json.loads(trace_path.read_text(encoding="utf-8"))
            trace["paragraphs"][0]["paragraph_text"] = (
                "The Pro plan includes ten projects and shared workspaces."
            )
            trace_path.write_text(json.dumps(trace), encoding="utf-8")
            second = record_script_evidence_review(
                trace_path, 1, "claim-pro-1",
                verdict="requires_script_revision",
                rationale="The updated paragraph adds a claim not covered by this source.",
            )
            ledger = json.loads(
                (Path(directory) / "script_evidence_review.json").read_text(encoding="utf-8")
            )
        self.assertNotEqual(first["trace_sha256"], second["trace_sha256"])
        self.assertNotEqual(first["paragraph_sha256"], second["paragraph_sha256"])
        self.assertEqual(len(ledger["reviews"]), 1)
        self.assertEqual(ledger["reviews"][0]["verdict"], "requires_script_revision")

    def test_concurrent_assessments_do_not_drop_ledger_updates(self):
        with tempfile.TemporaryDirectory() as directory:
            trace_path = self._trace_file(directory)
            trace = json.loads(trace_path.read_text(encoding="utf-8"))
            trace["paragraphs"][0]["candidate_claims"] = [
                {
                    "claim_id": f"claim-{index}",
                    "claim_text": f"Candidate claim {index} is recorded.",
                }
                for index in range(12)
            ]
            trace_path.write_text(json.dumps(trace), encoding="utf-8")

            def save(index):
                return record_script_evidence_review(
                    trace_path,
                    1,
                    f"claim-{index}",
                    verdict="supports_paragraph",
                    rationale=f"Concurrent operator assessment number {index}.",
                )

            with ThreadPoolExecutor(max_workers=12) as executor:
                records = list(executor.map(save, range(12)))

            ledger = json.loads(
                (Path(directory) / "script_evidence_review.json").read_text(encoding="utf-8")
            )
        self.assertEqual(len(records), 12)
        self.assertEqual(len(ledger["reviews"]), 12)
        self.assertEqual(
            {item["claim_id"] for item in ledger["reviews"]},
            {f"claim-{index}" for index in range(12)},
        )

    def test_rejects_corrupt_existing_ledger_without_overwriting_it(self):
        with tempfile.TemporaryDirectory() as directory:
            trace_path = self._trace_file(directory)
            ledger_path = Path(directory) / "script_evidence_review.json"
            ledger_path.write_text("{invalid", encoding="utf-8")
            with self.assertRaises(ValueError):
                record_script_evidence_review(
                    trace_path, 1, "claim-pro-1",
                    verdict="supports_paragraph",
                    rationale="The cited source explicitly supports this statement.",
                )
            self.assertEqual(ledger_path.read_text(encoding="utf-8"), "{invalid")


class TestSearchResultsParser(unittest.TestCase):
    def test_extracts_result_title_url_and_snippet(self):
        html = """
        <div class="result">
          <a class="result__a" href="https://duckduckgo.com/l/?uddg=https%3A%2F%2Facme.com%2F">
            Acme Official Website
          </a>
          <a class="result__snippet">The official Acme software platform.</a>
        </div>
        """
        parser = _SearchResultsParser()
        parser.feed(html)
        parser.close()
        self.assertEqual(len(parser.results), 1)
        self.assertEqual(parser.results[0]["url"], "https://acme.com/")
        self.assertIn("Acme Official Website", parser.results[0]["title"])
        self.assertIn("official Acme", parser.results[0]["snippet"])


class TestPageParser(unittest.TestCase):
    def test_extracts_visible_text_and_ignores_scripts(self):
        html = """
        <html>
          <head>
            <title>Acme Pricing</title>
            <meta property="og:image" content="/assets/acme-product.png">
            <script>FAKE_PRICE = '$999';</script>
          </head>
          <body>
            <h1>Plans and pricing</h1>
            <p>The Pro plan costs $20 per month.</p>
            <img src="/assets/acme-logo.svg" alt="Acme logo">
            <img data-src="/assets/dashboard.png" alt="Dashboard screenshot">
            <ul><li>Includes 10 projects and 100 credits.</li></ul>
          </body>
        </html>
        """
        parser = _PageParser("https://acme.com/pricing")
        parser.feed(html)
        parser.close()
        page = parser.parsed()
        self.assertEqual(page["title"], "Acme Pricing")
        self.assertIn("The Pro plan costs $20 per month", page["text"])
        self.assertNotIn("FAKE_PRICE", page["text"])
        self.assertIn("Plans and pricing", page["headings"])
        self.assertIn("Includes 10 projects and 100 credits.", page["list_items"])
        self.assertEqual(len(page["images"]), 3)
        self.assertTrue(any("acme-logo.svg" in image["url"] for image in page["images"]))
        self.assertTrue(any("acme-product.png" in image["url"] for image in page["images"]))

    def test_extracts_json_ld_without_exposing_script_text_as_visible_copy(self):
        html = """
        <html><head>
          <meta property="article:published_time" content="2026-11-01T00:00:00Z">
          <meta property="article:modified_time" content="2026-12-01T00:00:00Z">
          <script type="application/ld+json">
            {"@context":"https://schema.org","@type":"SoftwareApplication",
             "name":"Acme","offers":{"@type":"Offer","price":"19.99",
             "priceCurrency":"USD"}}
          </script>
          <script>FAKE_PLAN = "Enterprise";</script>
          <script type="application/ld+json">{invalid json}</script>
        </head><body><p>Acme software for teams.</p></body></html>
        """
        parser = _PageParser("https://acme.com/")
        parser.feed(html)
        parser.close()
        page = parser.parsed()
        self.assertEqual(len(page["structured_data"]), 1)
        self.assertEqual(page["structured_data"][0]["name"], "Acme")
        self.assertEqual(page["structured_data_errors"], 1)
        self.assertEqual(page["date_metadata"]["published_at"], "2026-11-01T00:00:00Z")
        self.assertEqual(page["date_metadata"]["modified_at"], "2026-12-01T00:00:00Z")
        self.assertNotIn("priceCurrency", page["text"])
        self.assertNotIn("FAKE_PLAN", page["text"])


class _FakeResponse:
    def __init__(self, text, url, content_type="text/html; charset=utf-8"):
        self.text = text
        self.url = url
        self.content = text.encode("utf-8")
        self.status_code = 200
        self.headers = {
            "Content-Type": content_type,
            "Content-Length": str(len(self.content)),
        }

    def raise_for_status(self):
        return None

    def close(self):
        return None

    def iter_content(self, chunk_size=65536):
        for offset in range(0, len(self.content), chunk_size):
            yield self.content[offset:offset + chunk_size]


class _FakeBinaryResponse:
    def __init__(self, content, url, content_type="image/png"):
        self.content = content
        self.url = url
        self.status_code = 200
        self.encoding = "utf-8"
        self.headers = {
            "Content-Type": content_type,
            "Content-Length": str(len(content)),
        }

    def raise_for_status(self):
        return None

    def close(self):
        return None

    def iter_content(self, chunk_size=65536):
        for offset in range(0, len(self.content), chunk_size):
            yield self.content[offset:offset + chunk_size]


class TestProductResearchVisualDownloads(unittest.TestCase):
    @staticmethod
    def _png_bytes():
        buffer = BytesIO()
        Image.new("RGB", (64, 64), "white").save(buffer, format="PNG")
        return buffer.getvalue()

    def _report(self, url):
        return ProductResearchReport(
            query="Acme",
            status="research_ready",
            identity=ProductIdentity(
                "Acme", "Acme", "https://acme.com", "acme.com", "resolved", "high"
            ),
            official_visual_assets=[{
                "asset_type": "official_product_visual",
                "url": url,
                "source_page_url": "https://acme.com/",
                "verification_status": "unverified_candidate",
            }],
        )

    def test_downloads_decodable_raster_candidate_for_review_only(self):
        url = "https://acme.com/assets/dashboard.png"
        response = _FakeBinaryResponse(self._png_bytes(), url)
        report = self._report(url)
        service = ProductResearchService()
        with tempfile.TemporaryDirectory() as task_directory:
            with patch.object(service, "_get_safe_response", return_value=(response, url, None)):
                warnings_out = service.download_official_visuals(report, task_directory)
            self.assertFalse(warnings_out)
            asset = report.official_visual_assets[0]
            self.assertEqual(asset["download_status"], "downloaded_for_review")
            self.assertEqual(asset["rights_status"], "unverified")
            self.assertFalse(asset["rights_eligible_for_auto_use"])
            local_path = Path(task_directory) / asset["local_path"]
            self.assertTrue(local_path.is_file())
            with Image.open(local_path) as image:
                self.assertEqual(image.size, (64, 64))

    def test_rejects_svg_and_unsupported_media_types(self):
        url = "https://acme.com/assets/logo.svg"
        response = _FakeBinaryResponse(
            b"<svg xmlns='http://www.w3.org/2000/svg'></svg>",
            url,
            content_type="image/svg+xml",
        )
        report = self._report(url)
        service = ProductResearchService()
        with tempfile.TemporaryDirectory() as task_directory:
            with patch.object(service, "_get_safe_response", return_value=(response, url, None)):
                warnings_out = service.download_official_visuals(report, task_directory)
        self.assertTrue(warnings_out)
        asset = report.official_visual_assets[0]
        self.assertEqual(asset["download_status"], "blocked_unsupported_media_type")
        self.assertNotIn("local_path", asset)

    def test_rejects_declared_mime_that_disagrees_with_decoded_format(self):
        url = "https://acme.com/assets/mislabelled.png"
        response = _FakeBinaryResponse(self._png_bytes(), url, content_type="image/jpeg")
        report = self._report(url)
        service = ProductResearchService()
        with tempfile.TemporaryDirectory() as task_directory:
            with patch.object(service, "_get_safe_response", return_value=(response, url, None)):
                service.download_official_visuals(report, task_directory)
        asset = report.official_visual_assets[0]
        self.assertEqual(asset["download_status"], "blocked_mime_mismatch")
        self.assertNotIn("local_path", asset)

    def test_rejects_declared_oversized_image_before_reading_body(self):
        url = "https://acme.com/assets/large.png"
        response = _FakeBinaryResponse(self._png_bytes(), url)
        response.headers["Content-Length"] = str(9 * 1024 * 1024)
        report = self._report(url)
        service = ProductResearchService()
        with tempfile.TemporaryDirectory() as task_directory:
            with patch.object(service, "_get_safe_response", return_value=(response, url, None)):
                with patch.object(service, "_read_bounded_content") as read:
                    service.download_official_visuals(report, task_directory)
        read.assert_not_called()
        self.assertEqual(
            report.official_visual_assets[0]["download_status"],
            "blocked_size_limit",
        )

    def test_rejects_streamed_image_body_over_limit_without_content_length(self):
        url = "https://acme.com/assets/chunked.png"
        response = _FakeBinaryResponse(b"x" * 20, url)
        response.headers["Content-Length"] = ""
        report = self._report(url)
        service = ProductResearchService()
        with tempfile.TemporaryDirectory() as task_directory:
            with patch("app.services.product_research.MAX_IMAGE_BYTES", 10):
                with patch.object(service, "_get_safe_response", return_value=(response, url, None)):
                    warnings_out = service.download_official_visuals(report, task_directory)
        self.assertTrue(warnings_out)
        self.assertEqual(
            report.official_visual_assets[0]["download_status"],
            "blocked_size_limit",
        )
        self.assertNotIn("local_path", report.official_visual_assets[0])

    def test_rejects_private_image_url_before_fetch(self):
        report = self._report("http://127.0.0.1/private.png")
        service = ProductResearchService()
        with tempfile.TemporaryDirectory() as task_directory:
            with patch.object(service, "_get_safe_response") as fetch:
                service.download_official_visuals(report, task_directory)
        fetch.assert_not_called()
        self.assertEqual(
            report.official_visual_assets[0]["download_status"],
            "rejected_unsafe_url",
        )


class TestOfficialVisualReviewLedger(unittest.TestCase):
    def _report_file(self, directory):
        task_root = Path(directory)
        image_path = task_root / "solo_stack_assets" / "candidate.png"
        image_path.parent.mkdir(parents=True)
        image_bytes = b"verified-candidate-bytes"
        image_path.write_bytes(image_bytes)
        report_path = task_root / "product_research.json"
        (task_root / "script.json").write_text(
            json.dumps({"expected_visual_scenes": ["Pricing", "Features"]}),
            encoding="utf-8",
        )
        report_path.write_text(
            json.dumps({
                "official_visual_assets": [{
                    "download_status": "downloaded_for_review",
                    "local_path": "solo_stack_assets/candidate.png",
                    "content_sha256": hashlib.sha256(image_bytes).hexdigest(),
                    "rights_status": "unverified",
                    "rights_eligible_for_auto_use": False,
                }]
            }),
            encoding="utf-8",
        )
        return report_path

    def test_saves_user_attestation_but_never_enables_automatic_use(self):
        with tempfile.TemporaryDirectory() as directory:
            report_path = self._report_file(directory)
            asset = record_official_visual_review(
                report_path,
                0,
                rights_basis="permission_granted",
                rights_reference="https://vendor.example/licence",
                scene_label="Pricing",
                authenticity_confirmed=True,
                approved_for_current_render=True,
            )
            saved = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertEqual(asset["rights_status"], "user_attested")
        self.assertTrue(asset["selected_for_manual_timeline_review"])
        self.assertEqual(asset["scene_label"], "Pricing")
        self.assertTrue(asset["visual_review"]["approved_for_current_render"])
        self.assertFalse(asset["rights_eligible_for_auto_use"])
        self.assertFalse(asset["visual_review"]["automatic_timeline_insertion"])
        self.assertEqual(
            saved["official_visual_assets"][0]["visual_review"]["content_sha256"],
            asset["content_sha256"],
        )

    def test_requires_explicit_authenticity_and_manual_selection(self):
        with tempfile.TemporaryDirectory() as directory:
            report_path = self._report_file(directory)
            with self.assertRaises(ValueError):
                record_official_visual_review(
                    report_path, 0,
                    rights_basis="user_owned",
                    rights_reference="Owner-created source file",
                    scene_label="Pricing",
                    authenticity_confirmed=False,
                    approved_for_current_render=True,
                )
            with self.assertRaises(ValueError):
                record_official_visual_review(
                    report_path, 0,
                    rights_basis="user_owned",
                    rights_reference="Owner-created source file",
                    scene_label="Pricing",
                    authenticity_confirmed=True,
                    approved_for_current_render=False,
                )

    def test_rejects_missing_rights_reference_and_unknown_basis(self):
        with tempfile.TemporaryDirectory() as directory:
            report_path = self._report_file(directory)
            common = {
                "scene_label": "Pricing",
                "authenticity_confirmed": True,
                "approved_for_current_render": True,
            }
            with self.assertRaises(ValueError):
                record_official_visual_review(
                    report_path, 0, rights_basis="unknown",
                    rights_reference="some evidence", **common
                )
            with self.assertRaises(ValueError):
                record_official_visual_review(
                    report_path, 0, rights_basis="user_owned",
                    rights_reference="", **common
                )

    def test_rejects_scene_not_in_generated_script(self):
        with tempfile.TemporaryDirectory() as directory:
            report_path = self._report_file(directory)
            with self.assertRaises(ValueError):
                record_official_visual_review(
                    report_path, 0,
                    rights_basis="user_owned",
                    rights_reference="Original file created by me",
                    scene_label="Invented scene",
                    authenticity_confirmed=True,
                    approved_for_current_render=True,
                )

    def test_rejects_changed_candidate_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            report_path = self._report_file(directory)
            candidate = Path(directory) / "solo_stack_assets" / "candidate.png"
            candidate.write_bytes(b"changed-after-download")
            with self.assertRaises(ValueError):
                record_official_visual_review(
                    report_path, 0,
                    rights_basis="user_owned",
                    rights_reference="Original file created by me",
                    scene_label="Pricing",
                    authenticity_confirmed=True,
                    approved_for_current_render=True,
                )

    def test_rejects_asset_path_escape(self):
        with tempfile.TemporaryDirectory() as directory:
            report_path = self._report_file(directory)
            report = json.loads(report_path.read_text(encoding="utf-8"))
            report["official_visual_assets"][0]["local_path"] = "../outside.png"
            report_path.write_text(json.dumps(report), encoding="utf-8")
            with self.assertRaises(ValueError):
                record_official_visual_review(
                    report_path, 0,
                    rights_basis="user_owned",
                    rights_reference="Original file created by me",
                    scene_label="Pricing",
                    authenticity_confirmed=True,
                    approved_for_current_render=True,
                )

    def test_rejects_non_object_research_report(self):
        with tempfile.TemporaryDirectory() as directory:
            report_path = Path(directory) / "product_research.json"
            report_path.write_text("[]", encoding="utf-8")
            with self.assertRaises(ValueError):
                record_official_visual_review(
                    report_path, 0,
                    rights_basis="user_owned",
                    rights_reference="Original file created by me",
                    scene_label="Pricing",
                    authenticity_confirmed=True,
                    approved_for_current_render=True,
                )


class TestProductResearchHttpBoundary(unittest.TestCase):
    @patch("app.services.product_research._resolve_public_addresses", return_value=["93.184.216.34"])
    def test_search_web_parses_and_filters_search_results(self, _resolve):
        html = """
        <a class="result__a" href="https://duckduckgo.com/l/?uddg=https%3A%2F%2Facme.com%2Fpricing">
          Acme Pricing
        </a>
        <a class="result__snippet">Official Acme pricing information.</a>
        """
        response = _FakeResponse(html, "https://html.duckduckgo.com/html/")
        service = ProductResearchService()
        with patch.object(service, "_get_pinned_response", return_value=response) as pinned:
            results = service.search_web("Acme pricing")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].url, "https://acme.com/pricing")
        self.assertEqual(results[0].domain, "acme.com")
        pinned.assert_called_once()

    def test_fetch_page_only_accepts_the_resolved_official_domain(self):
        service = ProductResearchService()
        with patch.object(service, "_get_pinned_response") as pinned:
            page, source, warning = service.fetch_page("https://evil.example/", "acme.com")
        self.assertIsNone(page)
        self.assertIsNone(source)
        self.assertIn("outside the resolved official domain", warning)
        pinned.assert_not_called()

    @patch("app.services.product_research._resolve_public_addresses", return_value=["93.184.216.34"])
    def test_fetch_page_records_source_hash_and_checked_time(self, _resolve):
        html = "<html><head><title>Acme Pricing</title></head><body><p>Pro costs $20 per month.</p></body></html>"
        response = _FakeResponse(html, "https://acme.com/pricing")
        service = ProductResearchService()
        with patch.object(service, "_get_pinned_response", return_value=response):
            page, source, warning = service.fetch_page("https://acme.com/pricing", "acme.com")
        self.assertIsNone(warning)
        self.assertIn("Pro costs $20 per month", page["text"])
        self.assertEqual(source.source_type, "official_pricing")
        self.assertEqual(len(source.content_sha256), 64)
        self.assertTrue(source.checked_at)


class TestProductResearchEvidence(unittest.TestCase):
    def setUp(self):
        self.service = ProductResearchService()

    def test_numeric_claims_keep_official_source_and_check_date(self):
        source = ResearchSource(
            title="Acme Pricing",
            url="https://acme.com/pricing",
            domain="acme.com",
            source_type="official_pricing",
            checked_at="2026-12-04T12:00:00+00:00",
            http_status=200,
            content_sha256="abc",
        )
        page = {
            "text": (
                "The Pro plan costs $20 per month and includes 10 projects "
                "and 100 credits."
            ),
            "headings": ["Plans and pricing"],
            "list_items": ["Includes advanced automation and reporting."],
        }
        pricing, limits, features = self.service._extract_claims(page, source)
        self.assertTrue(pricing)
        self.assertTrue(limits)
        self.assertTrue(features)
        self.assertEqual(pricing[0].source_url, source.url)
        self.assertEqual(pricing[0].checked_at, source.checked_at)
        self.assertEqual(pricing[0].plan.lower(), "pro")
        self.assertEqual(pricing[0].billing_cadence, "monthly")
        self.assertIn("$20", pricing[0].matched_values)
        self.assertIsNone(pricing[0].currency_code)
        self.assertEqual(pricing[0].currency_status, "ambiguous_symbol")
        self.assertIsNone(pricing[0].region_context)
        self.assertTrue(any("10 projects" in claim.matched_values for claim in limits))

    def test_currency_metadata_requires_explicit_currency_or_unambiguous_symbol(self):
        self.assertEqual(
            self.service._currency_metadata("The Pro plan costs US$20 per month for users in United States."),
            ("USD", "explicit_symbol_prefix", "United States"),
        )
        self.assertEqual(
            self.service._currency_metadata("The Pro plan costs $20 per month."),
            (None, "ambiguous_symbol", None),
        )
        self.assertEqual(
            self.service._currency_metadata("The Pro plan costs NGN 5,000 per month for users in Nigeria."),
            ("NGN", "explicit_code", "Nigeria"),
        )
        self.assertEqual(
            self.service._currency_metadata("The Pro plan costs ₦5,000 per month."),
            ("NGN", "unambiguous_symbol", None),
        )
        self.assertEqual(
            self.service._currency_metadata("The Pro plan costs 5,000 CAD per month."),
            ("CAD", "explicit_code", None),
        )
        source = ResearchSource(
            title="Acme Pricing",
            url="https://acme.com/pricing",
            domain="acme.com",
            source_type="official_pricing",
            checked_at="2026-12-04T12:00:00Z",
            http_status=200,
            content_sha256="abc",
        )
        page = {
            "text": "The Pro plan costs 5,000 CAD per month.",
            "headings": [],
            "list_items": [],
        }
        pricing, _limits, _features = self.service._extract_claims(page, source)
        self.assertEqual(pricing[0].matched_values, ["5,000 CAD"])
        self.assertEqual(pricing[0].currency_code, "CAD")

    def test_json_ld_offer_prices_and_features_keep_method_and_provenance(self):
        source = ResearchSource(
            title="Acme Pricing",
            url="https://acme.com/pricing",
            domain="acme.com",
            source_type="official_pricing",
            checked_at="2026-12-04T22:00:00Z",
            http_status=200,
            content_sha256="abc",
        )
        page = {
            "text": "Acme provides software for teams.",
            "headings": [],
            "list_items": [],
            "structured_data": [{
                "@context": "https://schema.org",
                "@type": "SoftwareApplication",
                "name": "Acme",
                "featureList": ["Team collaboration", "Automated reporting"],
                "offers": {
                    "@type": "https://schema.org/Offer",
                    "name": "Pro Plan",
                    "price": "19.99",
                    "priceCurrency": "USD",
                    "priceValidUntil": "2027-01-31",
                    "billingDuration": "P1M",
                    "eligibleRegion": {"@type": "Country", "name": "Nigeria"},
                },
            }, {
                "@type": "AggregateOffer",
                "name": "Team Plan",
                "lowPrice": "15.00",
                "highPrice": "35.00",
                "priceCurrency": "TWD",
            }],
        }
        pricing, limits, features = self.service._extract_claims(page, source)
        self.assertFalse(limits)
        structured_prices = [claim for claim in pricing if claim.evidence_method == "json_ld"]
        structured_price = next(claim for claim in structured_prices if claim.plan == "Pro")
        self.assertEqual(structured_price.currency_code, "USD")
        self.assertEqual(structured_price.region_context, "Nigeria")
        self.assertEqual(structured_price.billing_cadence, "monthly")
        self.assertEqual(structured_price.source_url, source.url)
        self.assertEqual(structured_price.checked_at, source.checked_at)
        self.assertIn("valid until 2027-01-31", structured_price.claim_text)
        structured_range = next(claim for claim in structured_prices if claim.plan == "Team")
        self.assertEqual(structured_range.currency_code, "TWD")
        self.assertEqual(structured_range.currency_status, "explicit_code_unverified")
        self.assertIn("15.00-35.00 TWD", structured_range.claim_text)
        structured_features = [claim for claim in features if claim.evidence_method == "json_ld"]
        self.assertEqual(len(structured_features), 2)
        self.assertTrue(all(claim.source_url == source.url for claim in structured_features))

    def test_source_metadata_tracks_publication_freshness_and_role(self):
        current = datetime.now(timezone.utc).isoformat()
        metadata = self.service._source_date_metadata(
            {
                "date_metadata": {
                    "published_at": "2020-01-01",
                    "modified_at": current,
                },
                "structured_data": [],
            },
            "official_pricing",
        )
        self.assertEqual(metadata["published_at"], "2020-01-01T00:00:00+00:00")
        self.assertEqual(metadata["freshness_status"], "within_90_days")
        self.assertLessEqual(metadata["source_age_days"], 0)
        self.assertEqual(metadata["source_role"], "vendor_primary")

        secondary = self.service._source_date_metadata(
            {"date_metadata": {}, "structured_data": []},
            "secondary_research",
        )
        self.assertEqual(secondary["freshness_status"], "unknown")
        self.assertEqual(secondary["source_role"], "external_secondary")

    def test_json_ld_dates_are_used_when_page_metadata_is_absent(self):
        metadata = self.service._source_date_metadata(
            {
                "date_metadata": {},
                "structured_data": [{
                    "@type": "Article",
                    "datePublished": "2020-01-01",
                    "dateModified": "2020-02-01",
                }],
            },
            "secondary_research",
        )
        self.assertEqual(metadata["published_at"], "2020-01-01T00:00:00+00:00")
        self.assertEqual(metadata["modified_at"], "2020-02-01T00:00:00+00:00")
        self.assertEqual(metadata["freshness_status"], "older_than_365_days")

    def test_claim_ids_are_stable_and_script_traceability_is_candidate_only(self):
        claim = EvidenceClaim(
            "pricing",
            "The Pro plan includes 10 projects and collaboration tools.",
            ["10 projects"],
            "Pro",
            "https://acme.com/pricing",
            "2026-12-04T00:00:00Z",
            "official_pricing",
            source_role="vendor_primary",
            source_freshness_status="within_90_days",
        )
        same_claim = EvidenceClaim(
            "pricing",
            "The Pro plan includes 10 projects and collaboration tools.",
            ["10 projects"],
            "Pro",
            "https://acme.com/pricing",
            "2026-12-04T00:00:00Z",
            "official_pricing",
            status="reviewed",
        )
        self.assertEqual(claim.claim_id, same_claim.claim_id)

        report = ProductResearchReport(
            query="Acme",
            status="research_ready",
            identity=ProductIdentity(
                "Acme", "Acme", "https://acme.com", "acme.com", "resolved", "high"
            ),
            pricing_claims=[claim],
        )
        trace = build_script_traceability(
            "Acme Pro includes 10 projects and collaboration tools.\n\n"
            "Today we compare three products for independent operators.",
            report,
        )
        self.assertEqual(trace["method"], "case_insensitive_token_overlap")
        self.assertEqual(trace["candidate_count"], 1)
        self.assertEqual(trace["unmatched_paragraph_count"], 1)
        candidate = trace["paragraphs"][0]["candidate_claims"][0]
        self.assertEqual(candidate["claim_id"], claim.claim_id)
        self.assertEqual(candidate["review_status"], "requires_manual_review")
        self.assertEqual(trace["paragraphs"][0]["trace_status"], "lexical_candidates_only")
        self.assertIn("do not prove", trace["interpretation"])

    def test_prompt_context_preserves_source_freshness_and_corroboration(self):
        claim = EvidenceClaim(
            "topic_context",
            "Acme supports team collaboration.",
            [],
            None,
            "https://example.com/article",
            "2026-12-04T00:00:00Z",
            "secondary_research",
            status="repeated_across_domains",
            source_role="external_secondary",
            source_freshness_status="within_90_days",
            source_published_at="2026-11-20T00:00:00+00:00",
            corroboration_count=2,
            corroborating_domains=["example.com", "example.org"],
        )
        report = ProductResearchReport(
            query="Acme",
            status="topic_research_ready",
            identity=ProductIdentity(
                "Acme", "Acme", None, None, "topic", "not_applicable"
            ),
            topic_claims=[claim],
        )
        context = report.to_prompt_context()
        self.assertIn("role=external_secondary", context)
        self.assertIn("freshness=within_90_days", context)
        self.assertIn("corroboration=2", context)
        self.assertIn("example.com,example.org", context)

    def test_topic_claim_corroboration_requires_exact_text_across_distinct_domains(self):
        claims = [
            EvidenceClaim(
                "topic_context", "Acme supports team collaboration.", [],
                None, "https://one.example.com/article", "2026-12-04T00:00:00Z",
                "secondary_research",
            ),
            EvidenceClaim(
                "topic_context", "ACME supports team collaboration!", [],
                None, "https://two.example.org/review", "2026-12-04T00:00:00Z",
                "secondary_research",
            ),
            EvidenceClaim(
                "topic_context", "Acme provides reporting.", [],
                None, "https://one.example.com/features", "2026-12-04T00:00:00Z",
                "secondary_research",
            ),
        ]
        groups = self.service._corroborate_topic_claims(claims)
        self.assertEqual(groups, 1)
        self.assertEqual(claims[0].status, "repeated_across_domains")
        self.assertEqual(claims[0].corroboration_count, 2)
        self.assertEqual(
            claims[0].corroborating_domains,
            ["example.com", "example.org"],
        )
        self.assertEqual(claims[2].status, "single_domain_claim")
        self.assertEqual(claims[2].corroboration_count, 1)

    def test_currency_variants_are_not_misreported_as_conflicting_prices(self):
        report = ProductResearchReport(
            query="Acme",
            status="research_partial",
            identity=ProductIdentity(
                "Acme", "Acme", "https://acme.com", "acme.com", "resolved", "high"
            ),
            pricing_claims=[
                EvidenceClaim(
                    "pricing", "The Pro plan costs $20 per month.", ["$20"],
                    "Pro", "https://acme.com/us", "2026-12-04T10:00:00Z",
                    "official_pricing", billing_cadence="monthly",
                    currency_status="ambiguous_symbol",
                ),
                EvidenceClaim(
                    "pricing", "The Pro plan costs CA$20 per month.", ["CA$20"],
                    "Pro", "https://acme.com/ca", "2026-12-04T10:00:00Z",
                    "official_pricing", billing_cadence="monthly",
                    currency_code="CAD", currency_status="explicit_symbol_prefix",
                ),
            ],
        )
        self.service._flag_conflicts(report)
        self.assertFalse(any("Conflicting official values" in warning for warning in report.warnings))

    def test_product_research_records_official_logo_and_screenshot_urls(self):
        identity = ProductIdentity(
            "Acme", "Acme", "https://acme.com/", "acme.com", "resolved", "high"
        )
        source = ResearchSource(
            title="Acme Pricing",
            url="https://acme.com/pricing",
            domain="acme.com",
            source_type="official_pricing",
            checked_at="2026-12-04T12:00:00Z",
            http_status=200,
            content_sha256="a" * 64,
            excerpt="Plans and pricing",
        )
        page = {
            "title": "Acme Pricing",
            "text": "The Pro plan costs $20 per month and includes 10 projects.",
            "headings": ["Plans and pricing"],
            "list_items": ["Includes 10 projects."],
            "links": [],
            "structured_data_errors": 1,
            "images": [
                {"url": "https://acme.com/assets/logo.svg", "alt": "Acme logo", "title": ""},
                {"url": "https://acme.com/assets/dashboard.png", "alt": "Dashboard screenshot", "title": ""},
                {"url": "https://cdn.example.net/external.png", "alt": "External image", "title": ""},
            ],
        }
        self.service.resolve_product_identity = Mock(return_value=identity)
        self.service.discover_official_pages = Mock(return_value=[])
        self.service.fetch_page = Mock(return_value=(page, source, None))

        report = self.service.research_product("Acme")

        self.assertEqual(
            {asset["asset_type"] for asset in report.official_visual_assets},
            {"official_logo_candidate", "official_product_screenshot_candidate"},
        )
        self.assertEqual(len(report.official_visual_assets), 2)
        self.assertTrue(any("invalid JSON-LD block" in warning for warning in report.warnings))
        self.assertTrue(
            all(asset["source_page_url"] == source.url for asset in report.official_visual_assets)
        )
        self.assertTrue(
            all(asset["checked_at"] == source.checked_at for asset in report.official_visual_assets)
        )

    def test_conflicting_official_prices_are_flagged(self):
        report = ProductResearchReport(
            query="Acme",
            status="research_partial",
            identity=ProductIdentity(
                "Acme", "Acme", "https://acme.com", "acme.com", "resolved", "high"
            ),
        )
        report.pricing_claims = [
            EvidenceClaim(
                "pricing", "The Pro plan costs $20 per month.", ["$20"],
                "Pro", "https://acme.com/pricing", "2026-12-04T10:00:00Z",
                "official_pricing", billing_cadence="monthly",
            ),
            EvidenceClaim(
                "pricing", "The Pro plan costs $25 per month.", ["$25"],
                "Pro", "https://acme.com/plans", "2026-12-04T10:00:00Z",
                "official_pricing", billing_cadence="monthly",
            ),
        ]
        self.service._flag_conflicts(report)
        self.assertTrue(
            all(claim.status == "conflicting_official_sources" for claim in report.pricing_claims)
        )
        self.assertIn("pricing_conflict", report.unverified_fields)
        self.assertTrue(report.warnings)

    def test_identity_requires_a_clear_domain_winner(self):
        results = [
            SearchResult(
                "Acme Official Website",
                "https://acme.com/",
                "Official Acme platform",
                "acme.com",
            ),
            SearchResult(
                "Acme Official Website",
                "https://acme.io/",
                "Official Acme platform",
                "acme.io",
            ),
        ]
        self.service.search_web = Mock(side_effect=[results, results])
        identity = self.service.resolve_product_identity("Acme")
        self.assertEqual(identity.status, "ambiguous")
        self.assertIsNone(identity.official_domain)

    def test_identity_accepts_an_explicit_user_supplied_official_url(self):
        service = ProductResearchService()
        service.search_web = Mock(side_effect=AssertionError("search should not override supplied domain"))
        identity = service.resolve_product_identity("Acme https://acme.com/pricing")
        self.assertEqual(identity.status, "resolved")
        self.assertEqual(identity.official_domain, "acme.com")
        self.assertEqual(identity.confidence, "user_supplied_official_domain")
        self.assertEqual(identity.canonical_name, "Acme")


    def test_identity_resolves_a_single_strong_candidate(self):
        result = SearchResult(
            "Acme Official Website",
            "https://acme.com/",
            "Official Acme software platform",
            "acme.com",
        )
        self.service.search_web = unittest.mock.Mock(side_effect=[[result], [result]])
        identity = self.service.resolve_product_identity("Acme")
        self.assertEqual(identity.status, "resolved")
        self.assertEqual(identity.official_domain, "acme.com")

    def test_ambiguous_identity_does_not_collect_guessed_pricing(self):
        identity = ProductIdentity(
            "Acme", "Acme", None, None, "ambiguous", "low",
            [{"domain": "acme.com"}, {"domain": "acme.io"}],
        )
        self.service.resolve_product_identity = unittest.mock.Mock(return_value=identity)
        report = self.service.research_product("Acme")
        self.assertEqual(report.status, "identity_unresolved")
        self.assertFalse(report.pricing_claims)
        self.assertIn("Do not attach pricing", report.warnings[0])


class TestBroadTopicResearch(unittest.TestCase):
    def test_topic_research_uses_multiple_sources_and_marks_product_prices_unverified(self):
        service = ProductResearchService()
        results = [
            SearchResult("Source One", "https://one.example.com/overview", "Context one", "one.example.com"),
            SearchResult("Source Two", "https://two.example.net/report", "Context two", "two.example.net"),
            SearchResult("Source Three", "https://three.example.org/guide", "Context three", "three.example.org"),
        ]
        service.search_web = Mock(side_effect=[results, []])

        def fake_fetch(url):
            domain = url.split("/")[2]
            page = {
                "title": f"{domain} overview",
                "text": "This technology supports teams and helps automate routine work across common business processes.",
                "headings": ["Overview"],
                "list_items": ["Supports common business workflows and reporting."],
            }
            source = ResearchSource(
                title=page["title"],
                url=url,
                domain=domain,
                source_type="secondary_research",
                checked_at="2026-12-04T12:00:00Z",
                http_status=200,
                content_sha256="a" * 64,
                excerpt=page["text"],
            )
            return page, source, None

        service.fetch_public_page = Mock(side_effect=fake_fetch)
        report = service.research_topic("AI tools for freelancers")

        self.assertEqual(report.identity.status, "topic")
        self.assertEqual(report.status, "topic_research_ready")
        self.assertEqual(len(report.topic_sources), 3)
        self.assertTrue(report.topic_claims)
        self.assertIn("product_pricing", report.unverified_fields)
        self.assertIn("TOPIC RESEARCH SOURCES", report.to_prompt_context())
        self.assertIn("Do not add prices", report.to_prompt_context())


class TestSafeResearchUrls(unittest.TestCase):
    def test_rejects_private_and_local_addresses(self):
        for url in (
            "http://127.0.0.1/admin",
            "http://192.168.1.10/",
            "http://169.254.169.254/latest/meta-data/",
            "http://localhost/",
            "http://[::1]/",
            "http://service.internal/",
            "http://service.local/",
        ):
            with self.subTest(url=url):
                self.assertFalse(_safe_public_url(url))

    def test_accepts_public_http_and_https(self):
        self.assertTrue(_safe_public_url("https://acme.com/pricing"))
        self.assertTrue(_safe_public_url("http://example.org/"))


if __name__ == "__main__":
    unittest.main()



class TestProductResearchNetworkBoundary(unittest.TestCase):
    def test_private_dns_resolution_is_rejected_before_transport(self):
        service = ProductResearchService()
        with patch("app.services.product_research._resolve_public_addresses", return_value=[]):
            with patch.object(service, "_get_pinned_response") as pinned:
                page, source, warning = service.fetch_page("https://acme.com/", "acme.com")
        self.assertIsNone(page)
        self.assertIsNone(source)
        self.assertIn("public addresses", warning)
        pinned.assert_not_called()

    @patch("app.services.product_research._resolve_public_addresses", return_value=["93.184.216.34"])
    def test_cross_domain_official_redirect_is_rejected_before_following(self, _resolve):
        redirect = _FakeResponse("", "https://acme.com/")
        redirect.status_code = 302
        redirect.headers["Location"] = "https://evil.example/collect"
        service = ProductResearchService()
        with patch.object(service, "_get_pinned_response", return_value=redirect) as pinned:
            page, source, warning = service.fetch_page(
                "https://acme.com/pricing", "acme.com"
            )
        self.assertIsNone(page)
        self.assertIsNone(source)
        self.assertIn("outside the resolved official domain", warning)
        pinned.assert_called_once()

    @patch("app.services.product_research._resolve_public_addresses", return_value=["93.184.216.34"])
    def test_redirect_to_private_ip_is_rejected_before_following(self, _resolve):
        redirect = _FakeResponse("", "https://review.example/")
        redirect.status_code = 302
        redirect.headers["Location"] = "http://127.0.0.1/admin"
        service = ProductResearchService()
        with patch.object(service, "_get_pinned_response", return_value=redirect) as pinned:
            page, source, warning = service.fetch_public_page("https://review.example/")
        self.assertIsNone(page)
        self.assertIsNone(source)
        self.assertIn("non-public or unsafe URL", warning)
        pinned.assert_called_once()

    @patch("app.services.product_research._resolve_public_addresses", return_value=["93.184.216.34"])
    def test_declared_oversized_response_is_rejected(self, _resolve):
        response = _FakeResponse(
            "<html><body>this body is larger than ten bytes</body></html>",
            "https://acme.com/",
        )
        service = ProductResearchService(max_bytes=10)
        with patch.object(service, "_get_pinned_response", return_value=response):
            page, source, warning = service.fetch_page("https://acme.com/", "acme.com")
        self.assertIsNone(page)
        self.assertIsNone(source)
        self.assertIn("size limit", warning)


class TestPinnedAddressTransport(unittest.TestCase):
    def test_https_pool_uses_validated_ip_but_original_tls_hostname(self):
        from app.services.product_research import _PinnedAddressAdapter

        adapter = _PinnedAddressAdapter(
            "vendor.example", "93.184.216.34", 443, "https"
        )
        pool = adapter.get_connection("https://vendor.example/pricing")
        self.assertEqual(pool.host, "93.184.216.34")
        self.assertEqual(pool.port, 443)
        self.assertEqual(pool.assert_hostname, "vendor.example")
        self.assertEqual(pool.conn_kw["server_hostname"], "vendor.example")

    def test_http_pool_uses_validated_ip(self):
        from app.services.product_research import _PinnedAddressAdapter

        adapter = _PinnedAddressAdapter(
            "vendor.example", "93.184.216.34", 80, "http"
        )
        pool = adapter.get_connection("http://vendor.example/pricing")
        self.assertEqual(pool.host, "93.184.216.34")
        self.assertEqual(pool.port, 80)

    def test_ipv6_host_header_is_bracketed(self):
        from app.services.product_research import _PinnedAddressAdapter
        from requests import Request

        adapter = _PinnedAddressAdapter(
            "2001:4860:4860::8888", "2001:4860:4860::8888", 443, "https"
        )
        prepared = requests.Session().prepare_request(
            Request("GET", "https://[2001:4860:4860::8888]/")
        )
        with patch.object(HTTPAdapter, "send", return_value=Mock()):
            adapter.send(
                prepared, stream=True, timeout=1, verify=True, cert=None, proxies=None
            )
        self.assertEqual(prepared.headers["Host"], "[2001:4860:4860::8888]")

    def test_pinned_adapter_sets_original_host_header(self):
        from app.services.product_research import _PinnedAddressAdapter
        from requests import Request

        adapter = _PinnedAddressAdapter(
            "vendor.example", "93.184.216.34", 443, "https"
        )
        prepared = requests.Session().prepare_request(
            Request("GET", "https://vendor.example/pricing")
        )
        sentinel = Mock()
        with patch.object(HTTPAdapter, "send", return_value=sentinel) as send:
            result = adapter.send(
                prepared, stream=True, timeout=1, verify=True, cert=None, proxies=None
            )
        self.assertIs(result, sentinel)
        self.assertEqual(prepared.headers["Host"], "vendor.example")
        send.assert_called_once()

    @patch("app.services.product_research._resolve_public_addresses", return_value=["93.184.216.34"])
    @patch("requests.Session.get", autospec=True)
    def test_default_and_injected_real_sessions_use_pinned_transport(
        self, get, _resolve
    ):
        from app.services.product_research import _PinnedAddressAdapter

        response = _FakeResponse(
            "<html><title>Acme</title><body>Acme product page.</body></html>",
            "https://acme.com/",
        )
        captured = []

        def fake_get(session, url, **kwargs):
            captured.append({
                "trust_env": session.trust_env,
                "adapter": session.get_adapter(url),
                "url": url,
            })
            return response

        get.side_effect = fake_get
        for supplied_session in (None, requests.Session()):
            service = ProductResearchService(session=supplied_session)
            page, source, warning = service.fetch_page("https://acme.com/", "acme.com")
            self.assertIsNone(warning)
            self.assertIsNotNone(page)
            self.assertIsNotNone(source)
            if supplied_session is not None:
                supplied_session.close()

        self.assertEqual(len(captured), 2)
        for request in captured:
            self.assertFalse(request["trust_env"])
            self.assertIsInstance(request["adapter"], _PinnedAddressAdapter)
            self.assertEqual(request["adapter"].address, "93.184.216.34")
            self.assertEqual(request["adapter"].hostname, "acme.com")
            self.assertEqual(request["url"], "https://acme.com/")

    @patch("app.services.product_research._resolve_public_addresses", return_value=["93.184.216.34", "1.1.1.1"])
    def test_default_service_retries_only_other_prevalidated_ips(self, _resolve):
        service = ProductResearchService()
        response = _FakeResponse(
            "<html><title>Acme</title><body>Acme product page.</body></html>",
            "https://acme.com/",
        )
        service._get_pinned_response = Mock(
            side_effect=[requests.ConnectionError("first IP unavailable"), response]
        )
        page, source, warning = service.fetch_page("https://acme.com/", "acme.com")
        self.assertIsNone(warning)
        self.assertIsNotNone(page)
        self.assertIsNotNone(source)
        self.assertEqual(service._get_pinned_response.call_count, 2)
        self.assertEqual(
            [call.args[2] for call in service._get_pinned_response.call_args_list],
            ["93.184.216.34", "1.1.1.1"],
        )

    def test_adapter_close_releases_its_pinned_connection_pools(self):
        from app.services.product_research import _PinnedAddressAdapter

        adapter = _PinnedAddressAdapter(
            "vendor.example", "93.184.216.34", 443, "https"
        )
        pool = adapter.get_connection("https://vendor.example/")
        with patch.object(pool, "close") as close:
            adapter.close()
        close.assert_called_once()
        self.assertEqual(adapter._pools, [])

    def test_pinned_adapter_rejects_proxy_and_origin_mismatch(self):
        from app.services.product_research import _PinnedAddressAdapter

        adapter = _PinnedAddressAdapter(
            "vendor.example", "93.184.216.34", 443, "https"
        )
        with self.assertRaises(requests.exceptions.ProxyError):
            adapter.get_connection("https://vendor.example/", proxies={"https": "http://proxy"})
        with self.assertRaises(requests.exceptions.InvalidURL):
            adapter.get_connection("https://attacker.example/")


class TestPublicDnsResolution(unittest.TestCase):
    def test_rejects_dns_results_containing_any_non_global_address(self):
        records = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.4", 443)),
        ]
        with patch("app.services.product_research.socket.getaddrinfo", return_value=records):
            from app.services.product_research import _resolve_public_host
            self.assertFalse(_resolve_public_host("mixed.example", 443))

    def test_resolver_returns_exact_addresses_for_transport_pinning(self):
        records = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("1.1.1.1", 443)),
        ]
        with patch("app.services.product_research.socket.getaddrinfo", return_value=records):
            from app.services.product_research import _resolve_public_addresses
            self.assertEqual(
                _resolve_public_addresses("public.example", 443),
                ["1.1.1.1", "8.8.8.8"],
            )

    def test_accepts_dns_results_only_when_all_addresses_are_global(self):
        records = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("1.1.1.1", 443)),
        ]
        with patch("app.services.product_research.socket.getaddrinfo", return_value=records):
            from app.services.product_research import _resolve_public_host
            self.assertTrue(_resolve_public_host("public.example", 443))



    @patch("app.services.product_research._resolve_public_addresses", return_value=["93.184.216.34"])
    def test_streamed_body_without_content_length_is_still_bounded(self, _resolve):
        response = _FakeResponse(
            "<html><body>this body is larger than ten bytes</body></html>",
            "https://acme.com/",
        )
        response.headers["Content-Length"] = ""
        service = ProductResearchService(max_bytes=10)
        with patch.object(service, "_get_pinned_response", return_value=response):
            page, source, warning = service.fetch_page("https://acme.com/", "acme.com")
        self.assertIsNone(page)
        self.assertIsNone(source)
        self.assertIn("size limit", warning)
