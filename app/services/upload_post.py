"""
Upload-Post API integration for cross-posting videos to TikTok, Instagram and YouTube Shorts.

Docs: https://docs.upload-post.com
"""
from contextlib import ExitStack
import os
import time
from typing import Callable, Optional
from uuid import uuid4

import requests
from loguru import logger

from app.utils.request_logging import trace_http_call
from app.config import config


_UPLOAD_STATUS_POLL_INTERVAL_SECONDS = 10
_UPLOAD_STATUS_TIMEOUT_SECONDS = 3600
_MAX_CONSECUTIVE_STATUS_ERRORS = 3
_MAX_YOUTUBE_THUMBNAIL_BYTES = 2 * 1024 * 1024


def _validate_youtube_thumbnail_path(path: str) -> str | None:
    """Validate a local thumbnail before any provider request is made."""
    if not isinstance(path, str) or not path.strip():
        return "YouTube thumbnail path is invalid"
    extension = os.path.splitext(path)[1].casefold()
    if extension not in {".jpg", ".jpeg", ".png"}:
        return "YouTube thumbnail must be a JPG or PNG image"
    if not os.path.isfile(path):
        return "YouTube thumbnail file does not exist"
    try:
        size = os.path.getsize(path)
    except OSError:
        return "YouTube thumbnail file cannot be inspected"
    if isinstance(size, bool) or not isinstance(size, int) or not 4 <= size <= _MAX_YOUTUBE_THUMBNAIL_BYTES:
        return "YouTube thumbnail must be between 4 bytes and 2 MiB"
    return None


class UploadPostService:
    API_BASE = "https://api.upload-post.com"

    def __init__(self, account: dict | None = None):
        # A background publish must keep its account across queueing and polling.
        # Only the in-memory job carries this snapshot; it is never task metadata.
        self._account = dict(account) if account is not None else None

    def snapshot_account(self) -> dict:
        settings = dict(config.app if self._account is None else self._account)
        return {
            "upload_post_api_key": settings.get("upload_post_api_key", ""),
            "upload_post_username": settings.get("upload_post_username", ""),
            "upload_post_enabled": settings.get("upload_post_enabled", False),
            "solo_stack_mode": bool(settings.get("solo_stack_mode", False)),
        }

    def _account_setting(self, key: str, default):
        settings = config.app if self._account is None else self._account
        return settings.get(key, default)

    @staticmethod
    def _with_platform_outcome(result: dict, expected_platforms: list | None = None) -> dict:
        """A successful API request can still contain failed platform publishes."""
        platform_results = result.get("results")
        if isinstance(platform_results, dict):
            entries = list(platform_results.items())
        elif isinstance(platform_results, list):
            entries = [
                (
                    entry.get("platform", "unknown")
                    if isinstance(entry, dict)
                    else "unknown",
                    entry,
                )
                for entry in platform_results
            ]
        else:
            if "results" in result:
                return {
                    **result,
                    "success": False,
                    "error": "Upload-Post returned invalid platform results",
                }
            return result

        failures = [
            str(platform)
            for platform, entry in entries
            if not isinstance(entry, dict)
            or entry.get("success") is not True
            or entry.get("skipped") is True
        ]
        reported_platforms = {platform for platform, _ in entries if isinstance(platform, str)}
        failures.extend(
            f"{platform} (missing result)"
            for platform in dict.fromkeys(expected_platforms or [])
            if platform not in reported_platforms
        )
        if not platform_results:
            failures.append("no platform results")
        if failures:
            return {
                **result,
                "success": False,
                "error": "Upload-Post failed or skipped platforms: "
                + ", ".join(failures),
            }
        return result

    def _wait_for_upload_completion(self, request_id: str, expected_platforms: list | None = None) -> dict:
        """Resolve Upload-Post's automatic sync-to-background fallback."""
        consecutive_errors = 0
        deadline = time.monotonic() + _UPLOAD_STATUS_TIMEOUT_SECONDS
        while True:
            status_result = self.check_status(request_id)
            status = status_result.get("status")
            if status == "completed":
                if not isinstance(status_result.get("results"), (dict, list)):
                    return {
                        **status_result,
                        "request_id": request_id,
                        "success": False,
                        "error": "Upload-Post completed without platform results",
                    }
                return self._with_platform_outcome(
                    {**status_result, "request_id": request_id, "success": True},
                    expected_platforms,
                )
            if status == "failed":
                return {
                    **status_result,
                    "request_id": request_id,
                    "success": False,
                    "error": status_result.get("message")
                    or "Upload-Post background upload failed",
                }
            if status in {"pending", "queued", "processing", "in_progress"}:
                consecutive_errors = 0
            else:
                consecutive_errors += 1
                if consecutive_errors >= _MAX_CONSECUTIVE_STATUS_ERRORS:
                    return {
                        "success": False,
                        "request_id": request_id,
                        "error": "Upload-Post status could not be confirmed; "
                        f"check request_id {request_id}",
                    }
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(_UPLOAD_STATUS_POLL_INTERVAL_SECONDS, remaining))
        return {
            "success": False,
            "request_id": request_id,
            "error": "Upload-Post status did not complete within 1 hour; "
            f"check request_id {request_id}",
        }

    @property
    def api_key(self) -> str:
        return self._account_setting("upload_post_api_key", "")

    @property
    def username(self) -> str:
        return self._account_setting("upload_post_username", "")

    @property
    def enabled(self) -> bool:
        return self._account_setting("upload_post_enabled", False)

    @property
    def platforms(self) -> list:
        return config.app.get("upload_post_platforms", ["youtube", "instagram"])

    @property
    def auto_upload(self) -> bool:
        return config.app.get("upload_post_auto_upload", False)

    @property
    def youtube_privacy_status(self) -> str:
        return config.app.get("upload_post_youtube_privacy_status", "public")

    @property
    def youtube_made_for_kids(self) -> bool:
        # 未配置时，后续 YouTube 上传显式声明为非面向儿童；儿童内容需设置为 true。
        # 这与旧版省略声明字段不同，但不会修改已上传的视频。
        # 上传前严格校验类型，避免将 TOML 字符串 "false" 当作真值而误报受众。
        return config.app.get("upload_post_youtube_made_for_kids", False)

    @property
    def youtube_contains_synthetic_media(self) -> bool | None:
        """Return the configured YouTube altered/synthetic-content declaration."""
        return self._account_setting("upload_post_youtube_contains_synthetic_media", None)

    def _validate_solo_stack_free_plan_quota(self, platforms: list) -> tuple[bool, str]:
        """Fail closed unless the account is Free and has enough monthly upload credits."""
        requested_platforms = {
            str(platform or "").strip().lower()
            for platform in platforms
            if str(platform or "").strip()
        }
        if not requested_platforms:
            return False, "Select at least one publishing destination before uploading."

        headers = {"Authorization": f"Apikey {self.api_key}"}
        try:
            response = trace_http_call(
                "GET",
                requests.get,
                f"{self.API_BASE}/api/uploadposts/me",
                headers=headers,
                timeout=15,
                allow_redirects=False,
            )
            if 300 <= response.status_code < 400:
                return False, "Upload-Post account verification returned a redirect; publishing is blocked."
            response.raise_for_status()
            account = response.json()
        except requests.exceptions.RequestException:
            return False, "Could not verify the Upload-Post plan and quota; publishing is blocked."
        except (ValueError, TypeError):
            return False, "Upload-Post returned invalid account/quota data; publishing is blocked."

        if not isinstance(account, dict) or account.get("success") is not True:
            return False, "Upload-Post account verification was not successful; publishing is blocked."
        plan = account.get("plan")
        if not isinstance(plan, str) or plan.strip().casefold() != "free":
            return False, "Solo Stack publishing requires a verified Upload-Post Free plan; no upload was sent."

        usage = account.get("api_usage")
        if not isinstance(usage, dict):
            return False, "Upload-Post did not provide monthly quota data; publishing is blocked."
        used = usage.get("used")
        limit = usage.get("limit")
        remaining = usage.get("remaining")
        if (
            usage.get("unlimited") is True
            or isinstance(used, bool)
            or not isinstance(used, int)
            or used < 0
            or isinstance(limit, bool)
            or not isinstance(limit, int)
            or limit <= 0
            or isinstance(remaining, bool)
            or not isinstance(remaining, int)
            or remaining < 0
            or used > limit
            or remaining > limit
        ):
            return False, "Upload-Post monthly quota data is invalid; publishing is blocked."

        required_credits = len(requested_platforms)
        if remaining < required_credits:
            return False, (
                "Insufficient Upload-Post Free-plan credits: "
                f"{remaining} remaining, {required_credits} required for the selected platforms. "
                "No upload was sent."
            )
        return True, ""

    def is_configured(self) -> bool:
        return bool(self.api_key and self.username and self.enabled)

    def upload_video(
        self,
        video_path: str,
        title: str,
        platforms: Optional[list] = None,
        privacy_level: str = "PUBLIC_TO_EVERYONE",
        youtube_extra: Optional[dict] = None,
        on_background_start: Callable[[str], None] | None = None,
    ) -> dict:
        if not self.is_configured():
            logger.warning("Upload-Post is not configured. Skipping cross-post.")
            return {"success": False, "error": "Upload-Post not configured"}

        if platforms is None:
            platforms = self.platforms

        # A queued job uses the mode captured when it was scheduled, not a later
        # WebUI toggle that could silently disable the free-only publishing guard.
        solo_stack_mode = bool(
            self._account_setting("solo_stack_mode", config.app.get("solo_stack_mode", False))
        )
        if solo_stack_mode:
            from app.services.solo_stack_policy import validate_publish_platforms
            try:
                validate_publish_platforms(platforms)
            except ValueError as exc:
                logger.warning(str(exc))
                return {"success": False, "error": str(exc)}

        if not os.path.exists(video_path):
            logger.error(f"Video file not found: {video_path}")
            return {"success": False, "error": f"Video file not found: {video_path}"}

        has_youtube = any(p.startswith("youtube") for p in platforms)
        thumbnail_path = (youtube_extra or {}).get("thumbnail_path") if has_youtube else None
        if thumbnail_path is not None:
            thumbnail_error = _validate_youtube_thumbnail_path(thumbnail_path)
            if thumbnail_error:
                logger.error(thumbnail_error)
                return {"success": False, "error": thumbnail_error}
        if has_youtube:
            # 后台任务传入排队时的声明快照；直接调用服务时才读取当前配置。
            made_for_kids = (youtube_extra or {}).get(
                "selfDeclaredMadeForKids", self.youtube_made_for_kids
            )
            if not isinstance(made_for_kids, bool):
                error = "YouTube made-for-kids setting must be a boolean"
                logger.error(error)
                return {"success": False, "error": error}
            synthetic_disclosure = (youtube_extra or {}).get(
                "containsSyntheticMedia",
                self.youtube_contains_synthetic_media,
            )
            if not isinstance(synthetic_disclosure, bool):
                error = "Choose Yes or No for YouTube's realistic synthetic-content disclosure before publishing"
                logger.error(error)
                return {"success": False, "error": error}

        # Validate every local payload field before spending even a read-only
        # provider request; the quota check still runs before the upload POST.
        if solo_stack_mode:
            quota_ok, quota_error = self._validate_solo_stack_free_plan_quota(platforms)
            if not quota_ok:
                logger.warning(quota_error)
                return {"success": False, "error": quota_error}

        logger.info(f"Cross-posting video to {', '.join(platforms)} via Upload-Post...")

        # Generate the remote handle before POST: a lost response does not
        # prove that Upload-Post stopped publishing the received video.
        client_request_id = str(uuid4())
        def unconfirmed_response(message: str) -> dict:
            return {
                "success": False,
                "request_id": client_request_id,
                "error": (
                    f"{message}; upload outcome is unconfirmed; "
                    f"check request_id {client_request_id} before submitting again"
                ),
            }

        try:
            with ExitStack() as stack:
                video_file = stack.enter_context(open(video_path, "rb"))
                files = {"video": video_file}
                if thumbnail_path is not None:
                    # Upload-Post accepts a local multipart `thumbnail` file for
                    # YouTube. Keep the 2 MiB limit conservative for Shorts and
                    # standard videos alike; the image comes from a real video frame.
                    files["thumbnail"] = stack.enter_context(open(thumbnail_path, "rb"))

                data = [
                    ('user', self.username),
                    ('request_id', client_request_id),
                    ('title', title[:2200]),
                    ('privacy_level', privacy_level),
                ]

                for platform in platforms:
                    data.append(('platform[]', platform))

                if has_youtube:
                    # multipart 表单使用小写布尔字符串，且不能依赖 LLM 元数据
                    # 是否存在；只要发布到 YouTube，就显式传递用户的受众声明。
                    data.append(('selfDeclaredMadeForKids', str(made_for_kids).lower()))
                    # Privacy is an account/user setting, independent of optional
                    # generated titles and descriptions. Preserve queued overrides.
                    data.append(('privacyStatus', (youtube_extra or {}).get(
                        "privacyStatus", self.youtube_privacy_status
                    )))
                    logger.info(f"YouTube audience declaration: made_for_kids={made_for_kids}")

                if has_youtube:
                    if youtube_extra:
                        if "youtube_title" in youtube_extra:
                            data.append(('youtube_title', youtube_extra["youtube_title"][:100]))
                        if "youtube_description" in youtube_extra:
                            data.append(('youtube_description', youtube_extra["youtube_description"]))
                        for tag in youtube_extra.get("tags", []):
                            data.append(('tags[]', tag))
                    data.append((
                        "containsSyntheticMedia",
                        str(synthetic_disclosure).lower(),
                    ))

                headers = {'Authorization': f'Apikey {self.api_key}'}

                response = trace_http_call(
                    "POST", requests.post,
                    f"{self.API_BASE}/api/upload",
                    headers=headers,
                    data=data,
                    files=files,
                    timeout=300,
                    allow_redirects=False,
                )

                if 300 <= response.status_code < 400:
                    logger.error(
                        "Upload-Post upload returned an unexpected redirect: "
                        f"status={response.status_code}"
                    )
                    return unconfirmed_response(
                        "Upload-Post upload returned an unexpected redirect"
                    )

                response.raise_for_status()
                try:
                    result = response.json()
                except ValueError:
                    logger.error("Upload-Post returned invalid JSON to upload")
                    return unconfirmed_response("Upload-Post returned invalid JSON")

            # Release the source file before waiting for a remote background
            # upload, which can take much longer than the initial POST.
            if not isinstance(result, dict) or not isinstance(
                result.get("success"), bool
            ):
                logger.error("Upload-Post returned an invalid response to upload")
                return unconfirmed_response("Upload-Post returned an invalid response")

            if result["success"]:
                is_background = "results" not in result
                if is_background:
                    request_id = result.get("request_id")
                    if not isinstance(request_id, str) or not request_id.strip():
                        return unconfirmed_response(
                            "Upload-Post started a background upload without a request_id"
                        )
                    logger.info(
                        "Upload-Post background upload accepted: "
                        f"request_id={request_id.strip()}"
                    )
                    if on_background_start is not None:
                        try:
                            on_background_start(request_id.strip())
                        except Exception as exc:
                            # The remote upload has already started. A local
                            # status-write failure must not resubmit the video.
                            logger.warning(
                                "failed to record background upload request ID: "
                                f"{exc}"
                            )
                    result = self._wait_for_upload_completion(request_id.strip(), platforms)
                else:
                    result = self._with_platform_outcome(result, platforms)

            if result.get("success"):
                logger.info(
                    f"Video cross-posted successfully! Request ID: {result.get('request_id')}"
                )
            else:
                logger.warning(
                    f"Cross-post failed: {result.get('error') or result.get('message') or 'Unknown error'}"
                )

            return result

        except requests.exceptions.RequestException as e:
            logger.error(f"Failed to cross-post video: {str(e)}")
            uncertain_outcome = isinstance(
                e, (requests.exceptions.Timeout, requests.exceptions.ConnectionError)
            ) or (
                e.response is not None and e.response.status_code >= 500
            )
            error = str(e)
            if uncertain_outcome:
                error += (
                    "; upload outcome is unconfirmed; "
                    f"check request_id {client_request_id} before submitting again"
                )
            return {
                "success": False,
                "request_id": client_request_id,
                "error": error,
            }

    def check_status(self, request_id: str) -> dict:
        """
        Check the status of an upload request.

        Args:
            request_id (str): The request ID from upload

        Returns:
            dict: Status information
        """
        try:
            headers = {
                'Authorization': f'Apikey {self.api_key}'
            }

            response = trace_http_call(
                "GET", requests.get,
                f"{self.API_BASE}/api/uploadposts/status",
                params={'request_id': request_id},
                headers=headers,
                timeout=30
            )

            response.raise_for_status()
            try:
                result = response.json()
            except ValueError:
                logger.error("Upload-Post returned invalid JSON to status query")
                return {
                    "success": False,
                    "error": "Upload-Post returned invalid status JSON",
                }
            if not isinstance(result, dict):
                logger.error("Upload-Post returned an invalid response to status query")
                return {
                    "success": False,
                    "error": "Upload-Post returned an invalid response",
                }
            return result

        except requests.exceptions.RequestException as e:
            logger.error(f"Failed to check status: {str(e)}")
            return {"success": False, "error": str(e)}


# Singleton instance
upload_post_service = UploadPostService()


def cross_post_video(
    video_path: str,
    title: str,
    platforms: Optional[list] = None,
    youtube_extra: Optional[dict] = None,
    on_background_start: Callable[[str], None] | None = None,
    account: dict | None = None,
) -> dict:
    service = UploadPostService(account) if account is not None else upload_post_service
    return service.upload_video(
        video_path,
        title,
        platforms,
        youtube_extra=youtube_extra,
        on_background_start=on_background_start,
    )
