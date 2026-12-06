# Solo Stack Builder Checkpoint — Research Fetch Hardening

**Repository:** `methaneex-oss/MoneyPrinterTurbo`  
**Builder branch:** `feat/solo-stack-verified-production-v1-20261204`  
**PR:** [#19](https://github.com/methaneex-oss/MoneyPrinterTurbo/pull/19)  
**PR base:** `feat/solo-stack-visual-intelligence`  
**Code HEAD before this checkpoint file:** `45f2bd834a50e763b5a0d2e9251131a19d375e9a`  
**Status:** Builder implementation in progress. Not complete, independently verified or accepted.

## Work completed in this bounded objective

Updated `app/services/product_research.py`:

- Added DNS preflight for hostnames and IP literals. Any DNS answer that is not globally routable rejects the request.
- Rejected localhost, metadata, `.local`, `.internal` and `.test` hostnames, non-global IP literals and malformed ports.
- Replaced automatic redirect following with a bounded manual redirect loop. Every redirect is validated before the next request.
- Official product-page fetches remain restricted to the resolved vendor domain, including redirects.
- Secondary public research can follow a public redirect to another domain, but the destination must pass URL and DNS checks before it is requested.
- Streamed response bodies and enforced the configured byte limit even when Content-Length is absent.
- Routed the fixed DuckDuckGo search endpoint through the same bounded redirect-aware fetch path.
- Preserved HTML content-type checks, source timestamps, hashes and excerpts.

Added regression coverage in `test/services/test_product_research.py` for:

- DNS responses containing both public and private addresses;
- all-public DNS responses;
- local IPv4/IPv6 and local/internal/test hostnames;
- cross-domain official redirects;
- redirects to private IP addresses;
- declared and streamed oversized responses.

## Verification boundary

- Source and test files were re-fetched from the exact branch.
- GitHub reports **no Actions workflow runs and no commit status checks** for code HEAD `45f2bd834a50e763b5a0d2e9251131a19d375e9a`.
- The test suite, lint and runtime have **not** been executed.
- No Colab execution, Docker build/start, independent-host session, production render or video review has occurred.
- No Independent Reviewer or Blind Fresh Tester evidence exists.
- No Project Director acceptance is claimed.

## Important residual security limitation

The DNS preflight is not IP pinning: Requests performs its own hostname resolution when opening the socket. DNS rebinding is therefore not fully mitigated. Do not claim SSRF/security clearance. The next security objective is to pin the actual connection to a prevalidated public IP while preserving TLS SNI and hostname certificate verification, then test redirects and IPv4/IPv6 behavior against that transport.

## Next Builder work

1. Complete IP-pinned transport and regression tests; do not treat preflight DNS checks as equivalent.
2. Strengthen dynamic pricing extraction, structured data, currency/region handling, source confidence and freshness.
3. Add operator evidence approval and claim-to-script-to-scene traceability.
4. Download/decode authentic official visual candidates and add explicit operator selection before timeline integration.
5. Finish rights gates, editing controls, thumbnail/YouTube packaging and publishing quota checks.
6. Complete exact-head CI, Docker runtime, production-like render and human editorial review.
7. Only after Builder-resolvable work and self-review are complete, request Independent Reviewer and Blind Fresh Tester evidence.

Preserve PRs #15–#18 and all historical branches. Continue on PR #19. Do not merge, rebase, retarget, reset or discard divergent histories without a file-level integration review and explicit authority.
