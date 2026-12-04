# Solo Stack independent production runtime

This is the persistent production runtime for Solo Stack. Google Colab is not used to serve the WebUI or execute video-generation jobs.

## Requirements

- A persistent Linux host or workstation with Docker Engine and the Docker Compose plugin.
- Sufficient CPU, memory, disk and FFmpeg-compatible resources for the chosen MoneyPrinterTurbo workflow.
- A persistent writable directory for configuration, uploaded media, caches, task state and generated videos.
- A browser on the operator's device to access the existing MoneyPrinterTurbo WebUI.

This file does not provision a cloud host or guarantee that a particular free hosting tier supports persistent video workloads.

## Start the existing WebUI

From the repository checkout at the exact source revision selected for deployment:

```bash
export MPT_DATA_DIR="$PWD/runtime"
docker compose -f docker-compose.solo-stack.yml up -d --build
docker compose -f docker-compose.solo-stack.yml ps
docker compose -f docker-compose.solo-stack.yml logs -f webui
```

Open `http://127.0.0.1:8501` on the host. The Compose service uses the existing `webui/Main.py`; it does not replace the MoneyPrinterTurbo interface.

The container sets `MPT_HOME=/var/lib/mpt` and mounts the host's `MPT_DATA_DIR` there. The persistent directory contains:

- `config.toml`
- `storage/` — uploaded materials, task state and generated outputs
- `model-cache/` — Hugging Face, Torch and Ollama caches
- `cache/` — application/runtime caches
- `resource/` — user-managed fonts and media resources as created by the application

The source checkout is mounted read-only inside the container. Runtime state is stored separately so rebuilding or replacing the source container does not erase production data.

## Use a prepared Google Drive data directory

The Colab initialization notebook prepares `MyDrive/MoneyPrinterTurbo` and writes an initialization manifest. It does not automatically connect a separate host to Google Drive.

To reuse that data, securely copy or sync the prepared directory to the production host's persistent `MPT_DATA_DIR`, preserving the directory structure and file permissions. Do not place provider secrets in a public repository or notebook output. The host must have exclusive write access while production tasks are running; avoid concurrent editing of the same configuration or task files through two mounted copies.

If the host already has a production `config.toml`, back it up and reconcile settings before importing another copy. Never overwrite an existing configuration automatically.

## Network exposure

The default binding is `127.0.0.1:8501`, so the WebUI is not exposed directly to the public internet.

For access from another device, use an authenticated VPN or a TLS reverse proxy with authentication. Do not change the binding to `0.0.0.0` and expose Streamlit directly to the internet. The WebUI's authentication and authorization must be reviewed before any public deployment.

## Stop and preserve data

```bash
docker compose -f docker-compose.solo-stack.yml down
```

This stops the container but preserves `MPT_DATA_DIR`. Do not delete that directory when updating the source image.

## Verification boundary

A successful Compose start proves only that the container starts and its health endpoint responds. It does not prove that providers are free, that current pricing research is correct, that media licences are valid, or that a video can be rendered and published. Those are separate acceptance gates in the Solo Stack v1 requirements document. Record every runtime test against the exact source commit and inspect a complete rendered video before publication.
