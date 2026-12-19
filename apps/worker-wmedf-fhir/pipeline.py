from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
import threading
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests

from fhir_custom.device import device_details_from_xml, to_fhir_device
from fhir_custom.deviceusestatement import _build_raw_dict as build_dus_raw, to_fhir_deviceusestatement
from fhir_custom.documentreference import to_fhir_documentreference
from fhir_custom.observation import build_event_observations, build_summary_observations
from fhir_custom.provenance import build_provenance
from fhir_custom.terminology import build_code_systems
from libs.medplum_client import MedplumFHIRClient
from libs.minio_requests import (
    download_object_to_path,
    get_object_list,
    move_object,
    upload_object_into_bucket,
)
from utils.zip_utils import WmedfPackage, extract_wmedf_package, temp_root

logger = logging.getLogger("worker-wmedf-fhir")

BUCKET_RAW = os.getenv("WMEDF_BUCKET_RAW", "raw-wmedf")
BUCKET_PROCESSED = os.getenv("WMEDF_BUCKET_PROCESSED", "processed-fhir")
PATIENT_ID = os.getenv("MEDPLUM_PATIENT_ID") or os.getenv("PATIENT_ID", "")
CONFIGURED_DEVICE_ID = os.getenv("MEDPLUM_DEVICE_ID_VNI", "")
DECODER_URL = os.getenv(
    "WMEDF_DECODER_URL",
    "http://worker-wmedf.pompetrack-core.svc.cluster.local:8000/v1/decode",
)
MINIO_OBJECT_URL_TEMPLATE = os.getenv(
    "MINIO_OBJECT_URL_TEMPLATE",
    "http://ingestion/download/{bucket}/{object_name}",
)
WORKER_VERSION = os.getenv("WMEDF_FHIR_WORKER_VERSION", "0.1.0")
MAPPING_VERSION = os.getenv("WMEDF_FHIR_MAPPING_VERSION", "0.1.0")
MAX_SOURCE_ZIP_BYTES = int(os.getenv("WMEDF_SOURCE_ZIP_MAX_BYTES", str(512 * 1024 * 1024)))
MAX_DECODED_ZIP_BYTES = int(os.getenv("WMEDF_DECODED_ZIP_MAX_BYTES", str(1024 * 1024 * 1024)))

_pipeline_lock = threading.Lock()
_capabilities_checked = False
_terminology_published = False
_capabilities_lock = threading.Lock()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _listed_object_names(payload: Any) -> list[str]:
    if isinstance(payload, dict):
        payload = payload.get("objects")
    if not isinstance(payload, list):
        raise RuntimeError("La liste MinIO ne contient pas une liste d'objets")
    names = []
    for item in payload:
        if isinstance(item, str):
            name = item
        elif isinstance(item, dict):
            name = item.get("name") or item.get("object_name") or item.get("key")
        else:
            name = None
        if isinstance(name, str):
            names.append(name)
    return sorted(set(names))


def _object_names(payload: Any) -> list[str]:
    return [name for name in _listed_object_names(payload) if name.lower().endswith(".zip")]


def _save_decoded_zip(source: WmedfPackage, destination: Path) -> WmedfPackage:
    if source.wmedf_path is None:
        raise ValueError("Le package ne contient pas de fichier WMEDF à décoder")
    files = {"wmedf": (source.wmedf_path.name, source.wmedf_path.open("rb"), "application/octet-stream")}
    opened = [files["wmedf"][1]]
    for field, path, content_type in (
        ("events", source.events_path, "application/xml"),
        ("therapy_log", source.therapy_log_path, "text/plain"),
        ("statistic_proto", source.statistic_path, "application/octet-stream"),
    ):
        if path is not None:
            handle = path.open("rb")
            opened.append(handle)
            files[field] = (path.name, handle, content_type)

    try:
        with requests.post(DECODER_URL, files=files, stream=True, timeout=(15, 600)) as response:
            if response.status_code >= 400:
                raise RuntimeError(f"worker-wmedf a répondu HTTP {response.status_code}")
            content_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
            if content_type != "application/zip":
                raise RuntimeError(f"Réponse inattendue de worker-wmedf: {content_type or 'Content-Type absent'}")
            content_length = response.headers.get("Content-Length")
            if content_length and int(content_length) > MAX_DECODED_ZIP_BYTES:
                raise RuntimeError("L'export décodé dépasse la limite autorisée")
            size = 0
            with destination.open("wb") as output:
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    if not chunk:
                        continue
                    size += len(chunk)
                    if size > MAX_DECODED_ZIP_BYTES:
                        raise RuntimeError("L'export décodé dépasse la limite autorisée")
                    output.write(chunk)
            if size == 0:
                raise RuntimeError("worker-wmedf a renvoyé une archive vide")
    except requests.RequestException as exc:
        raise RuntimeError(f"Appel du décodeur WMEDF impossible: {exc}") from exc
    finally:
        for handle in opened:
            handle.close()

    return extract_wmedf_package(destination, destination.parent / "decoded-json")


def _object_url(bucket: str, object_name: str, object_id: str) -> str:
    return MINIO_OBJECT_URL_TEMPLATE.format(
        bucket=quote(bucket, safe=""),
        object_name=quote(object_name, safe="/"),
        object_id=object_id,
    )


def _create_device(client: MedplumFHIRClient, package: WmedfPackage) -> tuple[str, bool]:
    if CONFIGURED_DEVICE_ID:
        client.read("Device", CONFIGURED_DEVICE_ID)
        return CONFIGURED_DEVICE_ID, False
    if package.device_xml is None:
        raise RuntimeError("MEDPLUM_DEVICE_ID_VNI est requis si le ZIP ne contient pas device.xml")
    details = device_details_from_xml(package.device_xml)
    resource = to_fhir_device(details, PATIENT_ID)
    return client.conditional_create(resource), True


def _is_timezone_aware(value: Any) -> bool:
    if not isinstance(value, str) or not value:
        return False
    try:
        from datetime import datetime
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.tzinfo is not None and parsed.utcoffset() is not None
    except ValueError:
        return False


def _process_zip_object(
    client: MedplumFHIRClient,
    object_name: str,
    existing_processed_objects: set[str],
) -> dict[str, Any]:
    root = temp_root()
    with tempfile.TemporaryDirectory(prefix="wmedf-fhir-", dir=root) as work_dir_text:
        work_dir = Path(work_dir_text)
        source_zip = work_dir / "source.zip"
        zip_size = download_object_to_path(
            BUCKET_RAW,
            object_name,
            str(source_zip),
            scope="wmedf:fhir",
            max_bytes=MAX_SOURCE_ZIP_BYTES,
        )
        zip_sha256 = _sha256_file(source_zip)

        package = extract_wmedf_package(source_zip, work_dir / "input")
        source_device_xml = package.device_xml
        decoded_archive_path: Path | None = None
        if package.kind == "raw":
            decoded_archive_path = work_dir / "decoded.zip"
            package = _save_decoded_zip(package, decoded_archive_path)
            if package.device_xml is None:
                package.device_xml = source_device_xml
        if package.summary is None or package.manifest is None:
            raise RuntimeError("L'archive décodée ne contient pas summary.json et manifest.json")

        manifest = package.manifest
        session_id = str(manifest.get("session_id") or manifest.get("source", {}).get("sha256") or "")
        if not session_id or len(session_id) != 64:
            raise ValueError("Le manifeste ne contient pas un SHA-256 WMEDF valide")
        if not PATIENT_ID:
            raise RuntimeError("MEDPLUM_PATIENT_ID doit être configuré")
        client.read("Patient", PATIENT_ID)

        device_id, device_created = _create_device(client, package)
        decoder_version = str(manifest.get("decoder", {}).get("version") or manifest.get("version") or "unknown")
        schema_version = str(manifest.get("decoder", {}).get("schema_version") or "unknown")
        decoded_archive = None
        if decoded_archive_path is not None:
            decoded_sha256 = _sha256_file(decoded_archive_path)
            decoded_size = decoded_archive_path.stat().st_size
            decoded_object_name = f"wmedf-decoded-{zip_sha256}-{decoded_sha256}.zip"
            if decoded_object_name not in existing_processed_objects:
                upload = upload_object_into_bucket(
                    str(decoded_archive_path),
                    BUCKET_PROCESSED,
                    filename=decoded_object_name,
                    object_name=decoded_object_name,
                    metadata={
                        "source-zip-sha256": zip_sha256,
                        "decoded-zip-sha256": decoded_sha256,
                        "decoder-version": decoder_version,
                        "session-id": session_id,
                    },
                    scope="wmedf:fhir",
                    timeout=600,
                )
                if upload is None:
                    raise RuntimeError("Impossible de conserver l'archive décodée dans MinIO")
                existing_processed_objects.add(decoded_object_name)
            decoded_archive = {
                "name": decoded_object_name,
                "object_url": _object_url(
                    BUCKET_PROCESSED,
                    decoded_object_name,
                    decoded_sha256,
                ),
                "sha256": decoded_sha256,
                "size_bytes": decoded_size,
            }
        processed_url = _object_url(BUCKET_PROCESSED, object_name, zip_sha256)
        document = to_fhir_documentreference({
            "patient_id": PATIENT_ID,
            "zip_sha256": zip_sha256,
            "zip_name": Path(object_name).name,
            "object_url": processed_url,
            "zip_size_bytes": zip_size,
            "decoded_archive": decoded_archive,
        })
        document_id = client.conditional_create(document)

        session_summary = package.summary.get("summary") or {}
        session_metadata = session_summary.get("session_metadata") or {}
        start = session_metadata.get("device_therapy_start_datetime")
        end = session_metadata.get("device_therapy_end_datetime")
        if not (_is_timezone_aware(start) and _is_timezone_aware(end)):
            start = end = None
        recorded_start = session_metadata.get("recorded_start_datetime") or session_summary.get("start_datetime")
        recorded_end = session_metadata.get("recorded_end_datetime")
        recorded_duration = session_metadata.get("recorded_duration_seconds") or session_summary.get("duration_seconds")
        dus = to_fhir_deviceusestatement(build_dus_raw(
            patient_id=PATIENT_ID,
            device_id=device_id,
            session_id=session_id,
            documentreference_id=document_id,
            period_start=start,
            period_end=end,
            recorded_start=recorded_start,
            recorded_end=recorded_end,
            recorded_duration_seconds=recorded_duration,
            boundary_source=session_metadata.get("boundary_source"),
        ))
        dus_id = client.conditional_create(dus)

        effective_period = dus.get("timingPeriod")
        observations = build_summary_observations(
            summary_document=package.summary,
            manifest=manifest,
            patient_id=PATIENT_ID,
            device_id=device_id,
            documentreference_id=document_id,
            deviceusestatement_id=dus_id,
            effective_period=effective_period,
        )
        event_items = package.events
        if event_items is None:
            event_items = package.summary.get("events", [])
        observations.extend(build_event_observations(
            events=event_items or [],
            session_id=session_id,
            patient_id=PATIENT_ID,
            device_id=device_id,
            documentreference_id=document_id,
            deviceusestatement_id=dus_id,
        ))
        observation_ids = [client.conditional_create(observation) for observation in observations]

        targets = [f"DocumentReference/{document_id}", f"DeviceUseStatement/{dus_id}"]
        targets.extend(f"Observation/{resource_id}" for resource_id in observation_ids)
        if device_created:
            targets.append(f"Device/{device_id}")
        provenance = build_provenance(
            session_id=session_id,
            documentreference_id=document_id,
            targets=targets,
            worker_version=WORKER_VERSION,
            decoder_version=decoder_version,
            schema_version=schema_version,
            mapping_version=MAPPING_VERSION,
        )
        provenance_id = client.upsert_provenance(provenance)

    moved = move_object(
        object_name=object_name,
        source_bucket=BUCKET_RAW,
        destination_bucket=BUCKET_PROCESSED,
        scope="wmedf:fhir",
    )
    if not moved.get("ok"):
        raise RuntimeError(f"Ressources créées mais déplacement MinIO échoué: {moved.get('error')}")
    return {
        "object": object_name,
        "session_id": session_id,
        "document_reference_id": document_id,
        "device_use_statement_id": dus_id,
        "observations_created_or_reused": len(observation_ids),
        "provenance_id": provenance_id,
    }


def wmedf_fhir_pipeline() -> dict[str, Any]:
    """Ingest all ZIPs from raw-wmedf and move successful inputs to processed-fhir."""
    global _capabilities_checked, _terminology_published
    if not _pipeline_lock.acquire(blocking=False):
        raise RuntimeError("Une ingestion WMEDF est déjà en cours")
    try:
        client = MedplumFHIRClient()
        with _capabilities_lock:
            if not _capabilities_checked:
                client.verify_capabilities()
                _capabilities_checked = True
        if not _terminology_published:
            for code_system in build_code_systems(MAPPING_VERSION):
                client.conditional_create(code_system)
            _terminology_published = True
        objects = get_object_list(BUCKET_RAW, scope="wmedf:fhir")
        if objects is None:
            raise RuntimeError(f"Impossible de lire la liste MinIO du bucket {BUCKET_RAW}")
        names = _object_names(objects)
        processed_objects = get_object_list(
            BUCKET_PROCESSED,
            scope="wmedf:fhir",
            prefix="wmedf-decoded-",
        )
        if processed_objects is None:
            raise RuntimeError(f"Impossible de lire la liste MinIO du bucket {BUCKET_PROCESSED}")
        existing_processed_objects = set(_listed_object_names(processed_objects))
        processed = 0
        observation_count = 0
        failures = []
        for name in names:
            try:
                result = _process_zip_object(client, name, existing_processed_objects)
                processed += 1
                observation_count += int(result["observations_created_or_reused"])
            except Exception as exc:
                object_ref = hashlib.sha256(name.encode("utf-8")).hexdigest()[:12]
                error_detail = str(exc)
                for object_name_part in {name, Path(name).name}:
                    if object_name_part:
                        error_detail = error_detail.replace(object_name_part, "<objet WMEDF>")
                logger.error(
                    "Échec d'ingestion WMEDF ref=%s error_type=%s detail=%s",
                    object_ref,
                    type(exc).__name__,
                    error_detail[:500],
                )
                failures.append({"reference": object_ref, "error_type": type(exc).__name__})
        if failures:
            raise RuntimeError(json.dumps({"processed": processed, "failures": failures}, ensure_ascii=False))
        return {"status": "success", "processed": processed, "observations_created_or_reused": observation_count}
    finally:
        _pipeline_lock.release()
