# Solo Stack Builder Checkpoint — Scene-Mapped Official Visual Integration

**Repository:** `methaneex-oss/MoneyPrinterTurbo`  
**Branch:** `feat/solo-stack-verified-production-v1-20261204`  
**PR:** [#19](https://github.com/methaneex-oss/MoneyPrinterTurbo/pull/19)  
**Base:** `feat/solo-stack-visual-intelligence`  
**Checkpoint date:** 2026-12-05  
**Status:** Builder implementation only. Not independently verified, production-tested, or accepted.

## Scope completed in this checkpoint

The earlier visual-review ledger recorded an operator's rights/authenticity attestation but did not connect an approved image to the actual render. This checkpoint adds that missing handoff.

- The review form now requires the operator to choose an exact generated script scene, state the rights basis, provide a rights/evidence reference, confirm the downloaded file against its cited source, and explicitly approve insertion into the current video's render.
- `record_official_visual_review` rejects scene labels that do not exactly match `expected_visual_scenes` in the task's `script.json`. It rechecks the image's task-local path and SHA-256 before saving.
- The task material stage persists the expected scene list for every material source, including local materials.
- The render preparation stage considers only assets whose rights and authenticity fields, operator approval, scene assignment, and reviewed SHA-256 all match. It revalidates the local path and file hash immediately before use.
- Approved images are converted through the existing `video.render_image_zoom_video` implementation using the task's configured clip duration and image-motion setting.
- The resulting MP4 is added to the material list. A provenance entry records the original source page, rights attestation, reviewed image hash, approval mode, and exact scene label.
- The existing material-source grouping mechanism passes the scene label into the combined timeline manifest, so approved visuals become traceable scene-labelled segments. Explicit scene labels remain available when generic stock matching is disabled.
- If local or stock footage returns no usable materials, a valid explicitly approved official visual can serve as the material fallback. Without such an asset, the existing failure path remains.
- Existing reviewed render clips are reused on retries instead of silently disappearing from the material list.
- The UI clarifies that approval must be saved before material preparation. A completed render is not modified retroactively.

## Safety and authority boundaries

- `rights_eligible_for_auto_use` remains false. This feature does not grant legal clearance; it records the operator's attestation and supporting reference.
- Insertion is not automatic discovery-based insertion. It requires an explicit per-asset approval for the current render and an exact scene assignment.
- Changed files, missing files, path escapes, invalid scene labels, incomplete attestations, or mismatched rights evidence are skipped.
- The original downloaded image remains a review candidate. The render uses a derived MP4 generated locally by the existing image-motion renderer.
- The implementation does not claim that source attribution, commercial-use permission, or authenticity has been independently verified.

## Regression tests authored

- `test/services/test_product_research.py`: **53 test methods**.
- `test/services/test_task.py`: **87 test methods**.
- Added coverage for exact scene assignment, explicit current-render approval, reviewed image-to-MP4 integration, timeline scene mapping and scene ordering, hash mismatch rejection, use of an approved visual when local materials are otherwise empty, and fail-closed behavior when scene provenance cannot be persisted.

**Execution status:** tests are authored but not executed. The execution container cannot resolve GitHub, and the connected GitHub actions do not expose workflow dispatch. No Ruff, compileall, full test suite, Actions pass, UI session, Docker run, persistent-host session, production render, or human editorial review is claimed.

## Remaining Builder work

1. Execute the focused tests, full test suite, Ruff and compile checks in an environment with the repository checkout and dependencies.
2. Verify the Streamlit review form during an active task and confirm the approval timing works as described.
3. Produce a real render with one operator-approved official visual and inspect the resulting `.timeline.json` and final MP4 frame-by-frame.
4. Continue the remaining narration, presenter, editing, thumbnail, metadata and publishing workflow gaps.
5. Complete independent persistent-host runtime verification.

No merge, rebase, retarget, deployment, independent review, blind fresh test, or Project Director acceptance is performed or implied. Preserve PR #19 and all existing history.


## Builder self-review correction — preserve standard MoneyPrinterTurbo behavior (2026-12-05)

The PR's own requirements state that free-only restrictions apply only when Solo Stack mode is enabled and ordinary MoneyPrinterTurbo must retain its existing provider/source choices. A source review found that several defaults and UI restrictions had been applied globally rather than conditionally.

Corrected on the same PR branch:

- Restored the standard LLM provider default to `moonshot`.
- Restored standard `VideoParams` defaults: Pexels source, script matching disabled, and no forced English voice.
- Restored the standard API voice fallback to the original Xiaoxiao Edge voice.
- Restored the `VideoTermsParams` script-matching default to disabled.
- The LLM provider selector now exposes the full provider registry when Solo Stack is off, and only the free-policy allowlist when Solo Stack is on. When entering Solo Stack with an incompatible saved provider, it selects OpenRouter if available.
- The TTS selector now exposes the full existing provider list when Solo Stack is off and Edge TTS only when Solo Stack is on.
- The saved non-Edge voice is preserved in standard mode; Solo Stack defaults an unset or disallowed voice to `en-US-AriaNeural-Female`.
- The video-source selector now defaults to `pexels` in standard mode and `free_multi` in Solo Stack mode. Existing valid saved choices remain preserved.
- Added a regression test for the standard provider, source, script-matching and voice defaults, including the VideoTermsParams default.

**Verification boundary:** source files were re-fetched after each commit and the changed blocks were inspected. This is source-level self-review only. The new regression test, full suite, Ruff, compile checks, GitHub Actions, Streamlit behavior, Docker runtime and production render have NOT been executed. No independent review, blind test or Director acceptance is claimed.

The standard-mode correction commits are recorded in the PR discussion. The checkpoint update itself is committed; see the current PR head and verification status in the latest PR discussion comment.


## Builder correction — idempotent approved-visual attachment (2026-12-05)

A focused lifecycle review found that the local-material fallback attaches an approved visual inside `get_video_materials()`, while the task pipeline invokes the attachment function again after material preparation. The second pass previously encoded the same approved source image again before noticing that its generated clip was already present in the task manifest.

Corrected on this branch:

- Existing official-visual timeline records are indexed by source SHA-256, exact scene label, clip duration and image-motion mode.
- A previously rendered clip is reused only when its basename is safe, the resolved file remains inside the task directory, the file exists, and all render-affecting settings match.
- The render record now persists the image-motion mode alongside duration.
- If a matching clip is already present in the current material list, the second attachment pass leaves the list unchanged; on a retry with an empty material list, the task-local clip can be reused without re-encoding.
- Extended the local fallback regression test to run the second attachment pass and assert that the renderer is called exactly once.

**Verification boundary:** the task and test source were re-fetched after the commits and the changed blocks inspected. The regression test remains authored but unexecuted. The available container cannot resolve github.com, and the GitHub connector exposes no workflow-dispatch action; no local suite, Ruff, compile check, Docker run, WebUI run or render is claimed. The exact branch head must be recorded after this checkpoint update.


### Builder self-review hardening — cached rendered-clip integrity (2026-12-05)

A second pass over the retry optimization identified an integrity condition: a previously rendered MP4 must not be reused merely because its filename and source image still match. The rendered clip itself must remain unchanged.

Additional corrections:

- Persist SHA-256 of the rendered MP4 in the material-source provenance record.
- Reuse a cached clip only after checking its safe basename, task-local resolved path, existence, source-image digest, exact scene, duration, motion mode, and rendered-file digest.
- If a cached MP4 is missing or its bytes changed, render it again and refresh the existing provenance record's rendered digest.
- If a generated basename collides with an unrelated material record, skip the official visual instead of inserting an unprovenanced clip.
- Added a regression test for tampered cached MP4 regeneration and provenance-digest refresh.
- The existing local-fallback test now verifies the second attachment pass does not invoke the renderer again.

The double invocation was confirmed in source: the local fallback in `get_video_materials()` attaches the image, then the task pipeline invokes the attachment step again after `get_video_materials()` returns.

**Verification boundary:** these tests are authored, not executed. This remains source-level Builder self-review. No runtime, CI, render or independent verification is claimed. The current exact branch head is recorded in the latest PR discussion after this checkpoint commit.


## Builder correction — topic-aware presenter wardrobe (2026-12-05)

A review against the approved presenter requirements found that the director defined wardrobe cue patterns for studio, business and creative episodes, but never used them: `plan_performance()` hard-coded `base`. An existing integration test also enforced the same outfit across unrelated topics, contrary to the requirement for a recognizable recurring host with context-sensitive clothing.

Corrected:

- Added deterministic wardrobe selection using the existing studio, smart/business and creative context cues.
- Kept Stack's character identity, face, hair, body silhouette and signature branding unchanged; only the outfit palette changes.
- Scene-level performance inherits the episode wardrobe for neutral scene labels and can use a relevant scene-specific wardrobe cue.
- Replaced the contradictory test with coverage for distinct smart, creative and studio outfits plus deterministic repeatability for the same episode.

**Verification boundary:** director and test source were re-fetched and inspected. The test is authored but not executed. No rendered-frame or full-video visual acceptance is claimed.


## Builder correction — presenter wardrobe and free local Kokoro voice (2026-12-05)

A requirements cross-check found two mismatches with the previously approved presenter direction:

1. The presenter director declared studio/business/creative wardrobe cues but always returned `base`, and an integration test explicitly required identical clothing across unrelated topics.
2. Solo Stack's free-only TTS gate allowed Edge TTS only, excluding the previously selected self-hosted Kokoro voice identity `am_michael`, even though the repository already implements Kokoro as a local, open-source TTS server.

Corrected:

- Presenter wardrobe now follows deterministic episode context: studio, smart/business, creative, or base. Stack's recognizable face, hair, body silhouette and signature identity remain unchanged.
- Neutral scene beats inherit the episode wardrobe; scene-specific context can select a relevant outfit.
- Regression coverage verifies smart/creative/studio variation and deterministic repeatability.
- Solo Stack now permits Kokoro voices only when the configured endpoint is local/private; public remote Kokoro endpoints remain blocked by the free-only policy.
- The WebUI exposes Kokoro in Solo Stack only when the configured endpoint is local/private.
- Selecting Kokoro defaults an unset or incompatible voice to `kokoro:am_michael`; Edge TTS remains available as the no-server fallback.
- Added policy tests for local/private Kokoro acceptance and public/empty endpoint rejection, plus scene wardrobe inheritance.

**Verification boundary:** source and test files were re-fetched and inspected. These tests are authored but unexecuted. No Kokoro server runtime, voice sample, presenter frame render, full video, or MP4 visual/audio acceptance is claimed. The exact current head is recorded in the latest PR discussion after this checkpoint commit.


### Builder self-review follow-up — freelancer wardrobe cue coverage

A source-level check caught that the original `freelance` word-boundary pattern did not match `freelancer` or `freelancers`. Expanded the smart/business wardrobe cue to match all three forms. A focused Python regex check confirmed those forms match; this is not a substitute for the repository integration test.


## Builder scope correction — retain Edge-only narration for Solo Stack v1 (2026-12-05)

A requirements cross-check found that the committed v1 requirements and independent-runtime contract explicitly restrict Solo Stack narration to free Edge TTS preset voices. The earlier local-Kokoro experiment conflicted with that v1 scope, even though the general MoneyPrinterTurbo application supports Kokoro.

The Kokoro-specific Solo Stack policy/UI/task changes and their test were therefore reverted. Standard MoneyPrinterTurbo still retains its existing Kokoro provider in ordinary mode; Solo Stack v1 remains Edge TTS only. This avoids unauthorized v1 scope expansion and keeps the Colab initializer, task preflight, WebUI and policy aligned.

The Colab notebook also contained a malformed source-array update: cell 4's source lines had been joined without newline terminators. Restored proper newline-delimited source entries and retained the Edge-only preflight. All four code cells now have newline-separated source text. This is a source-format inspection; notebook execution/compile has not been run.

The earlier subsection titled “Builder correction — presenter wardrobe and free local Kokoro voice” is superseded **only as to its Kokoro changes**. Its presenter wardrobe changes remain in scope.


### Builder regression guard — Colab notebook Python compilation

Added `test/test_solo_stack_notebook.py`. It parses the notebook JSON, checks every code-cell source entry is a string, and compiles each code cell as Python. This directly guards against the newline-loss defect found in cell 4. The test is authored but not executed because this environment cannot resolve GitHub hosts and the connected GitHub actions interface does not expose workflow dispatch.


The notebook regression module now also asserts that the Colab preflight keeps Solo Stack narration on `azure-tts-v1`, checks Edge preset voices and invokes the Edge-only policy validator. Both notebook tests are authored but unexecuted.


## Builder correction — presenter placement deduplicated by scene group (2026-12-05)

A render-path review found presenter selection deduplicated repeated clips by source filename, not by scene/search group. Two different media files assigned to the same final CTA group could therefore receive two presenter overlays, violating the intended one-beat-per-story-group placement.

Changed selection to normalize and deduplicate scene-group labels (case-insensitive, whitespace-normalized) before choosing the opening and final story beats. Added regression coverage for two distinct CTA files mapped to the same group. The existing reused-source deduplication and one/two-scene behavior remain covered.

**Verification boundary:** test authored, not executed; actual presenter placement remains pending fresh-render inspection.


### Presenter frame-level regression coverage

Added a quality test that renders the base, smart, creative and studio wardrobe variants and asserts that all four remain valid RGBA frames at the requested dimensions and produce distinct rendered output. This complements director-level topic-selection and deterministic scene-group placement tests. Test authored, not executed.


The notebook test was strengthened to compile not only each outer code cell but also the embedded `preflight_script` and `download_code` Python programs that the notebook executes in subprocesses. This prevents a syntactically valid outer cell from hiding invalid nested Python. Test authored, not executed.


## Builder correction — required presenter beats fail closed (2026-12-05)

A render-path review found two silent failure modes: presenter-enabled renders continued without overlays when scene labels were absent, and exceptions while rendering a selected presenter beat were caught as warnings so the clip could continue without Stack.

Corrected:

- Presenter-enabled renders now require at least one scene-labelled story beat; absent labels raise a dedicated `RequiredPresenterOverlayError` before clip encoding.
- A selected overlay that raises or returns the original clip unchanged raises the same dedicated error.
- The per-clip worker re-raises this error instead of converting it into a skipped clip; the render task therefore cannot silently complete without an enabled presenter beat.
- Added tests for missing scene labels, silent no-op overlays and propagated rendering failures.

This is fail-closed behavior: if scene-labelled material is unavailable, the operator must add scene labels or explicitly disable the presenter. Test coverage is authored, not executed; actual MP4 presenter placement remains unverified.

The required-overlay wrapper also rejects `None` results, in addition to an unchanged input clip, so an empty return cannot be mistaken for a successful presenter render.


## Builder correction — spoken narration cadence and pause cues (2026-12-05)

A review of the Solo Stack script prompt found that it specified hook/evidence/verdict/CTA structure but did not instruct the model to write for natural spoken delivery or use the existing pause-aware TTS path. In addition, `generate_script()` stripped every bracketed group, which silently deleted any pause tags before synthesis.

Corrected:

- Solo Stack research-backed script prompts now require conversational spoken English, active voice, varied sentence length, clean transitions, accurate product-name spelling and bounded silent pauses.
- The prompt requests 2–4 `[pause: 0.2–0.6s]` timing tags at meaningful transitions, not arbitrary stage directions.
- Script formatting now preserves recognized pause tags while still stripping unrelated bracketed/parenthesized stage directions.
- Existing Edge TTS pause parsing, audio concatenation and subtitle timeline-offset logic is reused; the tags are production timing metadata, not spoken/subtitle text.
- Added tests for prompt requirements and pause-tag preservation alongside stage-direction removal. Existing voice tests already cover pause parsing, segmented synthesis and subtitle timing.

**Verification boundary:** tests are authored, not executed. No generated narration sample, pronunciation review, audio QA or subtitle-sync acceptance is claimed.


## Builder correction — scene-label user-uploaded local footage (2026-12-05)

The new required-presenter gate exposed a valid local-upload case: user-owned clips without explicit `source_info.search_term` had no scene group, so a presenter-enabled render would correctly fail closed but could not proceed with otherwise valid uploads.

Corrected:

- Unlabelled local uploads are distributed in upload order across the script's expected visual scenes (first-to-first, last-to-last, intermediate clips spread evenly).
- Explicit operator/source `search_term` labels are preserved and never overwritten.
- The manifest records `scene_assignment=ordered_upload_distribution` for inferred labels, keeping automatic assignment distinguishable from operator-supplied assignment.
- Existing local-material records missing labels can be backfilled on retry.
- Added a task test covering three uploads across five expected scenes and preservation of an operator-selected label.

This is an order-based default, not semantic proof that a recording depicts its assigned scene; the operator must review local footage. The presenter gate still fails closed if no scene labels can be produced. Test authored, not executed.

The existing upload panel now explains this upload-order scene assignment to Solo Stack operators and clarifies that explicit source scene labels take precedence.


## Builder correction — freeze official-visual approvals before material preparation (2026-12-05)

The prior pipeline read the live `product_research.json` both inside `get_video_materials()` and again after it returned. An operator approval submitted after material preparation began could therefore be picked up by the second read and inserted into the current render, contrary to the review boundary.

Corrected:

- The task pipeline now captures an immutable official-visual approval snapshot immediately before the first material-provider call.
- The same snapshot is passed through `get_video_materials()`, its local/empty-stock fallback branches, and the post-material attachment pass.
- Approval changes after that boundary cannot add assets to the current render; they apply to a later task/material run.
- The snapshot is atomically persisted as `official_visual_approval_snapshot.json` for audit. If persistence fails, the task fails closed before material preparation.
- Direct material-preparation calls create their own snapshot at function entry.
- Added regression tests proving a late approval is excluded and snapshot persistence failure aborts the boundary.
- Corrected the official-visual test fixture to include the required matching rights basis/reference attestation, so its approval state reflects the production validation contract.

**Verification boundary:** snapshot tests are authored, not executed. No concurrent WebUI/task runtime test or actual render is claimed.


### Approval boundary/UI alignment follow-up

Moved the visible `materials` stage transition until after the approval snapshot has been persisted. The review panel now names the immutable snapshot as the exact cutoff: approvals saved after it apply to a later task run. This removes the window where the UI could show “materials” before the snapshot was actually frozen.

### Script-evidence trace persistence is now fail-closed

**Exact implementation commits:** `cdacaaf86d2494b1b1127454e5909626715c433b` and `4ce3fb2d9f66121d5d2d7dceeaf64711dbb08491`.

- The Solo Stack script-generation path no longer treats failure to write `script_evidence_trace.json` as a warning and then continues.
- If trace construction or persistence raises, the task is marked failed at `research_trace`, records the existing `product_research.json` artifact reference, and returns no script to downstream stages.
- Ordinary MoneyPrinterTurbo mode remains outside this branch because it does not produce a Solo Stack research report.
- Added a task regression test that simulates an `OSError` specifically when writing the trace and checks the task fails closed.
- This makes the audit artifact mandatory; it does **not** upgrade lexical overlap into semantic claim verification. Candidate matches still require human review, and unmatched paragraphs are not automatically proven unsupported.

**Verification boundary:** the implementation and regression test are committed. The test has not been executed in this environment. No repository test pass, CI pass, independent review, blind test, production render or acceptance is claimed.

- Added a second task-level regression test proving the pipeline preserves the specific `research_trace` failure stage rather than replacing it with the generic script failure. Source inspection confirmed `_mark_task_failed()` already preserves an existing structured failure; no unnecessary production-code change was made for that path.



## Builder correction — enable the visual-pipeline workflow for PR #19's actual base branch (2026-12-05)

Live PR metadata showed PR #19 targets `feat/solo-stack-visual-intelligence`, while `.github/workflows/solo-stack-visual-pipeline.yml` had a `pull_request.branches` filter containing only `feat/solo-stack-scene-relevance`. Because this filter matches the PR base branch, PR #19 was excluded from this workflow despite the head branch being included under `push`.

Corrected the pull-request filter to include both:
- `feat/solo-stack-scene-relevance`
- `feat/solo-stack-visual-intelligence`

The generic `.github/workflows/ci.yml` pull-request trigger and Docker E2E pull-request path trigger are separate workflows and were not changed.

**Exact commit:** `c1d1213019fbbc745108a4a9934e1a54dfa87921`.

**Verification boundary:** fetched the committed workflow at the exact PR HEAD and confirmed the base branch is now listed. Immediate exact-HEAD Actions queries returned zero push runs, zero pull-request runs and zero commit statuses. Therefore workflow execution, test results and MP4 generation remain unverified; do not interpret the trigger correction as a CI pass.


### Research-report diagnostic retention regression

Extended `test_generate_script_fails_closed_when_evidence_trace_cannot_be_saved` to assert that `product_research.json` remains present and parseable with the resolved identity after the mandatory trace write fails. This distinguishes the intended fail-closed script-generation behavior from accidental loss of the research artifact needed to diagnose/recover the task.

The regression remains authored, not executed.


## Builder correction — publishing metadata inherits script evidence boundaries (2026-12-05)

Review of the existing YouTube Shorts/social metadata path found two issues:
- The metadata prompt asked for engaging copy but did not explicitly forbid introducing factual claims, prices, plan limits, features, rankings, comparisons or results absent from the approved narration.
- Narration pause tags could be passed into the metadata prompt and potentially leak into the generated title/caption fallback.

Corrected:

- Social metadata generation now strips pause tags before prompt construction and fallback generation.
- The prompt requires titles, captions and hashtags to remain within the factual claims explicitly supported by the supplied script; it forbids unsupported superlatives, urgency and first-person experience.
- Added tests for the factual boundary and pause-tag removal, including normalized whitespace.

This is a prompt-level guardrail, not semantic verification of generated metadata. The metadata remains subject to operator review/editing before publishing. Tests authored, not executed.

## Builder evidence-review workflow — 2026-12-05

The lexical script trace previously displayed candidate claims but offered no durable operator adjudication. Added a separate, explicit review workflow without changing the meaning of the lexical trace or silently approving script content.

- Added `record_script_evidence_review()` in `app/services/product_research.py`. It accepts only an exact paragraph/claim candidate present in the current `script_evidence_trace.json`, requires a recognized verdict and a 3–1000 character rationale, and writes a separate `script_evidence_review.json` ledger using a same-directory temporary file, fsync and atomic replacement.
- The three verdicts are `supports_paragraph`, `does_not_support` and `requires_script_revision`. The UI requires an explicit selection; no verdict is preselected as an approval.
- Each record includes paragraph, claim and trace SHA-256 fingerprints, timestamp and `review_type=operator_attestation`. Existing records are updated by paragraph/claim identity rather than duplicated.
- The task review panel now shows the evidence source and candidate context, allows an operator assessment plus rationale, and displays a saved assessment only when its trace fingerprint still matches the current trace. A changed trace therefore makes prior assessments visibly stale rather than silently current.
- The ledger explicitly states that operator assessments are editorial attestations, not automated semantic verification, independent review or proof that a source is accurate. The feature does not create an automatic script approval gate or claim semantic support.
- Added five regression tests for recording/fingerprints, idempotent updates, invalid/missing candidate inputs, preserving a corrupt existing ledger, and refreshing fingerprints when the script trace changes. The UI labels the three outcomes as operator judgments, not system findings. A Builder self-review identified a concurrent-writer lost-update risk in the JSON read-modify-replace cycle. Added a cross-process `filelock.FileLock` around the full ledger transaction; `filelock>=4.2.1,<5` is already a declared project dependency and locked at 4.2.4. Added a 12-writer concurrency regression asserting all distinct assessments survive. `test/services/test_product_research.py` now contains 59 test methods; `test/services/test_task.py` remains at 93.

**Verification boundary:** source files and exact PR head were re-fetched for Builder self-review. Tests are authored but NOT executed. No Ruff, compileall, Streamlit session, Docker run, real render, independent review, blind fresh test or Project Director acceptance is claimed. PR #19 remains draft/unmerged. Continue with exact-HEAD independent review and blind testing; no merge, rebase, retarget or reset.

### Concurrent ledger-writer hardening — 2026-12-05

- The initial atomic replace prevented partial JSON writes but did not prevent lost updates from concurrent processes performing read-modify-replace simultaneously.
- Added `FileLock` around the complete ledger read/validate/update/atomic-write transaction with a 10-second acquisition timeout.
- Confirmed `filelock>=4.2.1,<5` is already declared in `pyproject.toml` and `requirements.txt`, and `uv.lock` pins 4.2.4; no new dependency was introduced.
- Added a 12-thread regression that writes 12 distinct candidate assessments concurrently and asserts all 12 remain in the ledger.
- Source was re-fetched after the edit. The regression is authored, not executed. Exact-head CI still needs real run evidence.

### Production-render evidence boundary — 2026-12-05

Reviewed `scripts/ci_video_e2e.py` and `.github/workflows/docker-video-e2e.yml` against the approved requirements baseline.

The existing Docker E2E does generate a real 1080×1920 MP4 with Edge TTS narration, subtitles, MoviePy/FFmpeg encoding and local ASR subtitle-audio alignment. However, it uses synthetic FFmpeg test-pattern clips and a fixed generic script; it explicitly sets `SOLO_STACK_RESEARCH_ENABLED=0` and `SOLO_STACK_REQUIRE_FINAL_SCENE_QA=0`. Therefore it is a video-pipeline smoke test, **not** a complete Solo Stack product-research-to-publishable-video acceptance run, and it does not validate final visual scene QA. Do not present it as proof of the full Solo Stack workflow.

The exact-head Actions queries still return zero push and pull-request runs. The Docker E2E workflow's `pull_request.paths` includes changed application, test, workflow, notebook and runtime files, but actual execution remains unobserved. A complete production acceptance run still requires a real topic/research/script/media workflow, final visual QA, and human inspection of the rendered MP4. No such render is claimed.

### Builder correction — trace-scoped Streamlit review widget identity (2026-12-06)

A UI lifecycle review found that the evidence-review form's Streamlit widget key depended only on task, paragraph and claim. Although the UI hid a saved ledger assessment when its trace fingerprint changed, Streamlit could retain the old selectbox value under the unchanged widget key across reruns. That stale value could appear selected for the new trace even though the old saved assessment was correctly hidden.

Corrected webui/Main.py so the widget identity also includes the SHA-256 of the exact trace byte snapshot already parsed by the UI. A changed trace therefore receives a new widget key and cannot inherit the previous trace's selectbox state.

**Verification boundary:** the changed source was fetched and inspected at the exact PR head after the commit. This is a source-level lifecycle correction; no Streamlit session or UI automation was executed. No new test is claimed. Existing repository tests, Ruff, compileall, CI, Docker, real topic-to-video render, independent review and blind testing remain unexecuted/unverified. PR #19 remains draft and unmerged.

### Builder correction — reject evidence-review submissions against changed traces (2026-12-06)

A second lifecycle review found a save-time race: the operator could display trace snapshot A, the task trace could change to snapshot B before form submission, and the service could then reread B and save the operator's assessment under B's fingerprint. The previous widget-key correction prevents stale selectbox state after a rerun, but cannot protect a submission made before that rerun.

Corrected:
- record_script_evidence_review() accepts the SHA-256 of the trace snapshot displayed by the UI and compares it with the bytes read at submission time.
- The WebUI passes the same current_trace_sha256 calculated from the exact bytes it parsed and displayed.
- If the trace changed between display and submission, the service rejects the assessment and asks the operator to reload/review the current trace.
- Added a regression test that mutates the trace after capturing the displayed fingerprint and asserts the stale submission is rejected without creating a ledger.

**Verification boundary:** source and test changes were fetched at the exact branch head for inspection. The new regression is authored, not executed. No Streamlit session, repository test suite, Ruff, compileall, CI, Docker run or real Solo Stack production render is claimed. Independent review and blind fresh testing remain pending; PR #19 remains draft/unmerged.

### Builder regression strengthening — preserve prior ledger on stale submission (2026-12-06)

Strengthened the stale-trace submission regression. It now first creates a legitimate operator assessment and captures the exact ledger bytes, then changes the trace and attempts a submission using the old displayed fingerprint. The service must reject the stale submission and leave the existing ledger byte-for-byte unchanged. This verifies that a rejected stale form cannot overwrite or damage an earlier valid assessment.

The regression is authored, not executed. No test, lint, UI session, CI, Docker or real production-render pass is claimed.
