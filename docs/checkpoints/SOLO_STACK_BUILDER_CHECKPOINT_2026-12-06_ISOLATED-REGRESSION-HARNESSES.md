# Solo Stack Builder Checkpoint — Isolated Regression Harnesses

**Date:** 2026-12-06  
**Repository:** `methaneex-oss/MoneyPrinterTurbo`  
**PR:** #19 (open, draft, unmerged)  
**Branch:** `feat/solo-stack-verified-production-v1-20261204`  
**Source HEAD under test:** `aca685e6ec0ddaf755c0300356d7b03d74f0033c`

## Executed isolated harnesses

Two narrow local harnesses were executed in the available Python environment. Both used source code fetched from the exact branch HEAD above. The harnesses use minimal stubs for dependencies that normally come from the full application; they do not constitute a full repository checkout or project CI.

### Upload-Post publishing policy

- Current `app/services/upload_post.py` module source copied into a temporary harness.
- Minimal app-config, request-trace forwarding and Solo Stack allowlist stubs.
- All outbound provider HTTP calls mocked; no credentials or live Upload-Post account used.
- Command: `pytest -q test_upload_post.py`
- Result: **28 passed** in 0.23 seconds.
- Covered normal request outcomes, background status handling, Free/paid plan decisions, per-platform credit counting, missing/malformed quota, lookup timeout, and queued Solo Stack mode snapshot.

### Script evidence-review ledger

- Exact `record_script_evidence_review()` function copied from `app/services/product_research.py`.
- The seven corresponding evidence-review regression cases were run against that function with the real installed `filelock` package.
- Command: `pytest -q test_evidence_review.py`
- Result: **7 passed** in 0.45 seconds.
- Covered persistence/fingerprints, update-in-place, invalid inputs, stale displayed-trace rejection with byte-preservation, changed-trace reassessment, 12-thread concurrent updates, and corrupt-ledger preservation.

## What these results do and do not establish

These results provide executed evidence for two isolated code paths. They do **not** establish:
- that the checked-in repository test modules execute successfully in the full project environment;
- that all app imports, Streamlit state, task orchestration or background-worker integration are correct;
- that the local-only scene QA integration tests pass;
- that full pytest, Ruff, compileall, notebook validation or Docker E2E pass;
- that the Upload-Post API returns the expected quota schema for the user's connected account;
- that an independent runtime is provisioned or a real video has been rendered and inspected.

No paid services, live publishing, deployment, merge, rebase, retarget or reset was performed. PR #19 remains draft/unmerged.

## Next verification

Run the checked-in repository suites at the exact candidate SHA in a full repository environment. Prioritize task/local-scene integration, Upload-Post and product-research modules, then the full test/lint/compile matrix, Docker E2E, and an actual local-recording production render with final-scene QA. Independent review and blind fresh testing must use the exact candidate SHA.
