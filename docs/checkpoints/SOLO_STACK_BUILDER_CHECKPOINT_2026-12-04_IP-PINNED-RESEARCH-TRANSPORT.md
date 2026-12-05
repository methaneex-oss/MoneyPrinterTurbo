# Solo Stack Builder Checkpoint — IP-Pinned Research Transport

**Repository:** `methaneex-oss/MoneyPrinterTurbo`  
**Builder branch:** `feat/solo-stack-verified-production-v1-20261204`  
**PR:** [#19](https://github.com/methaneex-oss/MoneyPrinterTurbo/pull/19)  
**PR base:** `feat/solo-stack-visual-intelligence`  
**Exact code HEAD before this checkpoint file:** `655e0235084a2e252a3f459ff6005d7e58ce17e2`  
**Status:** Builder implementation in progress. Not complete, independently verified or accepted.

## Bounded objective: close the DNS-rebinding gap

The previous implementation performed DNS preflight but allowed Requests to resolve the hostname again at connect time. That was not sufficient to claim DNS-rebinding resistance. The research transport has now been changed:

- `_resolve_public_addresses` resolves a hostname once, returns the concrete addresses, and rejects the entire answer set if any address is not globally routable.
- Every production request now uses a custom Requests adapter whose urllib3 connection pool connects to one of those exact IP addresses. The original hostname is not resolved again by the transport.
- HTTPS connections preserve the original hostname as TLS SNI (`server_hostname`) and certificate hostname validation (`assert_hostname`); the HTTP Host header also remains the original hostname. Non-default ports and bracketed IPv6 Host headers are handled.
- Environment proxies are disabled for pinned sessions, and the adapter rejects proxy configuration rather than silently routing around the pinned destination.
- Redirects remain manual and bounded. Every redirect is checked, resolved and pinned independently before it is requested. Official product research remains restricted to the resolved vendor domain.
- If one validated IP is unreachable, the client may try another IP from the same validated DNS answer set. It never falls back to hostname-based DNS resolution.
- Pinned connection pools are explicitly closed with their request sessions.
- The previous injected-session bypass has been removed. Real injected `requests.Session` objects also use pinned transport; tests mock the transport boundary instead of bypassing it.

## Dependency and test changes

- Declared `urllib3>=2.0,<3` in `pyproject.toml`, `requirements.txt` and `uv.lock`; the current lock already contains urllib3 2.8.0.
- Research regression file now contains 33 test methods, including checks for:
  - mixed/private DNS answer rejection and exact returned address capture;
  - IP-address connection pools retaining original TLS hostname and Host header;
  - IPv6 Host header formatting;
  - rejection of proxies and origin mismatches;
  - pinned pool cleanup;
  - default and injected real Requests sessions using the pinned adapter;
  - failover only across prevalidated addresses;
  - redirect validation and streamed response-size limits.

## Verification boundary

- Re-fetched the source, tests, dependency declarations and lock file from the exact branch.
- An isolated API compatibility smoke check in this environment passed for urllib3 IP-pool selection, original TLS hostname fields, IPv6 Host formatting and pool cleanup. That smoke check used the environment's Requests 2.32.5 / urllib3 2.7.0, **not** the repository's locked Requests 2.33.1 / urllib3 2.8.0 environment.
- The 33 repository tests have **not** been executed. Ruff, compileall and the complete test suite have **not** been run.
- GitHub Actions exposes no workflow run or status check for the current PR head. No CI pass is claimed.
- No live external TLS handshake test, Colab run, Docker build/start, independent-host UI session, production render or video review has occurred.
- No Independent Reviewer or Blind Fresh Tester evidence exists. No Project Director acceptance is claimed.

## Next Builder work

1. Run the exact locked dependency environment and the complete research test module; correct every failure.
2. Add structured-data extraction for JSON-LD and relevant metadata with strict source/region/currency provenance; do not treat structured markup as inherently trustworthy.
3. Improve source confidence, freshness and corroboration without blending vendor statements with independent commentary.
4. Add operator evidence approval and claim-to-script-to-scene traceability.
5. Continue authentic official visual download/inspection/selection, rights gates, editing controls, thumbnail/YouTube packaging and publishing quota checks.
6. Complete independent-host runtime and a production-like video render, then human editorial review.
7. Only after Builder-resolvable work and self-review are complete, request Independent Reviewer and Blind Fresh Tester evidence.

Continue on PR #19. Preserve PRs #15–#18 and historical branches. Do not merge, rebase, retarget, reset or discard divergent histories without a file-level integration review and explicit authority.
