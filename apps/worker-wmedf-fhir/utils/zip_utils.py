from __future__ import annotations

import json
import os
import re
import shutil
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any
import xml.etree.ElementTree as ET

MAX_ZIP_ENTRIES = int(os.getenv("WMEDF_ZIP_MAX_ENTRIES", "5000"))
MAX_UNCOMPRESSED_BYTES = int(os.getenv("WMEDF_ZIP_MAX_UNCOMPRESSED_BYTES", str(2 * 1024 * 1024 * 1024)))
MAX_XML_BYTES = int(os.getenv("WMEDF_XML_MAX_BYTES", str(16 * 1024 * 1024)))
MAX_LOG_BYTES = int(os.getenv("WMEDF_LOG_MAX_BYTES", str(16 * 1024 * 1024)))
MAX_STATISTIC_BYTES = int(os.getenv("WMEDF_STATISTIC_MAX_BYTES", str(64 * 1024 * 1024)))


@dataclass
class WmedfPackage:
    kind: str
    summary: dict[str, Any] | None = None
    manifest: dict[str, Any] | None = None
    events: list[dict[str, Any]] | None = None
    wmedf_path: Path | None = None
    events_path: Path | None = None
    therapy_log_path: Path | None = None
    statistic_path: Path | None = None
    device_xml: bytes | None = None


def temp_root() -> Path:
    configured = os.getenv("WMEDF_TEMP_DIR")
    root = Path(configured) if configured else Path(__file__).resolve().parents[1] / "temp"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _safe_member_path(name: str) -> PurePosixPath:
    normalized = name.replace("\\", "/")
    path = PurePosixPath(normalized)
    if path.is_absolute() or any(part in ("", ".", "..") for part in path.parts):
        raise ValueError(f"Chemin d'entrée ZIP invalide: {name!r}")
    return path


def _write_member(archive: zipfile.ZipFile, info: zipfile.ZipInfo, destination: Path, limit: int) -> Path:
    if info.file_size > limit:
        raise ValueError(f"Fichier trop volumineux dans le ZIP: {PurePosixPath(info.filename).name}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    with archive.open(info, "r") as source, destination.open("wb") as output:
        while chunk := source.read(1024 * 1024):
            written += len(chunk)
            if written > limit:
                raise ValueError(f"Fichier décompressé trop volumineux: {PurePosixPath(info.filename).name}")
            output.write(chunk)
    return destination


def _read_json_member(archive: zipfile.ZipFile, info: zipfile.ZipInfo) -> dict[str, Any]:
    if info.file_size > 64 * 1024 * 1024:
        raise ValueError(f"JSON trop volumineux dans le ZIP: {PurePosixPath(info.filename).name}")
    try:
        value = json.loads(archive.read(info).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"JSON WMEDF invalide: {PurePosixPath(info.filename).name}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"Le JSON WMEDF doit être un objet: {PurePosixPath(info.filename).name}")
    return value


def _xml_resp_event_count(archive: zipfile.ZipFile, info: zipfile.ZipInfo) -> int:
    if info.file_size > MAX_XML_BYTES:
        raise ValueError(f"XML événementiel trop volumineux: {PurePosixPath(info.filename).name}")
    root = ET.fromstring(archive.read(info))
    return len(root.findall("RespEvent"))


def extract_wmedf_package(zip_path: str | Path, destination: str | Path) -> WmedfPackage:
    """Read only WMEDF inputs/JSON from an untrusted ZIP, without extractall()."""
    zip_path = Path(zip_path)
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)

    try:
        archive = zipfile.ZipFile(zip_path)
    except (OSError, zipfile.BadZipFile) as exc:
        raise ValueError("L'objet MinIO n'est pas une archive ZIP valide") from exc

    with archive:
        infos = [info for info in archive.infolist() if not info.is_dir()]
        if len(infos) > MAX_ZIP_ENTRIES:
            raise ValueError("L'archive ZIP contient trop d'entrées")
        total_size = sum(info.file_size for info in infos)
        if total_size > MAX_UNCOMPRESSED_BYTES:
            raise ValueError("L'archive ZIP dépasse la limite de taille décompressée")

        for info in infos:
            path = _safe_member_path(info.filename)
            # Refuse Unix symlinks. The archive is never extracted wholesale, but
            # rejecting them avoids ambiguous content and future extraction bugs.
            mode = (info.external_attr >> 16) & 0xFFFF
            if mode and (mode & 0o170000) == 0o120000:
                raise ValueError(f"Lien symbolique interdit dans le ZIP: {info.filename!r}")
            if info.file_size > 0 and info.compress_size == 0:
                raise ValueError(f"Taille compressée invalide dans le ZIP: {info.filename!r}")

        by_basename: dict[str, list[zipfile.ZipInfo]] = {}
        for info in infos:
            by_basename.setdefault(PurePosixPath(info.filename.replace("\\", "/")).name.lower(), []).append(info)

        summaries = by_basename.get("summary.json", [])
        manifests = by_basename.get("manifest.json", [])
        if summaries and manifests:
            summary_doc = _read_json_member(archive, summaries[0])
            manifest = _read_json_member(archive, manifests[0])
            event_entries = by_basename.get("events.json", [])
            events: list[dict[str, Any]] = []
            if event_entries:
                event_data = archive.read(event_entries[0])
                try:
                    parsed = json.loads(event_data.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise ValueError("events.json invalide dans l'archive") from exc
                if not isinstance(parsed, list) or any(not isinstance(item, dict) for item in parsed):
                    raise ValueError("events.json doit contenir une liste d'événements")
                events = parsed
            device_xml = archive.read(by_basename["device.xml"][0]) if by_basename.get("device.xml") else None
            return WmedfPackage(kind="decoded", summary=summary_doc, manifest=manifest, events=events, device_xml=device_xml)

        wmedf_infos = [info for info in infos if PurePosixPath(info.filename).suffix.lower() == ".wmedf"]
        if len(wmedf_infos) != 1:
            raise ValueError(f"Une archive de session doit contenir exactement un fichier WMEDF (trouvé: {len(wmedf_infos)})")
        wmedf_info = wmedf_infos[0]
        wmedf_name = PurePosixPath(wmedf_info.filename.replace("\\", "/")).name
        wmedf_path = _write_member(archive, wmedf_info, destination / "session.wmedf", 256 * 1024 * 1024)

        xml_infos = [
            info for info in infos
            if PurePosixPath(info.filename.replace("\\", "/")).name.lower().startswith("event")
            and PurePosixPath(info.filename).suffix.lower() == ".xml"
        ]
        event_candidates = []
        for info in xml_infos:
            count = _xml_resp_event_count(archive, info)
            if count:
                event_candidates.append((count, info))
        events_path = None
        if event_candidates:
            _, selected_events = max(event_candidates, key=lambda item: (item[0], item[1].filename))
            events_path = _write_member(archive, selected_events, destination / "events.xml", MAX_XML_BYTES)

        therapy_candidates = [
            info for info in infos
            if PurePosixPath(info.filename.replace("\\", "/")).name.lower().startswith("therapy.log")
        ]
        therapy_info = None
        for info in therapy_candidates:
            if info.file_size > MAX_LOG_BYTES:
                continue
            content = archive.read(info).decode("utf-8", errors="replace")
            if re.search(r"Starting storing EDF in file: .*" + re.escape(wmedf_name) + r"\s*$", content, re.MULTILINE):
                therapy_info = info
                break
        therapy_path = _write_member(archive, therapy_info, destination / "therapy.log", MAX_LOG_BYTES) if therapy_info else None

        statistic_infos = by_basename.get("statistic.proto", [])
        statistic_path = None
        if statistic_infos:
            statistic_path = _write_member(archive, statistic_infos[0], destination / "statistic.proto", MAX_STATISTIC_BYTES)

        device_infos = by_basename.get("device.xml", [])
        device_xml = archive.read(device_infos[0]) if device_infos else None
        if device_xml is not None and len(device_xml) > MAX_XML_BYTES:
            raise ValueError("device.xml dépasse la limite autorisée")
        return WmedfPackage(
            kind="raw",
            wmedf_path=wmedf_path,
            events_path=events_path,
            therapy_log_path=therapy_path,
            statistic_path=statistic_path,
            device_xml=device_xml,
        )


def unzip_file(file: str, zip_folder: str = "zip", temp_folder: str = "temp") -> bool:
    """Compatibility helper for local development; extraction stays path-safe."""
    root = Path(__file__).resolve().parents[1]
    source = root / zip_folder / file
    target = root / temp_folder
    try:
        extract_wmedf_package(source, target)
        return True
    except Exception:
        return False


def clean_temp(temp_folder: str = "temp") -> None:
    root = Path(__file__).resolve().parents[1] / temp_folder
    for child in root.iterdir() if root.exists() else ():
        if child.is_symlink() or child.is_file():
            child.unlink()
        elif child.is_dir():
            shutil.rmtree(child)
