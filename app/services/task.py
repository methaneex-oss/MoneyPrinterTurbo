import hashlib
import json
import math
import os
import socket
import tempfile
import threading
import time
from concurrent.futures import CancelledError, Future, ThreadPoolExecutor
from functools import partial
from os import path
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from loguru import logger

from app.config import config
from app.models import const
from app.models.schema import VideoAspect, VideoConcatMode, VideoParams
from app.services import bgm as bgm_service
from app.services import (
    aigei,
    codex_image,
    codex_oauth,
    elevenlabs_music,
    generation_progress,
    infistar_video,
    jalapeno_video,
    llm,
    loomloom,
    material,
    metaso_minimax,
    product_research,
    muapi,
    ofox,
    render_backend,
    sonilo,
    solo_stack_director,
    solo_stack_policy,
    subtitle,
    task_artifacts,
    thumbnail,
    twelvelabs,
    useapi,
    video,
    volcengine_seedance,
    voice,
    video_qa,
    visual_verifier,
)
from app.services import upload_post
from app.services import state as sm
from app.utils import file_security, utils
from app.utils.subtitle_writer import staged_subtitle_file


# 渲染入口固定走接口；当前只有本地 MoviePy 实现，行为与直接调用一致。
_render_backend = render_backend.LocalMoviePyBackend()


# 发布请求最长可等待数分钟，不能继续占用视频生成任务的并发名额。
# 固定大小的线程池将发布吞吐限制在可控范围内，同时让视频产物生成后
# 立即进入完成状态。
_cross_post_executor = ThreadPoolExecutor(
    max_workers=2,
    thread_name_prefix="mpt-cross-post",
)
_cross_post_max_pending_tasks = max(
    1,
    int(config.app.get("upload_post_max_pending_tasks", 10)),
)
_cross_post_slots = threading.BoundedSemaphore(_cross_post_max_pending_tasks)
_cross_post_registry_lock = threading.RLock()
_cross_post_futures: dict[str, Future] = {}
_cross_post_process_owner = f"{socket.gethostname()}:{os.getpid()}:{uuid4().hex}"
_ACTIVE_CROSS_POST_STATES = {
    const.CROSS_POST_STATE_PENDING,
    const.CROSS_POST_STATE_PROCESSING,
}
_CROSS_POST_STATE_WRITE_ATTEMPTS = 3
_CROSS_POST_STATE_RETRY_DELAY_SECONDS = 0.1
_TASK_FAILURE_STATE_WRITE_ATTEMPTS = 3
_TASK_FAILURE_STATE_RETRY_DELAY_SECONDS = 0.1
_LOOMLOOM_STATE_WRITE_ATTEMPTS = 3
_LOOMLOOM_STATE_RETRY_DELAY_SECONDS = 0.1
_INTERRUPTED_CROSS_POST_ERROR = (
    "cross-posting was interrupted before the process completed"
)
# Map upload-post platform ids to the social platform names llm.py accepts.
_CROSS_POST_SOCIAL_PLATFORMS = {
    "tiktok": "tiktok",
    "instagram": "instagram_reels",
    "facebook": "facebook_reels",
}
# 视频配乐服务只需实现 ``is_enabled`` 和 ``generate_bgm``。供应商差异集中在
# 文件扩展名、领域异常和 WebUI 警告代码；任务编排、0 音量短路及失败降级
# 全部复用同一路径，避免后续新增供应商时维护多份相似流程。
_VIDEO_MUSIC_PROVIDERS = {
    "sonilo": {
        "service": sonilo,
        "error_type": sonilo.SoniloError,
        "suffix": ".m4a",
        "warning_code": "sonilo_bgm_failed",
        "display_name": "Sonilo",
    },
    "elevenlabs": {
        "service": elevenlabs_music,
        "error_type": elevenlabs_music.ElevenLabsMusicError,
        "suffix": ".mp3",
        "warning_code": "elevenlabs_bgm_failed",
        "display_name": "ElevenLabs",
    },
}


_SUPPORTED_VIDEO_SOURCES = frozenset({
    "pexels", "pixabay", "coverr", "aigei", "local", "wavespeed",
    "volcengine_seedance", "ofox", "metaso_minimax", "muapi", "useapi",
    "loomloom", "openai_image", "codex_image", "useapi_image", "infistar",
    "jalapeno", "free_multi",
})


def _get_video_music_prompt(params: VideoParams) -> str:
    """
    读取当前视频配乐供应商实际使用的提示词。

    新任务统一使用供应商无关字段；旧 Sonilo CLI 参数和历史任务仍可能只有
    ``sonilo_bgm_prompt``，因此仅在 Sonilo 通用字段为空时读取旧字段。
    """
    prompt = str(params.video_music_prompt or "").strip()
    if params.bgm_type == "sonilo" and not prompt:
        prompt = str(params.sonilo_bgm_prompt or "").strip()
    return prompt


def is_task_busy(task: dict | None) -> bool:
    """判断任务是否仍在生成或发布，供所有删除入口复用。"""
    if not task:
        return False

    state = task.get("state")
    try:
        state = int(state)
    except (TypeError, ValueError):
        # The function's own docstring promises to treat unparseable
        # states as busy, so the delete API keeps a task that we
        # cannot reason about. Returning False here would let
        # delete_video() cancel a task that is still running or
        # cross-posting whenever an older Redis snapshot or a
        # legacy call site stored the state as a string.
        return True

    # 视频生成和跨平台发布都可能继续读取任务目录。统一视为忙碌状态，
    # 可以避免 API 与 WebUI 分别维护规则后出现一个允许删除、另一个禁止
    # 删除的不一致行为。
    return (
        state == const.TASK_STATE_PROCESSING
        or task.get("cross_post_state") in _ACTIVE_CROSS_POST_STATES
    )


def _register_cross_post_future(task_id: str, future: Future) -> None:
    """登记当前进程持有的发布 Future，供启动恢复和测试判断真实运行状态。"""
    with _cross_post_registry_lock:
        _cross_post_futures[task_id] = future


def _unregister_cross_post_future(task_id: str, future: Future | None = None) -> None:
    """仅移除匹配的 Future，避免旧回调误删同任务后续注册的新工作。"""
    with _cross_post_registry_lock:
        current = _cross_post_futures.get(task_id)
        if current is None or (future is not None and current is not future):
            return
        _cross_post_futures.pop(task_id, None)


def _is_cross_post_active_in_process(task_id: str) -> bool:
    """判断当前进程是否仍持有未结束的发布任务。"""
    with _cross_post_registry_lock:
        future = _cross_post_futures.get(task_id)
        return future is not None and not future.done()


def _is_windows_process_alive(process_id: int) -> bool:
    """通过只读 Win32 API 判断进程状态，避免用 os.kill 误终止进程。"""
    import ctypes

    process_query_limited_information = 0x1000
    still_active = 259
    error_access_denied = 5
    error_invalid_parameter = 87
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    # ctypes 默认把未声明的返回值当作 32 位 int。Windows 64 位进程句柄可能
    # 因此被截断，必须显式声明 Win32 函数签名后再调用。
    kernel32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.GetExitCodeProcess.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_ulong),
    ]
    kernel32.GetExitCodeProcess.restype = ctypes.c_int
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.restype = ctypes.c_int
    handle = kernel32.OpenProcess(
        process_query_limited_information,
        False,
        process_id,
    )
    if not handle:
        error_code = ctypes.get_last_error()
        if error_code == error_invalid_parameter:
            return False
        if error_code == error_access_denied:
            # 进程存在但当前用户无查询权限时，必须保守地视为存活，避免错误
            # 回收其它账户正在执行的发布任务。
            return True
        logger.warning(
            "failed to open cross-post owner process on Windows, "
            f"process_id: {process_id}, error_code: {error_code}"
        )
        return True

    try:
        exit_code = ctypes.c_ulong()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
            error_code = ctypes.get_last_error()
            logger.warning(
                "failed to read cross-post owner process state on Windows, "
                f"process_id: {process_id}, error_code: {error_code}"
            )
            return True
        return exit_code.value == still_active
    finally:
        kernel32.CloseHandle(handle)


def _is_cross_post_owner_alive(owner: str | None) -> bool:
    """判断持久化发布任务的本机进程是否仍存在。"""
    if not owner:
        return False

    try:
        hostname, process_id_text, _ = owner.split(":", 2)
        process_id = int(process_id_text)
    except (TypeError, ValueError):
        logger.warning(f"invalid cross-post owner metadata: {owner}")
        return False

    # 无法可靠探测其它主机上的进程。共享 Redis 的多主机部署中必须保守地
    # 视为仍在运行，避免当前节点误删另一节点正在读取的视频文件。
    if hostname != socket.gethostname():
        return True

    # 当前进程内是否仍有真实发布工作，已经由 Future 注册表准确判断。运行到
    # 这里说明注册表中没有对应 Future，即使 owner 与当前进程完全一致，也应
    # 视为已中断；这可以覆盖终态写入持续失败、Future 已结束的场景。
    if process_id == os.getpid():
        return False

    # Windows 的 os.kill(pid, 0) 与 POSIX 语义不同，可能直接终止目标进程。
    # 使用只申请查询权限的 Win32 API，不向目标进程发送任何信号。
    if os.name == "nt":
        return _is_windows_process_alive(process_id)

    try:
        os.kill(process_id, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError as exc:
        logger.warning(
            f"failed to inspect cross-post owner process, owner: {owner}, error: {exc}"
        )
        return True
    return True


def _mark_task_failed(
    task_id: str,
    stage: str,
    error: str,
    details: dict | None = None,
) -> dict:
    """记录结构化失败信息，并保留任务失败前已经到达的进度。"""
    existing_task = None
    try:
        existing_task = sm.state.get_task(task_id)
    except Exception as exc:
        logger.warning(f"failed to read task state before failure update: {exc}")

    # 具体服务函数通常比编排层拥有更准确的错误原因。后续的空结果检查
    # 不能再用通用文案覆盖它，否则 API 调用方仍然只能看到模糊信息。
    if (
        existing_task
        and existing_task.get("state") == const.TASK_STATE_FAILED
        and existing_task.get("error")
    ):
        return existing_task

    message = str(error or "unknown task error").strip()
    progress = int((existing_task or {}).get("progress", 0) or 0)
    logger.error(f"task failed, task_id: {task_id}, stage: {stage}, error: {message}")
    failure = {
        "task_id": task_id,
        "state": const.TASK_STATE_FAILED,
        "progress": progress,
        "failed_stage": stage,
        "error": message,
    }
    # 某些外部任务已经创建了可用于恢复或排障的远端 ID。失败状态需要保留
    # 这些非敏感字段，但不能允许调用方覆盖统一的状态、进度和错误结构。
    # Keep completed batch outputs in both the persisted state and the direct
    # return value used by the CLI. These fields are reset before a new attempt.
    failure_details = {
        key: existing_task[key]
        for key in ("error_key", "error_params", "videos", "combined_videos", "warnings", "failed_video_index",
                    "generation_activity", "generation_started_at", "generation_submitted_at")
        if existing_task and key in existing_task
    }
    failure_details.update({
        key: value for key, value in dict(details or {}).items() if key not in failure
    })
    failure.update(failure_details)
    fields = {key: value for key, value in failure.items() if key != "task_id"}
    for attempt in range(_TASK_FAILURE_STATE_WRITE_ATTEMPTS):
        try:
            if attempt == 0:
                sm.state.update_task(task_id, **fields)
            else:
                # A lost acknowledgement may mean the first write succeeded.
                # Patch only an existing record so retries cannot revive a task
                # that the user has since deleted.
                sm.state.patch_task(task_id, **fields)
            break
        except Exception as exc:
            if attempt + 1 == _TASK_FAILURE_STATE_WRITE_ATTEMPTS:
                logger.exception(
                    f"failed to persist task failure, task_id: {task_id}, error: {exc}"
                )
            else:
                time.sleep(_TASK_FAILURE_STATE_RETRY_DELAY_SECONDS)
    # A state outage must not discard the only completed-file snapshot held by
    # the caller. Return it even when all bounded persistence attempts fail.
    return failure


def _stage_progress_reporter(task_id: str, stage_start: float, stage_end: float):
    """
    返回一个回调，把阶段内 0~1 的完成比例换算成任务进度并写入状态。

    流水线原先只在阶段边界更新进度，下载素材和处理片段这类耗时阶段期间
    进度条完全不动，用户无法区分仍在运行与已经卡死。进度只是展示信息：
    比例无法解析时忽略，状态后端写入失败时只记录日志，不能因此中断下载或
    合成。
    """

    def report(fraction) -> None:
        try:
            fraction = max(0.0, min(1.0, float(fraction)))
        except (TypeError, ValueError):
            return
        try:
            sm.state.update_task(
                task_id,
                state=const.TASK_STATE_PROCESSING,
                progress=stage_start + (stage_end - stage_start) * fraction,
            )
        except Exception as exc:
            logger.warning(
                f"failed to update task progress: task_id={task_id}, "
                f"error={type(exc).__name__}, detail={exc}"
            )

    return report


def generate_script(task_id, params):
    logger.info("\n\n## researching product and generating video script")
    research_report = None
    solo_stack_mode = bool(config.app.get("solo_stack_mode", False))
    research_enabled = os.getenv("SOLO_STACK_RESEARCH_ENABLED", "1").strip().lower()
    if solo_stack_mode and research_enabled not in {"0", "false", "no", "off"}:
        try:
            research_service = product_research.ProductResearchService()
            research_report = research_service.research_product(params.video_subject)
            if research_report.identity.status == "unresolved":
                research_report = research_service.research_topic(params.video_subject)
            task_directory = Path(utils.task_dir(task_id))
            task_directory.mkdir(parents=True, exist_ok=True)
            research_service.download_official_visuals(research_report, task_directory)
            research_path = task_directory / "product_research.json"
            research_path.write_text(
                json.dumps(research_report.to_dict(), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        except Exception as exc:
            logger.exception(f"product research failed before script generation: {exc}")
            _mark_task_failed(
                task_id,
                "research",
                f"Product research could not complete safely ({type(exc).__name__}).",
            )
            return None

        if research_report.identity.status == "ambiguous":
            _mark_task_failed(
                task_id,
                "research",
                "Several possible products matched this name. Confirm the exact product "
                "or provide its official website; no pricing or features were guessed.",
                details={"research_report": "product_research.json"},
            )
            return None
        if research_report.status in {
            "research_failed",
            "topic_research_failed",
            "topic_research_partial",
        }:
            _mark_task_failed(
                task_id,
                "research",
                "Research coverage is insufficient for a factual script. "
                "Review the saved research report and retry when authoritative or "
                "independent sources are available.",
                details={"research_report": "product_research.json"},
            )
            return None
        if research_report.identity.status not in {"resolved", "topic"}:
            _mark_task_failed(
                task_id,
                "research",
                "Product or topic identity could not be established safely. "
                "No pricing or feature claims were guessed.",
                details={"research_report": "product_research.json"},
            )
            return None
    else:
        logger.warning(
            "product research is disabled for this explicitly isolated test run; "
            "do not use this override for production content"
        )

    video_script = params.video_script.strip()
    if not video_script:
        video_script = llm.generate_script(
            video_subject=params.video_subject,
            language=params.video_language,
            paragraph_number=(
                max(4, params.paragraph_number)
                if solo_stack_mode else params.paragraph_number
            ),
            video_script_prompt=params.video_script_prompt,
            custom_system_prompt=params.custom_system_prompt,
            research_context=(
                research_report.to_prompt_context() if research_report is not None else ""
            ),
        )
    else:
        logger.debug(f"video script: \n{video_script}")

    if not video_script:
        _mark_task_failed(task_id, "script", "failed to generate video script")
        return None

    if research_report is not None:
        try:
            traceability = product_research.build_script_traceability(
                video_script, research_report
            )
            task_directory = Path(utils.task_dir(task_id))
            task_directory.mkdir(parents=True, exist_ok=True)
            traceability_path = task_directory / "script_evidence_trace.json"
            traceability_path.write_text(
                json.dumps(traceability, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        except Exception as exc:
            logger.exception(
                "failed to persist required candidate-only script evidence trace: "
                f"task_id={task_id}, error={type(exc).__name__}, detail={exc}"
            )
            _mark_task_failed(
                task_id,
                "research_trace",
                "The script evidence trace could not be saved. "
                "The Solo Stack task was stopped rather than continuing without "
                "its required research-to-script audit artifact.",
                details={"research_report": "product_research.json"},
            )
            return None

    return video_script


def generate_terms(task_id, params, video_script):
    logger.info("\n\n## generating video terms")
    video_terms = params.video_terms
    if not video_terms:
        # 开启素材按文案顺序匹配后，关键词本身也必须按脚本叙事顺序生成；
        # 否则后续即使顺序下载和顺序拼接，也只能复用一组全局主题词，
        # 无法改善“后面内容的画面提前出现”的问题。
        video_terms = llm.generate_terms(
            video_subject=params.video_subject,
            video_script=utils.remove_pause_tags(video_script),
            amount=8 if params.match_materials_to_script else 5,
            match_script_order=params.match_materials_to_script,
        )
    else:
        # Delimiter-only input must not reach paid reranking or material search.
        if isinstance(video_terms, str):
            video_terms = utils.split_comma_separated_terms(video_terms)
        elif isinstance(video_terms, list):
            video_terms = [term.strip() for term in video_terms]
            video_terms = [term for term in video_terms if term]
        else:
            raise ValueError("video_terms must be a string or a list of strings.")

        logger.debug(f"video terms: {utils.to_json(video_terms)}")

    if not video_terms:
        _mark_task_failed(
            task_id,
            "terms",
            "failed to generate video search terms",
        )
        return None

    # 可选的 TwelveLabs Marengo 语义重排：未启用时返回原顺序，无任何副作用。
    # 顺序匹配模式下关键词顺序本身就是脚本叙事顺序，必须保持原样，故跳过。
    if not params.match_materials_to_script:
        video_terms = twelvelabs.rerank_terms_by_subject(
            video_subject=params.video_subject,
            search_terms=video_terms,
        )

    return video_terms


def save_script_data(task_id, video_script, video_terms, params):
    script_data = {
        "script": video_script,
        "search_terms": video_terms,
        "params": params,
    }
    task_artifacts.write_script_data(task_id, script_data)


def resolve_custom_audio_file(
    task_id: str,
    custom_audio_file: str | None,
    *,
    allow_server_file_input: bool = False,
) -> str:
    requested_file = (custom_audio_file or "").strip()
    if not requested_file:
        return ""

    task_dir = utils.task_dir(task_id)
    try:
        return file_security.resolve_path_within_directory(
            task_dir,
            requested_file,
        )
    except ValueError as exc:
        task_dir_error = exc

    # A missing path that otherwise stays inside the task directory is safe to
    # report precisely. Paths outside that boundary use the same generic error
    # regardless of whether they exist, so callers cannot probe the host filesystem.
    if str(task_dir_error) == "file does not exist":
        raise task_dir_error

    # HTTP requests and other untrusted callers must never turn a submitted path
    # into a server-side file read. WebUI uploads already live in the task directory;
    # only the local CLI explicitly opts into resolving files elsewhere on the host.
    if not allow_server_file_input:
        raise ValueError(
            "custom audio file must be stored within the current task directory"
        ) from task_dir_error

    server_audio_file = path.realpath(
        requested_file
        if path.isabs(requested_file)
        else path.join(utils.root_dir(), requested_file)
    )
    if not path.isabs(requested_file):
        project_root = path.realpath(utils.root_dir())
        try:
            if path.commonpath([project_root, server_audio_file]) != project_root:
                raise ValueError(
                    "relative custom audio paths must stay within the project directory"
                )
        except ValueError as exc:
            raise ValueError(
                "custom audio file must be task-local or an existing server-side file"
            ) from exc

    if not path.isfile(server_audio_file):
        raise ValueError(
            "custom audio file does not exist or is not a file"
        ) from task_dir_error

    return server_audio_file


def _resolve_reusable_voice_preview(
    task_id: str,
    params,
    video_script: str,
    voice_preview: dict | None,
) -> tuple[str, float, object] | None:
    """
    校验并解析 WebUI 提交的完整试听缓存。

    该载荷不是公开 API 参数，只能来自当前进程的 WebUI。即便如此，后台任务
    仍重新核对文案和全部配音参数，并限制音频位于当前任务目录；任何不一致都
    回退普通 TTS，不让过期试听污染正式成片。
    """
    if not voice_preview:
        return None

    expected_values = {
        "script": str(video_script or "").strip(),
        "voice_name": params.voice_name,
        "voice_rate": float(params.voice_rate),
        "voice_volume": float(params.voice_volume),
    }
    if not math.isclose(float(params.voice_volume), 1.0) or any(
        voice_preview.get(key) != value for key, value in expected_values.items()
    ):
        logger.info(
            f"skip stale voice preview cache, task_id: {task_id}, "
            "reason: voice parameters changed"
        )
        return None

    preview_file = path.realpath(str(voice_preview.get("audio_file") or ""))
    task_root = path.realpath(utils.task_dir(task_id))
    try:
        preview_is_task_local = path.commonpath([task_root, preview_file]) == task_root
    except ValueError:
        preview_is_task_local = False

    duration = voice_preview.get("duration")
    sub_maker = voice_preview.get("sub_maker")
    if (
        not preview_is_task_local
        or not path.isfile(preview_file)
        or not isinstance(duration, (int, float))
        or not math.isfinite(duration)
        or duration <= 0
        or sub_maker is None
    ):
        logger.warning(
            f"skip invalid voice preview cache, task_id: {task_id}, "
            f"audio_file: {preview_file or '<empty>'}"
        )
        return None

    logger.info(
        f"using full voice preview audio, task_id: {task_id}, duration: {duration:.2f}s"
    )
    return preview_file, math.ceil(duration), sub_maker


def generate_audio(
    task_id,
    params,
    video_script,
    voice_preview=None,
    *,
    allow_server_file_input: bool = False,
    voxcpm_reference_audio: bytes | None = None,
    voxcpm_prompt_audio: bytes | None = None,
    voxcpm_prompt_text: str = "",
):
    """
    Generate audio for the video script.
    If a custom audio file is provided, it will be used directly.
    There will be no subtitle maker object returned in this case.
    Otherwise, TTS will be used to generate the audio.
    Returns:
        - audio_file: path to the generated or provided audio file
        - audio_duration: duration of the audio in seconds
        - sub_maker: subtitle maker object if TTS is used, None otherwise
    """
    logger.info("\n\n## generating audio")
    # /audio 和 /subtitle 请求模型不包含 custom_audio_file，
    # 这里统一做兼容读取，避免直调接口时抛属性错误。
    requested_custom_audio_file = getattr(params, "custom_audio_file", None)
    try:
        custom_audio_file = resolve_custom_audio_file(
            task_id,
            requested_custom_audio_file,
            allow_server_file_input=allow_server_file_input,
        )
    except ValueError as exc:
        _mark_task_failed(
            task_id,
            "audio",
            f"invalid custom audio file: {exc}",
        )
        return None, None, None

    if not custom_audio_file:
        reusable_preview = _resolve_reusable_voice_preview(
            task_id,
            params,
            video_script,
            voice_preview,
        )
        if reusable_preview:
            return reusable_preview

        logger.info("no custom audio file provided, using TTS to generate audio.")
        audio_file = path.join(utils.task_dir(task_id), "audio.mp3")
        tts_kwargs = {
            "text": video_script,
            "voice_name": voice.parse_voice_name(params.voice_name),
            "voice_rate": params.voice_rate,
            "voice_file": audio_file,
        }
        if voxcpm_reference_audio is not None:
            tts_kwargs["voxcpm_reference_audio"] = voxcpm_reference_audio
        if voxcpm_prompt_audio is not None:
            tts_kwargs["voxcpm_prompt_audio"] = voxcpm_prompt_audio
            tts_kwargs["voxcpm_prompt_text"] = voxcpm_prompt_text
        sub_maker = voice.tts(**tts_kwargs)
        if sub_maker is None:
            _mark_task_failed(
                task_id,
                "audio",
                "failed to synthesize audio; verify the selected voice and TTS connectivity",
            )
            return None, None, None
        # Measure the real written audio_file, not sub_maker.cues[-1].end:
        # the latter is the last WORD BOUNDARY, and TTS leaves a fixed tail
        # past it (Edge TTS: ~0.88s at any length - 19% of a 7-word clip but
        # 1.4% of a 153-word one, so short scripts suffer most). The
        # under-count sizes paid generate_bgm() calls, is reported as
        # audio_duration to the API/WebUI, and under-sources
        # download_videos() material, scaled by video_count.
        file_duration = voice.get_audio_duration(audio_file)
        audio_duration = math.ceil(
            file_duration if file_duration > 0 else voice.get_audio_duration(sub_maker)
        )
        if audio_duration == 0:
            _mark_task_failed(task_id, "audio", "generated audio duration is zero")
            return None, None, None
        return audio_file, audio_duration, sub_maker
    else:
        logger.info(f"using custom audio file: {custom_audio_file}")
        audio_duration = voice.get_audio_duration(custom_audio_file)
        if audio_duration == 0:
            _mark_task_failed(
                task_id,
                "audio",
                "custom audio duration is zero",
            )
            return None, None, None
        return custom_audio_file, audio_duration, None


def generate_subtitle(task_id, params, video_script, sub_maker, audio_file):
    """
    Generate subtitle for the video script.
    If subtitle generation is disabled or no subtitle maker is provided, it will return an empty string.
    Otherwise, it will generate the subtitle using the specified provider.
    Returns:
        - subtitle_path: path to the generated subtitle file
    """
    logger.info("\n\n## generating subtitle")
    if not params.subtitle_enabled:
        return ""

    final_subtitle_path = path.join(utils.task_dir(task_id), "subtitle.srt")
    subtitle_provider = config.app.get("subtitle_provider", "edge").strip().lower()
    logger.info(f"\n\n## generating subtitle, provider: {subtitle_provider}")

    if not subtitle_provider:
        logger.info("subtitle provider is empty, skip subtitle generation")
        return ""

    if sub_maker is None and subtitle_provider != "whisper":
        # 自定义音频不会经过 TTS，因此没有 Edge/Azure 等 TTS 返回的
        # sub_maker 时间轴。只有 Whisper 可以直接从音频文件转写字幕；
        # 其他字幕提供方继续保持原有行为，避免生成错误的空时间轴。
        logger.warning(
            "subtitle maker is missing, skip subtitle generation for provider: "
            f"{subtitle_provider}"
        )
        return ""

    is_word_level = getattr(params, "subtitle_display_mode", "sentence") == "word_by_word"

    # A failed retry must never reuse captions from an earlier narration.
    with staged_subtitle_file(final_subtitle_path) as subtitle_path:
        if subtitle_provider == "edge":
            voice.create_subtitle(
                text=video_script,
                sub_maker=sub_maker,
                subtitle_file=subtitle_path,
                word_level=is_word_level,
            )
            if not os.path.exists(subtitle_path):
                # Edge 字幕偶尔会因为时间轴与文案无法匹配而没有产出文件。这里不能
                # 自动切换到 Whisper，否则首次失败会在用户不知情的情况下下载数 GB
                # 的模型。只有显式配置 Whisper 时才允许加载模型，Edge 失败则保留
                # 无字幕视频并记录原因，避免意外的网络和磁盘开销。
                logger.warning(
                    "edge subtitle generation did not produce a subtitle file; "
                    "skip subtitles without falling back to whisper"
                )
                return ""

        if subtitle_provider == "whisper":
            subtitle.create(
                audio_file=audio_file,
                subtitle_file=subtitle_path,
                word_level=is_word_level,
            )
            if not subtitle.file_to_subtitles(subtitle_path):
                logger.warning("whisper produced no usable subtitle cues")
                return ""
            if not is_word_level:
                logger.info("\n\n## correcting subtitle")
                subtitle.correct(subtitle_file=subtitle_path, video_script=video_script)

        subtitle_lines = subtitle.file_to_subtitles(subtitle_path)
        if not subtitle_lines:
            logger.warning(f"subtitle file is invalid: {subtitle_path}")
            return ""

        os.replace(subtitle_path, final_subtitle_path)
        return final_subtitle_path


def _ordered_scene_for_local_material(
    material_index: int,
    material_count: int,
    expected_scenes: list[str],
) -> str:
    """Distribute local uploads across script-ordered scenes without guessing content."""
    scenes = [
        scene.strip()
        for scene in expected_scenes
        if isinstance(scene, str) and scene.strip()
    ]
    if not scenes or material_count <= 0 or material_index < 0:
        return ""
    if material_count == 1:
        return scenes[0]
    bounded_index = min(material_index, material_count - 1)
    scene_index = round(
        bounded_index * (len(scenes) - 1) / (material_count - 1)
    )
    return scenes[scene_index]


def _append_local_material_source_records(task_id, local_materials):
    """Merge user uploads and assign unlabeled clips across script scenes in upload order."""
    manifest_path = path.join(utils.task_dir(task_id), "script.json")
    try:
        with open(manifest_path, encoding="utf-8") as manifest_file:
            payload = json.load(manifest_file)
        existing = payload.get("material_sources", []) if isinstance(payload, dict) else []
        expected_scenes = (
            payload.get("expected_visual_scenes", [])
            if isinstance(payload, dict)
            else []
        )
        if not isinstance(existing, list):
            existing = []
        if not isinstance(expected_scenes, list):
            expected_scenes = []
    except (OSError, ValueError, TypeError):
        existing = []
        expected_scenes = []

    merged = list(existing)
    existing_by_identity = {
        (record.get("provider"), record.get("local_file")): record
        for record in merged
        if isinstance(record, dict)
    }
    assigned_count = 0
    for index, item in enumerate(local_materials):
        record = material._material_source_record(item, item.url)
        if not record.get("search_term"):
            scene_label = _ordered_scene_for_local_material(
                index, len(local_materials), expected_scenes
            )
            if scene_label:
                record["search_term"] = scene_label
                record["scene_assignment"] = "ordered_upload_distribution"
        identity = (record.get("provider"), record.get("local_file"))
        existing_record = existing_by_identity.get(identity)
        if existing_record is not None:
            if (
                record.get("scene_assignment") == "user_supplied_filename"
                and existing_record.get("scene_assignment") != "user_supplied_filename"
                and record.get("search_term")
            ):
                # A deliberate filename mapping must override a prior automatic
                # upload-order assignment for the same persisted local asset.
                existing_record["search_term"] = record["search_term"]
                existing_record["scene_assignment"] = "user_supplied_filename"
            elif not existing_record.get("search_term") and record.get("search_term"):
                existing_record["search_term"] = record["search_term"]
                existing_record["scene_assignment"] = record.get(
                    "scene_assignment", "user_supplied"
                )
                if record.get("scene_assignment") == "ordered_upload_distribution":
                    assigned_count += 1
            continue
        merged.append(record)
        existing_by_identity[identity] = record
        if record.get("scene_assignment") == "ordered_upload_distribution":
            assigned_count += 1
    if assigned_count:
        logger.info(
            "assigned unlabeled user uploads across expected narration scenes "
            f"in upload order: task_id={task_id}, count={assigned_count}"
        )
    material._persist_material_sources(task_id, merged)


def get_video_materials(
    task_id,
    params,
    video_terms,
    audio_duration,
    loomloom_video_request: loomloom.LoomLoomConfirmedVideoRequest | None = None,
    jalapeno_video_endpoint: volcengine_seedance.SeedanceEndpoint | None = None,
    codex_image_context: codex_image.CodexImageContext | None = None,
    approval_snapshot: dict | None = None,
):
    if approval_snapshot is None and bool(config.app.get("solo_stack_mode", False)):
        approval_snapshot = _snapshot_operator_approved_official_visuals(task_id)
    expected_visual_scenes = list(dict.fromkeys(
        term.strip() for term in (video_terms or [])
        if isinstance(term, str) and term.strip()
    ))
    if expected_visual_scenes:
        task_artifacts.patch_script_data(
            task_id,
            expected_visual_scenes=expected_visual_scenes,
        )

    local_materials = []
    if params.video_source in {"local", "free_multi"} and params.video_materials:
        logger.info("\n\n## preprocess user-supplied local materials")
        local_materials = video.preprocess_video(
            materials=params.video_materials,
            clip_duration=params.video_clip_duration,
            image_motion=params.image_motion,
        )

    if params.video_source == "local":
        if not local_materials:
            reviewed_visuals = _append_operator_approved_official_visuals(
                task_id, [], params, approval_snapshot=approval_snapshot
            )
            if reviewed_visuals:
                return reviewed_visuals
            _mark_task_failed(
                task_id,
                "materials",
                "no valid local video materials were found",
            )
            return None
        _append_local_material_source_records(task_id, local_materials)
        return [material_info.url for material_info in local_materials]
    elif params.video_source == "loomloom":
        if not isinstance(
            loomloom_video_request, loomloom.LoomLoomConfirmedVideoRequest
        ):
            _mark_task_failed(
                task_id,
                "materials",
                "LoomLoom video generation requires a confirmed quote",
            )
            return None

        request = loomloom_video_request
        logger.info(
            "\n\n## generating "
            f"{len(request.batch.input_rows)} video materials with LoomLoom"
        )
        run_id = ""
        try:
            request.validate()
            backend = loomloom.LoomLoomVideoBackend(request.settings)
            generation_progress.submitting("loomloom")
            execution = backend.execute(
                request.batch,
                client_request_id=request.client_request_id,
                listing_version_id=request.listing_version_id,
                confirm=True,
            )
            run_id = execution.run_id
            # execute 返回即表示付费任务已经由远端接受。必须先把 run ID 写入
            # 进程日志，即使 Redis 等状态后端随后不可用，运维人员仍能凭日志
            # 在胜算云侧定位任务，不能让唯一标识只存在于局部变量中。
            logger.info(
                "LoomLoom paid video run created: "
                f"task_id={task_id}, run_id={run_id}, "
                f"listing_version_id={request.listing_version_id}"
            )
            # 付费任务一旦创建就立即记录远端 ID。即使后续轮询超时，日志和任务
            # 状态仍能帮助用户或平台支持人员定位并找回已经生成的产物。状态后端
            # 故障只能降低可观测性，不能中断已经开始计费的远端任务和产物下载。
            _record_loomloom_run_reference(
                task_id=task_id,
                run_id=run_id,
                listing_version_id=request.listing_version_id,
            )
            backend.wait_for_run(run_id)
            return list(
                backend.download_video_results(
                    run_id,
                    utils.task_dir(task_id),
                )
            )
        except (loomloom.LoomLoomError, ValueError) as exc:
            _mark_task_failed(
                task_id,
                "materials",
                str(exc),
                details={
                    "loomloom_run_id": run_id,
                    "loomloom_listing_version_id": request.listing_version_id,
                },
            )
            return None
    else:
        logger.info(f"\n\n## downloading videos from {params.video_source}")
        generation_options = (
            {"jalapeno_video_endpoint": jalapeno_video_endpoint}
            if params.video_source == "jalapeno" and jalapeno_video_endpoint is not None
            else {}
        )
        if params.video_source == "codex_image":
            generation_options["codex_image_context"] = codex_image_context
        # 顺序匹配模式只在用户显式开启时生效。这里强制素材下载按关键词顺序
        # 轮询，避免某个早期关键词下载太多素材，把后续脚本主题挤出最终时间线。
        try:
            downloaded_videos = material.download_videos(
                task_id=task_id,
                search_terms=video_terms,
                source=params.video_source,
                video_aspect=params.video_aspect,
                video_concat_mode=(
                    VideoConcatMode.sequential
                    if params.match_materials_to_script
                    else params.video_concat_mode
                ),
                audio_duration=audio_duration * params.video_count,
                max_clip_duration=params.video_clip_duration,
                clip_speed=params.video_clip_speed,
                match_script_order=params.match_materials_to_script,
                image_motion=params.image_motion,
                # 素材阶段占用 40%~50%：每下完一个文件推进一次，慢速网络下
                # 进度条不再长时间停在 40%。
                progress_callback=_stage_progress_reporter(task_id, 40, 50),
                **generation_options,
            )
        except aigei.AigeiError as exc:
            _mark_task_failed(
                task_id, "materials", str(exc),
                details={"error_key": exc.key, "error_params": {"request_id": exc.request_id}},
            )
            return None
        except volcengine_seedance.VolcEngineSeedanceError as exc:
            # 未确认状态和已生成但下载失败都对应一个可在方舟控制台恢复的远端
            # 任务。统一从异常携带的 task_id 写入失败状态，避免不同异常分支
            # 各自维护恢复信息并在后续扩展时再次遗漏。
            remote_task_id = str(getattr(exc, "task_id", "") or "").strip()
            details = (
                {("jalapeno_task_id" if params.video_source == "jalapeno"
                  else "volcengine_seedance_task_id"): remote_task_id}
                if remote_task_id
                else None
            )
            _mark_task_failed(
                task_id,
                "materials",
                str(exc),
                details=details,
            )
            return None
        except (
            material.WaveSpeedUnconfirmedTaskError,
            material.WaveSpeedDownloadError,
        ) as exc:
            # Once a paid prediction exists, a polling or download failure must
            # leave its ID in task state. Earlier successful clips cannot turn
            # this incomplete run into an apparently completed video task.
            prediction_id = str(getattr(exc, "prediction_id", "") or "").strip()
            details = {"wavespeed_prediction_id": prediction_id} if prediction_id else None
            _mark_task_failed(task_id, "materials", str(exc), details=details)
            return None
        except material.OpenAIImagePaidResultError as exc:
            # A paid request with an uncertain response, failed result download,
            # or failed local render must stop before another image order.
            details = (
                {"error_key": exc.key, "error_params": exc.params}
                if isinstance(exc, material.CodexImageMaterialError)
                else None
            )
            _mark_task_failed(task_id, "materials", str(exc), details=details)
            return None
        except ofox.OFoxError as exc:
            # 与方舟同一恢复语义：未确认状态和已生成但下载失败都对应一个可在
            # OFox 控制台恢复的远端任务，统一从异常携带的 task_id 写入失败状态。
            remote_task_id = str(getattr(exc, "task_id", "") or "").strip()
            details = (
                {"ofox_task_id": remote_task_id} if remote_task_id else None
            )
            _mark_task_failed(
                task_id,
                "materials",
                str(exc),
                details=details,
            )
            return None
        except metaso_minimax.MetasoMiniMaxError as exc:
            # 秘塔任务与方舟任务使用不同的恢复入口和字段名，不能合并成一个
            # 模糊的 remote_task_id。保留明确 Provider 前缀便于 API、WebUI
            # 和运维日志直接定位对应平台。
            remote_task_id = str(getattr(exc, "task_id", "") or "").strip()
            details = (
                {"metaso_minimax_task_id": remote_task_id} if remote_task_id else None
            )
            _mark_task_failed(
                task_id,
                "materials",
                str(exc),
                details=details,
            )
            return None
        except infistar_video.InfistarVideoError as exc:
            remote_task_id = str(exc.task_id or "").strip()
            _mark_task_failed(
                task_id, "materials", str(exc),
                details={"infistar_task_id": remote_task_id} if remote_task_id else None,
            )
            return None
        except muapi.MuAPIError as exc:
            # MuAPI tasks are billable after acceptance.  Preserve the remote
            # request ID on any ambiguous or post-completion failure so the
            # user can recover it from the provider dashboard.
            remote_task_id = str(getattr(exc, "task_id", "") or "").strip()
            details = {"muapi_task_id": remote_task_id} if remote_task_id else None
            _mark_task_failed(
                task_id,
                "materials",
                str(exc),
                details=details,
            )
            return None
        except useapi.UseAPIError as exc:
            # useapi.net jobs spend credits on the user's own account once they
            # start. Keep the job ID on an unconfirmed or post-completion
            # failure so the user can look it up with GET /jobs on useapi.net.
            remote_task_id = str(getattr(exc, "task_id", "") or "").strip()
            details = {"useapi_job_id": remote_task_id} if remote_task_id else None
            _mark_task_failed(
                task_id,
                "materials",
                str(exc),
                details=details,
            )
            return None
        if not downloaded_videos and not local_materials:
            reviewed_visuals = _append_operator_approved_official_visuals(
                task_id, [], params, approval_snapshot=approval_snapshot
            )
            if reviewed_visuals:
                return reviewed_visuals
            _mark_task_failed(
                task_id,
                "materials",
                f"failed to download video materials from {params.video_source}",
            )
            return None
        if local_materials:
            _append_local_material_source_records(task_id, local_materials)
            downloaded_videos = [
                material_info.url for material_info in local_materials
            ] + (downloaded_videos or [])
        return downloaded_videos


def _record_loomloom_run_reference(
    *, task_id: str, run_id: str, listing_version_id: str
) -> bool | None:
    """
    尽最大努力保存已创建的付费 LoomLoom Run，不让状态故障中断远端任务。

    返回 True 表示保存成功，False 表示任务记录已经不存在，None 表示状态后端
    在有限重试后仍不可用。调用方无论得到哪种结果都应继续轮询和下载，因为
    execute 已经产生外部付费副作用，停止本地流程只会让产物更难找回。
    """
    fields = {
        "loomloom_run_id": run_id,
        "loomloom_listing_version_id": listing_version_id,
    }
    for attempt in range(1, _LOOMLOOM_STATE_WRITE_ATTEMPTS + 1):
        try:
            updated = sm.state.patch_task(task_id, **fields)
        except Exception as exc:
            if attempt >= _LOOMLOOM_STATE_WRITE_ATTEMPTS:
                logger.exception(
                    "failed to persist LoomLoom paid run after retries: "
                    f"task_id={task_id}, run_id={run_id}, attempts={attempt}, "
                    f"error={exc}"
                )
                return None
            logger.warning(
                "retry LoomLoom paid run state update: "
                f"task_id={task_id}, run_id={run_id}, attempt={attempt}, "
                f"error={exc}"
            )
            time.sleep(_LOOMLOOM_STATE_RETRY_DELAY_SECONDS)
            continue

        if updated is False:
            logger.warning(
                "could not persist LoomLoom paid run because task is missing: "
                f"task_id={task_id}, run_id={run_id}"
            )
        return updated

    return None


def _snapshot_operator_approved_official_visuals(task_id):
    """Freeze the official-visual review state before material preparation begins."""
    task_root = Path(utils.task_dir(task_id)).resolve()
    task_root.mkdir(parents=True, exist_ok=True)
    report_path = task_root / "product_research.json"
    snapshot_path = task_root / "official_visual_approval_snapshot.json"

    try:
        with report_path.open("r", encoding="utf-8") as handle:
            report = json.load(handle)
    except (OSError, ValueError, TypeError):
        report = {}

    assets = report.get("official_visual_assets", []) if isinstance(report, dict) else []
    if not isinstance(assets, list):
        assets = []
    snapshot = {
        "schema_version": 1,
        "captured_at_unix": time.time(),
        "assets": [asset for asset in assets if isinstance(asset, dict)],
    }

    descriptor = None
    temporary_path = None
    try:
        descriptor, temporary_path = tempfile.mkstemp(
            prefix=".official-visual-approval-",
            suffix=".tmp",
            dir=str(task_root),
        )
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            descriptor = None
            json.dump(snapshot, handle, ensure_ascii=False, sort_keys=True)
        os.replace(temporary_path, snapshot_path)
    except Exception as exc:
        if descriptor is not None:
            try:
                os.close(descriptor)
            except OSError:
                pass
        if temporary_path:
            try:
                os.remove(temporary_path)
            except OSError:
                pass
        raise RuntimeError(
            "could not persist the official-visual approval snapshot before "
            "material preparation"
        ) from exc

    logger.info(
        "captured immutable official-visual approval snapshot before material "
        f"preparation: task_id={task_id}, assets={len(snapshot['assets'])}"
    )
    return snapshot


def _append_operator_approved_official_visuals(
    task_id,
    downloaded_videos,
    params,
    *,
    approval_snapshot=None,
):
    """Render only assets approved in the immutable pre-material snapshot."""
    if not bool(config.app.get("solo_stack_mode", False)):
        return downloaded_videos
    if approval_snapshot is None:
        approval_snapshot = _snapshot_operator_approved_official_visuals(task_id)
    if not isinstance(approval_snapshot, dict):
        return downloaded_videos

    task_root = Path(utils.task_dir(task_id)).resolve()
    script_path = task_root / "script.json"
    try:
        with script_path.open("r", encoding="utf-8") as handle:
            script_data = json.load(handle)
    except (OSError, ValueError, TypeError) as exc:
        logger.info(
            "no scene metadata for reviewed official visuals: "
            f"task_id={task_id}, reason={type(exc).__name__}"
        )
        return downloaded_videos

    if not isinstance(script_data, dict):
        return downloaded_videos
    assets = approval_snapshot.get("assets", [])
    expected_scenes = script_data.get("expected_visual_scenes", [])
    existing_sources = script_data.get("material_sources", [])
    if not isinstance(assets, list) or not isinstance(expected_scenes, list):
        return downloaded_videos
    if not isinstance(existing_sources, list):
        existing_sources = []

    additions = []
    rendered_paths = []
    seen_files = {
        str(record.get("local_file"))
        for record in existing_sources
        if isinstance(record, dict) and record.get("local_file")
    }
    # A local-material fallback can attach the approved visual inside
    # get_video_materials(), then the task pipeline calls this function again.
    # Reuse a previously rendered, task-local clip only when its source digest,
    # scene, duration and motion settings all match this render.
    existing_rendered_visuals = {}
    existing_sources_changed = False
    requested_duration = int(params.video_clip_duration)
    requested_motion = getattr(params.image_motion, "value", params.image_motion)
    for record in existing_sources:
        if not isinstance(record, dict) or record.get("provider") != "official_visual_review":
            continue
        local_file = record.get("local_file")
        if (
            not isinstance(local_file, str)
            or not local_file
            or Path(local_file).name != local_file
            or "/" in local_file
            or "\\" in local_file
            or record.get("duration") != requested_duration
            or record.get("image_motion") != requested_motion
        ):
            continue
        existing_clip = (task_root / local_file).resolve()
        if task_root not in existing_clip.parents or not existing_clip.is_file():
            continue
        try:
            rendered_digest = hashlib.sha256(existing_clip.read_bytes()).hexdigest()
        except OSError:
            continue
        if rendered_digest != record.get("rendered_sha256"):
            continue
        key = (
            record.get("content_sha256"),
            record.get("scene_label"),
            requested_duration,
            requested_motion,
        )
        existing_rendered_visuals[key] = str(existing_clip)

    for asset_index, asset in enumerate(assets):
        if not isinstance(asset, dict):
            continue
        review = asset.get("visual_review")
        if (
            asset.get("rights_status") != "user_attested"
            or not asset.get("selected_for_manual_timeline_review")
            or not isinstance(review, dict)
            or review.get("status") != "user_attested"
            or review.get("approved_for_current_render") is not True
            or review.get("authenticity_confirmed") is not True
            or review.get("automatic_timeline_insertion") is not False
            or review.get("scene_label") != asset.get("scene_label")
            or asset.get("visual_authenticity_status") != "user_attested_against_source"
            or asset.get("rights_eligible_for_auto_use") is not False
            or not isinstance(asset.get("rights_basis"), str)
            or asset.get("rights_basis") not in {
                "user_owned",
                "permission_granted",
                "public_domain",
                "license_allows_commercial_reuse",
            }
            or not isinstance(asset.get("rights_reference"), str)
            or not asset.get("rights_reference").strip()
            or review.get("rights_basis") != asset.get("rights_basis")
            or review.get("rights_reference") != asset.get("rights_reference")
        ):
            continue

        scene_label = asset.get("scene_label")
        if not isinstance(scene_label, str) or scene_label not in expected_scenes:
            logger.warning(
                "skip operator-approved official visual with invalid scene mapping: "
                f"task_id={task_id}, asset_index={asset_index}"
            )
            continue
        relative_path = asset.get("local_path")
        if not isinstance(relative_path, str) or not relative_path:
            continue
        image_path = (task_root / relative_path).resolve()
        if task_root not in image_path.parents or not image_path.is_file():
            logger.warning(
                "skip operator-approved official visual outside task directory: "
                f"task_id={task_id}, asset_index={asset_index}"
            )
            continue
        try:
            digest = hashlib.sha256(image_path.read_bytes()).hexdigest()
        except OSError as exc:
            logger.warning(
                "cannot re-read operator-approved official visual: "
                f"task_id={task_id}, asset_index={asset_index}, "
                f"error={type(exc).__name__}"
            )
            continue
        if digest != asset.get("content_sha256") or digest != review.get("content_sha256"):
            logger.warning(
                "skip changed official visual after review: "
                f"task_id={task_id}, asset_index={asset_index}"
            )
            continue

        existing_render = existing_rendered_visuals.get(
            (digest, scene_label, requested_duration, requested_motion)
        )
        if existing_render:
            if existing_render not in (downloaded_videos or []) and existing_render not in rendered_paths:
                rendered_paths.append(existing_render)
            continue

        try:
            rendered_path = video.render_image_zoom_video(
                str(image_path),
                clip_duration=params.video_clip_duration,
                image_motion=params.image_motion,
            )
        except Exception as exc:
            logger.warning(
                "failed to render operator-approved official visual: "
                f"task_id={task_id}, asset_index={asset_index}, "
                f"error={type(exc).__name__}"
            )
            continue

        if not isinstance(rendered_path, str) or not os.path.isfile(rendered_path):
            logger.warning(
                "official visual renderer returned no file: "
                f"task_id={task_id}, asset_index={asset_index}"
            )
            continue
        try:
            rendered_digest = hashlib.sha256(Path(rendered_path).read_bytes()).hexdigest()
        except OSError as exc:
            logger.warning(
                "cannot verify rendered official visual: "
                f"task_id={task_id}, asset_index={asset_index}, "
                f"error={type(exc).__name__}"
            )
            continue
        local_file = path.basename(rendered_path)
        if local_file in seen_files:
            matching_record = next(
                (
                    record for record in existing_sources
                    if isinstance(record, dict)
                    and record.get("provider") == "official_visual_review"
                    and record.get("local_file") == local_file
                    and record.get("content_sha256") == digest
                    and record.get("scene_label") == scene_label
                    and record.get("duration") == requested_duration
                    and record.get("image_motion") == requested_motion
                ),
                None,
            )
            if matching_record is None:
                logger.warning(
                    "skip official visual whose rendered basename collides with "
                    f"an unrelated material: task_id={task_id}, asset_index={asset_index}"
                )
                continue
            if matching_record.get("rendered_sha256") != rendered_digest:
                matching_record["rendered_sha256"] = rendered_digest
                existing_sources_changed = True
            if rendered_path not in (downloaded_videos or []) and rendered_path not in rendered_paths:
                rendered_paths.append(rendered_path)
            continue
        rendered_paths.append(rendered_path)
        additions.append({
            "provider": "official_visual_review",
            "local_file": local_file,
            "duration": requested_duration,
            "image_motion": requested_motion,
            "rendered_sha256": rendered_digest,
            "search_term": scene_label,
            "source_page_url": asset.get("source_page_url"),
            "rights_status": "user_attested",
            "rights_basis": asset.get("rights_basis"),
            "rights_reference": asset.get("rights_reference"),
            "content_sha256": digest,
            "visual_reviewed_at": review.get("reviewed_at"),
            "timeline_approval": "operator_approved_manual",
            "scene_label": scene_label,
        })
        seen_files.add(local_file)

    if additions or existing_sources_changed:
        saved = task_artifacts.patch_script_data(
            task_id,
            material_sources=existing_sources + additions,
        )
        if not saved:
            logger.warning(
                "skip newly rendered official visuals because scene provenance "
                f"could not be persisted: task_id={task_id}"
            )
            rendered_paths = []
        elif additions:
            logger.info(
                "attached operator-approved official visuals to scene timeline: "
                f"task_id={task_id}, count={len(additions)}"
            )
    combined_paths = list(downloaded_videos or []) + rendered_paths
    if params.match_materials_to_script and combined_paths:
        scene_order = {
            scene: index
            for index, scene in enumerate(expected_scenes)
            if isinstance(scene, str) and scene
        }
        scene_groups = _get_material_source_groups(task_id, combined_paths)
        indexed_paths = list(enumerate(combined_paths))
        indexed_paths.sort(
            key=lambda pair: (
                scene_order.get(
                    scene_groups.get(pair[1], ""),
                    len(scene_order),
                ),
                pair[0],
            )
        )
        combined_paths = [file_path for _, file_path in indexed_paths]
    return combined_paths


def _get_material_source_groups(task_id: str, video_paths: list[str]) -> dict[str, str]:
    """Recover keyword groups from the downloaded material manifest."""
    try:
        with open(path.join(utils.task_dir(task_id), "script.json"), encoding="utf-8") as file:
            payload = json.load(file)
        groups = {
            record["local_file"]: record["search_term"]
            for record in payload.get("material_sources", [])
            if isinstance(record, dict)
            and isinstance(record.get("local_file"), str)
            and isinstance(record.get("search_term"), str)
            and record["search_term"]
        }
        return {
            file: groups[path.basename(file)]
            for file in video_paths
            if path.basename(file) in groups
        }
    except (OSError, ValueError, AttributeError, TypeError) as exc:
        logger.warning(f"Cannot read material keyword groups: task_id={task_id}, error={exc}")
        return {}


def _get_material_source_trim_ranges(
    task_id: str,
    video_paths: list[str],
) -> dict[str, dict[str, float | None]]:
    """Recover validated per-file trim ranges from the task material manifest."""
    try:
        with open(path.join(utils.task_dir(task_id), "script.json"), encoding="utf-8") as file:
            payload = json.load(file)
    except (OSError, ValueError, AttributeError, TypeError) as exc:
        logger.warning(
            f"Cannot read material trim ranges: task_id={task_id}, error={exc}"
        )
        return {}

    ranges: dict[str, dict[str, float | None]] = {}
    records = payload.get("material_sources", []) if isinstance(payload, dict) else []
    if not isinstance(records, list):
        return {}
    for record in records:
        if not isinstance(record, dict):
            continue
        local_file = record.get("local_file")
        if (
            record.get("provider") != "local"
            or record.get("rights_status") != "user_confirmed"
            or not isinstance(local_file, str)
            or not local_file
        ):
            continue
        if "trim_start_seconds" not in record and "trim_end_seconds" not in record:
            continue
        start = record.get("trim_start_seconds", 0.0)
        end = record.get("trim_end_seconds")
        if (
            isinstance(start, bool)
            or not isinstance(start, (int, float))
            or not math.isfinite(float(start))
            or float(start) < 0
        ):
            raise ValueError(f"invalid trim start for local material {local_file}")
        if end is not None and (
            isinstance(end, bool)
            or not isinstance(end, (int, float))
            or not math.isfinite(float(end))
            or float(end) <= float(start)
        ):
            raise ValueError(f"invalid trim end for local material {local_file}")
        ranges[local_file] = {
            "start_seconds": float(start),
            "end_seconds": float(end) if end is not None else None,
        }

    return {
        os.path.basename(video_path): ranges[os.path.basename(video_path)]
        for video_path in video_paths
        if os.path.basename(video_path) in ranges
    }


def generate_final_videos(
    task_id, params, downloaded_videos, audio_file, subtitle_path, audio_duration,
    *, partial_results: dict | None = None,
):
    """Record completed outputs even if a later clip raises before returning."""
    final_video_paths = []
    combined_video_paths = []
    warnings = []
    qa_reports = []
    if partial_results is not None:
        # The caller owns this snapshot so it can report completed files even
        # when the state backend fails during a progress/checkpoint write.
        partial_results.update(
            videos=final_video_paths, combined_videos=combined_video_paths,
            warnings=warnings,
        )
    allocate_batch_materials = params.video_count > 1 and params.video_source in {
        "pexels", "pixabay", "coverr", "aigei", "local"
    }
    source_usage = {}
    material_selections = []
    # Scene labels are needed for every script-matched render, including the
    # common single-video case. The previous batch-only lookup left hashed
    # download filenames as the only available labels, so motion graphics
    # silently skipped meaningful scene headings.
    # Explicit operator scene assignments remain meaningful in Solo Stack
    # even when generic stock-material matching is disabled. Preserve the
    # ordinary local-material behavior when Solo Stack mode is off.
    source_groups = (
        _get_material_source_groups(task_id, downloaded_videos)
        if (
            (params.match_materials_to_script and params.video_source != "local")
            or bool(config.app.get("solo_stack_mode", False))
        )
        else {}
    )
    source_trim_ranges = (
        _get_material_source_trim_ranges(task_id, downloaded_videos)
        if config.app.get("solo_stack_mode") is True
        else {}
    )
    if config.app.get("solo_stack_mode") is True:
        expected_trim_ranges = {}
        for local_material in params.video_materials or []:
            source_info = (
                local_material.source_info
                if isinstance(local_material.source_info, dict)
                else {}
            )
            if (
                local_material.provider != "local"
                or source_info.get("rights_status") != "user_confirmed"
            ):
                continue
            trim_start = source_info.get("trim_start_seconds", 0.0)
            trim_end = source_info.get("trim_end_seconds")
            if (
                isinstance(trim_start, bool)
                or not isinstance(trim_start, (int, float))
                or not math.isfinite(float(trim_start))
                or float(trim_start) < 0
            ):
                raise ValueError("local recording trim start is invalid")
            if trim_end is not None and (
                isinstance(trim_end, bool)
                or not isinstance(trim_end, (int, float))
                or not math.isfinite(float(trim_end))
                or float(trim_end) <= float(trim_start)
            ):
                raise ValueError("local recording trim end is invalid")
            if float(trim_start) > 0 or trim_end is not None:
                if not isinstance(local_material.url, str) or not local_material.url:
                    raise ValueError("trimmed local recording has no valid source path")
                expected_trim_ranges[os.path.basename(local_material.url)] = {
                    "start_seconds": float(trim_start),
                    "end_seconds": float(trim_end) if trim_end is not None else None,
                }
        for local_file, expected_range in expected_trim_ranges.items():
            if source_trim_ranges.get(local_file) != expected_range:
                raise RuntimeError(
                    "local recording trim provenance is missing or changed for "
                    f"{local_file}; refusing to render with different edit instructions"
                )
    video_music_provider = _VIDEO_MUSIC_PROVIDERS.get(params.bgm_type)
    video_music_requested = (
        video_music_provider is not None
        and bgm_service.should_use_bgm(params.bgm_type, params.bgm_volume)
    )
    # Matching preserves keyword order; batch allocation varies each keyword's candidates.
    if params.match_materials_to_script:
        video_concat_mode = VideoConcatMode.sequential
    elif params.video_count == 1:
        video_concat_mode = params.video_concat_mode
    else:
        video_concat_mode = VideoConcatMode.random
    video_transition_mode = params.video_transition_mode

    _progress = 50
    for i in range(params.video_count):
        index = i + 1
        if partial_results is not None:
            partial_results["failed_video_index"] = index
        combined_video_path = path.join(
            utils.task_dir(task_id), f"combined-{index}.mp4"
        )
        logger.info(f"\n\n## combining video: {index} => {combined_video_path}")
        used_video_paths = []
        batch_options = {}
        if source_groups:
            batch_options["source_groups"] = source_groups
        if source_trim_ranges:
            batch_options["source_trim_ranges"] = source_trim_ranges
        if allocate_batch_materials:
            batch_options.update(
                source_usage=source_usage,
                source_groups=source_groups,
                used_video_paths=used_video_paths,
            )
        # 每条视频占 50% 进度中的一份，合成与最终编码各占一半。片段处理是
        # 合成里最耗时的部分，逐段推进这一半的进度。
        combine_share = 50 / params.video_count / 2
        presenter_options = {}
        if (
            bool(config.app.get("solo_stack_mode", False))
            and bool(config.app.get("solo_stack_presenter_enabled", True))
        ):
            presenter_options = {
                "solo_stack_presenter_enabled": True,
                "presenter_direction": solo_stack_director.plan_performance(
                    video_script, params.video_subject
                ),
            }
        _render_backend.combine_videos(
            combined_video_path=combined_video_path,
            video_paths=downloaded_videos,
            audio_file=audio_file,
            video_aspect=params.video_aspect,
            video_fit_mode=params.video_fit_mode,
            local_video_zoom=params.local_video_zoom,
            local_video_zoom_amount=params.local_video_zoom_amount,
            video_concat_mode=video_concat_mode,
            video_transition_mode=video_transition_mode,
            max_clip_duration=params.video_clip_duration,
            threads=params.n_threads,
            clip_speed=params.video_clip_speed,
            progress_callback=_stage_progress_reporter(
                task_id, _progress, _progress + combine_share
            ),
            **batch_options,
            **presenter_options,
        )
        if allocate_batch_materials:
            selected_sources = list(dict.fromkeys(used_video_paths))
            reused_sources = [file for file in selected_sources if source_usage.get(file, 0)]
            for file in selected_sources:
                source_usage[file] = source_usage.get(file, 0) + 1
            material_selections.append({
                "video_index": index,
                "local_files": [path.basename(file) for file in used_video_paths],
                "reused_files": [path.basename(file) for file in reused_sources],
            })
            task_artifacts.patch_script_data(task_id, material_selections=material_selections)
            logger.info(
                f"Batch material allocation: video_index={index}, "
                f"sources={len(selected_sources)}, reused_sources={len(reused_sources)}"
            )
            if reused_sources:
                warnings.append({
                    "code": "batch_materials_reused",
                    "video_index": index,
                    "count": len(reused_sources),
                })

        _progress += 50 / params.video_count / 2
        sm.state.update_task(task_id, progress=_progress)

        final_video_path = path.join(utils.task_dir(task_id), f"final-{index}.mp4")

        # 视频配乐模式先明确禁用默认 BGM 解析，避免旧任务残留的 bgm_file 被
        # 误用。只有音量大于 0 才生成代理并调用付费 API；0 音量统一跳过。
        bgm_file_override = "" if video_music_provider else None
        if video_music_requested:
            service = video_music_provider["service"]
            display_name = video_music_provider["display_name"]
            warning_code = video_music_provider["warning_code"]
            generated_bgm_path = path.join(
                utils.task_dir(task_id),
                (f"{params.bgm_type}-bgm-{index}{video_music_provider['suffix']}"),
            )
            try:
                service.generate_bgm(
                    video_path=combined_video_path,
                    output_path=generated_bgm_path,
                    video_duration=audio_duration,
                    prompt=_get_video_music_prompt(params),
                )
                bgm_file_override = generated_bgm_path
            except video_music_provider["error_type"] as exc:
                # 视频、旁白和字幕都已生成时，第三方配乐临时失败不应浪费整条
                # 任务。当前视频明确禁用 BGM，并把降级结果返回 WebUI 提醒用户。
                logger.warning(
                    f"{display_name} BGM generation failed: task_id={task_id}, "
                    f"video_index={index}, error={exc}"
                )
                bgm_file_override = ""
                warnings.append({"code": warning_code, "video_index": index})

        logger.info(f"\n\n## generating video: {index} => {final_video_path}")
        bgm_mix_succeeded = _render_backend.generate_video(
            video_path=combined_video_path,
            audio_path=audio_file,
            subtitle_path=subtitle_path,
            output_file=final_video_path,
            params=params,
            bgm_file_override=bgm_file_override,
        )
        # A render is not accepted merely because MoviePy returned successfully.
        # Probe the exact MP4 and verify its streams, dimensions, duration, and SRT
        # timeline before exposing it as a completed output.
        qa_report = video_qa.inspect_rendered_video(
            final_video_path,
            expected_duration=audio_duration,
            expected_resolution=VideoAspect(params.video_aspect).to_resolution(),
            subtitle_path=(
                subtitle_path
                if params.subtitle_enabled and subtitle_path and os.path.isfile(subtitle_path)
                else None
            ),
            audio_path=final_video_path,
            strict_caption_readability=(
                config.app.get("solo_stack_mode") is True
                and params.subtitle_enabled
            ),
            require_subtitle_alignment=(
                params.subtitle_enabled
                and os.getenv("SOLO_STACK_REQUIRE_ASR_ALIGNMENT", "").strip().lower()
                in {"1", "true", "yes"}
            ),
        )
        # Verify the final edited timeline, not only the downloaded source files.
        # video.py writes exact post-transition segment boundaries alongside the
        # combined video; the final MP4 keeps the same visual timeline.
        scene_timeline = {"status": "not_applicable", "checked_segments": 0, "rejected_segments": []}
        scene_qa_required = (
            params.match_materials_to_script
            and os.getenv("SOLO_STACK_REQUIRE_FINAL_SCENE_QA", "").strip().lower()
            in {"1", "true", "yes"}
        )
        if params.match_materials_to_script:
            timeline_path = combined_video_path + ".timeline.json"
            try:
                with open(timeline_path, encoding="utf-8") as timeline_file:
                    timeline_payload = json.load(timeline_file)
                timeline_segments = timeline_payload.get("segments", [])
                labelled_segments = [
                    segment for segment in timeline_segments
                    if isinstance(segment, dict)
                    and isinstance(segment.get("scene"), str)
                    and segment.get("scene", "").strip()
                ]
                script_manifest_path = path.join(utils.task_dir(task_id), "script.json")
                with open(script_manifest_path, encoding="utf-8") as script_file:
                    script_manifest = json.load(script_file)
                expected_scenes = script_manifest.get("expected_visual_scenes", [])
                if not isinstance(expected_scenes, list):
                    expected_scenes = []
                scene_coverage = video_qa.inspect_scene_coverage(
                    expected_scenes, timeline_segments
                )
                missing_scenes = scene_coverage["missing_scenes"]
                scene_timeline = {
                    "status": "not_configured",
                    "checked_segments": 0,
                    **scene_coverage,
                    "rejected_segments": [],
                }
                if visual_verifier.verifier_configured():
                    scene_timeline["status"] = "checked"
                    for segment in labelled_segments:
                        verdict = visual_verifier.verify_video_segment(
                            final_video_path,
                            segment["scene"],
                            float(segment["start_seconds"]),
                            float(segment["end_seconds"]),
                        )
                        scene_timeline["checked_segments"] += 1
                        if not verdict.accepted:
                            scene_timeline["rejected_segments"].append({
                                "clip_index": segment.get("clip_index"),
                                "scene": segment["scene"],
                                "score": verdict.score,
                                "rationale": verdict.rationale[:300],
                            })
                    if scene_timeline["rejected_segments"]:
                        scene_timeline["status"] = "failed"
                else:
                    scene_timeline["status"] = "not_configured"
                if not labelled_segments:
                    scene_timeline["status"] = "no_scene_labels"
                elif not scene_coverage["expected_scenes"]:
                    scene_timeline["status"] = "no_expected_scenes"
                elif (
                    missing_scenes
                    or scene_timeline.get("unexpected_scenes")
                    or scene_timeline.get("scene_order_matches") is False
                    or scene_timeline.get("unlabelled_segments")
                ):
                    scene_timeline["status"] = "failed"
            except Exception as exc:
                scene_timeline = {
                    "status": "error",
                    "checked_segments": 0,
                    "error": f"{type(exc).__name__}: {exc}",
                    "rejected_segments": [],
                }
        scene_errors = []
        if scene_qa_required and scene_timeline["status"] != "checked":
            scene_errors.append(
                "final scene QA is required but is not configured or the timeline manifest is unavailable"
            )
        if scene_timeline["rejected_segments"]:
            scene_errors.append(
                f"{len(scene_timeline['rejected_segments'])} final timeline scene(s) failed visual relevance"
            )
        if scene_timeline.get("missing_scenes"):
            scene_errors.append(
                "final timeline is missing footage for narration scene(s): "
                + ", ".join(scene_timeline["missing_scenes"])
            )
        if scene_timeline.get("unexpected_scenes"):
            scene_errors.append(
                "final timeline contains scene label(s) outside the script: "
                + ", ".join(scene_timeline["unexpected_scenes"])
            )
        if scene_timeline.get("scene_order_matches") is False:
            scene_errors.append(
                "final timeline scene order does not match the script: "
                + " -> ".join(scene_timeline.get("present_scene_order", []))
            )
        if scene_timeline.get("unlabelled_segments"):
            scene_errors.append(
                "final timeline contains scene-unlabelled segment(s) at index: "
                + ", ".join(str(index) for index in scene_timeline["unlabelled_segments"])
            )
        qa_report = video_qa.VideoQAReport(
            passed=qa_report.passed and not scene_errors,
            checks={**qa_report.checks, "final_scene_timeline": scene_timeline},
            errors=tuple([*qa_report.errors, *scene_errors]),
        )
        qa_reports.append({
            **qa_report.to_dict(),
            "video_index": index,
            "file": path.basename(final_video_path),
        })
        task_artifacts.patch_script_data(task_id, final_video_qa=qa_reports)
        if not qa_report.passed:
            raise RuntimeError(
                "Final MP4 quality checks failed: " + "; ".join(qa_report.errors)
            )
        if (
            video_music_provider is not None
            and bgm_file_override
            and not bgm_mix_succeeded
        ):
            # 第三方已成功返回并通过 FFmpeg 校验，但 MoviePy 最终混音仍可能
            # 因运行环境失败。视频服务会保留无 BGM 成片；API 生成失败时
            # override 为空，因此不会重复追加警告。
            warnings.append(
                {
                    "code": video_music_provider["warning_code"],
                    "video_index": index,
                }
            )

        final_video_paths.append(final_video_path)
        combined_video_paths.append(combined_video_path)
        _progress += 50 / params.video_count / 2
        sm.state.update_task(
            task_id, progress=_progress, videos=list(final_video_paths),
            combined_videos=list(combined_video_paths), warnings=list(warnings) or None,
        )

    return final_video_paths, combined_video_paths, warnings


def _patch_cross_post_state(task_id: str, **kwargs) -> bool | None:
    """安全更新发布字段；短暂状态后端故障时有限重试。"""
    for attempt in range(1, _CROSS_POST_STATE_WRITE_ATTEMPTS + 1):
        try:
            return sm.state.patch_task(task_id, **kwargs)
        except Exception as exc:
            # Redis 短暂断连不应让任务永久停留在 pending/processing。发布状态
            # 写入频率很低，这里使用固定次数和短等待即可覆盖瞬时故障，同时
            # 避免后台线程无限阻塞。最后一次失败保留完整堆栈便于定位。
            if attempt >= _CROSS_POST_STATE_WRITE_ATTEMPTS:
                logger.exception(
                    f"failed to update cross-post state after retries, "
                    f"task_id: {task_id}, fields: {', '.join(kwargs)}, "
                    f"attempts: {attempt}, error: {exc}"
                )
                return None

            logger.warning(
                f"retry cross-post state update, task_id: {task_id}, "
                f"fields: {', '.join(kwargs)}, attempt: {attempt}, error: {exc}"
            )
            time.sleep(_CROSS_POST_STATE_RETRY_DELAY_SECONDS)

    return None


def _record_cross_post_failure(
    task_id: str,
    error: Exception,
    results: list[dict] | None = None,
) -> None:
    """尽最大努力保存发布失败；状态后端不可用时由日志保留诊断信息。"""
    updated = _patch_cross_post_state(
        task_id,
        cross_post_state=const.CROSS_POST_STATE_FAILED,
        cross_post_results=results or None,
        cross_post_error=str(error),
        cross_post_owner=None,
    )
    if updated is False:
        logger.warning(f"discard cross-post failure for missing task: {task_id}")


def _ensure_cross_post_terminal_state(task_id: str) -> None:
    """Future 结束后把仍处于活动态的任务收敛为失败。"""
    try:
        task = sm.state.get_task(task_id)
    except Exception as exc:
        # 此处已经是 Future 的最终回调，没有后续同步调用方可以处理异常。
        # 状态后端恢复后，下一次进程启动仍会通过恢复逻辑处理遗留状态。
        logger.exception(
            f"failed to verify final cross-post state, task_id: {task_id}, error: {exc}"
        )
        return

    if not task or task.get("cross_post_state") not in _ACTIVE_CROSS_POST_STATES:
        return

    logger.warning(
        f"cross-post worker ended without terminal state, task_id: {task_id}, "
        f"state: {task.get('cross_post_state')}"
    )
    _record_cross_post_failure(
        task_id,
        RuntimeError("cross-post worker ended without persisting a terminal state"),
        task.get("cross_post_results"),
    )


def recover_interrupted_cross_posts(page_size: int = 100) -> int | None:
    """
    将进程重启后无法恢复的发布任务标记为失败。

    跨平台发布使用当前进程内的线程池，不是持久化任务队列。进程启动时，
    Redis 中残留的 pending/processing 不会自动继续执行；如果继续把它们视为
    运行中，用户将永久无法删除任务。这里仅收集一次任务 ID，再读取当前状态；
    不能跨多次 Redis SCAN 按页码推进，否则扫描顺序变化会漏掉遗留任务。
    只处理当前进程没有对应 Future 的活动记录，并保留已经生成的视频结果。
    """
    recovered = 0
    try:
        task_ids = sm.state.list_task_ids(scan_count=page_size)
        for task_id in task_ids:
            # 扫描之后任务可能已被删除或转为终态；以最新状态决定是否恢复，
            # 不能使用扫描时的旧快照覆盖已经完成的发布结果。
            task = sm.state.get_task(task_id)
            if (
                not task
                or task.get("cross_post_state") not in _ACTIVE_CROSS_POST_STATES
                or _is_cross_post_active_in_process(task_id)
                or _is_cross_post_owner_alive(task.get("cross_post_owner"))
            ):
                continue

            updated = _patch_cross_post_state(
                task_id,
                cross_post_state=const.CROSS_POST_STATE_FAILED,
                cross_post_error=_INTERRUPTED_CROSS_POST_ERROR,
                cross_post_owner=None,
            )
            if updated is True:
                recovered += 1
    except Exception as exc:
        logger.exception(f"failed to recover interrupted cross-post tasks: {exc}")
        return None

    if recovered:
        logger.warning(f"recovered interrupted cross-post tasks: {recovered}")
    return recovered


def _safe_attribution_https_url(value: object) -> str:
    """Accept only plain HTTPS URLs for user-visible source and licence credits."""
    if not isinstance(value, str) or not value.strip():
        return ""
    raw = value.strip()
    try:
        parsed = urlsplit(raw)
        port = parsed.port
    except ValueError:
        return ""
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or port not in (None, 443)
    ):
        return ""
    return raw


def _clean_attribution_text(value: object, limit: int = 500) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.split())[:limit]


def _build_solo_stack_attribution_block(
    task_id: str,
    video_paths: tuple[str, ...] | list[str],
) -> str:
    """
    Validate the persisted media-rights manifest before automatic publishing.

    CC BY/Coverr-style required credits are included in the destination caption.
    User-attested official visuals retain their source and rights reference.
    Missing or unresolved rights metadata blocks auto-publishing; it never
    retroactively blocks a completed local render.
    """
    manifest_path = Path(utils.task_dir(task_id)) / "script.json"
    try:
        with manifest_path.open("r", encoding="utf-8") as manifest_file:
            manifest = json.load(manifest_file)
    except (OSError, ValueError, TypeError) as exc:
        raise RuntimeError(
            "Solo Stack publishing is blocked because the media-rights manifest "
            "could not be read."
        ) from exc

    records = manifest.get("material_sources") if isinstance(manifest, dict) else None
    if not isinstance(records, list) or not records:
        raise RuntimeError(
            "Solo Stack publishing is blocked because no persisted media-rights "
            "records are available."
        )
    if not isinstance(video_paths, (list, tuple)) or not video_paths:
        raise RuntimeError(
            "Solo Stack publishing is blocked because final video paths are missing."
        )

    # Attribute only media actually used in the final MP4s. The compositor
    # writes the timeline beside each combined-N.mp4; the task state preserves
    # that exact path alongside final-N.mp4 for the background publishing worker.
    task_root = Path(utils.task_dir(task_id)).resolve()
    try:
        task_state = sm.state.get_task(task_id)
    except Exception as exc:
        raise RuntimeError(
            "Solo Stack publishing is blocked because the task's combined-video "
            "manifest could not be read."
        ) from exc
    combined_video_paths = (
        task_state.get("combined_videos") if isinstance(task_state, dict) else None
    )
    if (
        not isinstance(combined_video_paths, list)
        or len(combined_video_paths) != len(video_paths)
        or not combined_video_paths
    ):
        raise RuntimeError(
            "Solo Stack publishing is blocked because combined-video timeline "
            "paths are missing from task state."
        )

    used_files = set()
    for final_video_path, combined_video_path in zip(video_paths, combined_video_paths):
        final_file = Path(final_video_path)
        if not final_file.is_absolute():
            final_file = task_root / final_file
        final_file = final_file.resolve()
        if task_root not in final_file.parents:
            raise RuntimeError(
                "Solo Stack publishing is blocked: a final video is outside its task directory."
            )

        video_file = Path(combined_video_path)
        if not video_file.is_absolute():
            video_file = task_root / video_file
        video_file = video_file.resolve()
        if task_root not in video_file.parents:
            raise RuntimeError(
                "Solo Stack publishing is blocked: a combined video is outside its task directory."
            )
        expected_combined_name = (
            "combined-" + final_file.name.removeprefix("final-")
        )
        if (
            not final_file.name.startswith("final-")
            or video_file.name != expected_combined_name
        ):
            raise RuntimeError(
                "Solo Stack publishing is blocked because final and combined video "
                "paths do not identify the same render index."
            )
        timeline_path = Path(f"{video_file}.timeline.json").resolve()
        if task_root not in timeline_path.parents:
            raise RuntimeError(
                "Solo Stack publishing is blocked: a timeline sidecar is outside its task directory."
            )
        if not timeline_path.is_file():
            raise RuntimeError(
                "Solo Stack publishing is blocked because a final video timeline "
                "is missing."
            )
        try:
            with timeline_path.open("r", encoding="utf-8") as timeline_file:
                timeline_payload = json.load(timeline_file)
        except (OSError, ValueError, TypeError) as exc:
            raise RuntimeError(
                "Solo Stack publishing is blocked because a final video timeline "
                "could not be read."
            ) from exc
        segments = (
            timeline_payload.get("segments")
            if isinstance(timeline_payload, dict)
            else None
        )
        if not isinstance(segments, list) or not segments:
            raise RuntimeError(
                "Solo Stack publishing is blocked because a final video timeline "
                "has no source segments."
            )
        for segment in segments:
            source_file = (
                segment.get("source_file") if isinstance(segment, dict) else None
            )
            if not isinstance(source_file, str) or not source_file.strip():
                raise RuntimeError(
                    "Solo Stack publishing is blocked because a timeline segment "
                    "has no source-file provenance."
                )
            source_name = Path(source_file).name
            if not source_name or source_name in {".", ".."}:
                raise RuntimeError(
                    "Solo Stack publishing is blocked because a timeline source "
                    "filename is invalid."
                )
            used_files.add(source_name)

    records_by_file = {}
    for record in records:
        if not isinstance(record, dict):
            raise RuntimeError("Solo Stack publishing is blocked: a media-rights record is invalid.")
        local_file = record.get("local_file")
        if not isinstance(local_file, str) or not local_file.strip():
            continue
        local_file = Path(local_file).name
        if local_file not in used_files:
            continue
        if local_file in records_by_file:
            raise RuntimeError(
                "Solo Stack publishing is blocked because a rendered media filename "
                "has ambiguous source-rights records."
            )
        records_by_file[local_file] = record

    missing_records = sorted(used_files - set(records_by_file))
    if missing_records:
        raise RuntimeError(
            "Solo Stack publishing is blocked because rendered timeline media "
            "is missing source-rights records: " + ", ".join(missing_records)
        )

    credits = []
    seen = set()
    allowed_official_bases = {
        "user_owned",
        "permission_granted",
        "public_domain",
        "license_allows_commercial_reuse",
    }
    for local_file in sorted(used_files):
        record = records_by_file[local_file]
        provider = record.get("provider")
        if provider == "official_visual_review":
            rights_basis = record.get("rights_basis")
            rights_reference = _clean_attribution_text(record.get("rights_reference"))
            source_url = _safe_attribution_https_url(record.get("source_page_url"))
            scene = _clean_attribution_text(
                record.get("scene_label") or record.get("search_term") or "product visual",
                limit=160,
            )
            if (
                record.get("rights_status") != "user_attested"
                or rights_basis not in allowed_official_bases
                or not rights_reference
                or not source_url
            ):
                raise RuntimeError(
                    "Solo Stack publishing is blocked: an approved official visual "
                    "has incomplete source or rights-reference metadata."
                )
            line = (
                f"- Official visual for {scene}: {source_url}; "
                f"rights basis: {rights_basis}; reference: {rights_reference}"
            )
        else:
            if record.get("rights_eligible_for_auto_use") is not True:
                raise RuntimeError(
                    "Solo Stack publishing is blocked: a rendered media asset is not "
                    "eligible for automatic use under its recorded rights status."
                )
            attribution_required = record.get("attribution_required")
            if not isinstance(attribution_required, bool):
                raise RuntimeError(
                    "Solo Stack publishing is blocked: a media asset has no verified "
                    "attribution requirement status."
                )
            if not attribution_required:
                continue

            attribution = _clean_attribution_text(record.get("attribution_text"))
            license_name = _clean_attribution_text(record.get("license_name"), limit=160)
            source_url = _safe_attribution_https_url(record.get("source_page"))
            license_url = _safe_attribution_https_url(record.get("license_url"))
            if not attribution or not license_name or not source_url or not license_url:
                raise RuntimeError(
                    "Solo Stack publishing is blocked: a required media attribution "
                    "is missing its creator, source page or licence reference."
                )
            line = (
                f"- {attribution}. Source: {source_url}. "
                f"Licence: {license_name} ({license_url})"
            )

        if line not in seen:
            seen.add(line)
            credits.append(line)

    if not credits:
        return ""
    return "Sources and required attribution:\n" + "\n".join(credits)


def _append_attribution_block(
    description: object,
    attribution_block: str,
    *,
    max_chars: int,
    field_name: str,
) -> str:
    base = description if isinstance(description, str) else ""
    combined = f"{base.rstrip()}\n\n{attribution_block}".strip()
    if len(combined) > max_chars:
        raise RuntimeError(
            f"Solo Stack publishing is blocked: required source credits exceed "
            f"the {field_name} character limit."
        )
    return combined


def _run_cross_post(
    task_id: str,
    video_paths: tuple[str, ...],
    video_subject: str,
    video_script: str,
    video_language: str,
    platforms: tuple[str, ...],
    youtube_privacy_status: str,
    youtube_made_for_kids: bool = False,
    youtube_contains_synthetic_media: bool | None = None,
    upload_account: dict | None = None,
    youtube_thumbnail_paths: tuple[str | None, ...] | None = None,
    youtube_thumbnail_required: bool = False,
) -> None:
    """后台执行跨平台发布，并只补充发布相关的任务字段。"""
    results = []
    try:
        state_updated = _patch_cross_post_state(
            task_id,
            cross_post_state=const.CROSS_POST_STATE_PROCESSING,
            cross_post_error=None,
            cross_post_owner=_cross_post_process_owner,
        )
        if state_updated is not True:
            # False 表示任务已删除，None 表示状态后端暂时不可用。两种情况都
            # 不应继续调用第三方接口，否则用户无法查询或控制这次发布。
            if state_updated is False:
                logger.warning(f"skip cross-post for missing task: {task_id}")
            else:
                _record_cross_post_failure(
                    task_id,
                    RuntimeError("failed to persist cross-post processing state"),
                )
            return

        logger.info(
            f"cross-post started, task_id: {task_id}, platforms: {', '.join(platforms)}"
        )
        solo_stack_mode = (
            upload_account.get("solo_stack_mode") is True
            if isinstance(upload_account, dict) and "solo_stack_mode" in upload_account
            else config.app.get("solo_stack_mode") is True
        )
        has_youtube = any(platform.startswith("youtube") for platform in platforms)
        attribution_block = (
            _build_solo_stack_attribution_block(task_id, video_paths)
            if solo_stack_mode and platforms
            else ""
        )
        if (
            has_youtube
            and youtube_thumbnail_required
            and (
                youtube_thumbnail_paths is None
                or len(youtube_thumbnail_paths) != len(video_paths)
                or any(
                    not isinstance(item, str) or not item or not Path(item).is_file()
                    for item in youtube_thumbnail_paths
                )
            )
        ):
            raise RuntimeError(
                "YouTube publishing is blocked because a required generated thumbnail is missing."
            )
        youtube_extra = None
        post_title = video_subject or "Check out this video! #shorts #viral"
        if platforms:
            social_platform = "youtube_shorts"
            if not has_youtube:
                first = (platforms[0] or "").strip().lower()
                # llm.py resolves unknown ids to its default platform.
                social_platform = _CROSS_POST_SOCIAL_PLATFORMS.get(first, first)
            metadata = llm.generate_social_metadata(
                video_subject=video_subject,
                video_script=video_script,
                language=video_language or "",
                platform=social_platform,
            )
            if has_youtube:
                youtube_description = metadata.get("caption", "")
                if attribution_block:
                    youtube_description = _append_attribution_block(
                        youtube_description,
                        attribution_block,
                        max_chars=5000,
                        field_name="YouTube description",
                    )
                youtube_extra = {
                    "youtube_title": metadata.get("title", video_subject),
                    "youtube_description": youtube_description,
                    "tags": metadata.get("hashtags", []),
                    "privacyStatus": youtube_privacy_status,
                    "selfDeclaredMadeForKids": youtube_made_for_kids,
                    "containsSyntheticMedia": youtube_contains_synthetic_media,
                }
            post_title = (
                metadata.get("caption")
                or metadata.get("title")
                or video_subject
                or "Check out this video! #shorts #viral"
            )
            if attribution_block and any(
                not platform.startswith("youtube") for platform in platforms
            ):
                post_title = _append_attribution_block(
                    post_title,
                    attribution_block,
                    max_chars=2200,
                    field_name="social caption",
                )

        for video_index, video_path in enumerate(video_paths):
            pending_result_index = None
            per_video_youtube_extra = dict(youtube_extra or {})
            if (
                has_youtube
                and youtube_thumbnail_paths is not None
                and video_index < len(youtube_thumbnail_paths)
                and youtube_thumbnail_paths[video_index]
            ):
                per_video_youtube_extra["thumbnail_path"] = youtube_thumbnail_paths[video_index]

            def record_background_request(request_id: str) -> None:
                nonlocal pending_result_index
                # Persist the remote handle before polling. If this process
                # exits mid-upload, recovery can expose the ID to the user.
                pending_result_index = len(results)
                results.append(
                    {
                        "video_index": pending_result_index + 1,
                        "request_id": request_id,
                        "status": "processing",
                    }
                )
                if _patch_cross_post_state(
                    task_id, cross_post_results=list(results)
                ) is not True:
                    logger.warning(
                        "could not persist background upload request ID: "
                        f"task_id={task_id}, request_id={request_id}"
                    )

            upload_kwargs = {}
            if upload_account is not None:
                upload_kwargs["account"] = upload_account
            result = upload_post.cross_post_video(
                video_path=video_path,
                title=post_title,
                platforms=list(platforms),
                youtube_extra=per_video_youtube_extra or None,
                on_background_start=record_background_request,
                **upload_kwargs,
            )
            if not isinstance(result, dict):
                result = {
                    "success": False,
                    "error": "Upload-Post returned an invalid response",
                }
            if pending_result_index is None:
                results.append(result)
            else:
                results[pending_result_index] = result

        failures = [result for result in results if not result.get("success")]
        if failures:
            error_messages = [
                str(
                    result.get("error")
                    or result.get("message")
                    or "unknown upload error"
                )
                for result in failures
            ]
            cross_post_state = const.CROSS_POST_STATE_FAILED
            cross_post_error = "; ".join(error_messages)
            logger.warning(
                f"cross-post completed with failures, task_id: {task_id}, "
                f"failed: {len(failures)}, total: {len(results)}"
            )
        else:
            cross_post_state = const.CROSS_POST_STATE_COMPLETE
            cross_post_error = None
            logger.success(
                f"cross-post completed, task_id: {task_id}, videos: {len(results)}"
            )

        state_updated = _patch_cross_post_state(
            task_id,
            cross_post_state=cross_post_state,
            cross_post_results=results,
            cross_post_error=cross_post_error,
            cross_post_owner=None,
        )
        if state_updated is False:
            logger.warning(f"discard cross-post result for missing task: {task_id}")
        elif state_updated is None:
            # 上传已经结束但结果没有持久化时，不能继续保留 processing。
            # 失败状态写入会再次经过有限重试，至少让调用方得到明确终态。
            _record_cross_post_failure(
                task_id,
                RuntimeError("failed to persist final cross-post result"),
                results,
            )
    except Exception as exc:
        # 发布失败只影响发布状态，不能反向覆盖已经完成的视频任务。
        # 异常原文写入任务状态，API 调用方无需访问服务端日志也能定位问题。
        logger.exception(f"cross-post failed, task_id: {task_id}, error: {exc}")
        _record_cross_post_failure(task_id, exc, results)


def _run_cross_post_with_slot(*args) -> None:
    """执行发布任务，并确保成功、失败或异常时都会归还队列容量。"""
    try:
        _run_cross_post(*args)
    except Exception as exc:
        # _run_cross_post 已处理预期异常；这里是最后一道保护，避免未来新增
        # 逻辑抛出的异常只保存在无人读取的 Future 中。
        task_id = str(args[0]) if args else "unknown"
        logger.exception(f"cross-post worker crashed, task_id: {task_id}, error: {exc}")
        if args:
            _record_cross_post_failure(task_id, exc)
    finally:
        _cross_post_slots.release()


def _finalize_cross_post_future(task_id: str, future: Future) -> None:
    """清理 Future 注册，并确保取消、异常和状态写入失败都能收敛。"""
    _unregister_cross_post_future(task_id, future)

    try:
        error = future.exception()
    except CancelledError:
        logger.warning(f"cross-post future was cancelled, task_id: {task_id}")
        # Future 在开始执行前被取消时，worker 的 finally 不会运行，因此需要
        # 在回调中归还队列容量，并把持久化状态改为失败。
        _cross_post_slots.release()
        _record_cross_post_failure(
            task_id,
            RuntimeError("cross-post job was cancelled before execution"),
        )
        return
    except Exception as exc:
        logger.exception(
            f"failed to inspect cross-post future, task_id: {task_id}, error: {exc}"
        )
        _ensure_cross_post_terminal_state(task_id)
        return

    if error is not None:
        logger.error(
            f"cross-post future failed, task_id: {task_id}, "
            f"error: {type(error).__name__}: {error}"
        )

    _ensure_cross_post_terminal_state(task_id)


def _schedule_cross_post(
    task_id: str,
    video_paths: list[str],
    params: VideoParams,
    video_script: str,
    platforms: list[str],
    youtube_privacy_status: str,
    youtube_made_for_kids: bool = False,
    youtube_contains_synthetic_media: bool | None = None,
    youtube_thumbnail_paths: list[str | None] | None = None,
    youtube_thumbnail_required: bool = False,
) -> str | None:
    """提交后台发布任务；成功返回 None，调度失败返回可查询的错误原因。"""
    if (
        any(platform.startswith("youtube") for platform in platforms)
        and not isinstance(youtube_contains_synthetic_media, bool)
    ):
        error = "Choose Yes or No for YouTube's realistic synthetic-content disclosure before publishing."
        _patch_cross_post_state(
            task_id,
            cross_post_state=const.CROSS_POST_STATE_FAILED,
            cross_post_error=error,
            cross_post_owner=None,
        )
        return error

    if (
        any(platform.startswith("youtube") for platform in platforms)
        and youtube_thumbnail_required
        and (
            not isinstance(youtube_thumbnail_paths, list)
            or len(youtube_thumbnail_paths) != len(video_paths)
            or any(
                not isinstance(item, str) or not item or not Path(item).is_file()
                for item in youtube_thumbnail_paths
            )
        )
    ):
        error = "YouTube publishing is blocked because a required generated thumbnail is missing."
        _patch_cross_post_state(
            task_id,
            cross_post_state=const.CROSS_POST_STATE_FAILED,
            cross_post_error=error,
            cross_post_owner=None,
        )
        return error

    if not _cross_post_slots.acquire(blocking=False):
        error = "cross-post queue is full; publishing was skipped"
        logger.warning(
            f"skip cross-post because queue is full, task_id: {task_id}, "
            f"capacity: {_cross_post_max_pending_tasks}"
        )
        _patch_cross_post_state(
            task_id,
            cross_post_state=const.CROSS_POST_STATE_FAILED,
            cross_post_error=error,
            cross_post_owner=None,
        )
        return error

    try:
        future = _cross_post_executor.submit(
            _run_cross_post_with_slot,
            task_id,
            tuple(video_paths),
            params.video_subject or "",
            video_script,
            params.video_language or "",
            tuple(platforms),
            youtube_privacy_status,
            youtube_made_for_kids,
            youtube_contains_synthetic_media,
            upload_post.upload_post_service.snapshot_account(),
            tuple(youtube_thumbnail_paths or ()),
            bool(youtube_thumbnail_required),
        )
        _register_cross_post_future(task_id, future)
        future.add_done_callback(partial(_finalize_cross_post_future, task_id))
    except RuntimeError as exc:
        _unregister_cross_post_future(task_id)
        _cross_post_slots.release()
        logger.exception(
            f"failed to schedule cross-post, task_id: {task_id}, error: {exc}"
        )
        _patch_cross_post_state(
            task_id,
            cross_post_state=const.CROSS_POST_STATE_FAILED,
            cross_post_error=f"failed to schedule cross-post: {exc}",
            cross_post_owner=None,
        )
        return f"failed to schedule cross-post: {exc}"

    return None


def _generate_solo_stack_thumbnails(
    task_id: str,
    final_video_paths: list[str],
    video_subject: str,
) -> tuple[list[str | None], list[dict], list[str]]:
    """Create real-frame covers and persist their provenance before publishing."""
    thumbnail_paths: list[str | None] = [None] * len(final_video_paths)
    thumbnail_records: list[dict] = []
    thumbnail_warnings: list[str] = []
    if (
        config.app.get("solo_stack_mode") is not True
        or config.app.get("solo_stack_thumbnail_enabled", True) is not True
    ):
        return thumbnail_paths, thumbnail_records, thumbnail_warnings

    headline = str(
        config.app.get("solo_stack_thumbnail_headline") or video_subject or ""
    )
    frame_offset = config.app.get("solo_stack_thumbnail_frame_offset_seconds", 0.5)
    for index, final_path in enumerate(final_video_paths):
        destination = Path(utils.task_dir(task_id)) / (
            f"solo-stack-thumbnail-{index + 1}.jpg"
        )
        try:
            record = thumbnail.generate_solo_stack_thumbnail(
                final_path,
                destination,
                headline,
                frame_offset_seconds=frame_offset,
            )
            record = dict(record)
            record["video_index"] = index + 1
            thumbnail_paths[index] = record["path"]
            thumbnail_records.append(record)
        except Exception as exc:
            message = (
                f"thumbnail {index + 1} could not be generated "
                f"({type(exc).__name__})"
            )
            thumbnail_warnings.append(message)
            logger.warning(f"task {task_id}: {message}")

    if thumbnail_records:
        try:
            if task_artifacts.patch_script_data(
                task_id,
                solo_stack_thumbnails=thumbnail_records,
            ) is not True:
                raise RuntimeError("thumbnail provenance update was not persisted")
        except Exception as exc:
            message = f"thumbnail provenance could not be persisted ({type(exc).__name__})"
            thumbnail_warnings.append(message)
            thumbnail_paths = [None] * len(final_video_paths)
            logger.warning(f"task {task_id}: {message}")

    return thumbnail_paths, thumbnail_records, thumbnail_warnings


def _run_pipeline(
    task_id,
    params: VideoParams,
    stop_at: str = "video",
    voice_preview: dict | None = None,
    loomloom_video_request: loomloom.LoomLoomConfirmedVideoRequest | None = None,
    allow_server_file_input: bool = False,
    voxcpm_reference_audio: bytes | None = None,
    voxcpm_prompt_audio: bytes | None = None,
    voxcpm_prompt_text: str = "",
    jalapeno_video_endpoint: volcengine_seedance.SeedanceEndpoint | None = None,
    codex_image_context: codex_image.CodexImageContext | None = None,
):
    logger.info(f"start task: {task_id}, stop_at: {stop_at}")
    sm.state.update_task(
        task_id, state=const.TASK_STATE_PROCESSING, progress=5,
        failed_stage=None, error=None, error_key=None, error_params=None,
        videos=[], combined_videos=[], warnings=None, failed_video_index=None,
        generation_started_at=time.time(),
    )

    generation_progress.stage("preparing")

    if stop_at == "video" and params.subtitle_enabled:
        try:
            video.validate_subtitle_colors(params)
        except ValueError as exc:
            return _mark_task_failed(task_id, "preflight", str(exc))

    if stop_at == "video" and params.video_aspect is None:
        # The API and the CLI reject a null aspect ratio. A /videos task that
        # was queued in Redis before the API did restores as VideoParams and
        # still holds it; the render would fail on it after the script,
        # narration and material steps.
        return _mark_task_failed(task_id, "preflight", "video_aspect cannot be null")

    if stop_at in {"materials", "video"} and params.video_source not in _SUPPORTED_VIDEO_SOURCES:
        return _mark_task_failed(
            task_id, "preflight", f"unsupported video source: {params.video_source!r}"
        )

    if bool(config.app.get("solo_stack_mode", False)):
        if stop_at in {"materials", "video"}:
            try:
                solo_stack_policy.validate_video_source(params.video_source)
            except ValueError as exc:
                return _mark_task_failed(task_id, "preflight", str(exc))

        if stop_at in {"audio", "subtitle", "materials", "video"}:
            try:
                solo_stack_policy.validate_tts_voice(params.voice_name)
            except ValueError as exc:
                return _mark_task_failed(task_id, "preflight", str(exc))

        if stop_at == "video":
            try:
                solo_stack_policy.validate_bgm_source(params.bgm_type)
            except ValueError as exc:
                return _mark_task_failed(task_id, "preflight", str(exc))

    if stop_at in {"materials", "video"} and params.video_source == "aigei" and not aigei.api_key():
        error = aigei.AigeiError("key_required")
        return _mark_task_failed(
            task_id, "preflight", str(error), details={"error_key": error.key}
        )

    if (
        stop_at in {"materials", "video"}
        and params.video_source == "volcengine_seedance"
        and not volcengine_seedance.is_enabled()
    ):
        return _mark_task_failed(
            task_id,
            "preflight",
            "Volcano Engine Seedance requires an Ark API key",
        )

    if stop_at in {"materials", "video"} and params.video_source == "codex_image":
        try:
            if codex_image_context is None:
                codex_image_context = codex_image.capture_context()
            codex_image.assert_current(codex_image_context)
        except codex_oauth.CodexError as exc:
            return _mark_task_failed(
                task_id,
                "preflight",
                str(exc),
                details={"error_key": exc.key, "error_params": exc.params},
            )

    if stop_at in {"materials", "video"} and params.video_source == "jalapeno":
        try:
            # WebUI 已确认的配置跟随任务；其它入口在预检时冻结一次，避免
            # 后续素材提交重新读取被别的请求改写的 Key、模型或规格。
            if jalapeno_video_endpoint is None:
                jalapeno_video_endpoint = jalapeno_video.endpoint()
        except jalapeno_video.JalapenoVideoError as exc:
            return _mark_task_failed(task_id, "preflight", str(exc))

    if stop_at in {"materials", "video"} and params.video_source == "infistar":
        try:
            if not infistar_video.is_enabled():
                raise infistar_video.InfistarVideoError("Infistar video generation requires an API key")
            infistar_video.model_id()
            if params.video_aspect not in {"16:9", "9:16"}:
                raise infistar_video.InfistarVideoError("Infistar video currently supports 16:9 and 9:16")
        except infistar_video.InfistarVideoError as exc:
            return _mark_task_failed(task_id, "preflight", str(exc))

    if (
        stop_at in {"materials", "video"}
        and params.video_source == "ofox"
        and not ofox.is_enabled()
    ):
        return _mark_task_failed(
            task_id,
            "preflight",
            "OFox video generation requires an OFox API key",
        )

    if (
        stop_at in {"materials", "video"}
        and params.video_source == "metaso_minimax"
        and not metaso_minimax.is_enabled()
    ):
        return _mark_task_failed(
            task_id,
            "preflight",
            "Metaso MiniMax requires an API key",
        )

    if (
        stop_at in {"materials", "video"}
        and params.video_source == "muapi"
        and not muapi.is_enabled()
    ):
        return _mark_task_failed(
            task_id,
            "preflight",
            "MuAPI video generation requires a MuAPI API key",
        )

    if stop_at in {"materials", "video"} and params.video_source == "useapi":
        # Check the token, model and ratio before the script, voice and
        # subtitles are generated, so a setup error costs nothing.
        try:
            if not useapi.is_enabled():
                raise useapi.UseAPIError(
                    "useapi.net video generation requires a useapi.net API token"
                )
            useapi.check_aspect(useapi.model_id(), params.video_aspect)
        except useapi.UseAPIError as exc:
            return _mark_task_failed(task_id, "preflight", str(exc))

    if stop_at in {"materials", "video"} and params.video_source == "useapi_image":
        try:
            if not useapi.is_enabled():
                raise useapi.UseAPIError(
                    "useapi.net image generation requires a useapi.net API token"
                )
            useapi.image_model_id()
        except useapi.UseAPIError as exc:
            return _mark_task_failed(task_id, "preflight", str(exc))

    if (
        stop_at in {"materials", "video"}
        and params.video_source == "openai_image"
        and not material.is_openai_image_enabled(
            config.snapshot_config_with_pending(config.app)
        )
    ):
        return _mark_task_failed(
            task_id,
            "preflight",
            "OpenAI image source requires openai_image_base_url and "
            "openai_image_model in config.toml (openai_image_api_keys is "
            "optional for local gateways that need no auth)",
        )

    # 只有完整成片流程需要视频配乐供应商。尽早阻止缺少 Key 的完整任务，避免
    # 先消耗 LLM、TTS 和素材服务额度；中间产物接口仍可独立使用。
    video_music_provider = _VIDEO_MUSIC_PROVIDERS.get(params.bgm_type)
    video_music_enabled = (
        stop_at == "video"
        and video_music_provider is not None
        and bgm_service.should_use_bgm(params.bgm_type, params.bgm_volume)
    )
    if video_music_enabled:
        service = video_music_provider["service"]
        display_name = video_music_provider["display_name"]
        if not service.is_enabled():
            return _mark_task_failed(
                task_id,
                "preflight",
                f"{display_name} background music requires an API key",
            )

        # WebUI 会限制输入长度，但 API、CLI 和历史任务可以绕过前端控件。
        # 在生成脚本、配音和素材之前按供应商上限再次校验，避免完整视频合成后
        # 才由第三方请求拒绝。服务层仍保留同一校验，作为直接调用时的最后防线。
        music_prompt = _get_video_music_prompt(params)
        max_prompt_length = int(getattr(service, "MAX_PROMPT_LENGTH", 0) or 0)
        if max_prompt_length and len(music_prompt) > max_prompt_length:
            return _mark_task_failed(
                task_id,
                "preflight",
                (f"{display_name} music prompt exceeds {max_prompt_length} characters"),
            )

        # 供应商可以选择提供不计费的账号前置检查。检查函数只应抛出确定性
        # 错误；网络波动或权限范围无法确认时由服务层记录警告并继续实际生成。
        validate_access = getattr(service, "validate_generation_access", None)
        if callable(validate_access):
            try:
                validate_access()
            except video_music_provider["error_type"] as exc:
                return _mark_task_failed(task_id, "preflight", str(exc))

    # 只有 script/terms 中间产物不需要 FFmpeg（它们不生成音频或视频）。API、
    # CLI 和 WebUI 都通过这个共享入口执行任务，因此在此统一探测，而不是
    # 分别在各个入口重复检查，能保证三条路径的行为一致。放在配乐 Key 校验
    # 之后，是为了不改变那些校验原有的"最先失败"顺序和错误信息。
    if stop_at not in ("script", "terms") and not utils.check_ffmpeg_ready():
        return _mark_task_failed(
            task_id,
            "preflight",
            "ffmpeg is not available; install ffmpeg or set app.ffmpeg_path "
            "in config.toml to a working ffmpeg executable",
        )

    # 1. Generate script
    generation_progress.stage("script")
    video_script = generate_script(task_id, params)
    # The LLM adapter uses a leading "Error: " as its failure sentinel. A
    # user-provided script may legitimately quote that text anywhere, including
    # at the beginning, so only interpret it for an LLM-generated script.
    is_provider_error = (
        not (params.video_script or "").strip()
        and isinstance(video_script, str)
        and video_script.startswith("Error: ")
    )
    if not video_script or is_provider_error:
        error = (
            video_script.removeprefix("Error: ").strip()
            if is_provider_error
            else "failed to generate video script"
        )
        return _mark_task_failed(task_id, "script", error)

    sm.state.update_task(task_id, state=const.TASK_STATE_PROCESSING, progress=10)

    if stop_at == "script":
        sm.state.update_task(
            task_id, state=const.TASK_STATE_COMPLETE, progress=100, script=video_script
        )
        return {"script": video_script}

    generation_progress.stage("terms")
    # 2. Generate terms
    video_terms = ""
    if stop_at in {"terms", "materials", "video"} and params.video_source != "local":
        video_terms = generate_terms(task_id, params, video_script)
        if not video_terms:
            return _mark_task_failed(
                task_id,
                "terms",
                "failed to generate video search terms",
            )

    save_script_data(task_id, video_script, video_terms, params)

    if stop_at == "terms":
        sm.state.update_task(
            task_id, state=const.TASK_STATE_COMPLETE, progress=100, terms=video_terms
        )
        return {"script": video_script, "terms": video_terms}

    sm.state.update_task(task_id, state=const.TASK_STATE_PROCESSING, progress=20)

    generation_progress.stage("audio")
    # 3. Generate audio
    generate_audio_kwargs = {
        "voice_preview": voice_preview,
        "allow_server_file_input": allow_server_file_input,
    }
    if voxcpm_reference_audio is not None:
        generate_audio_kwargs["voxcpm_reference_audio"] = voxcpm_reference_audio
    if voxcpm_prompt_audio is not None:
        generate_audio_kwargs["voxcpm_prompt_audio"] = voxcpm_prompt_audio
        generate_audio_kwargs["voxcpm_prompt_text"] = voxcpm_prompt_text
    audio_file, audio_duration, sub_maker = generate_audio(
        task_id,
        params,
        video_script,
        **generate_audio_kwargs,
    )
    if not audio_file:
        return _mark_task_failed(
            task_id,
            "audio",
            "failed to prepare narration audio",
        )

    sm.state.update_task(task_id, state=const.TASK_STATE_PROCESSING, progress=30)

    if stop_at == "audio":
        # Full video jobs apply gain in the final mixer. Audio-only exports have
        # no mixer, so apply it here to an owned output (never a custom input).
        audio_volume = 1.0 if params.voice_volume is None else float(params.voice_volume)
        if audio_volume != 1.0:
            descriptor, output_file = tempfile.mkstemp(
                prefix="audio-export-", suffix=".mp3", dir=utils.task_dir(task_id)
            )
            os.close(descriptor)
            export_ready = False
            try:
                export_ready = voice.apply_audio_volume(audio_file, output_file, audio_volume)
                if not export_ready:
                    return _mark_task_failed(task_id, "audio", "failed to apply audio export volume")
            finally:
                if not export_ready:
                    try:
                        os.remove(output_file)
                    except OSError as exc:
                        logger.warning(f"failed to remove incomplete audio export: {exc}")
            audio_file = output_file
        sm.state.update_task(
            task_id,
            state=const.TASK_STATE_COMPLETE,
            progress=100,
            audio_file=audio_file,
        )
        return {"audio_file": audio_file, "audio_duration": audio_duration}

    generation_progress.stage("subtitle")
    # 4. Generate subtitle
    subtitle_path = generate_subtitle(
        task_id, params, video_script, sub_maker, audio_file
    )

    if params.subtitle_enabled and not subtitle_path:
        return _mark_task_failed(
            task_id,
            "subtitle",
            "subtitles are enabled but no valid subtitle file was generated; "
            "check the subtitle provider and narration timeline",
        )

    if stop_at == "subtitle":
        if not subtitle_path:
            return _mark_task_failed(
                task_id,
                "subtitle",
                "failed to generate subtitles; verify the subtitle provider and timeline",
            )
        sm.state.update_task(
            task_id,
            state=const.TASK_STATE_COMPLETE,
            progress=100,
            subtitle_path=subtitle_path,
        )
        return {"subtitle_path": subtitle_path}

    sm.state.update_task(task_id, state=const.TASK_STATE_PROCESSING, progress=40)

    # 5. Freeze operator approvals before exposing the material-preparation stage.
    # Reviews submitted after this boundary apply to a later task run, not this render.
    approval_snapshot = (
        _snapshot_operator_approved_official_visuals(task_id)
        if bool(config.app.get("solo_stack_mode", False))
        else None
    )
    generation_progress.stage("materials")
    # 6. Get video materials using that same immutable approval snapshot.
    downloaded_videos = get_video_materials(
        task_id,
        params,
        video_terms,
        audio_duration,
        loomloom_video_request=loomloom_video_request,
        **({"codex_image_context": codex_image_context}
           if codex_image_context is not None else {}),
        **({"jalapeno_video_endpoint": jalapeno_video_endpoint}
           if jalapeno_video_endpoint is not None else {}),
        approval_snapshot=approval_snapshot,
    )
    downloaded_videos = _append_operator_approved_official_visuals(
        task_id,
        downloaded_videos,
        params,
        approval_snapshot=approval_snapshot,
    )
    if not downloaded_videos:
        return _mark_task_failed(
            task_id,
            "materials",
            "failed to prepare video materials",
        )

    if stop_at == "materials":
        sm.state.update_task(
            task_id,
            state=const.TASK_STATE_COMPLETE,
            progress=100,
            materials=downloaded_videos,
        )
        return {"materials": downloaded_videos}

    sm.state.update_task(task_id, state=const.TASK_STATE_PROCESSING, progress=50)

    # 仅完整视频生成流程才需要处理视频拼接模式；
    # 这样可以避免 /subtitle 和 /audio 这类请求访问不存在的字段。
    if type(params.video_concat_mode) is str:
        params.video_concat_mode = VideoConcatMode(params.video_concat_mode)

    generation_progress.stage("rendering")
    # 6. Generate final videos
    partial_results = {}
    try:
        final_video_paths, combined_video_paths, generation_warnings = generate_final_videos(
            task_id,
            params,
            downloaded_videos,
            audio_file,
            subtitle_path,
            audio_duration,
            partial_results=partial_results,
        )
    except Exception as exc:
        logger.exception(f"video batch failed, task_id: {task_id}, error: {exc}")
        # Warnings for the failing clip do not describe any usable output.
        completed_count = len(partial_results.get("videos", []))
        partial_results["warnings"] = [
            warning for warning in partial_results.get("warnings", [])
            if warning.get("video_index", 0) <= completed_count
        ] or None
        return _mark_task_failed(
            task_id, "video", f"{type(exc).__name__}: {exc}", details=partial_results,
        )

    if not final_video_paths:
        return _mark_task_failed(
            task_id,
            "video",
            "failed to generate final video",
        )

    logger.success(
        f"task {task_id} finished, generated {len(final_video_paths)} videos."
    )

    solo_stack_mode = bool(config.app.get("solo_stack_mode", False))
    thumbnail_paths, thumbnail_records, thumbnail_warnings = (
        _generate_solo_stack_thumbnails(
            task_id,
            final_video_paths,
            params.video_subject or "",
        )
    )

    # 7. 先完成视频生成任务，再按需提交跨平台发布。第三方上传可能耗时
    # 数分钟，不应阻塞视频结果返回，也不能反向影响已经生成的成片。
    cross_post_enabled = (
        upload_post.upload_post_service.is_configured()
        and upload_post.upload_post_service.auto_upload
    )
    platforms = (
        list(upload_post.upload_post_service.platforms) if cross_post_enabled else []
    )
    should_cross_post = cross_post_enabled and bool(platforms)
    if cross_post_enabled and not platforms:
        logger.warning(
            f"skip cross-post because no platforms are configured, task_id: {task_id}"
        )
    cross_post_state = const.CROSS_POST_STATE_PENDING if should_cross_post else None

    kwargs = {
        "videos": final_video_paths,
        "combined_videos": combined_video_paths,
        "script": video_script,
        "terms": video_terms,
        "audio_file": audio_file,
        "audio_duration": audio_duration,
        "subtitle_path": subtitle_path,
        "materials": downloaded_videos,
        "cross_post_state": cross_post_state,
        "cross_post_results": None,
        "cross_post_error": None,
        "cross_post_owner": _cross_post_process_owner if should_cross_post else None,
        "warnings": generation_warnings or None,
        "thumbnails": thumbnail_records or None,
        "thumbnail_paths": thumbnail_paths if thumbnail_records else None,
        "thumbnail_warnings": thumbnail_warnings or None,
    }
    sm.state.update_task(
        task_id, state=const.TASK_STATE_COMPLETE, progress=100, **kwargs
    )

    if should_cross_post:
        scheduling_error = _schedule_cross_post(
            task_id=task_id,
            video_paths=final_video_paths,
            params=params,
            video_script=video_script,
            platforms=platforms,
            youtube_privacy_status=(
                upload_post.upload_post_service.youtube_privacy_status
            ),
            # 固定排队时的受众选择，之后修改 WebUI 不应改变已排队视频的声明。
            youtube_made_for_kids=(
                upload_post.upload_post_service.youtube_made_for_kids
            ),
            # Capture the user's explicit YouTube AI-disclosure choice when the
            # background publish job is queued; do not infer it from AI assistance.
            youtube_contains_synthetic_media=config.app.get(
                "upload_post_youtube_contains_synthetic_media"
            ),
            youtube_thumbnail_paths=thumbnail_paths,
            youtube_thumbnail_required=bool(
                solo_stack_mode
                and config.app.get("solo_stack_thumbnail_enabled", True) is True
                and any(platform.startswith("youtube") for platform in platforms)
            ),
        )
        # 队列满或线程池关闭属于同步可知的调度失败。任务状态已经由调度函数
        # 更新，这里同步修正返回快照，避免调用方收到与后续查询不一致的 pending。
        if scheduling_error:
            kwargs["cross_post_state"] = const.CROSS_POST_STATE_FAILED
            kwargs["cross_post_error"] = scheduling_error
            kwargs["cross_post_owner"] = None

    return kwargs


def start(
    task_id,
    params: VideoParams,
    stop_at: str = "video",
    voice_preview: dict | None = None,
    loomloom_video_request: loomloom.LoomLoomConfirmedVideoRequest | None = None,
    allow_server_file_input: bool = False,
    voxcpm_reference_audio: bytes | None = None,
    voxcpm_prompt_audio: bytes | None = None,
    voxcpm_prompt_text: str = "",
    jalapeno_video_endpoint: volcengine_seedance.SeedanceEndpoint | None = None,
    codex_image_context: codex_image.CodexImageContext | None = None,
):
    """
    执行任务流水线，并确保未预期异常也会转换成可查询的失败状态。

    ``allow_server_file_input`` 只供本机 CLI 使用。HTTP API 和 WebUI 必须保持
    默认值，让自定义音频始终受当前任务目录约束。
    """
    with generation_progress.task_scope(task_id):
        try:
            return _run_pipeline(
                task_id,
                params,
                stop_at=stop_at,
                voice_preview=voice_preview,
                loomloom_video_request=loomloom_video_request,
                allow_server_file_input=allow_server_file_input,
                voxcpm_reference_audio=voxcpm_reference_audio,
                voxcpm_prompt_audio=voxcpm_prompt_audio,
                voxcpm_prompt_text=voxcpm_prompt_text,
                **({"codex_image_context": codex_image_context}
                   if codex_image_context is not None else {}),
                **({"jalapeno_video_endpoint": jalapeno_video_endpoint}
                   if jalapeno_video_endpoint is not None else {}),
            )
        except Exception as exc:
            logger.exception(
                f"unexpected task pipeline failure, task_id: {task_id}, error: {exc}"
            )
            return _mark_task_failed(
                task_id,
                "pipeline",
                f"{type(exc).__name__}: {exc}",
            )


if __name__ == "__main__":
    task_id = "task_id"
    params = VideoParams(
        video_subject="金钱的作用",
        voice_name="zh-CN-XiaoyiNeural-Female",
        voice_rate=1.0,
    )
    start(task_id, params, stop_at="video")
