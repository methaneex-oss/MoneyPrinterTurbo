# Solo Stack Builder Checkpoint — Official Visual Candidate Downloads

**Repository:** `methaneex-oss/MoneyPrinterTurbo`  
**Builder branch:** `feat/solo-stack-verified-production-v1-20261204`  
**PR:** [#19](https://github.com/methaneex-oss/MoneyPrinterTurbo/pull/19)  
**PR base:** `feat/solo-stack-visual-intelligence`  
**Latest implementation HEAD before this checkpoint update:** `77ee6da45ed8ef5fcc2851436b3c1d14466d305b`  
**Status:** Builder implementation in progress. Not complete, independently verified or accepted.

## Official visual candidate pipeline

- Research-discovered official image candidates are now downloaded into the task's `solo_stack_assets/` review directory before the product research report is persisted.
- Download requests use the same public-address checks and IP-pinned transport as research pages. Redirects are manually validated and pinned.
- The downloader is bounded to eight candidates by default, with an absolute maximum of twelve.
- It accepts only PNG, JPEG and WebP raster content; SVG and other media types are blocked.
- Response bodies are limited to 8 MiB. Pillow verifies and decodes each image, checks the declared MIME type against the decoded format, rejects images smaller than 32×32, and rejects images above 40 million pixels before full pixel loading.
- Filenames are deterministic hashes of the source URL. The report stores relative local path, final URL, MIME type, decoded format, dimensions and content hash.
- Rights remain `unverified`; `rights_eligible_for_auto_use=false`. Downloading or decoding does not establish authenticity, licence or permission.
- The existing research UI now previews the local raster candidates and explicitly labels their rights status. The render pipeline does **not** automatically consume these candidates.

## Integration and tests authored

- `generate_script` invokes the downloader before writing `product_research.json`, so downloaded metadata is retained with the research record.
- Product-research test module: **46 test methods**, including successful raster download, SVG rejection, MIME mismatch rejection, private-address rejection, declared oversized-body rejection and streamed-body size enforcement.
- Task service test module: **83 test methods**, including the task-level downloader invocation and script evidence trace persistence.
- Pillow is constrained by `[tool.uv].override-dependencies` in `pyproject.toml`, declared in legacy `requirements.txt` and `requirements-security.txt`, and pinned in `uv.lock`. This is an intentional override because MoviePy 2.2.1 declares a conflicting Pillow upper bound; it is not a normal direct dependency entry.

## Verification boundary

- Re-fetched source, task integration, UI, tests and dependency declarations from the exact branch.
- An isolated Pillow 12.3.0 smoke check passed for PNG verification, dimensions and safe decoding. Repository lock uses Pillow 13.0.0; this is not execution of the repository module or tests.
- The 46 research tests and 83 task tests have **not** been executed. Ruff, compileall and the complete test suite have not been run.
- GitHub Actions exposes no workflow run or status check for this exact head. No CI pass is claimed.
- The WebUI has not been run interactively. No Colab run, Docker build/start, independent-host UI session, production render or video review has occurred.
- No Independent Reviewer or Blind Fresh Tester evidence exists. No Project Director acceptance is claimed.

## Next Builder work

1. Execute the exact locked dependency environment and full tests; fix failures.
2. Add authenticity/rights review and explicit operator selection before any official image can enter the timeline. Do not equate official-site hosting with permission to reuse.
3. Add source capture for genuine app screenshots and user screen recordings; preserve original provenance.
4. Complete template editing controls, thumbnail/YouTube packaging and publishing quota checks.
5. Complete independent-host runtime and a production-like video render, then human editorial review.
6. Only after Builder-resolvable work and self-review are complete, request Independent Reviewer and Blind Fresh Tester evidence.

Continue on PR #19. Preserve PRs #15–#18 and historical branches. Do not merge, rebase, retarget, reset or discard divergent histories without a file-level integration review and explicit authority.
