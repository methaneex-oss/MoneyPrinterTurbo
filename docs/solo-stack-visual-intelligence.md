# Solo Stack visual intelligence (local vision verification)

The scene-order stock pipeline can optionally inspect actual video frames rather than trusting search tags alone.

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

When not configured, existing retrieval behaviour is preserved. This is intentional for backwards compatibility, not evidence that assets were vision-verified.

## Limits

- A vision model can assess visible scene relevance; it cannot prove copyright status, creator identity, date, or that a purported product demonstration is genuine.
- `authenticity_hint` is a visual appearance label only. Provenance must come from source metadata and independent source-page checks.
- The verifier currently covers downloaded video candidates in script-ordered stock selection. Image discovery, broad web retrieval, image candidate review, and render-level QA remain subsequent implementation milestones.
- Sampling three frames can miss brief actions or misleading edits. Review the final rendered video before publication.
