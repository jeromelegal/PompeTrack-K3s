from __future__ import annotations

from pathlib import Path

from libs import minio_requests


class FakeResponse:
    def raise_for_status(self):
        return None


def test_upload_streams_file_with_stable_object_name_and_metadata(tmp_path: Path, monkeypatch) -> None:
    source = tmp_path / "decoded.zip"
    source.write_bytes(b"decoded archive content")
    calls = []
    response = FakeResponse()
    monkeypatch.setattr(minio_requests, "_auth_headers", lambda scope, extra=None: {"Authorization": scope, **(extra or {})})
    monkeypatch.setattr(minio_requests.requests, "post", lambda *args, **kwargs: calls.append((args, kwargs)) or response)

    result = minio_requests.upload_object_into_bucket(
        str(source), "processed-fhir", filename="wmedf-decoded-test.zip",
        object_name="wmedf-decoded-test.zip", metadata={"source-zip-sha256": "a" * 64},
        scope="wmedf:fhir", timeout=600,
    )

    assert result is response
    args, kwargs = calls[0]
    assert args[0].endswith("/ingest/generic/processed-fhir")
    assert kwargs["params"] == {"object_name": "wmedf-decoded-test.zip"}
    assert kwargs["headers"]["Authorization"] == "wmedf:fhir"
    assert kwargs["headers"]["Content-Type"].startswith("multipart/form-data; boundary=")
    assert kwargs["timeout"] == 600


def test_object_listing_passes_optional_prefix(monkeypatch) -> None:
    calls = []
    response = FakeResponse()
    response.json = lambda: ["wmedf-decoded-one.zip"]
    monkeypatch.setattr(minio_requests, "_auth_headers", lambda scope: {"Authorization": scope})
    monkeypatch.setattr(minio_requests.requests, "get", lambda *args, **kwargs: calls.append((args, kwargs)) or response)

    result = minio_requests.get_object_list("processed-fhir", scope="wmedf:fhir", prefix="wmedf-decoded-")

    assert result == ["wmedf-decoded-one.zip"]
    assert calls[0][1]["params"] == {"prefix": "wmedf-decoded-"}
