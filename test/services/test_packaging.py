"""验证安装入口、可写目录与资源初始化的关键边界。"""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import threading

import pytest

from app import launcher, paths


def test_source_checkout_keeps_legacy_paths(monkeypatch):
    monkeypatch.delenv("MPT_HOME", raising=False)
    assert paths.runtime_root() == paths.SOURCE_ROOT
    assert paths.resource_directory("fonts") == paths.SOURCE_ROOT / "resource/fonts"


@pytest.mark.parametrize("platform", ["darwin", "win32", "linux"])
def test_installed_data_is_in_user_directory(monkeypatch, tmp_path, platform):
    monkeypatch.setattr(paths, "is_source_checkout", lambda: False)
    monkeypatch.setattr(paths.sys, "platform", platform)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    for key in ("MPT_HOME", "LOCALAPPDATA", "XDG_DATA_HOME"):
        monkeypatch.delenv(key, raising=False)
    expected = {
        "darwin": tmp_path / "Library/Application Support/MoneyPrinterTurbo",
        "win32": tmp_path / "AppData/Local/MoneyPrinterTurbo",
        "linux": tmp_path / ".local/share/MoneyPrinterTurbo",
    }
    assert paths.runtime_root() == expected[platform]


def test_explicit_home_and_linux_xdg_directory(monkeypatch, tmp_path):
    monkeypatch.setenv("MPT_HOME", str(tmp_path / "explicit"))
    assert paths.runtime_root() == tmp_path / "explicit"
    monkeypatch.delenv("MPT_HOME")
    monkeypatch.setattr(paths, "is_source_checkout", lambda: False)
    monkeypatch.setattr(paths.sys, "platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    assert paths.runtime_root() == tmp_path / "xdg/MoneyPrinterTurbo"


def test_concurrent_resource_seeding_preserves_existing_files(monkeypatch, tmp_path):
    bundle = tmp_path / "bundle"
    fonts = bundle / "resource/fonts"
    fonts.mkdir(parents=True)
    (fonts / "default.ttf").write_bytes(b"complete font" * 10000)
    (fonts / "custom.ttf").write_bytes(b"bundled original")
    home = tmp_path / "user"
    target = home / "resource/fonts"
    target.mkdir(parents=True)
    (target / "custom.ttf").write_bytes(b"user font")
    monkeypatch.setattr(paths, "is_source_checkout", lambda: False)
    monkeypatch.setattr(paths, "BUNDLED_ROOT", bundle)
    monkeypatch.setenv("MPT_HOME", str(home))
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: paths.resource_directory("fonts"), range(8)))
    assert results == [target] * 8
    assert (target / "default.ttf").read_bytes() == (fonts / "default.ttf").read_bytes()
    assert (target / "custom.ttf").read_bytes() == b"user font"
    assert not list(target.glob(".resource-*"))


def test_source_checkout_seeds_fonts_into_mpt_home_without_hardlinks(
    monkeypatch, tmp_path
):
    import errno

    source_root = tmp_path / "source"
    source_fonts = source_root / "resource/fonts"
    source_fonts.mkdir(parents=True)
    (source_fonts / "default.ttf").write_bytes(b"bundled font data")

    runtime_root = tmp_path / "drive"
    target_fonts = runtime_root / "resource/fonts"
    target_fonts.mkdir(parents=True)
    (target_fonts / "custom.ttf").write_bytes(b"user font")

    monkeypatch.setattr(paths, "SOURCE_ROOT", source_root)
    monkeypatch.setattr(paths, "is_source_checkout", lambda: True)
    monkeypatch.setenv("MPT_HOME", str(runtime_root))

    def reject_hard_links(*_args, **_kwargs):
        raise OSError(errno.EPERM, "hard links are unavailable")

    monkeypatch.setattr(paths.os, "link", reject_hard_links)

    result = paths.resource_directory("fonts")

    assert result == target_fonts
    assert (target_fonts / "default.ttf").read_bytes() == b"bundled font data"
    assert (target_fonts / "custom.ttf").read_bytes() == b"user font"
    assert not (target_fonts / "default.ttf").is_symlink()
    assert not list(target_fonts.glob(".resource-*"))


def test_concurrent_font_seeding_waits_for_hardlink_fallback(
    monkeypatch, tmp_path
):
    import errno

    source_root = tmp_path / "source"
    source_fonts = source_root / "resource/fonts"
    source_fonts.mkdir(parents=True)
    source_font = source_fonts / "default.ttf"
    font_data = b"complete font data" * 10000
    source_font.write_bytes(font_data)

    runtime_root = tmp_path / "drive"
    target_fonts = runtime_root / "resource/fonts"
    target_font = target_fonts / source_font.name
    monkeypatch.setattr(paths, "SOURCE_ROOT", source_root)
    monkeypatch.setattr(paths, "is_source_checkout", lambda: True)
    monkeypatch.setenv("MPT_HOME", str(runtime_root))

    def reject_hard_links(*_args, **_kwargs):
        raise OSError(errno.EPERM, "hard links are unavailable")

    fallback_copy_started = threading.Event()
    allow_fallback_copy = threading.Event()
    second_lock_requested = threading.Event()
    second_call_returned = threading.Event()
    lock_call_count = 0
    lock_call_guard = threading.Lock()
    original_file_lock = paths.FileLock
    original_copyfileobj = paths.shutil.copyfileobj

    def track_file_lock(lock_path, *args, **kwargs):
        nonlocal lock_call_count
        with lock_call_guard:
            lock_call_count += 1
            if lock_call_count == 2:
                second_lock_requested.set()
        return original_file_lock(lock_path, *args, **kwargs)

    def pause_fallback_copy(source, destination, length=1024 * 1024):
        if Path(str(source.name)).name.startswith(".resource-"):
            fallback_copy_started.set()
            if not allow_fallback_copy.wait(5):
                raise TimeoutError("fallback copy was not released")
        return original_copyfileobj(source, destination, length)

    monkeypatch.setattr(paths, "FileLock", track_file_lock)
    monkeypatch.setattr(paths.os, "link", reject_hard_links)
    monkeypatch.setattr(paths.shutil, "copyfileobj", pause_fallback_copy)

    def seed_from_second_caller():
        result = paths.resource_directory("fonts")
        second_call_returned.set()
        return result

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(paths.resource_directory, "fonts")
        try:
            assert fallback_copy_started.wait(5)
            second = pool.submit(seed_from_second_caller)
            assert second_lock_requested.wait(5)
            assert not second_call_returned.is_set()
        finally:
            allow_fallback_copy.set()
        assert first.result(timeout=5) == target_fonts
        assert second.result(timeout=5) == target_fonts

    assert target_font.read_bytes() == font_data


def test_colab_notebook_uses_persistent_fork_and_supported_tunnel_api():
    notebook = json.loads(
        (paths.SOURCE_ROOT / "docs/MoneyPrinterTurbo.ipynb").read_text(
            encoding="utf-8"
        )
    )
    code_cells = [cell for cell in notebook["cells"] if cell["cell_type"] == "code"]
    source = "\n".join(
        line for cell in code_cells for line in cell["source"]
    )

    assert 'drive.mount("/content/drive")' in source
    assert 'os.environ["MPT_HOME"] = str(MPT_HOME)' in source
    assert '"UV_CACHE_DIR": Path("/content/.cache/uv")' in source
    for cache_name in ("HF_HOME", "TORCH_HOME", "OLLAMA_MODELS", "XDG_CACHE_HOME"):
        assert f'"{cache_name}"' in source
    assert 'REPO_URL = "https://github.com/methaneex-oss/MoneyPrinterTurbo.git"' in source
    assert 'REPO_REF = "main"' in source
    assert '"--python", sys.executable' in source
    assert "uv python install" not in source
    assert "bind_tls=True" not in source

    for index, cell in enumerate(code_cells):
        compile("".join(cell["source"]), f"colab-cell-{index}", "exec")


def test_cli_preserves_arguments_and_exit_status(monkeypatch):
    import cli

    seen = []
    monkeypatch.setattr(cli, "run_cli", lambda args: seen.append(args) or 2)
    assert launcher.main(["cli", "--video-script", "中文", "--stop-at", "script"]) == 2
    assert seen == [["--video-script", "中文", "--stop-at", "script"]]


def test_webui_launch_uses_current_python_and_bundled_ui(monkeypatch):
    called = []
    monkeypatch.setattr(launcher, "_available_port", lambda host: 8504)
    monkeypatch.setattr(launcher.subprocess, "call", lambda command: called.append(command) or 0)
    assert launcher.main(["webui", "--headless"]) == 0
    command = called[0]
    assert command[:3] == [launcher.sys.executable, "-m", "streamlit"]
    assert Path(command[4]) == paths.SOURCE_ROOT / "webui/Main.py"
    assert "--server.address=127.0.0.1" in command
    assert "--server.port=8504" in command
    assert "--server.headless=true" in command


def test_explicit_webui_port_does_not_auto_switch(monkeypatch):
    monkeypatch.setattr(launcher, "_available_port", lambda _: pytest.fail("unexpected scan"))
    monkeypatch.setattr(launcher.subprocess, "call", lambda command: 1)
    assert launcher.main(["webui", "--port", "8501"]) == 1


@pytest.mark.parametrize("port", ["0", "65536", "invalid"])
def test_invalid_port_is_rejected(port):
    with pytest.raises(SystemExit) as exc:
        launcher.main(["webui", "--port", port])
    assert exc.value.code == 2


def test_sdist_and_wheel_allowlists_exclude_private_files():
    import tomllib

    project = tomllib.loads((paths.SOURCE_ROOT / "pyproject.toml").read_text())
    build = project["tool"]["hatch"]["build"]["targets"]
    assert project["project"]["scripts"]["mpt"] == "app.launcher:main"
    assert build["wheel"]["force-include"]["cli.py"] == "app/cli.py"
    for entry in build["sdist"]["include"]:
        assert entry not in ("/config.toml", "/storage", "/AGENTS.md", "/.env")
    assert "app" in build["wheel"]["packages"]
    assert "webui" in build["wheel"]["packages"]


def test_cli_stdout_contains_only_json(tmp_path):
    env = os.environ.copy()
    env["MPT_HOME"] = str(tmp_path / "data")
    result = subprocess.run(
        [sys.executable, str(paths.SOURCE_ROOT / "cli.py"), "--video-script", "本地测试",
         "--stop-at", "script"],
        cwd=tmp_path, env=env, text=True, capture_output=True, timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["result"]["script"] == "本地测试"
    assert "load config" in result.stderr


@pytest.mark.parametrize("media_type", ["image/png", "audio/mpeg", "video/mp4"])
def test_streamlit_media_responses_keep_valid_asgi_headers(media_type):
    from starlette.applications import Starlette
    from starlette.responses import Response
    from starlette.routing import Route
    from starlette.testclient import TestClient
    from streamlit.web.server.starlette.starlette_gzip_middleware import SelectiveGZipMiddleware

    async def media(request):
        return Response(b"media payload" * 200, media_type=media_type)

    app = SelectiveGZipMiddleware(Starlette(routes=[Route("/media", media)]))
    with TestClient(app) as client:
        result = client.get("/media", headers={"Accept-Encoding": "gzip"})
    assert result.status_code == 200
    assert result.content == b"media payload" * 200
