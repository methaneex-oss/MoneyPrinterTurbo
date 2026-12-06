# Solo Stack Builder Checkpoint — Research Provenance and Exact Repetition

**Repository:** `methaneex-oss/MoneyPrinterTurbo`  
**Builder branch:** `feat/solo-stack-verified-production-v1-20261204`  
**PR:** [#19](https://github.com/methaneex-oss/MoneyPrinterTurbo/pull/19)  
**PR base:** `feat/solo-stack-visual-intelligence`  
**Exact code HEAD before this checkpoint file:** `126561f74dde88132f6771e3a3c01bbb3a2bcb4b`  
**Status:** Builder implementation in progress. Not complete, independently verified or accepted.

## Source provenance

- Captures publication/modification dates from article/DC metadata and JSON-LD `datePublished`/`dateModified`.
- Normalizes recognized ISO dates and computes source age from the publication/modification date, not the current fetch time.
- Freshness states: `within_90_days`, `within_365_days`, `older_than_365_days`, `future_dated`, `unknown`.
- Unknown or unparseable dates remain unknown.
- Source roles are `vendor_primary` for official vendor pages and `external_secondary` for external sources. These are provenance categories, not trust scores.
- Each pricing, limit, feature and topic evidence claim carries source role, freshness status and best recognized publication/modification date into the script prompt context.

## Topic claim repetition

- Claims are normalized only for case and punctuation, then compared by exact normalized text.
- A claim is marked `repeated_across_domains` only when the exact normalized wording appears on at least two distinct registrable domains.
- Other claims remain `single_domain_claim`.
- The count and domains are passed into prompt context.
- Paraphrases are not automatically treated as corroborated. Distinct domains do not prove separate ownership or organizational independence.

## Regression coverage authored

The product-research test module now contains **39 test methods**, including source date parsing, JSON-LD date extraction, freshness classification, source-role classification, exact cross-domain repetition, and prompt-context preservation.

## Verification boundary

- Re-fetched source, tests and branch state from GitHub.
- Isolated copied-logic smoke checks passed for date normalization/freshness classification and exact cross-domain repetition. These checks are not execution of the repository module or its test suite.
- The 39 repository tests have **not** been executed. Ruff, compileall and the complete test suite have not been run.
- GitHub Actions exposes no workflow run or status check for this exact head. No CI pass is claimed.
- No live external TLS handshake test, Colab run, Docker build/start, independent-host UI session, production render or video review has occurred.
- No Independent Reviewer or Blind Fresh Tester evidence exists. No Project Director acceptance is claimed.

## Next Builder work

1. Execute the full research test module and locked dependency environment; correct all failures.
2. Expand structured extraction to other formats only where provenance is retained.
3. Improve claim-to-source corroboration beyond exact textual repetition, without falsely merging paraphrases or treating domains as independent organizations.
4. Add operator evidence approval and claim-to-script-to-scene traceability.
5. Continue authentic official visual download/inspection/selection, rights gates, editing controls, thumbnail/YouTube packaging and publishing quota checks.
6. Complete independent-host runtime and a production-like video render, then human editorial review.
7. Only after Builder-resolvable work and self-review are complete, request Independent Reviewer and Blind Fresh Tester evidence.

Continue on PR #19. Preserve PRs #15–#18 and historical branches. Do not merge, rebase, retarget, reset or discard divergent histories without a file-level integration review and explicit authority.
