from __future__ import annotations

from pathlib import Path


def _field(value: str, width: int) -> bytes:
    encoded = value.encode("ascii")
    if len(encoded) > width:
        raise ValueError(f"{value!r} does not fit in {width} bytes")
    return encoded.ljust(width, b" ")


def write_synthetic_wmedf(
    path: Path,
    *,
    record_count: int = 2,
    record_count_field: int | None = None,
    fast_label: str = "FastDbg",
    slow_label: str = "Slow",
    fast_samples_per_record: int = 10,
    slow_samples_per_record: int = 1,
) -> Path:
    """Write a small EDF-header / WMEDF-width fixture (two unsigned 8-bit channels)."""
    labels = [fast_label, slow_label]
    samples = [fast_samples_per_record, slow_samples_per_record]
    signal_count = len(labels)
    header_bytes = 256 + 256 * signal_count

    fixed = b"".join([
        _field("0", 8),
        _field("synthetic patient", 80),
        _field("synthetic recording", 80),
        _field("01.01.26", 8),
        _field("00.00.00", 8),
        _field(str(header_bytes), 8),
        _field("", 44),
        _field(str(record_count if record_count_field is None else record_count_field), 8),
        _field("1", 8),
        _field(str(signal_count), 4),
    ])

    columns = [
        ("label", labels, 16),
        ("transducer", ["" for _ in labels], 80),
        ("unit", ["u" for _ in labels], 8),
        ("physical_min", ["0" for _ in labels], 8),
        ("physical_max", ["255" for _ in labels], 8),
        ("digital_min", ["0" for _ in labels], 8),
        ("digital_max", ["255" for _ in labels], 8),
        ("prefilter", ["" for _ in labels], 80),
        ("samples", [str(value) for value in samples], 8),
        ("reserved", ["#1" for _ in labels], 32),
    ]
    signal_header = b"".join(
        b"".join(_field(value, width) for value in values)
        for _name, values, width in columns
    )

    records = bytearray()
    for record_index in range(record_count):
        fast_values = [
            (record_index * fast_samples_per_record + sample) % 256
            for sample in range(fast_samples_per_record)
        ]
        slow_values = [100 + 50 * record_index for _ in range(slow_samples_per_record)]
        records.extend(bytes(fast_values))
        records.extend(bytes(slow_values))

    path.write_bytes(fixed + signal_header + records)
    return path
