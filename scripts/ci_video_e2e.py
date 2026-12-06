#!/usr/bin/env python3
"""Generate and validate a real MP4 through the production CLI inside Docker.

The fixtures are synthetic moving footage, not editorial stock footage. This
exercise verifies the production task pipeline, Edge TTS, subtitles, MoviePy,
FFmpeg encoding, and strict local ASR-based subtitle alignment without paid APIs.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
STORAGE = ROOT / "storage"
TASKS = STORAGE / "tasks"
VOICE = "en-US-AriaNeural-Female"
SCRIPT = (
    "Artificial intelligence is changing everyday life. "
    "It helps people find information, automate routine work, "
    "and understand complex data. The important question is not "
    "whether technology will change our lives, but how carefully "
    "we choose to use it."
)


def run(command: list[str], *, timeout: int = 1800) -> subprocess.CompletedProcess:
    print("+", " ".join(command), flush=True)
    return subprocess.run(
        command,
        cwd=ROOT,
        check=True,
        text=True,
        capture_output=True,
        timeout=timeout,
    )


def configure() -> None:
    import toml

    example = ROOT / "config.example.toml"
    config_path = ROOT / "config.toml"
    config = toml.load(str(example))
    app = config.setdefault("app", {})
    app["subtitle_provider"] = "edge"
    app["web_media_discovery_enabled"] = False
    app["pexels_api_keys"] = []
    app["pixabay_api_keys"] = []
    app["coverr_api_keys"] = []
    config_path.write_text(toml.dumps(config), encoding="utf-8")


def create_source_clips() -> list[Path]:
    input_dir = STORAGE / "ci-video-e2e-inputs"
    input_dir.mkdir(parents=True, exist_ok=True)
    clips = [
        input_dir / "scene-one.mp4",
        input_dir / "scene-two.mp4",
    ]
    sources = [
        "testsrc2=size=540x960:rate=30:duration=14",
        "smptebars=size=540x960:rate=30:duration=14",
    ]
    for destination, source in zip(clips, sources, strict=True):
        run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", source,
            "-vf", "scale=1080:1920:flags=lanczos",
            "-an", "-c:v", "libx264", "-preset", "ultrafast",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            str(destination),
        ], timeout=300)
    return clips


def install_local_asr_model() -> Path:
    from huggingface_hub import snapshot_download

    model_path = STORAGE / "ci-models" / "faster-whisper-base"
    model_path.parent.mkdir(parents=True, exist_ok=True)
    snapshot_download(
        repo_id="Systran/faster-whisper-base",
        local_dir=str(model_path),
    )
    if not (model_path / "model.bin").is_file():
        raise RuntimeError("Faster-Whisper model download did not produce model.bin")
    return model_path


def generate_video(clips: list[Path], model_path: Path) -> dict:
    env = os.environ.copy()
    # This synthetic pipeline fixture is not a real product-review episode.
    # Production research remains enabled by default in the application.
    env["SOLO_STACK_RESEARCH_ENABLED"] = "0"
    env["SOLO_STACK_ASR_MODEL_PATH"] = str(model_path)
    env["SOLO_STACK_REQUIRE_ASR_ALIGNMENT"] = "1"
    env["SOLO_STACK_REQUIRE_FINAL_SCENE_QA"] = "0"

    command = [
        sys.executable, "cli.py",
        "--video-subject", "CI end-to-end video production test",
        "--video-script", SCRIPT,
        "--video-source", "local",
        "--video-materials", ",".join(str(item) for item in clips),
        "--video-aspect", "9:16",
        "--video-fit-mode", "cover",
        "--video-concat-mode", "sequential",
        "--video-transition-mode", "fade-in",
        "--video-clip-duration", "14",
        "--voice-name", VOICE,
        "--video-language", "en-US",
        "--bgm-type", "none",
        "--font-name", "BeVietnamPro-Bold.ttf",
        "--subtitle-enabled",
        "--subtitle-display-mode", "sentence",
        "--n-threads", "2",
    ]
    completed = subprocess.run(
        command,
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        timeout=2400,
    )
    print(completed.stderr[-16000:], file=sys.stderr, flush=True)
    if completed.returncode != 0:
        raise RuntimeError(
            f"production CLI failed with exit code {completed.returncode}: "
            f"{completed.stdout[-4000:]}"
        )
    try:
        payload = json.loads(completed.stdout.strip())
    except json.JSONDecodeError as exc:
        raise RuntimeError("production CLI did not return valid JSON") from exc

    result = payload.get("result") or {}
    task_id = payload.get("task_id")
    videos = result.get("videos") or []
    if not task_id or not videos:
        raise RuntimeError(f"CLI returned no completed video: {payload!r}")
    video_path = Path(videos[0])
    if not video_path.is_absolute():
        video_path = ROOT / video_path
    if not video_path.is_file() or video_path.stat().st_size < 100_000:
        raise RuntimeError(f"final MP4 missing or unexpectedly small: {video_path}")

    task_dir = TASKS / task_id
    script_manifest = task_dir / "script.json"
    if not script_manifest.is_file():
        raise RuntimeError("task script manifest was not persisted")
    manifest = json.loads(script_manifest.read_text(encoding="utf-8"))
    reports = manifest.get("final_video_qa") or []
    if not reports or reports[0].get("passed") is not True:
        raise RuntimeError(f"strict final video QA did not pass: {reports!r}")
    alignment = reports[0].get("checks", {}).get("subtitle_audio_alignment", {})
    if alignment.get("status") != "checked" or alignment.get("passed") is not True:
        raise RuntimeError(f"subtitle/audio ASR alignment was not verified: {alignment!r}")

    probe = run([
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration,format_name:stream=codec_type,width,height",
        "-of", "json", str(video_path),
    ])
    metadata = json.loads(probe.stdout)
    video_stream = next(
        (stream for stream in metadata.get("streams", []) if stream.get("codec_type") == "video"),
        None,
    )
    audio_stream = next(
        (stream for stream in metadata.get("streams", []) if stream.get("codec_type") == "audio"),
        None,
    )
    if not video_stream or not audio_stream:
        raise RuntimeError("final MP4 must contain both video and narration audio")
    if (video_stream.get("width"), video_stream.get("height")) != (1080, 1920):
        raise RuntimeError(f"wrong final dimensions: {video_stream!r}")

    summary = {
        "status": "passed",
        "task_id": task_id,
        "video": str(video_path.relative_to(ROOT)),
        "size_bytes": video_path.stat().st_size,
        "duration_seconds": float(metadata["format"]["duration"]),
        "resolution": [video_stream["width"], video_stream["height"]],
        "audio_codec_present": True,
        "subtitle_audio_alignment": alignment,
        "final_video_qa": reports[0],
    }
    (task_dir / "ci-video-e2e-summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False), flush=True)
    return summary


def main() -> int:
    configure()
    clips = create_source_clips()
    model_path = install_local_asr_model()
    generate_video(clips, model_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
