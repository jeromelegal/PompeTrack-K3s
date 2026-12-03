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
    path = Path(path)
    size = path.stat().st_size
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
            raise WMEDFError(f"Header length {header_bytes} does not match EDF layout {expected_header}")
        rest = f.read(header_bytes - 256)
        if len(rest) != header_bytes - 256:
            raise WMEDFError("Truncated signal header")

    # EDF stores each header field as a column across all signals.
    offset = 0
    columns: dict[str, list[str]] = {}
    for name, width in (("label",16),("transducer",80),("unit",8),("pmin",8),("pmax",8),
                        ("dmin",8),("dmax",8),("prefilter",80),("samples",8),("reserved",32)):
        columns[name] = [_field(rest[offset+i*width:offset+(i+1)*width]) for i in range(signal_count)]
        offset += signal_count * width

    signals = []
    for i in range(signal_count):
        reserved = columns["reserved"][i]
        # WMEDF extension: per-signal reserved field #1 = 8-bit, #2 = 16-bit.
        if reserved not in ("#1", "#2"):
            raise WMEDFError(f"Unsupported WMEDF sample width marker for {columns['label'][i]!r}: {reserved!r}")
        width_bytes = 1 if reserved == "#1" else 2
        try:
            signals.append(SignalHeader(
                label=columns["label"][i], transducer=columns["transducer"][i], unit=columns["unit"][i],
                physical_min=float(columns["pmin"][i]), physical_max=float(columns["pmax"][i]),
                digital_min=int(columns["dmin"][i]), digital_max=int(columns["dmax"][i]),
                prefilter=columns["prefilter"][i], samples_per_record=int(columns["samples"][i]),
                sample_width_bytes=width_bytes, reserved=reserved,
            ))
        except ValueError as exc:
            raise WMEDFError(f"Invalid metadata for signal {i}: {exc}") from exc

    record_bytes = sum(s.samples_per_record * s.sample_width_bytes for s in signals)
    record_count = _int_field(fixed[236:244], "number of records")
    record_duration = float(_field(fixed[244:252]))
    if record_duration <= 0:
        raise WMEDFError("Record duration must be positive")
    if record_count < 0:
        data_bytes = size - header_bytes
        if data_bytes % record_bytes:
            raise WMEDFError("Data size is not divisible by calculated WMEDF record width")
        record_count = data_bytes // record_bytes
    expected_size = header_bytes + record_count * record_bytes
    if expected_size != size:
        raise WMEDFError(f"File size mismatch: expected {expected_size}, got {size}")

    try:
        start_date = datetime.strptime(_field(fixed[168:176]), "%d.%m.%y").date()
        start_time = datetime.strptime(_field(fixed[176:184]), "%H.%M.%S").time()
        start_dt = datetime.combine(start_date, start_time)