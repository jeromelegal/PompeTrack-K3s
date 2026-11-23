from __future__ import annotations

import asyncio
import json
import os
import shutil
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from .decoder import (
    WMEDFError,
    decode_signals,
    parse_events,
    session_metadata,
    signals_to_frame,
    summarize,
    summarize_events,
)
from .statistic import (
    decode_statistic,
    validate_breath_cycle_histograms,
    validate_statistic_event_counts,
)

VERSION = "0.2.1"
SERVICE_NAME = "pomptrack-wmedf"
CHUNK_SIZE = 1024 * 1024


def _positive_env_int(name: str, default: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
        return value if value > 0 else default
    except (TypeError, ValueError):
        return default


MAX_REQUEST_BYTES = _positive_env_int("WMEDF_MAX_REQUEST_BYTES", 384 * 1024 * 1024)
MAX_WMEDF_BYTES = _positive_env_int("WMEDF_MAX_WMEDF_BYTES", 256 * 1024 * 1024)
MAX_XML_BYTES = _positive_env_int("WMEDF_MAX_XML_BYTES", 16 * 1024 * 1024)
MAX_LOG_BYTES = _positive_env_int("WMEDF_MAX_LOG_BYTES", 16 * 1024 * 1024)
MAX_STATISTIC_BYTES = _positive_env_int("WMEDF_MAX_STATISTIC_BYTES", 64 * 1024 * 1024)
MAX_CONCURRENT_DECODES = _positive_env_int("WMEDF_MAX_CONCURRENT_DECODES", 1)


class RequestBodyTooLarge(Exception):
    pass


class RequestBodyLimitMiddleware:
    """Reject oversized requests before FastAPI parses multipart uploads."""

    def __init__(self, app, max_bytes: int):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = {k.lower(): v for k, v in scope.get("headers", [])}
        raw_length = headers.get(b"content-length")
        if raw_length:
            try:
                if int(raw_length) > self.max_bytes:
                    response = JSONResponse(
                        status_code=413,
                        content={"detail": f"Request exceeds the {self.max_bytes}-byte limit"},
                    )
                    await response(scope, receive, send)
                    return
            except ValueError:
                pass

        received = 0
        response_started = False

        async def limited_receive():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise RequestBodyTooLarge
            return message

        async def tracked_send(message):
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracked_send)
        except RequestBodyTooLarge:
            if not response_started:
                response = JSONResponse(
                    status_code=413,
                    content={"detail": f"Request exceeds the {self.max_bytes}-byte limit"},
                )
                await response(scope, receive, send)


app = FastAPI(
    title="Pomptrack WMEDF Decoder",
    version=VERSION,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
app.add_middleware(RequestBodyLimitMiddleware, max_bytes=MAX_REQUEST_BYTES)
_decode_semaphore = asyncio.Semaphore(MAX_CONCURRENT_DECODES)


@app.get("/health", include_in_schema=False)
def health():
    return {"status": "ok", "service": SERVICE_NAME, "version": VERSION}


@app.get("/readyz", include_in_schema=False)
def ready():
    temporary_directory = Path(tempfile.gettempdir())
    if not temporary_directory.is_dir() or not os.access(temporary_directory, os.W_OK | os.X_OK):
        raise HTTPException(status_code=503, detail="Temporary workspace is not writable")
    return {"status": "ready", "service": SERVICE_NAME, "version": VERSION}


async def _save_upload(upload: UploadFile, destination: Path, max_bytes: int, expected_suffix: str) -> int:
    filename = upload.filename or ""
    if not filename or Path(filename).suffix.lower() != expected_suffix:
        raise HTTPException(status_code=400, detail=f"Uploaded file must have the {expected_suffix} extension")

    if upload.size is not None and upload.size > max_bytes:
        raise HTTPException(status_code=413, detail=f"{expected_suffix} upload exceeds the {max_bytes}-byte limit")

    written = 0
    with destination.open("wb") as output:
        while chunk := await upload.read(CHUNK_SIZE):
            written += len(chunk)
            if written > max_bytes:
                raise HTTPException(
                    status_code=413,
                    detail=f"{expected_suffix} upload exceeds the {max_bytes}-byte limit",
                )
            output.write(chunk)
    if written == 0:
        raise HTTPException(status_code=400, detail=f"Uploaded {expected_suffix} file is empty")
    return written


def _write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")


def _create_session_archive(
    wmedf_path: Path,
    events_path: Path | None,
    therapy_log_path: Path | None,
    statistic_path: Path | None,
    work_dir: Path,
    signal_filename: str,
) -> Path:
    """Decode one session into a self-contained ZIP in the request temp directory."""
    output_dir = work_dir / "export"
    output_dir.mkdir(parents=True, exist_ok=True)

    header, signals = decode_signals(wmedf_path)
    metadata = session_metadata(
        header,
        events_path=events_path,
        therapy_log_path=therapy_log_path,
        signal_filename=Path(signal_filename).name,
    )
    result = {
        "header": header.to_dict(),
        "summary": summarize(header, signals, metadata),
    }
    generated: list[str] = []

    _write_json(output_dir / "header.json", result["header"])
    generated.append("header.json")

    frame = signals_to_frame(header, signals)
    signals_csv = output_dir / "signals.csv"
    frame.to_csv(signals_csv, index=False)
    generated.append("signals.csv")

    # PyArrow is a runtime dependency. Keep CSV available as a portable fallback
    # if a downstream Python environment has been built without that optional backend.
    try:
        frame.to_parquet(output_dir / "signals.parquet", index=False)
        generated.append("signals.parquet")
    except (ImportError, ModuleNotFoundError):
        pass

    statistic = None
    if statistic_path is not None:
        statistic = decode_statistic(statistic_path)
        result["statistic_proto"] = statistic
        result["summary"]["statistic_proto"] = {
            key: value
            for key, value in statistic.items()
            if key not in ("records", "configuration_json")
        }
        result["summary"]["breath_cycle_validation"] = validate_breath_cycle_histograms(
            statistic,
            signals,
            header.start_datetime,
            result["summary"]["duration_seconds"],
        )
        _write_json(output_dir / "statistic.json", statistic)
        generated.append("statistic.json")

    if events_path is not None:
        events = parse_events(events_path, header.start_datetime)
        result["events"] = events
        result["summary"]["event_summary"] = summarize_events(
            events,
            result["summary"]["duration_seconds"],
        )
        if statistic is not None:
            result["summary"]["protobuf_event_validation"] = validate_statistic_event_counts(
                statistic,
                events,
                header.start_datetime,
                result["summary"]["duration_seconds"],
            )
        _write_json(output_dir / "events.json", events)
        pd.DataFrame(events).to_csv(output_dir / "events.csv", index=False)
        generated.extend(["events.json", "events.csv"])

    _write_json(output_dir / "summary.json", result)
    generated.append("summary.json")

    archive_entries = generated + ["manifest.json", "README.txt"]
    manifest = {
        "service": SERVICE_NAME,
        "version": VERSION,
        "format": "pomptrack-wmedf-session-export",
        "files": archive_entries,
        "source_uploads": {
            "wmedf": True,
            "events_xml": events_path is not None,
            "therapy_log": therapy_log_path is not None,
            "statistic_proto": statistic_path is not None,
        },
        "notes": [
            "This archive contains decoded source data, not a clinical diagnosis.",
            "header.json retains the patient and recording fields present in the source WMEDF; treat the archive as sensitive health data.",
            "Histogram class bounds and some statistical semantics remain empirical or unresolved; see summary.json.",
        ],
    }
    _write_json(output_dir / "manifest.json", manifest)
    generated.append("manifest.json")
    (output_dir / "README.txt").write_text(
        "Pomptrack WMEDF decoded session\n"
        "================================\n\n"
        "header.json       WMEDF header and signal definitions\n"
        "summary.json      Session summary, event and validation results\n"
        "signals.csv       Decoded signal samples\n"
        "signals.parquet   Same signal samples in Parquet format, when available\n"
        "events.csv        Decoded XML events, when supplied\n"
        "events.json       Decoded XML events, when supplied\n"
        "statistic.json    Decoded vendor Protobuf statistics, when supplied\n"
        "manifest.json     Archive contents and source-file presence\n\n"
        "header.json retains patient/recording fields from the source WMEDF. Treat this archive as sensitive health data.\n"
        "This software is a data extraction and validation tool, not a medical device.\n",
        encoding="utf-8",
    )
    generated.append("README.txt")

    archive_path = work_dir / "pomptrack-wmedf-decoded.zip"
    with zipfile.ZipFile(
        archive_path,
        mode="w",
        compression=zipfile.ZIP_DEFLATED,
        compresslevel=3,
    ) as archive:
        for name in generated:
            archive.write(output_dir / name, arcname=name)

    return archive_path


def _cleanup_work_dir(path: str) -> None:
    shutil.rmtree(path, ignore_errors=True)


@app.post(
    "/v1/decode",
    response_class=FileResponse,
    responses={
        200: {"content": {"application/zip": {"schema": {"type": "string", "format": "binary"}}}},
        400: {"description": "Invalid upload"},
        413: {"description": "Upload too large"},
        422: {"description": "WMEDF, XML or Protobuf decoding error"},
    },
)
async def decode(
    wmedf: UploadFile = File(...),
    events: UploadFile | None = File(default=None),
    therapy_log: UploadFile | None = File(default=None),
    statistic_proto: UploadFile | None = File(default=None),
):
    work_dir = Path(tempfile.mkdtemp(prefix="pomptrack-wmedf-"))
    paths: dict[str, Path | None] = {
        "wmedf": work_dir / "session.wmedf",
        "events": work_dir / "events.xml" if events is not None else None,
        "therapy_log": work_dir / "therapy.log" if therapy_log is not None else None,
        "statistic_proto": work_dir / "statistic.proto" if statistic_proto is not None else None,
    }

    try:
        async with _decode_semaphore:
            await _save_upload(wmedf, paths["wmedf"], MAX_WMEDF_BYTES, ".wmedf")
            if events is not None:
                await _save_upload(events, paths["events"], MAX_XML_BYTES, ".xml")
            if therapy_log is not None:
                await _save_upload(therapy_log, paths["therapy_log"], MAX_LOG_BYTES, ".log")
            if statistic_proto is not None:
                await _save_upload(statistic_proto, paths["statistic_proto"], MAX_STATISTIC_BYTES, ".proto")

            archive_path = await run_in_threadpool(
                _create_session_archive,
                paths["wmedf"],
                paths["events"],
                paths["therapy_log"],
                paths["statistic_proto"],
                work_dir,
                wmedf.filename or "uploaded-session.wmedf",
            )

        return FileResponse(
            path=archive_path,
            media_type="application/zip",
            filename="pomptrack-wmedf-decoded.zip",
            headers={
                "Cache-Control": "no-store, max-age=0",
                "Pragma": "no-cache",
                "X-Content-Type-Options": "nosniff",
            },
            background=BackgroundTask(_cleanup_work_dir, str(work_dir)),
        )
    except HTTPException:
        _cleanup_work_dir(str(work_dir))
        raise
    except (WMEDFError, ValueError, ET.ParseError) as exc:
        _cleanup_work_dir(str(work_dir))
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except BaseException:
        _cleanup_work_dir(str(work_dir))
        raise
    finally:
        await wmedf.close()
        if events is not None:
            await events.close()
        if therapy_log is not None:
            await therapy_log.close()
        if statistic_proto is not None:
            await statistic_proto.close()
