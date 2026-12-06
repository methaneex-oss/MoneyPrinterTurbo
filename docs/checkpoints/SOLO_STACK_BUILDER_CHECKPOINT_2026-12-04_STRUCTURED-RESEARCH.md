# Solo Stack Builder Checkpoint — Pinned Transport and Structured Research

**Repository:** `methaneex-oss/MoneyPrinterTurbo`  
**Builder branch:** `feat/solo-stack-verified-production-v1-20261204`  
**PR:** [#19](https://github.com/methaneex-oss/MoneyPrinterTurbo/pull/19)  
**PR base:** `feat/solo-stack-visual-intelligence`  
**Exact code HEAD before this checkpoint file:** `572b611607afb7206cf52342cfe9f918be00cb3f`  
**Status:** Builder implementation in progress. Not complete, independently verified or accepted.

## 1. IP-pinned research transport

- Hostnames are resolved once; the complete address set is rejected if any answer is non-global.
- Every production request uses a custom Requests adapter and urllib3 connection pool bound to an exact prevalidated IP.
- HTTPS retains the original hostname for TLS SNI and certificate hostname verification. The HTTP Host header retains the original hostname, including IPv6 bracket formatting and non-default ports.
- Environment proxies are disabled. The adapter rejects proxy routing and origin mismatches.
- Redirects are manual and bounded; each destination is separately checked, resolved and pinned. Official vendor research cannot leave the resolved vendor domain.
- Failover is limited to the validated IP set; there is no fallback to hostname-based DNS resolution.
- Pinned pools are closed with their request sessions.
- Removed the fake-session bypass. Production and injected real Requests sessions use pinned transport; tests mock the transport boundary.
- Declared `urllib3>=2.0,<3` in pyproject, legacy requirements and uv lock.

## 2. Structured product research

- The HTML parser now captures only `application/ld+json` script blocks while continuing to exclude script contents from visible-page text.
- Malformed JSON-LD is ignored and counted; product research surfaces a warning rather than silently pretending the structured block was valid.
- Bounded iterative traversal processes up to 5,000 JSON-LD object nodes per parsed page.
- Extracts explicit `Offer`, `AggregateOffer`, `UnitPriceSpecification` and `PriceSpecification` price claims, including aggregate low/high ranges.
- Carries plan label, billing cadence, price-valid-until date, explicit currency code, and explicitly declared country/region where recognized.
- JSON-LD currency codes outside the current visible-text currency allowlist are retained as `explicit_code_unverified`; the system does not claim that the code was independently validated.
- Extracts `featureList` entries as vendor claims.
- Evidence records identify `evidence_method=json_ld`; prompt context preserves the method, source URL and checked date. Structured markup remains untrusted vendor-supplied evidence, not independent corroboration.

## 3. Regression coverage authored

The product-research test module now contains **35 test methods**, including JSON-LD script isolation, malformed JSON-LD reporting, Offer/AggregateOffer pricing, price ranges, currency and region provenance, plus the transport boundary cases recorded in the previous checkpoint.

## 4. Verification boundary

- Re-fetched source, tests, pyproject, requirements and uv lock from the exact branch.
- Isolated API/logic smoke snippets in this environment passed for IP-pinned urllib3 pool selection, original TLS hostname fields, IPv6 Host formatting, pool cleanup, JSON-LD parsing, invalid-block counting, script isolation, Offer/AggregateOffer extraction, currency and region metadata. These snippets exercised copied logic/API shapes; they are **not** execution of the repository module or its test suite.
- The 35 repository test methods have **not** been executed. Ruff, compileall and the complete test suite have not been run.
- GitHub Actions exposes no workflow run or status check for this exact head. No CI pass is claimed.
- No live external TLS handshake test, Colab run, Docker build/start, independent-host UI session, production render or video review has occurred.
- No Independent Reviewer or Blind Fresh Tester evidence exists. No Project Director acceptance is claimed.

## 5. Next Builder work

1. Execute the full test module and locked environment; correct all failures.
2. Expand structured extraction to additional schema forms and relevant microdata only where provenance can be preserved.
3. Improve source confidence, freshness and corroboration without blending vendor statements with independent commentary.
4. Add operator evidence approval and claim-to-script-to-scene traceability.
5. Continue authentic official visual download/inspection/selection, rights gates, editing controls, thumbnail/YouTube packaging and publishing quota checks.
6. Complete independent-host runtime and a production-like video render, then human editorial review.
7. Only after Builder-resolvable work and self-review are complete, request Independent Reviewer and Blind Fresh Tester evidence.

Continue on PR #19. Preserve PRs #15–#18 and historical branches. Do not merge, rebase, retarget, reset or discard divergent histories without a file-level integration review and explicit authority.
