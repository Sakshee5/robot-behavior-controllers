"""Built-in schema checks run without importing the controller or a robot SDK."""

import unittest

import numpy as np
from behavior_adapter.schemas.validation import check_schema, validate_payload

from behavior_adapter import schemas


class SharedContracts(unittest.TestCase):
    def test_parameters_are_independent_and_preserve_sdk_extensions(self):
        for schema_id in schemas.INPUT_IDS:
            operation = {"input": schema_id}
            first = schemas.parameters(operation)
            check_schema(first)
            first["properties"].clear()
            self.assertIsNot(first, schemas.parameters(operation))
        point = schemas.parameters({"input": schemas.IMAGE_POINT})
        self.assertEqual(set(point["properties"]), {"x", "y", "aspect"})
        extension = {"input": "travel.v1", "parameters": {"type": "object"}}
        self.assertEqual(schemas.parameters(extension), extension["parameters"])

    def test_image_and_motion_arguments(self):
        point = {"x": 0, "y": 1, "aspect": 1.5}
        schemas.validate_arguments(schemas.IMAGE_POINT, point)
        for invalid in (
            {"x": True},
            {"x": -1},
            {"y": 1.1},
            {"aspect": 0},
            {"aspect": float("nan")},
            {"z": 1},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                schemas.validate_arguments(schemas.IMAGE_POINT, {**point, **invalid})
        for args in ({}, {"duration_s": 1}, {"duration_s": 30}):
            schemas.validate_arguments(schemas.IDLE_SHIFT, args)
        with self.assertRaises(ValueError):
            schemas.validate_arguments(schemas.IDLE_SHIFT, {"duration_s": 31})

    def test_posture_and_camera_streams(self):
        schemas.validate_stream(schemas.POSTURE, schemas.posture(True))
        with self.assertRaises(ValueError):
            schemas.validate_stream(schemas.POSTURE, {"is_neutral": 1})
        color = np.zeros((2, 3, 3), np.uint8)
        depth = np.zeros((2, 3), np.float32)
        schemas.validate_stream(schemas.ALIGNED_RGBD, (color, depth))
        schemas.validate_stream(schemas.XYZ_METRES, color.astype(np.float32))
        for name, value in [
            (schemas.BGR8, depth),
            (schemas.BGR8, color[:, :, :2]),
            (schemas.ALIGNED_RGBD, (color, depth.T)),
            (schemas.XYZ_METRES, color),
        ]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                schemas.validate_stream(name, value)

    def test_snapshot_and_playback_receipts(self):
        png = {"data_base64": "YQ==", "mime_type": "image/png", "aspect": 1.0}
        validate_payload(schemas.png_result(timestamped=False), png)
        with self.assertRaisesRegex(ValueError, "timestamp"):
            schemas.validate_state(
                {"output": schemas.TIMESTAMPED_PNG},
                {"status": "completed", "result": png},
            )
        schemas.validate_state(
            {"output": schemas.TIMESTAMPED_PNG},
            {"status": "completed", "result": dict(png, timestamp=0.5)},
        )
        with self.assertRaisesRegex(ValueError, "action"):
            validate_payload(
                schemas.playback_result("nod"), {"action": "sway", "duration_s": 1}
            )

    def test_commitment_only_applies_to_running_operations(self):
        op = {"output": schemas.PLAYBACK}
        schemas.validate_state(op, {"status": "running", "committed": True})
        for status, flag in (("running", 1), ("cancelled", True), ("completed", True)):
            with self.assertRaisesRegex(ValueError, "committed"):
                schemas.validate_state(op, {"status": status, "committed": flag})

    def test_audio_and_drainable_stream(self):
        samples = np.array([-1, 0, 1], np.float32)
        schemas.validate_arguments(schemas.MONO_F32, {"samples": samples})
        for invalid in (
            samples.astype(np.float64),
            samples[:, None],
            samples[:0],
            samples * 2,
            samples + np.nan,
        ):
            with self.assertRaises(ValueError):
                schemas.validate_samples(invalid)
        op = {"output": schemas.AUDIO_STREAM, "drainable": True}
        state = {
            "status": "running",
            "available_frames": 48,
            "queued_frames": 0,
            "rendered_frames": 10,
        }
        schemas.validate_state(op, state)
        schemas.validate_state(op, dict(state, status="cancelled"))
        with self.assertRaisesRegex(ValueError, "rendered_frames"):
            schemas.validate_state(op, {"status": "cancelled", "available_frames": 0, "queued_frames": 0})
        with self.assertRaisesRegex(ValueError, "queued_frames"):
            schemas.validate_state(op, dict(state, queued_frames=-1))
