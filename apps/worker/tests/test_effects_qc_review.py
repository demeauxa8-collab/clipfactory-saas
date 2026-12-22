import pytest

from app.pipeline.effects.qc import measure_face_containment, measure_word_boundaries
from app.pipeline.effects.review import write_blind_review


def test_qc_measures_violations_instead_of_assuming_success():
    edl = {
        "shots": [
            {
                "shot_id": "s",
                "source_in_ms": 0,
                "source_out_ms": 2000,
                "from_word_id": 0,
                "timeline_in_ms": 0,
                "framing": {"mode": "locked_face", "center_x": 0.5},
            }
        ]
    }
    words = [{"start": 0, "end": 1}, {"start": 1.5, "end": 2}]
    assert measure_word_boundaries(edl, words)["violations"] == []
    edl["shots"][0]["source_out_ms"] = 1800
    assert len(measure_word_boundaries(edl, words)["violations"]) == 1
    boxes = [[{"source_time_s": 0.5, "boxes": [{"x": 0.4, "y": 0.2, "width": 0.2, "height": 0.3}]}]]
    selections = [{"first_word": 0, "last_word": 1}]
    q = measure_face_containment(edl, selections, boxes, 16 / 9, [])
    assert q["checked_face_boxes"] == 1 and not q["violations"]
    boxes[0][0]["boxes"][0]["x"] = 0.1
    assert measure_face_containment(edl, selections, boxes, 16 / 9, [])["violations"]
    edl["shots"][0]["framing"]["mode"] = "fit_blur"
    assert not measure_face_containment(edl, selections, boxes, 16 / 9, [])["violations"]
    with pytest.raises(ValueError):
        measure_word_boundaries(edl, words, -1)
    with pytest.raises(ValueError):
        measure_face_containment(edl, selections, boxes, 0, [])


def test_review_requires_twelve_unique_local_files_and_escapes_payload(tmp_path):
    pairs = []
    for i in range(6):
        for suffix in ("a", "b"):
            (tmp_path / f"{i}{suffix}.mp4").write_bytes(b"local test")
        pairs.append({"id": str(i), "A": f"{i}a.mp4", "B": f"{i}b.mp4"})
    write_blind_review(pairs, tmp_path, "</script><img src=x>")
    html = (tmp_path / "index.html").read_text()
    assert "</script><img" not in html
    assert "new Blob" in html and "a.download='effects-ratings.json'" in html
    assert "state={schema_version:'1'" in html
    with pytest.raises(ValueError):
        write_blind_review(pairs[:5], tmp_path, "study")
    pairs[0]["A"] = "../0a.mp4"
    with pytest.raises(ValueError):
        write_blind_review(pairs, tmp_path, "study")
