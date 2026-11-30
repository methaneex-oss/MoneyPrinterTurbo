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


def _candidate(asset_id, preview="https://thumb.wikimedia.org/wikipedia/commons/thumb/clip.jpg"):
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
    responses = [{"score": 0.8}, {"score": 0.2}, {"score": 0.9}]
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
            side_effect=[
                _Response({"message": {"content": json.dumps(result)}})
                for result in responses
            ],
        ) as post,
    ):
        ranked = ranking.rank_candidates_for_scene(
            "night market", [_candidate("one"), _candidate("two"), _candidate("three")], _settings()
        )
    assert [item.source_info["asset_id"] for item in ranked] == ["three", "one", "two"]
    assert post.call_count == 3
    assert all(len(call.kwargs["json"]["messages"][0]["images"]) == 1 for call in post.call_args_list)
    assert get.call_args.kwargs["allow_redirects"] is False
    assert get.call_args.kwargs["headers"]["User-Agent"].startswith("MoneyPrinterTurbo/")
    sent = post.call_args_list[0].kwargs["json"]
    assert sent["options"] == {"temperature": 0, "seed": 0}
    assert sent["format"]["required"] == ["score"]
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
