from unittest.mock import patch

from app.models.schema import ImageMotion
from app.services import material


def test_commons_image_source_renders_and_persists_attribution():
    candidate = {
        "url": "https://upload.wikimedia.org/example.jpg",
        "source_page": "https://commons.wikimedia.org/wiki/File:Example.jpg",
        "license": "CC BY-SA 4.0",
        "license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
        "artist": "Example creator",
        "credit": "Example credit",
        "title": "File:Example.jpg",
    }
    with (
        patch(
            "app.services.material.image_materials.search_commons_images",
            return_value=[candidate],
        ) as search,
        patch(
            "app.services.material.image_materials.download_commons_image",
            return_value="/tmp/example.jpg",
        ),
        patch(
            "app.services.material._render_openai_image_video",
            return_value="/tmp/example.mp4",
        ) as render,
        patch("app.services.material._persist_material_sources") as persist,
    ):
        result = material._download_videos_commons_images_on_demand(
            task_id="commons-test",
            search_terms=["example subject", "second term"],
            audio_duration=5,
            max_clip_duration=5,
            material_directory="/tmp/commons",
            image_motion=ImageMotion.static,
        )

    assert result == ["/tmp/example.mp4"]
    search.assert_called_once_with("example subject", limit=3)
    render.assert_called_once_with(
        "/tmp/example.jpg", 5, image_motion=ImageMotion.static
    )
    persist.assert_called_once()
    record = persist.call_args.args[1][0]
    assert record["provider"] == "wikimedia_commons"
    assert record["license"] == "CC BY-SA 4.0"
    assert record["artist"] == "Example creator"
    assert record["license_url"] == "https://creativecommons.org/licenses/by-sa/4.0/"

def test_download_videos_dispatches_commons_source():
    with patch(
        "app.services.material._download_videos_commons_images_on_demand",
        return_value=["/tmp/commons.mp4"],
    ) as commons:
        result = material.download_videos(
            task_id="commons-dispatch",
            search_terms=["subject"],
            source="commons",
            audio_duration=5,
            max_clip_duration=5,
        )
    assert result == ["/tmp/commons.mp4"]
    commons.assert_called_once()
