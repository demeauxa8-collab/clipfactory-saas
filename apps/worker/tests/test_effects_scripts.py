import importlib.util
from pathlib import Path

import pytest
from PIL import Image
from pydantic import ValidationError

from app.pipeline.effects.faces import DetectorUnavailable, FaceBox
from app.pipeline.effects.settings import EffectsSettings


def load_script(name):
    path = Path(__file__).resolve().parents[1] / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_benchmark_counts_true_false_and_unavailable_detectors(tmp_path, monkeypatch):
    pytest.importorskip("numpy")
    script = load_script("effects_face_benchmark")

    class Detector:
        def __init__(self, name, settings):
            if name == "vision":
                raise DetectorUnavailable("native_failure")

        def detect(self, rgb):
            return (FaceBox(0.2, 0.2, 0.3, 0.3), FaceBox(0.7, 0.5, 0.1, 0.2))

    monkeypatch.setattr(script, "LocalFaceDetector", Detector)
    image = tmp_path / "frame.png"
    Image.new("RGB", (640, 360)).save(image)
    annotations = {
        "images": [
            {
                "id": "one",
                "image": str(image),
                "boxes": [{"x": 0.2, "y": 0.2, "width": 0.3, "height": 0.3}],
            }
        ]
    }
    result = script.benchmark(annotations, EffectsSettings(), repeats=2)
    for name in ("yunet", "mediapipe"):
        assert result["detectors"][name]["tp"] == 1
        assert result["detectors"][name]["fp"] == 1
        assert result["detectors"][name]["precision"] == 0.5
    assert "unavailable" in result["detectors"]["vision"]
    with pytest.raises(ValueError):
        script.benchmark({}, EffectsSettings())
    with pytest.raises(ValueError):
        script.benchmark(annotations, EffectsSettings(), 0)


def test_lab_rejects_bad_manifests_before_accessing_media(tmp_path):
    script = load_script("effects_lab")
    with pytest.raises(ValueError, match="six_distinct"):
        script.run_lab([], EffectsSettings(), tmp_path / "review", tmp_path / "artifacts", None, 1)
    manifest = [{"id": str(i)} for i in range(6)]
    manifest[0]["id"] = "../outside"
    with pytest.raises(ValueError, match="unsafe_clip_id"):
        script.run_lab(
            manifest, EffectsSettings(), tmp_path / "review", tmp_path / "artifacts", None, 1
        )
    manifest[0]["id"] = "safe"
    with pytest.raises(ValueError, match="outside_blind"):
        script.run_lab(manifest, EffectsSettings(), tmp_path, tmp_path / "private", None, 1)


def test_readability_settings_enforce_contrast_and_font_metrics():
    assert EffectsSettings().font_family
    for kwargs in [
        dict(caption_active="#000000"),
        dict(hook_background="#FFFFFF", hook_foreground="#EEEEEE"),
        dict(caption_size=60, caption_min_size=90),
        dict(font_family="bad\nname"),
    ]:
        with pytest.raises(ValidationError):
            EffectsSettings(**kwargs)
