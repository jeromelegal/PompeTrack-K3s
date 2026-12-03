from __future__ import annotations

from io import BytesIO
from pathlib import Path
import zipfile

import pandas as pd
from fastapi.testclient import TestClient

from wmedf.api import app
from tests.helpers import write_synthetic_wmedf


def test_api_health_and_decode_endpoint(tmp_path: Path, monkeypatch):
    def deterministic_parquet_stub(frame, path, index=False, **kwargs):
        payload = frame.to_csv(index=index).encode("utf-8")
        Path(path).write_bytes(b"TEST-ONLY-PARQUET-STUB\n" + payload)

    monkeypatch.setattr(pd.DataFrame, "to_parquet", deterministic_parquet_stub)
    source = write_synthetic_wmedf(tmp_path / "sample.wmedf")
    events = (
        b'<Events><start time="+0000:00:00.000" />'
        b'<RespEvent id="101" Strength="1" event="begin" time="1.0" />'
        b'<RespEvent id="101" Strength="1" event="end" time="2.0" />'
        b'</Events>'
    )

    with TestClient(app) as client:
        health = client.get("/health")
        ready = client.get("/readyz")
        response = client.post(
            "/v1/decode",
            files={
                "wmedf": ("sample.wmedf", source.read_bytes(), "application/octet-stream"),
                "events": ("sample.xml", events, "application/xml"),
            },
        )

    assert health.status_code == 200
    assert health.json()["version"] == "0.3.0"
    assert ready.status_code == 200
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"

    with zipfile.ZipFile(BytesIO(response.content)) as archive:
        names = set(archive.namelist())
        assert "signals.csv" in names
        assert "signals.parquet" in names
        assert "native/signals_native_10hz.parquet" in names
        assert "native/signals_native_1hz.parquet" in names
        assert "aligned/signals_aligned_10hz.parquet" in names
        assert "events.json" in names
        assert "events.csv" in names
        assert "manifest.json" in names
        assert archive.testzip() is None
