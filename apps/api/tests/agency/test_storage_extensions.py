import io
from types import SimpleNamespace

import pytest
from botocore.exceptions import ClientError

from app.services import storage


def test_remote_storage_operations(tmp_path, monkeypatch):
    calls = []

    class Remote:
        def upload_file(self, *args, **kwargs):
            calls.append(("upload", args, kwargs))

        def get_object(self, **kwargs):
            calls.append(("get", kwargs))
            return {"Body": io.BytesIO(b"video")}

        def delete_object(self, **kwargs):
            calls.append(("delete", kwargs))

    monkeypatch.setattr(
        storage,
        "get_settings",
        lambda: SimpleNamespace(storage_backend="r2", r2_bucket_clips="test"),
    )
    monkeypatch.setattr(storage, "_s3_client", lambda: Remote())
    storage.upload_file("input", "exports/sample.zip", "application/zip")
    assert storage.download_file("input", str(tmp_path / "output"), 10) == 5
    storage.delete_file("exports/sample.zip")
    assert calls[0][2]["ExtraArgs"]["ContentType"] == "application/zip"
    assert (tmp_path / "output").read_bytes() == b"video"


@pytest.mark.parametrize(
    ("code", "exception"), [("NoSuchKey", FileNotFoundError), ("AccessDenied", ClientError)]
)
def test_remote_storage_errors(tmp_path, monkeypatch, code, exception):
    class Remote:
        def get_object(self, **_kwargs):
            raise ClientError({"Error": {"Code": code}}, "GetObject")

    monkeypatch.setattr(
        storage,
        "get_settings",
        lambda: SimpleNamespace(storage_backend="r2", r2_bucket_clips="test"),
    )
    monkeypatch.setattr(storage, "_s3_client", lambda: Remote())
    with pytest.raises(exception):
        storage.download_file("missing", str(tmp_path / "output"), 10)
