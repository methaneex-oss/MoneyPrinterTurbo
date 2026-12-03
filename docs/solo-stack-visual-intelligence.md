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
