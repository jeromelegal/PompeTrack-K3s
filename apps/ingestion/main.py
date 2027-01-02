from fastapi import FastAPI, UploadFile, File, Body, Depends, Form, Query, HTTPException, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from datetime import datetime, timezone
import json
import uuid
import logging
from libs.security import require_scopes, require_scopes_any, require_scopes_light
from utils.api_minio import upload_file, get_object_json, bucket_create, bucket_list_objects, move_object, get_raw_object, object_delete

# Configuration
logger = logging.getLogger("api-ingestion")
logging.basicConfig(level=logging.INFO)

BUCKET_RAW_IPHONE            = "raw-iphone"
BUCKET_RAW_MANUAL            = "raw-manual"
BUCKET_RAW_SPIROMETER        = "raw-spirometer"
BUCKET_RAW_DIARY             = "raw-diary"
BUCKET_PROCESSED_FHIR        = "processed-fhir"
BUCKET_PROCESSED_DF          = "processed-df"
BUCKET_SQLITE_RAW_SPIROMETER = "raw-db-spirometer"
BUCKET_RAW_STRENGTH          = "raw-strength"
BUCKET_RAW_MEDICATION        = "raw-medication"
BUCKET_RAW_MENTAL_HEALTH     = "raw-mental-health"
BUCKET_RAW_WMEDF             = "raw-wmedf"
SQLITE_HEADER                = b"SQLite format 3\x00"

app = FastAPI(title="Health Ingest")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Function date now
def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@app.get("/")
def root():
    return {"message": "API-Ingestion ready."}

@app.get("/healthz")
async def healthz():
    return {"status": "ok", "time": now_iso()}

# Helper json ingest function
def _ingest_json(payload: dict, bucket: str, device: dict):
    if not payload:
        raise HTTPException(status_code=400, detail="empty payload")
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    response = upload_file(data, bucket, object_name=None)
    if not response.get("ok"):
        raise HTTPException(status_code=500, detail=response.get("error", "upload failed"))
    return {"status": "ok", "bytes": len(data), "device": device.get("device")}

# Helper sqlite ingest function
def _ingest_sqlite(data: bytes, bucket: str, device: dict, object_name: str | None = None):
    if not data:
        raise HTTPException(status_code=400, detail="empty payload")
    if len(data) < 16 or data[:16] != SQLITE_HEADER:
        raise HTTPException(status_code=400, detail="not a valid SQLite3 database file")
    response = upload_file(data, bucket, object_name=object_name)
    if not response.get("ok"):
        raise HTTPException(status_code=500, detail=response.get("error", "upload failed"))
    return {"status": "ok", "bytes": len(data), "device": device.get("device")}

# Helper bytes ingest function
def _ingest_bytes(data: bytes, bucket: str, device: dict, object_name: str | None = None):
    if not data:
        raise HTTPException(status_code=400, detail="empty payload")
    response = upload_file(data, bucket, object_name=object_name)
    if not response.get("ok"):
        raise HTTPException(status_code=500, detail=response.get("error", "upload failed"))
    return {"status": "ok", "bytes": len(data), "device": device.get("device")}

# Endpoint iPhone
@app.post("/ingest/iphone")
async def ingest_iphone(
    payload: dict = Body(...),
    device: dict = Depends(require_scopes(["ingest:iphone"])),
):
    return _ingest_json(payload, BUCKET_RAW_IPHONE, device)

# Endpoint iPhone for API
@app.post("/ingest/iphone_api")
async def ingest_iphone_api(
    payload: dict = Body(...),
    device: dict = Depends(require_scopes_light(["ingest:iphone"])),
):
    return _ingest_json(payload, BUCKET_RAW_IPHONE, device)

# Endpoint Manual
@app.post("/ingest/manual")
async def ingest_manual(
    payload: dict = Body(...),
    device: dict = Depends(require_scopes(["ingest:manual"])),
):
    return _ingest_json(payload, BUCKET_RAW_MANUAL, device)

# Endpoint Strength
@app.post("/ingest/strength")
async def ingest_strenght(
    payload: dict = Body(...),
    device: dict = Depends(require_scopes_light(["ingest:strength"])),
):
    return _ingest_json(payload, BUCKET_RAW_STRENGTH, device)

# Endpoint Spirometer
@app.post("/ingest/spirometer")
async def ingest_spirometer(
    payload: dict = Body(...),
    device: dict = Depends(require_scopes(["ingest:spirometer"])),
):
    return _ingest_json(payload, BUCKET_RAW_SPIROMETER, device)

# Endpoint Medication
@app.post("/ingest/medication")
async def ingest_medication(
    payload: dict = Body(...),
    device: dict = Depends(require_scopes(["ingest:medication"])),
):
    return _ingest_json(payload, BUCKET_RAW_MEDICATION, device)

# Endpoint Diary
@app.post("/ingest/diary")
async def ingest_diary(
    payload: dict = Body(...),
    device: dict = Depends(require_scopes_light(["ingest:diary"])),
):
    return _ingest_json(payload, BUCKET_RAW_DIARY, device)

# Endpoint Mental-Health
@app.post("/ingest/mental-health")
async def ingest_mental_health(
    payload: dict = Body(...),
    device: dict = Depends(require_scopes(["ingest:mental-health"])),
):
    return _ingest_json(payload, BUCKET_RAW_MENTAL_HEALTH, device)

# Endpoint SQLite
@app.post("/ingest/sqlite")
async def ingest_sqlite(
    file: UploadFile = File(...),
    device: dict = Depends(require_scopes(["ingest:sqlite"])),
):
    if not file.filename:
        raise HTTPException(status_code=400, detail="missing filename")
    if not file.filename.lower().endswith(".db"):
        raise HTTPException(status_code=400, detail="file must be a .db")
    data = await file.read()
    return _ingest_sqlite(data, BUCKET_SQLITE_RAW_SPIROMETER, device, object_name=file.filename)

# Endpoint WMEDF
@app.post("/ingest/wmedf")
async def ingest_wmedf(
    file: UploadFile = File(...),
    device: dict = Depends(require_scopes(["ingest:wmedf"])),
):
    if not file.filename:
        raise HTTPException(status_code=400, detail="missing filename")
    data = await file.read()
    return _ingest_bytes(data, BUCKET_RAW_WMEDF, device, object_name=file.filename)

# Endpoint FHIR
@app.post("/ingest/fhir")
async def ingest_fhir(
    payload: dict = Body(...),
    device: dict = Depends(require_scopes(["ingest:fhir"])),
):
    return _ingest_json(payload, BUCKET_PROCESSED_FHIR, device)

# Endpoint Generic
@app.post("/ingest/generic/{bucket}")
async def ingest_generic(
    bucket: str,
    file: UploadFile = File(...),
    metadata: str | None = Form(None),
    object_name: str | None = Query(None),
    device: dict = Depends(require_scopes_any(["ingest:generic", "wmedf:fhir"])),
):
    try:
        if "wmedf:fhir" in device.get("scopes", []) and bucket != BUCKET_PROCESSED_FHIR:
            raise HTTPException(status_code=403, detail="WMEDF FHIR client may only upload to processed-fhir")
        key = object_name or file.filename or str(uuid.uuid4())
        if "wmedf:fhir" in device.get("scopes", []) and (
            not key.startswith("wmedf-decoded-") or not key.lower().endswith(".zip")
        ):
            raise HTTPException(status_code=403, detail="WMEDF FHIR client may only upload decoded WMEDF ZIPs")

        meta_dict = None
        if metadata:
            try:
                meta_dict = json.loads(metadata)
                if not isinstance(meta_dict, dict):
                    raise ValueError
                meta_dict = {str(k): str(v) for k, v in meta_dict.items()}
            except Exception:
                raise HTTPException(status_code=400, detail="invalid metadata JSON")

        # UploadFile is spooled to disk by Starlette. Pass the file object to
        # boto3's multipart uploader so large decoded WMEDF archives do not
        # need to be copied into the ingestion process memory.
        file.file.seek(0)
        response = await run_in_threadpool(
            upload_file,
            file.file,
            bucket=bucket,
            object_name=key,
            metadata=meta_dict,
        )
        if not response.get("ok"):
            raise HTTPException(status_code=500, detail=response.get("error", "upload failed"))

        return {
            "status": "ok",
            "size": getattr(file, "size", None),
            "device": device.get("device"),
            "filename": key,
            "metadata": meta_dict,
        }
    except HTTPException:
        raise
    except Exception:
        logger.exception("ingest_generic error")
        raise HTTPException(status_code=500, detail="internal error")

@app.post("/ingest/dataframe")
async def ingest_dataframe(
    file: UploadFile = File(...),
    device: dict = Depends(require_scopes(["ingest:df"])),
):
    data = await file.read()
    object_name = str(uuid.uuid4())
    response = upload_file(data, bucket=BUCKET_PROCESSED_DF, object_name=object_name)
    if not response.get("ok"):
        raise HTTPException(status_code=500, detail=response.get("error", "upload failed"))
    return {
        "status": "ok",
        "size": len(data),
        "device": device.get("device"),
        "filename": object_name,
    }

# Endpoint download object
@app.get("/download/{bucket}/{object_name}")
async def download_object(
    bucket: str,
    object_name: str,
    device: dict = Depends(require_scopes_any(["download:object", "wmedf:fhir"])),
):
    if "wmedf:fhir" in device.get("scopes", []) and bucket != BUCKET_RAW_WMEDF:
        raise HTTPException(status_code=403, detail="WMEDF FHIR client may only download raw-wmedf")
    return get_raw_object(bucket, object_name)

# Endpoint download json
@app.get("/object/json/{bucket}/{object_name}")
async def get_json_object(
    bucket: str,
    object_name: str,
    device: dict = Depends(require_scopes(["download:json"])),
):
    try:
        return get_object_json(bucket, object_name)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))

# Endpoint create bucket
@app.post("/bucket/create/{bucket}")
async def bucket_creation(
    bucket: str,
    device: dict = Depends(require_scopes(["bucket:create"])),
):
    if not bucket_create(bucket_name=bucket):
        raise HTTPException(status_code=500, detail="bucket creation failed")
    return {"status": "ok", "device": device.get("device"), "bucket_name": bucket}

# Endpoint list objects
@app.get("/bucket/object-list/{bucket}")
async def bucket_object_list(
    bucket: str,
    prefix: str | None = Query(None),
    device: dict = Depends(require_scopes_any(["object:list", "wmedf:fhir"])),
):
    if "wmedf:fhir" in device.get("scopes", []):
        if bucket not in {BUCKET_RAW_WMEDF, BUCKET_PROCESSED_FHIR}:
            raise HTTPException(status_code=403, detail="WMEDF FHIR client may only list WMEDF buckets")
        if bucket == BUCKET_PROCESSED_FHIR and prefix != "wmedf-decoded-":
            raise HTTPException(status_code=403, detail="WMEDF FHIR client may only list decoded WMEDF exports")
    return bucket_list_objects(bucket, prefix=prefix)

# Endpoint move object
@app.post("/object/move/{object_name}/{source_bucket}/{destination_bucket}")
async def move_object_endpoint(
    object_name: str,
    source_bucket: str,
    destination_bucket: str,
    device: dict = Depends(require_scopes_any(["object:move", "wmedf:fhir"])),
):
    if "wmedf:fhir" in device.get("scopes", []) and (
        source_bucket != BUCKET_RAW_WMEDF or destination_bucket != BUCKET_PROCESSED_FHIR
    ):
        raise HTTPException(status_code=403, detail="WMEDF FHIR client may only move raw-wmedf to processed-fhir")
    if not move_object(object_name, source_bucket, destination_bucket):
        raise HTTPException(status_code=500, detail="move failed")
    return {"status": "ok"}

# Endpoint delete object
@app.post("/object/delete/{bucket_name}/{object_name}")
async def delete_object_endpoint(
    bucket_name: str,
    object_name: str,
    device: dict = Depends(require_scopes(["object:delete"])),
):
    if not object_delete(object_name, bucket_name):
        raise HTTPException(status_code=500, detail="delete failed")
    return {"status": "ok"}
