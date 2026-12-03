from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import datetime, timedelta
from pathlib import Path
import re
import xml.etree.ElementTree as ET

import numpy as np
import pandas as pd


class WMEDFError(ValueError):
    """Raised when a WMEDF file is malformed or unsupported."""


def _field(raw: bytes) -> str:
    return raw.decode("ascii", errors="replace").strip()


def _int_field(raw: bytes, name: str) -> int:
    value = _field(raw)
    try:
        return int(value)
    except ValueError as exc:
        raise WMEDFError(f"Invalid EDF header integer {name}: {value!r}") from exc


@dataclass(frozen=True)
class SignalHeader:
    label: str
    transducer: str
    unit: str
    physical_min: float
    physical_max: float
    digital_min: int
    digital_max: int
    prefilter: str
    samples_per_record: int
    sample_width_bytes: int
    reserved: str


@dataclass(frozen=True)
class WMEDFHeader:
    version: str
    patient: str
    recording: str
    start_datetime: datetime
    header_bytes: int
    reserved: str
    record_count: int
    record_duration_seconds: float
    signal_count: int
    signals: tuple[SignalHeader, ...]
    record_bytes: int
    file_size: int

    def to_dict(self) -> dict:
        result = asdict(self)
        result["start_datetime"] = self.start_datetime.isoformat()
        result["signals"] = [asdict(s) for s in self.signals]
        result["duration_seconds"] = self.record_count * self.record_duration_seconds
        return result


def read_header(path: str | Path) -> WMEDFHeader:
    """Read and validate the fixed and per-signal WMEDF header."""
    path = Path(path)
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise WMEDFError(f"Cannot access WMEDF file: {exc}") from exc

    with path.open("rb") as f:
        fixed = f.read(256)
        if len(fixed) != 256:
            raise WMEDFError("File is shorter than the 256-byte EDF fixed header")
        signal_count = _int_field(fixed[252:256], "number of signals")
        if not 1 <= signal_count <= 512:
            raise WMEDFError(f"Unreasonable signal count: {signal_count}")
        header_bytes = _int_field(fixed[184:192], "header bytes")
        expected_header = 256 + 256 * signal_count
        if header_bytes != expected_header:
            raise WMEDFError(
                f"Header length {header_bytes} does not match EDF layout {expected_header}"
            )
        if size < header_bytes:
            raise WMEDFError("File is shorter than its declared header")
        rest = f.read(header_bytes - 256)
        if len(rest) != header_bytes - 256:
            raise WMEDFError("Truncated signal header")

    # EDF stores each header field as a column across all signals.
    offset = 0
    columns: dict[str, list[str]] = {}
    for name, width in (
        ("label", 16), ("transducer", 80), ("unit", 8), ("pmin", 8),
        ("pmax", 8), ("dmin", 8), ("dmax", 8), ("prefilter", 80),
        ("samples", 8), ("reserved", 32),
    ):
        columns[name] = [
            _field(rest[offset + i * width:offset + (i + 1) * width])
            for i in range(signal_count)
        ]
        offset += signal_count * width

    signals: list[SignalHeader] = []
    seen_labels: set[str] = set()
    for i in range(signal_count):
        label = columns["label"][i]
        if not label:
            raise WMEDFError(f"Signal {i} has an empty label")
        if label in seen_labels:
            raise WMEDFError(f"Duplicate WMEDF signal label: {label!r}")
        seen_labels.add(label)

        reserved = columns["reserved"][i]
        # WMEDF extension: per-signal reserved field #1 = 8-bit, #2 = 16-bit.
        if reserved not in ("#1", "#2"):
            raise WMEDFError(
                f"Unsupported WMEDF sample width marker for {label!r}: {reserved!r}"
            )
        width_bytes = 1 if reserved == "#1" else 2
        try:
            physical_min = float(columns["pmin"][i])
            physical_max = float(columns["pmax"][i])
            digital_min = int(columns["dmin"][i])
            digital_max = int(columns["dmax"][i])
            samples_per_record = int(columns["samples"][i])
        except ValueError as exc:
            raise WMEDFError(f"Invalid metadata for signal {label!r}: {exc}") from exc

        if not np.isfinite(physical_min) or not np.isfinite(physical_max):
            raise WMEDFError(f"Signal {label!r} has a non-finite physical range")
        if physical_max < physical_min:
            raise WMEDFError(f"Signal {label!r} has physical_max below physical_min")
        if digital_max < digital_min:
            raise WMEDFError(f"Signal {label!r} has digital_max below digital_min")
        if samples_per_record <= 0:
            raise WMEDFError(f"Signal {label!r} samples_per_record must be positive")

        if width_bytes == 1:
            digital_bounds = (-128, 127) if digital_min < 0 else (0, 255)
        else:
            # This decoder interprets two-byte samples as little-endian signed int16.
            digital_bounds = (-32768, 32767)
        if digital_min < digital_bounds[0] or digital_max > digital_bounds[1]:
            raise WMEDFError(
                f"Signal {label!r} digital range [{digital_min}, {digital_max}] "
                f"does not fit the declared {width_bytes}-byte sample encoding"
            )

        signals.append(SignalHeader(
            label=label,
            transducer=columns["transducer"][i],
            unit=columns["unit"][i],
            physical_min=physical_min,
            physical_max=physical_max,
            digital_min=digital_min,
            digital_max=digital_max,
            prefilter=columns["prefilter"][i],
            samples_per_record=samples_per_record,
            sample_width_bytes=width_bytes,
            reserved=reserved,
        ))

    record_bytes = sum(s.samples_per_record * s.sample_width_bytes for s in signals)
    if record_bytes <= 0:
        raise WMEDFError("Calculated WMEDF record width must be positive")

    record_count = _int_field(fixed[236:244], "number of records")
    try:
        record_duration = float(_field(fixed[244:252]))
    except ValueError as exc:
        raise WMEDFError("Invalid EDF record duration") from exc
    if not np.isfinite(record_duration) or record_duration <= 0:
        raise WMEDFError("Record duration must be finite and positive")

    data_bytes = size - header_bytes
    if record_count == -1:
        if data_bytes % record_bytes:
            raise WMEDFError(
                "Data size is not divisible by calculated WMEDF record width"
            )
        record_count = data_bytes // record_bytes
    elif record_count < -1:
        raise WMEDFError(f"Invalid negative data record count: {record_count}")
    if record_count <= 0:
        raise WMEDFError("WMEDF file must contain at least one data record")

    expected_size = header_bytes + record_count * record_bytes
    if expected_size != size:
        raise WMEDFError(f"File size mismatch: expected {expected_size}, got {size}")

    try:
        start_date = datetime.strptime(_field(fixed[168:176]), "%d.%m.%y").date()
        start_time = datetime.strptime(_field(fixed[176:184]), "%H.%M.%S").time()
        start_dt = datetime.combine(start_date, start_time)
    except ValueError as exc:
        raise WMEDFError("Invalid recording start date/time") from exc

    return WMEDFHeader(
        version=_field(fixed[0:8]),
        patient=_field(fixed[8:88]),
        recording=_field(fixed[88:168]),
        start_datetime=start_dt,
        header_bytes=header_bytes,
        reserved=_field(fixed[192:236]),
        record_count=record_count,
        record_duration_seconds=record_duration,
        signal_count=signal_count,
        signals=tuple(signals),
        record_bytes=record_bytes,
        file_size=size,
    )


def decode_signals_with_digital(
    path: str | Path,
) -> tuple[WMEDFHeader, dict[str, np.ndarray], dict[str, np.ndarray]]:
    """Decode WMEDF signals into calibrated physical and decoded digital arrays.

    The digital arrays contain decoded integer samples, not original file bytes.
    The original WMEDF file remains the authoritative raw source.
    Existing physical-value filtering is preserved: out-of-range SpO2 and
    Pulse Rate values are represented as NaN, while their digital samples remain.
    """
    path = Path(path)
    header = read_header(path)
    data = np.memmap(
        path,
        dtype=np.uint8,
        mode="r",
        offset=header.header_bytes,
        shape=(header.record_count, header.record_bytes),
    )

    physical_signals: dict[str, np.ndarray] = {}
    digital_signals: dict[str, np.ndarray] = {}
    byte_offset = 0

    for sig in header.signals:
        byte_count = sig.samples_per_record * sig.sample_width_bytes
        raw_bytes = data[:, byte_offset:byte_offset + byte_count]
        byte_offset += byte_count

        if sig.sample_width_bytes == 1:
            byte_values = raw_bytes.reshape(-1)
            if sig.digital_min >= 0:
                digital = byte_values.astype(np.int64)
            else:
                digital = byte_values.view(np.int8).astype(np.int64)
        elif sig.sample_width_bytes == 2:
            digital = (
                raw_bytes.copy()
                .reshape(-1, 2)
                .view("<i2")
                .reshape(-1)
                .astype(np.int64)
            )
        else:
            raise WMEDFError(
                f"Unsupported sample width for signal {sig.label}: "
                f"{sig.sample_width_bytes}"
            )

        if sig.digital_max == sig.digital_min:
            physical = np.full(digital.shape, np.nan, dtype=np.float64)
        else:
            physical = (
                (digital.astype(np.float64) - sig.digital_min)
                * (sig.physical_max - sig.physical_min)
                / (sig.digital_max - sig.digital_min)
                + sig.physical_min
            )

        # Preserve the existing OSCAR-compatible validity filters.
        valid_ranges = {
            "SpO2 Value": (1.0, 100.0),
            "Pulse Rate": (25.0, 250.0),
        }
        if sig.label in valid_ranges:
            lower, upper = valid_ranges[sig.label]
            physical[(physical < lower) | (physical > upper)] = np.nan

        digital_signals[sig.label] = digital
        physical_signals[sig.label] = physical

    if byte_offset != header.record_bytes:
        raise WMEDFError(
            f"Decoded record width mismatch: consumed {byte_offset}, "
            f"header declares {header.record_bytes}"
        )

    return header, physical_signals, digital_signals


def decode_signals(path: str | Path) -> tuple[WMEDFHeader, dict[str, np.ndarray]]:
    """Backward-compatible API returning calibrated physical values only."""
    header, physical_signals, _digital_signals = decode_signals_with_digital(path)
    return header, physical_signals


def _native_time_columns(
    header: WMEDFHeader,
    samples_per_record: int,
    session_id: str | None = None,
) -> dict[str, object]:
    """Build common index/time columns for one native sampling frequency."""
    if samples_per_record <= 0:
        raise WMEDFError("samples_per_record must be positive")

    if header.record_count > np.iinfo(np.int32).max:
        raise WMEDFError("record_count exceeds the int32 index schema")
    if samples_per_record - 1 > np.iinfo(np.int32).max:
        raise WMEDFError("samples_per_record exceeds the int32 index schema")

    total_rows = header.record_count * samples_per_record
    record_index = np.repeat(
        np.arange(header.record_count, dtype=np.int32),
        samples_per_record,
    )
    sample_index_in_record = np.tile(
        np.arange(samples_per_record, dtype=np.int32),
        header.record_count,
    )
    sample_index = np.arange(total_rows, dtype=np.int64)
    time_seconds = (
        record_index.astype(np.float64) * header.record_duration_seconds
        + sample_index_in_record.astype(np.float64)
        * header.record_duration_seconds
        / samples_per_record
    )
    timestamp = (
        pd.Timestamp(header.start_datetime)
        + pd.to_timedelta(time_seconds, unit="s")
    )

    rate = samples_per_record / header.record_duration_seconds
    if not float(rate).is_integer() or not 0 <= rate <= np.iinfo(np.int16).max:
        raise WMEDFError(
            f"Sampling rate {rate:g} Hz cannot be represented by the int16 schema"
        )

    columns: dict[str, object] = {
        "record_index": record_index,
        "sample_index": sample_index,
        "sample_index_in_record": sample_index_in_record,
        "time_seconds": time_seconds.astype(np.float64),
        "timestamp": timestamp,
        "sampling_rate_hz": np.full(total_rows, int(rate), dtype=np.int16),
    }
    if session_id is not None:
        columns = {"session_id": np.full(total_rows, session_id, dtype=object), **columns}
    return columns


def summarize_signal_availability(
    header: WMEDFHeader,
    physical_signals: dict[str, np.ndarray],
) -> dict[str, dict[str, int | float | bool | str]]:
    """Summarize which signals contain at least one valid physical sample.

    This is session-level data availability, not a claim about hardware
    capabilities. ``available`` means at least one finite calibrated sample
    remains after the decoder's signal-specific validity filters.
    """
    expected_labels = {sig.label for sig in header.signals}
    if set(physical_signals) != expected_labels:
        raise WMEDFError("Physical signal keys do not match the WMEDF header")

    result: dict[str, dict[str, int | float | bool | str]] = {}
    for sig in header.signals:
        values = np.asarray(physical_signals[sig.label], dtype=np.float64).reshape(-1)
        expected = header.record_count * sig.samples_per_record
        if values.size != expected:
            raise WMEDFError(
                f"Signal {sig.label} sample count mismatch: "
                f"got {values.size}, expected {expected}"
            )

        valid_count = int(np.count_nonzero(np.isfinite(values)))
        available = valid_count > 0
        result[sig.label] = {
            "status": "available" if available else "no_valid_samples",
            "has_valid_samples": available,
            "valid_sample_count": valid_count,
            "total_sample_count": int(values.size),
            "valid_sample_ratio": float(valid_count / values.size) if values.size else 0.0,
        }
    return result


def signals_to_native_frames(
    header: WMEDFHeader,
    physical_signals: dict[str, np.ndarray],
    digital_signals: dict[str, np.ndarray],
    session_id: str | None = None,
) -> dict[str, pd.DataFrame]:
    """Build wide Parquet-ready frames grouped by each signal's native rate.

    Each signal contributes:
      - its original label: calibrated physical value;
      - <label>__digital: decoded integer sample;
      - <label>__is_valid: per-sample finite-value flag after signal filtering;
      - <label>__has_valid_samples: session-level flag repeated on every row.

    Frames are keyed by names such as ``10hz`` and ``1hz``. The optional
    session_id is supplied by the API/CLI layer when that identifier is known.
    """
    expected_labels = {sig.label for sig in header.signals}
    if set(physical_signals) != expected_labels:
        raise WMEDFError("Physical signal keys do not match the WMEDF header")
    if set(digital_signals) != expected_labels:
        raise WMEDFError("Digital signal keys do not match the WMEDF header")

    groups: dict[float, list[SignalHeader]] = {}
    for sig in header.signals:
        rate = sig.samples_per_record / header.record_duration_seconds
        groups.setdefault(rate, []).append(sig)

    availability = summarize_signal_availability(header, physical_signals)

    frames: dict[str, pd.DataFrame] = {}
    for rate, signal_headers in sorted(groups.items(), key=lambda item: item[0], reverse=True):
        samples_per_record = signal_headers[0].samples_per_record
        if any(s.samples_per_record != samples_per_record for s in signal_headers):
            raise WMEDFError(
                f"Signals grouped at {rate:g} Hz do not share samples_per_record"
            )

        columns = _native_time_columns(
            header, samples_per_record, session_id=session_id
        )
        for sig in signal_headers:
            physical = np.asarray(physical_signals[sig.label], dtype=np.float64)
            digital = np.asarray(digital_signals[sig.label], dtype=np.int64)
            expected = header.record_count * sig.samples_per_record
            if len(physical) != expected or len(digital) != expected:
                raise WMEDFError(
                    f"Signal {sig.label} sample count mismatch: "
                    f"physical={len(physical)}, digital={len(digital)}, expected={expected}"
                )

            columns[sig.label] = physical
            columns[f"{sig.label}__digital"] = digital
            columns[f"{sig.label}__is_valid"] = np.isfinite(physical)
            columns[f"{sig.label}__has_valid_samples"] = np.full(
                expected, availability[sig.label]["has_valid_samples"], dtype=bool
            )
        frame = pd.DataFrame(columns)

        rate_value = rate
        if float(rate_value).is_integer():
            rate_value = int(rate_value)
        key = f"{rate_value}hz"
        if key in frames:
            raise WMEDFError(f"Duplicate native sampling-rate key: {key}")
        frames[key] = frame

    return frames


def signals_to_aligned_frame(
    header: WMEDFHeader,
    physical_signals: dict[str, np.ndarray],
    session_id: str | None = None,
) -> pd.DataFrame:
    """Build a synchronized frame at the maximum native sampling frequency.

    All signals are included, including Debug channels. Lower-frequency signals
    are repeated only for alignment; per-signal flags expose that fact and the
    age of the last native sample. ``__has_valid_samples`` reports whether at
    least one valid physical sample exists for the signal in this session. This
    function does not change legacy ``signals_to_frame`` behavior.
    """
    if not header.signals:
        raise WMEDFError("Cannot align a header without signals")
    expected_labels = {sig.label for sig in header.signals}
    if set(physical_signals) != expected_labels:
        raise WMEDFError("Physical signal keys do not match the WMEDF header")

    availability = summarize_signal_availability(header, physical_signals)
    max_samples_per_record = max(s.samples_per_record for s in header.signals)
    max_rate = max_samples_per_record / header.record_duration_seconds
    if not float(max_rate).is_integer() or not 0 <= max_rate <= np.iinfo(np.int16).max:
        raise WMEDFError(
            f"Aligned sampling rate {max_rate:g} Hz cannot be represented by the int16 schema"
        )
    if header.record_count > np.iinfo(np.int32).max:
        raise WMEDFError("record_count exceeds the int32 index schema")
    if max_samples_per_record - 1 > np.iinfo(np.int32).max:
        raise WMEDFError("samples_per_record exceeds the int32 index schema")
    rows = header.record_count * max_samples_per_record

    record_index = np.repeat(
        np.arange(header.record_count, dtype=np.int32),
        max_samples_per_record,
    )
    sample_index_in_record = np.tile(
        np.arange(max_samples_per_record, dtype=np.int32),
        header.record_count,
    )
    sample_index = np.arange(rows, dtype=np.int64)
    time_seconds = (
        record_index.astype(np.float64) * header.record_duration_seconds
        + sample_index_in_record.astype(np.float64) / max_rate
    )
    columns: dict[str, object] = {
        "record_index": record_index,
        "sample_index": sample_index,
        "sample_index_in_record": sample_index_in_record,
        "time_seconds": time_seconds,
        "timestamp": (
            pd.Timestamp(header.start_datetime)
            + pd.to_timedelta(time_seconds, unit="s")
        ),
        "sampling_rate_hz": np.full(rows, int(max_rate), dtype=np.int16),
    }
    if session_id is not None:
        columns = {"session_id": np.full(rows, session_id, dtype=object), **columns}

    for sig in header.signals:
        values = np.asarray(physical_signals[sig.label], dtype=np.float64)
        expected_native = header.record_count * sig.samples_per_record
        if len(values) != expected_native:
            raise WMEDFError(
                f"Signal {sig.label} sample count mismatch: "
                f"got {len(values)}, expected {expected_native}"
            )

        if max_samples_per_record % sig.samples_per_record:
            raise WMEDFError(
                f"Cannot align signal {sig.label}: samples_per_record ratio "
                f"{max_samples_per_record}/{sig.samples_per_record} is not integral"
            )

        repeat = max_samples_per_record // sig.samples_per_record
        expanded = np.repeat(values, repeat)
        if len(expanded) != rows:
            raise WMEDFError(
                f"Cannot align signal {sig.label}: got {len(expanded)} rows, expected {rows}"
            )

        columns[sig.label] = expanded
        columns[f"{sig.label}__is_valid"] = np.isfinite(expanded)
        columns[f"{sig.label}__has_valid_samples"] = np.full(
            rows, availability[sig.label]["has_valid_samples"], dtype=bool
        )

        if repeat > 1:
            age_ms_per_record = (
                np.arange(max_samples_per_record, dtype=np.float64)
                * 1000.0 / max_rate
            )
            age_ms = np.tile(age_ms_per_record, header.record_count)
            carried = np.tile(
                np.arange(max_samples_per_record) % repeat != 0,
                header.record_count,
            )
            columns[f"{sig.label}__is_carried_forward"] = carried
            columns[f"{sig.label}__sample_age_ms"] = age_ms.astype(np.float64)

    return pd.DataFrame(columns)

def signals_to_frame(header: WMEDFHeader, signals: dict[str, np.ndarray], include_debug: bool = False) -> pd.DataFrame:
    """Return one row per 10 Hz tick; 1 Hz channels are forward-filled per second."""
    max_rate = max(s.samples_per_record for s in header.signals)
    rows = header.record_count * max_rate
    time = np.arange(rows, dtype=np.float64) / max_rate
    columns: dict[str, object] = {
        "time_seconds": time,
        "timestamp": pd.to_datetime(header.start_datetime) + pd.to_timedelta(time, unit="s"),
    }
    for sig in header.signals:
        values = signals[sig.label]
        rate = sig.samples_per_record / header.record_duration_seconds
        if rate == max_rate:
            expanded = values
        else:
            # Repeat each per-record value over the samples in that record.
            repeat = int(round(max_rate / rate))
            expanded = np.repeat(values, repeat)
        if len(expanded) != rows:
            raise WMEDFError(f"Cannot align signal {sig.label}: got {len(expanded)} samples, expected {rows}")
        if not include_debug and sig.label.endswith("Dbg"):
            continue
        columns[sig.label] = expanded
    return pd.DataFrame(columns)


def parse_events(path: str | Path, session_start: datetime | None = None) -> list[dict]:
    """Parse the VENT40 begin/end event XML without guessing event-ID meanings."""
    root = ET.parse(path).getroot()
    start_el = root.find("start")
    start_text = start_el.attrib.get("time", "") if start_el is not None else ""
    start_offset = None
    event_session_start = session_start
    if start_text:
        # VENT XML expresses the session wall-clock start as +/-HHHH:MM:SS.mmm.
        m = re.fullmatch(r"([+-])(\d{4}):(\d{2}):(\d{2})\.(\d{3})", start_text)
        if m:
            sign = -1 if m.group(1) == "-" else 1
            hours = int(m.group(2)); minutes = int(m.group(3)); seconds = int(m.group(4)); millis = int(m.group(5))
            start_offset = sign * (hours*3600 + minutes*60 + seconds + millis/1000)
            if session_start is not None:
                midnight = datetime.combine(session_start.date(), datetime.min.time())
                event_session_start = midnight + timedelta(seconds=start_offset)
    # OSCAR pairs begin/end by event ID, not by (event ID, strength).
    # Strength is metadata captured from the begin record; it may differ on end.
    opened: dict[str, list[tuple[float, str]]] = {}
    events = []
    for el in root.findall("RespEvent"):
        event_id = el.attrib.get("id", "")
        strength = el.attrib.get("Strength", "")
        try:
            t = float(el.attrib["time"])
        except (KeyError, ValueError) as exc:
            raise WMEDFError(
                f"Invalid or missing time attribute in RespEvent {event_id!r}"
            ) from exc
        if not np.isfinite(t):
            raise WMEDFError(f"Non-finite time attribute in RespEvent {event_id!r}")
        if el.attrib.get("event") == "begin":
            opened.setdefault(event_id, []).append((t, strength))
        elif el.attrib.get("event") == "end":
            starts = opened.get(event_id, [])
            pair = starts.pop(0) if starts else None
            begin, begin_strength = pair if pair is not None else (None, strength)
            events.append({"event_id": event_id, "strength": begin_strength, "start_seconds": begin,
                           "end_seconds": t, "duration_seconds": (t-begin) if begin is not None else None,
                           "pairing_status": "paired" if begin is not None else "end_without_begin"})
    for event_id, starts in opened.items():
        for begin, strength in starts:
            events.append({"event_id": event_id, "strength": strength, "start_seconds": begin,
                           "end_seconds": None, "duration_seconds": None, "pairing_status": "begin_without_end"})
    events.sort(key=lambda e: (e["start_seconds"] is None, e["start_seconds"] or 0))
    if event_session_start is not None:
        for event in events:
            if event["start_seconds"] is not None:
                event["start_timestamp"] = (event_session_start + timedelta(seconds=event["start_seconds"])).isoformat()
            if event["end_seconds"] is not None:
                event["end_timestamp"] = (event_session_start + timedelta(seconds=event["end_seconds"])).isoformat()
    return events


def session_metadata(header: WMEDFHeader, events_path: str | Path | None = None,
                     therapy_log_path: str | Path | None = None,
                     signal_filename: str | None = None) -> dict:
    """Describe recorded coverage and, when available, device-log boundaries.

    WMEDF duration remains the authoritative coverage of waveform samples.
    The therapy log is optional and is used only as an independent cross-check.
    """
    duration = header.record_count * header.record_duration_seconds
    recorded_end = header.start_datetime + timedelta(seconds=duration)
    result = {
        "recorded_start_datetime": header.start_datetime.isoformat(),
        "recorded_end_datetime": recorded_end.isoformat(),
        "recorded_duration_seconds": duration,
        "device_therapy_start_datetime": None,
        "device_therapy_end_datetime": None,
        "device_therapy_duration_seconds": None,
        "start_difference_seconds": None,
        "end_difference_seconds": None,
        "duration_difference_seconds": None,
        "boundary_source": None,
    }

    if events_path is not None:
        root = ET.parse(events_path).getroot()
        start_el = root.find("start")
        start_text = start_el.attrib.get("time", "") if start_el is not None else ""
        m = re.fullmatch(r"([+-])(\d{4}):(\d{2}):(\d{2})\.(\d{3})", start_text)
        if m:
            sign = -1 if m.group(1) == "-" else 1
            offset = sign * (int(m.group(2))*3600 + int(m.group(3))*60 + int(m.group(4)) + int(m.group(5))/1000)
            midnight = datetime.combine(header.start_datetime.date(), datetime.min.time())
            result["event_xml_start_datetime"] = (midnight + timedelta(seconds=offset)).isoformat()
            result["event_xml_start_offset_seconds_from_midnight"] = offset

    if therapy_log_path is not None:
        target = Path(signal_filename).name if signal_filename else None
        lines = Path(therapy_log_path).read_text(errors="replace").splitlines()
        starts = []
        for i, line in enumerate(lines):
            match = re.match(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z).*Starting storing EDF in file: (.+)$", line)
            if match and (target is None or Path(match.group(2).strip()).name == target):
                starts.append((i, match.group(1)))
        if starts:
            start_idx, start_text = starts[-1]
            end_text = None
            for line in lines[start_idx+1:]:
                stop = re.match(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z).*Stop storing of EDF signals", line)
                next_start = re.search(r"Starting storing EDF in file:", line)
                if stop:
                    end_text = stop.group(1)
                    break
                if next_start:
                    break
            if end_text:
                device_start = datetime.fromisoformat(start_text.replace("Z", "+00:00"))
                device_end = datetime.fromisoformat(end_text.replace("Z", "+00:00"))
                result["device_therapy_start_datetime"] = device_start.isoformat()
                result["device_therapy_end_datetime"] = device_end.isoformat()
                result["device_therapy_duration_seconds"] = (device_end-device_start).total_seconds()
                # Compare naive device wall-clock fields to EDF's wall-clock fields.
                start_naive = device_start.replace(tzinfo=None)
                end_naive = device_end.replace(tzinfo=None)
                result["start_difference_seconds"] = (start_naive-header.start_datetime).total_seconds()
                result["end_difference_seconds"] = (end_naive-recorded_end).total_seconds()
                result["duration_difference_seconds"] = result["device_therapy_duration_seconds"]-duration
                result["boundary_source"] = "therapy.log"
    return result



# IDs corroborated against the OSCAR prisma VENT loader. Movement apnea
# (106) and SEL (330) are not counted as AHI events.
AHI_EVENT_IDS = frozenset({"101", "102", "103", "105", "111", "112"})
SEL_EVENT_ID = "330"


def summarize_events(events: list[dict], duration_seconds: float) -> dict:
    """Summarize paired events using recorded WMEDF coverage as denominator."""
    if duration_seconds <= 0:
        raise WMEDFError("Event summary requires a positive recording duration")
    paired = [e for e in events if e.get("pairing_status") == "paired"]
    counts: dict[str, int] = {}
    for event in paired:
        event_id = str(event.get("event_id", ""))
        counts[event_id] = counts.get(event_id, 0) + 1
    hours = duration_seconds / 3600.0
    ahi_count = sum(counts.get(event_id, 0) for event_id in AHI_EVENT_IDS)
    sel_count = counts.get(SEL_EVENT_ID, 0)
    return {
        "duration_basis": "recorded_wmedf_coverage",
        "duration_seconds": duration_seconds,
        "paired_event_counts_by_id": dict(sorted(counts.items())),
        "unpaired_event_count": len(events) - len(paired),
        "ahi_event_ids": sorted(AHI_EVENT_IDS),
        "ahi_event_count": ahi_count,
        "ahi_per_hour": ahi_count / hours,
        "sel_event_id": SEL_EVENT_ID,
        "sel_event_count": sel_count,
        "sel_per_hour": sel_count / hours,
    }


def summarize(header: WMEDFHeader, signals: dict[str, np.ndarray], metadata: dict | None = None) -> dict:
    summary = {"duration_seconds": header.record_count * header.record_duration_seconds,
               "record_count": header.record_count, "record_bytes": header.record_bytes,
               "start_datetime": header.start_datetime.isoformat(), "signals": {}}
    if metadata is not None:
        summary["session_metadata"] = metadata
    for name, values in signals.items():
        finite = values[np.isfinite(values)]
        if finite.size:
            summary["signals"][name] = {"samples": int(finite.size), "min": float(np.min(finite)),
                "median": float(np.median(finite)), "p95": float(np.percentile(finite, 95)),
                "max": float(np.max(finite))}
    return summary
