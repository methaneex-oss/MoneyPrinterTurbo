# Solo Stack Builder Checkpoint — Publishing Free-Plan and Quota Gate

**Date:** 2026-12-06  
**Repository:** `methaneex-oss/MoneyPrinterTurbo`  
**PR:** #19 (open, draft, unmerged)  
**Branch:** `feat/solo-stack-verified-production-v1-20261204`  
**Exact implementation HEAD:** `b81126ef1a97d34897b657feb08b4955b3c6ac72`

## Finding and correction

The Solo Stack publishing path previously restricted platform names but did not verify the connected Upload-Post subscription or monthly upload balance before issuing the upload POST. That left a gap in the approved free-only operating constraint.

Added a read-only preflight to `UploadPostService` using Upload-Post's documented `GET /api/uploadposts/me` endpoint:
- Requires a successful account response and an explicit `Free` plan.
- Requires complete, well-typed monthly usage metadata (`used`, `limit`, `remaining`); missing, malformed or unlimited quota data fails closed.
- Counts one monthly credit per selected platform and blocks when remaining credits are insufficient.
- Rejects redirects and does not send the upload POST when verification fails.
- Performs the account/quota check only in Solo Stack mode; ordinary MoneyPrinterTurbo publishing retains its previous behavior.

The background publishing snapshot now carries `solo_stack_mode`. The worker uses that captured mode instead of a later mutable WebUI setting, preventing a queued Solo Stack job from silently losing its free-only guard if the global setting changes before execution.

## Regression coverage authored

- Verified Free plan with sufficient credits allows the upload request.
- Paid plan, insufficient credits for multiple platforms, missing quota metadata, malformed quota values, and account-lookup failure all block the upload POST.
- A queued Solo Stack snapshot still enforces the Free-plan gate after the global setting is toggled off.
- Existing ordinary publishing tests remain in place.
- `test/services/test_upload_post.py`: 28 authored test methods.
- `test/services/test_task.py`: 96 authored test methods.
- `test/services/test_product_research.py`: 60 authored test methods.

## External contract used

Upload-Post documents `GET /api/uploadposts/me` as the current-account and plan verification endpoint. Its current rate-limit guidance describes `api_usage.used`, `limit`, `remaining` and reset date, and states that each platform in a multi-platform upload consumes one monthly credit. The read-only account lookup does not consume an upload credit.

References:
- https://docs.upload-post.com/api/reference/
- https://docs.upload-post.com/guides/rate-limits/

## Narrow isolated execution evidence

A separate local harness executed 28 Upload-Post service test cases against a copy of the exact `app/services/upload_post.py` source fetched at HEAD `b534bd40f7de3fec5b92bebfd936b4f6759e617d`.

- Command: `pytest -q test_upload_post.py`
- Result: **28 passed** in 0.23 seconds.
- The harness stubbed the application's config object, request-trace wrapper and Solo Stack platform allowlist; all provider HTTP calls were mocked.
- The test cases exercise normal publishing, background status handling, paid-plan rejection, Free-plan quota sufficiency, per-platform credit counting, missing/malformed quota, lookup timeout, and queued mode snapshot behavior.
- This is an isolated harness, not execution of the checked-in repository test module, not a full application environment, and not a live Upload-Post account check. It does not replace the required exact-commit CI run.

## Verification boundary

- The exact source and regression tests were fetched and inspected at HEAD `b81126ef1a97d34897b657feb08b4955b3c6ac72`.
- Test methods are authored, not executed.
- No live Upload-Post API call was made; no credentials were accessed or disclosed.
- No pytest, Ruff, compileall, Docker E2E, live UI, production render, publishing or MP4 review has been executed.
- The free-plan gate is implemented but not runtime-verified against the connected account.
- PR #19 remains draft/unmerged. No merge, rebase, retarget, reset, deployment or paid provider use was performed.

## Next verification

Execute the Upload-Post unit tests and task/research suites at this exact SHA, then the full test/lint/compile matrix. In a user-controlled runtime, verify the real account's plan and remaining credits before any actual publish attempt. Keep publishing disabled until that account check succeeds and the user explicitly initiates publication.
