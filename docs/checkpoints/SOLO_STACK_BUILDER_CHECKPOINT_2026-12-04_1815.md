# Solo Stack Builder Continuity Checkpoint — 2026-12-04 (current continuation)

**Repository:** `methaneex-oss/MoneyPrinterTurbo`  
**Builder branch:** `feat/solo-stack-verified-production-v1-20261204`  
**Code checkpoint HEAD before this checkpoint record update:** `a4d9e1a815f053e65b7b2dbedd8f8484042664ce`  
**Draft PR:** [#19](https://github.com/methaneex-oss/MoneyPrinterTurbo/pull/19)  
**PR base:** `feat/solo-stack-visual-intelligence` at `a04478fa0c8d9ea9ce3ef3ffb881755085580429`  
**Status:** Builder implementation in progress. Not complete, independently verified, or accepted.

This checkpoint updates the earlier 18:15 record. It does not replace historical checkpoints.

## Director-approved v1 requirements

The authoritative requirements remain in `docs/solo-stack-v1-requirements-2026-12-04.md`.

- AI tools and software specialist; not a universal multi-niche engine.
- A tool name or topic should start the workflow with minimal operator input.
- Deep multi-source research; official product facts and volatile numbers must carry source URLs and checked dates.
- Never fabricate product facts, prices, limits, screenshots, benchmarks, test results or first-hand experience.
- Real official product visuals and user recordings first; no invented product UI.
- User screen recordings/clips must be editable and combined with licensed B-roll with provenance and rights state.
- One consistent presenter identity in the hook, verdict and CTA; no multiple presenter catalogue in v1.
- Natural, expressive narration; readable synchronized captions.
- Template-based editing with meaningful manual controls.
- YouTube-ready packaging, strong accurate hook within 20 seconds, open-loop payoff and clear thumbnail.
- Free-only operation with enforced provider guards and no paid fallbacks.
- Colab is initialization only. Production jobs and the existing MoneyPrinterTurbo UI run on an independent persistent host.
- Preserve existing UI, functionality, user data, Drive data, repository history and approved milestones.

## Builder work present at code checkpoint

### Product research and script integration

- Product research runs before script generation when Solo Stack mode is enabled.
- Named-product mode resolves official domains, fetches official pages, extracts pricing/plan-limit/feature claims, records source URLs and checked timestamps, flags conflicting values and identifies unverified fields.
- A user-supplied official URL can disambiguate a named product.
- When no single product identity resolves, broad-topic research gathers readable public sources across independent domains. Topic mode marks product identity, product pricing and plan limits unverified and does not attach facts to a guessed tool.
- Ambiguous named-product identity stops the task. Topic research with fewer than three independent readable sources, or product research with no readable official sources, stops factual script generation.
- The report is saved as `product_research.json`, passed into the script prompt as untrusted evidence with no-fabrication/no-first-hand-testing rules, and displayed in task details.
- Official product/pricing pages are listed with their checked timestamps. The HTML parser discovers same-site image URLs from image metadata and alt text, classifies likely logos/screenshots/pricing-page visuals, and displays each asset URL with its source page and retrieval date. These are explicitly marked unverified candidates; no authenticity or reuse rights are inferred from alt text.
- Solo Stack scripts require at least four paragraphs: hook/open loop, evidence/body, verdict and CTA. Script-matched visual order is locked while Solo Stack mode is active so the presenter remains on the intended story beats.
- Ordinary MoneyPrinterTurbo script generation does not invoke product research when Solo Stack mode is disabled.

### Presenter implementation

- Selective port of the local deterministic presenter renderer, scene director and audio-energy envelope from the historical presenter-quality branch. No paid image or presenter API is used.
- The presenter is a locally drawn stylized 2D character with a stable face, silhouette and fixed base wardrobe across episodes. Expression, gesture and gaze can respond to narration while identity/wardrobe remain consistent.
- Presenter placement selects only the first, penultimate and final distinct narration-derived scenes (hook, verdict and CTA). If scene labels are unavailable, it skips the presenter instead of placing it arbitrarily.
- Mouth movement is audio-energy-reactive approximation, not phoneme/viseme-accurate lip synchronization.
- The existing UI exposes Solo Stack mode and a presenter on/off control. Ordinary MoneyPrinterTurbo retains its full source groups when Solo Stack mode is disabled; Solo Stack exposes free stock and local/user material only.
- Script-matched visual order is required in Solo Stack mode for the first/last story-beat placement to be meaningful.
- The presenter's visual style has not yet received Project Director visual acceptance or full rendered-video review.

### Free-only and compatibility boundaries

- Solo Stack mode scopes free-only validation to LLM, media source, TTS, BGM and publishing platform routes.
- OpenRouter uses a `:free` model route with zero-price prompt/completion caps and disabled provider fallbacks only in Solo Stack mode.
- Paid AI image/video sources are not selectable in Solo Stack mode and are rejected by task preflight.
- Ordinary MoneyPrinterTurbo mode retains the original provider/source choices and does not receive Solo Stack's free-only policy restrictions.
- Upload-Post's official pricing page currently lists a free tier with 10 uploads/month and two profiles, including YouTube/Instagram. The app does not independently verify the connected account's plan or remaining quota. Do not assume a configured account is on Free.

### Colab and independent runtime

- Colab notebook is initialization/preflight only: Drive setup, pinned-dependency installation, free-only configuration validation, local ASR asset preparation and independent-runtime handoff.
- Colab enables `solo_stack_mode` and the presenter in its private config, but does not start Streamlit, ngrok or production generation.
- Docker Compose runs the existing WebUI on an independent host with persistent `MPT_HOME`, loopback-only port binding and health checks.
- Docker E2E workflow validates the initializer-only notebook and Compose, builds the image, runs Solo Stack regression tests including presenter story-beat selection, generates a synthetic narrated/subtitled 9:16 MP4, and verifies the WebUI health endpoint.
- The synthetic E2E fixture disables live product research only through `SOLO_STACK_RESEARCH_ENABLED=0`; normal Solo Stack production defaults to research enabled.

## Static inspection performed

- PR #19 is open, draft and reported mergeable.
- Notebook JSON parses; 10 cells and 4 executable cells were inspected.
- Required initialization, free-only preflight, ASR, Solo Stack mode and presenter handoff markers were present.
- Prohibited Colab Streamlit launch, ngrok tunnel and production-generation markers were absent from executable notebook cells.
- Docker workflow contains initializer-only validation, Compose validation, product research/policy/task tests and presenter story-beat tests.
- `MPT_HOME` support was confirmed in the application runtime-path implementation.
- The presenter renderer uses local Pillow/MoviePy rendering; no remote presenter/image-generation API is called by that module.
- Regression tests were authored for topic research, user-supplied official URLs, ambiguous identity, task research gates, official image URL extraction/provenance, ordinary MPT mode preservation, stable presenter wardrobe and hook/verdict/CTA scene selection.

## Verification status

**Not verified:**
- No GitHub Actions run or status was returned for the exact code checkpoint SHA `ac4d34274fd9f91ebe427979f5910b06bb57699a`.
- No local test suite or Python lint execution was possible in this session.
- Colab notebook has not been executed in Colab.
- Docker Compose has not been built or started on an independent host.
- No generated MP4 from the current PR head has been reviewed.
- Presenter appearance, narration quality, scene alignment, subtitles, visual authenticity, rights and final YouTube packaging have not been reviewed in a real episode.
- No real product research episode or platform publishing has been completed.
- Independent Reviewer and Blind Fresh Tester have not been requested.
- Project Director acceptance has not been requested or claimed.

## Known remaining gaps

1. **Research depth/security:** dynamic pricing pages, structured data, regional/currency variants, source confidence, comprehensive corroboration and robust DNS/IP-pinned fetch protection need further work.
2. **Evidence editorial workflow:** claims are recorded and displayed, but operator approval controls and complete claim-to-script-to-scene traceability are not implemented.
3. **Authentic visual discovery:** official-page image URL candidates and pricing-page links are discovered and shown, but image bytes are not yet downloaded/decoded, authenticity is not independently verified, and candidate assets are not yet offered as selectable timeline materials.
4. **Rights:** source/licence metadata and conservative filters are not legal clearance. Unknown, restrictive or incomplete rights must remain blocked from automatic publication.
5. **Presenter:** the local 2D host is implemented as a candidate, not Director-approved. The final visual style and full episode performance still need review. Mouth movement is not phoneme-accurate.
6. **Voice:** expressive narration quality has not been proven by listening to a complete rendered episode.
7. **YouTube packaging:** thumbnail generation, metadata review and complete open-loop/payoff validation remain outstanding.
8. **Manual editing:** full scene/timeline controls, segment selection, crop/focal zoom and user override workflow remain incomplete.
9. **Publishing quota:** Upload-Post's free plan is limited; the application does not yet independently verify the connected account's plan or remaining monthly quota.
10. **Deployment:** independent host selection/provisioning, secure Drive-to-host synchronization, credentials handling and remote access are not verified.
11. **Acceptance:** full end-to-end production, technical/factual/rights QA, human video review, exact-head CI, independent review and fresh testing remain required.

## Repository governance and integration risks

- Continue on `feat/solo-stack-verified-production-v1-20261204`; do not restart or redesign.
- PR #19 remains draft and unmerged.
- PR #18 is a separate open draft based on the same parent. It contains overlapping runtime/evidence foundations but has a divergent history. Selectively compare and port useful changes; do not merge it wholesale.
- PR #17, PR #15, PR #16 and closed historical branches remain preserved. Do not merge, rebase, reset, retarget or discard any branch without a file-level integration review and explicit authority.
- The base `feat/solo-stack-visual-intelligence` is a long-lived feature branch, not `main`; eventual integration must account for its divergence and open PR history.
- Do not claim completion, CI clearance, production readiness, independent verification or acceptance without exact-head evidence.

## Next Builder work

1. Strengthen research extraction, freshness, confidence, regional/currency handling and network-fetch security.
2. Add operator review/approval of evidence and traceability from claim to script line and scene.
3. Download/inspect official visual candidates safely, add explicit operator selection and integrate approved assets into the timeline without treating source presence as reuse permission.
4. Visually inspect the local presenter in a real episode and correct any overlap, scaling, expression or timing defects.
5. Finish template controls, manual scene/timeline editing, thumbnails and YouTube packaging.
6. Verify the publishing account's free-plan status and quota before any publish request.
7. Complete exact-HEAD CI, Docker runtime, free-only provider, security and regression tests.
8. Perform a production-like render, inspect the complete output, correct defects, then request Independent Reviewer and Blind Fresh Tester evidence.
9. Only after that evidence, return Project Director decisions.

Continue from the latest branch HEAD after this checkpoint record update. Evidence before completion claims; root-cause correction before repeated attempts; one bounded objective at a time.
