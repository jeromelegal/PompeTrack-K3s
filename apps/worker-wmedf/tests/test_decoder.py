from pathlib import Path
import os
import struct
import numpy as np
import pytest


def _reference_root(day: str) -> Path:
    """Optional local validation corpus root; excluded from release archives."""
    return Path(os.environ.get("WMEDF_REFERENCE_ROOT", "/mnt/data/refdata")) / day

from wmedf.decoder import read_header, decode_signals, signals_to_frame, WMEDFError


def _edf_field(value, width):
    return str(value).encode("ascii").ljust(width, b" ")[:width]


def make_mixed_width_file(path: Path):
    # Two signals, one record: 2 x uint8 + 2 x int16 = 6 data bytes.
    fixed = b"".join([
        _edf_field("0",8), _edf_field("patient",80), _edf_field("record",80),
        _edf_field("02.11.26",8), _edf_field("00.18.10",8), _edf_field("768",8),
        _edf_field("#s",44), _edf_field("1",8), _edf_field("1",8), _edf_field("2",4),
    ])
    labels = [_edf_field("Flag",16), _edf_field("Pressure",16)]
    transducers = [_edf_field("",80)]*2
    units = [_edf_field("",8), _edf_field("hPa",8)]
    pmin = [_edf_field("0",8), _edf_field("0",8)]
    pmax = [_edf_field("1",8), _edf_field("65",8)]
    dmin = [_edf_field("0",8), _edf_field("0",8)]
    dmax = [_edf_field("1",8), _edf_field("650",8)]
    pre = [_edf_field("",80)]*2
    samples = [_edf_field("2",8)]*2
    reserved = [_edf_field("#1",32), _edf_field("#2",32)]
    sig_header = b"".join(labels+transducers+units+pmin+pmax+dmin+dmax+pre+samples+reserved)
    # channel-major per record: Flag[2] then Pressure[2]
    data = bytes([0,1]) + struct.pack("<hh", 70, 170)
    path.write_bytes(fixed + sig_header + data)


def test_mixed_width_decoding(tmp_path):
    path = tmp_path / "tiny.wmedf"
    make_mixed_width_file(path)
    header = read_header(path)
    assert header.header_bytes == 768
    assert header.record_bytes == 6
    assert header.record_count == 1
    _, signals = decode_signals(path)
    assert signals["Flag"].tolist() == [0.0, 1.0]
    assert np.allclose(signals["Pressure"], [7.0, 17.0])
    frame = signals_to_frame(header, signals)
    assert frame.shape[0] == 2


def test_sample_files_are_well_formed():
    sample = Path("/mnt/data/0001(1).wmedf")
    if not sample.exists():
        return
    header = read_header(sample)
    assert header.signal_count == 29
    assert header.header_bytes == 7680
    assert header.record_bytes == 206
    assert header.record_count == 6854


def make_signed_8bit_file(path: Path):
    # One signed 8-bit signal: raw 0x80 and 0x7f must decode as -128 and 127.
    fixed = b"".join([
        _edf_field("0",8), _edf_field("patient",80), _edf_field("record",80),
        _edf_field("02.11.26",8), _edf_field("00.18.10",8), _edf_field("512",8),
        _edf_field("#s",44), _edf_field("1",8), _edf_field("1",8), _edf_field("1",4),
    ])
    sig_header = b"".join([
        _edf_field("Signed8",16), _edf_field("",80), _edf_field("u",8),
        _edf_field("-1",8), _edf_field("1",8), _edf_field("-128",8), _edf_field("127",8),
        _edf_field("",80), _edf_field("2",8), _edf_field("#1",32),
    ])
    path.write_bytes(fixed + sig_header + bytes([0x80, 0x7f]))


def test_signed_8bit_decoding(tmp_path):
    path = tmp_path / "signed8.wmedf"
    make_signed_8bit_file(path)
    _, signals = decode_signals(path)
    assert np.allclose(signals["Signed8"], [-1.0, 1.0])


def make_vitals_file(path: Path):
    labels = ["SpO2 Value", "Pulse Rate"]
    fixed = b"".join([
        _edf_field("0",8), _edf_field("patient",80), _edf_field("record",80),
        _edf_field("02.11.26",8), _edf_field("00.18.10",8), _edf_field("768",8),
        _edf_field("#s",44), _edf_field("1",8), _edf_field("1",8), _edf_field("2",4),
    ])
    sig_header = b"".join([
        *[_edf_field(label,16) for label in labels],
        *[_edf_field("",80) for _ in labels],
        *[_edf_field("bpm" if label == "Pulse Rate" else "%",8) for label in labels],
        *[_edf_field("0",8) for _ in labels],
        *[_edf_field("255",8) for _ in labels],
        *[_edf_field("0",8) for _ in labels],
        *[_edf_field("255",8) for _ in labels],
        *[_edf_field("",80) for _ in labels],
        *[_edf_field("4",8) for _ in labels],
        *[_edf_field("#1",32) for _ in labels],
    ])
    # SpO2: 0, 1, 98, 101. Pulse: 0, 24, 80, 251.
    path.write_bytes(fixed + sig_header + bytes([0, 1, 98, 101, 0, 24, 80, 251]))


def test_invalid_vitals_become_gaps(tmp_path):
    path = tmp_path / "vitals.wmedf"
    make_vitals_file(path)
    _, signals = decode_signals(path)
    assert np.isnan(signals["SpO2 Value"][[0, 3]]).all()
    assert np.allclose(signals["SpO2 Value"][[1, 2]], [1.0, 98.0])
    assert np.isnan(signals["Pulse Rate"][[0, 1, 3]]).all()
    assert signals["Pulse Rate"][2] == 80.0


def test_event_pairing_uses_event_id_even_when_strength_changes(tmp_path):
    from wmedf.decoder import parse_events
    path = tmp_path / "events.xml"
    path.write_text('''<desc><RespEvent time="10" id="6" event="begin" Strength="1"/>
    <RespEvent time="25" id="6" event="end" Strength="2"/></desc>''')
    events = parse_events(path)
    assert len(events) == 1
    assert events[0]["pairing_status"] == "paired"
    assert events[0]["strength"] == "1"
    assert events[0]["duration_seconds"] == 15


def test_session_metadata_compares_wmedf_with_device_log(tmp_path):
    from wmedf.decoder import read_header, session_metadata
    wmedf = tmp_path / "tiny.wmedf"
    make_mixed_width_file(wmedf)
    # The fixture starts at 00:18:10 and contains one second of data.
    log = tmp_path / "therapy.log"
    log.write_text('''2026-11-02T00:18:10Z\tINFO\tEdf-Wrapper\tStarting storing EDF in file: /mnt/data/0001.wmedf
2026-11-02T00:18:12Z\tINFO\tEdf-Wrapper\tStop storing of EDF signals
''')
    metadata = session_metadata(read_header(wmedf), therapy_log_path=log, signal_filename="0001.wmedf")
    assert metadata["recorded_duration_seconds"] == 1
    assert metadata["device_therapy_duration_seconds"] == 2
    assert metadata["duration_difference_seconds"] == 1
    assert metadata["boundary_source"] == "therapy.log"


def test_event_summary_counts_ahi_and_excludes_movement_and_sel():
    from wmedf.decoder import summarize_events
    events = (
        [{"event_id": "101", "pairing_status": "paired"} for _ in range(9)]
        + [{"event_id": "111", "pairing_status": "paired"} for _ in range(6)]
        + [{"event_id": "106", "pairing_status": "paired"}]
        + [{"event_id": "330", "pairing_status": "paired"} for _ in range(4)]
        + [{"event_id": "101", "pairing_status": "begin_without_end"}]
    )
    result = summarize_events(events, 18293)
    assert result["ahi_event_count"] == 15
    assert result["sel_event_count"] == 4
    assert result["unpaired_event_count"] == 1
    assert round(result["ahi_per_hour"]) == 3
    assert round(result["sel_per_hour"]) == 1


def test_event_summary_requires_positive_duration():
    from wmedf.decoder import summarize_events, WMEDFError
    with pytest.raises(WMEDFError):
        summarize_events([], 0)


def test_statistic_proto_envelope_and_daily_timestamp():
    from pathlib import Path
    from wmedf.statistic import decode_statistic

    source = _reference_root('27') / 'statistic.proto'
    if not source.exists():
        pytest.skip('Reference statistic.proto is not available')
    result = decode_statistic(source)
    assert result['format_version'] == '1.0.12'
    assert result['record_count'] == 171
    assert result['records'][0]['timestamp_utc'] == '2026-10-27T12:07:59+00:00'
    assert result['configuration_json']['configuration']['therapy']['IPAP'][0] == 1700
    assert 'indexed_histogram_counts' in result['histogram_semantics']


def test_statistic_proto_second_archive_adds_one_daily_record():
    from pathlib import Path
    from wmedf.statistic import decode_statistic

    source = _reference_root('28') / 'statistic.proto'
    if not source.exists():
        pytest.skip('Reference statistic.proto is not available')
    result = decode_statistic(source)
    assert result['record_count'] == 172
    assert result['last_record_utc'] == '2026-10-28T12:03:47+00:00'


def test_statistic_proto_preserves_all_nested_histogram_fields():
    from pathlib import Path
    from wmedf.statistic import decode_statistic

    source = _reference_root('28') / 'statistic.proto'
    if not source.exists():
        pytest.skip('Reference statistic.proto is not available')
    result = decode_statistic(source)
    record = result['records'][0]
    assert len(record['histogram_blocks']) == 3
    fields = record['histogram_blocks'][0]['fields']
    assert len(fields['1']) == 37
    assert len(fields['2']) == 61
    assert len(fields['27']) == 16
    assert fields['19'][0] == {
        '1': [50], '2': [0], '3': [0], '4': [26],
        '5': [5], '6': [0], '7': [26], '8': [15],
    }
    assert 'bin_axes_are_not_encoded' in result['histogram_semantics']


def test_november_first_breath_cycle_count_matches_protobuf():
    from pathlib import Path
    from wmedf.decoder import decode_signals, parse_events
    from wmedf.statistic import decode_statistic, validate_breath_cycle_histograms, validate_statistic_event_counts

    root = _reference_root('01')
    if not (root / 'statistic.proto').exists():
        pytest.skip('Reference archive is not mounted in this environment')
    header, signals = decode_signals(root / '0001.wmedf')
    statistic = decode_statistic(root / 'statistic.proto')
    result = validate_breath_cycle_histograms(
        statistic, signals, header.start_datetime,
        header.record_count * header.record_duration_seconds,
    )
    assert result['status'] == 'validated'
    assert result['breath_phase_rising_edges'] == 1835
    assert result['protobuf_field_7'] == 1835
    assert result['protobuf_field_8_controlled_cycle_count'] == 1785
    assert result['wmedf_controlled_cycles'] == 1785
    assert result['controlled_cycle_count_matches'] is True
    assert result['controlled_cycle_percentage'] == pytest.approx(97.2752, abs=0.001)
    assert result['all_histograms_match_cycle_count'] is True
    assert result['histogram_totals']['27'] == 1835
    assert result['controlled_histogram_field_18_matches_field_8'] is True
    assert result['inspiratory_time_histogram_candidate_field_3']['histogram_p50_seconds_hypothesis'] == 1.2
    events = parse_events(root / 'event_0001.xml', header.start_datetime)
    event_validation = validate_statistic_event_counts(
        statistic, events, header.start_datetime,
        header.record_count * header.record_duration_seconds,
    )
    assert event_validation['status'] == 'validated'


def test_synthetic_cycle_and_controlled_histogram_validation():
    from datetime import datetime, timezone
    from wmedf.statistic import validate_breath_cycle_histograms

    # 10 Hz phase signal: inspiration begins at samples 10 and 47 and ends
    # at 22 and 59, so each observed Ti is 1.2 s. Phase Trigger at sample
    # 21 marks the first cycle spontaneous; sample 58 marks the second timed.
    phase = np.ones(70, dtype=float)
    phase[10:22] = 0
    phase[47:59] = 0
    trigger = np.zeros(70, dtype=float)
    trigger[21] = 1
    frequency = np.full(7, 16.0)

    hist = {}
    for field_id, length in {
        '1': 37, '2': 61, '3': 38, '4': 20, '5': 51,
        '6': 93, '9': 31, '10': 23, '17': 39, '27': 16,
    }.items():
        hist[field_id] = [0] * length
        if field_id == '2':
            hist[field_id][16] = 2
        elif field_id == '3':
            hist[field_id][9] = 2
        else:
            hist[field_id][0] = 2
    hist['7'] = [2]
    hist['8'] = [1]
    hist['18'] = [0] * 61
    hist['18'][16] = 1
    record = {
        'timestamp_utc': '2026-11-01T12:00:00+00:00',
        'raw_fields': {'2': [0]},
        'histogram_blocks': [{'fields': hist}],
    }
    statistic = {'records': [record]}
    result = validate_breath_cycle_histograms(
        statistic,
        {'Breath Phase': phase, 'Phase Trigger': trigger, 'Frequency': frequency},
        datetime(2026, 11, 2, 0, 18, 10, tzinfo=timezone.utc),
        7.0,
    )
    assert result['status'] == 'validated'
    assert result['protobuf_field_7'] == 2
    assert result['protobuf_field_8_controlled_cycle_count'] == 1
    assert result['controlled_cycle_count_matches'] is True
    assert result['inspiratory_time_histogram_candidate_field_3']['wmedf_phase_ti_median_seconds'] == 1.2


def test_three_reference_nights_cross_validate_cycle_histograms():
    from pathlib import Path
    from wmedf.decoder import decode_signals, parse_events
    from wmedf.statistic import decode_statistic, validate_breath_cycle_histograms, validate_statistic_event_counts

    reference_roots = [
        _reference_root('27'),
        _reference_root('28'),
        _reference_root('01'),
    ]
    if not all((root / 'statistic.proto').exists() for root in reference_roots):
        pytest.skip('All three reference archives are not mounted in this environment')
    expected = [(4983, 4617), (7162, 6490), (1835, 1785)]
    for root, (cycles, controlled) in zip(reference_roots, expected):
        header, signals = decode_signals(root / '0001.wmedf')
        statistic = decode_statistic(root / 'statistic.proto')
        result = validate_breath_cycle_histograms(
            statistic, signals, header.start_datetime,
            header.record_count * header.record_duration_seconds,
        )
        assert result['status'] == 'validated'
        assert result['protobuf_field_7'] == cycles
        assert result['wmedf_controlled_cycles'] == controlled
        assert result['protobuf_field_8_controlled_cycle_count'] == controlled
        assert result['all_cycle_histograms_match_cycle_count'] is True
        assert result['controlled_histogram_field_18_matches_field_8'] is True
        assert result['inspiratory_time_histogram_candidate_field_3']['total_variation_distance_percent'] < 1.0
        assert result['frequency_histogram_candidate_field_2']['signal_to_histogram_reconstruction']['total_variation_distance_percent'] < 0.3
        events = parse_events(root / 'event_0001.xml', header.start_datetime)
        event_validation = validate_statistic_event_counts(
            statistic, events, header.start_datetime,
            header.record_count * header.record_duration_seconds,
        )
        assert event_validation['status'] == 'validated'


def test_histogram_catalog_lists_all_arrays_and_keeps_unknown_axes_null():
    from wmedf.statistic import analyze_histogram_blocks

    fields = {
        "1": [1, 2, 3],
        "2": [0, 1, 2],
        "3": [0, 0, 3],
        "4": [0, 3],
        "5": [0] * 14 + [3] + [0] * 36,
        "6": [0] * 26 + [3] + [0] * 66,
        "7": [3],
        "8": [2],
        "9": [0] * 8 + [3] + [0] * 22,
        "10": [3, 0],
        "11": [0, 0, 0],
        "13": [0, 0],
        "17": [0] * 15 + [3] + [0] * 23,
        "18": [0] * 16 + [2] + [0] * 44,
        "19": [{"1": [1]}],
        "27": [1, 2],
    }
    result = analyze_histogram_blocks({"histogram_blocks": [{"fields": fields}]})
    block = result[0]
    by_id = {item["field_id"]: item for item in block["histograms"]}
    assert set(by_id) == {"1", "2", "3", "4", "5", "6", "9", "10", "11", "13", "17", "18", "27"}
    assert by_id["2"]["name"] == "respiratory_frequency_all_cycles"
    assert by_id["3"]["name"] == "inspiratory_time_Ti"
    assert by_id["5"]["status"] == "empirical_mapping_anchor_only"
    assert by_id["6"]["p50_coordinate_estimate"] == 17.0
    assert by_id["1"]["protobuf_field_name"] == 'minuteVolume'
    assert by_id["1"]["protobuf_name_confirmed"] is True
    assert by_id["17"]["protobuf_field_name"] == 'exspirationTime'
    assert by_id["17"]["status"] == 'schema_name_confirmed_axis_unresolved'
    assert by_id["1"]["bins"][0]["coordinate_estimate"] is None
    assert block["scalar_fields"]["7"] == 3
    assert block["nested_fields"]["19"][0]["1"] == [1]


def test_three_reference_nights_export_full_histogram_inventory_and_candidates():
    from pathlib import Path
    from wmedf.decoder import decode_signals
    from wmedf.statistic import decode_statistic, validate_breath_cycle_histograms

    roots = [
        _reference_root('27'),
        _reference_root('28'),
        _reference_root('01'),
    ]
    if not all((root / 'statistic.proto').exists() for root in roots):
        pytest.skip('Reference archives not mounted')
    expected_cycles = [4983, 7162, 1835]
    expected_controlled = [4617, 6490, 1785]
    expected_vt_medians = [400.0, 250.0, 350.0]
    for root, cycles, controlled, vt_median in zip(roots, expected_cycles, expected_controlled, expected_vt_medians):
        header, signals = decode_signals(root / '0001.wmedf')
        statistic = decode_statistic(root / 'statistic.proto')
        result = validate_breath_cycle_histograms(
            statistic, signals, header.start_datetime,
            header.record_count * header.record_duration_seconds,
        )
        assert result['status'] == 'validated'
        assert result['protobuf_field_7'] == cycles
        assert result['protobuf_field_8_controlled_cycle_count'] == controlled
        blocks = result['histogram_analysis']
        assert len(blocks) == 3
        active = blocks[0]
        by_id = {item['field_id']: item for item in active['histograms']}
        assert set(by_id) == {'1','2','3','4','5','6','9','10','11','13','17','18','27'}
        assert by_id['5']['total_observations'] == cycles
        assert by_id['6']['total_observations'] == cycles
        assert by_id['11']['total_observations'] == 0
        assert by_id['13']['total_observations'] == 0
        assert result['epap_setpoint_histogram_candidate_field_5']['reconstruction']['total_variation_distance_percent'] == 0.0
        assert result['ipap_setpoint_histogram_candidate_field_6']['reconstruction']['total_variation_distance_percent'] == 0.0
        candidate = result['tidal_volume_histogram_candidate_field_9']
        assert candidate['p50_mL_hypothesis'] == vt_median
        assert candidate['signal_to_histogram_reconstruction']['total_variation_distance_percent'] < 11.0
        assert not blocks[1]['populated'] and not blocks[2]['populated']



def _pb_varint(value: int) -> bytes:
    out = bytearray()
    while value > 0x7f:
        out.append((value & 0x7f) | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def _pb_uint(field_number: int, value: int) -> bytes:
    return _pb_varint(field_number << 3) + _pb_varint(value)


def _pb_bytes(field_number: int, value: bytes) -> bytes:
    return _pb_varint((field_number << 3) | 2) + _pb_varint(len(value)) + value


def test_vendor_protobuf_schema_names_numbers_and_cardinality_are_exposed():
    from wmedf.statistic import decode_statistic
    from pathlib import Path

    source = _reference_root('27') / 'statistic.proto'
    if not source.exists():
        pytest.skip('Reference statistic.proto is not available')
    result = decode_statistic(source)
    schema = result['protobuf_schema']['messages']
    assert schema['StatisticFile']['2'] == {
        'name': 'statisticExchange', 'type': 'message', 'cardinality': 'repeated'
    }
    assert schema['StatisticsPerProgram']['1']['name'] == 'minuteVolume'
    assert schema['StatisticsPerProgram']['17']['name'] == 'exspirationTime'
    assert schema['StatisticsPerProgram']['19']['name'] == 'eventStatistics'
    assert schema['StatisticsPerProgram']['19']['cardinality'] == 'optional'
    assert schema['EventStatistics']['8']['name'] == 'leakageEnd'
    assert result['protobuf_schema']['name_and_wire_type_status'] == 'extracted_from_vendor_embedded_protobuf_descriptor'
    assert result['protobuf_schema']['histogram_bin_edges_and_units_status'] == 'not_defined_in_this_protobuf_descriptor'


def test_synthetic_statistic_proto_decodes_named_fields_and_packed_histogram(tmp_path):
    from wmedf.statistic import decode_statistic
    import json

    event_stats = _pb_uint(1, 2) + _pb_uint(4, 3) + _pb_uint(8, 1)
    # Repeated uint32 field 1 is deliberately packed; field 2 is unpacked.
    packed_bins = _pb_varint(2) + _pb_varint(5) + _pb_varint(7)
    program = (
        _pb_bytes(1, packed_bins)
        + _pb_uint(2, 16)
        + _pb_uint(7, 12)
        + _pb_uint(8, 9)
        + _pb_bytes(19, event_stats)
    )
    exchange = _pb_uint(1, 1793102879) + _pb_uint(2, 305) + _pb_uint(3, 200) + _pb_bytes(8, program)
    infobox = (
        _pb_bytes(1, json.dumps({'configuration': {'therapy': {'IPAP': [1700]}}}).encode())
        + _pb_bytes(2, b'1_1_1')
        + _pb_bytes(3, b'6.3.0')
    )
    payload = (
        _pb_bytes(1, b'1.0.12')
        + _pb_bytes(2, exchange)
        + _pb_bytes(3, infobox)
        + _pb_uint(4, 123)
        + _pb_uint(5, 456)
    )
    source = tmp_path / 'statistic.proto'
    source.write_bytes(payload)

    result = decode_statistic(source)
    assert result['format_version'] == '1.0.12'
    assert result['configuration_json']['configuration']['therapy']['IPAP'] == [1700]
    assert result['blower_using_time'] == 123
    assert result['device_using_time'] == 456
    record = result['records'][0]
    assert record['fields_named']['therapyCommonDuration'] == [305]
    assert record['fields_named']['programStatistics'] == record['histogram_blocks']
    block = record['histogram_blocks'][0]
    assert block['fields_named']['minuteVolume'] == [2, 5, 7]
    assert block['fields_named']['breathingFrequency'] == [16]
    assert block['fields_named']['totalBreathCount'] == [12]
    assert block['fields_named']['mandatoryBreathCount'] == [9]
    assert block['event_statistics_named']['apneaObtructive'] == [2]
    assert block['event_statistics_named']['hypopneaObstructive'] == [3]
    assert block['event_statistics_named']['leakageEnd'] == [1]

