# Solo Stack independent production runtime

## Architecture boundary

Google Colab is an initializer and preflight environment only. It may mount persistent Drive storage, clone the approved repository revision, install/check dependencies, validate the free-only configuration, prepare cache/storage directories and write a handoff manifest.

Colab must not:
- launch Streamlit or expose the production UI through ngrok;
- run video-generation jobs;
- run a production CLI render;
- become a required live dependency after initialization.

The actual MoneyPrinterTurbo application and all production video jobs run on an independent Docker host. The existing Streamlit interface remains the production interface.

## Runtime package

Use `docker-compose.solo-stack.yml`. It builds from the existing Dockerfile, keeps the persistent application home outside the container, and binds the WebUI to host loopback only.

From the repository root:

```bash
# Optional: point at a persistent directory already containing config.toml and storage/
export MPT_DATA_DIR=/absolute/path/to/MoneyPrinterTurbo
docker compose -f docker-compose.solo-stack.yml up -d --build
```

If `MPT_DATA_DIR` is not set, Compose uses `./data`. The application home inside the container is `/data/MoneyPrinterTurbo`; it contains `config.toml`, `storage/`, `model-cache/` and other persistent runtime data.

Open the WebUI locally at `http://127.0.0.1:8501`.

## Remote access

The Compose file deliberately binds port 8501 to `127.0.0.1`, not to every network interface. For a remote host, use an SSH tunnel or a private VPN. Example SSH forwarding from a trusted client:

```bash
ssh -L 8501:127.0.0.1:8501 USER@HOST
```

Then open `http://127.0.0.1:8501` on that client. Do not expose the unauthenticated WebUI directly to the public internet. A production public endpoint would require a separately reviewed authentication and TLS layer.

## Persistent Drive data

The Colab initializer creates the persistent data root in Google Drive and writes a handoff manifest. The independent host must be able to access that same data root before it is used as `MPT_DATA_DIR`.

Two supported operational approaches:
1. Mount or sync the Drive folder onto the Docker host using a user-authorized Google Drive client such as rclone, then set `MPT_DATA_DIR` to that mounted directory.
2. Copy `config.toml` and the required `storage/` data to a private persistent directory on the Docker host, then set `MPT_DATA_DIR` to that directory.

The initializer does not export credentials into the repository, commit secrets, or automatically transfer private Drive data to an unspecified host. The host, Drive mount method and access credentials must be provisioned separately. Never place a real `config.toml` in Git.

## Free-only production boundary

The application preflight rejects paid LLM routes, paid video sources, paid TTS providers, paid AI music providers and publishing destinations outside the configured free allowlist. The supported LLM routes are OpenRouter models ending in `:free` at the official OpenRouter endpoint or a local/private Ollama endpoint. The supported automatic narration route is Edge TTS. Stock retrieval uses free providers and public media APIs; user recordings remain supported.

Upload-Post publishing is limited to YouTube and Instagram. The application cannot inspect a third-party account's billing tier; configure only a free account and review the provider's current quota/terms.

## Deployment verification status

This file and Compose definition describe the intended deployment contract. They do not prove that a particular independent host is provisioned or that a production render has passed. Before production acceptance, verify:
- Docker image builds from the exact accepted commit;
- the container starts and the Streamlit health check passes;
- `MPT_HOME` points to persistent storage and survives container recreation;
- configuration is readable without exposing credentials in logs;
- free-only policy preflight passes;
- a real user-selected topic can be researched, rendered and reviewed end to end.

Host-specific performance sizing, remote access configuration and Drive synchronization remain unverified until a production host is selected.
