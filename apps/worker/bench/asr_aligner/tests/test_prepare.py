from __future__ import annotations

import shutil
import subprocess

import pytest

from bench import Settings, _hash, _prepare, _read


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg required")
def test_prepare_real_mono_16khz_excerpts_and_refuse_overwrite(tmp_path):
    original = tmp_path / "synthetic.wav"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=16000:duration=301",
            str(original),
        ],
        check=True,
    )
    plan = {
        "sources": [
            {
                "id": f"synthetic_{i}",
                "language": "fr",
                "path": str(original),
                "start": 1,
                "seconds": 300,
            }
            for i in range(3)
        ]
    }
    settings = Settings(tmp_path)
    _prepare(plan, settings)
    manifest = _read(tmp_path / "manifest.json")
    assert len(manifest) == 3
    assert all(abs(s["duration"] - 300) < 0.1 for s in manifest)
    assert all(
        _hash(tmp_path / "audio" / (s["id"] + ".mp3")) == s["audio_sha256"] for s in manifest
    )
    with pytest.raises(FileExistsError):
        _prepare(plan, settings)


@pytest.mark.parametrize("count", [0, 2, 6])
def test_prepare_validates_corpus_size_before_writing(tmp_path, count):
    with pytest.raises(ValueError, match="three to five"):
        _prepare({"sources": [{}] * count}, Settings(tmp_path))
    assert not (tmp_path / "audio").exists()


def test_prepare_rejects_duplicate_sources(tmp_path):
    with pytest.raises(ValueError, match="duplicate"):
        _prepare({"sources": [{"id": "same"}] * 3}, Settings(tmp_path))
