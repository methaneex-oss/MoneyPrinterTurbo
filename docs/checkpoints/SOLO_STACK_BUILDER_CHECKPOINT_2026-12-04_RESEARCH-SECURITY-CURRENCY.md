# Solo Stack Builder Checkpoint — Research Security and Currency Provenance

**Repository:** `methaneex-oss/MoneyPrinterTurbo`  
**Builder branch:** `feat/solo-stack-verified-production-v1-20261204`  
**PR:** [#19](https://github.com/methaneex-oss/MoneyPrinterTurbo/pull/19)  
**PR base:** `feat/solo-stack-visual-intelligence`  
**Code HEAD before this checkpoint file:** `9363341dbd85a58f558202a5924759f871ad8a5d`  
**Status:** Builder implementation in progress. Not complete, independently verified or accepted.

## Builder changes

### Research network boundary

- Added DNS preflight for hostnames and IP literals; requests are rejected if any resolved address is not globally routable.
- Rejects localhost, metadata, `.local`, `.internal` and `.test` hosts, non-global IP literals and malformed ports.
- Replaced automatic redirects with a bounded manual redirect loop. Every destination is checked before it is requested.
- Official product research remains on the resolved vendor domain across redirects.
- Public secondary-source retrieval can follow redirects to other public domains only after destination validation.
- Streams page bodies and enforces the configured byte limit even if Content-Length is absent.
- The fixed DuckDuckGo search endpoint uses the same bounded redirect-aware fetch path.

**Security residual:** DNS preflight is not IP pinning. Requests may resolve the hostname again when opening the socket; DNS rebinding is not fully mitigated. The actual connection must still be pinned to a validated IP while preserving TLS SNI and certificate hostname verification. No security clearance is claimed.

### Currency and region provenance

- Expanded price extraction to common currency symbols and ISO codes, including NGN/₦, INR/₹, USD, EUR, GBP, CAD, AUD, NZD, SGD and others.
- Supports currency codes both before and after the numeric amount.
- Adds explicit currency code, currency status and explicitly stated region context to pricing evidence.
- Does not interpret ambiguous symbols such as bare `$` or `¥` as a specific currency.
- Pricing prompt context now carries currency/region metadata and instructs the model not to silently convert or infer missing currency/region.
- Conflict detection groups pricing claims by plan, billing cadence, currency and region so legitimate localized variants are not automatically misreported as conflicts.

### Regression tests authored

- Private/mixed DNS answer rejection and all-public DNS acceptance.
- Local IPv4/IPv6 and local/internal/test hostname rejection.
- Cross-domain official redirect and private-IP redirect rejection before following.
- Declared and streamed body size enforcement.
- Explicit currency prefixes/codes/symbols, ambiguous symbols, region context, trailing currency codes and currency-aware conflict grouping.

## Verification boundary

- Exact branch and PR head verified before this checkpoint: `9363341dbd85a58f558202a5924759f871ad8a5d`.
- GitHub reports no Actions runs or commit status checks for the exact code head.
- Tests and lint have not been executed. No local test result is claimed.
- No Colab execution, Docker build/start, independent-host session, production render, human video review, independent review or Project Director acceptance has occurred.

## Next Builder work

1. Implement IP-pinned HTTP(S) transport with preserved TLS SNI and certificate verification; test IPv4, IPv6 and redirects.
2. Improve dynamic pricing/structured-data extraction, source confidence, freshness and comprehensive regional plan discovery.
3. Add operator evidence approval and claim-to-script-to-scene traceability.
4. Download/decode authentic official visual candidates and support explicit operator selection before timeline integration.
5. Finish rights gates, manual editing, thumbnails, YouTube packaging and publishing quota checks.
6. Complete exact-head CI, Docker runtime, production-like render and human editorial review.
7. Request Independent Reviewer and Blind Fresh Tester only after Builder-resolvable work and self-review are complete.

Continue on PR #19. Preserve PRs #15–#18 and all historical branches. Do not merge, rebase, retarget, reset or discard divergent histories without a file-level integration review and explicit authority.
