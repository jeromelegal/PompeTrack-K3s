from __future__ import annotations

import asyncio
import os
import shutil
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from .decoder import WMEDFError
from .exporter import VERSION, create_session_archive

SERVICE_NAME = "worker-wmedf"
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
    """Internal signal used by the streaming request-size guard."""


class RequestBodyLimitMiddleware:
    """Reject oversized requests before multipart upload parsing completes."""

    def __init__(self, app, max_bytes: int):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = {key.lower(): value for key, value in scope.get("headers", [])}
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
                # Malformed Content-Length is left to the ASGI/HTTP server.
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
    if not temporary_directory.is_dir() or not os.access(
        temporary_directory, os.W_OK | os.X_OK
    ):
        raise HTTPException(status_code=503, detail="Temporary workspace is not writable")
    return {"status": "ready", "service": SERVICE_NAME, "version": VERSION}


async def _save_upload(
    upload: UploadFile,
    destination: Path,
    max_bytes: int,
    expected_suffix: str,
) -> int:
    filename = upload.filename or ""
    if not filename or Path(filename.replace("\\", "/")).suffix.lower() != expected_suffix:
        raise HTTPException(
            status_code=400,
            detail=f"Uploaded file must have the {expected_suffix} extension",
        )

    if upload.size is not None and upload.size > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"{expected_suffix} upload exceeds the {max_bytes}-byte limit",
        )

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
    work_dir = Path(tempfile.mkdtemp(prefix="worker-wmedf-"))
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
                await _save_upload(
                    statistic_proto, paths["statistic_proto"], MAX_STATISTIC_BYTES, ".proto"
                )

            archive_path = await run_in_threadpool(
                create_session_archive,
                paths["wmedf"],
                paths["events"],
                paths["therapy_log"],
                paths["statistic_proto"],
                work_dir,
                wmedf.filename or "uploaded-session.wmedf",
                events_filename=events.filename if events is not None else None,
                therapy_log_filename=therapy_log.filename if therapy_log is not None else None,
                statistic_filename=statistic_proto.filename if statistic_proto is not None else None,
            )

        return FileResponse(
            path=archive_path,
            media_type="application/zip",
            filename="worker-wmedf-decoded.zip",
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
