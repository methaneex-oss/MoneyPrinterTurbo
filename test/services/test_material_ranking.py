import base64
import io
import json
from unittest.mock import patch

from PIL import Image
import pytest

from app.models.schema import MaterialInfo, VideoAspect
from app.services import material, material_ranking as ranking


class _Response:
    def __init__(self, payload, status_code=200):
        self.payload = payload
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError("unexpected HTTP status")

    def json(self):
        return self.payload


def _candidate(asset_id, preview="https://upload.wikimedia.org/commons/thumb/clip.jpg"):
    return MaterialInfo(
        provider="wikimedia_commons",
        url=f"https://upload.wikimedia.org/commons/video/{asset_id}.webm",
        duration=12,
        source_info={"asset_id": asset_id, "preview_url": preview},
    )


def _png_bytes():
    buffer = io.BytesIO()
    Image.new("RGB", (2, 2), color=(12, 30, 40)).save(buffer, format="PNG")
    return buffer.getvalue()


def _settings(**overrides):
    return {
        "material_vision_model_name": "local-vision",
        "material_vision_base_url": "http://localhost:11434/v1",
        **overrides,
    }


def test_model_validation_requires_installed_vision_capability():
    with patch.object(
        ranking.requests,
        "post",
        return_value=_Response({"capabilities": ["vision", "tools"]}),
    ) as post:
        assert ranking.validate_vision_model(_settings()) == "local-vision"
    assert post.call_args.args[0] == "http://localhost:11434/api/show"
    assert post.call_args.kwargs["json"] == {"model": "local-vision"}


def test_model_validation_rejects_text_only_model():
    with patch.object(
        ranking.requests, "post", return_value=_Response({"capabilities": ["tools"]})
    ):
        with pytest.raises(ranking.VisionModelCapabilityError, match="does not advertise vision"):
            ranking.validate_vision_model(_settings())


def test_enabled_ranking_requires_explicit_model_name():
    with pytest.raises(ranking.VisionModelConfigurationError, match="no Ollama vision model"):
        ranking.rank_candidates_for_scene("city", [_candidate("one")], _settings(material_vision_model_name=""))


def test_visual_scores_are_validated_and_rank_order_is_stable():
    image = _png_bytes()
    expected = {"scores": [{"id": "one", "score": 0.8}, {"id": "two", "score": 0.8}, {"id": "three", "score": 0.2}]}
    with (
        patch.object(
            ranking.requests,
            "get",
            return_value=type(
                "ImageResponse",
                (),
                {
                    "raise_for_status": lambda self: None,
                    "iter_content": lambda self, chunk_size: iter([image]),
                    "close": lambda self: None,
                },
            )(),
        ) as get,
        patch.object(
            ranking.requests,
            "post",
            return_value=_Response({"message": {"content": json.dumps(expected)}}),
        ) as post,
    ):
        ranked = ranking.rank_candidates_for_scene(
            "night market", [_candidate("one"), _candidate("two"), _candidate("three")], _settings()
        )
    assert [item.source_info["asset_id"] for item in ranked] == ["one", "two", "three"]
    assert get.call_args.kwargs["allow_redirects"] is False
    sent = post.call_args.kwargs["json"]
    assert sent["options"] == {"temperature": 0, "seed": 0}
    image_payload = sent["messages"][0]["images"][0]
    assert base64.b64decode(image_payload).startswith(b"\xff\xd8")


def test_malformed_vision_output_fails_without_fallback():
    with (
        patch.object(
            ranking.requests,
            "get",
            return_value=type(
                "ImageResponse",
                (),
                {"raise_for_status": lambda self: None, "iter_content": lambda self, chunk_size: iter([_png_bytes()])},
            )(),
        ),
        patch.object(
            ranking.requests,
            "post",
            return_value=_Response({"message": {"content": "not-json"}}),
        ),
    ):
        with pytest.raises(ranking.VisionRankingError, match="malformed JSON"):
            ranking.rank_candidates_for_scene("city", [_candidate("one")], _settings())


def test_ranking_errors_are_not_silently_downgraded_to_empty_results():
    with pytest.raises(ranking.VisionRankingError, match="do not silently downgrade"):
        material._search_terms_in_parallel(
            search_terms=["scene"],
            search_videos=lambda **kwargs: (_ for _ in ()).throw(
                ranking.VisionRankingError("do not silently downgrade")
            ),
            minimum_duration=5,
            video_aspect=VideoAspect.landscape,
        )


def test_preview_host_is_allowlisted_before_network_request():
    with patch.object(ranking.requests, "get") as get:
        with pytest.raises(ranking.VisionRankingError, match="only accepts HTTPS previews"):
            ranking._image_data_url("https://attacker.example/image.png")
    get.assert_not_called()
