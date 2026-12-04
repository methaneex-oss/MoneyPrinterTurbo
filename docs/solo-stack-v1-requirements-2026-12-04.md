# Solo Stack v1 — Product Requirements and Acceptance Baseline

**Status:** Project Director-approved requirements baseline  
**Date:** 2026-12-04  
**Repository:** `methaneex-oss/MoneyPrinterTurbo`  
**Implementation branch:** `feat/solo-stack-verified-production-v1-20261204`  
**Baseline parent:** `a04478fa0c8d9ea9ce3ef3ffb881755085580429`  
**Product:** MoneyPrinterTurbo, branded and configured for the Solo Stack channel

This document records the current approved product scope. It supersedes conflicting earlier first-video-only and presenter-free proposals for future work. Historical checkpoints and branches remain preserved; they are evidence, not current requirements where they conflict with this document.

## 1. Product definition

Solo Stack v1 is an AI-tools and software video-production workflow. The user supplies a tool name or topic. The system identifies the product, researches it deeply, verifies volatile facts against authoritative sources, prepares an evidence-grounded script, discovers authentic product visuals, incorporates user-supplied recordings and appropriately licensed B-roll, then edits and exports a publish-ready video through the existing MoneyPrinterTurbo interface.

The v1 content scope is AI tools and software. It is not a universal multi-niche content engine. Additional niches, multiple presenter identities and unrelated content categories are deferred until the channel is established.

The system should minimise required input without taking away manual control. A topic should be enough to start the workflow; the user must be able to inspect, edit, approve, replace or reject important research, script, media, presenter, voice, template and publishing choices.

## 2. Non-negotiable product principles

1. Accuracy and evidence take priority over speed.
2. Never fabricate product features, prices, plan limits, screenshots, source references, test results, first-hand experience or publishing outcomes.
3. Never claim that the channel owner personally tested a product unless the user supplies genuine test results or recordings supporting that claim.
4. Clearly distinguish verified facts, sourced vendor claims, independent reporting, user-provided test evidence, and unverified statements.
5. Prefer real product and software visuals. Never invent or synthesize a screenshot that purports to be an actual product interface.
6. Every volatile factual number must have a source and a checked date. Unverified or conflicting values must be visibly flagged and excluded from definitive narration unless explicitly qualified.
7. Preserve the existing MoneyPrinterTurbo interface and working functionality. Add capabilities without replacing or breaking established workflows.
8. Preserve user data, Google Drive data, configuration, repository history and approved milestones. No destructive resets, silent data migrations or unauthorized merges.
9. Free-only operation is required. Paid services and paid fallbacks must be blocked by policy, not merely discouraged in prompts or hidden behind defaults.
10. Evidence must precede completion claims. Distinguish implemented, unit-tested, integration-tested, CI-tested at an exact SHA, independently reviewed, production-rendered, visually inspected and accepted.

## 3. Runtime architecture

### 3.1 Google Colab: initialization only

Colab may be used to:
- prepare or validate the environment;
- install pinned dependencies and required runtime packages;
- configure safe references to provider credentials without printing or committing secrets;
- initialize or validate model assets and caches where supported;
- prepare persistent storage and verify Drive-backed data paths;
- run environment/preflight diagnostics;
- hand over configuration and assets to the independently running application.

Colab must not be the production host or the required lifetime of a production render. A production job must not depend on a Colab notebook tab, browser tab or Colab runtime remaining active.

### 3.2 Independent production runtime

The MoneyPrinterTurbo application and video-generation jobs must run in an independently running environment after initialization. The existing MoneyPrinterTurbo interface remains the user's production control surface.

The deployment provider, host location and exact handoff transport are not assumed by this requirements document. They must be selected based on actual supported infrastructure and verified persistence, compute, security and cost constraints. Do not silently substitute Colab-hosted production or invent an available server.

### 3.3 Persistence and handoff

Configuration, uploaded recordings, approved media, task state, generated outputs, provenance records and required model assets must survive the initialization/production handoff. Credentials must be stored securely and must never be printed in notebook output, logs, source control or task artifacts.

## 4. Research and product identification

Given a user-supplied topic or product name, the system must:
- resolve the product identity and canonical official website;
- distinguish similarly named products and flag ambiguity;
- retrieve official feature descriptions, plan names, prices, usage limits, restrictions and relevant availability information;
- use official product pages, pricing pages, documentation and release notes as primary evidence;
- use credible secondary sources where they add context, while preserving source type;
- record the exact source URL, retrieval/check timestamp, relevant extracted claim and product identity;
- preserve the difference between a vendor's claim and independently verified behaviour;
- detect conflicting, stale, missing or inaccessible evidence;
- avoid presenting an unverified number as fact.

Prices and plan limits are volatile. Each claim must carry its own provenance and checked date; a single generic date on the video is insufficient where facts were checked at different times. The script and on-screen cards must not silently detach a number from its evidence.

## 5. Evidence-grounded scripting and editorial integrity

The script must be generated from the research record, not from model assumptions. Claims should be traceable to one or more evidence records.

The workflow must not use first-person experiential language such as "I tested", "I found", "I used" or "in my experience" unless the user has supplied corresponding genuine test evidence. Without such evidence, scripts should accurately describe what the product vendor offers, what documentation says, and what remains unverified.

Scripts should be useful, clear, specific and engaging. YouTube-oriented structure must include:
- a compelling, accurate hook within the first 20 seconds;
- an open loop or question that is genuinely resolved by the ending;
- fast but intelligible pacing;
- a clear conclusion/verdict supported by the evidence;
- a useful call to action;
- a clear thumbnail concept that accurately represents the video.

No misleading clickbait, unsupported superlatives, fabricated comparisons or artificial urgency. The user must be able to edit and approve the script.

## 6. Image and visual discovery

Discover real, relevant assets including:
- official product logos and brand assets;
- genuine product screenshots and interface images;
- official pricing and feature-page visuals;
- relevant official demonstrations and product footage;
- user-provided screenshots and screen recordings;
- relevant supplementary visual assets.

Prefer official sources for product identity and product-interface imagery. Retain each asset's source URL, source type, retrieval date, and any applicable usage restrictions. A visual model may assess relevance but cannot prove authenticity or rights ownership.

Never generate or alter a visual in a way that presents a fictional interface as a real product screenshot. If an authentic screenshot is unavailable, use clearly labelled explanatory graphics or a clearly identified illustrative visual.

## 7. User recordings and licensed B-roll

The interface must accept user-owned screen recordings and video clips as production inputs. The editing workflow must support trimming, selecting segments, cropping/reframing, zooming into relevant interface areas, captions and alignment to the narration timeline.

Supplementary B-roll may be retrieved from suitable licensed or royalty-free sources. For each asset, retain:
- asset identifier and local file reference;
- source/provider and original source URL;
- creator/author where supplied;
- licence name and licence URL;
- attribution requirements and attribution text;
- retrieval date and any available usage restrictions.

A source URL alone is not licence clearance. If the licence or attribution status cannot be verified, mark the asset as uncleared and prevent it from being treated as automatically publish-cleared. Do not bypass access controls or download material from restricted embeds.

## 8. Presenter identity and placement

V1 uses one consistent Solo Stack presenter identity. The presenter must look recognisably the same across videos; identity consistency is more important than offering multiple presenter styles.

The presenter appears in three editorial sections:
1. the opening hook;
2. the verdict/conclusion;
3. the call to action.

During the main explanatory body, authentic product screens, supplied recordings, pricing cards, feature graphics and other relevant visual material take priority. The presenter must not obscure important software demonstrations.

The questionnaire's broad selection of multiple presenter styles is narrowed by the detailed requirement and correction: multiple presenter identities/styles are not a v1 deliverable. A reference asset or presenter-generation method must be confirmed from actual available project assets before implementation; do not invent a reference image or claim identity consistency without testing it.

## 9. Narration, captions and audio

Narration must sound natural and expressive, with context-appropriate emphasis, pauses, cadence and pronunciation of product names. The user must be able to choose/configure the available voice and review generated narration.

Captions must be readable, correctly timed to speech, positioned within platform-safe areas and checked against the final rendered audio. Audio QA must detect missing, silent, clipped or badly mismatched narration. Where speech recognition/alignment is not configured or cannot run, report that limitation rather than claiming synchronization has been verified.

## 10. Template-based editing and manual controls

Editing is template-based. Templates provide consistent Solo Stack branding, typography, layout, transitions, pacing and safe zones while allowing the user to select and adjust meaningful parameters.

Manual controls must cover, where applicable:
- script and scene order;
- selected evidence and claim wording;
- visual asset selection and replacement;
- user recording segments, trim points, crop and zoom;
- presenter inclusion/placement for the three designated sections;
- narration voice and delivery settings;
- caption styling and placement;
- template, transitions, graphics and pacing;
- aspect ratio, resolution, duration and export options;
- thumbnail and publishing metadata.

Automation may propose defaults but must not make irreversible or invisible editorial choices. Preserve the existing MoneyPrinterTurbo UI and integrate the controls into it without removing established functionality.

## 11. Output and publishing

Production and export are required. Publishing integrations are supported as optional, explicitly configured capabilities. No automatic publishing should occur without an explicit user action or clearly enabled user setting.

YouTube is the primary packaging target. The workflow must support a clear thumbnail and accurate title, description and metadata. Other platform-specific exports/integrations may remain optional and must not delay the core YouTube workflow.

Publishing status must reflect confirmed platform responses. A queued or ambiguous API response is not proof that a video was published.

## 12. Free-only and security policy

The runtime must enforce an allowlist of zero-priced providers/models and local services explicitly approved for v1. Paid providers, paid fallback routes, credit-consuming generation and paid upgrades must be disabled or rejected before a request is sent. A missing free provider or rate limit must produce a clear blocked state; it must never silently fall back to a paid route.

V1's initial allowlist is:
- LLM: official OpenRouter endpoint with model IDs ending in `:free`, or Ollama on a local/private network endpoint.
- OpenRouter routing: `provider.allow_fallbacks=false` and a zero-dollar prompt/completion `max_price` cap on requests. If no zero-priced provider is available, the request must fail.
- Visual QA: the OpenRouter free vision model `nvidia/nemotron-3.5-super-vl:free`, or a separately configured local/private Ollama vision model.
- Narration: Edge TTS preset voices only. Paid or unverified TTS providers are blocked before synthesis.
- Video/media: `free_multi`, Pexels, Pixabay, Coverr and user-local uploads. Paid AI video/image-generation providers are not selectable in the Solo Stack production UI.
- Music: bundled/preset, random local, user-uploaded or no background music. Paid AI music services are blocked.
- Publishing: YouTube and Instagram only through the supported free-plan integration path. TikTok and other paid-only destinations are blocked before outbound publishing requests.

This allowlist is a v1 operating constraint, not a claim that each provider will always be available. Free-tier quotas and service terms can change. Exhaustion, rate limiting or outages must stop or defer the operation; do not buy credits, enable a paid tier or route to a paid provider to complete the task.

Provider pricing and availability can change. The allowlist must be inspectable and tested. Secrets must be kept out of source control, notebook output, logs, diagnostics and generated reports.

## 13. Independent runtime implementation boundary

The approved architecture is documented in `docs/solo-stack-independent-runtime.md` and packaged in `docker-compose.solo-stack.yml`. The Colab notebook `docs/MoneyPrinterTurbo.ipynb` is an initializer-only workflow: it prepares Drive storage, installs dependencies, validates free-only settings, initializes the local ASR model and writes a handoff manifest. It must not launch the WebUI, ngrok or production renders.

The Docker runtime binds the existing WebUI to host loopback and stores `MPT_HOME` on a persistent host-mounted volume. Remote access must use a private tunnel/VPN; the unauthenticated WebUI must not be exposed directly to the public internet.

The host provider, host location and Drive synchronization method remain deployment decisions. The Compose definition is a portable deployment foundation, not proof that an independent host is provisioned or accepted.

## 14. Existing implementation: known foundations and gaps

The following are repository observations at the time this baseline was written, not acceptance claims:

- `webui/Main.py` contains the existing Streamlit WebUI, voice settings and local-material upload support.
- `app/services/llm.py` contains script generation and narration-grounded visual search-term generation, but this is not by itself an evidence-backed product research system.
- `app/services/material.py` and `app/services/task.py` contain media retrieval, local material and task/render workflow foundations.
- `app/services/web_media_discovery.py` supports public media indexes and operator-configured official product/demo pages. It is not yet a general official screenshot, logo and pricing-page evidence pipeline.
- `app/services/visual_verifier.py` assesses visual scene relevance; it does not prove asset authenticity, product identity or licensing.
- `app/services/video_qa.py` contains technical video and optional speech/caption QA foundations. It does not replace factual, rights or human editorial review.
- `app/services/upload_post.py` contains a publishing integration foundation; end-to-end account setup and successful publishing remain to be verified.
- `docs/solo-stack-visual-intelligence.md` explicitly excludes licence and attribution validation. This conflicts with the approved v1 requirement and must be addressed.
- The current visual-intelligence branch notebook installs and launches the WebUI from Colab. This conflicts with the approved Colab-initialization-only production architecture and must be redesigned without losing Drive persistence or the existing interface.
- PR #14 and PR #15 are open draft pull requests as of the live repository inspection on 2026-12-04. Neither is merged or accepted. PR #15's description records that its current head lacks fresh CI and end-to-end render evidence. Do not treat earlier test results as evidence for later commits.
- The visual-intelligence branch `a04478fa0c8d9ea9ce3ef3ffb881755085580429` is 268 commits ahead of `main`; it is 186 commits ahead and 17 commits behind the PR #15 head `20fffd049150498fcb9b7cc429aea62dd4aba604`. These histories are divergent. Do not merge, rebase, reset or discard either line of work without a reviewed integration plan.

## 14. Implementation order

Implementation must proceed in dependency order, with bounded changes and regression protection:

1. Reconcile repository histories, PR #14/#15, handoff checkpoint and notebook; identify the safest integration base and retain all unique fixes.
2. Establish the independent production-runtime and Colab initialization/handoff design while preserving Drive data and the existing WebUI.
3. Add the evidence/provenance data model and product identity/research pipeline.
4. Add official visual discovery and authenticity/provenance handling for logos, screenshots and pricing visuals.
5. Add B-roll licence/attribution records and clearance gates.
6. Integrate user recordings into narration-aware trimming, zoom, caption and scene editing.
7. Implement the consistent presenter identity and hook/verdict/CTA placement.
8. Implement narration and caption quality gates.
9. Complete template-based editing, manual controls, thumbnail and YouTube packaging.
10. Enforce free-only provider routing and fail-closed cost protection across all relevant paths.
11. Run unit, integration, regression, security/cost-policy and exact-commit CI checks.
12. Run a production-like end-to-end workflow only after the upgrade is complete and verified. Review the actual rendered video and evidence before acceptance.

The ordering may be adjusted only where code dependencies prove it necessary; do not expand scope.

## 15. Acceptance gates

A feature is not accepted solely because code or tests exist.

- **Research gate:** identifies a real product and produces dated, source-linked official feature/pricing/limit records; conflicts and missing values are surfaced.
- **Integrity gate:** rejects unsupported first-person testing claims and fabricated product facts/screenshots.
- **Visual gate:** provides authentic official visuals with provenance and rejects invented product UI.
- **Rights gate:** records licence and attribution evidence; uncleared B-roll is visibly blocked from cleared output.
- **Recording gate:** user footage can be imported, trimmed, reframed, zoomed, captioned and placed against the correct narration scenes.
- **Presenter gate:** the same approved identity is used in hook, verdict and CTA without obscuring product demonstrations.
- **Audio/caption gate:** narration is intelligible; captions are readable and speech-aligned, or the report explicitly records the unverified condition.
- **Editing gate:** selected template produces a coherent, branded video with usable manual controls.
- **Cost gate:** paid provider routes are blocked before outbound calls, including fallback and retry paths.
- **Runtime gate:** Colab is not required to remain active for production jobs; data and configuration persist through handoff.
- **Regression gate:** existing MoneyPrinterTurbo UI and established workflows remain functional.
- **Production gate:** exact-commit tests pass, a real user-selected topic is rendered, the actual output is inspected, and no unsupported claims of visual/audio quality are made.
- **Independent gate:** Independent Reviewer and Blind Fresh Tester inspect the exact candidate commit and report evidence before Project Director acceptance.

## 16. Explicitly out of scope for v1

- General multi-niche content production.
- Multiple presenter identities or a presenter-style catalogue.
- Unverified claims of personal testing.
- Fabricated software screenshots or synthetic UI represented as authentic.
- Paid APIs, paid fallbacks or credit-consuming services.
- Colab as the production host.
- Unrequested automatic publishing.
- Merging draft PRs or changing repository history without review and authorization.

## 17. Status at baseline creation

- Requirements captured from the user's completed questionnaire: **established**.
- Independent production runtime / Colab initialization boundary: **approved in principle**.
- Repository reconnaissance: **performed for relevant branches, PRs, checkpoint, notebook and service files**.
- Requirements document: **recorded on a dedicated feature branch**.
- Application implementation: **not yet changed by this requirements-baseline commit**.
- Automated tests for this documentation-only commit: **not applicable**.
- Independent review, production render and Project Director acceptance: **pending**.
