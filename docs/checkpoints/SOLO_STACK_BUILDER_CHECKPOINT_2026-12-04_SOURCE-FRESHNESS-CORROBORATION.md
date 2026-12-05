# Solo Stack Builder Checkpoint — Source Freshness and Corroboration

**Repository:** `methaneex-oss/MoneyPrinterTurbo`  
**Builder branch:** `feat/solo-stack-verified-production-v1-20261204`  
**PR:** [#19](https://github.com/methaneex-oss/MoneyPrinterTurbo/pull/19)  
**PR base:** `feat/solo-stack-visual-intelligence`  
**Exact code HEAD before this checkpoint file:** `9ca1fdc9618dbaa0fbda59e9d7d2559b221a0e1c`  
**Status:** Builder implementation in progress. Not complete, independently verified or accepted.

## Research evidence changes

### Source publication freshness

- Captures explicit publication and modification dates from supported article/DC meta tags.
- Also reads `datePublished` and `dateModified` from JSON-LD.
- Normalizes recognized ISO dates to UTC and records source age in days.
- Freshness states are `within_90_days`, `within_365_days`, `older_than_365_days`, `future_dated` and `unknown`.
- Missing or unparseable dates remain unknown; the system does not infer freshness from the fetch/check date.
- Sources are assigned a conservative role: `vendor_primary` for official vendor pages and `external_secondary` for external pages. This is a source role, not a trust score.
- Every extracted evidence claim carries source role, freshness state and the best recognized publication/modification date into the prompt context.

### Cross-domain topic claim repetition

- Topic claims are grouped only when their normalized text is an exact match (case/punctuation normalized).
- A repeated claim is marked `repeated_across_domains` only when the exact normalized wording appears on at least two distinct registrable domains.
- Otherwise it remains `single_domain_claim`.
- The corroborating domains and count are preserved in evidence context.
- Paraphrased claims are deliberately not treated as corroborated; the report warns when no exact cross-domain repeat exists.
- This is conservative textual repetition detection, **not semantic corroboration or proof of source independence**.

## Regression coverage authored

The product-research test module now contains **38 test methods**, including publication-date parsing, JSON-LD date extraction, freshness classification, source-role classification and exact cross-domain repetition detection.

## Verification boundary

- Re-fetched source, tests and branch state from GitHub.
- Isolated copied-logic smoke checks passed for date normalization/freshness classification and exact cross-domain repetition. These checks are not execution of the repository module or its test suite.
- The 38 repository tests have **not** been executed. Ruff, compileall and the complete test suite have not been run.
- GitHub Actions exposes no workflow run or status check for this exact head. No CI pass is claimed.
- No live external TLS handshake test, Colab run, Docker build/start, independent-host UI session, production render or video review has occurred.
- No Independent Reviewer or Blind Fresh Tester evidence exists. No Project Director acceptance is claimed.

## Next Builder work

1. Execute the full research test module and locked dependency environment; correct all failures.
2. Expand structured extraction to other formats only where source provenance is retained.
3. Improve claim-to-source corroboration beyond exact text repetition, without falsely merging paraphrases or treating domains as independent organizations.
4. Add operator evidence approval and claim-to-script-to-scene traceability.
5. Continue authentic official visual download/inspection/selection, rights gates, editing controls, thumbnail/YouTube packaging and publishing quota checks.
6. Complete independent-host runtime and a production-like video render, then human editorial review.
7. Only after Builder-resolvable work and self-review are complete, request Independent Reviewer and Blind Fresh Tester evidence.

Continue on PR #19. Preserve PRs #15–#18 and historical branches. Do not merge, rebase, retarget, reset or discard divergent histories without a file-level integration review and explicit authority.
