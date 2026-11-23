from __future__ import annotations

import io
import json
import struct
import zipfile

from fastapi.testclient import TestClient

from wmedf.api import app


def _edf_field(value: str, width: int) -> bytes:
    return value.encode("ascii").ljust(width, b" ")[:width]


def _tiny_wmedf() -> bytes:
    fixed = b"".join(
        [
            _edf_field("0", 8),
            _edf_field("patient", 80),
            _edf_field("record", 80),
            _edf_field("02.11.26", 8),
            _edf_field("00.18.10", 8),
            _edf_field("768", 8),
            _edf_field("#s", 44),
            _edf_field("1", 8),
            _edf_field("1", 8),
            _edf_field("2", 4),
        ]
    )
    labels = [_edf_field("Flag", 16), _edf_field("Pressure", 16)]
    transducers = [_edf_field("", 80)] * 2
    units = [_edf_field("", 8), _edf_field("hPa", 8)]
    pmin = [_edf_field("0", 8), _edf_field("0", 8)]
    pmax = [_edf_field("1", 8), _edf_field("65", 8)]
    dmin = [_edf_field("0", 8), _edf_field("0", 8)]
    dmax = [_edf_field("1", 8), _edf_field("650", 8)]
    pre = [_edf_field("", 80)] * 2
    samples = [_edf_field("2", 8)] * 2
    reserved = [_edf_field("#1", 32), _edf_field("#2", 32)]
    signal_header = b"".join(labels + transducers + units + pmin + pmax + dmin + dmax + pre + samples + reserved)
    data = bytes([0, 1]) + struct.pack("<hh", 70, 170)
    return fixed + signal_header + data


client = TestClient(app)


def test_health_and_readiness_endpoints():
    health = client.get("/health")
    ready = client.get("/readyz")
    assert health.status_code == 200
    assert health.json()["version"] == "0.2.1"
    assert ready.status_code == 200
    assert ready.json()["status"] == "ready"


def test_decode_returns_zip_and_does_not_write_persistent_output(tmp_path, monkeypatch):
    import wmedf.api as api

    # Point system temporary storage at the test directory so we can verify cleanup.
    monkeypatch.setattr(api.tempfile, "tempdir", str(tmp_path))
    event_xml = b'''<desc>
      <RespEvent time="0" id="101" event="begin" Strength="1"/>
      <RespEvent time="1" id="101" event="end" Strength="1"/>
    </desc>'''
    therapy_log = b'''2026-11-02T00:18:10Z\tINFO\tEdf-Wrapper\tStarting storing EDF in file: /exports/session.wmedf
2026-11-02T00:18:12Z\tINFO\tEdf-Wrapper\tStop storing of EDF signals
'''

    response = client.post(
        "/v1/decode",
        files={
            "wmedf": ("session.wmedf", _tiny_wmedf(), "application/octet-stream"),
            "events": ("event_0001.xml", event_xml, "application/xml"),
            "therapy_log": ("therapy.log", therapy_log, "text/plain"),
        },
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/zip")
    assert response.headers["cache-control"] == "no-store, max-age=0"
    assert "pomptrack-wmedf-decoded.zip" in response.headers["content-disposition"]

    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = set(archive.namelist())
        assert {"header.json", "summary.json", "signals.csv", "events.json", "events.csv", "manifest.json", "README.txt"} <= names
        header = json.loads(archive.read("header.json"))
        summary = json.loads(archive.read("summary.json"))
        events = json.loads(archive.read("events.json"))
        manifest = json.loads(archive.read("manifest.json"))
        assert header["signal_count"] == 2
        assert summary["summary"]["duration_seconds"] == 1
        assert summary["summary"]["session_metadata"]["device_therapy_duration_seconds"] == 2
        assert len(events) == 1
        assert events[0]["event_id"] == "101"
        assert manifest["source_uploads"]["events_xml"] is True
        assert "manifest.json" in manifest["files"]
        assert "README.txt" in manifest["files"]

    # The request-scoped work folder is removed after the response is sent.
    assert list(tmp_path.iterdir()) == []


def test_decode_rejects_wrong_extension():
    response = client.post(
        "/v1/decode",
        files={"wmedf": ("not-a-wmedf.bin", _tiny_wmedf(), "application/octet-stream")},
    )
    assert response.status_code == 400


def test_decode_rejects_empty_wmedf():
    response = client.post(
        "/v1/decode",
        files={"wmedf": ("empty.wmedf", b"", "application/octet-stream")},
    )
    assert response.status_code == 400


def test_decode_enforces_per_file_limit(monkeypatch):
    import wmedf.api as api

    monkeypatch.setattr(api, "MAX_WMEDF_BYTES", 10)
    response = client.post(
        "/v1/decode",
        files={"wmedf": ("too-large.wmedf", _tiny_wmedf(), "application/octet-stream")},
    )
    assert response.status_code == 413


def test_request_body_limit_middleware_rejects_large_body():
    from fastapi import FastAPI, Request
    from starlette.testclient import TestClient as StarletteTestClient
    from wmedf.api import RequestBodyLimitMiddleware

    test_app = FastAPI()
    test_app.add_middleware(RequestBodyLimitMiddleware, max_bytes=5)

    @test_app.post("/body")
    async def read_body(request: Request):
        return {"length": len(await request.body())}

    response = StarletteTestClient(test_app).post("/body", content=b"123456")
    assert response.status_code == 413


def test_invalid_wmedf_returns_422():
    response = client.post(
        "/v1/decode",
        files={"wmedf": ("malformed.wmedf", b"not-an-edf-file", "application/octet-stream")},
    )
    assert response.status_code == 422
