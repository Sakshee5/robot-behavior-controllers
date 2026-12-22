import unittest
from unittest.mock import Mock, patch

import numpy as np

from behavior_controllers.behaviors.detect_face import model as faces
from behavior_controllers.behaviors.detect_objects import model as objects
from behavior_controllers.behaviors.detect_objects.encounters import ObjectEncounters
from behavior_controllers.behaviors.detect_objects.tracks import ObjectTracks


class DetectionTests(unittest.TestCase):
    def test_single_pass_thresholds_and_automatic_alerts(self):
        for wrist, score, count in ((True, .299, 0), (True, .30, 1), (True, .309, 1),
                                    (False, .309, 0), (False, .35, 1)):
            with self.subTest(wrist=wrist, score=score), patch.object(objects, "_cuda_session") as load:
                model = objects.Yolo26("model.onnx", wrist=wrist)
                logits = np.full((1, 1, len(objects.COCO_LABELS)), -10.)
                logits[0, 0, objects.COCO_LABELS.index("book")] = np.log(score / (1 - score))
                load.return_value.run.return_value = logits, np.array([[[.25, .45, .25, .1]]])
                boxes = model.detect(np.zeros((320, 640, 3), np.uint8))
                load.return_value.run.assert_called_once()
                self.assertEqual(len(boxes), count)
                summary = objects.confidence_summary(model.last_candidates, "book")
                self.assertIn("cutoff 30%" if wrist else "cutoff 35%", summary)
                self.assertEqual("below cutoff" in summary, not count)
                tracks = ObjectTracks(moving_camera=wrist)
                alerts = ObjectEncounters(["book"], .75, 3)
                for stamp in (0., .8):
                    tracks.update(stamp, 2, boxes)
                    self.assertIsNone(alerts.observe(tracks.scene))

    def test_yunet_frontal_and_profile_presence(self):
        with patch.object(faces.Path, "is_file", return_value=True), patch.object(faces.cv2, "FaceDetectorYN"):
            model = faces.FaceClassifier()
        frame = np.zeros((720, 1280, 3), np.uint8)
        face = np.array([[80, 50, 160, 80, 120, 80, 200, 80, 160, 95, 130, 110, 190, 110, .95]])
        model.detector.detect.return_value = (1, face)
        self.assertEqual(model.classify(frame), (((.25, .25, 16 / 9),), True))
        model.detector.setInputSize.assert_called_with((640, 360))
        face[0, 8] = 202
        self.assertEqual(model.classify(frame), ((), True))
        face[0, 8], face[0, 14] = 160, .8
        self.assertEqual(model.classify(frame), ((), True))
        model.detector.detect.return_value = (1, None)
        self.assertEqual(model.classify(frame), ((), False))

    def test_missing_yunet_weights_identifies_required_file(self):
        with patch.object(faces.Path, "is_file", return_value=False):
            with self.assertRaisesRegex(FileNotFoundError, faces.YUNET_MODEL.name):
                faces.FaceClassifier()

    def test_cuda_warmup_failure_uses_small_model(self):
        gpu, cpu = Mock(), Mock()
        gpu.get_providers.return_value = ["CUDAExecutionProvider"]
        gpu.run.side_effect = RuntimeError("Missing library")
        cpu.get_providers.return_value = ["CPUExecutionProvider"]
        with (
            patch("onnxruntime.get_available_providers", return_value=["CUDAExecutionProvider"]),
            patch.object(objects, "distribution"),
            patch.object(objects.ctypes, "CDLL"),
            patch("onnxruntime.preload_dlls"),
            patch("onnxruntime.InferenceSession", side_effect=[gpu, cpu]) as create,
            self.assertLogs(objects.logger, level="WARNING"),
        ):
            model = objects.Yolo26("large.onnx", cpu_fallback="small.onnx")
        gpu.run.assert_called_once()
        self.assertIs(model.session, cpu)
        self.assertEqual(create.call_args.args[0], "small.onnx")

    def test_letterbox_maps_to_camera_and_weak_match_cannot_trigger_motion(self):
        with patch.object(objects, "_cuda_session") as load:
            model = objects.Yolo26("model.onnx")
        logits = np.full((1, 3, len(objects.COCO_LABELS)), -10.)
        logits[0, :, objects.COCO_LABELS.index("book")] = [np.log(.4 / .6), 3., -1.]
        # The second box is in padding. The third is below the detection threshold.
        boxes = np.array([[[.25, .375, .2, .1], [.25, .1, .2, .1], [.5, .5, .2, .1]]])
        load.return_value.run.return_value = logits, boxes
        detections = model.detect(np.zeros((320, 640, 3), np.uint8))
        box, = detections
        np.testing.assert_allclose([box.x, box.y, box.width, box.height, box.confidence], [.25, .25, .2, .2, .4])
        tracks = ObjectTracks()
        alerts = ObjectEncounters(["book"], .75, 3)
        for stamp in (0., .8):
            tracks.update(stamp, 2, detections)
            self.assertIsNone(alerts.observe(tracks.scene))
        logits[0, 0, objects.COCO_LABELS.index("book")] = 0.
        strong = model.detect(np.zeros((320, 640, 3), np.uint8))
        for stamp, expected in ((1., None), (1.8, "book")):
            tracks.update(stamp, 2, strong)
            self.assertEqual(alerts.observe(tracks.scene), expected)
