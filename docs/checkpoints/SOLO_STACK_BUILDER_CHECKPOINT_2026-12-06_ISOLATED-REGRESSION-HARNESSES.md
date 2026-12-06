# Solo Stack Builder Checkpoint — Isolated Regression Harnesses

**Date:** 2026-12-06  
**Repository:** `methaneex-oss/MoneyPrinterTurbo`  
**PR:** #19 (open, draft, unmerged)  
**Branch:** `feat/solo-stack-verified-production-v1-20261204`  
**Source HEAD under test:** `fd1842d0245425c923d80376d92906b5c76a3454`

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

### Additional isolated visual-pipeline harnesses

Three more focused harnesses were run using locally assembled copies of the current implementation logic and corresponding checked-in test cases:

- Presenter renderer/overlay: **15 passed**. Pillow rendering, deterministic frames, expressions/actions/wardrobes, alpha compositing, fade behavior and placement heuristics. MoviePy was available locally.
- Technical video QA: **14 passed**. SRT parsing, scene coverage, audio/subtitle alignment logic, stream/duration/resolution checks and fail-closed QA branches. FFmpeg/ffprobe and ASR were mocked.
- Scene visual verifier: **21 passed**. Verdict parsing, strict score validation, local/OpenRouter route policy, zero-price/no-fallback request options, image encoding and segment-bound validation. OpenAI and provider calls were mocked; a minimal route-policy stub was used.

Total isolated harness results: **138 passed** across eleven bounded code paths (28 Upload-Post + 7 evidence ledger + 15 presenter + 14 technical QA + 23 visual verifier + 8 free-only policy + 4 local-scene task flow + 14 social metadata + 7 visual-rights attestation + 15 SSRF/network boundary + 3 research parsers). The latter three harnesses used locally assembled/condensed module copies and minimal stubs; they are smoke evidence, not execution of the checked-in project test files or full app integration.

- Free-only policy: **8 passed** in an isolated harness covering OpenRouter free-route enforcement, local/private Ollama routing, provider/source allowlists, Edge TTS, BGM and publishing-platform restrictions. The ninth checked-in policy test, which imports the full application schema/model defaults, was not run in this minimal harness.

- Local-only scene QA: **4 passed** in a focused harness using the extracted `generate_final_videos()` control flow with stubbed render backend, state, config and vision verifier. Covered local Hook verification, missing timeline fail-closed, rejected scene fail-closed, and ordinary local mode without Solo Stack. This is not execution of the checked-in task module/test suite or a real render.

- Social publishing metadata: **14 passed** in a focused harness covering platform/language prompt rules, factual-claim guardrails, hashtag normalization across Unicode/CJK, JSON recovery, pause-tag removal, LLM response handling and fallback metadata. The harness used a condensed copy of the current social-metadata functions and mocked the LLM response; request-model and FastAPI endpoint tests were not included.

### Visual-verifier configuration fallback defect

A second visual-verifier defect was found during failure-path review. The image-decode and empty-video-segment fallback paths read `SOLO_STACK_VISION_MODEL` directly from the environment, even though the verifier also supports a model configured through the application settings (for example OpenRouter). With config-based routing and no model environment variable, those failure paths raised `KeyError` instead of returning a fail-closed `VisualMatch`.

Fixed both paths to use the already resolved `_vision_settings()["model"]`, and added two checked-in regressions for config-only OpenRouter settings. The isolated visual-verifier harness now reports **23 passed** (including the two new cases and 16 parameterized subcases); no live vision API calls were made.

- Official visual-rights attestation: **7 passed** against the extracted current `record_official_visual_review()` implementation. Covered explicit authenticity/approval, rights basis/reference, exact script-scene match, file hash integrity, path traversal rejection, malformed report rejection, and the invariant that user attestation never enables automatic timeline insertion.
- Product-research SSRF/network boundary: **15 passed** across URL allowlisting, mixed public/private DNS rejection, DNS pinning, original TLS/Host preservation, IPv6 Host formatting, proxy/origin rejection, redirect validation and response-size limits. DNS and transport were mocked; no live external request was made. Four service-boundary cases used an extracted minimal fetch implementation; successful HTML parsing was outside this harness.

- Product-research HTML/search parsing: **3 passed** against extracted parser implementations. Covered DuckDuckGo redirect decoding, visible-text extraction while excluding scripts, image/link extraction, JSON-LD parsing/error counting, and publication/modification date metadata. No live search or page request was made.

### Test defect found and corrected

Static inspection of the checked-in `test/services/test_visual_verifier.py` found an undefined `verifier` alias in the OpenRouter request test, a mismatched verdict JSON schema, a missing explicit verifier opt-in and an invalid positional argument for a keyword-only parameter. Corrected the test to use `visual_verifier`, the actual `matches_scene/match_score` response schema, explicit opt-in, and `min_score=0.65`. The corrected checked-in test file was re-fetched at exact HEAD `fd1842d0245425c923d80376d92906b5c76a3454`; the alias defect is absent. The 21-case harness passed after the correction, but the checked-in test module has not been executed in the full repository environment.

### Real MP4 renderer/technical-QA smoke

A short local MP4 was rendered using the copied presenter overlay implementation, then muxed with a generated test tone using FFmpeg. The resulting **1080×1920, 3-second H.264/AAC MP4** was inspected by the local technical-QA implementation.

- FFmpeg encode and audio mux completed.
- Full decode passed.
- Video/audio streams, codecs, resolution, duration and audio levels were detected.
- Technical QA result: `passed=True`, no errors.

This is a real encoded MP4 and a useful renderer/QA smoke, but its background was a synthetic solid-color test frame and its audio was a generated tone. It is **not** a topic-to-video production render, genuine product footage, natural narration, scene relevance review, or acceptance evidence for the full Solo Stack pipeline.

### Consolidated rerun

All eight isolated harnesses were rerun sequentially after the visual-verifier failure-path fix:

| Harness | Result |
|---|---:|
| Upload-Post | 28 passed |
| Evidence-review ledger | 7 passed |
| Presenter renderer | 15 passed |
| Technical video QA | 14 passed |
| Visual verifier | 23 passed, 16 subtests |
| Free-only policy | 8 passed, 13 subtests |
| Local-scene task flow | 4 passed |
| Social metadata | 14 passed |
| **Total** | **113 passed** |

One Pillow deprecation warning was emitted by a presenter test using `Image.getdata()`; no harness failed. These remain isolated copied/condensed implementations and focused test cases, not full repository test runs.

### Integrated local-render scenario smoke

A second integration harness exercised the extracted local-render task flow with actual MoviePy/FFmpeg encoding and the real technical-QA implementation. Each scenario generated a **540×960 (9:16), 3-second H.264/AAC MP4** from a synthetic local clip, added the presenter overlay and a generated test tone, then ran ffprobe/full-decode/audio-level/duration/resolution QA. The final scene verifier itself was mocked.

| Scenario | Result |
|---|---|
| Solo Stack local scene with timeline and accepted verifier | PASS |
| Required timeline manifest missing | BLOCKED_AS_EXPECTED |
| Visual verifier rejects final segment | BLOCKED_AS_EXPECTED |
| Ordinary local render with Solo Stack disabled | PASS |

The failure cases persisted a failed QA record and stopped the task; ordinary local mode remained unaffected. This exercises the extracted task control flow with a stubbed render backend and app state, not the full checked-in task module. The footage and audio are synthetic; the visual verifier is mocked. It is not genuine topic-to-video production acceptance.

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
