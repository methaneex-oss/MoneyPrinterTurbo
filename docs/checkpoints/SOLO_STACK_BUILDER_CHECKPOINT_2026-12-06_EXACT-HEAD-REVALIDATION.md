# Solo Stack Builder Checkpoint — Exact-Head Revalidation

**Date:** 2026-12-06  
**Repository:** `methaneex-oss/MoneyPrinterTurbo`  
**PR:** #19 (open, draft, unmerged)  
**Branch:** `feat/solo-stack-verified-production-v1-20261204`  
**Source HEAD reviewed before this checkpoint:** `2fbd56f530f0215863260f03cc22eb86c33544a6`  
**Base:** `feat/solo-stack-visual-intelligence`

## Scope and preservation

This is a verification checkpoint only. It preserves PRs #14–#18, all existing branches, the Colab initializer, Drive persistence, the existing MoneyPrinterTurbo WebUI, and the independent production-runtime design. It does not merge, rebase, retarget, reset, deploy, publish, or change provider/runtime settings.

## Current exact-head facts

- PR #19 is open, draft and unmerged.
- The reviewed source HEAD is `2fbd56f530f0215863260f03cc22eb86c33544a6`. Its latest commit adds a regression test proving a user-supplied scene label overrides an earlier automatic upload-order assignment.
- The current PR head has **zero GitHub Actions workflow runs** for both `pull_request` and `push`, and **zero commit status checks**. This is not a pass.
- The checked-in CI workflow is active and includes Python 3.11/3.13 tests, Ruff, compileall, coverage, and native FFmpeg tests. A workflow run is still required at the exact current head.
- The Docker video E2E workflow is present on the Builder branch, but it has not been executed at the current PR head.
- The previous exact-head reviewer/tester requests target older commits. They do not constitute a review of the current head. No submitted GitHub review is recorded.

## Implementation inspected at the reviewed HEAD

The current branch contains the following implementation areas, verified by reading the actual source files rather than relying only on checkpoint claims:

- `app/services/product_research.py`: bounded public-page research, URL validation, pinned-address transport, redirect checks, source metadata, JSON-LD extraction, script evidence trace, and explicit visual-rights review ledger.
- `app/services/material.py`: material provenance records and scene assignment metadata.
- `app/services/task.py`: script-matched scene grouping, approved-visual attachment, final timeline inspection, optional final-scene visual verification, technical QA aggregation, and fail-closed behavior when the required scene QA does not pass.
- `app/services/video.py`: writes a post-composition `.timeline.json` with clip boundaries, source basenames and scene labels; presenter selection is based on distinct labelled scene groups.
- `app/services/visual_verifier.py`: explicit opt-in and free/local route validation, strict JSON verdict parsing, final-segment frame sampling, and rejection on invalid/uncertain output.
- `app/services/upload_post.py`: Solo Stack-only Free-plan and monthly-credit preflight before upload POST; queued mode snapshot; ordinary mode retains its non-Solo-Stack publishing path.
- `app/services/solo_stack_policy.py`: free-only provider, TTS, video-source, music and publishing restrictions.

The latest commit's new test asserts that a user-supplied filename/scene assignment wins over an older `ordered_upload_distribution` record. The test is authored but has not been executed in the full repository environment.

## Executed evidence — limited, not full-project verification

The prior isolated-harness checkpoint records:
- 138 passing cases across eleven isolated/copy-based harness paths, with stubs/mocks for app dependencies and external providers.
- A consolidated rerun of eight harness paths reported 113 passing cases; this is a narrower rerun, not an additional 113 on top of the 138.
- Four synthetic local-render scenarios generated short 9:16 MP4s and exercised accepted local scene, missing timeline, rejected scene, and ordinary-mode behavior. The render backend/task flow was partly extracted/stubbed and the vision verifier was mocked.
- A separate synthetic presenter MP4 passed FFmpeg decode and technical QA.

These results are useful narrow smoke evidence only. They are **not** execution of the checked-in repository test modules, full CI, a live WebUI session, a production topic-to-video render, authentic product media, natural narration, editorial review, or platform publishing.

## Current verification classification

| Area | Status |
|---|---|
| Product-research, rights-ledger, SSRF and parser implementation | Implemented; isolated harness evidence only |
| Local scene mapping and final-scene QA | Implemented; checked-in tests authored, not run |
| Upload-Post Free-plan/quota gate | Implemented; isolated harness only; no live account check |
| Visual verifier and free-only route policy | Implemented; isolated harness only |
| Presenter and technical video QA | Implemented; synthetic MP4 evidence only |
| Ordinary MoneyPrinterTurbo compatibility | Source-level checks and isolated ordinary-mode scenario; full regression suite not run |
| Full checked-in pytest suite | Not run |
| Ruff / compileall at this exact head | Not run |
| Python 3.11 / 3.13 CI | No exact-head run |
| Docker build / Compose / WebUI E2E | Not run at this exact head |
| Genuine topic-to-video render and frame/audio/editorial inspection | Not run |
| Independent Reviewer on this exact head | Pending |
| Blind Fresh Tester on this exact head | Pending |
| Project Director acceptance | Not requested or claimed |

## Required next verification

1. Run the checked-in CI workflow at the exact new PR head: dependency lock install, compileall, Ruff, full pytest/coverage on Python 3.11 and 3.13, Windows smoke, and native FFmpeg tests.
2. Run the Docker video E2E workflow: notebook contract, Compose validation, image build, focused Solo Stack suites, narrated/subtitled 9:16 render, Streamlit health check, and artifact capture.
3. Obtain an Independent Reviewer and Blind Fresh Tester report against the exact new head. They must inspect and execute the checked-in repository tests independently; isolated Builder harnesses are not substitutes.
4. In the user-controlled production environment, provision the independent runtime and persistent data access, then render a real AI-tool/software topic using authentic media and natural narration. Inspect the actual MP4, subtitles, timeline, presenter placement, scene relevance, provenance, crop, pacing and audio before any publish decision.

**No 75%+ assurance is claimed at this checkpoint.** Code-level progress is substantial, but exact-head CI, full application execution, independent review and real production-video QA remain open gates.


## Builder self-review finding and correction — final scene coverage

A further source-level self-review found a concrete gap in the final-scene QA gate:

- `video_qa.inspect_scene_coverage()` previously passed whenever every expected script scene appeared at least once.
- It did not reject extra timeline segments with an empty/missing scene label.
- `task.generate_final_videos()` verified only labelled segments. Therefore an unrelated/unmapped clip could be present in the final timeline while all expected scenes were represented elsewhere, and the scene QA gate could incorrectly remain `checked`.

Corrected on this branch:

1. `app/services/video_qa.py` now records indices of every malformed or unlabelled timeline segment and makes `coverage_passed` false if any exist.
2. `app/services/task.py` now fails the required final-scene QA status when any unlabelled segment exists and includes the offending timeline indices in the QA error.
3. `test/services/test_video_qa.py` adds direct coverage for an unlabelled segment between two valid scene labels.
4. `test/services/test_task.py` adds an integration-level regression proving that a final timeline containing Hook + an unmapped clip + Pricing fails even when the labelled Hook and Pricing clips both pass the visual verifier.

**Current code/test HEAD before this checkpoint refresh:** `0547c47027265114e551f16c6cc85478a0c2a240`.

**Verification boundary:** the changed source and tests were re-fetched from the branch and confirmed present. The checked-in test files now contain 98 task tests and 15 video-QA tests. These new tests have **not** been executed. No full pytest, Ruff, compileall, Docker E2E, Actions run, live WebUI, production render, independent review or blind test is claimed.

This correction closes the specific unlabelled-segment bypass by source inspection and regression-test authoring. It does not establish overall PR clearance. The current-head Actions runs and status checks remain empty; exact-head independent review and blind testing remain pending.


## Historical PR #15 CI failure root-cause recheck

The earlier PR #15 CI failure was also re-examined from the actual GitHub job logs and current branch test source:

- The failing test was `test/services/test_combine_clip_isolation.py::test_concurrent_combinations_own_intermediate_clips`, not a test in `test_video.py`.
- Both Python 3.11 and 3.13 runs reported 3,755 passed, 127 skipped, and this one failure. The failing assertion expected a decoded colour channel to exceed 200; the observed value was approximately 104.64.
- The current PR #19 branch retains the regression test but now checks that the intended source colour channel is clearly dominant over the competing channels. Its comment explains the FFmpeg limited-range BT.709 conversion, which makes the absolute >200 threshold non-portable.
- The implementation also uses unique temporary clip files and per-render FFmpeg concat manifests, preserving isolation between concurrent combinations.

This is a source-level explanation and correction review, **not** a rerun of that test. The exact current PR #19 head still has zero Actions runs/status checks, so the corrected test and the broader suite remain unexecuted at the current head.


## Builder self-review finding and correction — third-party B-roll licensing

A source review found that Wikimedia Commons and Internet Archive candidates were considered automatically reusable whenever they exposed any non-empty licence name and URL, provided the text did not match the small NC/ND/SA restriction detector. That was too permissive: an unknown licence could be treated as eligible, and a CC BY asset could be eligible even when no creator/attribution text was available.

Corrected on this branch:

- `_license_rights_status()` now recognizes only explicitly supported CC0/public-domain and CC BY metadata patterns. Unknown licence labels remain `rights_review_required`; known NC/ND/SA restrictions remain blocked for review.
- New `_license_auto_use_eligible()` requires the recognized licence status and the applicable attribution condition. CC BY requires non-empty attribution text; CC0/public-domain does not.
- Both Wikimedia Commons and Internet Archive records use this shared gate.
- Added a regression test for unknown licence metadata, missing CC BY attribution, valid CC BY attribution, CC0 and restrictive licences.

A separate isolated logic check exercised those six cases and returned the expected results. The checked-in test module now contains 11 test methods, but has **not** been run in the repository environment.

This is a conservative metadata eligibility gate, not a legal opinion or proof that an asset's uploader owned the rights. The source/creator/licence URL/attribution records remain visible provenance; third-party legal review is not claimed complete.


## Builder self-review finding and correction — exact script scene order

A further final-render QA review found that set-based scene coverage still allowed a timeline containing all expected scenes in the wrong order. Presence alone does not prove the narration sequence is respected.

Corrected on this branch:

- `inspect_scene_coverage()` now collapses consecutive same-scene clips into a scene sequence and compares that sequence to the script's expected scene order.
- Final scene QA fails for missing scenes, off-script scene labels, unlabelled segments, or a scene sequence that is out of order.
- The QA report records `present_scene_order` and `scene_order_matches`; task errors include the observed order.
- Added a direct unit regression and a task-level final-render regression for Hook → CTA → Pricing when the script expects Hook → Pricing → CTA.

The current checked-in files were re-fetched and confirmed at the branch tip before this checkpoint refresh:
- `test/services/test_video_qa.py`: 17 test methods.
- `test/services/test_task.py`: 100 test methods.
- `test/services/test_web_media_discovery.py`: 11 test methods.

An isolated copy of the scene-coverage logic was exercised against five cases (correct order, out-of-order, unexpected scene, unlabelled segment and missing scene); all five returned expected results. This is a logic harness, not execution of the repository's checked-in test modules. No full pytest, Ruff, compileall, exact-head Actions, Docker E2E, production render, Independent Reviewer or Blind Fresh Tester result is claimed.

**Code/test HEAD before this checkpoint refresh:** `783bb53534a5c8de30c5cc9b8f2d047816982819`.


---

## Follow-up — final timeline rejects off-script scene labels

**Source HEAD before this checkpoint update:** `cff8289f0467434c9b0a1318a62f5e76aca1aab6`

A further source-level review found a final-scene QA gap: coverage rejected missing expected scenes and unlabelled segments, but it did not reject a labelled segment whose scene label was not part of the generated script's expected visual scenes. Such a clip could be assessed against its own unrelated label and leave the expected-scene coverage appearing complete.

Corrected the coverage contract:
- `inspect_scene_coverage()` now returns `unexpected_scenes` and fails coverage if any labelled timeline scene is outside the expected script scene set.
- `generate_final_videos()` marks the final scene gate failed and reports unexpected labels explicitly.
- Added checked-in regressions for both the coverage helper and task-level fail-closed behavior.
- The task regression also confirms that the visual verifier may inspect all labelled segments, but the final render is still rejected when one label is outside the script.

Changed files:
- `app/services/video_qa.py`
- `app/services/task.py`
- `test/services/test_video_qa.py`
- `test/services/test_task.py`

The checked-in test modules now contain 16 video-QA tests and 99 task tests. These are authored, not executed in the full repository environment. A separate isolated Python logic harness ran five cases (complete coverage, missing scene, unexpected scene, unlabelled segment and duplicate labels): **5/5 passed**. This harness validates the coverage function logic only; it is not execution of the checked-in repository tests or task pipeline.

## Updated exact-head evidence boundary

- PR #19 remains open, draft and unmerged.
- The follow-up code commits are on the existing Builder branch; no reset, rebase, merge, retarget or deployment was performed.
- Exact-head GitHub Actions push and pull-request runs remain zero; exact-head commit checks remain zero. This is **not** a pass.
- Updated Independent Reviewer and Blind Fresh Tester requests were posted for source HEAD `cff8289f0467434c9b0a1318a62f5e76aca1aab6` (comments `7460709436` and `7460710583`). Those requests must be refreshed after this checkpoint commit.
- No full pytest, Ruff, compileall, notebook execution, Docker build/E2E, live WebUI run, production host deployment, genuine topic-to-video render, or actual MP4 editorial inspection is claimed.
- The independent runtime documentation explicitly leaves host provisioning and Drive synchronization as user-controlled decisions. No production host is currently evidenced as provisioned.
- The product requirements still include unresolved acceptance work beyond this scene-coverage correction, including a genuine production render and exact-head independent verification.

**Assurance:** no 75%+ implementation-and-test assurance is claimed. The code correction is implemented and its isolated helper logic was exercised; repository-level and production evidence remain blocked.


---

## Follow-up — YouTube synthetic-content disclosure is now explicit

**Source HEAD before this checkpoint update:** `8562a9899062290bfb5fb0caa6400eb4a060901f`

A publishing-path review found that the Upload-Post adapter always sent `containsSyntheticMedia=true`, even when the caller explicitly supplied `false`. The UI did not expose this choice. That was not an accurate representation of the actual content and could over-disclose ordinary stylized animation, AI-assisted scripting or captioning.

Corrected the path:
- Added an explicit YouTube AI-content disclosure selector in the existing publishing settings.
- The selector defaults to `false`, preserves an invalid saved value as unset, and explains that it should be enabled for realistic, meaningfully AI-generated or AI-altered content that could be mistaken for real footage.
- Captures the selected boolean when the background publishing job is scheduled.
- `_run_cross_post()` passes that captured value through to Upload-Post.
- The adapter now sends the selected `true` or `false` value and rejects non-boolean/null values before the upload POST.
- Added regressions for explicit true, explicit false, invalid values, queue-time snapshotting and task-to-provider propagation. The default task test now expects false.

Files changed:
- `webui/Main.py`
- `app/services/task.py`
- `app/services/upload_post.py`
- `test/services/test_task.py`
- `test/services/test_upload_post.py`

Current checked-in test counts: `test_task.py` has 102 test methods; `test_upload_post.py` has 30. These tests are authored, not executed in the full repository environment. A separate isolated boolean-contract harness exercised explicit false, explicit true, null rejection and omitted-field behavior: **4/4 passed**. This does not replace the checked-in tests or provider integration.

Policy reference used for the disclosure condition: YouTube Help, [Disclosing use of GenAI content](https://support.google.com/youtube/answer/14328491?hl=en). YouTube's current guidance requires disclosure for realistic AI-generated/meaningfully altered content (and AI-generated music that is the main focus); clearly unrealistic animation and production assistance such as scripts/captions do not, by themselves, require disclosure. The setting remains an explicit creator decision; the code does not infer disclosure from the mere presence of AI assistance.

## Updated verification boundary

- PR #19 remains open, draft and unmerged.
- Exact-head repository test, lint, compile, Docker E2E and commit-check evidence are still absent. No 75%+ assurance is claimed.
- The independent runtime host is still not evidenced as provisioned.
- Thumbnail generation/selection and per-recording trim-point controls are not established by the current source review; they remain requirements-level gaps to verify and implement before acceptance.
- Presenter identity code exists, but the user has approved the concept of an original recurring presenter rather than the final generated Stack artwork itself. Final visual acceptance remains pending.


## Additional Builder corrections — licensing cache and YouTube disclosure

### Third-party licence cache invalidation

- The 24-hour `authorized_web` material-search cache previously returned old `MaterialInfo` objects directly, bypassing the tightened licence eligibility check on a cache hit.
- Changed the cache namespace to `authorized_web_rights_v2`, invalidating entries written under the older permissive policy while leaving Pexels/Pixabay cache keys unchanged.
- Added a regression test asserting both cache reads and writes use the new policy namespace.

### YouTube synthetic/altered-content disclosure

- Added a persistent WebUI setting with explicit Yes/No values and guidance limited to realistic AI-generated/altered content that could be mistaken for real footage.
- The chosen boolean is captured when the cross-post job is scheduled and passed through the worker to Upload-Post; it is not inferred from AI assistance or a cartoon presenter.
- Direct Upload-Post calls now use the configured value when no per-job override is supplied. Every YouTube upload sends an explicit lowercase boolean; invalid/null settings fail closed before the upload POST.
- Added tests for queued propagation, explicit true/false, configured default true, absent-config default false and invalid configured values.

### Current authored regression inventory

At the branch tip before this checkpoint refresh:
- `test/services/test_task.py`: 102 test methods.
- `test/services/test_video_qa.py`: 17 test methods.
- `test/services/test_web_media_discovery.py`: 11 test methods.
- `test/services/test_material.py`: 89 test methods.
- `test/services/test_upload_post.py`: 32 test methods.

These are test-method counts, **not passing test counts**. The repository test modules have not been executed in this environment.

### Current verification blocker

The current PR head has no associated Actions runs and no commit status checks. The GitHub integration available in this session can inspect existing runs and rerun existing jobs, but exposes no action to start a new `workflow_dispatch` run. No exact-head full pytest, Ruff, compileall, Docker E2E or production render can be claimed. An authenticated repository-side workflow trigger is still required.


### Follow-up — direct YouTube uploads now always send the configured disclosure

**Source HEAD before this correction:** `3f9e4b46f8c14f12e38c0b5cbfc8e2559d9253ab`

A re-review caught a mismatch between the preceding checkpoint statement and the actual Upload-Post request construction. The configured disclosure boolean was validated for direct calls, but it was appended to the multipart request only inside `if youtube_extra and has_youtube`. A direct YouTube upload with `youtube_extra=None` therefore omitted the field despite the checkpoint claiming every YouTube upload sent it.

Corrected `app/services/upload_post.py`: YouTube title/description/tags remain conditional on `youtube_extra`, but `containsSyntheticMedia` is now appended for every YouTube upload using the validated per-job override or configured value. The existing checked-in regression `test_missing_configured_synthetic_disclosure_defaults_to_false` explicitly calls `upload_video()` without `youtube_extra` and asserts the request contains `false`; it should now exercise the corrected path. This checked-in test has not been run in the full repository environment.

This correction is a Builder self-review fix. It does not change the current verification boundary: no exact-head CI, full repository tests, Docker E2E or production render has been executed.


## Further Builder self-review correction — require an explicit YouTube disclosure choice

A deeper review found that the earlier implementation defaulted a missing `upload_post_youtube_contains_synthetic_media` setting to `false`. That silently converted an unanswered disclosure question into a negative declaration. This is not acceptable for a workflow that may generate realistic AI presenters or altered footage.

Corrected on this branch:

- Upload-Post service lookup now returns `None` when the setting is absent.
- The WebUI selectbox starts unselected when no valid saved boolean exists; it does not silently preselect “No”.
- Task scheduling and worker signatures use `bool | None`; YouTube scheduling rejects a missing/non-boolean choice before acquiring queue capacity or invoking the provider.
- Direct YouTube upload also rejects missing/non-boolean declarations before any network request.
- The configuration example documents the required explicit choice and leaves the setting commented out.
- Added regression coverage for direct-upload unset rejection and queued-publish unset rejection; explicit true/false paths remain tested.
- Error copy now tells the operator to choose Yes or No before publishing.

The synthetic-content question remains distinct from whether AI was used at all: the UI guidance limits disclosure to realistic generated/altered content that could be mistaken for real footage. The software does not infer a user's answer.

## Docker E2E branch trigger

Added `feat/solo-stack-verified-production-v1-20261204` to the Docker production E2E workflow's push branch filter. The workflow already supports manual dispatch and pull-request path filters; the new branch now has the same push-trigger eligibility as the visual-intelligence branch.

The E2E script currently validates the production CLI, Edge TTS, subtitles, ASR alignment, MP4 streams/resolution, strict render QA report and Streamlit health using synthetic test footage. It is not a real editorial episode, authentic stock-media test or production acceptance.

## Current authored regression inventory

At code/test HEAD `8bc0bd7226f2b9acd7812f872446b4c70b84cc80`:
- `test/services/test_task.py`: 109 test methods.
- `test/services/test_video_qa.py`: 17 test methods.
- `test/services/test_web_media_discovery.py`: 11 test methods.
- `test/services/test_material.py`: 89 test methods.
- `test/services/test_upload_post.py`: 32 test methods.

These counts do not represent executed or passing tests.

No Actions run or commit status was returned for this exact code/test HEAD. The checked-in test modules, Ruff, compileall, Docker build/E2E and WebUI runtime remain unexecuted in this session. The current connector exposes no workflow-dispatch action; do not report the added workflow trigger as a successful run.


## Licence-gate version binding correction

A final review tightened the CC metadata gate again. Matching only the Creative Commons hostname and a broad URL prefix could still accept a non-canonical path or a source label whose version disagreed with the URL.

- Auto-use now requires exact versioned URL paths for supported CC BY versions (1.0, 2.0, 2.5, 3.0, 4.0), CC0 1.0 or Public Domain Mark 1.0.
- If the licence label contains a version, it must match the version in the URL.
- Arbitrary paths, non-canonical versions and mismatched label/URL versions remain ineligible.
- Regression assertions cover mismatched CC BY versions and non-canonical paths.
- An isolated nine-case helper check returned the expected classifications for canonical CC BY, mismatched versions, arbitrary paths, NC/SA restrictions, CC0, Public Domain Mark and malformed URL ports. This is not execution of the checked-in test module.

**Current code/test HEAD before this checkpoint refresh:** `f0c5621ac1bc7c1aa0f27fe6293a03b829343b55`.


## Solo Stack thumbnail generation and YouTube packaging

Implemented a bounded first version of the missing v1 thumbnail workflow:

- New `app/services/thumbnail.py` extracts a real frame from the finished MP4 using the installed FFmpeg binary and produces a 1080×1920 JPEG cover.
- The cover preserves the real video frame as its background. It adds only a small Solo Stack brand label and an operator-configurable headline; it does not fabricate product screenshots or product-interface imagery.
- The WebUI exposes thumbnail enable/disable, headline text and frame offset settings. Blank headline uses the video subject.
- Each generated cover records source-video SHA-256, thumbnail SHA-256, source path, headline, frame offset, dimensions, size, renderer version and timestamp.
- Provenance must persist to the task's `script.json`; a failed provenance write clears the publishable thumbnail paths.
- Completed task UI previews and offers a download for each thumbnail.
- YouTube cross-post jobs carry the matching thumbnail path per final video. Required missing thumbnails block queue admission and are rechecked in the worker.
- Upload-Post sends the image as multipart `thumbnail`, after local extension/existence/size validation. The implementation uses a conservative 2 MiB maximum. Upload-Post documents the multipart thumbnail field and 1080×1920 Shorts recommendation at https://docs.upload-post.com/api/upload-video/ and https://docs.upload-post.com/api/youtube-thumbnail/.
- Added thumbnail generation, task-pipeline, worker-propagation, upload-payload, size and failure-path tests.

The WebUI failed-task result branch also had a pre-existing duplicate/mis-indented research-render block. It was corrected so the failed state renders research/logs and returns within the failed-state branch. This source defect was found during the current self-review; it had existed before the thumbnail changes.

### Current authored regression inventory

At code/test HEAD `57a4a72c31308cf477a7fd73a8243a880876f421`:
- `test/services/test_task.py`: 114 test methods.
- `test/services/test_video_qa.py`: 17 test methods.
- `test/services/test_web_media_discovery.py`: 11 test methods.
- `test/services/test_material.py`: 89 test methods.
- `test/services/test_upload_post.py`: 35 test methods.
- `test/services/test_thumbnail.py`: 4 test methods.

Total authored test methods in these six modules: 270. This is not a passing-test count. No repository test suite, Ruff, compileall, Docker build/E2E or production render has run at this exact HEAD.


## Thumbnail worker race protection

A final concurrency review added a second thumbnail existence check inside the background worker, in addition to the queue-admission check. If a required cover is removed after queueing but before upload, the worker records a failed cross-post and does not call Upload-Post. A regression test covers this deletion-between-queue-and-worker case.

**Current code/test HEAD before this checkpoint refresh:** `30e10bdaa4e1d389e196715152e218886be41450`.

Latest authored test-method inventory: task 115; video QA 17; web media discovery 11; material 89; Upload-Post 35; thumbnail 4 — 271 total. No checked-in test execution or exact-head Actions/status is available.


## Builder independent self-review and bounded tests — 2026-12-07

**Code/test review target before this checkpoint update:** `a30cada64f59e25391d011b4d5d0f389487942f9`.

The Builder re-reviewed the recent thumbnail, local-recording trim, render-backend, material-provenance, YouTube disclosure and relevant task/WebUI integration changes. The following defects were identified during this pass and corrected on this branch:

1. **Partial thumbnail failure lost the original video association.** Successful thumbnail records were compacted into a list, so a thumbnail for video 2 could be labelled/downloaded as thumbnail 1 if video 1 failed. Each record now carries its 1-based `video_index`; the UI uses it for the caption and download filename. A regression covers first-fails/second-succeeds.
2. **Operator trim metadata was omitted from the persisted material-source allowlist.** The renderer therefore had no durable trim instructions to recover. Valid trim metadata is now persisted only for local, permission-confirmed uploads. External provider metadata cannot inject operator trim ranges.
3. **Trim manifest and renderer key contracts were inconsistent.** The task manifest resolver now returns basename-keyed ranges, matching the renderer's lookup. Tests cover manifest recovery and renderer resolution.
4. **Trim provenance persistence was best-effort.** Losing an operator's trim edit could silently render the untrimmed source. If an actual non-default trim instruction exists and the manifest cannot be persisted, the material pipeline now fails closed. Ordinary stock-material provenance remains best-effort.
5. **Stale saved trim values could exceed the current UI control bounds.** The WebUI now sanitizes non-finite, negative and over-limit saved values before creating the number inputs.
6. **Trim ranges were not sufficiently scoped.** The task resolver now applies them only to local records with explicit `rights_status=user_confirmed`; external-provider records are ignored even if they contain similarly named fields.
7. **A pre-existing failed-task WebUI result block had duplicate/mis-indented research rendering.** It was corrected so the failed-state branch renders the report/logs and returns in the intended scope.
8. **YouTube synthetic/altered-content disclosure previously treated an absent setting as false.** The setting now remains unset until the operator explicitly chooses Yes or No. Scheduling and direct YouTube upload reject an unanswered/non-boolean choice before the upload request; the answer is captured in the queued job rather than inferred from AI use.

### Builder test evidence

These checks were performed locally in an isolated review workspace because a full repository checkout and its complete dependency environment were unavailable:

- Fetched `app/services/thumbnail.py` was copied into an isolated package with its checked-in `test_thumbnail.py` cases. `pytest -q`: **4 passed**.
- `compileall` passed for that extracted thumbnail module and its test file.
- A real 2-second synthetic MP4 was generated with FFmpeg; the thumbnail function extracted a frame and produced a valid 1080×1920 JPEG (105,814 bytes). Source and output SHA-256 values matched the recorded provenance.
- The partial-thumbnail-failure association helper check passed.
- A six-case isolated trim contract check passed: permission-scoped local trim persistence, manifest/basename recovery, renderer range resolution, default full-source behaviour, open-ended trim, invalid trim rejection and out-of-duration rejection.

These are isolated-source/helper checks. They are **not** execution of the repository's complete checked-in test modules and do not prove the full UI-to-render workflow end to end.

### Test inventory and remaining verification

At the reviewed source snapshot, 13 selected test modules contain **480 test methods**: task 118, video 81, material 96, Upload-Post 35, video QA 17, web-media discovery 11, thumbnail 4, product research 60, visual verifier 23, Solo Stack policy 9, presenter integration 9, presenter quality 15 and notebook 2. This is a method inventory, not a pass count and not the full repository test count.

- Full repository pytest/coverage: **not run**.
- Ruff: **not run**; Ruff is not installed in the isolated environment and network access is unavailable to install it.
- Full repository compileall: **not run**.
- Docker build/production E2E: **not run**.
- Full WebUI runtime/manual trim interaction: **not run**.
- Complete real-topic production episode and final MP4 editorial QA: **not run**.
- Exact-head GitHub Actions/status: **no run/status returned**.

A separate draft trigger-only PR (#20) was created against the same base branch and updated to the Builder branch snapshot to request repository-managed automatic checks. It did not create an Actions run. No workflow dispatch action is available through the connected GitHub integration; do not report CI as triggered or passed.

**Builder verdict: PARTIALLY CLEAR for the reviewed changes; overall PR remains NOT VERIFIED / NOT ACCEPTED.** The identified code defects were corrected and bounded isolated checks passed, but the complete repository and production workflow have not been independently executed. PR #19 remains draft/open/unmerged. No deployment, publishing, merge, rebase or checkpoint activation occurred.


## Per-recording manual trim controls

Implemented a first bounded manual editing control for uploaded local screen recordings:

- Solo Stack WebUI now exposes per-file source start and optional end seconds. End `0` means use the remaining source; end at/before start is rejected in the UI.
- Trim values are persisted in local `MaterialInfo.source_info` and copied into the task's material-source manifest only for `provider=local` with `rights_status=user_confirmed`. Third-party provider metadata cannot inject local trim instructions.
- If an operator trim was requested, failure to persist the material manifest now fails the material pipeline instead of silently rendering the untrimmed source.
- Before rendering, the task compares persisted trim instructions with the operator's current `MaterialInfo`; missing or changed trim metadata blocks rendering.
- `video.combine_videos()` validates finite, non-negative source ranges against the actual source duration and slices only the selected source interval. End beyond source duration or start beyond duration fails rather than silently reverting to the full clip.
- The trim mapping is keyed to the local material filename and only resolved from permission-confirmed local records. The feature is passed through the render-backend contract only in Solo Stack mode; standard MoneyPrinterTurbo rendering remains unchanged.
- Existing local screen-recording zoom remains restricted to files under the local upload directory.
- Added regression coverage for UI-to-manifest data, local-only metadata, persistence failure, task-level manifest recovery and mismatch, render-backend propagation, and trim-range validation.

This provides per-recording trim plus the existing local-recording zoom/fit controls. It does not yet provide a full nonlinear timeline editor or arbitrary keyframed pan/crop.

### Current authored regression inventory

At code/test HEAD `c5f764260919f2ae5c97da589d99be5cd37226f3`:
- `test/services/test_task.py`: 120 test methods.
- `test/services/test_video.py`: 81 test methods.
- `test/services/test_material.py`: 96 test methods.
- `test/services/test_upload_post.py`: 35 test methods.
- `test/services/test_thumbnail.py`: 4 test methods.
- `test/services/test_video_qa.py`: 17 test methods.
- `test/services/test_web_media_discovery.py`: 11 test methods.

Total authored test methods in these seven modules: 364. This is not a passing-test count. No repository tests, Ruff, compileall, Docker build/E2E or production render has run at this exact HEAD.


## Deterministic subtitle readability QA — 2026-12-07

Added a final-render caption readability gate for Solo Stack when subtitles are enabled:

- Parses final SRT cues and checks cue duration, characters per cue, characters per second and words per second.
- Current defaults: maximum 24 characters/second, 4.5 words/second, 84 characters per cue, and cue durations from 0.25 to 9 seconds.
- Removes common SRT/ASS/HTML presentation markup before measuring visible caption text.
- Rejects missing/empty subtitle files, invalid threshold types/values, too-fast/overlong cues and cue durations outside the configured bounds.
- Wired into final MP4 QA only when Solo Stack and subtitles are enabled. Standard MoneyPrinterTurbo mode is not changed.
- Added tests for readable cues, fast/overlong cues, invalid thresholds, strict final-MP4 rejection and task-level propagation of the strict flag.

An isolated helper check exercised readable captions, fast/overlong captions, empty SRT and five invalid-threshold cases. It passed. This is not execution of the checked-in repository test module.

**Code/test HEAD before this checkpoint refresh:** `1826d3110789df94294cf3fc691181d79a7ce426`.

Current selected authored test inventory: **486 test methods across 13 modules** (task 120; video 81; material 96; Upload-Post 35; video QA 21; web-media discovery 11; thumbnail 4; product research 60; visual verifier 23; Solo Stack policy 9; presenter integration 9; presenter quality 15; notebook 2). These are method counts, not executed or passing tests.

No full repository pytest/coverage, Ruff, full compileall, Docker E2E, full WebUI run or real editorial production render has completed. The trigger-only draft PR #20 has no Actions run/status for the exact code/test head; no CI pass is claimed.
