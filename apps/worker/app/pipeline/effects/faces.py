"""Optional local detectors, normalized top-left boxes, explicit fallback and smoothing.

Models are supplied by the caller; importing this module never downloads anything.
The adapters keep native imports lazy so the rest of the worker needs no CV dependency.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Any, Protocol

from .settings import EffectsSettings


class DetectorUnavailable(RuntimeError):
    """A native dependency, model or inference request failed."""


@dataclass(frozen=True)
class FaceBox:
    x: float
    y: float
    width: float
    height: float
    confidence: float = 1.0

    def __post_init__(self) -> None:
        if not all(math.isfinite(v) for v in vars(self).values()):
            raise ValueError("nonfinite_face_box")
        if not (
            0 <= self.x < 1
            and 0 <= self.y < 1
            and self.width > 0
            and self.height > 0
            and self.x + self.width <= 1.000001
            and self.y + self.height <= 1.000001
            and 0 <= self.confidence <= 1
        ):
            raise ValueError("invalid_face_box")

    @property
    def center(self) -> tuple[float, float]:
        return self.x + self.width / 2, self.y + self.height / 2


def box_iou(a: FaceBox, b: FaceBox) -> float:
    area = max(0, min(a.x + a.width, b.x + b.width) - max(a.x, b.x)) * max(
        0, min(a.y + a.height, b.y + b.height) - max(a.y, b.y)
    )
    return area / (a.width * a.height + b.width * b.height - area)


def _clipped(x: float, y: float, w: float, h: float, score: float) -> FaceBox | None:
    right, bottom = min(1.0, x + w), min(1.0, y + h)
    x, y = max(0.0, x), max(0.0, y)
    if right <= x or bottom <= y:
        return None
    return FaceBox(x, y, right - x, bottom - y, min(1, max(0, score)))


class FaceDetector(Protocol):
    name: str

    def detect(self, rgb: Any) -> tuple[FaceBox, ...]: ...


class LocalFaceDetector:
    """One of YuNet/OpenCV, BlazeFace/MediaPipe or Apple Vision (CPU)."""

    def __init__(self, name: str, settings: EffectsSettings):
        self.name = name
        self.settings = settings
        try:
            if name == "yunet":
                if settings.yunet_model is None or not settings.yunet_model.is_file():
                    raise DetectorUnavailable("yunet_model_missing")
                import cv2

                self.native = cv2.FaceDetectorYN.create(
                    str(settings.yunet_model),
                    "",
                    (settings.detection_width,) * 2,
                    settings.detection_confidence,
                    0.3,
                    5000,
                )
            elif name == "mediapipe":
                if settings.mediapipe_model is None or not settings.mediapipe_model.is_file():
                    raise DetectorUnavailable("mediapipe_model_missing")
                import mediapipe as mp
                from mediapipe.tasks.python import vision

                self.native = vision.FaceDetector.create_from_options(
                    vision.FaceDetectorOptions(
                        base_options=mp.tasks.BaseOptions(
                            model_asset_path=str(settings.mediapipe_model),
                            delegate=mp.tasks.BaseOptions.Delegate.CPU,
                        ),
                        min_detection_confidence=settings.detection_confidence,
                    )
                )
            elif name == "vision":
                import Vision

                self.native = Vision
            else:
                raise ValueError("unknown_detector")
        except (ImportError, OSError, RuntimeError) as exc:
            raise DetectorUnavailable(f"{name}: {exc}") from exc

    def detect(self, rgb: Any) -> tuple[FaceBox, ...]:
        import cv2
        import numpy as np

        if rgb.ndim != 3 or rgb.shape[2] != 3 or rgb.dtype != np.uint8:
            raise ValueError("expected_uint8_rgb")
        height, width = rgb.shape[:2]
        if not height or not width:
            raise ValueError("empty_image")
        new_width = min(width, self.settings.detection_width)
        rgb = cv2.resize(rgb, (new_width, max(1, round(height * new_width / width))))
        height, width = rgb.shape[:2]
        boxes = []
        try:
            if self.name == "yunet":
                self.native.setInputSize((width, height))
                _, found = self.native.detect(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
                for row in () if found is None else found:
                    boxes.append(
                        _clipped(
                            float(row[0]) / width,
                            float(row[1]) / height,
                            float(row[2]) / width,
                            float(row[3]) / height,
                            float(row[-1]),
                        )
                    )
            elif self.name == "mediapipe":
                import mediapipe as mp

                found = self.native.detect(
                    mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb))
                )
                for item in found.detections:
                    b = item.bounding_box
                    boxes.append(
                        _clipped(
                            b.origin_x / width,
                            b.origin_y / height,
                            b.width / width,
                            b.height / height,
                            item.categories[0].score,
                        )
                    )
            else:
                import io

                import Foundation
                from PIL import Image

                stream = io.BytesIO()
                Image.fromarray(rgb).save(stream, format="PNG")
                data = Foundation.NSData.dataWithBytes_length_(stream.getvalue(), stream.tell())
                request = self.native.VNDetectFaceRectanglesRequest.alloc().init()
                request.setUsesCPUOnly_(True)
                handler = self.native.VNImageRequestHandler.alloc().initWithData_options_(data, {})
                success, error = handler.performRequests_error_([request], None)
                if not success:
                    raise DetectorUnavailable(f"vision_inference_failed:{error}")
                for observation in request.results() or ():
                    b = observation.boundingBox()
                    boxes.append(
                        _clipped(
                            b.origin.x,
                            1 - b.origin.y - b.size.height,
                            b.size.width,
                            b.size.height,
                            observation.confidence(),
                        )
                    )
        except (cv2.error, RuntimeError, OSError, ValueError) as exc:
            raise DetectorUnavailable(f"{self.name}: {exc}") from exc
        return tuple(
            sorted(
                (b for b in boxes if b is not None), key=lambda b: b.width * b.height, reverse=True
            )
        )


@dataclass(frozen=True)
class FaceSample:
    source_time_s: float
    boxes: tuple[FaceBox, ...]
    detector: str
    elapsed_ms: float = 0
    warnings: tuple[str, ...] = ()


class FaceSampler:
    """Caller owns detector lifetime. State resets for every sample_segment call."""

    def __init__(
        self, primary: FaceDetector, fallback: FaceDetector | None, settings: EffectsSettings
    ):
        self.primary, self.fallback, self.settings = primary, fallback, settings

    def sample_segment(self, source: str, start_s: float, end_s: float) -> tuple[FaceSample, ...]:
        import cv2

        if not (math.isfinite(start_s) and math.isfinite(end_s) and 0 <= start_s < end_s):
            raise ValueError("invalid_segment")
        capture = cv2.VideoCapture(source)
        if not capture.isOpened():
            raise OSError("cannot_open_source")
        samples = []
        try:
            count = math.ceil((end_s - start_s) / self.settings.sample_period_s)
            for i in range(count):
                timestamp = start_s + i * self.settings.sample_period_s
                capture.set(cv2.CAP_PROP_POS_MSEC, timestamp * 1000)
                ok, frame = capture.read()
                if not ok:
                    raise OSError(f"cannot_decode_frame:{timestamp}")
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                begun = time.perf_counter()
                warnings = []
                detector = self.primary.name
                try:
                    boxes = self.primary.detect(rgb)
                except DetectorUnavailable as exc:
                    if self.fallback is None:
                        raise
                    boxes = ()
                    warnings.append(str(exc))
                if not boxes and self.fallback is not None:
                    detector = self.fallback.name
                    boxes = self.fallback.detect(rgb)
                    warnings.append("fallback_used")
                samples.append(
                    FaceSample(
                        timestamp,
                        boxes,
                        detector,
                        (time.perf_counter() - begun) * 1000,
                        tuple(warnings),
                    )
                )
        finally:
            capture.release()
        return smooth_samples(tuple(samples), self.settings)


def smooth_samples(
    samples: tuple[FaceSample, ...], settings: EffectsSettings
) -> tuple[FaceSample, ...]:
    previous: tuple[FaceBox, ...] = ()
    previous_time = -math.inf
    result = []
    for sample in samples:
        if sample.source_time_s <= previous_time:
            raise ValueError("non_monotonic_samples")
        if sample.source_time_s - previous_time > settings.smoothing_reset_s:
            previous = ()
        remaining = list(previous)
        smoothed = []
        for box in sample.boxes:
            match = max(remaining, key=lambda old: box_iou(old, box), default=None)
            if match is not None and box_iou(match, box) >= settings.smoothing_min_iou:
                alpha = settings.smoothing_alpha
                smoothed.append(
                    FaceBox(
                        *[
                            alpha * getattr(box, key) + (1 - alpha) * getattr(match, key)
                            for key in ("x", "y", "width", "height")
                        ],
                        box.confidence,
                    )
                )
                remaining.remove(match)
            else:
                smoothed.append(box)
        previous = tuple(smoothed)
        previous_time = sample.source_time_s
        result.append(
            FaceSample(
                sample.source_time_s, previous, sample.detector, sample.elapsed_ms, sample.warnings
            )
        )
    return tuple(result)
