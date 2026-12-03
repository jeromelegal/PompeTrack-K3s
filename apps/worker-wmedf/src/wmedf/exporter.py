from __future__ import annotations

import hashlib
import json
import shutil
import zipfile
from pathlib import Path
from typing import Any

import pandas as pd

from .decoder import (
    decode_signals_with_digital,
    parse_events,
    session_metadata,
    signals_to_aligned_frame,
    signals_to_frame,
    signals_to_native_frames,
    summarize,
    summarize_events,
    summarize_signal_availability,
)
from .statistic import (
    decode_statistic,
    validate_breath_cycle_histograms,
    validate_statistic_event_counts,
)

SERVICE_NAME = "worker-wmedf"
VERSION = "0.3.1"
SCHEMA_VERSION = "1.1"
EXPORT_FORMAT = "pomptrack-wmedf-session-export"
CHUNK_SIZE = 1024 * 1024

_MANAGED_FILES = (
    "header.json",
    "summary.json",
    "signals.csv",
    "signals.parquet",
    "statistic.json",
    "events.json",
    "events.csv",
    "README.txt",
    "manifest.json",
)
_MANAGED_DIRECTORIES = ("native", "aligned")


def _safe_filename(value: str | None, fallback: str) -> str:
    """Return a basename only; never record a client-supplied path in metadata."""
    candidate = (value or fallback).replace("\\", "/").split("/")[-1]
    return candidate or fallback


def _write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _reset_managed_outputs(output_dir: Path) -> None:
    """Remove only filenames/directories owned by this exporter."""
    output_dir.mkdir(parents=True, exist_ok=True)
    for name in _MANAGED_FILES:
        target = output_dir / name
        if target.is_symlink() or target.is_file():
            target.unlink()
        elif target.exists():
            raise ValueError(f"Refusing to overwrite non-file export path: {target}")
    for name in _MANAGED_DIRECTORIES:
        target = output_dir / name
        if target.is_symlink() or target.is_file():
            target.unlink()
        elif target.is_dir():
            shutil.rmtree(target)


def _rate_token(rate: float) -> str:
    """Format rates consistently while preserving names such as 10hz and 1hz."""
    return f"{rate:g}"


def build_session_export(
    wmedf_path: str | Path,
    output_dir: str | Path,
    events_path: str | Path | None = None,
    therapy_log_path: str | Path | None = None,
    statistic_path: str | Path | None = None,
    *,
    signal_filename: str | None = None,
    events_filename: str | None = None,
    therapy_log_filename: str | None = None,
    statistic_filename: str | None = None,
) -> dict[str, Any]:
    """Build the canonical v0.3.1 export tree used by both API and CLI.

    The API wraps this tree in a ZIP. The CLI writes the same tree directly to
    its output directory (and can optionally ZIP it). Keeping all export logic
    here prevents API/CLI schema drift.
    """
    wmedf_path = Path(wmedf_path)
    output_dir = Path(output_dir)
    events_path = Path(events_path) if events_path is not None else None
    therapy_log_path = Path(therapy_log_path) if therapy_log_path is not None else None
    statistic_path = Path(statistic_path) if statistic_path is not None else None

    if not wmedf_path.is_file():
        raise FileNotFoundError(f"WMEDF source file not found: {wmedf_path}")
    for label, source in (
        ("events XML", events_path),
        ("therapy log", therapy_log_path),
        ("statistic Protobuf", statistic_path),
    ):
        if source is not None and not source.is_file():
            raise FileNotFoundError(f"{label} source file not found: {source}")

    signal_name = _safe_filename(signal_filename or wmedf_path.name, "session.wmedf")
    events_name = _safe_filename(events_filename or (events_path.name if events_path else None), "events.xml")
    log_name = _safe_filename(
        therapy_log_filename or (therapy_log_path.name if therapy_log_path else None),
        "therapy.log",
    )
    statistic_name = _safe_filename(
        statistic_filename or (statistic_path.name if statistic_path else None),
        "statistic.proto",
    )

    _reset_managed_outputs(output_dir)

    source_sha256 = _sha256_file(wmedf_path)
    session_id = source_sha256
    header, signals, digital_signals = decode_signals_with_digital(wmedf_path)
    metadata = session_metadata(
        header,
        events_path=events_path,
        therapy_log_path=therapy_log_path,
        signal_filename=signal_name,
    )
    signal_availability = summarize_signal_availability(header, signals)
    session_summary = summarize(header, signals, metadata)
    session_summary["signal_availability"] = signal_availability
    result: dict[str, Any] = {
        "header": header.to_dict(),
        "summary": session_summary,
    }
    generated: list[str] = []
    exports: dict[str, dict[str, Any]] = {}

    _write_json(output_dir / "header.json", result["header"])
    generated.append("header.json")

    # LEGACY: deliberately preserve the historical signal selection and layout.
    legacy_frame = signals_to_frame(header, signals)
    legacy_frame.to_csv(output_dir / "signals.csv", index=False)
    legacy_frame.to_parquet(output_dir / "signals.parquet", index=False)
    generated.extend(["signals.csv", "signals.parquet"])
    exports["legacy"] = {
        "csv_file": "signals.csv",
        "parquet_file": "signals.parquet",
        "rows": len(legacy_frame),
        "signals": [
            column for column in legacy_frame.columns
            if column not in ("time_seconds", "timestamp")
        ],
        "signals_count": sum(
            1 for column in legacy_frame.columns
            if column not in ("time_seconds", "timestamp")
        ),
    }
    del legacy_frame

    # NATIVE: one wide frame per native sampling rate; Debug channels included.
    native_frames = signals_to_native_frames(
        header, signals, digital_signals, session_id=session_id
    )
    (output_dir / "native").mkdir(parents=True, exist_ok=True)
    for rate_key, native_frame in native_frames.items():
        relative_path = f"native/signals_native_{rate_key}.parquet"
        native_frame.to_parquet(output_dir / relative_path, index=False)
        generated.append(relative_path)
        rate = float(rate_key[:-2])
        rate_signals = [
            sig for sig in header.signals
            if sig.samples_per_record / header.record_duration_seconds == rate
        ]
        exports[f"native_{rate_key}"] = {
            "file": relative_path,
            "sampling_rate_hz": int(rate) if rate.is_integer() else rate,
            "signals_count": len(rate_signals),
            "rows": len(native_frame),
            "signals": [sig.label for sig in rate_signals],
            "value_columns": [
                value for sig in rate_signals
                for value in (
                    sig.label,
                    f"{sig.label}__digital",
                    f"{sig.label}__is_valid",
                    f"{sig.label}__has_valid_samples",
                )
            ],
            "availability_columns": [
                f"{sig.label}__has_valid_samples" for sig in rate_signals
            ],
        }
    native_frames.clear()
    del native_frames
    digital_signals.clear()

    # ALIGNED: all channels including Debug, synchronized at the maximum rate.
    aligned_frame = signals_to_aligned_frame(header, signals, session_id=session_id)
    aligned_rate = float(aligned_frame["sampling_rate_hz"].iloc[0])
    aligned_rate_token = _rate_token(aligned_rate)
    aligned_relative_path = f"aligned/signals_aligned_{aligned_rate_token}hz.parquet"
    (output_dir / "aligned").mkdir(parents=True, exist_ok=True)
    aligned_frame.to_parquet(output_dir / aligned_relative_path, index=False)
    generated.append(aligned_relative_path)
    exports[f"aligned_{aligned_rate_token}hz"] = {
        "file": aligned_relative_path,
        "sampling_rate_hz": int(aligned_rate) if aligned_rate.is_integer() else aligned_rate,
        "signals_count": len(header.signals),
        "rows": len(aligned_frame),
        "signals": [sig.label for sig in header.signals],
        "carry_forward_columns": [
            column for column in aligned_frame.columns
            if column.endswith("__is_carried_forward") or column.endswith("__sample_age_ms")
        ],
        "availability_columns": [
            f"{sig.label}__has_valid_samples" for sig in header.signals
        ],
    }
    del aligned_frame

    statistic = None
    if statistic_path is not None:
        statistic = decode_statistic(statistic_path)
        result["statistic_proto"] = statistic
        result["summary"]["statistic_proto"] = {
            key: value for key, value in statistic.items()
            if key not in ("records", "configuration_json")
        }
        result["summary"]["breath_cycle_validation"] = validate_breath_cycle_histograms(
            statistic, signals, header.start_datetime,
            result["summary"]["duration_seconds"],
        )
        _write_json(output_dir / "statistic.json", statistic)
        generated.append("statistic.json")

    if events_path is not None:
        events = parse_events(events_path, header.start_datetime)
        result["events"] = events
        result["summary"]["event_summary"] = summarize_events(
            events, result["summary"]["duration_seconds"]
        )
        if statistic is not None:
            result["summary"]["protobuf_event_validation"] = validate_statistic_event_counts(
                statistic, events, header.start_datetime,
                result["summary"]["duration_seconds"],
            )
        _write_json(output_dir / "events.json", events)
        event_columns = [
            "event_id", "strength", "start_seconds", "end_seconds",
            "duration_seconds", "pairing_status", "start_timestamp", "end_timestamp",
        ]
        pd.DataFrame(events, columns=event_columns).to_csv(
            output_dir / "events.csv", index=False
        )
        generated.extend(["events.json", "events.csv"])

    _write_json(output_dir / "summary.json", result)
    generated.append("summary.json")

    readme = (
        "Pomptrack WMEDF decoded session\n"
        "================================\n\n"
        "header.json       WMEDF header and signal definitions\n"
        "summary.json      Session summary, event and validation results\n"
        "signals.csv       Legacy decoded signal samples\n"
        "signals.parquet   Legacy signal samples in Parquet format\n"
        "native/           Native-rate Parquet exports with physical and digital values\n"
        "aligned/          Synchronized Parquet export, including Debug signals\n"
        "events.csv        Decoded XML events, when supplied\n"
        "events.json       Decoded XML events, when supplied\n"
        "statistic.json    Decoded vendor Protobuf statistics, when supplied\n"
        "manifest.json     Archive contents, provenance and export metadata\n\n"
        "header.json retains patient/recording fields from the source WMEDF. Treat this archive as sensitive health data.\n"
        "This software is a data extraction and validation tool, not a medical device.\n"
    )
    (output_dir / "README.txt").write_text(readme, encoding="utf-8")
    generated.append("README.txt")

    source_files: dict[str, dict[str, Any]] = {
        "wmedf": {
            "filename": signal_name,
            "sha256": source_sha256,
            "size_bytes": wmedf_path.stat().st_size,
        }
    }
    for key, source_path, source_name in (
        ("events_xml", events_path, events_name),
        ("therapy_log", therapy_log_path, log_name),
        ("statistic_proto", statistic_path, statistic_name),
    ):
        if source_path is not None:
            source_files[key] = {
                "filename": source_name,
                "sha256": _sha256_file(source_path),
                "size_bytes": source_path.stat().st_size,
            }

    generated_files: dict[str, dict[str, Any]] = {}
    for relative_path in generated:
        file_path = output_dir / relative_path
        generated_files[relative_path] = {
            "sha256": _sha256_file(file_path),
            "size_bytes": file_path.stat().st_size,
        }

    signal_calibration = [
        {
            "label": sig.label,
            "unit": sig.unit,
            "samples_per_record": sig.samples_per_record,
            "sampling_rate_hz": sig.samples_per_record / header.record_duration_seconds,
            "physical_min": sig.physical_min,
            "physical_max": sig.physical_max,
            "digital_min": sig.digital_min,
            "digital_max": sig.digital_max,
            "sample_width_bytes": sig.sample_width_bytes,
            "sample_encoding": "signed_int8_or_unsigned_uint8" if sig.sample_width_bytes == 1 else "little_endian_int16",
        }
        for sig in header.signals
    ]

    manifest = {
        "service": SERVICE_NAME,
        "version": VERSION,
        "format": EXPORT_FORMAT,
        "format_version": VERSION,
        "session_id": session_id,
        "source": {
            "filename": signal_name,
            "sha256": source_sha256,
            "record_count": header.record_count,
            "record_duration_seconds": header.record_duration_seconds,
            "duration_seconds": header.record_count * header.record_duration_seconds,
            "signal_count": header.signal_count,
            "files": source_files,
        },
        "decoder": {"version": VERSION, "schema_version": SCHEMA_VERSION},
        "exports": exports,
        "signal_calibration": signal_calibration,
        "signal_availability": signal_availability,
        "generated_files": generated_files,
        "files": generated + ["manifest.json"],
        "source_uploads": {
            "wmedf": True,
            "events_xml": events_path is not None,
            "therapy_log": therapy_log_path is not None,
            "statistic_proto": statistic_path is not None,
        },
        "notes": [
            "This archive contains decoded source data, not a clinical diagnosis.",
            "header.json retains the patient and recording fields present in the source WMEDF; treat the archive as sensitive health data.",
            "Digital columns contain decoded integer samples, not the original WMEDF bytes.",
            "The original WMEDF file remains the authoritative raw source.",
            "Aligned lower-frequency values are carried forward for visualization and are not independent observations.",
            "__is_valid is a per-sample finite-value flag after signal-specific validity filtering.",
            "__has_valid_samples is a session-level flag repeated on each row; true means at least one valid physical sample exists for that signal in this session. It does not assert hardware capability.",
            "summary.json and manifest.json include per-signal valid sample counts and availability status.",
            "Timestamps are timezone-naive; no timezone is inferred or assigned.",
            "A SHA-256 digest of the WMEDF source is used as the deterministic session_id.",
            "generated_files contains checksums for every generated file except manifest.json itself, avoiding a self-referential hash.",
        ],
    }
    _write_json(output_dir / "manifest.json", manifest)
    generated.append("manifest.json")

    return {
        "output_dir": str(output_dir),
        "session_id": session_id,
        "summary": result["summary"],
        "manifest": manifest,
        "files": generated,
    }


def create_session_archive(
    wmedf_path: str | Path,
    events_path: str | Path | None,
    therapy_log_path: str | Path | None,
    statistic_path: str | Path | None,
    work_dir: str | Path,
    signal_filename: str,
    *,
    events_filename: str | None = None,
    therapy_log_filename: str | None = None,
    statistic_filename: str | None = None,
) -> Path:
    """Build the canonical export tree and package it as the API ZIP response."""
    work_dir = Path(work_dir)
    output_dir = work_dir / "export"
    result = build_session_export(
        wmedf_path,
        output_dir,
        events_path,
        therapy_log_path,
        statistic_path,
        signal_filename=signal_filename,
        events_filename=events_filename,
        therapy_log_filename=therapy_log_filename,
        statistic_filename=statistic_filename,
    )
    archive_path = work_dir / "worker-wmedf-decoded.zip"
    with zipfile.ZipFile(
        archive_path, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=3
    ) as archive:
        for name in result["files"]:
            archive.write(output_dir / name, arcname=name)
    return archive_path
