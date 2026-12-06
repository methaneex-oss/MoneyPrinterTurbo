import unittest
import hashlib
import json
import os
import shutil
import sys
import tempfile
from concurrent.futures import Future
from pathlib import Path
from unittest.mock import MagicMock, patch, PropertyMock
from uuid import uuid4

# add project root to python path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.services import task as tm
from app.models.schema import MaterialInfo, VideoParams, VideoTermsParams
from app.services.state import MemoryState, RedisState
from app.utils import utils

resources_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "resources")
RUN_INTEGRATION_TESTS = os.environ.get("MPT_RUN_INTEGRATION_TESTS", "").lower() in {
    "1",
    "true",
    "yes",
}


class TestSoloStackThumbnailPipeline(unittest.TestCase):
    def test_material_trim_ranges_are_recovered_from_task_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "script.json").write_text(
                json.dumps(
                    {
                        "material_sources": [
                            {
                                "provider": "local",
                                "rights_status": "user_confirmed",
                                "local_file": "screen-1.mp4",
                                "trim_start_seconds": 2.5,
                                "trim_end_seconds": 12.0,
                            },
                            {
                                "provider": "pixabay",
                                "rights_status": "user_confirmed",
                                "local_file": "screen-2.mp4",
                                "trim_start_seconds": 1.0,
                                "trim_end_seconds": 5.0,
                            },
                        ]
                    }
                ),
                encoding="utf-8",
            )
            with patch.object(tm.utils, "task_dir", return_value=directory):
                ranges = tm._get_material_source_trim_ranges(
                    "task-trim",
                    ["/tmp/screen-1.mp4", "/tmp/screen-2.mp4"],
                )

        self.assertEqual(
            ranges,
            {
                "screen-1.mp4": {
                    "start_seconds": 2.5,
                    "end_seconds": 12.0,
                }
            },
        )

    def test_invalid_material_trim_manifest_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "script.json").write_text(
                json.dumps(
                    {
                        "material_sources": [
                            {
                                "provider": "local",
                                "rights_status": "user_confirmed",
                                "local_file": "screen.mp4",
                                "trim_start_seconds": 8.0,
                                "trim_end_seconds": 4.0,
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            with patch.object(tm.utils, "task_dir", return_value=directory):
                with self.assertRaisesRegex(ValueError, "invalid trim end"):
                    tm._get_material_source_trim_ranges(
                        "task-trim", ["/tmp/screen.mp4"]
                    )


    def test_thumbnail_generation_persists_provenance_for_each_final_video(self):
        with tempfile.TemporaryDirectory() as directory:
            generated = []

            def make_thumbnail(source, destination, headline, *, frame_offset_seconds):
                generated.append((source, str(destination), headline, frame_offset_seconds))
                return {
                    "path": str(destination),
                    "source_video": source,
                    "thumbnail_sha256": f"sha-{len(generated)}",
                }

            with (
                patch.dict(
                    tm.config.app,
                    {
                        "solo_stack_mode": True,
                        "solo_stack_thumbnail_enabled": True,
                        "solo_stack_thumbnail_headline": "Custom headline",
                        "solo_stack_thumbnail_frame_offset_seconds": 2.5,
                    },
                ),
                patch.object(tm.utils, "task_dir", return_value=directory),
                patch.object(
                    tm.thumbnail,
                    "generate_solo_stack_thumbnail",
                    side_effect=make_thumbnail,
                ),
                patch.object(
                    tm.task_artifacts,
                    "patch_script_data",
                    return_value=True,
                ) as persist,
            ):
                paths, records, warnings = tm._generate_solo_stack_thumbnails(
                    "task-thumb",
                    ["/tmp/final-1.mp4", "/tmp/final-2.mp4"],
                    "Topic headline",
                )

        self.assertEqual(len(paths), 2)
        self.assertEqual(len(records), 2)
        self.assertEqual(warnings, [])
        self.assertEqual(generated[0][2:], ("Custom headline", 2.5))
        self.assertEqual(persist.call_args.kwargs["solo_stack_thumbnails"], records)
        self.assertEqual([record["video_index"] for record in records], [1, 2])

    def test_thumbnail_records_preserve_video_index_when_an_earlier_generation_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.dict(
                    tm.config.app,
                    {"solo_stack_mode": True, "solo_stack_thumbnail_enabled": True},
                ),
                patch.object(tm.utils, "task_dir", return_value=directory),
                patch.object(
                    tm.thumbnail,
                    "generate_solo_stack_thumbnail",
                    side_effect=[
                        RuntimeError("frame extraction failed"),
                        {
                            "path": "/tmp/cover-2.jpg",
                            "source_video": "/tmp/final-2.mp4",
                            "thumbnail_sha256": "sha-2",
                        },
                    ],
                ),
                patch.object(tm.task_artifacts, "patch_script_data", return_value=True),
            ):
                paths, records, warnings = tm._generate_solo_stack_thumbnails(
                    "task-thumb-partial",
                    ["/tmp/final-1.mp4", "/tmp/final-2.mp4"],
                    "Topic headline",
                )

        self.assertEqual(paths, [None, "/tmp/cover-2.jpg"])
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["video_index"], 2)
        self.assertTrue(any("thumbnail 1 could not be generated" in item for item in warnings))

    def test_thumbnail_provenance_failure_blocks_thumbnail_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.dict(
                    tm.config.app,
                    {"solo_stack_mode": True, "solo_stack_thumbnail_enabled": True},
                ),
                patch.object(tm.utils, "task_dir", return_value=directory),
                patch.object(
                    tm.thumbnail,
                    "generate_solo_stack_thumbnail",
                    return_value={"path": "/tmp/cover.jpg", "thumbnail_sha256": "abc"},
                ),
                patch.object(tm.task_artifacts, "patch_script_data", return_value=False),
            ):
                paths, records, warnings = tm._generate_solo_stack_thumbnails(
                    "task-thumb", ["/tmp/final.mp4"], "Topic headline"
                )

        self.assertEqual(paths, [None])
        self.assertEqual(len(records), 1)
        self.assertTrue(any("provenance could not be persisted" in item for item in warnings))

    def test_thumbnail_generation_is_skipped_when_solo_stack_is_disabled(self):
        with patch.dict(tm.config.app, {"solo_stack_mode": False}):
            with patch.object(tm.thumbnail, "generate_solo_stack_thumbnail") as generate:
                paths, records, warnings = tm._generate_solo_stack_thumbnails(
                    "task-standard", ["/tmp/final.mp4"], "Topic headline"
                )

        self.assertEqual(paths, [None])
        self.assertEqual(records, [])
        self.assertEqual(warnings, [])
        generate.assert_not_called()

    def test_cross_post_worker_uses_the_matching_thumbnail_for_each_video(self):
        with tempfile.TemporaryDirectory() as directory:
            first = Path(directory) / "cover-1.jpg"
            second = Path(directory) / "cover-2.jpg"
            first.write_bytes(b"jpeg")
            second.write_bytes(b"jpeg")
            upload = MagicMock(return_value={"success": True, "results": []})
            with (
                patch.object(tm, "_patch_cross_post_state", return_value=True),
                patch.object(
                    tm.llm,
                    "generate_social_metadata",
                    return_value={
                        "title": "AI software",
                        "caption": "Evidence-led overview.",
                        "hashtags": ["AI", "software"],
                    },
                ),
                patch.object(tm.upload_post, "cross_post_video", upload),
            ):
                tm._run_cross_post(
                    "task-thumb",
                    ("/tmp/final-1.mp4", "/tmp/final-2.mp4"),
                    "AI software",
                    "Evidence-led overview.",
                    "en",
                    ("youtube",),
                    "private",
                    False,
                    False,
                    {"solo_stack_mode": False},
                    (str(first), str(second)),
                    True,
                )

        self.assertEqual(upload.call_count, 2)
        self.assertEqual(
            upload.call_args_list[0].kwargs["youtube_extra"]["thumbnail_path"],
            str(first),
        )
        self.assertEqual(
            upload.call_args_list[1].kwargs["youtube_extra"]["thumbnail_path"],
            str(second),
        )

    def test_cross_post_worker_rechecks_thumbnail_after_queueing(self):
        upload = MagicMock()
        with (
            patch.object(tm, "_patch_cross_post_state", return_value=True),
            patch.object(tm, "_record_cross_post_failure") as record_failure,
            patch.object(tm.upload_post, "cross_post_video", upload),
        ):
            tm._run_cross_post(
                "task-thumb-deleted",
                ("/tmp/final-1.mp4",),
                "AI software",
                "Evidence-led overview.",
                "en",
                ("youtube",),
                "private",
                False,
                False,
                {"solo_stack_mode": False},
                ("/tmp/thumbnail-deleted-after-queue.jpg",),
                True,
            )

        upload.assert_not_called()
        record_failure.assert_called_once()
        self.assertIn("required generated thumbnail is missing", str(record_failure.call_args.args[1]))

    def test_schedule_cross_post_rejects_missing_required_thumbnail_before_queueing(self):
        slots = MagicMock()
        executor = MagicMock()
        with (
            patch.object(tm, "_cross_post_slots", slots),
            patch.object(tm, "_cross_post_executor", executor),
            patch.object(tm, "_patch_cross_post_state", return_value=True),
        ):
            error = tm._schedule_cross_post(
                task_id="cross-post-thumbnail-missing",
                video_paths=["final.mp4"],
                params=VideoParams(video_subject="AI software"),
                video_script="A sourced product overview.",
                platforms=["youtube"],
                youtube_privacy_status="private",
                youtube_contains_synthetic_media=False,
                youtube_thumbnail_paths=[None],
                youtube_thumbnail_required=True,
            )

        self.assertIn("required generated thumbnail is missing", error)
        slots.acquire.assert_not_called()
        executor.submit.assert_not_called()


class TestTaskService(unittest.TestCase):
    def setUp(self):
        # 发布 Future 注册表是进程级状态。测试间清理可以避免某个模拟 Future
        # 影响后续恢复测试，同时不会触碰真正线程池中的生产任务。
        with tm._cross_post_registry_lock:
            tm._cross_post_futures.clear()

    def tearDown(self):
        with tm._cross_post_registry_lock:
            tm._cross_post_futures.clear()

    def _write_operator_approved_visual_task(self, directory):
        task_root = Path(directory)
        image_path = task_root / "solo_stack_assets" / "official.png"
        image_path.parent.mkdir(parents=True)
        image_bytes = b"approved-official-visual"
        image_path.write_bytes(image_bytes)
        (task_root / "script.json").write_text(
            json.dumps({
                "expected_visual_scenes": ["Pricing", "Features"],
                "material_sources": [{
                    "provider": "pexels",
                    "local_file": "stock.mp4",
                    "search_term": "Features",
                }],
            }),
            encoding="utf-8",
        )
        (task_root / "product_research.json").write_text(
            json.dumps({
                "official_visual_assets": [{
                    "download_status": "downloaded_for_review",
                    "local_path": "solo_stack_assets/official.png",
                    "content_sha256": hashlib.sha256(image_bytes).hexdigest(),
                    "rights_status": "user_attested",
                    "rights_basis": "user_owned",
                    "rights_reference": "operator confirmed ownership",
                    "rights_eligible_for_auto_use": False,
                    "visual_authenticity_status": "user_attested_against_source",
                    "selected_for_manual_timeline_review": True,
                    "scene_label": "Pricing",
                    "visual_review": {
                        "status": "user_attested",
                        "authenticity_confirmed": True,
                        "approved_for_current_render": True,
                        "automatic_timeline_insertion": False,
                        "scene_label": "Pricing",
                        "content_sha256": hashlib.sha256(image_bytes).hexdigest(),
                        "rights_basis": "user_owned",
                        "rights_reference": "operator confirmed ownership",
                        "reviewed_at": "2026-12-05T10:00:00Z",
                    },
                }]
            }),
            encoding="utf-8",
        )
        return image_path

    def test_operator_approved_visual_is_rendered_and_mapped_to_exact_scene(self):
        with tempfile.TemporaryDirectory() as directory:
            self._write_operator_approved_visual_task(directory)
            rendered_path = Path(directory) / "official-scene.mp4"
            rendered_path.write_bytes(b"rendered-clip")
            params = VideoParams(
                video_subject="AI software",
                video_clip_duration=4,
                image_motion="zoom",
            )
            with (
                patch.dict(tm.config.app, {"solo_stack_mode": True}),
                patch.object(tm.utils, "task_dir", return_value=directory),
                patch.object(
                    tm.video,
                    "render_image_zoom_video",
                    return_value=str(rendered_path),
                ) as render_image,
            ):
                result = tm._append_operator_approved_official_visuals(
                    "approved-visual-task", ["stock.mp4"], params
                )
                groups = tm._get_material_source_groups(
                    "approved-visual-task", result
                )
                script_data = json.loads(
                    (Path(directory) / "script.json").read_text(encoding="utf-8")
                )

        render_image.assert_called_once()
        self.assertEqual(result, [str(rendered_path), "stock.mp4"])
        self.assertEqual(groups[str(rendered_path)], "Pricing")
        self.assertEqual(groups["stock.mp4"], "Features")
        self.assertEqual(
            script_data["material_sources"][0]["timeline_approval"],
            "operator_approved_manual",
        )

    def test_changed_or_unapproved_visual_is_never_rendered(self):
        with tempfile.TemporaryDirectory() as directory:
            image_path = self._write_operator_approved_visual_task(directory)
            image_path.write_bytes(b"changed-after-approval")
            params = VideoParams(video_subject="AI software")
            with (
                patch.dict(tm.config.app, {"solo_stack_mode": True}),
                patch.object(tm.utils, "task_dir", return_value=directory),
                patch.object(tm.video, "render_image_zoom_video") as render_image,
            ):
                result = tm._append_operator_approved_official_visuals(
                    "changed-visual-task", ["stock.mp4"], params
                )

        render_image.assert_not_called()
        self.assertEqual(result, ["stock.mp4"])

    def test_approval_added_after_material_boundary_is_not_used_in_current_render(self):
        with tempfile.TemporaryDirectory() as directory:
            self._write_operator_approved_visual_task(directory)
            report_path = Path(directory) / "product_research.json"
            report = json.loads(report_path.read_text(encoding="utf-8"))
            report["official_visual_assets"][0]["visual_review"][
                "approved_for_current_render"
            ] = False
            report_path.write_text(json.dumps(report), encoding="utf-8")
            params = VideoParams(video_subject="AI software")

            with (
                patch.dict(tm.config.app, {"solo_stack_mode": True}),
                patch.object(tm.utils, "task_dir", return_value=directory),
                patch.object(tm.video, "render_image_zoom_video") as render_image,
            ):
                snapshot = tm._snapshot_operator_approved_official_visuals(
                    "approval-boundary-task"
                )

                # Approval arrives after the material-preparation boundary.
                report["official_visual_assets"][0]["visual_review"][
                    "approved_for_current_render"
                ] = True
                report_path.write_text(json.dumps(report), encoding="utf-8")

                result = tm._append_operator_approved_official_visuals(
                    "approval-boundary-task",
                    ["stock.mp4"],
                    params,
                    approval_snapshot=snapshot,
                )
                persisted_snapshot = json.loads(
                    (
                        Path(directory)
                        / "official_visual_approval_snapshot.json"
                    ).read_text(encoding="utf-8")
                )

        render_image.assert_not_called()
        self.assertEqual(result, ["stock.mp4"])
        self.assertFalse(
            persisted_snapshot["assets"][0]["visual_review"][
                "approved_for_current_render"
            ]
        )
        self.assertIn("captured_at_unix", persisted_snapshot)

    def test_approval_snapshot_persistence_failure_aborts_material_boundary(self):
        with tempfile.TemporaryDirectory() as directory:
            self._write_operator_approved_visual_task(directory)
            with (
                patch.object(tm.utils, "task_dir", return_value=directory),
                patch.object(
                    tm.tempfile,
                    "mkstemp",
                    side_effect=OSError("disk full"),
                ),
            ):
                with self.assertRaisesRegex(
                    RuntimeError, "could not persist the official-visual approval snapshot"
                ):
                    tm._snapshot_operator_approved_official_visuals(
                        "approval-snapshot-write-failure"
                    )

    def test_local_uploads_are_distributed_across_script_scenes_in_order(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "script.json").write_text(
                json.dumps({
                    "expected_visual_scenes": [
                        "Hook", "Problem", "Feature", "Verdict", "CTA"
                    ],
                    "material_sources": [],
                }),
                encoding="utf-8",
            )
            local_materials = [
                type("LocalMaterial", (), {
                    "provider": "local",
                    "url": str(Path(directory) / f"clip-{index}.mp4"),
                    "duration": 4,
                    "source_info": (
                        {"search_term": "Operator-selected scene", "scene_assignment": "user_supplied_filename"}
                        if index == 1 else {}
                    ),
                })()
                for index in range(3)
            ]
            with (
                patch.object(tm.utils, "task_dir", return_value=directory),
                patch.object(tm.material, "_persist_material_sources") as persist,
            ):
                tm._append_local_material_source_records(
                    "local-scene-assignment", local_materials
                )

        records = persist.call_args.args[1]
        self.assertEqual(
            [record["search_term"] for record in records],
            ["Hook", "Operator-selected scene", "CTA"],
        )
        self.assertEqual(
            records[0]["scene_assignment"],
            "ordered_upload_distribution",
        )
        self.assertEqual(
            records[1]["scene_assignment"],
            "user_supplied_filename",
        )
        self.assertEqual(
            records[2]["scene_assignment"],
            "ordered_upload_distribution",
        )

    def test_user_scene_label_overrides_prior_upload_order_assignment(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "script.json").write_text(
                json.dumps({
                    "expected_visual_scenes": ["Hook", "Pricing"],
                    "material_sources": [{
                        "provider": "local",
                        "local_file": "clip-0.mp4",
                        "search_term": "Hook",
                        "scene_assignment": "ordered_upload_distribution",
                    }],
                }),
                encoding="utf-8",
            )
            local_material = type("LocalMaterial", (), {
                "provider": "local",
                "url": str(Path(directory) / "clip-0.mp4"),
                "duration": 4,
                "source_info": {
                    "search_term": "Pricing",
                    "scene_assignment": "user_supplied_filename",
                },
            })()
            with (
                patch.object(tm.utils, "task_dir", return_value=directory),
                patch.object(tm.material, "_persist_material_sources") as persist,
            ):
                tm._append_local_material_source_records(
                    "local-scene-manual-override", [local_material]
                )

        record = persist.call_args.args[1][0]
        self.assertEqual(record["search_term"], "Pricing")
        self.assertEqual(record["scene_assignment"], "user_supplied_filename")

    def test_approved_official_visual_can_supply_local_material_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            self._write_operator_approved_visual_task(directory)
            rendered_path = Path(directory) / "official-only.mp4"
            rendered_path.write_bytes(b"rendered-clip")
            params = VideoParams(
                video_subject="AI software",
                video_source="local",
                video_materials=[],
            )
            with (
                patch.dict(tm.config.app, {"solo_stack_mode": True}),
                patch.object(tm.utils, "task_dir", return_value=directory),
                patch.object(
                    tm.video,
                    "render_image_zoom_video",
                    return_value=str(rendered_path),
                ),
            ):
                result = tm.get_video_materials(
                    "official-only-task",
                    params,
                    ["Pricing"],
                    audio_duration=10,
                )
                # The task pipeline invokes the attachment step once more after
                # get_video_materials returns. The second pass must reuse the
                # already rendered task-local clip instead of encoding it again.
                repeated = tm._append_operator_approved_official_visuals(
                    "official-only-task", result, params
                )

        render_image.assert_called_once()
        self.assertEqual(result, [str(rendered_path)])
        self.assertEqual(repeated, result)

    def test_tampered_cached_official_visual_clip_is_rerendered_and_rehashed(self):
        with tempfile.TemporaryDirectory() as directory:
            self._write_operator_approved_visual_task(directory)
            rendered_path = Path(directory) / "official-scene.mp4"
            rendered_path.write_bytes(b"rendered-clip")
            params = VideoParams(
                video_subject="AI software",
                video_clip_duration=4,
                image_motion="zoom",
            )
            with (
                patch.dict(tm.config.app, {"solo_stack_mode": True}),
                patch.object(tm.utils, "task_dir", return_value=directory),
                patch.object(
                    tm.video,
                    "render_image_zoom_video",
                    return_value=str(rendered_path),
                ) as render_image,
            ):
                first = tm._append_operator_approved_official_visuals(
                    "tampered-rendered-visual", [], params
                )
                self.assertEqual(first, [str(rendered_path)])

                rendered_path.write_bytes(b"tampered-rendered-clip")

                def restore_rendered_clip(*args, **kwargs):
                    rendered_path.write_bytes(b"rendered-clip-restored")
                    return str(rendered_path)

                render_image.side_effect = restore_rendered_clip
                second = tm._append_operator_approved_official_visuals(
                    "tampered-rendered-visual", [], params
                )
                script_data = json.loads(
                    (Path(directory) / "script.json").read_text(encoding="utf-8")
                )

        self.assertEqual(second, [str(rendered_path)])
        self.assertEqual(render_image.call_count, 2)
        record = next(
            item for item in script_data["material_sources"]
            if item.get("provider") == "official_visual_review"
        )
        self.assertEqual(
            record["rendered_sha256"],
            hashlib.sha256(b"rendered-clip-restored").hexdigest(),
        )

    def test_official_visual_is_not_inserted_when_scene_provenance_cannot_be_saved(self):
        with tempfile.TemporaryDirectory() as directory:
            self._write_operator_approved_visual_task(directory)
            rendered_path = Path(directory) / "not-inserted.mp4"
            rendered_path.write_bytes(b"rendered-clip")
            params = VideoParams(video_subject="AI software")
            with (
                patch.dict(tm.config.app, {"solo_stack_mode": True}),
                patch.object(tm.utils, "task_dir", return_value=directory),
                patch.object(
                    tm.video,
                    "render_image_zoom_video",
                    return_value=str(rendered_path),
                ),
                patch.object(
                    tm.task_artifacts,
                    "patch_script_data",
                    return_value=False,
                ),
            ):
                result = tm._append_operator_approved_official_visuals(
                    "provenance-save-failure", ["stock.mp4"], params
                )

        self.assertEqual(result, ["stock.mp4"])

    def test_pipeline_blocks_paid_video_source_before_script_generation(self):
        params = VideoParams(
            video_subject="AI software",
            video_source="wavespeed",
            voice_name="en-US-AriaNeural-Female",
        )
        with (
            patch.dict(tm.config.app, {"solo_stack_mode": True}),
            patch.object(tm.sm.state, "update_task"),
            patch.object(tm.generation_progress, "stage"),
            patch.object(tm, "_mark_task_failed", return_value={"failed_stage": "preflight"}) as fail,
            patch.object(tm, "generate_script") as generate_script,
        ):
            result = tm._run_pipeline("blocked-paid-video-source", params)

        self.assertEqual(result["failed_stage"], "preflight")
        self.assertIn("free-only policy", fail.call_args.args[2])
        generate_script.assert_not_called()

    def test_pipeline_blocks_paid_background_music_before_render(self):
        params = VideoParams(
            video_subject="AI software",
            video_source="free_multi",
            voice_name="en-US-AriaNeural-Female",
            bgm_type="elevenlabs",
        )
        with (
            patch.dict(tm.config.app, {"solo_stack_mode": True}),
            patch.object(tm.sm.state, "update_task"),
            patch.object(tm.generation_progress, "stage"),
            patch.object(tm, "_mark_task_failed", return_value={"failed_stage": "preflight"}) as fail,
            patch.object(tm, "generate_script") as generate_script,
        ):
            result = tm._run_pipeline("blocked-paid-music", params)

        self.assertEqual(result["failed_stage"], "preflight")
        self.assertIn("blocks paid AI music", fail.call_args.args[2])
        generate_script.assert_not_called()

    def test_pipeline_blocks_paid_tts_voice_before_synthesis(self):
        params = VideoParams(
            video_subject="AI software",
            video_source="free_multi",
            voice_name="elevenlabs:Rachel",
        )
        with (
            patch.dict(tm.config.app, {"solo_stack_mode": True}),
            patch.object(tm.sm.state, "update_task"),
            patch.object(tm.generation_progress, "stage"),
            patch.object(tm, "_mark_task_failed", return_value={"failed_stage": "preflight"}) as fail,
            patch.object(tm, "generate_script") as generate_script,
        ):
            result = tm._run_pipeline("blocked-paid-tts", params)

        self.assertEqual(result["failed_stage"], "preflight")
        self.assertIn("free-only policy", fail.call_args.args[2])
        generate_script.assert_not_called()

    def test_solo_stack_defaults_to_script_matched_visuals_and_english_voice(self):
        params = VideoParams(video_subject="Solo Stack")
        self.assertTrue(params.match_materials_to_script)
        self.assertTrue(VideoTermsParams().match_materials_to_script)
        self.assertEqual(params.voice_name, "en-US-AriaNeural-Female")

    def test_free_multi_combines_user_recordings_with_stock_broll(self):
        local_item = MaterialInfo(
            provider="local",
            url="/storage/local_videos/screen-recording.mp4",
            duration=30,
            source_info={
                "license_name": "User-owned or permission-confirmed material",
                "rights_status": "user_confirmed",
                "rights_eligible_for_auto_use": True,
            },
        )
        params = VideoParams(
            video_subject="AI software walkthrough",
            video_source="free_multi",
            video_materials=[local_item],
        )
        with (
            patch.object(tm.video, "preprocess_video", return_value=[local_item]) as preprocess,
            patch.object(tm.material, "download_videos", return_value=["stock-broll.mp4"]) as download,
            patch.object(tm, "_append_local_material_source_records") as persist_local,
        ):
            result = tm.get_video_materials(
                "solo-stack-mixed-media",
                params,
                ["AI software dashboard"],
                30,
            )

        self.assertEqual(
            result,
            ["/storage/local_videos/screen-recording.mp4", "stock-broll.mp4"],
        )
        preprocess.assert_called_once()
        download.assert_called_once()
        persist_local.assert_called_once_with(
            "solo-stack-mixed-media", [local_item]
        )

    def test_is_task_busy_covers_generation_and_cross_posting(self):
        """删除入口必须同时识别视频生成和跨平台发布的活跃状态。"""
        busy_tasks = (
            {"state": tm.const.TASK_STATE_PROCESSING},
            {
                "state": tm.const.TASK_STATE_COMPLETE,
                "cross_post_state": tm.const.CROSS_POST_STATE_PENDING,
            },
            {
                "state": tm.const.TASK_STATE_COMPLETE,
                "cross_post_state": tm.const.CROSS_POST_STATE_PROCESSING,
            },
        )
        for task in busy_tasks:
            with self.subTest(task=task):
                self.assertTrue(tm.is_task_busy(task))

        self.assertFalse(
            tm.is_task_busy(
                {
                    "state": tm.const.TASK_STATE_COMPLETE,
                    "cross_post_state": tm.const.CROSS_POST_STATE_COMPLETE,
                }
            )
        )
        self.assertFalse(tm.is_task_busy(None))

    def test_generate_script_forwards_advanced_prompt_options(self):
        """
        任务生成入口和 WebUI/API 共用 VideoParams。这里验证自动生成文案时，
        高级提示词参数会继续传到 LLM 服务层，避免只在 /scripts 接口生效。
        """
        params = VideoParams(
            video_subject="咖啡",
            video_script="",
            video_language="zh-CN",
            paragraph_number=4,
            video_script_prompt="语气轻松",
            custom_system_prompt="Only write short narration.",
        )

        research = MagicMock()
        research.identity.status = "resolved"
        research.to_dict.return_value = {
            "status": "research_ready",
            "query": "咖啡",
            "identity": {"status": "resolved"},
        }
        research.to_prompt_context.return_value = "Official evidence: source and checked date."
        research.checked_at = "2026-12-04T22:00:00Z"
        research.pricing_claims = [
            tm.product_research.EvidenceClaim(
                "pricing",
                "Coffee Pro costs $20 per month.",
                ["$20"],
                "Pro",
                "https://coffee.example/pricing",
                "2026-12-04T22:00:00Z",
                "official_pricing",
            )
        ]
        research.plan_limit_claims = []
        research.feature_claims = []
        research.topic_claims = []
        research_service = MagicMock()
        research_service.research_product.return_value = research

        with (
            tempfile.TemporaryDirectory() as task_directory,
            patch.dict(tm.config.app, {"solo_stack_mode": True}),
            patch.dict(os.environ, {"SOLO_STACK_RESEARCH_ENABLED": "1"}),
            patch.object(tm.utils, "task_dir", return_value=task_directory),
            patch.object(
                tm.product_research,
                "ProductResearchService",
                return_value=research_service,
            ),
            patch.object(
                tm.llm, "generate_script", return_value="Coffee Pro costs $20 per month."
            ) as generate,
        ):
            result = tm.generate_script("task-id", params)
            report_path = Path(task_directory) / "product_research.json"
            self.assertTrue(report_path.is_file())
            trace_path = Path(task_directory) / "script_evidence_trace.json"
            self.assertTrue(trace_path.is_file())
            trace = json.loads(trace_path.read_text(encoding="utf-8"))
            self.assertEqual(trace["candidate_count"], 1)
            self.assertEqual(
                trace["paragraphs"][0]["candidate_claims"][0]["claim_id"],
                research.pricing_claims[0].claim_id,
            )

        self.assertEqual(result, "Coffee Pro costs $20 per month.")
        research_service.download_official_visuals.assert_called_once_with(
            research, Path(task_directory)
        )
        generate.assert_called_once_with(
            video_subject="咖啡",
            language="zh-CN",
            paragraph_number=4,
            video_script_prompt="语气轻松",
            custom_system_prompt="Only write short narration.",
            research_context="Official evidence: source and checked date.",
        )

    def test_generate_script_fails_closed_when_evidence_trace_cannot_be_saved(self):
        params = VideoParams(video_subject="Coffee", video_script="")
        research = MagicMock()
        research.identity.status = "resolved"
        research.status = "research_ready"
        research.to_dict.return_value = {
            "status": "research_ready",
            "query": "Coffee",
            "identity": {"status": "resolved"},
        }
        research.to_prompt_context.return_value = "Official evidence context."
        research.checked_at = "2026-12-05T00:00:00Z"
        research.pricing_claims = []
        research.plan_limit_claims = []
        research.feature_claims = []
        research.topic_claims = []
        research_service = MagicMock()
        research_service.research_product.return_value = research
        original_write_text = Path.write_text

        def fail_trace_write(path, data, *args, **kwargs):
            if path.name == "script_evidence_trace.json":
                raise OSError("simulated trace storage failure")
            return original_write_text(path, data, *args, **kwargs)

        with (
            tempfile.TemporaryDirectory() as task_directory,
            patch.dict(tm.config.app, {"solo_stack_mode": True}),
            patch.dict(os.environ, {"SOLO_STACK_RESEARCH_ENABLED": "1"}),
            patch.object(tm.utils, "task_dir", return_value=task_directory),
            patch.object(
                tm.product_research,
                "ProductResearchService",
                return_value=research_service,
            ),
            patch.object(
                tm.llm, "generate_script", return_value="Coffee is a useful tool."
            ) as generate,
            patch.object(Path, "write_text", autospec=True, side_effect=fail_trace_write),
            patch.object(tm, "_mark_task_failed", return_value=None) as fail,
        ):
            result = tm.generate_script("trace-write-failure", params)
            # The research report is retained as diagnostic context even though
            # the mandatory script-to-evidence trace could not be persisted.
            research_report_path = Path(task_directory) / "product_research.json"
            self.assertTrue(research_report_path.is_file())
            saved_report = json.loads(
                research_report_path.read_text(encoding="utf-8")
            )
            self.assertEqual(saved_report["identity"]["status"], "resolved")

        self.assertIsNone(result)
        generate.assert_called_once()
        fail.assert_called_once()
        self.assertEqual(fail.call_args.args[1], "research_trace")
        self.assertIn("audit artifact", fail.call_args.args[2])
        self.assertEqual(
            fail.call_args.kwargs["details"],
            {"research_report": "product_research.json"},
        )

    def test_pipeline_preserves_specific_script_generation_failure_stage(self):
        state = MemoryState()
        params = VideoParams(video_subject="Coffee")

        def fail_with_trace_error(task_id, _params):
            tm._mark_task_failed(task_id, "research_trace", "trace artifact unavailable")
            return None

        with (
            patch.object(tm.sm, "state", state),
            patch.object(tm, "generate_script", side_effect=fail_with_trace_error),
        ):
            result = tm.start("trace-stage-preservation", params, stop_at="script")

        self.assertEqual(result["state"], tm.const.TASK_STATE_FAILED)
        self.assertEqual(result["failed_stage"], "research_trace")
        self.assertEqual(result["error"], "trace artifact unavailable")

    def test_generate_script_preserves_ordinary_mpt_when_solo_stack_mode_is_off(self):
        params = VideoParams(video_subject="Coffee")
        with (
            patch.dict(tm.config.app, {"solo_stack_mode": False}),
            patch.dict(os.environ, {"SOLO_STACK_RESEARCH_ENABLED": "1"}),
            patch.object(tm.product_research, "ProductResearchService") as research,
            patch.object(tm.llm, "generate_script", return_value="Ordinary script.") as generate,
        ):
            result = tm.generate_script("ordinary-mpt-task", params)

        self.assertEqual(result, "Ordinary script.")
        research.assert_not_called()
        self.assertEqual(generate.call_args.kwargs["research_context"], "")

    def test_generate_script_falls_back_to_broad_topic_research(self):
        params = VideoParams(video_subject="AI tools for freelancers")
        product_report = MagicMock()
        product_report.identity.status = "unresolved"
        topic_report = MagicMock()
        topic_report.identity.status = "topic"
        topic_report.status = "topic_research_ready"
        topic_report.to_dict.return_value = {
            "status": "topic_research_ready",
            "query": "AI tools for freelancers",
            "identity": {"status": "topic"},
            "topic_sources": [],
        }
        topic_report.to_prompt_context.return_value = "Three independent topic sources."

        research_service = MagicMock()
        research_service.research_product.return_value = product_report
        research_service.research_topic.return_value = topic_report

        with (
            tempfile.TemporaryDirectory() as task_directory,
            patch.dict(tm.config.app, {"solo_stack_mode": True}),
            patch.dict(os.environ, {"SOLO_STACK_RESEARCH_ENABLED": "1"}),
            patch.object(tm.utils, "task_dir", return_value=task_directory),
            patch.object(
                tm.product_research,
                "ProductResearchService",
                return_value=research_service,
            ),
            patch.object(tm.llm, "generate_script", return_value="Topic script.") as generate,
        ):
            result = tm.generate_script("topic-task", params)

        self.assertEqual(result, "Topic script.")
        research_service.research_topic.assert_called_once_with("AI tools for freelancers")
        self.assertEqual(generate.call_args.kwargs["research_context"], "Three independent topic sources.")

    def test_generate_script_stops_when_product_identity_is_ambiguous(self):
        params = VideoParams(video_subject="Acme")
        research = MagicMock()
        research.identity.status = "ambiguous"
        research.to_dict.return_value = {
            "status": "identity_unresolved",
            "query": "Acme",
            "identity": {"status": "ambiguous"},
        }

        with (
            tempfile.TemporaryDirectory() as task_directory,
            patch.dict(tm.config.app, {"solo_stack_mode": True}),
            patch.dict(os.environ, {"SOLO_STACK_RESEARCH_ENABLED": "1"}),
            patch.object(tm.utils, "task_dir", return_value=task_directory),
            patch.object(
                tm.product_research,
                "ProductResearchService",
                return_value=MagicMock(research_product=MagicMock(return_value=research)),
            ),
            patch.object(tm, "_mark_task_failed", return_value=None) as fail,
            patch.object(tm.llm, "generate_script") as generate,
        ):
            result = tm.generate_script("ambiguous-product", params)

        self.assertIsNone(result)
        self.assertEqual(fail.call_args.args[1], "research")
        generate.assert_not_called()

    def test_solo_stack_renderer_receives_permission_confirmed_local_trim_ranges(self):
        with tempfile.TemporaryDirectory() as task_directory:
            task_root = Path(task_directory)
            (task_root / "script.json").write_text(
                json.dumps(
                    {
                        "material_sources": [
                            {
                                "provider": "local",
                                "rights_status": "user_confirmed",
                                "local_file": "screen.mp4",
                                "trim_start_seconds": 2.5,
                                "trim_end_seconds": 8.0,
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            params = VideoParams(
                video_subject="AI software",
                video_count=1,
                video_source="local",
            )
            local_material = MaterialInfo()
            local_material.provider = "local"
            local_material.url = "/storage/local/screen.mp4"
            local_material.source_info = {
                "rights_status": "user_confirmed",
                "trim_start_seconds": 2.5,
                "trim_end_seconds": 8.0,
            }
            params.video_materials = [local_material]

            with (
                patch.dict(
                    tm.config.app,
                    {
                        "solo_stack_mode": True,
                        "solo_stack_presenter_enabled": False,
                    },
                ),
                patch.dict(os.environ, {"SOLO_STACK_REQUIRE_FINAL_SCENE_QA": "0"}),
                patch.object(tm.utils, "task_dir", return_value=task_directory),
                patch.object(tm, "_get_material_source_groups", return_value={}),
                patch.object(tm.video, "combine_videos") as combine_videos,
                patch.object(tm.video, "generate_video"),
                patch.object(tm.task_artifacts, "patch_script_data", return_value=True),
                patch.object(tm.sm.state, "update_task"),
            ):
                tm.generate_final_videos(
                    task_id="local-trim-render",
                    params=params,
                    downloaded_videos=[str(task_root / "screen.mp4")],
                    audio_file="audio.mp3",
                    subtitle_path="",
                    audio_duration=5,
                )

        self.assertEqual(
            combine_videos.call_args.kwargs["source_trim_ranges"],
            {
                "screen.mp4": {
                    "start_seconds": 2.5,
                    "end_seconds": 8.0,
                }
            },
        )

    def test_solo_stack_render_blocks_when_trim_manifest_does_not_match_settings(self):
        with tempfile.TemporaryDirectory() as task_directory:
            task_root = Path(task_directory)
            (task_root / "script.json").write_text(
                json.dumps(
                    {
                        "material_sources": [
                            {
                                "provider": "local",
                                "rights_status": "user_confirmed",
                                "local_file": "screen.mp4",
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            params = VideoParams(
                video_subject="AI software",
                video_count=1,
                video_source="local",
            )
            local_material = MaterialInfo()
            local_material.provider = "local"
            local_material.url = "/storage/local/screen.mp4"
            local_material.source_info = {
                "rights_status": "user_confirmed",
                "trim_start_seconds": 2.5,
                "trim_end_seconds": 8.0,
            }
            params.video_materials = [local_material]

            with (
                patch.dict(
                    tm.config.app,
                    {"solo_stack_mode": True, "solo_stack_presenter_enabled": False},
                ),
                patch.object(tm.utils, "task_dir", return_value=task_directory),
                patch.object(tm, "_get_material_source_groups", return_value={}),
                patch.object(tm.video, "combine_videos") as combine_videos,
            ):
                with self.assertRaisesRegex(RuntimeError, "trim provenance is missing or changed"):
                    tm.generate_final_videos(
                        task_id="local-trim-manifest-mismatch",
                        params=params,
                        downloaded_videos=[str(task_root / "screen.mp4")],
                        audio_file="audio.mp3",
                        subtitle_path="",
                        audio_duration=5,
                    )

        combine_videos.assert_not_called()

    def test_generate_final_videos_forwards_clip_speed_and_fit_mode(self):
        """任务编排层必须把画面速度和适配模式传给视频合成服务。"""
        params = VideoParams(
            video_subject="test",
            video_count=1,
            video_clip_speed=1.25,
            video_fit_mode="contain",
        )

        with (
            patch.object(tm.video, "combine_videos") as combine_videos,
            patch.object(tm.video, "generate_video"),
            patch.object(tm.sm.state, "update_task"),
        ):
            tm.generate_final_videos(
                task_id="clip-speed-task",
                params=params,
                downloaded_videos=["material.mp4"],
                audio_file="audio.mp3",
                subtitle_path="",
                audio_duration=5,
            )

        self.assertEqual(combine_videos.call_args.kwargs["clip_speed"], 1.25)
        self.assertEqual(
            combine_videos.call_args.kwargs["video_fit_mode"],
            params.video_fit_mode,
        )

    def test_single_video_render_receives_narration_scene_labels(self):
        """Single-video renders must pass manifest keywords to motion graphics."""
        params = VideoParams(
            video_subject="test",
            video_count=1,
            match_materials_to_script=True,
            video_source="pexels",
        )

        with (
            patch.object(
                tm, "_get_material_source_groups",
                return_value={"material-hash.mp4": "AI coding assistant"},
            ) as get_groups,
            patch.object(tm.video, "combine_videos") as combine_videos,
            patch.object(tm.video, "generate_video"),
            patch.object(tm.sm.state, "update_task"),
        ):
            tm.generate_final_videos(
                task_id="single-scene-label",
                params=params,
                downloaded_videos=["/tmp/material-hash.mp4"],
                audio_file="audio.mp3",
                subtitle_path="",
                audio_duration=5,
            )

        get_groups.assert_called_once_with(
            "single-scene-label", ["/tmp/material-hash.mp4"]
        )
        self.assertEqual(
            combine_videos.call_args.kwargs["source_groups"],
            {"material-hash.mp4": "AI coding assistant"},
        )

    def test_local_solo_stack_render_runs_required_final_scene_qa(self):
        """Local recordings must pass the same required final-scene QA as stock footage."""
        params = VideoParams(
            video_subject="AI software",
            video_count=1,
            video_source="local",
            match_materials_to_script=True,
        )

        with tempfile.TemporaryDirectory() as task_directory:
            task_root = Path(task_directory)
            script_path = task_root / "script.json"
            script_path.write_text(
                json.dumps({
                    "expected_visual_scenes": ["Hook"],
                    "material_sources": [{
                        "local_file": "local-clip.mp4",
                        "search_term": "Hook",
                    }],
                }),
                encoding="utf-8",
            )

            def combine(**kwargs):
                timeline_path = kwargs["combined_video_path"] + ".timeline.json"
                Path(timeline_path).write_text(
                    json.dumps({
                        "segments": [{
                            "clip_index": 0,
                            "source_file": "local-clip.mp4",
                            "scene": "Hook",
                            "start_seconds": 0.0,
                            "end_seconds": 5.0,
                            "duration_seconds": 5.0,
                        }],
                        "duration_seconds": 5.0,
                    }),
                    encoding="utf-8",
                )

            def render(**kwargs):
                Path(kwargs["output_file"]).write_bytes(b"rendered-mp4")
                return True

            accepted = MagicMock(accepted=True, score=0.95, rationale="Matches the Hook scene.")
            with (
                patch.dict(
                    tm.config.app,
                    {"solo_stack_mode": True, "solo_stack_presenter_enabled": False},
                ),
                patch.dict(os.environ, {"SOLO_STACK_REQUIRE_FINAL_SCENE_QA": "1"}),
                patch.object(tm.utils, "task_dir", return_value=task_directory),
                patch.object(tm._render_backend, "combine_videos", side_effect=combine),
                patch.object(tm._render_backend, "generate_video", side_effect=render),
                patch.object(
                    tm.video_qa,
                    "inspect_rendered_video",
                    return_value=tm.video_qa.VideoQAReport(True, {}, ()),
                ) as inspect_video_qa,
                patch.object(tm.visual_verifier, "verifier_configured", return_value=True),
                patch.object(
                    tm.visual_verifier,
                    "verify_video_segment",
                    return_value=accepted,
                ) as verify_segment,
                patch.object(tm.task_artifacts, "patch_script_data", return_value=True),
                patch.object(tm.sm.state, "update_task"),
            ):
                final_paths, _, _ = tm.generate_final_videos(
                    task_id="local-scene-qa",
                    params=params,
                    downloaded_videos=[str(task_root / "local-clip.mp4")],
                    audio_file="audio.mp3",
                    subtitle_path="",
                    audio_duration=5,
                )

        self.assertEqual(len(final_paths), 1)
        self.assertTrue(
            inspect_video_qa.call_args.kwargs["strict_caption_readability"]
        )
        verify_segment.assert_called_once_with(
            final_paths[0], "Hook", 0.0, 5.0
        )

    def test_local_solo_stack_required_scene_qa_fails_when_segment_uses_off_script_scene(self):
        params = VideoParams(
            video_subject="AI software",
            video_count=1,
            video_source="local",
            match_materials_to_script=True,
        )

        with tempfile.TemporaryDirectory() as task_directory:
            task_root = Path(task_directory)
            (task_root / "script.json").write_text(
                json.dumps({
                    "expected_visual_scenes": ["Hook", "Pricing"],
                    "material_sources": [
                        {"local_file": "hook.mp4", "search_term": "Hook"},
                        {"local_file": "pricing.mp4", "search_term": "Pricing"},
                    ],
                }),
                encoding="utf-8",
            )

            def combine(**kwargs):
                Path(kwargs["combined_video_path"] + ".timeline.json").write_text(
                    json.dumps({
                        "segments": [
                            {
                                "clip_index": 0, "source_file": "hook.mp4",
                                "scene": "Hook", "start_seconds": 0.0,
                                "end_seconds": 2.5, "duration_seconds": 2.5,
                            },
                            {
                                "clip_index": 1, "source_file": "unrelated.mp4",
                                "scene": "unrelated product montage", "start_seconds": 2.5,
                                "end_seconds": 4.0, "duration_seconds": 1.5,
                            },
                            {
                                "clip_index": 2, "source_file": "pricing.mp4",
                                "scene": "Pricing", "start_seconds": 4.0,
                                "end_seconds": 5.0, "duration_seconds": 1.0,
                            },
                        ],
                        "duration_seconds": 5.0,
                    }),
                    encoding="utf-8",
                )

            def render(**kwargs):
                Path(kwargs["output_file"]).write_bytes(b"rendered-mp4")
                return True

            accepted = MagicMock(accepted=True, score=0.95, rationale="Matches the scene.")
            with (
                patch.dict(
                    tm.config.app,
                    {"solo_stack_mode": True, "solo_stack_presenter_enabled": False},
                ),
                patch.dict(os.environ, {"SOLO_STACK_REQUIRE_FINAL_SCENE_QA": "1"}),
                patch.object(tm.utils, "task_dir", return_value=task_directory),
                patch.object(tm._render_backend, "combine_videos", side_effect=combine),
                patch.object(tm._render_backend, "generate_video", side_effect=render),
                patch.object(
                    tm.video_qa,
                    "inspect_rendered_video",
                    return_value=tm.video_qa.VideoQAReport(True, {}, ()),
                ),
                patch.object(tm.visual_verifier, "verifier_configured", return_value=True),
                patch.object(
                    tm.visual_verifier,
                    "verify_video_segment",
                    return_value=accepted,
                ) as verify_segment,
                patch.object(tm.task_artifacts, "patch_script_data", return_value=True),
                patch.object(tm.sm.state, "update_task"),
            ):
                with self.assertRaisesRegex(RuntimeError, r"scene label\(s\) outside the script"):
                    tm.generate_final_videos(
                        task_id="local-scene-qa-off-script",
                        params=params,
                        downloaded_videos=[
                            str(task_root / "hook.mp4"),
                            str(task_root / "unrelated.mp4"),
                            str(task_root / "pricing.mp4"),
                        ],
                        audio_file="audio.mp3",
                        subtitle_path="",
                        audio_duration=5,
                    )

        self.assertEqual(verify_segment.call_count, 3)

    def test_local_solo_stack_required_scene_qa_fails_when_scenes_are_out_of_script_order(self):
        """All scenes being present is insufficient when the final timeline scrambles them."""
        params = VideoParams(
            video_subject="AI software",
            video_count=1,
            video_source="local",
            match_materials_to_script=True,
        )

        with tempfile.TemporaryDirectory() as task_directory:
            task_root = Path(task_directory)
            (task_root / "script.json").write_text(
                json.dumps({
                    "expected_visual_scenes": ["Hook", "Pricing", "CTA"],
                    "material_sources": [
                        {"local_file": "hook.mp4", "search_term": "Hook"},
                        {"local_file": "pricing.mp4", "search_term": "Pricing"},
                        {"local_file": "cta.mp4", "search_term": "CTA"},
                    ],
                }),
                encoding="utf-8",
            )

            def combine(**kwargs):
                Path(kwargs["combined_video_path"] + ".timeline.json").write_text(
                    json.dumps({
                        "segments": [
                            {"clip_index": 0, "source_file": "hook.mp4", "scene": "Hook",
                             "start_seconds": 0.0, "end_seconds": 1.5, "duration_seconds": 1.5},
                            {"clip_index": 1, "source_file": "cta.mp4", "scene": "CTA",
                             "start_seconds": 1.5, "end_seconds": 3.5, "duration_seconds": 2.0},
                            {"clip_index": 2, "source_file": "pricing.mp4", "scene": "Pricing",
                             "start_seconds": 3.5, "end_seconds": 5.0, "duration_seconds": 1.5},
                        ],
                        "duration_seconds": 5.0,
                    }),
                    encoding="utf-8",
                )

            def render(**kwargs):
                Path(kwargs["output_file"]).write_bytes(b"rendered-mp4")
                return True

            accepted = MagicMock(accepted=True, score=0.95, rationale="Matches the scene.")
            with (
                patch.dict(
                    tm.config.app,
                    {"solo_stack_mode": True, "solo_stack_presenter_enabled": False},
                ),
                patch.dict(os.environ, {"SOLO_STACK_REQUIRE_FINAL_SCENE_QA": "1"}),
                patch.object(tm.utils, "task_dir", return_value=task_directory),
                patch.object(tm._render_backend, "combine_videos", side_effect=combine),
                patch.object(tm._render_backend, "generate_video", side_effect=render),
                patch.object(
                    tm.video_qa,
                    "inspect_rendered_video",
                    return_value=tm.video_qa.VideoQAReport(True, {}, ()),
                ),
                patch.object(tm.visual_verifier, "verifier_configured", return_value=True),
                patch.object(
                    tm.visual_verifier,
                    "verify_video_segment",
                    return_value=accepted,
                ) as verify_segment,
                patch.object(tm.task_artifacts, "patch_script_data", return_value=True),
                patch.object(tm.sm.state, "update_task"),
            ):
                with self.assertRaisesRegex(RuntimeError, "scene order does not match the script"):
                    tm.generate_final_videos(
                        task_id="local-scene-qa-out-of-order",
                        params=params,
                        downloaded_videos=[
                            str(task_root / "hook.mp4"),
                            str(task_root / "cta.mp4"),
                            str(task_root / "pricing.mp4"),
                        ],
                        audio_file="audio.mp3",
                        subtitle_path="",
                        audio_duration=5,
                    )

        self.assertEqual(verify_segment.call_count, 3)

    def test_local_solo_stack_required_scene_qa_fails_when_any_segment_is_unlabelled(self):
        """A labelled subset cannot hide an unrelated/unmapped final timeline clip."""
        params = VideoParams(
            video_subject="AI software",
            video_count=1,
            video_source="local",
            match_materials_to_script=True,
        )

        with tempfile.TemporaryDirectory() as task_directory:
            task_root = Path(task_directory)
            (task_root / "script.json").write_text(
                json.dumps({
                    "expected_visual_scenes": ["Hook", "Pricing"],
                    "material_sources": [
                        {"local_file": "hook.mp4", "search_term": "Hook"},
                        {"local_file": "pricing.mp4", "search_term": "Pricing"},
                    ],
                }),
                encoding="utf-8",
            )

            def combine(**kwargs):
                Path(kwargs["combined_video_path"] + ".timeline.json").write_text(
                    json.dumps({
                        "segments": [
                            {
                                "clip_index": 0,
                                "source_file": "hook.mp4",
                                "scene": "Hook",
                                "start_seconds": 0.0,
                                "end_seconds": 2.5,
                                "duration_seconds": 2.5,
                            },
                            {
                                "clip_index": 1,
                                "source_file": "unmapped.mp4",
                                "scene": "",
                                "start_seconds": 2.5,
                                "end_seconds": 4.0,
                                "duration_seconds": 1.5,
                            },
                            {
                                "clip_index": 2,
                                "source_file": "pricing.mp4",
                                "scene": "Pricing",
                                "start_seconds": 4.0,
                                "end_seconds": 5.0,
                                "duration_seconds": 1.0,
                            },
                        ],
                        "duration_seconds": 5.0,
                    }),
                    encoding="utf-8",
                )

            def render(**kwargs):
                Path(kwargs["output_file"]).write_bytes(b"rendered-mp4")
                return True

            accepted = MagicMock(accepted=True, score=0.95, rationale="Matches the scene.")
            with (
                patch.dict(
                    tm.config.app,
                    {"solo_stack_mode": True, "solo_stack_presenter_enabled": False},
                ),
                patch.dict(os.environ, {"SOLO_STACK_REQUIRE_FINAL_SCENE_QA": "1"}),
                patch.object(tm.utils, "task_dir", return_value=task_directory),
                patch.object(tm._render_backend, "combine_videos", side_effect=combine),
                patch.object(tm._render_backend, "generate_video", side_effect=render),
                patch.object(
                    tm.video_qa,
                    "inspect_rendered_video",
                    return_value=tm.video_qa.VideoQAReport(True, {}, ()),
                ),
                patch.object(tm.visual_verifier, "verifier_configured", return_value=True),
                patch.object(
                    tm.visual_verifier,
                    "verify_video_segment",
                    return_value=accepted,
                ) as verify_segment,
                patch.object(tm.task_artifacts, "patch_script_data", return_value=True),
                patch.object(tm.sm.state, "update_task"),
            ):
                with self.assertRaisesRegex(RuntimeError, "scene-unlabelled segment"):
                    tm.generate_final_videos(
                        task_id="local-scene-qa-unlabelled",
                        params=params,
                        downloaded_videos=[
                            str(task_root / "hook.mp4"),
                            str(task_root / "unmapped.mp4"),
                            str(task_root / "pricing.mp4"),
                        ],
                        audio_file="audio.mp3",
                        subtitle_path="",
                        audio_duration=5,
                    )

        self.assertEqual(verify_segment.call_count, 2)

    def test_local_solo_stack_required_scene_qa_fails_when_timeline_is_missing(self):
        """A local-only render cannot pass required scene QA without its timeline manifest."""
        params = VideoParams(
            video_subject="AI software",
            video_count=1,
            video_source="local",
            match_materials_to_script=True,
        )

        with tempfile.TemporaryDirectory() as task_directory:
            task_root = Path(task_directory)
            (task_root / "script.json").write_text(
                json.dumps({
                    "expected_visual_scenes": ["Hook"],
                    "material_sources": [{
                        "local_file": "local-clip.mp4",
                        "search_term": "Hook",
                    }],
                }),
                encoding="utf-8",
            )

            def render(**kwargs):
                Path(kwargs["output_file"]).write_bytes(b"rendered-mp4")
                return True

            with (
                patch.dict(
                    tm.config.app,
                    {"solo_stack_mode": True, "solo_stack_presenter_enabled": False},
                ),
                patch.dict(os.environ, {"SOLO_STACK_REQUIRE_FINAL_SCENE_QA": "1"}),
                patch.object(tm.utils, "task_dir", return_value=task_directory),
                patch.object(tm._render_backend, "combine_videos"),
                patch.object(tm._render_backend, "generate_video", side_effect=render),
                patch.object(
                    tm.video_qa,
                    "inspect_rendered_video",
                    return_value=tm.video_qa.VideoQAReport(True, {}, ()),
                ),
                patch.object(tm.visual_verifier, "verifier_configured", return_value=True),
                patch.object(tm.task_artifacts, "patch_script_data", return_value=True),
                patch.object(tm.sm.state, "update_task"),
            ):
                with self.assertRaisesRegex(RuntimeError, "Final MP4 quality checks failed"):
                    tm.generate_final_videos(
                        task_id="local-scene-qa-missing-timeline",
                        params=params,
                        downloaded_videos=[str(task_root / "local-clip.mp4")],
                        audio_file="audio.mp3",
                        subtitle_path="",
                        audio_duration=5,
                    )

    def test_local_solo_stack_required_scene_qa_fails_when_verifier_rejects_segment(self):
        """A rejected local scene segment must fail the final render quality gate."""
        params = VideoParams(
            video_subject="AI software",
            video_count=1,
            video_source="local",
            match_materials_to_script=True,
        )

        with tempfile.TemporaryDirectory() as task_directory:
            task_root = Path(task_directory)
            (task_root / "script.json").write_text(
                json.dumps({
                    "expected_visual_scenes": ["Hook"],
                    "material_sources": [{
                        "local_file": "local-clip.mp4",
                        "search_term": "Hook",
                    }],
                }),
                encoding="utf-8",
            )

            def combine(**kwargs):
                Path(kwargs["combined_video_path"] + ".timeline.json").write_text(
                    json.dumps({
                        "segments": [{
                            "clip_index": 0,
                            "source_file": "local-clip.mp4",
                            "scene": "Hook",
                            "start_seconds": 0.0,
                            "end_seconds": 5.0,
                            "duration_seconds": 5.0,
                        }],
                        "duration_seconds": 5.0,
                    }),
                    encoding="utf-8",
                )

            def render(**kwargs):
                Path(kwargs["output_file"]).write_bytes(b"rendered-mp4")
                return True

            rejected = MagicMock(
                accepted=False, score=0.2, rationale="The segment does not depict the Hook."
            )
            with (
                patch.dict(
                    tm.config.app,
                    {"solo_stack_mode": True, "solo_stack_presenter_enabled": False},
                ),
                patch.dict(os.environ, {"SOLO_STACK_REQUIRE_FINAL_SCENE_QA": "1"}),
                patch.object(tm.utils, "task_dir", return_value=task_directory),
                patch.object(tm._render_backend, "combine_videos", side_effect=combine),
                patch.object(tm._render_backend, "generate_video", side_effect=render),
                patch.object(
                    tm.video_qa,
                    "inspect_rendered_video",
                    return_value=tm.video_qa.VideoQAReport(True, {}, ()),
                ),
                patch.object(tm.visual_verifier, "verifier_configured", return_value=True),
                patch.object(
                    tm.visual_verifier, "verify_video_segment", return_value=rejected
                ),
                patch.object(tm.task_artifacts, "patch_script_data", return_value=True),
                patch.object(tm.sm.state, "update_task"),
            ):
                with self.assertRaisesRegex(RuntimeError, "failed visual relevance"):
                    tm.generate_final_videos(
                        task_id="local-scene-qa-rejected",
                        params=params,
                        downloaded_videos=[str(task_root / "local-clip.mp4")],
                        audio_file="audio.mp3",
                        subtitle_path="",
                        audio_duration=5,
                    )

    def test_stage_progress_reporter_maps_fraction_into_stage_range(self):
        """
        阶段内 0~1 的完成比例要换算到该阶段占用的进度区间，并保留任务已有的
        其它字段。越界或无法解析的比例不能把进度推到区间之外。
        """
        state = MemoryState()
        state.update_task("stage-progress", progress=40, video_subject="咖啡")

        with patch.object(tm.sm, "state", state):
            report = tm._stage_progress_reporter("stage-progress", 40, 50)
            for fraction, expected in (
                (0.0, 40),
                (0.55, 45),
                (1.0, 50),
                (3.0, 50),
                (-1.0, 40),
            ):
                with self.subTest(fraction=fraction):
                    report(fraction)
                    self.assertEqual(
                        state.get_task("stage-progress")["progress"], expected
                    )

            report(0.5)
            report("not a number")
            task = state.get_task("stage-progress")

        self.assertEqual(task["progress"], 45)
        self.assertEqual(task["state"], tm.const.TASK_STATE_PROCESSING)
        self.assertEqual(task["video_subject"], "咖啡")

    def test_stage_progress_reporter_survives_state_backend_failure(self):
        """进度只是展示信息，状态后端暂时不可用时不能让下载或合成失败。"""
        with (
            patch.object(
                tm.sm.state, "update_task", side_effect=RuntimeError("redis down")
            ),
            patch.object(tm.logger, "warning") as warning,
        ):
            tm._stage_progress_reporter("stage-progress", 40, 50)(0.5)

        warning.assert_called_once()
        self.assertIn("redis down", str(warning.call_args.args[0]))

    def test_material_download_moves_progress_between_40_and_50(self):
        """
        素材下载是慢速网络下最耗时的阶段，此前进度一直停在 40%，全部下完才
        跳到 50%。下载过程中报告的完成比例必须反映到任务进度上。
        """
        params = VideoParams(video_subject="test", video_source="pexels")
        state = MemoryState()
        state.update_task("download-progress", progress=40)
        observed = []

        def fake_download_videos(**kwargs):
            for fraction in (0.25, 0.5, 1.0):
                kwargs["progress_callback"](fraction)
                observed.append(state.get_task("download-progress")["progress"])
            return ["a.mp4"]

        with (
            patch.object(tm.sm, "state", state),
            patch.object(
                tm.material, "download_videos", side_effect=fake_download_videos
            ),
        ):
            result = tm.get_video_materials(
                "download-progress", params, ["scene"], 10
            )

        self.assertEqual(result, ["a.mp4"])
        self.assertEqual(observed, [42, 45, 50])

    def test_clip_processing_moves_progress_through_the_combine_half(self):
        """
        片段处理期间进度此前固定在 50%。合成占每条视频进度份额的前一半：
        单条视频时为 50%~75%，两条视频时第二条从 75% 开始。
        """
        for video_count, expected in (
            (1, [[62, 75]]),
            (2, [[56, 62], [81, 87]]),
        ):
            with self.subTest(video_count=video_count):
                params = VideoParams(video_subject="test", video_count=video_count)
                state = MemoryState()
                state.update_task("combine-progress", progress=50)
                observed = []

                def fake_combine_videos(**kwargs):
                    seen = []
                    for fraction in (0.5, 1.0):
                        kwargs["progress_callback"](fraction)
                        seen.append(
                            state.get_task("combine-progress")["progress"]
                        )
                    observed.append(seen)

                with (
                    patch.object(tm.sm, "state", state),
                    patch.object(
                        tm.video, "combine_videos", side_effect=fake_combine_videos
                    ),
                    patch.object(tm.video, "generate_video"),
                    patch.object(tm.task_artifacts, "patch_script_data"),
                ):
                    tm.generate_final_videos(
                        task_id="combine-progress",
                        params=params,
                        downloaded_videos=["material.mp4"],
                        audio_file="audio.mp3",
                        subtitle_path="",
                        audio_duration=5,
                    )

                self.assertEqual(observed, expected)
                self.assertEqual(
                    state.get_task("combine-progress")["progress"], 100
                )

    def test_generate_final_videos_uses_generated_sonilo_music(self):
        """Sonilo 必须针对每条拼接后的视频生成配乐，并传给最终混音。"""
        params = VideoParams(
            video_subject="test",
            video_count=1,
            bgm_type="sonilo",
            sonilo_bgm_prompt="warm acoustic",
        )

        with (
            patch.object(tm.video, "combine_videos"),
            patch.object(
                tm.sonilo,
                "generate_bgm",
                side_effect=lambda **kwargs: kwargs["output_path"],
            ) as generate_bgm,
            patch.object(tm.video, "generate_video") as generate_video,
            patch.object(tm.sm.state, "update_task"),
        ):
            _, _, warnings = tm.generate_final_videos(
                task_id="sonilo-task",
                params=params,
                downloaded_videos=["material.mp4"],
                audio_file="audio.mp3",
                subtitle_path="",
                audio_duration=5,
            )

        self.assertEqual(warnings, [])
        self.assertEqual(generate_bgm.call_args.kwargs["video_duration"], 5)
        self.assertEqual(generate_bgm.call_args.kwargs["prompt"], "warm acoustic")
        self.assertTrue(
            generate_video.call_args.kwargs["bgm_file_override"].endswith(
                "sonilo-bgm-1.m4a"
            )
        )

    def test_generate_final_videos_uses_generated_elevenlabs_music(self):
        """ElevenLabs 应复用视频配乐编排，并使用通用风格提示词。"""
        params = VideoParams(
            video_subject="test",
            video_count=1,
            bgm_type="elevenlabs",
            video_music_prompt="gentle documentary",
        )

        with (
            patch.object(tm.video, "combine_videos"),
            patch.object(
                tm.elevenlabs_music,
                "generate_bgm",
                side_effect=lambda **kwargs: kwargs["output_path"],
            ) as generate_bgm,
            patch.object(tm.video, "generate_video") as generate_video,
            patch.object(tm.sm.state, "update_task"),
        ):
            _, _, warnings = tm.generate_final_videos(
                task_id="elevenlabs-task",
                params=params,
                downloaded_videos=["material.mp4"],
                audio_file="audio.mp3",
                subtitle_path="",
                audio_duration=5,
            )

        self.assertEqual(warnings, [])
        self.assertEqual(generate_bgm.call_args.kwargs["video_duration"], 5)
        self.assertEqual(generate_bgm.call_args.kwargs["prompt"], "gentle documentary")
        self.assertTrue(
            generate_video.call_args.kwargs["bgm_file_override"].endswith(
                "elevenlabs-bgm-1.mp3"
            )
        )

    def test_generate_final_videos_falls_back_on_elevenlabs_failure(self):
        """ElevenLabs 暂时失败时必须保留无配乐视频和结构化警告。"""
        params = VideoParams(video_subject="test", bgm_type="elevenlabs")

        with (
            patch.object(tm.video, "combine_videos"),
            patch.object(
                tm.elevenlabs_music,
                "generate_bgm",
                side_effect=tm.elevenlabs_music.ElevenLabsMusicError(
                    "temporary outage"
                ),
            ),
            patch.object(tm.video, "generate_video") as generate_video,
            patch.object(tm.sm.state, "update_task"),
        ):
            final_paths, _, warnings = tm.generate_final_videos(
                task_id="elevenlabs-fallback",
                params=params,
                downloaded_videos=["material.mp4"],
                audio_file="audio.mp3",
                subtitle_path="",
                audio_duration=5,
            )

        self.assertEqual(len(final_paths), 1)
        self.assertEqual(
            warnings,
            [{"code": "elevenlabs_bgm_failed", "video_index": 1}],
        )
        self.assertEqual(generate_video.call_args.kwargs["bgm_file_override"], "")

    def test_generate_final_videos_falls_back_without_bgm_on_sonilo_failure(self):
        """第三方配乐失败时应完成视频并返回可见警告，而不是丢弃所有产物。"""
        params = VideoParams(video_subject="test", bgm_type="sonilo")

        with (
            patch.object(tm.video, "combine_videos"),
            patch.object(
                tm.sonilo,
                "generate_bgm",
                side_effect=tm.sonilo.SoniloError("temporary outage"),
            ),
            patch.object(tm.video, "generate_video") as generate_video,
            patch.object(tm.sm.state, "update_task"),
        ):
            final_paths, _, warnings = tm.generate_final_videos(
                task_id="sonilo-fallback",
                params=params,
                downloaded_videos=["material.mp4"],
                audio_file="audio.mp3",
                subtitle_path="",
                audio_duration=5,
            )

        self.assertEqual(len(final_paths), 1)
        self.assertEqual(warnings, [{"code": "sonilo_bgm_failed", "video_index": 1}])
        self.assertEqual(generate_video.call_args.kwargs["bgm_file_override"], "")

    def test_generate_final_videos_skips_sonilo_when_volume_is_zero(self):
        """0 音量必须完全跳过 Sonilo 生成，并显式禁用残留背景音乐。"""
        params = VideoParams(
            video_subject="test",
            bgm_type="sonilo",
            bgm_volume=0.0,
            bgm_file="stale-custom-bgm.mp3",
        )

        with (
            patch.object(tm.video, "combine_videos"),
            patch.object(tm.sonilo, "generate_bgm") as generate_bgm,
            patch.object(tm.video, "generate_video", return_value=True) as generate,
            patch.object(tm.sm.state, "update_task"),
        ):
            final_paths, _, warnings = tm.generate_final_videos(
                task_id="sonilo-zero-volume",
                params=params,
                downloaded_videos=["material.mp4"],
                audio_file="audio.mp3",
                subtitle_path="",
                audio_duration=5,
            )

        self.assertEqual(len(final_paths), 1)
        self.assertEqual(warnings, [])
        generate_bgm.assert_not_called()
        self.assertEqual(generate.call_args.kwargs["bgm_file_override"], "")

    def test_generate_final_videos_warns_when_sonilo_mix_fails(self):
        """Sonilo 生成成功但最终混音失败时，任务必须保留视频并返回警告。"""
        params = VideoParams(video_subject="test", bgm_type="sonilo")

        with (
            patch.object(tm.video, "combine_videos"),
            patch.object(
                tm.sonilo,
                "generate_bgm",
                side_effect=lambda **kwargs: kwargs["output_path"],
            ),
            patch.object(tm.video, "generate_video", return_value=False) as generate,
            patch.object(tm.sm.state, "update_task"),
        ):
            final_paths, _, warnings = tm.generate_final_videos(
                task_id="sonilo-mix-fallback",
                params=params,
                downloaded_videos=["material.mp4"],
                audio_file="audio.mp3",
                subtitle_path="",
                audio_duration=5,
            )

        self.assertEqual(len(final_paths), 1)
        self.assertEqual(warnings, [{"code": "sonilo_bgm_failed", "video_index": 1}])
        self.assertTrue(generate.call_args.kwargs["bgm_file_override"].endswith(".m4a"))

    def test_run_pipeline_fails_fast_when_ffmpeg_is_not_ready(self):
        """完整视频流水线必须在 LLM/TTS/素材服务之前先确认 FFmpeg 可用。"""
        params = VideoParams(video_subject="test")
        state = MemoryState()
        with (
            patch.object(tm.utils, "check_ffmpeg_ready", return_value=False),
            patch.object(tm, "generate_script") as generate_script,
            patch.object(tm, "generate_audio") as generate_audio,
            patch.object(tm, "get_video_materials") as get_materials,
            patch.object(tm.sm, "state", state),
        ):
            result = tm.start("ffmpeg-missing", params)

        generate_script.assert_not_called()
        generate_audio.assert_not_called()
        get_materials.assert_not_called()
        self.assertEqual(result["state"], tm.const.TASK_STATE_FAILED)
        self.assertEqual(result["failed_stage"], "preflight")
        self.assertIn("ffmpeg", result["error"])

    def test_run_pipeline_skips_ffmpeg_check_for_script_stage(self):
        """脚本阶段不涉及音频/视频合成，不应因为缺少 FFmpeg 而被拒绝。"""
        params = VideoParams(video_subject="test")
        state = MemoryState()
        with (
            patch.object(tm.utils, "check_ffmpeg_ready", return_value=False) as check,
            patch.object(tm, "generate_script", return_value="脚本") as generate_script,
            patch.object(tm.sm, "state", state),
        ):
            result = tm.start("ffmpeg-missing-script-stage", params, stop_at="script")

        check.assert_not_called()
        generate_script.assert_called_once()
        self.assertEqual(result, {"script": "脚本"})

    def test_custom_script_keeps_literal_error_text(self):
        """A user's narration about errors is not an LLM provider failure."""
        scripts = (
            "The server logged Error: 404 before the page loaded.",
            "Error: 404 is the status shown when a page is missing.",
        )
        for index, script in enumerate(scripts):
            with self.subTest(script=script):
                task_id = f"literal-error-script-{index}"
                state = MemoryState()
                params = VideoParams(video_subject="debugging", video_script=script)
                with patch.object(tm.sm, "state", state):
                    result = tm.start(task_id, params, stop_at="script")

                self.assertEqual(result, {"script": script})
                self.assertEqual(
                    state.get_task(task_id)["state"], tm.const.TASK_STATE_COMPLETE
                )

    def test_generated_script_still_rejects_provider_error_prefix(self):
        """The provider's error sentinel must still stop generated scripts."""
        state = MemoryState()
        params = VideoParams(video_subject="debugging")
        with (
            patch.object(tm, "generate_script", return_value="Error: invalid API key"),
            patch.object(tm.sm, "state", state),
        ):
            result = tm.start("generated-script-error", params, stop_at="script")

        self.assertEqual(result["state"], tm.const.TASK_STATE_FAILED)
        self.assertEqual(result["failed_stage"], "script")
        self.assertEqual(result["error"], "invalid API key")

    def test_run_pipeline_skips_ffmpeg_check_for_terms_stage(self):
        """搜索词阶段同样不需要 FFmpeg，不应触发探测。"""
        params = VideoParams(video_subject="test")
        state = MemoryState()
        with (
            patch.object(tm.utils, "check_ffmpeg_ready", return_value=False) as check,
            patch.object(tm, "generate_script", return_value="脚本"),
            patch.object(tm, "generate_terms", return_value=["term"]),
            patch.object(tm, "save_script_data"),
            patch.object(tm.sm, "state", state),
        ):
            result = tm.start("ffmpeg-missing-terms-stage", params, stop_at="terms")

        check.assert_not_called()
        self.assertEqual(result, {"script": "脚本", "terms": ["term"]})

    def test_run_pipeline_proceeds_past_ffmpeg_preflight_when_ready(self):
        """FFmpeg 可用时探测不应阻塞后续脚本生成。"""
        params = VideoParams(video_subject="test")
        state = MemoryState()
        with (
            patch.object(tm.utils, "check_ffmpeg_ready", return_value=True) as check,
            patch.object(tm, "generate_script", return_value="脚本") as generate_script,
            patch.object(tm.sm, "state", state),
        ):
            result = tm.start("ffmpeg-ready", params, stop_at="script")

        # 即使 script 阶段不强制要求 FFmpeg，这里也验证探测函数被跳过调用，
        # 与"仅在 script/terms 之外阶段才检查"的约定保持一致。
        check.assert_not_called()
        generate_script.assert_called_once()
        self.assertEqual(result, {"script": "脚本"})

    def test_start_rejects_missing_sonilo_key_before_costly_pipeline_steps(self):
        """完整任务缺少 Sonilo Key 时不能先调用 LLM、TTS 或素材服务。"""
        params = VideoParams(video_subject="test", bgm_type="sonilo")
        state = MemoryState()
        with (
            patch.object(tm.sonilo, "is_enabled", return_value=False),
            patch.object(tm, "generate_script") as generate_script,
            patch.object(tm, "generate_audio") as generate_audio,
            patch.object(tm, "get_video_materials") as get_materials,
            patch.object(tm.sm, "state", state),
        ):
            result = tm.start("missing-sonilo-key", params)

        generate_script.assert_not_called()
        generate_audio.assert_not_called()
        get_materials.assert_not_called()
        failed_task = state.get_task("missing-sonilo-key")
        self.assertEqual(result, failed_task)
        self.assertEqual(failed_task["state"], tm.const.TASK_STATE_FAILED)
        self.assertEqual(failed_task["failed_stage"], "preflight")
        self.assertIn("API key", failed_task["error"])

    def test_start_does_not_require_sonilo_key_when_volume_is_zero(self):
        """0 音量不会使用 Sonilo，因此缺少 Key 时仍应进入正常任务流水线。"""
        params = VideoParams(
            video_subject="test",
            bgm_type="sonilo",
            bgm_volume=0.0,
        )
        state = MemoryState()
        with (
            patch.object(tm.sonilo, "is_enabled", return_value=False),
            patch.object(tm, "generate_script", return_value="") as generate_script,
            patch.object(tm.sm, "state", state),
        ):
            result = tm.start("zero-volume-without-key", params)

        generate_script.assert_called_once_with("zero-volume-without-key", params)
        self.assertEqual(result["failed_stage"], "script")

    def test_loomloom_material_failure_keeps_remote_run_id(self):
        """远端运行已创建后失败，任务状态必须保留 LoomLoom run ID。"""
        params = VideoParams(video_subject="AI 办公", video_source="loomloom")
        settings = tm.loomloom.LoomLoomSettings(
            base_url="https://example.test/loom/v1",
            api_token="test-token",
            market_listing_id=tm.loomloom.DEFAULT_SCRIPT_MARKET_LISTING_ID,
        )
        batch = tm.loomloom.LoomLoomVideoBatch(
            input_rows=(
                {
                    "scenePrompt": "office worker",
                    "aspectRatio": "9:16",
                    "sceneIndex": "1",
                },
            ),
        )
        request = tm.loomloom.LoomLoomConfirmedVideoRequest(
            settings=settings,
            batch=batch,
            listing_version_id="version-1",
            client_request_id="mpt-video-1",
        )
        backend = MagicMock()
        backend.execute.return_value = tm.loomloom.LoomLoomExecution(
            run_id="run-1",
            transaction_id="transaction-1",
            transaction_status="running",
            listing_version_id="version-1",
        )
        backend.wait_for_run.side_effect = tm.loomloom.LoomLoomRunError(
            "remote run timeout"
        )
        state = MemoryState()
        state.update_task(
            "loomloom-material-timeout",
            state=tm.const.TASK_STATE_PROCESSING,
            progress=40,
        )

        with (
            patch.object(tm.sm, "state", state),
            patch.object(
                tm.loomloom,
                "LoomLoomVideoBackend",
                return_value=backend,
            ),
        ):
            result = tm.get_video_materials(
                "loomloom-material-timeout",
                params,
                ["office worker"],
                10,
                loomloom_video_request=request,
            )

        self.assertIsNone(result)
        failed_task = state.get_task("loomloom-material-timeout")
        self.assertEqual(failed_task["state"], tm.const.TASK_STATE_FAILED)
        self.assertEqual(failed_task["failed_stage"], "materials")
        self.assertEqual(failed_task["loomloom_run_id"], "run-1")
        self.assertEqual(failed_task["loomloom_listing_version_id"], "version-1")

    def test_wavespeed_paid_material_failure_keeps_prediction_id(self):
        """未确认或已付款但下载失败的任务都应在状态中保留恢复用 ID。"""
        params = VideoParams(video_subject="test", video_source="wavespeed")
        for error_type in (
            tm.material.WaveSpeedUnconfirmedTaskError,
            tm.material.WaveSpeedDownloadError,
        ):
            with self.subTest(error_type=error_type):
                state = MemoryState()
                state.update_task("wavespeed-paid-failure", progress=40)
                with (
                    patch.object(tm.sm, "state", state),
                    patch.object(
                        tm.material,
                        "download_videos",
                        side_effect=error_type(
                            "paid run unavailable", prediction_id="pred-123"
                        ),
                    ),
                ):
                    result = tm.get_video_materials(
                        "wavespeed-paid-failure", params, ["scene"], 10
                    )

                self.assertIsNone(result)
                failed_task = state.get_task("wavespeed-paid-failure")
                self.assertEqual(failed_task["state"], tm.const.TASK_STATE_FAILED)
                self.assertEqual(failed_task["failed_stage"], "materials")
                self.assertEqual(failed_task["wavespeed_prediction_id"], "pred-123")

    def test_paid_openai_image_failure_stops_at_material_stage(self):
        """Ambiguous and unusable paid image results must stay visible as failures."""
        params = VideoParams(video_subject="test", video_source="openai_image")
        for error_type in (
            tm.material.OpenAIImageUnconfirmedError,
            tm.material.OpenAIImagePaidResultError,
        ):
            with self.subTest(error_type=error_type):
                state = MemoryState()
                state.update_task("openai-image-paid-failure", progress=40)
                with (
                    patch.object(tm.sm, "state", state),
                    patch.object(
                        tm.material,
                        "download_videos",
                        side_effect=error_type("paid image unavailable"),
                    ),
                ):
                    result = tm.get_video_materials(
                        "openai-image-paid-failure", params, ["scene"], 10
                    )

                self.assertIsNone(result)
                failed_task = state.get_task("openai-image-paid-failure")
                self.assertEqual(failed_task["state"], tm.const.TASK_STATE_FAILED)
                self.assertEqual(failed_task["failed_stage"], "materials")
                self.assertIn("paid image unavailable", failed_task["error"])

    def test_loomloom_state_failure_does_not_abandon_paid_remote_run(self):
        """状态后端不可用时仍需等待并下载已经开始计费的远端任务。"""
        params = VideoParams(video_subject="AI 办公", video_source="loomloom")
        settings = tm.loomloom.LoomLoomSettings(
            base_url="https://example.test/loom/v1",
            api_token="test-token",
            market_listing_id=tm.loomloom.DEFAULT_VIDEO_MARKET_LISTING_ID,
        )
        request = tm.loomloom.LoomLoomConfirmedVideoRequest(
            settings=settings,
            batch=tm.loomloom.LoomLoomVideoBatch(
                input_rows=(
                    {
                        "scenePrompt": "office worker",
                        "aspectRatio": "9:16",
                        "sceneIndex": "1",
                    },
                )
            ),
            listing_version_id="version-1",
            client_request_id="mpt-video-state-failure",
        )
        backend = MagicMock()
        backend.execute.return_value = tm.loomloom.LoomLoomExecution(
            run_id="paid-run-1",
            transaction_id="transaction-1",
            transaction_status="running",
            listing_version_id="version-1",
        )
        backend.download_video_results.return_value = ("clip.mp4",)
        unavailable_state = MagicMock()
        unavailable_state.patch_task.side_effect = RuntimeError("Redis unavailable")

        with (
            patch.object(tm.sm, "state", unavailable_state),
            patch.object(
                tm.loomloom,
                "LoomLoomVideoBackend",
                return_value=backend,
            ),
            patch.object(tm.time, "sleep") as sleep,
        ):
            result = tm.get_video_materials(
                "loomloom-state-failure",
                params,
                ["office worker"],
                10,
                loomloom_video_request=request,
            )

        self.assertEqual(result, ["clip.mp4"])
        self.assertEqual(
            unavailable_state.patch_task.call_count,
            tm._LOOMLOOM_STATE_WRITE_ATTEMPTS,
        )
        self.assertEqual(
            sleep.call_count,
            tm._LOOMLOOM_STATE_WRITE_ATTEMPTS - 1,
        )
        backend.wait_for_run.assert_called_once_with("paid-run-1")
        backend.download_video_results.assert_called_once()

    def test_mark_task_failed_preserves_a_specific_service_failure(self):
        """服务层已记录具体错误时，编排层不能再用通用错误覆盖它。"""
        state = MemoryState()
        state.update_task(
            "specific-service-failure",
            state=tm.const.TASK_STATE_FAILED,
            progress=40,
            failed_stage="materials",
            error="remote run timed out",
            loomloom_run_id="run-1",
        )

        with patch.object(tm.sm, "state", state):
            result = tm._mark_task_failed(
                "specific-service-failure",
                "materials",
                "failed to prepare video materials",
            )

        self.assertEqual(result["error"], "remote run timed out")
        self.assertEqual(result["loomloom_run_id"], "run-1")

    def test_start_rejects_missing_elevenlabs_key_before_pipeline_steps(self):
        """完整任务缺少 ElevenLabs Key 时必须在任何付费步骤前失败。"""
        params = VideoParams(video_subject="test", bgm_type="elevenlabs")
        state = MemoryState()
        with (
            patch.object(tm.elevenlabs_music, "is_enabled", return_value=False),
            patch.object(tm, "generate_script") as generate_script,
            patch.object(tm, "generate_audio") as generate_audio,
            patch.object(tm.sm, "state", state),
        ):
            result = tm.start("missing-elevenlabs-key", params)

        generate_script.assert_not_called()
        generate_audio.assert_not_called()
        self.assertEqual(result["state"], tm.const.TASK_STATE_FAILED)
        self.assertEqual(result["failed_stage"], "preflight")
        self.assertIn("ElevenLabs", result["error"])

    def test_start_rejects_free_elevenlabs_plan_before_pipeline_steps(self):
        """已确认的免费套餐不能先消耗 LLM、TTS 或素材服务额度。"""
        params = VideoParams(video_subject="test", bgm_type="elevenlabs")
        state = MemoryState()
        with (
            patch.object(tm.elevenlabs_music, "is_enabled", return_value=True),
            patch.object(
                tm.elevenlabs_music,
                "validate_generation_access",
                side_effect=(
                    tm.elevenlabs_music.ElevenLabsPaidPlanRequiredError(
                        "ElevenLabs Music API requires a paid plan"
                    )
                ),
            ) as validate_access,
            patch.object(tm, "generate_script") as generate_script,
            patch.object(tm, "generate_audio") as generate_audio,
            patch.object(tm.sm, "state", state),
        ):
            result = tm.start("free-elevenlabs-plan", params)

        validate_access.assert_called_once_with()
        generate_script.assert_not_called()
        generate_audio.assert_not_called()
        self.assertEqual(result["failed_stage"], "preflight")
        self.assertIn("paid plan", result["error"])

    def test_start_rejects_oversized_elevenlabs_prompt_before_account_check(self):
        """API/CLI 绕过 WebUI 时，超长提示词也必须在昂贵步骤前被拒绝。"""
        params = VideoParams(
            video_subject="test",
            bgm_type="elevenlabs",
            video_music_prompt="x" * 1001,
        )
        state = MemoryState()
        with (
            patch.object(tm.elevenlabs_music, "is_enabled", return_value=True),
            patch.object(
                tm.elevenlabs_music, "validate_generation_access"
            ) as validate_access,
            patch.object(tm, "generate_script") as generate_script,
            patch.object(tm.sm, "state", state),
        ):
            result = tm.start("oversized-elevenlabs-prompt", params)

        validate_access.assert_not_called()
        generate_script.assert_not_called()
        self.assertEqual(result["failed_stage"], "preflight")
        self.assertIn("1000", result["error"])

    def test_generate_terms_uses_script_order_mode_when_enabled(self):
        """
        默认模式不受影响；只有用户显式开启素材按文案顺序匹配时，任务层才
        要求 LLM 生成有序关键词，并适当增加关键词数量以覆盖更多脚本片段。
        """
        params = VideoParams(
            video_subject="城市通勤",
            video_script="",
            match_materials_to_script=True,
        )

        with patch.object(
            tm.llm, "generate_terms", return_value=["city", "train"]
        ) as generate:
            result = tm.generate_terms("task-id", params, "先城市，再地铁")

        self.assertEqual(result, ["city", "train"])
        generate.assert_called_once_with(
            video_subject="城市通勤",
            video_script="先城市，再地铁",
            amount=8,
            match_script_order=True,
        )

    def test_start_stops_before_materials_when_term_provider_fails(self):
        """
        关键词 Provider 失败后，任务必须立即结束，不能继续生成音频或下载素材。

        这里从任务入口覆盖完整的错误传播路径，避免未来只修服务层返回类型，
        却又在任务编排层把空列表转换成其它真值后继续执行外部请求。
        """
        params = VideoParams(
            video_subject="startup story",
            video_script="A short startup story.",
        )
        state = MemoryState()

        with (
            patch.object(
                tm.llm,
                "_generate_response",
                return_value="Error: invalid API key",
            ),
            patch.object(tm, "generate_audio") as generate_audio,
            patch.object(tm, "get_video_materials") as get_video_materials,
            patch.object(tm.sm, "state", state),
        ):
            result = tm.start("term-provider-error", params)

        generate_audio.assert_not_called()
        get_video_materials.assert_not_called()
        failed_task = state.get_task("term-provider-error")
        self.assertEqual(result, failed_task)
        self.assertEqual(failed_task["state"], tm.const.TASK_STATE_FAILED)
        self.assertEqual(failed_task["failed_stage"], "terms")
        self.assertTrue(failed_task["error"])

    def test_generate_audio_uses_custom_file_inside_task_directory(self):
        task_id = "test-custom-audio-safe"
        task_dir = utils.task_dir(task_id)
        self.addCleanup(shutil.rmtree, task_dir, ignore_errors=True)
        custom_audio_file = os.path.join(task_dir, "custom-audio.mp3")
        with open(custom_audio_file, "wb") as audio:
            audio.write(b"fake audio")

        params = VideoParams(
            video_subject="custom audio",
            video_script="",
            custom_audio_file=custom_audio_file,
            voice_name="test-voice",
        )

        with (
            patch.object(tm.voice, "tts") as tts,
            patch.object(tm.voice, "get_audio_duration", return_value=7),
        ):
            audio_file, audio_duration, sub_maker = tm.generate_audio(
                task_id, params, "script"
            )

        self.assertEqual(audio_file, os.path.realpath(custom_audio_file))
        self.assertEqual(audio_duration, 7)
        self.assertIsNone(sub_maker)
        tts.assert_not_called()

    def test_generate_audio_rejects_server_side_custom_file_by_default(self):
        task_id = "test-custom-audio-untrusted-server-side"
        task_dir = utils.task_dir(task_id)
        self.addCleanup(shutil.rmtree, task_dir, ignore_errors=True)
        state = MemoryState()

        with tempfile.NamedTemporaryFile(suffix=".mp3") as server_audio:
            server_audio.write(b"fake audio")
            server_audio.flush()
            params = VideoParams(
                video_subject="custom audio",
                video_script="",
                custom_audio_file=server_audio.name,
                voice_name="test-voice",
            )

            with (
                patch.object(tm.voice, "tts") as tts,
                patch.object(tm.voice, "get_audio_duration") as get_duration,
                patch.object(tm.sm, "state", state),
            ):
                audio_file, audio_duration, result_sub_maker = tm.generate_audio(
                    task_id, params, "script"
                )

        self.assertIsNone(audio_file)
        self.assertIsNone(audio_duration)
        self.assertIsNone(result_sub_maker)
        tts.assert_not_called()
        get_duration.assert_not_called()
        failed_task = state.get_task(task_id)
        self.assertEqual(failed_task["failed_stage"], "audio")
        self.assertIn("current task directory", failed_task["error"])

    def test_external_custom_audio_error_does_not_reveal_file_existence(self):
        task_id = "test-custom-audio-existence-oracle"
        task_dir = utils.task_dir(task_id)
        self.addCleanup(shutil.rmtree, task_dir, ignore_errors=True)

        with tempfile.NamedTemporaryFile(suffix=".mp3") as server_audio:
            external_paths = [server_audio.name, f"{server_audio.name}.missing"]
            errors = []
            for external_path in external_paths:
                with self.assertRaises(ValueError) as raised:
                    tm.resolve_custom_audio_file(task_id, external_path)
                errors.append(str(raised.exception))

        self.assertEqual(errors[0], errors[1])
        self.assertIn("current task directory", errors[0])

    def test_generate_audio_accepts_server_side_custom_file_for_trusted_cli(self):
        task_id = "test-custom-audio-server-side"
        task_dir = utils.task_dir(task_id)
        self.addCleanup(shutil.rmtree, task_dir, ignore_errors=True)

        with tempfile.NamedTemporaryFile(suffix=".mp3") as server_audio:
            server_audio.write(b"fake audio")
            server_audio.flush()
            params = VideoParams(
                video_subject="custom audio",
                video_script="",
                custom_audio_file=server_audio.name,
                voice_name="test-voice",
            )

            with (
                patch.object(tm.voice, "tts") as tts,
                patch.object(tm.voice, "get_audio_duration", return_value=6),
            ):
                audio_file, audio_duration, result_sub_maker = tm.generate_audio(
                    task_id,
                    params,
                    "script",
                    allow_server_file_input=True,
                )

        self.assertEqual(audio_file, os.path.realpath(server_audio.name))
        self.assertEqual(audio_duration, 6)
        self.assertIsNone(result_sub_maker)
        tts.assert_not_called()

    def test_generate_audio_rejects_missing_custom_file_without_tts(self):
        task_id = "test-custom-audio-missing"
        task_dir = utils.task_dir(task_id)
        self.addCleanup(shutil.rmtree, task_dir, ignore_errors=True)
        missing_audio_file = os.path.join(task_dir, "missing.mp3")
        params = VideoParams(
            video_subject="custom audio",
            video_script="",
            custom_audio_file=missing_audio_file,
            voice_name="test-voice",
        )
        state = MemoryState()

        with (
            patch.object(tm.voice, "tts") as tts,
            patch.object(tm.sm, "state", state),
        ):
            audio_file, audio_duration, result_sub_maker = tm.generate_audio(
                task_id, params, "script"
            )

        self.assertIsNone(audio_file)
        self.assertIsNone(audio_duration)
        self.assertIsNone(result_sub_maker)
        tts.assert_not_called()
        failed_task = state.get_task(task_id)
        self.assertEqual(failed_task["failed_stage"], "audio")
        self.assertIn("does not exist", failed_task["error"])

    def test_generate_audio_prefers_file_duration_over_sub_maker(self):
        # Every fixture deliberately makes the file duration and the SubMaker
        # duration ceil to DIFFERENT integers. If someone "simplifies" them to
        # values that share a ceil, this test can no longer tell which source
        # the implementation used - it stops discriminating, silently.
        cases = (
            # The maintainer's own reproduction numbers from the PR discussion.
            (8.4, 7.8375, 9),
            # An exact-integer file duration: proves math.ceil() is really
            # used and rules out int()+1 style code that adds a spurious
            # second. The SubMaker value ceils to 7, so 8 can only come
            # from the file.
            (8.0, 6.2, 8),
            # File duration shorter than the SubMaker value: the only case
            # where this change makes audio_duration smaller than before (the
            # old code returned 8). The contract is "the file wins", not
            # "the larger value wins".
            (5.0, 7.8375, 5),
        )

        for file_duration, sub_maker_duration, expected in cases:
            with self.subTest(file_duration=file_duration):
                task_id = f"test-tts-audio-priority-{uuid4().hex}"
                task_dir = utils.task_dir(task_id)
                self.addCleanup(shutil.rmtree, task_dir, ignore_errors=True)
                audio_path = os.path.join(task_dir, "audio.mp3")
                params = VideoParams(
                    video_subject="tts audio",
                    video_script="",
                    voice_name="test-voice",
                )
                sub_maker = MagicMock()

                def fake_duration(target, _file=file_duration, _sub=sub_maker_duration):
                    # Dispatch on argument type, never on call order: a
                    # sequence side_effect would still pass against an
                    # implementation that measured the SubMaker first, which
                    # is exactly the regression this test exists to catch.
                    return _file if isinstance(target, str) else _sub

                with (
                    patch.object(tm.voice, "tts", return_value=sub_maker) as tts,
                    patch.object(
                        tm.voice, "get_audio_duration", side_effect=fake_duration
                    ) as get_duration,
                ):
                    audio_file, audio_duration, result_sub_maker = tm.generate_audio(
                        task_id, params, "script"
                    )

                self.assertEqual(audio_file, audio_path)
                self.assertEqual(audio_duration, expected)
                # Asserting the value alone would still pass an
                # implementation returning 9.0; the type assertion pins the
                # other side of the rounding contract, so a refactor cannot
                # drop math.ceil() and pass the float straight through.
                self.assertIsInstance(audio_duration, int)
                self.assertIs(result_sub_maker, sub_maker)
                tts.assert_called_once()
                # When file measurement succeeds the SubMaker must not be
                # measured at all: exactly one call, and that call's argument
                # is the audio file path. Both assertions together are what
                # prove the priority order.
                self.assertEqual(len(get_duration.call_args_list), 1)
                self.assertEqual(get_duration.call_args_list[0].args[0], audio_path)

    def test_generate_audio_falls_back_to_sub_maker_when_file_duration_is_zero(self):
        task_id = "test-tts-audio-fallback"
        task_dir = utils.task_dir(task_id)
        self.addCleanup(shutil.rmtree, task_dir, ignore_errors=True)
        audio_path = os.path.join(task_dir, "audio.mp3")
        params = VideoParams(
            video_subject="tts audio",
            video_script="",
            voice_name="test-voice",
        )
        sub_maker = MagicMock()

        def fake_duration(target):
            # voice.get_audio_duration() returns 0.0 when file measurement
            # fails (missing file or decode error); only then may the
            # SubMaker word-boundary duration be used.
            return 0.0 if isinstance(target, str) else 7.8375

        with (
            patch.object(tm.voice, "tts", return_value=sub_maker),
            patch.object(
                tm.voice, "get_audio_duration", side_effect=fake_duration
            ) as get_duration,
        ):
            audio_file, audio_duration, result_sub_maker = tm.generate_audio(
                task_id, params, "script"
            )

        self.assertEqual(audio_file, audio_path)
        self.assertEqual(audio_duration, 8)
        self.assertIsInstance(audio_duration, int)
        self.assertIs(result_sub_maker, sub_maker)
        self.assertEqual(len(get_duration.call_args_list), 2)
        self.assertEqual(get_duration.call_args_list[0].args[0], audio_path)
        self.assertIs(get_duration.call_args_list[1].args[0], sub_maker)

    def test_generate_audio_fails_when_file_and_sub_maker_durations_are_zero(self):
        # This change replaces the source of audio_duration, so the
        # pre-existing zero-duration guard must be proven to still fire
        # rather than be bypassed by the new file-measurement branch.
        task_id = "test-tts-audio-zero-duration"
        task_dir = utils.task_dir(task_id)
        params = VideoParams(
            video_subject="tts audio",
            video_script="",
            voice_name="test-voice",
        )
        sub_maker = MagicMock()

        try:
            with (
                patch.object(tm.voice, "tts", return_value=sub_maker),
                patch.object(tm.voice, "get_audio_duration", return_value=0.0),
                patch.object(tm, "_mark_task_failed") as mark_task_failed,
            ):
                audio_file, audio_duration, result_sub_maker = tm.generate_audio(
                    task_id, params, "script"
                )
        finally:
            shutil.rmtree(task_dir, ignore_errors=True)

        self.assertIsNone(audio_file)
        self.assertIsNone(audio_duration)
        self.assertIsNone(result_sub_maker)
        mark_task_failed.assert_called_once_with(
            task_id, "audio", "generated audio duration is zero"
        )

    def test_generate_subtitle_uses_whisper_for_custom_audio_without_sub_maker(self):
        """
        自定义音频不会经过 TTS，所以没有 sub_maker。
        Whisper 可以直接从音频文件转写，此时不能被 sub_maker 为空的保护逻辑提前跳过。
        """
        task_id = "test-custom-audio-whisper-subtitle"
        task_dir = utils.task_dir(task_id)
        audio_file = os.path.join(task_dir, "custom-audio.mp3")
        Path(audio_file).write_bytes(b"fake audio")
        params = VideoParams(
            video_subject="custom audio",
            video_script="Hello world.",
            subtitle_enabled=True,
            # 测试整句校正路径时必须显式指定模式，不能继承开发机 WebUI 偏好。
            subtitle_display_mode="sentence",
        )

        def fake_whisper_create(audio_file, subtitle_file, word_level=False):
            self.assertFalse(word_level)
            Path(subtitle_file).write_text(
                "1\n00:00:00,000 --> 00:00:01,000\nHello world.\n\n",
                encoding="utf-8",
            )

        try:
            with (
                patch.object(
                    tm.config,
                    "app",
                    dict(tm.config.app, subtitle_provider="whisper"),
                ),
                patch.object(
                    tm.subtitle, "create", side_effect=fake_whisper_create
                ) as create,
                patch.object(tm.subtitle, "correct") as correct,
            ):
                subtitle_path = tm.generate_subtitle(
                    task_id=task_id,
                    params=params,
                    video_script="Hello world.",
                    sub_maker=None,
                    audio_file=audio_file,
                )
        finally:
            shutil.rmtree(task_dir, ignore_errors=True)

        self.assertTrue(subtitle_path.endswith("subtitle.srt"))
        created_path = create.call_args.kwargs["subtitle_file"]
        self.assertNotEqual(created_path, subtitle_path)
        self.assertEqual(Path(created_path).parent, Path(subtitle_path).parent)
        create.assert_called_once_with(
            audio_file=audio_file,
            subtitle_file=created_path,
            word_level=False,
        )
        correct.assert_called_once_with(
            subtitle_file=created_path, video_script="Hello world."
        )

    def test_generate_subtitle_uses_whisper_word_timing_without_correction(self):
        """
        逐词模式必须把 word_level 传给 Whisper，并跳过按整句文案纠正。

        若继续执行 correct()，刚生成的逐词条目会被重新聚合，界面虽然选择
        逐词显示，最终视频却仍会按句显示。
        """
        task_id = "test-custom-audio-whisper-word-subtitle"
        task_dir = utils.task_dir(task_id)
        audio_file = os.path.join(task_dir, "custom-audio.mp3")
        Path(audio_file).write_bytes(b"fake audio")
        params = VideoParams(
            video_subject="custom audio",
            video_script="Hello world.",
            subtitle_enabled=True,
            subtitle_display_mode="word_by_word",
        )

        def fake_whisper_create(audio_file, subtitle_file, word_level=False):
            self.assertTrue(word_level)
            Path(subtitle_file).write_text(
                "1\n00:00:00,000 --> 00:00:00,500\nHello\n\n",
                encoding="utf-8",
            )

        try:
            with (
                patch.object(
                    tm.config,
                    "app",
                    dict(tm.config.app, subtitle_provider="whisper"),
                ),
                patch.object(
                    tm.subtitle, "create", side_effect=fake_whisper_create
                ) as create,
                patch.object(tm.subtitle, "correct") as correct,
            ):
                subtitle_path = tm.generate_subtitle(
                    task_id=task_id,
                    params=params,
                    video_script="Hello world.",
                    sub_maker=None,
                    audio_file=audio_file,
                )
        finally:
            shutil.rmtree(task_dir, ignore_errors=True)

        self.assertTrue(subtitle_path.endswith("subtitle.srt"))
        created_path = create.call_args.kwargs["subtitle_file"]
        self.assertNotEqual(created_path, subtitle_path)
        self.assertEqual(Path(created_path).parent, Path(subtitle_path).parent)
        create.assert_called_once_with(
            audio_file=audio_file,
            subtitle_file=created_path,
            word_level=True,
        )
        correct.assert_not_called()

    def test_generate_subtitle_skips_edge_provider_without_sub_maker(self):
        """
        Edge 字幕依赖 TTS 返回的 sub_maker 时间轴。
        自定义音频缺少该对象时应继续跳过，避免产生不可信的字幕时间轴。
        """
        task_id = "test-custom-audio-edge-no-submaker"
        task_dir = utils.task_dir(task_id)
        audio_file = os.path.join(task_dir, "custom-audio.mp3")
        Path(audio_file).write_bytes(b"fake audio")
        params = VideoParams(
            video_subject="custom audio",
            video_script="Hello world.",
            subtitle_enabled=True,
        )

        try:
            with (
                patch.object(
                    tm.config,
                    "app",
                    dict(tm.config.app, subtitle_provider="edge"),
                ),
                patch.object(tm.voice, "create_subtitle") as create_subtitle,
                patch.object(tm.subtitle, "create") as whisper_create,
            ):
                subtitle_path = tm.generate_subtitle(
                    task_id=task_id,
                    params=params,
                    video_script="Hello world.",
                    sub_maker=None,
                    audio_file=audio_file,
                )
        finally:
            shutil.rmtree(task_dir, ignore_errors=True)

        self.assertEqual(subtitle_path, "")
        create_subtitle.assert_not_called()
        whisper_create.assert_not_called()

    def test_generate_subtitle_does_not_fallback_to_whisper_when_edge_fails(self):
        """
        Edge 没有生成字幕文件时应保留无字幕结果，不能自动下载 Whisper 模型。

        该场景可能由 TTS 时间轴与原始文案无法匹配触发。自动回退会让未选择
        Whisper 的用户意外下载数 GB 模型，因此必须验证 Whisper 完全不会被调用。
        """
        task_id = "test-edge-subtitle-without-output"
        task_dir = utils.task_dir(task_id)
        params = VideoParams(
            video_subject="edge subtitle",
            video_script="Hello world.",
            subtitle_enabled=True,
        )
        sub_maker = object()

        try:
            with (
                patch.object(
                    tm.config,
                    "app",
                    dict(tm.config.app, subtitle_provider="edge"),
                ),
                patch.object(tm.voice, "create_subtitle") as create_subtitle,
                patch.object(tm.subtitle, "create") as whisper_create,
                patch.object(tm.subtitle, "correct") as whisper_correct,
            ):
                subtitle_path = tm.generate_subtitle(
                    task_id=task_id,
                    params=params,
                    video_script="Hello world.",
                    sub_maker=sub_maker,
                    audio_file=os.path.join(task_dir, "audio.mp3"),
                )
        finally:
            shutil.rmtree(task_dir, ignore_errors=True)

        self.assertEqual(subtitle_path, "")
        create_subtitle.assert_called_once()
        whisper_create.assert_not_called()
        whisper_correct.assert_not_called()

    def test_start_returns_each_intermediate_result(self):
        """
        API 的 script、terms、audio、subtitle 和 materials 模式共用同一条任务
        流水线。每个提前停止点都要返回对应产物，同时不能误执行后续阶段。
        """
        expected_results = {
            "script": {"script": "generated script"},
            "terms": {
                "script": "generated script",
                "terms": ["coffee", "morning"],
            },
            "audio": {"audio_file": "audio.mp3", "audio_duration": 5},
            "subtitle": {"subtitle_path": "subtitle.srt"},
            "materials": {"materials": ["clip.mp4"]},
        }

        for stop_at, expected in expected_results.items():
            with self.subTest(stop_at=stop_at):
                params = VideoParams(video_subject="Coffee")
                with (
                    patch.object(
                        tm, "generate_script", return_value="generated script"
                    ),
                    patch.object(
                        tm,
                        "generate_terms",
                        return_value=["coffee", "morning"],
                    ),
                    patch.object(tm, "save_script_data"),
                    patch.object(
                        tm,
                        "generate_audio",
                        return_value=("audio.mp3", 5, object()),
                    ),
                    patch.object(
                        tm,
                        "generate_subtitle",
                        return_value="subtitle.srt",
                    ),
                    patch.object(
                        tm,
                        "get_video_materials",
                        return_value=["clip.mp4"],
                    ),
                    patch.object(tm, "generate_final_videos") as generate_final,
                    patch.object(tm.sm.state, "update_task"),
                ):
                    result = tm.start(
                        f"intermediate-{stop_at}", params, stop_at=stop_at
                    )

                self.assertEqual(result, expected)
                generate_final.assert_not_called()

    def test_start_forwards_trusted_server_file_flag_to_audio_stage(self):
        params = VideoParams(video_subject="CLI custom audio")

        with (
            patch.object(tm.utils, "check_ffmpeg_ready", return_value=True),
            patch.object(tm, "generate_script", return_value="generated script"),
            patch.object(tm, "generate_terms", return_value=["audio"]),
            patch.object(tm, "save_script_data"),
            patch.object(
                tm,
                "generate_audio",
                return_value=("audio.mp3", 5, None),
            ) as generate_audio,
            patch.object(tm.sm.state, "update_task"),
        ):
            result = tm.start(
                "trusted-cli-audio",
                params,
                stop_at="audio",
                allow_server_file_input=True,
            )

        self.assertEqual(result, {"audio_file": "audio.mp3", "audio_duration": 5})
        generate_audio.assert_called_once_with(
            "trusted-cli-audio",
            params,
            "generated script",
            voice_preview=None,
            allow_server_file_input=True,
        )

    def test_start_completes_video_without_cross_posting(self):
        """
        完整任务在自动发布未配置时仍应稳定完成，并把所有中间产物写入最终
        状态。这里还覆盖 API 可能传入字符串拼接模式的兼容转换。
        """
        params = VideoParams(video_subject="Coffee")
        params.video_concat_mode = "sequential"

        with (
            patch.object(tm, "generate_script", return_value="generated script"),
            patch.object(tm, "generate_terms", return_value=["coffee"]),
            patch.object(tm, "save_script_data"),
            patch.object(
                tm,
                "generate_audio",
                return_value=("audio.mp3", 5, object()),
            ),
            patch.object(tm, "generate_subtitle", return_value="subtitle.srt"),
            patch.object(
                tm,
                "get_video_materials",
                return_value=["clip.mp4"],
            ),
            patch.object(
                tm,
                "generate_final_videos",
                return_value=(["final.mp4"], ["combined.mp4"], []),
            ),
            patch.object(
                tm.upload_post.upload_post_service,
                "is_configured",
                return_value=False,
            ),
            patch.object(tm.upload_post, "cross_post_video") as cross_post,
            patch.object(tm.sm.state, "update_task") as update_task,
        ):
            result = tm.start("complete-video", params)

        self.assertEqual(result["videos"], ["final.mp4"])
        self.assertEqual(result["combined_videos"], ["combined.mp4"])
        self.assertEqual(result["cross_post_results"], None)
        self.assertEqual(params.video_concat_mode, tm.VideoConcatMode.sequential)
        cross_post.assert_not_called()
        update_task.assert_called_with(
            "complete-video",
            state=tm.const.TASK_STATE_COMPLETE,
            progress=100,
            **result,
        )

    def test_start_marks_pipeline_failures(self):
        """
        音频、素材和最终视频任一关键产物缺失时都必须进入失败状态，不能把
        不完整任务误报为完成。三个场景复用相同 mock，仅替换故障阶段。
        """
        failure_cases = {
            "audio": (
                (None, None, None),
                ["clip.mp4"],
                (["final.mp4"], ["combined.mp4"], []),
            ),
            "materials": (
                ("audio.mp3", 5, object()),
                None,
                (["final.mp4"], ["combined.mp4"], []),
            ),
            "video": (("audio.mp3", 5, object()), ["clip.mp4"], ([], [], [])),
        }

        for stage, failure_results in failure_cases.items():
            with self.subTest(stage=stage):
                audio_result, materials_result, videos_result = failure_results
                params = VideoParams(video_subject="Coffee")
                state = MemoryState()
                with (
                    patch.object(
                        tm, "generate_script", return_value="generated script"
                    ),
                    patch.object(tm, "generate_terms", return_value=["coffee"]),
                    patch.object(tm, "save_script_data"),
                    patch.object(tm, "generate_audio", return_value=audio_result),
                    patch.object(tm, "generate_subtitle", return_value="subtitle.srt"),
                    patch.object(
                        tm,
                        "get_video_materials",
                        return_value=materials_result,
                    ),
                    patch.object(
                        tm,
                        "generate_final_videos",
                        return_value=videos_result,
                    ),
                    patch.object(tm.sm, "state", state),
                ):
                    result = tm.start(f"failed-{stage}", params)

                failed_task = state.get_task(f"failed-{stage}")
                self.assertEqual(result, failed_task)
                self.assertEqual(failed_task["state"], tm.const.TASK_STATE_FAILED)
                self.assertEqual(failed_task["failed_stage"], stage)
                self.assertTrue(failed_task["error"])

    def test_start_records_unexpected_pipeline_exception(self):
        """未预期异常也必须结束任务，并向 API 暴露原始异常类型和信息。"""
        params = VideoParams(video_subject="Coffee")
        state = MemoryState()

        with (
            patch.object(
                tm,
                "generate_script",
                side_effect=RuntimeError("provider connection reset"),
            ),
            patch.object(tm.sm, "state", state),
        ):
            result = tm.start("unexpected-failure", params)

        failed_task = state.get_task("unexpected-failure")
        self.assertEqual(result, failed_task)
        self.assertEqual(failed_task["state"], tm.const.TASK_STATE_FAILED)
        self.assertEqual(failed_task["failed_stage"], "pipeline")
        self.assertEqual(
            failed_task["error"],
            "RuntimeError: provider connection reset",
        )

    def test_start_generates_youtube_metadata_for_each_cross_post(self):
        """
        自动发布到 YouTube 时只生成一次元数据，但要把同一份字段传给每个
        成片，并在任务结果中保留每次上传成功或失败的独立结果。
        """
        params = VideoParams(
            video_subject="Coffee",
            video_language="en",
        )
        metadata = {
            "title": "Morning Coffee",
            "caption": "A better morning.",
            "hashtags": ["coffee", "shorts"],
        }
        service = tm.upload_post.upload_post_service
        state = MemoryState()

        def run_immediately(function, *args):
            future = Future()
            try:
                function(*args)
            except Exception as exc:
                future.set_exception(exc)
            else:
                future.set_result(None)
            return future

        with (
            patch.object(tm, "generate_script", return_value="generated script"),
            patch.object(tm, "generate_terms", return_value=["coffee"]),
            patch.object(tm, "save_script_data"),
            patch.object(
                tm,
                "generate_audio",
                return_value=("audio.mp3", 5, object()),
            ),
            patch.object(tm, "generate_subtitle", return_value="subtitle.srt"),
            patch.object(
                tm,
                "get_video_materials",
                return_value=["clip.mp4"],
            ),
            patch.object(
                tm,
                "generate_final_videos",
                return_value=(
                    ["final-1.mp4", "final-2.mp4"],
                    ["combined-1.mp4", "combined-2.mp4"],
                    [],
                ),
            ),
            patch.object(service, "is_configured", return_value=True),
            patch.object(type(service), "auto_upload", new_callable=PropertyMock, return_value=True),
            patch.object(type(service), "platforms", new_callable=PropertyMock, return_value=["youtube"]),
            patch.object(type(service), "youtube_privacy_status", new_callable=PropertyMock, return_value="unlisted"),
            patch.object(type(service), "youtube_made_for_kids", new_callable=PropertyMock, return_value=True),
            patch.object(
                tm.llm,
                "generate_social_metadata",
                return_value=metadata,
            ) as generate_metadata,
            patch.object(
                tm.upload_post,
                "cross_post_video",
                side_effect=[
                    {"success": True},
                    {"success": False, "error": "upload failed"},
                ],
            ) as cross_post,
            patch.object(tm.sm, "state", state),
            patch.object(
                tm._cross_post_executor,
                "submit",
                side_effect=run_immediately,
            ),
        ):
            result = tm.start("youtube-cross-post", params)

        generate_metadata.assert_called_once_with(
            video_subject="Coffee",
            video_script="generated script",
            language="en",
            platform="youtube_shorts",
        )
        expected_extra = {
            "youtube_title": "Morning Coffee",
            "youtube_description": "A better morning.",
            "tags": ["coffee", "shorts"],
            "privacyStatus": "unlisted",
            "selfDeclaredMadeForKids": True,
            "containsSyntheticMedia": False,
        }
        self.assertEqual(cross_post.call_count, 2)
        for call in cross_post.call_args_list:
            self.assertEqual(call.kwargs["youtube_extra"], expected_extra)
            self.assertEqual(call.kwargs["platforms"], ["youtube"])

        # start() 返回的是视频完成时的稳定快照；后台发布结果通过任务查询获取。
        self.assertEqual(result["cross_post_state"], tm.const.CROSS_POST_STATE_PENDING)
        self.assertIsNone(result["cross_post_results"])
        published_task = state.get_task("youtube-cross-post")
        self.assertEqual(published_task["state"], tm.const.TASK_STATE_COMPLETE)
        self.assertEqual(
            published_task["cross_post_state"], tm.const.CROSS_POST_STATE_FAILED
        )
        self.assertEqual(
            published_task["cross_post_results"],
            [
                {"success": True},
                {"success": False, "error": "upload failed"},
            ],
        )
        self.assertEqual(published_task["cross_post_error"], "upload failed")

    def test_start_returns_before_cross_post_worker_runs(self):
        """视频任务完成时只提交发布工作，不能在生成线程中同步上传。"""
        params = VideoParams(video_subject="Coffee")
        service = tm.upload_post.upload_post_service
        state = MemoryState()
        submitted = []

        def capture_submission(function, *args):
            submitted.append((function, args))
            return MagicMock(spec=Future)

        with (
            patch.object(tm, "generate_script", return_value="generated script"),
            patch.object(tm, "generate_terms", return_value=["coffee"]),
            patch.object(tm, "save_script_data"),
            patch.object(
                tm,
                "generate_audio",
                return_value=("audio.mp3", 5, object()),
            ),
            patch.object(tm, "generate_subtitle", return_value="subtitle.srt"),
            patch.object(tm, "get_video_materials", return_value=["clip.mp4"]),
            patch.object(
                tm,
                "generate_final_videos",
                return_value=(["final.mp4"], ["combined.mp4"], []),
            ),
            patch.object(service, "is_configured", return_value=True),
            patch.object(type(service), "auto_upload", new_callable=PropertyMock, return_value=True),
            patch.object(type(service), "platforms", new_callable=PropertyMock, return_value=["tiktok"]),
            patch.object(type(service), "youtube_privacy_status", new_callable=PropertyMock, return_value="private"),
            patch.object(tm.upload_post, "cross_post_video") as cross_post,
            patch.object(tm.sm, "state", state),
            patch.object(
                tm._cross_post_executor,
                "submit",
                side_effect=capture_submission,
            ) as submit,
        ):
            result = tm.start("deferred-cross-post", params)

        submit.assert_called_once()
        cross_post.assert_not_called()
        self.assertEqual(result["videos"], ["final.mp4"])
        self.assertEqual(result["cross_post_state"], tm.const.CROSS_POST_STATE_PENDING)
        completed_task = state.get_task("deferred-cross-post")
        self.assertEqual(completed_task["state"], tm.const.TASK_STATE_COMPLETE)
        self.assertEqual(completed_task["progress"], 100)

        worker, worker_args = submitted[0]
        with (
            patch.object(tm.sm, "state", state),
            patch.object(
                tm.upload_post,
                "cross_post_video",
                return_value={"success": True, "request_id": "upload-1"},
            ),
        ):
            worker(*worker_args)

        published_task = state.get_task("deferred-cross-post")
        self.assertEqual(published_task["videos"], ["final.mp4"])
        self.assertEqual(
            published_task["cross_post_state"], tm.const.CROSS_POST_STATE_COMPLETE
        )

    def test_cross_post_worker_failure_does_not_change_video_completion(self):
        """发布线程异常只能更新发布状态，不能破坏已完成的视频结果。"""
        state = MemoryState()
        state.update_task(
            "cross-post-worker-failure",
            state=tm.const.TASK_STATE_COMPLETE,
            progress=100,
            videos=["final.mp4"],
            cross_post_state=tm.const.CROSS_POST_STATE_PENDING,
        )

        with (
            patch.object(tm.sm, "state", state),
            patch.object(
                tm.llm,
                "generate_social_metadata",
                side_effect=RuntimeError("metadata provider unavailable"),
            ),
            patch.object(tm.upload_post, "cross_post_video") as cross_post,
        ):
            tm._run_cross_post(
                "cross-post-worker-failure",
                ("final.mp4",),
                "Coffee",
                "A short coffee story.",
                "en",
                ("youtube",),
                "private",
            )

        cross_post.assert_not_called()
        task = state.get_task("cross-post-worker-failure")
        self.assertEqual(task["state"], tm.const.TASK_STATE_COMPLETE)
        self.assertEqual(task["videos"], ["final.mp4"])
        self.assertEqual(task["cross_post_state"], tm.const.CROSS_POST_STATE_FAILED)
        self.assertIn("metadata provider unavailable", task["cross_post_error"])

    def test_solo_stack_attribution_block_includes_required_license_credit(self):
        with tempfile.TemporaryDirectory() as task_directory:
            (Path(task_directory) / "script.json").write_text(
                json.dumps({
                    "material_sources": [
                        {
                            "provider": "wikimedia_commons",
                            "local_file": "ccby.mp4",
                            "rights_eligible_for_auto_use": True,
                            "attribution_required": True,
                            "attribution_text": "Jane Doe",
                            "license_name": "CC BY 4.0",
                            "source_page": "https://commons.wikimedia.org/wiki/File:Demo.mp4",
                            "license_url": "https://creativecommons.org/licenses/by/4.0/",
                        }
                    ]
                }),
                encoding="utf-8",
            )
            combined_video = Path(task_directory) / "combined-1.mp4"
            Path(f"{combined_video}.timeline.json").write_text(
                json.dumps({"segments": [{"source_file": str(Path(task_directory) / "ccby.mp4") }]}),
                encoding="utf-8",
            )
            state = MemoryState()
            state.update_task("attribution-task", combined_videos=[str(combined_video)])
            with (
                patch.object(tm.sm, "state", state),
                patch.object(tm.utils, "task_dir", return_value=task_directory),
            ):
                block = tm._build_solo_stack_attribution_block(
                    "attribution-task", ["final-1.mp4"]
                )

        self.assertIn("Jane Doe", block)
        self.assertIn("https://commons.wikimedia.org/wiki/File:Demo.mp4", block)
        self.assertIn("CC BY 4.0", block)
        self.assertIn("https://creativecommons.org/licenses/by/4.0/", block)

    def test_solo_stack_attribution_block_includes_user_attested_official_visual_reference(self):
        with tempfile.TemporaryDirectory() as task_directory:
            (Path(task_directory) / "script.json").write_text(
                json.dumps({
                    "material_sources": [
                        {
                            "provider": "official_visual_review",
                            "local_file": "official.mp4",
                            "rights_status": "user_attested",
                            "rights_basis": "user_owned",
                            "rights_reference": "Operator owns this screenshot",
                            "source_page_url": "https://example.com/product",
                            "scene_label": "Pricing",
                        }
                    ]
                }),
                encoding="utf-8",
            )
            combined_video = Path(task_directory) / "combined-1.mp4"
            Path(f"{combined_video}.timeline.json").write_text(
                json.dumps({"segments": [{"source_file": str(Path(task_directory) / "official.mp4") }]}),
                encoding="utf-8",
            )
            state = MemoryState()
            state.update_task("official-visual-task", combined_videos=[str(combined_video)])
            with (
                patch.object(tm.sm, "state", state),
                patch.object(tm.utils, "task_dir", return_value=task_directory),
            ):
                block = tm._build_solo_stack_attribution_block(
                    "official-visual-task", ["final-1.mp4"]
                )

        self.assertIn("Official visual for Pricing", block)
        self.assertIn("Operator owns this screenshot", block)
        self.assertIn("https://example.com/product", block)

    def test_solo_stack_attribution_block_rejects_unverified_media_rights(self):
        with tempfile.TemporaryDirectory() as task_directory:
            (Path(task_directory) / "script.json").write_text(
                json.dumps({
                    "material_sources": [
                        {
                            "provider": "pixabay",
                            "local_file": "unverified.mp4",
                            "rights_eligible_for_auto_use": False,
                            "attribution_required": False,
                        }
                    ]
                }),
                encoding="utf-8",
            )
            combined_video = Path(task_directory) / "combined-1.mp4"
            Path(f"{combined_video}.timeline.json").write_text(
                json.dumps({"segments": [{"source_file": str(Path(task_directory) / "unverified.mp4") }]}),
                encoding="utf-8",
            )
            state = MemoryState()
            state.update_task("unverified-rights-task", combined_videos=[str(combined_video)])
            with (
                patch.object(tm.sm, "state", state),
                patch.object(tm.utils, "task_dir", return_value=task_directory),
            ):
                with self.assertRaisesRegex(RuntimeError, "not eligible for automatic use"):
                    tm._build_solo_stack_attribution_block(
                        "unverified-rights-task", ["final-1.mp4"]
                    )

    def test_solo_stack_cross_post_adds_required_credit_to_youtube_description(self):
        state = MemoryState()
        task_id = "cross-post-attribution"
        state.update_task(
            task_id,
            state=tm.const.TASK_STATE_COMPLETE,
            progress=100,
            videos=["final-1.mp4"],
            combined_videos=[],
            cross_post_state=tm.const.CROSS_POST_STATE_PENDING,
        )
        with tempfile.TemporaryDirectory() as task_directory:
            (Path(task_directory) / "script.json").write_text(
                json.dumps({
                    "material_sources": [
                        {
                            "provider": "wikimedia_commons",
                            "local_file": "ccby.mp4",
                            "rights_eligible_for_auto_use": True,
                            "attribution_required": True,
                            "attribution_text": "Jane Doe",
                            "license_name": "CC BY 4.0",
                            "source_page": "https://commons.wikimedia.org/wiki/File:Demo.mp4",
                            "license_url": "https://creativecommons.org/licenses/by/4.0/",
                        }
                    ]
                }),
                encoding="utf-8",
            )
            final_video = Path(task_directory) / "final-1.mp4"
            combined_video = Path(task_directory) / "combined-1.mp4"
            Path(f"{combined_video}.timeline.json").write_text(
                json.dumps({"segments": [{"source_file": str(Path(task_directory) / "ccby.mp4") }]}),
                encoding="utf-8",
            )
            state.update_task(task_id, combined_videos=[str(combined_video)])
            with (
                patch.object(tm.sm, "state", state),
                patch.object(tm.utils, "task_dir", return_value=task_directory),
                patch.object(
                    tm.llm,
                    "generate_social_metadata",
                    return_value={
                        "title": "AI software",
                        "caption": "A sourced product overview.",
                        "hashtags": ["AI"],
                    },
                ),
                patch.object(
                    tm.upload_post,
                    "cross_post_video",
                    return_value={"success": True, "request_id": "attribution-upload"},
                ) as cross_post,
            ):
                tm._run_cross_post(
                    task_id,
                    (str(final_video),),
                    "AI software",
                    "A sourced product overview.",
                    "en",
                    ("youtube",),
                    "private",
                    upload_account={"solo_stack_mode": True},
                )

        description = cross_post.call_args.kwargs["youtube_extra"]["youtube_description"]
        self.assertIn("Sources and required attribution:", description)
        self.assertIn("Jane Doe", description)
        self.assertIn("CC BY 4.0", description)

    def test_solo_stack_attribution_block_rejects_timeline_source_without_rights_record(self):
        with tempfile.TemporaryDirectory() as task_directory:
            (Path(task_directory) / "script.json").write_text(
                json.dumps({
                    "material_sources": [
                        {
                            "provider": "local",
                            "local_file": "recorded-demo.mp4",
                            "rights_eligible_for_auto_use": True,
                            "attribution_required": False,
                        }
                    ]
                }),
                encoding="utf-8",
            )
            combined_video = Path(task_directory) / "combined-1.mp4"
            Path(f"{combined_video}.timeline.json").write_text(
                json.dumps({
                    "segments": [
                        {"source_file": str(Path(task_directory) / "recorded-demo.mp4")},
                        {"source_file": str(Path(task_directory) / "untracked-clip.mp4")},
                    ]
                }),
                encoding="utf-8",
            )
            state = MemoryState()
            state.update_task("missing-source-rights-task", combined_videos=[str(combined_video)])
            with (
                patch.object(tm.sm, "state", state),
                patch.object(tm.utils, "task_dir", return_value=task_directory),
            ):
                with self.assertRaisesRegex(RuntimeError, "missing source-rights records"):
                    tm._build_solo_stack_attribution_block(
                        "missing-source-rights-task", ["final-1.mp4"]
                    )

    def test_solo_stack_cross_post_blocks_when_rights_manifest_is_missing(self):
        state = MemoryState()
        task_id = "cross-post-missing-rights-manifest"
        state.update_task(
            task_id,
            state=tm.const.TASK_STATE_COMPLETE,
            progress=100,
            videos=["final.mp4"],
            cross_post_state=tm.const.CROSS_POST_STATE_PENDING,
        )
        with (
            tempfile.TemporaryDirectory() as task_directory,
            patch.object(tm.sm, "state", state),
            patch.object(tm.utils, "task_dir", return_value=task_directory),
            patch.object(tm.llm, "generate_social_metadata") as generate_metadata,
            patch.object(tm.upload_post, "cross_post_video") as cross_post,
        ):
            tm._run_cross_post(
                task_id,
                ("final.mp4",),
                "AI software",
                "A sourced product overview.",
                "en",
                ("youtube",),
                "private",
                upload_account={"solo_stack_mode": True},
            )

        generate_metadata.assert_not_called()
        cross_post.assert_not_called()
        task = state.get_task(task_id)
        self.assertEqual(task["cross_post_state"], tm.const.CROSS_POST_STATE_FAILED)
        self.assertIn("media-rights manifest", task["cross_post_error"])

    def test_cross_post_uses_explicit_youtube_synthetic_disclosure_choice(self):
        state = MemoryState()
        state.update_task(
            "cross-post-synthetic-disclosure",
            state=tm.const.TASK_STATE_COMPLETE,
            progress=100,
            videos=["final.mp4"],
            cross_post_state=tm.const.CROSS_POST_STATE_PENDING,
        )
        with (
            patch.object(tm.sm, "state", state),
            patch.object(tm.llm, "generate_social_metadata", return_value={}),
            patch.object(
                tm.upload_post,
                "cross_post_video",
                return_value={"success": True, "request_id": "synthetic-choice"},
            ) as cross_post,
        ):
            tm._run_cross_post(
                "cross-post-synthetic-disclosure",
                ("final.mp4",),
                "AI software",
                "A sourced product overview.",
                "en",
                ("youtube",),
                "private",
                youtube_contains_synthetic_media=True,
            )

        self.assertTrue(
            cross_post.call_args.kwargs["youtube_extra"]["containsSyntheticMedia"]
        )

    def test_background_upload_request_id_is_saved_while_polling(self):
        """An interrupted worker must leave the remote upload ID in task state."""
        state = MemoryState()
        state.update_task(
            "background-upload",
            state=tm.const.TASK_STATE_COMPLETE,
            progress=100,
            videos=["final.mp4"],
            cross_post_state=tm.const.CROSS_POST_STATE_PENDING,
        )
        observed = {}

        def upload_with_background_start(**kwargs):
            kwargs["on_background_start"]("request-42")
            observed.update(state.get_task("background-upload"))
            return {"success": True, "request_id": "request-42"}

        with (
            patch.object(tm.sm, "state", state),
            patch.object(tm.llm, "generate_social_metadata", return_value={}),
            patch.object(
                tm.upload_post,
                "cross_post_video",
                side_effect=upload_with_background_start,
            ),
        ):
            tm._run_cross_post(
                "background-upload",
                ("final.mp4",),
                "Coffee",
                "Coffee script",
                "en",
                ("tiktok",),
                "public",
            )

        self.assertEqual(
            observed["cross_post_state"], tm.const.CROSS_POST_STATE_PROCESSING
        )
        self.assertEqual(
            observed["cross_post_results"][0]["request_id"], "request-42"
        )
        finished = state.get_task("background-upload")
        self.assertEqual(finished["cross_post_state"], tm.const.CROSS_POST_STATE_COMPLETE)
        self.assertEqual(finished["cross_post_results"], [{"success": True, "request_id": "request-42"}])

    def test_background_upload_request_id_survives_worker_error(self):
        """A polling exception must not erase the only remote recovery handle."""
        state = MemoryState()
        state.update_task(
            "background-upload-error",
            state=tm.const.TASK_STATE_COMPLETE,
            progress=100,
            videos=["final.mp4"],
            cross_post_state=tm.const.CROSS_POST_STATE_PENDING,
        )

        def interrupted_upload(**kwargs):
            kwargs["on_background_start"]("request-lost")
            raise RuntimeError("worker stopped during status polling")

        with (
            patch.object(tm.sm, "state", state),
            patch.object(tm.llm, "generate_social_metadata", return_value={}),
            patch.object(
                tm.upload_post,
                "cross_post_video",
                side_effect=interrupted_upload,
            ),
        ):
            tm._run_cross_post(
                "background-upload-error",
                ("final.mp4",),
                "Coffee",
                "Coffee script",
                "en",
                ("tiktok",),
                "public",
            )

        failed = state.get_task("background-upload-error")
        self.assertEqual(failed["cross_post_state"], tm.const.CROSS_POST_STATE_FAILED)
        self.assertEqual(
            failed["cross_post_results"][0]["request_id"], "request-lost"
        )

    def test_start_stops_before_materials_when_requested_subtitles_are_missing(self):
        params = VideoParams(
            video_subject="AI software",
            subtitle_enabled=True,
        )
        with (
            patch.object(tm, "generate_script", return_value="A supplied script."),
            patch.object(tm, "generate_terms", return_value=["software workflow"]),
            patch.object(tm, "save_script_data"),
            patch.object(
                tm, "generate_audio", return_value=("audio.mp3", 5, object())
            ),
            patch.object(tm, "generate_subtitle", return_value=""),
            patch.object(tm, "get_video_materials") as get_materials,
            patch.object(tm.sm.state, "update_task"),
        ):
            result = tm.start("missing-requested-subtitles", params)

        self.assertEqual(result.get("failed_stage"), "subtitle")
        self.assertIn("no valid subtitle file", result.get("error", ""))
        get_materials.assert_not_called()

    def test_start_returns_cross_post_scheduling_failure(self):
        """同步调度失败必须同时体现在任务状态和 start() 返回快照中。"""
        params = VideoParams(video_subject="Coffee")
        service = tm.upload_post.upload_post_service
        state = MemoryState()

        with (
            patch.object(tm, "generate_script", return_value="generated script"),
            patch.object(tm, "generate_terms", return_value=["coffee"]),
            patch.object(tm, "save_script_data"),
            patch.object(
                tm,
                "generate_audio",
                return_value=("audio.mp3", 5, object()),
            ),
            patch.object(tm, "generate_subtitle", return_value="subtitle.srt"),
            patch.object(tm, "get_video_materials", return_value=["clip.mp4"]),
            patch.object(
                tm,
                "generate_final_videos",
                return_value=(["final.mp4"], ["combined.mp4"], []),
            ),
            patch.object(service, "is_configured", return_value=True),
            patch.object(type(service), "auto_upload", new_callable=PropertyMock, return_value=True),
            patch.object(type(service), "platforms", new_callable=PropertyMock, return_value=["tiktok"]),
            patch.object(type(service), "youtube_privacy_status", new_callable=PropertyMock, return_value="private"),
            patch.object(tm.sm, "state", state),
            patch.object(tm._cross_post_slots, "acquire", return_value=False),
            patch.object(tm._cross_post_executor, "submit") as submit,
        ):
            result = tm.start("cross-post-queue-full-result", params)

        submit.assert_not_called()
        self.assertEqual(result["cross_post_state"], tm.const.CROSS_POST_STATE_FAILED)
        self.assertIn("queue is full", result["cross_post_error"])
        persisted_task = state.get_task("cross-post-queue-full-result")
        self.assertEqual(
            persisted_task["cross_post_state"], tm.const.CROSS_POST_STATE_FAILED
        )
        self.assertEqual(
            persisted_task["cross_post_error"],
            result["cross_post_error"],
        )

    def test_cross_post_schedule_failure_is_recorded_separately(self):
        """线程池拒绝新任务时应保留成片，并提供可查询的发布错误。"""
        state = MemoryState()
        slots = MagicMock()
        slots.acquire.return_value = True
        state.update_task(
            "cross-post-schedule-failure",
            state=tm.const.TASK_STATE_COMPLETE,
            progress=100,
            videos=["final.mp4"],
            cross_post_state=tm.const.CROSS_POST_STATE_PENDING,
        )

        with (
            patch.object(tm.sm, "state", state),
            patch.object(tm, "_cross_post_slots", slots),
            patch.object(
                tm._cross_post_executor,
                "submit",
                side_effect=RuntimeError("executor is shutting down"),
            ),
        ):
            scheduling_error = tm._schedule_cross_post(
                task_id="cross-post-schedule-failure",
                video_paths=["final.mp4"],
                params=VideoParams(video_subject="Coffee"),
                video_script="A short coffee story.",
                platforms=["tiktok"],
                youtube_privacy_status="private",
            )

        slots.release.assert_called_once_with()
        self.assertIn("executor is shutting down", scheduling_error)
        task = state.get_task("cross-post-schedule-failure")
        self.assertEqual(task["state"], tm.const.TASK_STATE_COMPLETE)
        self.assertEqual(task["videos"], ["final.mp4"])
        self.assertEqual(task["cross_post_state"], tm.const.CROSS_POST_STATE_FAILED)
        self.assertIn("executor is shutting down", task["cross_post_error"])

    def test_schedule_cross_post_rejects_unset_youtube_synthetic_disclosure(self):
        slots = MagicMock()
        executor = MagicMock()
        with (
            patch.object(tm, "_cross_post_slots", slots),
            patch.object(tm, "_cross_post_executor", executor),
            patch.object(tm, "_patch_cross_post_state", return_value=True) as patch_state,
        ):
            error = tm._schedule_cross_post(
                task_id="cross-post-disclosure-unset",
                video_paths=["final.mp4"],
                params=VideoParams(video_subject="AI software"),
                video_script="A sourced product overview.",
                platforms=["youtube"],
                youtube_privacy_status="private",
            )

        self.assertIn("Choose Yes or No", error)
        slots.acquire.assert_not_called()
        executor.submit.assert_not_called()
        patch_state.assert_called_once()

    def test_schedule_cross_post_snapshots_youtube_synthetic_disclosure(self):
        slots = MagicMock()
        slots.acquire.return_value = True
        executor = MagicMock()
        with (
            patch.object(tm, "_cross_post_slots", slots),
            patch.object(tm, "_cross_post_executor", executor),
            patch.object(tm, "_register_cross_post_future"),
            patch.object(
                tm.upload_post.upload_post_service,
                "snapshot_account",
                return_value={"solo_stack_mode": True},
            ),
        ):
            error = tm._schedule_cross_post(
                task_id="cross-post-disclosure-snapshot",
                video_paths=["final.mp4"],
                params=VideoParams(video_subject="AI software"),
                video_script="A sourced product overview.",
                platforms=["youtube"],
                youtube_privacy_status="private",
                youtube_made_for_kids=False,
                youtube_contains_synthetic_media=True,
            )

        self.assertIsNone(error)
        args = executor.submit.call_args.args
        self.assertTrue(args[8])
        self.assertEqual(args[9], {"solo_stack_mode": True})

    def test_cross_post_worker_always_releases_queue_slot(self):
        """发布工作异常退出时也必须归还容量，避免后续发布永久被拒绝。"""
        slots = MagicMock()
        state = MemoryState()
        state.update_task(
            "task-id",
            state=tm.const.TASK_STATE_COMPLETE,
            progress=100,
            cross_post_state=tm.const.CROSS_POST_STATE_PENDING,
        )

        with (
            patch.object(tm, "_cross_post_slots", slots),
            patch.object(tm.sm, "state", state),
            patch.object(
                tm,
                "_run_cross_post",
                side_effect=RuntimeError("worker crashed"),
            ),
        ):
            tm._run_cross_post_with_slot("task-id")

        slots.release.assert_called_once_with()
        task = state.get_task("task-id")
        self.assertEqual(task["cross_post_state"], tm.const.CROSS_POST_STATE_FAILED)
        self.assertIn("worker crashed", task["cross_post_error"])

    def test_cross_post_state_backend_failure_is_logged_and_skips_upload(self):
        """首次状态写入失败时不能静默退出，也不能继续消耗发布额度。"""
        state = MagicMock()
        state.patch_task.side_effect = RuntimeError("redis unavailable")

        with (
            patch.object(tm.sm, "state", state),
            patch.object(tm.upload_post, "cross_post_video") as cross_post,
            patch.object(tm.logger, "exception") as log_exception,
            patch.object(tm.time, "sleep") as sleep,
        ):
            tm._run_cross_post(
                "state-backend-failure",
                ("final.mp4",),
                "Coffee",
                "A short coffee story.",
                "en",
                ("tiktok",),
                "private",
            )

        cross_post.assert_not_called()
        self.assertEqual(state.patch_task.call_count, 6)
        self.assertEqual(sleep.call_count, 4)
        self.assertEqual(log_exception.call_count, 2)
        self.assertTrue(
            all(
                "redis unavailable" in call.args[0]
                for call in log_exception.call_args_list
            )
        )

    def test_cross_post_state_update_retries_transient_backend_failure(self):
        """状态后端短暂失败一次后应继续发布，并最终保存完成状态。"""

        class FlakyMemoryState(MemoryState):
            def __init__(self):
                super().__init__()
                self.patch_calls = 0

            def patch_task(self, task_id, **kwargs):
                self.patch_calls += 1
                if self.patch_calls == 1:
                    raise RuntimeError("temporary redis outage")
                return super().patch_task(task_id, **kwargs)

        state = FlakyMemoryState()
        state.update_task(
            "transient-state-failure",
            state=tm.const.TASK_STATE_COMPLETE,
            progress=100,
            videos=["final.mp4"],
            cross_post_state=tm.const.CROSS_POST_STATE_PENDING,
        )

        with (
            patch.object(tm.sm, "state", state),
            patch.object(
                tm.llm, "generate_social_metadata", return_value={"caption": "Coffee story"}
            ),
            patch.object(
                tm.upload_post,
                "cross_post_video",
                return_value={"success": True, "request_id": "upload-1"},
            ) as cross_post,
            patch.object(tm.time, "sleep") as sleep,
        ):
            tm._run_cross_post(
                "transient-state-failure",
                ("final.mp4",),
                "Coffee",
                "A short coffee story.",
                "en",
                ("tiktok",),
                "private",
            )

        sleep.assert_called_once_with(tm._CROSS_POST_STATE_RETRY_DELAY_SECONDS)
        cross_post.assert_called_once()
        task = state.get_task("transient-state-failure")
        self.assertEqual(task["cross_post_state"], tm.const.CROSS_POST_STATE_COMPLETE)
        self.assertIsNone(task["cross_post_error"])

    def test_cross_post_generates_caption_for_non_youtube_platforms(self):
        """
        TikTok/Instagram 发布同样要生成一次社交文案，并把 caption 作为所有
        成片共享的发布标题，而不是直接发送原始主题。
        """
        metadata = {
            "title": "Coffee Hook",
            "caption": "Watch this coffee ritual.",
            "hashtags": ["#coffee"],
        }
        state = MemoryState()
        cases = {
            "tiktok-first": (("tiktok", "instagram"), "tiktok"),
            "instagram-first": (("instagram", "tiktok"), "instagram_reels"),
        }

        for case_name, (platforms, expected_platform) in cases.items():
            with self.subTest(case=case_name):
                task_id = f"caption-{case_name}"
                state.update_task(
                    task_id,
                    state=tm.const.TASK_STATE_COMPLETE,
                    progress=100,
                    videos=["final.mp4"],
                    cross_post_state=tm.const.CROSS_POST_STATE_PENDING,
                )
                with (
                    patch.object(tm.sm, "state", state),
                    patch.object(
                        tm.llm,
                        "generate_social_metadata",
                        return_value=metadata,
                    ) as generate_metadata,
                    patch.object(
                        tm.upload_post,
                        "cross_post_video",
                        return_value={"success": True},
                    ) as cross_post,
                ):
                    tm._run_cross_post(
                        task_id,
                        ("final.mp4",),
                        "Coffee",
                        "A short coffee story.",
                        "en",
                        platforms,
                        "private",
                    )

                generate_metadata.assert_called_once_with(
                    video_subject="Coffee",
                    video_script="A short coffee story.",
                    language="en",
                    platform=expected_platform,
                )
                cross_post.assert_called_once()
                call = cross_post.call_args
                self.assertEqual(call.kwargs["title"], "Watch this coffee ritual.")
                self.assertEqual(call.kwargs["platforms"], list(platforms))
                self.assertIsNone(call.kwargs["youtube_extra"])
                task = state.get_task(task_id)
                self.assertEqual(
                    task["cross_post_state"], tm.const.CROSS_POST_STATE_COMPLETE
                )

    def test_cross_post_shares_metadata_between_youtube_fields_and_title(self):
        """YouTube 专属字段与共享发布标题必须来自同一次元数据调用。"""
        metadata = {
            "title": "Morning Coffee",
            "caption": "A better morning.",
            "hashtags": ["#coffee", "#shorts"],
        }
        state = MemoryState()
        state.update_task(
            "shared-youtube-metadata",
            state=tm.const.TASK_STATE_COMPLETE,
            progress=100,
            videos=["final-1.mp4", "final-2.mp4"],
            cross_post_state=tm.const.CROSS_POST_STATE_PENDING,
        )

        with (
            patch.object(tm.sm, "state", state),
            patch.object(
                tm.llm,
                "generate_social_metadata",
                return_value=metadata,
            ) as generate_metadata,
            patch.object(
                tm.upload_post,
                "cross_post_video",
                return_value={"success": True},
            ) as cross_post,
        ):
            tm._run_cross_post(
                "shared-youtube-metadata",
                ("final-1.mp4", "final-2.mp4"),
                "Coffee",
                "A short coffee story.",
                "en",
                ("youtube",),
                "unlisted",
            )

        generate_metadata.assert_called_once_with(
            video_subject="Coffee",
            video_script="A short coffee story.",
            language="en",
            platform="youtube_shorts",
        )
        expected_extra = {
            "youtube_title": "Morning Coffee",
            "youtube_description": "A better morning.",
            "tags": ["#coffee", "#shorts"],
            "privacyStatus": "unlisted",
            "selfDeclaredMadeForKids": False,
            "containsSyntheticMedia": True,
        }
        self.assertEqual(cross_post.call_count, 2)
        for call in cross_post.call_args_list:
            self.assertEqual(call.kwargs["title"], "A better morning.")
            self.assertEqual(call.kwargs["youtube_extra"], expected_extra)

    def test_cross_post_empty_metadata_degrades_to_fallback_title(self):
        """元数据缺失或为空时逐级退回，最终保留旧的通用兜底标题。"""
        state = MemoryState()
        cases = {
            "legacy-string": ({}, "", "Check out this video! #shorts #viral"),
            "title-over-subject": (
                {"title": "Fallback Title", "caption": ""},
                "Coffee",
                "Fallback Title",
            ),
        }

        for case_name, (metadata, subject, expected_title) in cases.items():
            with self.subTest(case=case_name):
                task_id = f"fallback-title-{case_name}"
                state.update_task(
                    task_id,
                    state=tm.const.TASK_STATE_COMPLETE,
                    progress=100,
                    videos=["final.mp4"],
                    cross_post_state=tm.const.CROSS_POST_STATE_PENDING,
                )
                with (
                    patch.object(tm.sm, "state", state),
                    patch.object(
                        tm.llm,
                        "generate_social_metadata",
                        return_value=metadata,
                    ) as generate_metadata,
                    patch.object(
                        tm.upload_post,
                        "cross_post_video",
                        return_value={"success": True},
                    ) as cross_post,
                ):
                    tm._run_cross_post(
                        task_id,
                        ("final.mp4",),
                        subject,
                        "",
                        "",
                        ("tiktok",),
                        "private",
                    )

                generate_metadata.assert_called_once()
                cross_post.assert_called_once()
                self.assertEqual(cross_post.call_args.kwargs["title"], expected_title)

    def test_recover_interrupted_cross_posts_preserves_active_future(self):
        """启动恢复只处理遗留状态，当前进程仍持有的发布任务不能被误伤。"""
        state = MemoryState()
        for task_id in (
            "stale-pending",
            "active-processing",
            "inactive-current-owner",
            "remote-processing",
            "already-complete",
        ):
            cross_post_state = {
                "stale-pending": tm.const.CROSS_POST_STATE_PENDING,
                "active-processing": tm.const.CROSS_POST_STATE_PROCESSING,
                "inactive-current-owner": tm.const.CROSS_POST_STATE_PROCESSING,
                "remote-processing": tm.const.CROSS_POST_STATE_PROCESSING,
                "already-complete": tm.const.CROSS_POST_STATE_COMPLETE,
            }[task_id]
            state.update_task(
                task_id,
                state=tm.const.TASK_STATE_COMPLETE,
                progress=100,
                videos=["final.mp4"],
                cross_post_state=cross_post_state,
                cross_post_owner=(
                    "another-host:123:remote"
                    if task_id == "remote-processing"
                    else (
                        tm._cross_post_process_owner
                        if task_id == "inactive-current-owner"
                        else None
                    )
                ),
            )

        active_future = Future()
        tm._register_cross_post_future("active-processing", active_future)
        with patch.object(tm.sm, "state", state):
            recovered = tm.recover_interrupted_cross_posts(page_size=1)

        self.assertEqual(recovered, 2)
        stale_task = state.get_task("stale-pending")
        self.assertEqual(
            stale_task["cross_post_state"], tm.const.CROSS_POST_STATE_FAILED
        )
        self.assertEqual(
            stale_task["cross_post_error"], tm._INTERRUPTED_CROSS_POST_ERROR
        )
        self.assertEqual(
            state.get_task("active-processing")["cross_post_state"],
            tm.const.CROSS_POST_STATE_PROCESSING,
        )
        self.assertEqual(
            state.get_task("inactive-current-owner")["cross_post_state"],
            tm.const.CROSS_POST_STATE_FAILED,
        )
        self.assertEqual(
            state.get_task("remote-processing")["cross_post_state"],
            tm.const.CROSS_POST_STATE_PROCESSING,
        )
        self.assertEqual(
            state.get_task("already-complete")["cross_post_state"],
            tm.const.CROSS_POST_STATE_COMPLETE,
        )
        active_future.set_result(None)

    def test_recover_interrupted_cross_posts_scans_ids_only_once(self):
        """启动恢复不能依赖多次独立扫描的分页顺序。"""
        state = MemoryState()
        for task_id, cross_post_state in (
            ("stale-pending", tm.const.CROSS_POST_STATE_PENDING),
            ("stale-processing", tm.const.CROSS_POST_STATE_PROCESSING),
            ("already-complete", tm.const.CROSS_POST_STATE_COMPLETE),
        ):
            state.update_task(
                task_id,
                state=tm.const.TASK_STATE_COMPLETE,
                progress=100,
                videos=["final.mp4"],
                cross_post_state=cross_post_state,
            )

        with (
            patch.object(tm.sm, "state", state),
            patch.object(state, "list_task_ids", wraps=state.list_task_ids) as list_ids,
            patch.object(
                state, "get_all_tasks", side_effect=AssertionError("pagination used")
            ) as get_all_tasks,
        ):
            recovered = tm.recover_interrupted_cross_posts(page_size=1)

        self.assertEqual(recovered, 2)
        list_ids.assert_called_once_with(scan_count=1)
        get_all_tasks.assert_not_called()
        for task_id in ("stale-pending", "stale-processing"):
            task = state.get_task(task_id)
            self.assertEqual(task["cross_post_state"], tm.const.CROSS_POST_STATE_FAILED)
            self.assertEqual(task["videos"], ["final.mp4"])
        self.assertEqual(
            state.get_task("already-complete")["cross_post_state"],
            tm.const.CROSS_POST_STATE_COMPLETE,
        )

    def test_cross_post_owner_uses_future_registry_for_current_process(self):
        """当前进程无活动 Future 时，同 PID 的新旧 owner 都应视为中断。"""
        stale_owner = f"{tm.socket.gethostname()}:{tm.os.getpid()}:old-instance"

        self.assertFalse(tm._is_cross_post_owner_alive(stale_owner))
        self.assertFalse(tm._is_cross_post_owner_alive(tm._cross_post_process_owner))

    def test_cross_post_owner_detection_handles_process_boundaries(self):
        """所有者探测应覆盖旧记录、其它主机和本机进程异常边界。"""
        hostname = tm.socket.gethostname()

        self.assertFalse(tm._is_cross_post_owner_alive(None))
        self.assertFalse(tm._is_cross_post_owner_alive("invalid-owner"))
        self.assertTrue(tm._is_cross_post_owner_alive("another-host:123:instance"))

        with (
            patch.object(tm.os, "name", "posix"),
            patch.object(tm.os, "kill", side_effect=ProcessLookupError),
        ):
            self.assertFalse(
                tm._is_cross_post_owner_alive(f"{hostname}:987654:dead-instance")
            )
        with (
            patch.object(tm.os, "name", "posix"),
            patch.object(tm.os, "kill", side_effect=PermissionError),
        ):
            self.assertTrue(
                tm._is_cross_post_owner_alive(f"{hostname}:987654:restricted")
            )
        with (
            patch.object(tm.os, "name", "posix"),
            patch.object(tm.os, "kill", side_effect=OSError("inspection failed")),
            patch.object(tm.logger, "warning") as log_warning,
        ):
            self.assertTrue(tm._is_cross_post_owner_alive(f"{hostname}:987654:unknown"))
        self.assertIn("inspection failed", log_warning.call_args.args[0])

        with (
            patch.object(tm.os, "name", "nt"),
            patch.object(tm, "_is_windows_process_alive", return_value=True) as probe,
        ):
            self.assertTrue(tm._is_cross_post_owner_alive(f"{hostname}:987654:windows"))
        probe.assert_called_once_with(987654)

    @unittest.skipUnless(os.name == "nt", "Windows process API test")
    def test_windows_process_probe_is_read_only_and_detects_liveness(self):
        """Windows CI 应真实验证只读进程探测，不允许回退到 os.kill。"""
        self.assertTrue(tm._is_windows_process_alive(os.getpid()))
        self.assertFalse(tm._is_windows_process_alive(2_147_483_647))

    def test_cross_post_terminal_check_converts_active_state_to_failure(self):
        """worker 已结束但状态仍活动时，最终回调必须补写失败终态。"""
        state = MemoryState()
        state.update_task(
            "unfinished-cross-post",
            state=tm.const.TASK_STATE_COMPLETE,
            progress=100,
            videos=["final.mp4"],
            cross_post_state=tm.const.CROSS_POST_STATE_PROCESSING,
        )

        with patch.object(tm.sm, "state", state):
            tm._ensure_cross_post_terminal_state("unfinished-cross-post")

        task = state.get_task("unfinished-cross-post")
        self.assertEqual(task["videos"], ["final.mp4"])
        self.assertEqual(task["cross_post_state"], tm.const.CROSS_POST_STATE_FAILED)
        self.assertIn("without persisting", task["cross_post_error"])

    def test_cross_post_recovery_reports_state_backend_failure(self):
        """启动恢复读取状态失败时应返回 None，允许 WebUI 后续 rerun 重试。"""
        state = MagicMock()
        state.list_task_ids.side_effect = RuntimeError("redis unavailable")

        with (
            patch.object(tm.sm, "state", state),
            patch.object(tm.logger, "exception") as log_exception,
        ):
            recovered = tm.recover_interrupted_cross_posts()

        self.assertIsNone(recovered)
        self.assertIn("redis unavailable", log_exception.call_args.args[0])

    def test_cancelled_cross_post_future_releases_slot_and_records_failure(self):
        """排队 Future 被取消时也必须释放容量并写入失败终态。"""
        state = MemoryState()
        state.update_task(
            "cancelled-cross-post",
            state=tm.const.TASK_STATE_COMPLETE,
            progress=100,
            cross_post_state=tm.const.CROSS_POST_STATE_PENDING,
        )
        slots = MagicMock()
        future = Future()
        tm._register_cross_post_future("cancelled-cross-post", future)
        self.assertTrue(future.cancel())

        with (
            patch.object(tm.sm, "state", state),
            patch.object(tm, "_cross_post_slots", slots),
        ):
            tm._finalize_cross_post_future("cancelled-cross-post", future)

        slots.release.assert_called_once_with()
        self.assertFalse(tm._is_cross_post_active_in_process("cancelled-cross-post"))
        task = state.get_task("cancelled-cross-post")
        self.assertEqual(task["cross_post_state"], tm.const.CROSS_POST_STATE_FAILED)
        self.assertIn("cancelled", task["cross_post_error"])

    @unittest.skipUnless(
        os.getenv("MPT_TEST_REDIS_HOST"),
        "MPT_TEST_REDIS_HOST not set",
    )
    def test_real_redis_recovers_interrupted_cross_post_state(self):
        """真实 Redis 的多批扫描应恢复全部遗留发布状态并保留视频。"""
        state = RedisState(
            host=os.environ["MPT_TEST_REDIS_HOST"],
            port=int(os.getenv("MPT_TEST_REDIS_PORT", "6379")),
            db=int(os.getenv("MPT_TEST_REDIS_DB", "15")),
        )
        task_ids = [f"ci-cross-post-recovery-{uuid4()}" for _ in range(3)]
        for task_id, cross_post_state in zip(
            task_ids,
            (
                tm.const.CROSS_POST_STATE_PENDING,
                tm.const.CROSS_POST_STATE_PROCESSING,
                tm.const.CROSS_POST_STATE_COMPLETE,
            ),
        ):
            state.update_task(
                task_id,
                state=tm.const.TASK_STATE_COMPLETE,
                progress=100,
                videos=["final.mp4"],
                cross_post_state=cross_post_state,
                cross_post_owner="",
            )

        try:
            with patch.object(tm.sm, "state", state):
                recovered = tm.recover_interrupted_cross_posts(page_size=1)

            self.assertGreaterEqual(recovered, 2)
            for task_id in task_ids[:2]:
                task = state.get_task(task_id)
                self.assertEqual(task["videos"], ["final.mp4"])
                self.assertEqual(task["cross_post_state"], tm.const.CROSS_POST_STATE_FAILED)
                self.assertEqual(
                    task["cross_post_error"], tm._INTERRUPTED_CROSS_POST_ERROR
                )
            self.assertEqual(
                state.get_task(task_ids[2])["cross_post_state"],
                tm.const.CROSS_POST_STATE_COMPLETE,
            )
        finally:
            for task_id in task_ids:
                state.delete_task(task_id)

    def test_cross_post_future_exception_is_observed(self):
        """线程池自身抛出的异常必须进入日志，不能留在无人读取的 Future 中。"""
        future = Future()
        future.set_exception(RuntimeError("executor worker failed"))

        with patch.object(tm.logger, "error") as log_error:
            tm._finalize_cross_post_future("future-failure", future)

        log_error.assert_called_once()
        self.assertIn("executor worker failed", log_error.call_args.args[0])

    def test_cross_post_queue_full_rejects_only_publishing(self):
        """发布队列满载时必须保留成片，并且不能继续向线程池提交任务。"""
        state = MemoryState()
        state.update_task(
            "cross-post-queue-full",
            state=tm.const.TASK_STATE_COMPLETE,
            progress=100,
            videos=["final.mp4"],
            cross_post_state=tm.const.CROSS_POST_STATE_PENDING,
        )

        with (
            patch.object(tm.sm, "state", state),
            patch.object(
                tm._cross_post_slots,
                "acquire",
                return_value=False,
            ),
            patch.object(tm._cross_post_executor, "submit") as submit,
        ):
            scheduling_error = tm._schedule_cross_post(
                task_id="cross-post-queue-full",
                video_paths=["final.mp4"],
                params=VideoParams(video_subject="Coffee"),
                video_script="A short coffee story.",
                platforms=["tiktok"],
                youtube_privacy_status="private",
            )

        submit.assert_not_called()
        self.assertIn("queue is full", scheduling_error)
        task = state.get_task("cross-post-queue-full")
        self.assertEqual(task["state"], tm.const.TASK_STATE_COMPLETE)
        self.assertEqual(task["videos"], ["final.mp4"])
        self.assertEqual(task["cross_post_state"], tm.const.CROSS_POST_STATE_FAILED)
        self.assertIn("queue is full", task["cross_post_error"])

    @unittest.skipUnless(
        RUN_INTEGRATION_TESTS,
        "MPT_RUN_INTEGRATION_TESTS not set",
    )
    def test_task_local_materials(self):
        task_id = "00000000-0000-0000-0000-000000000000"
        video_materials = []
        for i in range(1, 4):
            video_materials.append(
                MaterialInfo(
                    provider="local",
                    url=os.path.join(resources_dir, f"{i}.png"),
                    duration=0,
                )
            )

        params = VideoParams(
            video_subject="金钱的作用",
            video_script="金钱不仅是交换媒介，更是社会资源的分配工具。它能满足基本生存需求，如食物和住房，也能提供教育、医疗等提升生活品质的机会。拥有足够的金钱意味着更多选择权，比如职业自由或创业可能。但金钱的作用也有边界，它无法直接购买幸福、健康或真诚的人际关系。过度追逐财富可能导致价值观扭曲，忽视精神层面的需求。理想的状态是理性看待金钱，将其作为实现目标的工具而非终极目的。",
            video_terms="money importance, wealth and society, financial freedom, money and happiness, role of money",
            video_aspect="9:16",
            video_concat_mode="random",
            video_transition_mode="None",
            video_clip_duration=3,
            video_count=1,
            video_source="local",
            video_materials=video_materials,
            video_language="",
            voice_name="zh-CN-XiaoxiaoNeural-Female",
            voice_volume=1.0,
            voice_rate=1.0,
            bgm_type="random",
            bgm_file="",
            bgm_volume=0.2,
            subtitle_enabled=True,
            subtitle_position="bottom",
            custom_position=70.0,
            font_name="MicrosoftYaHeiBold.ttc",
            text_fore_color="#FFFFFF",
            text_background_color=True,
            font_size=60,
            stroke_color="#000000",
            stroke_width=1.5,
            n_threads=2,
            paragraph_number=1,
        )
        result = tm.start(task_id=task_id, params=params)
        self.assertTrue(result.get("videos"))


if __name__ == "__main__":
    unittest.main()
