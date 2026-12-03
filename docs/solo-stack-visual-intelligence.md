# Solo Stack visual intelligence (local vision verification)

The material pipeline supports a `free_multi` stock mode that searches every configured Pexels, Pixabay, and Coverr provider for each scene and combines the candidates into one edit. Missing provider keys are skipped; a failing provider does not suppress results from the others. This mode does not call paid video/image generation services or perform unrestricted public-web scraping. The pipeline can optionally inspect actual video frames rather than trusting search tags alone. The capability is topic-agnostic: it evaluates the requested scene, not whether the subject is AI. It is intended for Solo Stack's broad practical-education coverage, including software and apps, freelancing, business operations, finance education, careers, productivity, marketing, design, science, lifestyle, and other subjects.

## Configure a local vision model

No paid provider is called. Run an OpenAI-compatible local vision endpoint (for example Ollama with a vision-capable model) and set these environment variables in the Colab runtime before starting the app:

```bash
export SOLO_STACK_VISION_VERIFY=1
export SOLO_STACK_VISION_BASE_URL=http://localhost:11434/v1
export SOLO_STACK_VISION_API_KEY=ollama
export SOLO_STACK_VISION_MODEL=llava
```

Use a model that supports image inputs through the OpenAI-compatible chat-completions API. The model name above is an example; install and configure the model separately. For a remote local endpoint, use its reachable URL. Do not put credentials in the notebook or commit them.

When enabled, three frames are sampled from each downloaded stock candidate. The model returns a scene-match score and a conservative visual-type hint. Candidates are rejected unless the model explicitly marks the scene as matching and reaches the configured confidence threshold (0.65). If the endpoint is unavailable or returns malformed output, verification fails closed: the candidate is not accepted. The task may consequently finish with insufficient footage; that is preferable to silently filling the timeline with unrelated visuals.

Generated-image providers are different: because each request may consume credits, the pipeline now refuses to make the first generated-image request unless scene verification is configured. The `free_multi` mode intentionally excludes these providers. It does not make AI-generated visuals available for free; a local image-generation model or explicitly authorized paid provider would require a separate integration. Select a stock-video source when no compatible vision endpoint is available. Stock retrieval retains its backwards-compatible opt-in verification behaviour; when it is not configured, stock assets are not vision-verified and must be reviewed before publication.

## Limits

- A vision model can assess visible scene relevance; it cannot prove copyright status, creator identity, date, or that a purported product demonstration is genuine.
- `authenticity_hint` is a visual appearance label only. Provenance must come from source metadata and independent source-page checks.
- The verifier currently covers downloaded stock-video candidates in both script-ordered and standard stock-selection paths, plus generated still images from the OpenAI-compatible image source before those images are rendered into clips. Image discovery, broader web retrieval, official product/demo capture, and render-level QA remain subsequent implementation milestones.
- Sampling three frames can miss brief actions or misleading edits. Review the final rendered video before publication.


## Authorized web media discovery

Enable the additional public/curated discovery path in `config.toml`:

```toml
[app]
web_media_discovery_enabled = true
official_media_pages = [
  "https://www.example-product.com/product/demo",
]
official_media_domains = [
  "www.example-product.com",
  "media.example-product.com",
]
```

The Commons API search discovers public video files and uses the API-provided
dimensions and duration to filter candidates. Official-page extraction is
intentionally constrained: the operator supplies HTTPS product/demo page URLs,
the page host must be allowlisted (or is treated as the only allowed host when
the domain list is empty), and extracted MP4 media must be hosted on the page
host or an explicitly allowlisted media host. It does not crawl arbitrary sites,
bypass access controls, or download from arbitrary embedded platforms. Official
demonstrations hosted only on YouTube/Vimeo embeds are not downloaded by this
path.

This is API-based discovery plus curated official-page extraction, not a general
search-engine crawler. The user-requested licence/attribution validation is
intentionally excluded from this change; therefore discovered assets must not
be assumed cleared for reuse or publication.

## Local SDXL fallback for missing stock scenes

The `free_multi` source can optionally generate a still image locally when stock
search produces no accepted candidate for a narration scene. This is not a paid
API fallback. It is restricted to a loopback OpenAI-compatible image endpoint,
such as the repository's optional SDXL server on Colab.

Configure the existing image endpoint settings in `config.toml`:

```toml
[app]
openai_image_base_url = "http://127.0.0.1:7861/v1"
openai_image_model = "SG161222/RealVisXL_V5.0_Lightning"
```

Set `SOLO_STACK_LOCAL_IMAGE_FALLBACK=1` in the runtime. The image fallback refuses
non-loopback endpoints. It also requires the scene verifier to be configured and
will verify each generated image against its exact missing narration scene before
rendering it as a clip. A mismatch or verifier outage stops fallback generation.
The stock path remains available when this option is disabled.

## Final MP4 technical QA

Every rendered output is now probed before it is marked complete. The QA report
records the MP4 container, video/audio streams and codecs, duration, resolution,
and subtitle cue count/timeline bounds. Missing audio/video, incorrect dimensions,
duration outside tolerance, malformed subtitle timing, or subtitle cues extending
past the video fail the render task. Reports are persisted in `script.json` as
`final_video_qa`.

These checks are deterministic technical checks, not a substitute for listening
to the narration, reviewing every transition, confirming exact subtitle-to-speech
alignment, or watching the video for editorial relevance. Scene-level visual
verification remains the mechanism for checking each acquired candidate against
its source narration scene when the vision verifier is configured.

## Scope still requiring implementation

General search-engine crawling and automatic discovery of official pages are not
implemented. The current implementation queries the Commons media API and
extracts direct MP4 files only from operator-configured official product/demo
pages. Official demonstrations available only as third-party embeds are not
downloaded. The local
SDXL fallback and final MP4 technical QA are implemented separately from that
work. No licence or attribution validation is added in this scope.
