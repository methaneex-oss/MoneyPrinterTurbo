# Solo Stack visual intelligence and final-video QA

The `free_multi` source searches configured Pexels, Pixabay, and Coverr providers. It can also query two public media indexes (Wikimedia Commons and the Internet Archive) and inspect operator-configured official product/demo pages for direct MP4 media. Missing provider keys are skipped; a failing source does not suppress results from other sources. No arbitrary website crawling, access-control bypass, or third-party embed downloading is performed.

The pipeline is topic-agnostic. It compares actual video frames with the exact narration scene rather than trusting search tags. It is intended for Solo Stack's broad practical-education coverage, including software and apps, freelancing, business operations, finance education, careers, productivity, marketing, design, science, lifestyle, and other subjects.

## Configure a local vision model

Use an OpenAI-compatible local vision endpoint (for example Ollama with a vision-capable model), or the zero-priced but rate-limited OpenRouter Nemotron free route. The Colab notebook prefers local LLaVA when its optional GPU setup succeeds; otherwise it uses the free OpenRouter model when an OpenRouter key is already present in the saved configuration. Set the matching environment variables before starting the app:

```bash
export SOLO_STACK_VISION_VERIFY=1
export SOLO_STACK_VISION_BASE_URL=http://localhost:11434/v1
export SOLO_STACK_VISION_API_KEY=ollama
export SOLO_STACK_VISION_MODEL=llava
```

Use a model that supports image inputs through the OpenAI-compatible chat-completions API. The model name above is an example; install and configure the model separately. Do not put credentials in the notebook or commit them.

For the free OpenRouter option, use `SOLO_STACK_VISION_BASE_URL=https://openrouter.ai/api/v1`,
`SOLO_STACK_VISION_MODEL=nvidia/nemotron-3.5-super-vl:free`, and the existing
OpenRouter key as `SOLO_STACK_VISION_API_KEY`. OpenRouter currently lists this
model as zero-priced for input/output, but free endpoints are rate-limited. If
the endpoint refuses or rate-limits a verification request, the verifier fails
closed rather than accepting unverified footage.

When enabled, three frames are sampled from each downloaded stock candidate. The model returns a scene-match score and a conservative visual-type hint. Candidates are rejected unless the model explicitly marks the scene as matching and reaches the configured confidence threshold (0.65). If the endpoint is unavailable or returns malformed output, verification fails closed. Stock retrieval retains backwards-compatible opt-in verification; when verification is not configured, acquired stock footage is not vision-verified and must be reviewed before publication.

Hosted image-generation providers may consume credits. This local SDXL fallback makes no remote image-generation request, and it still refuses to generate unless scene verification is configured. The `free_multi` mode intentionally excludes paid generation providers.

## Authorized web-media discovery

Enable the public/curated discovery path in `config.toml`:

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

The Wikimedia Commons API and Internet Archive Advanced Search API are queried for public video media. Candidates must have usable duration and dimension metadata and match the selected aspect ratio. Official-page extraction is constrained to operator-configured HTTPS URLs. The page host must be allowlisted (or is treated as the only allowed host when the domain list is empty); extracted MP4 media must be hosted on that page host or an explicitly allowlisted media host. Duration and dimensions must come from actual page metadata; the extractor does not invent them.

This is public API discovery plus curated official-page extraction, not unrestricted search-engine crawling. Official demonstrations available only through YouTube/Vimeo embeds are not downloaded by this path. No access controls are bypassed.

Licence and attribution validation is intentionally excluded from this scope. Discovered assets must not be assumed cleared for reuse or publication.

## Local SDXL fallback for missing stock scenes

The `free_multi` source can optionally generate a still image locally when stock search produces no accepted candidate for a narration scene or does not cover enough duration. This is not a paid API fallback. It is restricted to a loopback OpenAI-compatible image endpoint, such as the repository's optional SDXL server on Colab.

Configure the existing image endpoint settings in `config.toml`:

```toml
[app]
openai_image_base_url = "http://127.0.0.1:7861/v1"
openai_image_model = "SG161222/RealVisXL_V5.0_Lightning"
```

Set `SOLO_STACK_LOCAL_IMAGE_FALLBACK=1` in the runtime. The fallback refuses non-loopback endpoints. It requires the scene verifier to be configured and checks each generated image against its exact missing narration scene before rendering it as a clip. A mismatch or verifier outage stops fallback generation. The stock path remains available when this option is disabled.

## Final edited-timeline visual verification

During video assembly, the renderer writes `combined-N.mp4.timeline.json`. It records the actual post-transition clip order, each clip's source file, narration scene label, and exact output start/end boundaries. The manifest is clipped to the visual timeline duration and is removed before a retry so stale metadata cannot certify a later render.

When enabled, five frames are sampled from every labelled final-timeline segment and compared with that segment's narration scene. The expected narration-scene list is persisted at retrieval time and compared with the actual edited timeline; a missing scene, mismatch, or verifier failure rejects the render. This check is in addition to checking downloaded candidates; it examines the edited output rather than assuming that the original source checks guarantee the final composition.

Set `SOLO_STACK_REQUIRE_FINAL_SCENE_QA=1` to make final scene verification mandatory. Without that flag, the QA report records whether final scene verification was checked, not configured, or unavailable.

## Speech/subtitle synchronization

Final MP4 QA checks subtitle cue ordering and timeline bounds. For speech-level validation, it can also run local Faster-Whisper against the narration audio and compare recognized words and word timestamps with the SRT captions.

The ASR model must already be present on disk; the pipeline uses `local_files_only=True` and does not download a model or call a cloud transcription API during video generation. Configure:

```bash
export SOLO_STACK_ASR_MODEL_PATH=/content/drive/MyDrive/MoneyPrinterTurbo/models/faster-whisper-base
export SOLO_STACK_REQUIRE_ASR_ALIGNMENT=1
```

The local model directory must contain a Faster-Whisper-compatible model. The QA report records caption-word coverage and timing-match rate. Low text coverage or poor timing match fails the render. If strict mode is off and no local model is configured, the report explicitly records `not_configured`; it does not claim speech synchronization was verified.

## Final MP4 technical QA

Every rendered output is probed before it is marked complete. The report records the MP4 container, full FFmpeg decode result, video/audio streams and codecs, duration, resolution, audio/video stream-duration consistency, audio mean/peak levels (rejecting silence and clipping), subtitle cue count/timeline bounds, optional local ASR alignment, and final scene-timeline verification. Missing audio/video, decode errors, incorrect dimensions, duration outside tolerance, malformed subtitle timing, or subtitle cues extending past the video fail the render. Reports are persisted in `script.json` as `final_video_qa`.

Transition effects are included in the final-timeline frame samples, but this automated check does not grade the artistic smoothness of every transition. A final human watch-through remains necessary before publication.

## Verification boundaries

- A vision model can assess visible scene relevance; it cannot prove copyright status, creator identity, date, or that a purported product demonstration is genuine.
- `authenticity_hint` is a visual appearance label only. It is not proof of provenance.
- The speech QA path requires a local ASR model. Visual QA can use local LLaVA or the configured zero-priced OpenRouter multimodal route. Their availability and runtime behaviour must be tested in the target Colab session.
- Licence and attribution validation remains excluded by explicit scope.
