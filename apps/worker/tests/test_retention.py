from pathlib import Path

from app.pipeline import retention


def _attempt(tmp_path: Path) -> Path:
    workdir = tmp_path / "work" / "job-1" / "token-1"
    (workdir / "map_frames").mkdir(parents=True)
    (workdir / "source.mp4").write_bytes(b"x" * 1024)
    (workdir / "heatmap.json").write_text("{}")
    (workdir / "map_frames" / "f0.jpg").write_bytes(b"jpg")
    (workdir / "clip_0.mp4").write_bytes(b"rendered, already uploaded")
    return workdir


def test_terminal_cleanup_removes_source_and_workdir(tmp_path):
    workdir = _attempt(tmp_path)
    report = retention.finalize_attempt_files(
        str(workdir), job_id="job-1", token="token-1", keep_sources=False,
        kept_root=tmp_path / "kept",
    )
    assert report.errors == []
    assert report.removed_workdir and not workdir.exists()
    assert report.removed_job_dir and not workdir.parent.exists()
    assert not (tmp_path / "kept").exists()
    assert (tmp_path / "work").exists()


def test_keep_sources_moves_only_the_source_aside(tmp_path):
    workdir = _attempt(tmp_path)
    report = retention.finalize_attempt_files(
        str(workdir), job_id="job-1", token="token-1", keep_sources=True,
        kept_root=tmp_path / "kept",
    )
    kept = tmp_path / "kept" / "job-1" / "token-1" / "source.mp4"
    assert report.kept_sources == [str(kept)]
    assert kept.read_bytes() == b"x" * 1024
    assert not workdir.exists()
    assert sorted(p.name for p in kept.parent.iterdir()) == ["source.mp4"]


def test_another_attempt_keeps_the_job_folder(tmp_path):
    workdir = _attempt(tmp_path)
    other = workdir.parent / "token-0"
    other.mkdir()
    report = retention.finalize_attempt_files(
        str(workdir), job_id="job-1", token="token-1", keep_sources=False,
        kept_root=tmp_path / "kept",
    )
    assert report.errors == [] and not report.removed_job_dir
    assert other.exists() and not workdir.exists()


def test_cleanup_failures_are_reported_not_swallowed(tmp_path, monkeypatch, capsys):
    workdir = _attempt(tmp_path)

    def refuse(path, onexc=None, onerror=None):
        handler = onexc or onerror
        error = PermissionError("read-only volume")
        handler(None, str(Path(path) / "source.mp4"), error if onexc else (None, error, None))

    monkeypatch.setattr(retention.shutil, "rmtree", refuse)
    report = retention.finalize_attempt_files(
        str(workdir), job_id="job-1", token="token-1", keep_sources=False,
        kept_root=tmp_path / "kept",
    )
    assert report.errors[0] == "remove:source.mp4:PermissionError"
    assert not report.removed_workdir
    assert "pipeline.retention_incomplete" in capsys.readouterr().out


def test_missing_workdir_is_not_an_error(tmp_path):
    report = retention.finalize_attempt_files(
        str(tmp_path / "work" / "job-9" / "token-9"), job_id="job-9", token="token-9",
        keep_sources=True, kept_root=tmp_path / "kept",
    )
    assert report.errors == [] and report.kept_sources == []


def test_kept_root_defaults_under_the_worker_tmp_dir(tmp_path):
    assert retention.kept_sources_root(
        worker_tmp_dir=str(tmp_path), kept_sources_dir=""
    ) == tmp_path / "kept-sources"
    assert retention.kept_sources_root(
        worker_tmp_dir=str(tmp_path), kept_sources_dir="/srv/keep"
    ) == Path("/srv/keep")
