# Solo Stack v1 — requirements and architecture baseline

**Status:** Builder baseline; not an acceptance record  
**Established:** 2026-12-04  
**Target:** AI tools and software explainers for the Solo Stack channel

This document freezes the current v1 product boundary before further implementation. It does not claim that the requirements below are implemented, tested, independently reviewed, or accepted.

## 1. Product definition

Solo Stack v1 is a research-led AI-tools and software video-production workflow integrated into the existing MoneyPrinterTurbo application.

The operator supplies a tool name or topic. The system identifies the product, researches current and verifiable information, prepares an evidence-backed script, discovers authentic product visuals and appropriately licensed supporting media, incorporates operator-supplied recordings, and produces a platform-ready video through the real MoneyPrinterTurbo interface.

The product is not a universal multi-niche content engine in v1. Multiple content categories and multiple presenter identities are deferred.

## 2. User workflow and runtime boundary

### Production runtime

- The existing MoneyPrinterTurbo application and its interface remain the production control surface.
- Video-generation jobs execute in a persistent, independently running MoneyPrinterTurbo environment.
- The operator uses the actual application UI to create, inspect, edit, render, export, and optionally publish episodes.
- Google Colab is not the production runtime, is not required to remain open during production, and must not own active production jobs.
- The production host must preserve application configuration, uploaded assets, project/evidence records, generated task state, and final outputs across restarts.

### Colab's limited role

Colab may be used for one-time or repeatable initialization tasks that prepare portable setup material, persistent Drive data, model/cache assets, and a pinned source/configuration handoff. It must not launch the production WebUI or run production video jobs.

A persistent production host is a separate prerequisite. This branch does not provision or select a paid cloud host. Deployment packaging must remain host-neutral until an actual host is selected; no free-tier availability or persistent compute is assumed.

### Existing UI and compatibility

- Preserve the existing MoneyPrinterTurbo UI, configuration semantics, API contracts, and working workflows.
- Add Solo Stack controls as an additive workflow or mode.
- Do not replace or regress ordinary MoneyPrinterTurbo video creation.
- Keep the important decisions manually inspectable and overridable, while minimizing routine operator input.

## 3. Core input and research behaviour

### Minimal operator input

The normal path begins with a tool/product name or a topic. The system should infer the likely product and research scope, then present its findings and important uncertainties for review. It must not require a long setup questionnaire for every episode.

### Product identification

- Resolve the named tool/product and distinguish ambiguous names or similarly named products.
- Use official product identity and canonical vendor domains as the primary identity evidence.
- If product identity is uncertain, ask for clarification rather than researching the wrong product.

### Deep, multi-source research

Prioritise official sources for product facts: product pages, pricing pages, documentation, release notes, terms and plan descriptions. Secondary sources may provide context or corroboration, but must not silently override official terms.

Collect, where available:
- Product and vendor identity.
- Features and documented limitations.
- Pricing, billing interval, currency, plan names and plan limits.
- Free-tier restrictions, usage caps and material conditions.
- Relevant dates, version or regional qualifications.
- Source URL, publisher, retrieval/check timestamp and the exact claim supported.

Every volatile numeric claim must have its own source and checked date. Conflicting sources, inaccessible pages, ambiguous currency/region, and unverifiable values must be visible. Never fill gaps with model guesses.

### Current research implementation boundary

The current integration slice includes an official-source research service: exact product-name matching through Wikidata official-site records, cautious search-result candidates that require confirmation, same-domain discovery of official pricing/features/documentation/limits/release pages, dated content snapshots, SHA-256 text digests, and price/limit evidence snippets. Solo Stack script generation receives those excerpts; numeric price/limit tokens absent from retrieved official text are rejected after one bounded correction attempt. Research records are retained in the task manifest and displayed in task history.

This is not yet the complete deep multi-source research system requested. Independent secondary-source discovery/corroboration, structured plan/feature extraction, explicit currency/region resolution, source-conflict reconciliation, and claim-by-claim factual auditing beyond numeric price/limit tokens remain outstanding. A search-result candidate is never silently treated as the product.

## 4. Evidence and editorial integrity

- Never fabricate a product screenshot, software interface, logo, pricing page, benchmark, test result, or source.
- Never claim first-hand use, personal testing, or a measured result unless the operator supplied the actual recording or result and the script accurately describes its scope.
- Without operator-provided test evidence, describe documented product capabilities and clearly attribute claims to their sources. Do not write first-person phrases such as “I tested,” “I found,” or “in my experience.”
- Distinguish official product material, operator-captured material, third-party supporting footage, and AI-generated illustrative visuals.
- A visual relevance score is not proof of authenticity, source ownership, copyright status, or licence permission.
- Maintain an auditable evidence ledger linking each factual claim to source URL, publisher, checked date, and provenance.
- If a claim cannot be verified, flag it and omit or qualify it; do not guess.

## 5. Visual discovery and asset handling

### Authentic product visuals

Search for genuine, relevant:
- Official product logos and brand assets.
- Official product screenshots and public product-page captures.
- Official pricing pages and plan comparison pages.
- Public official demonstrations and product documentation visuals.

Prefer official sources. Retain the source page, asset URL where applicable, retrieval date, and a content digest. Never represent a public marketing-page capture as an authenticated demonstration of an operator's own account or workflow.

### Operator-supplied footage

The application must accept the operator's own screenshots, screen recordings, and video clips. It must support trimming, reframing, captions, scene placement, and controlled zoom/pan treatment without altering the underlying claim or implying a feature not shown.

Operator-supplied recordings take priority when they provide the genuine demonstration relevant to the script.

### Supporting B-roll and reuse rights

Supporting clips may be retrieved from suitable stock and public-media sources only when reuse terms can be established for the intended publication.

For each third-party asset, retain:
- Asset identity and local file digest.
- Original source page and direct asset URL where available.
- Provider/publisher/creator attribution where available.
- Licence name and canonical licence URL.
- Required attribution wording and restrictions.
- Retrieval timestamp and rights-review state.

An asset with unknown, incompatible, or ambiguous reuse terms is **not cleared for publication**. A public URL, free download, or visual-verification pass is not licence clearance. Do not silently substitute unlicensed material.

### AI-generated visuals

Real product visuals are preferred. AI-generated imagery may be used only as clearly illustrative supporting material when authentic evidence is unavailable; it must never be passed off as a real product screenshot, interface, or demonstration.

## 6. Script, presenter, voice and editing

### Story structure

- Build an accurate, compelling hook in the first 20 seconds.
- Establish an open loop early and resolve it in the ending.
- Use a clear progression from problem/context to product evidence, trade-offs and verdict.
- Maintain fast but intelligible pacing.
- Avoid misleading clickbait, unsupported superlatives, and exaggerated claims.
- The final call to action must follow naturally from the actual content.

### Presenter identity

- V1 uses one consistent Solo Stack presenter identity and appearance across videos.
- The presenter appears in the hook, verdict, and call to action.
- Product footage, pricing cards, evidence graphics, and other relevant visuals carry the main explanatory middle.
- Multiple presenter identities/styles and additional content categories are deferred.
- Presenter continuity must be checked in rendered output; source-code presence alone is not acceptance.

### Narration and subtitles

Narration must sound natural and expressive, with appropriate emphasis, pauses, and pacing. Captions must be readable, accurately worded, and synchronised to the final audio. Voice identity should remain consistent across episodes unless the operator changes it.

### Template-based editing

Use editable, repeatable templates for the Solo Stack visual identity, title/hook treatment, product evidence cards, pricing comparisons, scene transitions, subtitles, verdict, and CTA. Templates must be configurable rather than hard-coded to one launch video or product.

The operator must be able to inspect and override script, sources, selected assets, scene order, presenter use, voice, captions, template settings, output dimensions, and publishing metadata.

## 7. Video packaging and publishing

- YouTube is the primary target.
- The workflow must produce a clear, truthful thumbnail and suitable title/description/metadata.
- The opening must establish a strong hook within the first 20 seconds.
- The open loop must be resolved by the end.
- Output presets must include the required platform aspect ratio, resolution, frame rate and export settings.
- Publishing integrations are supported where configured, but publishing must remain an explicit operator-controlled action. No automatic public posting without an explicit user action.
- Publishing results must be reported from actual provider responses, not inferred from a successful local export.

## 8. Cost and provider safety

The established free-only operating constraint remains in force.

- Enforce an explicit provider/model allowlist for zero-priced or local providers.
- Treat missing, unknown, changed, or ambiguous provider pricing as blocked, not free.
- Block paid fallbacks and paid generation endpoints by default.
- Do not automatically switch from a free provider to a paid provider after rate limits, outages, or failures.
- Show provider/model selection and expected cost status before a task begins.
- Keep credentials out of source control, notebook output, logs, and user-facing reports.
- Free-tier quotas and endpoint availability are not guaranteed; failures must be explicit and must not bypass cost policy.

### Implemented policy boundary in the current integration slice

When Solo Stack mode is enabled, server-side checks now reject paid/unknown providers before the corresponding request stage:
- LLM: OpenRouter models ending in `:free` through the official OpenRouter endpoint, or loopback-local Ollama.
- Narration: Edge TTS, loopback-local Kokoro/Chatterbox/VoxCPM, or operator-supplied narration.
- Video/media: local uploads, Pexels, Pixabay, Coverr, and the free multi-source retrieval path. Remote paid video/image providers are blocked; the OpenAI-compatible image path is allowed only when explicitly marked ready and bound to loopback.
- Background music: local/random music is allowed; ElevenLabs and Sonilo cloud music generation is blocked.
- Social metadata generation is subject to the same LLM provider check. Paid semantic reranking is skipped in Solo Stack mode.

This policy is a server-side guard, not proof that a free provider has available quota or that a third-party service will never change its commercial terms. The Upload-Post publishing service's plan/cost status has not yet been verified; its existing configuration remains separate and must not be silently enabled.

## 9. Quality and release gates

A completed episode must have evidence for:
1. Product identity and research-source coverage.
2. Pricing/feature claims and checked dates.
3. No unsupported first-hand testing claims.
4. Genuine product visuals and correct source labels.
5. B-roll rights state and attribution requirements.
6. Scene relevance and expected-scene coverage.
7. Presenter identity consistency and correct appearance placement.
8. Narration quality and subtitle/audio alignment.
9. Video technical integrity, dimensions, duration, audio levels and full decode.
10. Thumbnail, title, description and platform metadata.
11. Successful export; publishing success only when provider confirmation exists.
12. Human review of the complete rendered video before publication.

Automated QA cannot certify factual truth, licence ownership, artistic quality, or human watchability by itself. A QA report must distinguish passed, failed, not configured, not checked, and blocked states.

## 10. Repository reconciliation and integration constraints

The following repository state was inspected on 2026-12-04:

- PR #17, head `a04478fa0c8d9ea9ce3ef3ffb881755085580429`, is an open draft based on PR #15's `feat/solo-stack-scene-relevance` line. It adds authorized public-media discovery, optional local image fallback, scene verification, final MP4 QA, and Docker/visual-pipeline workflows. Its own description explicitly excludes licence/attribution validation and general search-engine discovery. Its new workflows have not run on that PR head, and no generated MP4/runtime QA evidence is recorded there.
- PR #15 is an open draft on `feat/solo-stack-scene-relevance`, head `20fffd049150498fcb9b7cc429aea62dd4aba604`. It contains narration-to-visual relevance and earlier render corrections, but its own description says current-head CI and a post-fix production render remain unverified.
- PR #16 is an open draft on `feat/solo-stack-colab-drive-persistence`, head `2484d984ca2f355056208c7368a1aec44e98d286`. It preserves Drive-backed paths and pins source, but GitHub currently reports it non-mergeable. Its notebook launches the WebUI in Colab, which conflicts with this v1 runtime boundary.
- PRs #8–#12 are closed and unmerged. They contain earlier presenter, local asset/evidence ledger, product-page capture, voice and presenter-quality work. These features are not present as a simple descendant of PR #17. Their histories are substantially divergent; they must be reviewed and selectively ported rather than merged wholesale.
- The inspected PR #17 branch does not contain the earlier `solo_stack_assets.py`, `solo_stack_presenter.py`, or `solo_stack_director.py` modules.
- The `v0/solo-stack-phase-2-rights-aware-retrieval` branch is also divergent from PR #17 and is not a safe drop-in integration base.

Do not merge, rebase, reset, retarget, or overwrite any existing branch as part of this baseline. Preserve all open PRs and historical branches. The integration branch must selectively port the required capabilities with regression tests and explicit compatibility checks.

## 11. Implementation sequence

1. **Integration inventory and architecture:** map the current production code, open PRs, closed unmerged feature branches, Colab notebook, config paths, storage paths, provider selection and existing UI. Record exact source SHAs.
2. **Independent runtime boundary:** separate setup/staging from production execution. Preserve Drive-backed persistent data where useful, but do not launch production WebUI or render jobs from Colab. Keep deployment host selection/provisioning separate from source-code integration.
3. **Evidence and product research:** selectively integrate the prior asset/evidence foundation; add product resolution, official-source research, dated pricing/plan claims, conflict handling and no-fabrication script constraints.
4. **Authentic visual and rights-aware media:** integrate official product visuals and operator recordings; add source/license/attribution records and a fail-closed rights gate for third-party B-roll.
5. **Presenter and narration:** selectively port the consistent presenter identity, hook/verdict/CTA placement, stable voice and expressive narration; do not build multiple presenter identities.
6. **Editing and publishing controls:** templates, scene controls, thumbnail/metadata, platform export and explicit publishing confirmation.
7. **Quality gates:** unit/integration tests, exact-commit CI, containerized production-path render, asset/evidence inspection, complete human review, and independent reviewer/fresh-tester requests.
8. **Production acceptance:** only after Builder-resolvable corrections are complete and independent evidence is returned.

## 12. Status vocabulary

Use these terms precisely:
- **Implemented:** code exists.
- **Tested:** a named test or execution ran against an exact commit and its result is recorded.
- **Independently verified:** a separate reviewer/tester examined the exact commit and evidence.
- **Accepted:** the Project Director explicitly accepted the evidence.
- **Blocked:** a required dependency or decision prevents progress.
- **Not run / not checked:** no evidence exists; do not imply success.

No merge, production-clearance, release-readiness, or acceptance claim follows from this document.
