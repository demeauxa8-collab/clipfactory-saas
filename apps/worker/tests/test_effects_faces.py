from dataclasses import replace

import pytest
from pydantic import ValidationError

from app.pipeline.effects.faces import (
    DetectorUnavailable,
    FaceBox,
    FaceSample,
    FaceSampler,
    LocalFaceDetector,
    box_iou,
    smooth_samples,
)
from app.pipeline.effects.settings import EffectsSettings


def test_boxes_and_matching():
    box = FaceBox(0.1, 0.2, 0.2, 0.3)
    assert box.center == pytest.approx((0.2, 0.35))
    assert box_iou(box, box) == pytest.approx(1)
    assert box_iou(box, FaceBox(0.6, 0.6, 0.2, 0.2)) == 0
    for args in [(0, 0, 0, 0.1), (0.9, 0.9, 0.2, 0.2), (float("nan"), 0, 0.1, 0.1)]:
        with pytest.raises(ValueError):
            FaceBox(*args)


def test_smoothing_matches_each_face_once_resets_missing_and_shot_changes():
    a, b = FaceBox(0.1, 0.2, 0.2, 0.2), FaceBox(0.7, 0.2, 0.2, 0.2)
    moved = replace(a, x=0.12)
    result = smooth_samples(
        (
            FaceSample(1, (a, b), "fake"),
            FaceSample(1.5, (b, moved), "fake"),
            FaceSample(2, (), "fake"),
            FaceSample(2.5, (moved,), "fake"),
            FaceSample(5, (a,), "fake"),
        ),
        EffectsSettings(smoothing_alpha=0.5),
    )
    assert result[1].boxes[1].x == pytest.approx(0.11)
    assert result[2].boxes == ()
    assert result[3].boxes[0] == moved
    assert result[4].boxes[0] == a
    with pytest.raises(ValueError, match="non_monotonic"):
        smooth_samples((result[0], result[0]), EffectsSettings())
    assert smooth_samples((), EffectsSettings()) == ()


def test_dependencies_models_and_settings_fail_explicitly():
    for name in ("yunet", "mediapipe"):
        with pytest.raises(DetectorUnavailable, match="model_missing"):
            LocalFaceDetector(name, EffectsSettings())
    with pytest.raises(ValueError, match="unknown_detector"):
        LocalFaceDetector("unknown", EffectsSettings())
    with pytest.raises(ValidationError):
        EffectsSettings(detection_confidence=0)


def test_sampler_fallback_decode_and_input_errors(tmp_path, monkeypatch):
    cv2 = pytest.importorskip("cv2")
    import numpy as np

    box = FaceBox(0.2, 0.2, 0.2, 0.2)

    class Detector:
        name = "fake"

        def detect(self, rgb):
            return (box,)

    class Broken(Detector):
        def detect(self, rgb):
            raise DetectorUnavailable("broken")

    class Capture:
        def __init__(self, path):
            pass

        def isOpened(self):
            return True

        def set(self, *args):
            pass

        def read(self):
            return True, np.zeros((10, 10, 3), dtype=np.uint8)

        def release(self):
            pass

    monkeypatch.setattr(cv2, "VideoCapture", Capture)
    sampler = FaceSampler(Broken(), Detector(), EffectsSettings(sample_period_s=0.5))
    samples = sampler.sample_segment("unused", 1, 2)
    assert len(samples) == 2 and samples[0].boxes == (box,)
    assert samples[0].warnings == ("broken", "fallback_used")
    with pytest.raises(DetectorUnavailable):
        FaceSampler(Broken(), None, EffectsSettings()).sample_segment("unused", 0, 1)
    with pytest.raises(ValueError, match="invalid_segment"):
        sampler.sample_segment("unused", 2, 1)
    monkeypatch.setattr(Capture, "read", lambda _: (False, None))
    with pytest.raises(OSError, match="cannot_decode"):
        sampler.sample_segment("unused", 0, 1)
    monkeypatch.setattr(Capture, "isOpened", lambda _: False)
    with pytest.raises(OSError, match="cannot_open"):
        sampler.sample_segment("unused", 0, 1)
