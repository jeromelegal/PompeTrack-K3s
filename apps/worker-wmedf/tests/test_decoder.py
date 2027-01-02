from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from wmedf.decoder import (
    WMEDFError,
    decode_signals_with_digital,
    parse_events,
    read_header,
    signals_to_aligned_frame,
    signals_to_frame,
    signals_to_native_frames,
    summarize_signal_availability,
)
from tests.helpers import write_synthetic_wmedf


def test_decode_and_native_aligned_exports(tmp_path: Path):
    source = write_synthetic_wmedf(tmp_path / "sample.wmedf")
    header, physical, digital = decode_signals_with_digital(source)

    assert header.signal_count == 2
    assert header.record_count == 2
    assert list(physical) == ["FastDbg", "Slow"]
    np.testing.assert_array_equal(digital["FastDbg"], np.arange(20))
    np.testing.assert_array_equal(digital["Slow"], [100, 150])

    native = signals_to_native_frames(header, physical, digital, session_id="abc")
    assert set(native) == {"10hz", "1hz"}
    assert len(native["10hz"]) == 20
    assert "FastDbg__digital" in native["10hz"].columns
    assert "Slow__digital" in native["1hz"].columns

    aligned = signals_to_aligned_frame(header, physical, session_id="abc")
    assert len(aligned) == 20
    assert "FastDbg" in aligned.columns
    assert "Slow" in aligned.columns
    assert "Slow__is_carried_forward" in aligned.columns
    assert "Slow__sample_age_ms" in aligned.columns
    assert aligned["Slow"].tolist() == [100] * 10 + [150] * 10
    assert aligned["Slow__is_carried_forward"].tolist() == [False] + [True] * 9 + [False] + [True] * 9
    assert aligned["Slow__sample_age_ms"].tolist() == list(range(0, 1000, 100)) * 2
    assert aligned["timestamp"].dt.tz is None

    legacy = signals_to_frame(header, physical)
    assert "FastDbg" not in legacy.columns
    assert legacy["Slow"].tolist() == [100] * 10 + [150] * 10


def test_infer_record_count_when_header_uses_minus_one(tmp_path: Path):
    source = write_synthetic_wmedf(
        tmp_path / "unknown-records.wmedf",
        record_count=2,
        record_count_field=-1,
    )
    assert read_header(source).record_count == 2


def test_reject_zero_samples_per_record(tmp_path: Path):
    source = write_synthetic_wmedf(
        tmp_path / "zero-samples.wmedf",
        fast_samples_per_record=0,
    )
    with pytest.raises(WMEDFError, match="samples_per_record must be positive"):
        read_header(source)


def test_reject_duplicate_signal_labels(tmp_path: Path):
    source = write_synthetic_wmedf(
        tmp_path / "duplicate-labels.wmedf",
        fast_label="Same",
        slow_label="Same",
    )
    with pytest.raises(WMEDFError, match="Duplicate WMEDF signal label"):
        read_header(source)


def test_reject_out_of_range_8_bit_digital_calibration(tmp_path: Path):
    source = write_synthetic_wmedf(tmp_path / "bad-range.wmedf")
    data = bytearray(source.read_bytes())
    # The second digital_max field begins in the per-signal dmax column.
    # Fixed header is 256 bytes; two labels have 16 bytes each, then
    # transducer 160, unit 16, physical_min 16, physical_max 16, digital_min 16.
    second_dmax_offset = 256 + 2 * 16 + 2 * 80 + 4 * 16 + 8
    data[second_dmax_offset:second_dmax_offset + 8] = b"300     "
    source.write_bytes(data)
    with pytest.raises(WMEDFError, match="does not fit the declared 1-byte sample encoding"):
        read_header(source)


def test_reject_resp_event_with_invalid_time(tmp_path: Path):
    events = tmp_path / "bad-events.xml"
    events.write_text('<Events><RespEvent id="101" event="begin" /></Events>', encoding="utf-8")
    with pytest.raises(WMEDFError, match="Invalid or missing time attribute"):
        parse_events(events)


def test_session_level_valid_sample_availability(tmp_path: Path):
    source = write_synthetic_wmedf(tmp_path / "availability.wmedf")
    header, physical, digital = decode_signals_with_digital(source)

    # Model a channel that is present in the header but has no valid physical
    # samples in this session, as with unsupported/absent optional measurements.
    physical["Slow"] = np.full_like(physical["Slow"], np.nan, dtype=np.float64)

    availability = summarize_signal_availability(header, physical)
    assert availability["FastDbg"]["status"] == "available"
    assert availability["FastDbg"]["has_valid_samples"] is True
    assert availability["FastDbg"]["valid_sample_count"] == 20
    assert availability["Slow"]["status"] == "no_valid_samples"
    assert availability["Slow"]["has_valid_samples"] is False
    assert availability["Slow"]["valid_sample_count"] == 0
    assert availability["Slow"]["total_sample_count"] == 2

    native = signals_to_native_frames(header, physical, digital, session_id="abc")
    assert native["10hz"]["FastDbg__has_valid_samples"].all()
    assert not native["1hz"]["Slow__has_valid_samples"].any()

    aligned = signals_to_aligned_frame(header, physical, session_id="abc")
    assert aligned["FastDbg__has_valid_samples"].all()
    assert not aligned["Slow__has_valid_samples"].any()
    assert not aligned["Slow__is_valid"].any()
