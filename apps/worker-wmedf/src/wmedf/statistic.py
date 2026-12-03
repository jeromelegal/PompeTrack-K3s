"""Reader and empirical cross-validator for the prisma VENT statistic.proto.

The protobuf parser preserves original field numbers and raw values. The
separate validator annotates only the mappings cross-checked against supplied
WMEDF waveforms on multiple reference nights; unresolved fields remain raw.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path

from .decoder import WMEDFError


def _varint(data: bytes, offset: int) -> tuple[int, int]:
    """Decode one protobuf varint, rejecting values longer than uint64."""
    value = 0
    for index in range(10):
        if offset >= len(data):
            break
        byte = data[offset]
        offset += 1
        # A uint64 varint may use at most one payload bit in byte ten.
        if index == 9 and byte > 0x01:
            raise WMEDFError("Protobuf varint exceeds 64 bits")
        value |= (byte & 0x7F) << (7 * index)
        if byte < 0x80:
            return value, offset
    raise WMEDFError("Malformed protobuf varint")


def _fields(data: bytes):
    offset = 0
    while offset < len(data):
        tag, offset = _varint(data, offset)
        number, wire = tag >> 3, tag & 7
        if number == 0:
            raise WMEDFError("Invalid protobuf field number 0")
        if wire == 0:
            value, offset = _varint(data, offset)
        elif wire == 1:
            value = data[offset:offset + 8]
            offset += 8
        elif wire == 2:
            length, offset = _varint(data, offset)
            value = data[offset:offset + length]
            if len(value) != length:
                raise WMEDFError("Truncated protobuf length-delimited field")
            offset += length
        elif wire == 5:
            value = data[offset:offset + 4]
            offset += 4
        else:
            raise WMEDFError(f"Unsupported protobuf wire type {wire}")
        if offset > len(data):
            raise WMEDFError("Truncated protobuf field")
        yield number, wire, value




# Protobuf field names/numbers recovered from the compiled FileDescriptorProto
# embedded in the vendor-supplied MCC.P32StatisticReader.dll. The descriptor is
# authoritative for names, numbers, wire-level types and cardinality. It does
# not define histogram bin edges, display units or clinical interpretation.
_STATISTIC_FILE_SCHEMA = {
    1: ("version", "string", "required"),
    2: ("statisticExchange", "message", "repeated"),
    3: ("statisticInfobox", "message", "optional"),
    4: ("blowerUsingTime", "uint32", "optional"),
    5: ("deviceUsingTime", "uint32", "optional"),
}
_STATISTIC_INFOBOX_SCHEMA = {
    1: ("Parameter", "string", "required"),
    2: ("DeviceType", "string", "required"),
    3: ("Version", "string", "required"),
}
_STATISTIC_EXCHANGE_SCHEMA = {
    1: ("startDateTime", "uint32", "required"),
    2: ("therapyCommonDuration", "uint32", "required"),
    3: ("therapyWithHumidifierDuration", "uint32", "required"),
    4: ("therapyDurationInProgram", "uint32", "repeated"),
    5: ("therapyDurationInMode", "uint32", "repeated"),
    6: ("therapyDurationWithHumidifierInProgram", "uint32", "repeated"),
    7: ("therapyDurationWithHumidifierInMode", "uint32", "repeated"),
    8: ("programStatistics", "message", "repeated"),
}
_STATISTICS_PER_PROGRAM_SCHEMA = {
    1: ("minuteVolume", "uint32", "repeated"),
    2: ("breathingFrequency", "uint32", "repeated"),
    3: ("inspirationTime", "uint32", "repeated"),
    4: ("leakage", "uint32", "repeated"),
    5: ("epap", "uint32", "repeated"),
    6: ("ipap", "uint32", "repeated"),
    7: ("totalBreathCount", "uint32", "optional"),
    8: ("mandatoryBreathCount", "uint32", "optional"),
    9: ("tidalVolume", "uint32", "repeated"),
    10: ("inspirationTimeRelative", "uint32", "repeated"),
    11: ("spO2", "uint32", "repeated"),
    12: ("durationLeakageHigh", "uint32", "optional"),
    13: ("heartRate", "uint32", "repeated"),
    14: ("durationSoftStart", "uint32", "optional"),
    15: ("durationSoftStop", "uint32", "optional"),
    16: ("airTrapBreathCount", "uint32", "optional"),
    17: ("exspirationTime", "uint32", "repeated"),
    18: ("mandatoryBreathingFrequency", "uint32", "repeated"),
    19: ("eventStatistics", "message", "optional"),
    20: ("tiMinInspirationCount", "uint32", "optional"),
    21: ("tiMaxInspirationCount", "uint32", "optional"),
    22: ("timedExspirationCount", "uint32", "optional"),
    23: ("spontanExspirationCount", "uint32", "optional"),
    24: ("ineffectiveEffortCount", "uint32", "optional"),
    25: ("shortTriggerDelayCount", "uint32", "optional"),
    26: ("durationArtefact", "uint32", "optional"),
    27: ("rsbi", "uint32", "repeated"),
    28: ("durationMaskOff", "uint32", "optional"),
}
_EVENT_STATISTICS_SCHEMA = {
    1: ("apneaObtructive", "uint32", "optional"),
    2: ("apneaUnclassifiedLeak", "uint32", "optional"),
    3: ("apneaUnclassifiedPressure", "uint32", "optional"),
    4: ("hypopneaObstructive", "uint32", "optional"),
    5: ("hypopneaCentral", "uint32", "optional"),
    6: ("hypopneaUnclassifiedLeak", "uint32", "optional"),
    7: ("earlyCyclings", "uint32", "optional"),
    8: ("leakageEnd", "uint32", "optional"),
}


def _schema_name(schema: dict, field_id: str | int) -> str | None:
    item = schema.get(int(field_id))
    return item[0] if item else None


def _decode_packed_varints(payload: bytes) -> list[int]:
    """Decode a packed repeated uint32 payload (also accepts empty payloads)."""
    values = []
    offset = 0
    while offset < len(payload):
        value, offset = _varint(payload, offset)
        values.append(value)
    return values


def _parse_scalar_message(payload: bytes, schema: dict) -> tuple[dict, list[dict]]:
    """Parse an all-scalar submessage, retaining field numbers and unknowns."""
    raw_fields: dict[str, list] = {}
    unknown_fields = []
    for number, wire, value in _fields(payload):
        spec = schema.get(number)
        if spec and spec[1] == "string" and wire == 2:
            raw_fields.setdefault(str(number), []).append(value.decode("utf-8", errors="replace"))
        elif spec and spec[1] == "uint32" and wire == 0:
            raw_fields.setdefault(str(number), []).append(int(value))
        else:
            unknown_fields.append({
                "field_id": number,
                "wire_type": wire,
                "raw_hex": value.hex() if isinstance(value, bytes) else None,
                "value": int(value) if wire == 0 else None,
            })
    return raw_fields, unknown_fields


def _parse_event_statistics(payload: bytes) -> dict:
    raw_fields, unknown_fields = _parse_scalar_message(payload, _EVENT_STATISTICS_SCHEMA)
    fields_named = {
        _schema_name(_EVENT_STATISTICS_SCHEMA, field_id): values
        for field_id, values in raw_fields.items()
    }
    return {
        "raw_fields": raw_fields,
        "fields_named": fields_named,
        "unknown_fields": unknown_fields,
    }


def _parse_program_statistics(payload: bytes, program_index: int) -> dict:
    fields: dict[str, list] = {}
    unknown_fields = []
    event_statistics = None
    repeated_uint32 = {
        number for number, (_, value_type, cardinality) in _STATISTICS_PER_PROGRAM_SCHEMA.items()
        if value_type == "uint32" and cardinality == "repeated"
    }
    scalar_uint32 = {
        number for number, (_, value_type, cardinality) in _STATISTICS_PER_PROGRAM_SCHEMA.items()
        if value_type == "uint32" and cardinality == "optional"
    }

    for number, wire, value in _fields(payload):
        key = str(number)
        if number == 19 and wire == 2:
            event_statistics = _parse_event_statistics(value)
            fields.setdefault(key, []).append(event_statistics["raw_fields"])
        elif number in repeated_uint32:
            if wire == 0:
                fields.setdefault(key, []).append(int(value))
            elif wire == 2:
                # Protobuf 2.6.1 normally emits unpacked proto2 repeated fields;
                # accept packed encoding as well for forward compatibility.
                fields.setdefault(key, []).extend(_decode_packed_varints(value))
            else:
                unknown_fields.append({"field_id": number, "wire_type": wire, "raw_hex": value.hex() if isinstance(value, bytes) else None})
        elif number in scalar_uint32 and wire == 0:
            fields.setdefault(key, []).append(int(value))
        else:
            unknown_fields.append({
                "field_id": number,
                "wire_type": wire,
                "raw_hex": value.hex() if isinstance(value, bytes) else None,
                "value": int(value) if wire == 0 else None,
            })

    fields_named = {
        _schema_name(_STATISTICS_PER_PROGRAM_SCHEMA, field_id): values
        for field_id, values in fields.items()
        if _schema_name(_STATISTICS_PER_PROGRAM_SCHEMA, field_id) is not None
    }
    event_fields_named = event_statistics["fields_named"] if event_statistics else {}
    return {
        "program_index": program_index,
        "protobuf_message": "StatisticsPerProgram",
        "fields": fields,
        "fields_named": fields_named,
        "event_statistics": event_statistics,
        "event_statistics_named": event_fields_named,
        "unknown_fields": unknown_fields,
    }


def _parse_statistic_exchange(payload: bytes, exchange_index: int) -> dict:
    raw_fields: dict[str, list] = {}
    histogram_blocks = []
    unknown_fields = []
    repeated_uint32 = {
        number for number, (_, value_type, cardinality) in _STATISTIC_EXCHANGE_SCHEMA.items()
        if value_type == "uint32" and cardinality == "repeated"
    }
    for number, wire, value in _fields(payload):
        if number == 8 and wire == 2:
            block = _parse_program_statistics(value, len(histogram_blocks))
            histogram_blocks.append(block)
        elif number in repeated_uint32 and wire == 0:
            raw_fields.setdefault(str(number), []).append(int(value))
        elif number in repeated_uint32 and wire == 2:
            raw_fields.setdefault(str(number), []).extend(_decode_packed_varints(value))
        elif number in _STATISTIC_EXCHANGE_SCHEMA and _STATISTIC_EXCHANGE_SCHEMA[number][1] == "uint32" and wire == 0:
            raw_fields.setdefault(str(number), []).append(int(value))
        else:
            unknown_fields.append({
                "field_id": number,
                "wire_type": wire,
                "raw_hex": value.hex() if isinstance(value, bytes) else None,
                "value": int(value) if wire == 0 else None,
            })

    timestamps = raw_fields.get("1", [])
    fields_named = {
        _schema_name(_STATISTIC_EXCHANGE_SCHEMA, field_id): values
        for field_id, values in raw_fields.items()
        if _schema_name(_STATISTIC_EXCHANGE_SCHEMA, field_id) is not None
    }
    fields_named["programStatistics"] = histogram_blocks
    record = {
        "exchange_index": exchange_index,
        "protobuf_message": "StatisticExchange",
        "raw_fields": raw_fields,
        "fields_named": fields_named,
        # Backwards-compatible key; each block is a schema-defined
        # StatisticsPerProgram message (not an anonymous nested blob).
        "histogram_blocks": histogram_blocks,
        "unknown_fields": unknown_fields,
    }
    if timestamps:
        ts = timestamps[0]
        record["timestamp_unix"] = ts
        record["timestamp_utc"] = datetime.fromtimestamp(ts, timezone.utc).isoformat()
    return record


def decode_statistic(path: str | Path) -> dict:
    """Decode the vendor StatisticFile envelope and StatisticsPerProgram blocks.

    Field IDs, names and cardinalities come from the compiled protobuf
    descriptor embedded in MCC.P32StatisticReader.dll. Repeated uint32 values
    are retained as histogram bins; the descriptor does not describe their
    physical bin coordinates or units.
    """
    raw = Path(path).read_bytes()
    top = list(_fields(raw))
    version = None
    records = []
    infobox = None
    configuration_json = None
    blower_using_time = None
    device_using_time = None
    unknown_top_level_fields = []

    for number, wire, value in top:
        if number == 1 and wire == 2:
            version = value.decode("utf-8", errors="replace")
        elif number == 2 and wire == 2:
            records.append(_parse_statistic_exchange(value, len(records)))
        elif number == 3 and wire == 2:
            infobox_raw, infobox_unknown = _parse_scalar_message(value, _STATISTIC_INFOBOX_SCHEMA)
            infobox = {
                _schema_name(_STATISTIC_INFOBOX_SCHEMA, field_id): values[0] if len(values) == 1 else values
                for field_id, values in infobox_raw.items()
                if _schema_name(_STATISTIC_INFOBOX_SCHEMA, field_id) is not None
            }
            if infobox_unknown:
                infobox["unknown_fields"] = infobox_unknown
            parameter_text = infobox.get("Parameter")
            if isinstance(parameter_text, str):
                try:
                    configuration_json = json.loads(parameter_text)
                except json.JSONDecodeError:
                    configuration_json = None
        elif number == 4 and wire == 0:
            blower_using_time = int(value)
        elif number == 5 and wire == 0:
            device_using_time = int(value)
        else:
            unknown_top_level_fields.append({
                "field_id": number,
                "wire_type": wire,
                "raw_hex": value.hex() if isinstance(value, bytes) else None,
                "value": int(value) if wire == 0 else None,
            })

    if not version or not records:
        raise WMEDFError("Unsupported or empty statistic.proto payload")
    timestamps = [r["timestamp_unix"] for r in records if "timestamp_unix" in r]
    return {
        "format": "prisma_statistic_proto",
        "format_version": version,
        "record_count": len(records),
        "first_record_utc": datetime.fromtimestamp(min(timestamps), timezone.utc).isoformat() if timestamps else None,
        "last_record_utc": datetime.fromtimestamp(max(timestamps), timezone.utc).isoformat() if timestamps else None,
        "statistic_infobox": infobox,
        "blower_using_time": blower_using_time,
        "device_using_time": device_using_time,
        # Parameter is a JSON document inside the schema-defined infobox.
        # Preserve the original Parameter string in statistic_infobox as well.
        "configuration_json": configuration_json,
        "records": records,
        "protobuf_schema": {
            "source": "embedded FileDescriptorProto extracted from vendor-supplied MCC.P32StatisticReader.dll",
            "source_component_version": "prismaTS DCM 6.3.0 (provided binary set)",
            "source_sha256": "317c344532af27d36982f76d341afcfba562b83aba38474cd19c428c021c74d1",
            "file": "statistic.proto",
            "package": "statisticFileFormat",
            "syntax": "proto2_default (the embedded descriptor has no explicit syntax declaration)",
            "messages": {
                "StatisticFile": {str(k): {"name": v[0], "type": v[1], "cardinality": v[2]} for k, v in _STATISTIC_FILE_SCHEMA.items()},
                "StatisticInfobox": {str(k): {"name": v[0], "type": v[1], "cardinality": v[2]} for k, v in _STATISTIC_INFOBOX_SCHEMA.items()},
                "StatisticExchange": {str(k): {"name": v[0], "type": v[1], "cardinality": v[2]} for k, v in _STATISTIC_EXCHANGE_SCHEMA.items()},
                "StatisticsPerProgram": {str(k): {"name": v[0], "type": v[1], "cardinality": v[2]} for k, v in _STATISTICS_PER_PROGRAM_SCHEMA.items()},
                "EventStatistics": {str(k): {"name": v[0], "type": v[1], "cardinality": v[2]} for k, v in _EVENT_STATISTICS_SCHEMA.items()},
            },
            "name_and_wire_type_status": "extracted_from_vendor_embedded_protobuf_descriptor",
            "histogram_bin_edges_and_units_status": "not_defined_in_this_protobuf_descriptor",
        },
        "unknown_top_level_fields": unknown_top_level_fields,
        "field_semantics": "vendor_protobuf_names_and_cardinalities_confirmed; units_and_calculation_rules_not_fully_defined",
        "histogram_semantics": "repeated_uint32_fields_in_StatisticsPerProgram_are_preserved_as_indexed_histogram_counts; bin_axes_are_not_encoded_in_this_schema",
        "histogram_structure": "StatisticFile.field_2 StatisticExchange; StatisticExchange.field_8 repeated StatisticsPerProgram; field IDs and names are schema-confirmed",
    }


def _histogram_quantile_bin(counts: list[int], percentile: float) -> int | None:
    """Return the zero-based bin containing a percentile (not its value)."""
    if not 0 < percentile <= 100:
        raise ValueError("percentile must be in (0, 100]")
    total = sum(int(v) for v in counts)
    if total <= 0:
        return None
    target = total * percentile / 100.0
    cumulative = 0
    for index, count in enumerate(counts):
        cumulative += int(count)
        if cumulative >= target:
            return index
    return len(counts) - 1



# Histogram interpretation catalogue for prisma VENT40 statistic.proto.
# Field names and cardinalities are vendor-descriptor confirmed above. This
# catalogue contains only the additional empirical axis/coordinate evidence;
# the Protobuf descriptor itself does not encode histogram edges or units.
_HISTOGRAM_CATALOG = {
    # The protobuf field name is now known from the vendor descriptor for all
    # arrays. The entries below describe only empirical axes/aliases.
    "1": {
        "status": "schema_name_confirmed_axis_unresolved",
        "confidence": "vendor_name_confirmed_axis_unknown",
        "note": "Vendor field name is minuteVolume; bin edges, scale and units are not present in the protobuf descriptor.",
    },
    "2": {
        "status": "empirical_mapping_high_confidence",
        "name": "respiratory_frequency_all_cycles",
        "unit": "breaths/min",
        "confidence": "high_empirical",
        "axis": {"kind": "upper_edge", "origin": 0.0, "step": 1.0},
        "note": "Vendor field name is breathingFrequency. Reconstructed from WMEDF Frequency at the empirically aligned cycle sample; exact vendor bin-edge convention is unpublished.",
    },
    "3": {
        "status": "empirical_mapping_high_confidence",
        "name": "inspiratory_time_Ti",
        "unit": "s",
        "confidence": "high_empirical",
        "axis": {"kind": "bin_value", "origin": 0.3, "step": 0.1},
        "note": "Vendor field name is inspirationTime. The 0.1 s coordinate is inferred from the interval between the preceding Breath Phase falling edge and the current rising edge; index = round(Ti_s*10)-3.",
    },
    "4": {
        "status": "schema_name_confirmed_axis_unresolved",
        "confidence": "vendor_name_confirmed_axis_unknown",
        "note": "Vendor field name is leakage. The descriptor does not specify intentional/non-intentional leak subtype, units or bin edges; the earlier non-intentional-leak interpretation was not validated.",
    },
    "5": {
        "status": "empirical_mapping_anchor_only",
        "name": "EPAP_setpoint_candidate",
        "unit": "hPa",
        "confidence": "high_empirical_anchor",
        "observed_anchor": {"bin_index": 14, "value": 7.0},
        "note": "Vendor field name is epap. All cycles fall in bin 14 on all three nights; WMEDF EPAPsoll is 7.0 hPa. A complete axis/range has not been established from a single setpoint.",
    },
    "6": {
        "status": "empirical_mapping_anchor_only",
        "name": "IPAP_setpoint_candidate",
        "unit": "hPa",
        "confidence": "high_empirical_anchor",
        "observed_anchor": {"bin_index": 26, "value": 17.0},
        "note": "Vendor field name is ipap. All cycles fall in bin 26 on all three nights; WMEDF IPAPsoll is 17.0 hPa. A complete axis/range has not been established from a single setpoint.",
    },
    "9": {
        "status": "empirical_mapping_candidate",
        "name": "tidal_volume_candidate",
        "unit": "mL",
        "confidence": "medium_empirical",
        "axis": {"kind": "bin_center_hypothesis", "origin": 0.0, "step": 50.0},
        "note": "Vendor field name is tidalVolume. P50 bin maps to 400/250/350 mL on 27/28 Oct and 1 Nov, matching displayed prismaTS medians after 50 mL quantization. Per-cycle WMEDF reconstruction TVD is about 3.0%, 4.0%, and 10.4%; exact edge definition is not vendor-confirmed.",
    },
    "10": {
        "status": "schema_name_confirmed_axis_unresolved",
        "confidence": "vendor_name_confirmed_axis_unknown",
        "note": "Vendor field name is inspirationTimeRelative. The descriptor confirms the field name but not the relative-time scale or bin edges.",
    },
    "11": {
        "status": "schema_name_confirmed_empty_in_reference_sessions",
        "confidence": "vendor_name_confirmed_axis_unknown",
        "note": "Vendor field name is spO2. The 42-bin array is zero in all three reference sessions; its values/axis cannot be validated from these exports.",
    },
    "13": {
        "status": "schema_name_confirmed_empty_in_reference_sessions",
        "confidence": "vendor_name_confirmed_axis_unknown",
        "note": "Vendor field name is heartRate. The 26-bin array is zero in all three reference sessions; its values/axis cannot be validated from these exports.",
    },
    "17": {
        "status": "schema_name_confirmed_axis_unresolved",
        "confidence": "vendor_name_confirmed_axis_unknown",
        "note": "Vendor field name is exspirationTime (spelling preserved from descriptor). The previous Ti/T hypothesis is withdrawn; no complete time axis has been established.",
    },
    "18": {
        "status": "empirical_mapping_high_confidence",
        "name": "respiratory_frequency_controlled_cycles",
        "unit": "breaths/min",
        "confidence": "high_empirical",
        "axis": {"kind": "upper_edge", "origin": 0.0, "step": 1.0},
        "note": "Vendor field name is mandatoryBreathingFrequency. Its total equals mandatoryBreathCount (field 8); reconstruction against WMEDF Frequency on controlled cycles is strong. Vendor bin edges remain unpublished.",
    },
    "27": {
        "status": "schema_name_confirmed_axis_unresolved",
        "confidence": "vendor_name_confirmed_axis_unknown",
        "note": "Vendor field name is rsbi. Its bin values and scaling are not described in the protobuf descriptor.",
    },
}


def _histogram_axis_value(field_id: str, bin_index: int):
    """Return an explicitly labelled empirical coordinate, never for unknown bins."""
    meta = _HISTOGRAM_CATALOG.get(field_id, {})
    axis = meta.get("axis")
    if not axis:
        anchor = meta.get("observed_anchor")
        if anchor and bin_index == anchor.get("bin_index"):
            return anchor.get("value")
        return None
    return round(float(axis["origin"]) + bin_index * float(axis["step"]), 6)


def analyze_histogram_blocks(record: dict) -> list[dict]:
    """Describe every schema-defined histogram and scalar in each program.

    Field names/cardinalities come from the vendor protobuf descriptor.
    Coordinates remain null unless supported by empirical cross-validation.
    """
    result = []
    for block_index, block in enumerate(record.get("histogram_blocks", [])):
        fields = block.get("fields", {})
        histograms = []
        scalar_fields = {}
        scalar_fields_named = {}
        nested_fields = {}
        nested_fields_named = {}
        for field_id, values in fields.items():
            spec = _STATISTICS_PER_PROGRAM_SCHEMA.get(int(field_id))
            vendor_name = spec[0] if spec else None
            cardinality = spec[2] if spec else None
            value_type = spec[1] if spec else None
            is_schema_histogram = cardinality == "repeated" and value_type == "uint32"
            is_histogram = (
                isinstance(values, list)
                and all(isinstance(value, int) for value in values)
                and (is_schema_histogram or len(values) > 1)
            )
            if is_histogram:
                counts = [int(value) for value in values]
                meta = dict(_HISTOGRAM_CATALOG.get(field_id, {}))
                if not meta:
                    meta = {
                        "status": "schema_name_confirmed_axis_unresolved" if vendor_name else "unresolved",
                        "confidence": "vendor_name_confirmed_axis_unknown" if vendor_name else "none",
                        "note": "No empirical axis mapping is available for this field.",
                    }
                empirical_name = meta.get("name")
                quantile_bins = {
                    f"p{percentile:02d}_bin_index": _histogram_quantile_bin(counts, percentile)
                    for percentile in (5, 10, 25, 50, 75, 85, 90, 95, 99)
                }
                bins = []
                for index, count in enumerate(counts):
                    coordinate = _histogram_axis_value(field_id, index)
                    candidate_axis = meta.get("candidate_axis")
                    candidate_coordinate = None
                    if candidate_axis:
                        candidate_coordinate = round(
                            float(candidate_axis["origin"]) + index * float(candidate_axis["step"]), 6
                        )
                    bins.append({
                        "index": index,
                        "count": count,
                        "coordinate_estimate": coordinate,
                        "coordinate_unit": meta.get("unit") if coordinate is not None else None,
                        "candidate_coordinate_estimate": candidate_coordinate,
                        "candidate_coordinate_unit": candidate_axis.get("unit") if candidate_coordinate is not None else None,
                    })
                quantile_values = {}
                for percentile in (5, 10, 25, 50, 75, 85, 90, 95, 99):
                    index = quantile_bins[f"p{percentile:02d}_bin_index"]
                    quantile_values[f"p{percentile:02d}_coordinate_estimate"] = (
                        _histogram_axis_value(field_id, index) if index is not None else None
                    )
                    candidate_axis = meta.get("candidate_axis")
                    quantile_values[f"p{percentile:02d}_candidate_coordinate_estimate"] = (
                        round(float(candidate_axis["origin"]) + index * float(candidate_axis["step"]), 6)
                        if index is not None and candidate_axis else None
                    )
                histograms.append({
                    "field_id": field_id,
                    "protobuf_field_name": vendor_name,
                    "protobuf_name_confirmed": bool(vendor_name),
                    # Preserve prior empirical aliases for backwards compatibility.
                    "name": empirical_name or vendor_name,
                    "empirical_interpretation": empirical_name,
                    "status": meta.get("status", "schema_name_confirmed_axis_unresolved" if vendor_name else "unresolved"),
                    "confidence": meta.get("confidence", "vendor_name_confirmed_axis_unknown" if vendor_name else "none"),
                    "candidate": meta.get("candidate"),
                    "unit": meta.get("unit"),
                    "bin_count": len(counts),
                    "total_observations": sum(counts),
                    "nonzero_bins": sum(count > 0 for count in counts),
                    "zero_bins": sum(count == 0 for count in counts),
                    **quantile_bins,
                    **quantile_values,
                    "axis_hypothesis": meta.get("axis") or meta.get("candidate_axis") or meta.get("observed_anchor"),
                    "note": meta.get("note"),
                    "bins": bins,
                })
            elif (isinstance(values, list) and values
                  and all(isinstance(value, int) for value in values)
                  and (cardinality == "optional" or len(values) == 1)):
                scalar_value = int(values[-1])
                scalar_fields[field_id] = scalar_value
                scalar_fields_named[vendor_name or f"unknown_field_{field_id}"] = scalar_value
            elif isinstance(values, list) and values and isinstance(values[0], dict):
                nested_fields[field_id] = values
                if field_id == "19":
                    nested_fields_named["eventStatistics"] = [
                        {
                            _schema_name(_EVENT_STATISTICS_SCHEMA, nested_id) or f"unknown_field_{nested_id}": nested_values
                            for nested_id, nested_values in item.items()
                        }
                        for item in values
                    ]
                else:
                    nested_fields_named[vendor_name or f"unknown_field_{field_id}"] = values
        result.append({
            "block_index": block_index,
            "program_index": block.get("program_index", block_index),
            "protobuf_message": "StatisticsPerProgram",
            "populated": any(item["total_observations"] > 0 for item in histograms)
                or any(value != 0 for value in scalar_fields.values()),
            "histogram_count": len(histograms),
            "scalar_fields": scalar_fields,
            "scalar_fields_named": scalar_fields_named,
            "nested_fields": nested_fields,
            "nested_fields_named": nested_fields_named,
            "histograms": histograms,
        })
    return result


def _histogram_reconstruction(histogram: list[int], values, bin_count: int) -> dict:
    """Compare integer-valued observations with a raw count histogram."""
    import numpy as np

    target = np.asarray(histogram, dtype=np.int64)
    vals = np.asarray(values, dtype=float)
    vals = vals[np.isfinite(vals)]
    if vals.size:
        integer_bins = np.ceil(vals).astype(np.int64)
        valid = (integer_bins >= 0) & (integer_bins < bin_count)
        reconstructed = np.bincount(integer_bins[valid], minlength=bin_count)[:bin_count]
    else:
        valid = np.zeros(0, dtype=bool)
        reconstructed = np.zeros(bin_count, dtype=np.int64)
    if target.size != bin_count:
        return {"available": False, "reason": "histogram_length_mismatch"}
    l1 = int(np.abs(reconstructed - target).sum())
    total = int(target.sum())
    return {
        "available": True,
        "observations_reconstructed": int(valid.sum()),
        "histogram_total": total,
        "l1_count_error": l1,
        "total_variation_distance_percent": (100.0 * l1 / (2 * total)) if total else None,
        "reconstruction_method": "ceil(signal_value) to zero-based bin index",
    }


def validate_breath_cycle_histograms(statistic: dict, signals: dict, session_start: datetime, duration_seconds: float) -> dict:
    """Cross-validate empirical VENT40 statistics against WMEDF waveforms.

    Confirmed on the three supplied sessions (2026-10-27, 2026-10-28,
    2026-11-01):
      * Inner histogram-block field 7 equals the number of Breath Phase
        rising edges (one cycle start per edge).
      * Inner field 8 equals cycles not preceded by a Phase Trigger flag;
        this count reproduces prismaTS's displayed controlled-cycle percent.
      * Inner field 18 is a histogram with one entry per field-8 controlled
        cycle and the same 61-bin axis length as field 2.
      * Inner histogram fields 1,2,3,4,5,6,9,10,17,27 each sum to field 7.

    The vendor descriptor confirms the field names. Frequency, inspiratory
    time, controlled-cycle frequency, setpoint anchors and tidal-volume axes
    remain empirical interpretations. No complete vendor bin axes are inferred.
    """
    import numpy as np
    from datetime import timedelta

    phase = signals.get("Breath Phase")
    if phase is None:
        return {"status": "unavailable", "reason": "Breath Phase channel missing"}
    phase = np.asarray(phase, dtype=float)
    phase_rate = (phase.size / duration_seconds) if duration_seconds > 0 else 0.0
    cycle_starts = np.flatnonzero(np.diff(phase) > 0) + 1
    cycle_count = int(cycle_starts.size)

    # prisma daily records use a noon-to-noon therapy-day convention.
    therapy_day = session_start.date()
    if session_start.hour < 12:
        therapy_day -= timedelta(days=1)
    duration_minutes = round(duration_seconds / 60)
    candidates = [
        r for r in statistic.get("records", [])
        if r.get("timestamp_utc", "").startswith(therapy_day.isoformat())
        and r.get("raw_fields", {}).get("2", [None])[0] == duration_minutes
    ]
    if len(candidates) != 1:
        return {
            "status": "ambiguous" if candidates else "unmatched",
            "therapy_day": therapy_day.isoformat(),
            "duration_minutes_wmedf": duration_minutes,
            "matching_statistic_records": len(candidates),
            "breath_phase_rising_edges": cycle_count,
        }

    record = candidates[0]
    blocks = record.get("histogram_blocks", [])
    if not blocks:
        return {"status": "unavailable", "reason": "No histogram block in daily record"}
    fields = blocks[0].get("fields", {})

    def scalar(field_no: str):
        values = fields.get(field_no, [])
        return int(values[0]) if values and isinstance(values[0], int) else None

    def int_hist(field_no: str):
        values = fields.get(field_no, [])
        if values and len(values) > 1 and all(isinstance(v, int) for v in values):
            return [int(v) for v in values]
        return None

    protobuf_count = scalar("7")
    controlled_protobuf = scalar("8")
    count_matches = protobuf_count == cycle_count

    # The Phase Trigger flag one phase sample before the Breath Phase rising
    # edge marks a patient-triggered cycle in all three reference sessions.
    trigger = signals.get("Phase Trigger")
    triggered_cycles = None
    controlled_wmedf = None
    controlled_matches = None
    controlled_cycle_mask = None
    if trigger is not None and cycle_count:
        trigger = np.asarray(trigger, dtype=float)
        if trigger.size == phase.size:
            previous_indices = np.maximum(cycle_starts - 1, 0)
            previous_values = trigger[previous_indices]
            if np.isfinite(previous_values).all():
                controlled_cycle_mask = previous_values <= 0
                triggered_cycles = int(np.count_nonzero(~controlled_cycle_mask))
                controlled_wmedf = cycle_count - triggered_cycles
                controlled_matches = controlled_protobuf == controlled_wmedf

    # Collect only non-empty histogram arrays, preserving the raw field IDs.
    histogram_totals = {}
    histogram_population = {}
    for key, values in fields.items():
        values = int_hist(key)
        if values is None or sum(values) <= 0:
            continue
        total = int(sum(values))
        histogram_totals[key] = total
        if total == cycle_count:
            population = "all_cycles"
        elif controlled_protobuf is not None and total == controlled_protobuf:
            population = "controlled_cycles"
        else:
            population = "other_or_unknown"
        histogram_population[key] = population

    all_cycle_histogram_ids = ("1", "2", "3", "4", "5", "6", "9", "10", "17", "27")
    all_cycle_histograms_match = all(
        histogram_totals.get(key) == cycle_count for key in all_cycle_histogram_ids
    )
    field18 = int_hist("18")
    field2 = int_hist("2")
    controlled_histogram_matches = (
        controlled_protobuf is not None
        and field18 is not None
        and sum(field18) == controlled_protobuf
        and field2 is not None
        and len(field18) == len(field2)
    )

    # Empirical frequency reconstruction. The WMEDF Frequency channel is 1 Hz
    # while phase is 10 Hz. These fixed offsets reproduce the VENT40 raw
    # distributions on all three reference nights; offsets are alignment
    # diagnostics, not vendor-documented sampling semantics.
    def frequency_candidate(histogram, starts, offset_phase_samples, candidate_name):
        frequency = signals.get("Frequency")
        if histogram is None or frequency is None or phase_rate <= 0:
            return None
        freq = np.asarray(frequency, dtype=float)
        if not freq.size:
            return None
        frequency_rate = freq.size / duration_seconds
        if frequency_rate <= 0:
            return None
        indices = np.floor((starts + offset_phase_samples) / phase_rate * frequency_rate).astype(int)
        indices = np.clip(indices, 0, freq.size - 1)
        values = freq[indices]
        reconstruction = _histogram_reconstruction(histogram, values, len(histogram))
        p50 = _histogram_quantile_bin(histogram, 50)
        p95 = _histogram_quantile_bin(histogram, 95)
        return {
            "candidate_name": candidate_name,
            "confidence": "high_but_not_vendor_schema_confirmed",
            "p50_bin_index": p50,
            "p95_bin_index": p95,
            "wmedf_frequency_median_bpm": float(np.nanmedian(freq[np.isfinite(freq)])) if np.isfinite(freq).any() else None,
            "empirical_phase_sample_offset": offset_phase_samples,
            "signal_to_histogram_reconstruction": reconstruction,
            "warning": "The integer-bpm bin coordinate and fixed sample alignment are empirical; official bin edges are not available.",
        }

    frequency_all_candidate = frequency_candidate(
        field2, cycle_starts, -16, "respiratory_frequency_all_cycles"
    )
    frequency_controlled_candidate = None
    if field18 is not None and controlled_cycle_mask is not None:
        frequency_controlled_candidate = frequency_candidate(
            field18, cycle_starts[controlled_cycle_mask], 9,
            "respiratory_frequency_controlled_cycles",
        )

    # Field 3 candidate: phase is high during expiration. The interval from
    # the preceding falling edge (start of inspiration) to the current rising
    # edge (end of inspiration) reconstructs inspiratory time. Observed phase
    # rate is 10 Hz; bins are empirically indexed at 0.1 s with index 0=0.3 s.
    ti_candidate = None
    field3 = int_hist("3")
    if field3 is not None and phase_rate > 0:
        falling_edges = np.flatnonzero(np.diff(phase) < 0) + 1
        previous_falling = np.searchsorted(falling_edges, cycle_starts, side="left") - 1
        valid_cycles = previous_falling >= 0
        ti_samples = cycle_starts[valid_cycles] - falling_edges[previous_falling[valid_cycles]]
        ti_seconds = ti_samples / phase_rate
        ti_deciseconds = np.rint(ti_seconds * 10).astype(int)
        ti_bin_indices = ti_deciseconds - 3
        valid_bins = (ti_bin_indices >= 0) & (ti_bin_indices < len(field3))
        reconstructed = np.bincount(ti_bin_indices[valid_bins], minlength=len(field3))[:len(field3)]
        target = np.asarray(field3, dtype=np.int64)
        l1_error = int(np.abs(reconstructed - target).sum())
        total = int(target.sum())
        p50_bin = _histogram_quantile_bin(field3, 50)
        p95_bin = _histogram_quantile_bin(field3, 95)
        ti_candidate = {
            "candidate_name": "inspiratory_time_distribution",
            "confidence": "high_but_not_vendor_schema_confirmed",
            "bin_coordinate_hypothesis": "bin_index = round(Ti_seconds * 10) - 3; inferred 0.1 s bins starting at 0.3 s",
            "p50_bin_index": p50_bin,
            "p95_bin_index": p95_bin,
            "histogram_p50_seconds_hypothesis": ((p50_bin + 3) / 10) if p50_bin is not None else None,
            "histogram_p95_seconds_hypothesis": ((p95_bin + 3) / 10) if p95_bin is not None else None,
            "wmedf_phase_ti_median_seconds": float(np.median(ti_seconds)) if ti_seconds.size else None,
            "wmedf_phase_ti_p95_seconds": float(np.percentile(ti_seconds, 95)) if ti_seconds.size else None,
            "reconstructed_cycles": int(valid_bins.sum()),
            "histogram_total": total,
            "l1_count_error": l1_error,
            "total_variation_distance_percent": (100.0 * l1_error / (2 * total)) if total else None,
            "warning": "The 0.1 s bin origin is inferred by cross-validation against three WMEDF sessions; exact vendor bin-edge convention is undocumented.",
        }

    # Additional empirical checks for the setpoint anchors (fields 5/6) and
    # tidal-volume candidate (field 9). These are evidence annotations, not a
    # claim that the complete vendor bin edges have been recovered.
    def per_cycle_channel(channel_name: str):
        values = signals.get(channel_name)
        if values is None or phase_rate <= 0:
            return None
        values = np.asarray(values, dtype=float)
        rate = values.size / duration_seconds if duration_seconds > 0 else 0.0
        if rate <= 0 or not values.size:
            return None
        indices = np.floor(cycle_starts / phase_rate * rate).astype(int)
        indices = np.clip(indices, 0, values.size - 1)
        return values[indices]

    def compare_histogram_bins(histogram, bin_indices, method):
        if histogram is None or bin_indices is None:
            return {"available": False, "reason": "histogram_or_signal_missing"}
        target = np.asarray(histogram, dtype=np.int64)
        bins = np.asarray(bin_indices, dtype=float)
        finite = np.isfinite(bins)
        integer_bins = np.zeros(bins.shape, dtype=np.int64)
        integer_bins[finite] = np.rint(bins[finite]).astype(np.int64)
        valid = finite & (integer_bins >= 0) & (integer_bins < len(target))
        reconstructed = np.bincount(integer_bins[valid], minlength=len(target))[:len(target)]
        omitted = int(np.count_nonzero(finite & ~valid))
        l1 = int(np.abs(reconstructed - target).sum()) + omitted
        total = int(target.sum())
        return {
            "available": True,
            "reconstructed_observations": int(valid.sum()),
            "omitted_observations": omitted,
            "histogram_total": total,
            "l1_count_error": l1,
            "total_variation_distance_percent": 100.0 * l1 / (2 * total) if total else None,
            "reconstruction_method": method,
        }

    epap_samples = per_cycle_channel("EPAPsoll")
    ipap_samples = per_cycle_channel("IPAPsoll")
    field5_hist = int_hist("5")
    field6_hist = int_hist("6")
    epap_anchor_check = compare_histogram_bins(
        field5_hist, np.asarray(epap_samples) / 0.5 if epap_samples is not None else None,
        "round(EPAPsoll_hPa / 0.5); this validates the observed 7 hPa anchor only",
    )
    ipap_anchor_check = compare_histogram_bins(
        field6_hist, (np.asarray(ipap_samples) - 4.0) / 0.5 if ipap_samples is not None else None,
        "round((IPAPsoll_hPa - 4) / 0.5); this validates the observed 17 hPa anchor only",
    )

    tidal_samples = per_cycle_channel("Tidal Volume")
    field9_hist = int_hist("9")
    tidal_volume_candidate = None
    if field9_hist is not None and tidal_samples is not None:
        tv_bins = np.asarray(tidal_samples, dtype=float) / 50.0
        tidal_reconstruction = compare_histogram_bins(
            field9_hist, tv_bins, "round(Tidal Volume_mL / 50); empirically sampled at cycle-start second"
        )
        p50_bin = _histogram_quantile_bin(field9_hist, 50)
        tidal_volume_candidate = {
            "candidate_name": "tidal_volume_distribution",
            "confidence": "medium_empirical_candidate",
            "p50_bin_index": p50_bin,
            "p50_mL_hypothesis": p50_bin * 50.0 if p50_bin is not None else None,
            "wmedf_cycle_start_median_mL": float(np.nanmedian(tidal_samples)) if np.isfinite(tidal_samples).any() else None,
            "signal_to_histogram_reconstruction": tidal_reconstruction,
            "warning": "The 50 mL bin width is inferred from three prismaTS median values and WMEDF; TVD remains above 10% on the shortest session and exact bin-edge convention is unconfirmed.",
        }

    controlled_pct = None
    if protobuf_count and controlled_protobuf is not None:
        controlled_pct = controlled_protobuf / protobuf_count * 100.0

    checks = [count_matches, all_cycle_histograms_match]
    if controlled_matches is not None:
        checks.append(controlled_matches)
    if controlled_protobuf is not None:
        checks.append(controlled_matches is True)
        checks.append(controlled_histogram_matches)
    status = "validated" if all(checks) else "partial_or_mismatch"

    return {
        "status": status,
        "therapy_day": therapy_day.isoformat(),
        "duration_minutes_wmedf": duration_minutes,
        "breath_phase_rising_edges": cycle_count,
        "protobuf_field_7": protobuf_count,
        "protobuf_field_7_cycle_count": protobuf_count,
        "cycle_count_matches": count_matches,
        "phase_triggered_cycles": triggered_cycles,
        "wmedf_controlled_cycles": controlled_wmedf,
        "protobuf_field_8_controlled_cycle_count": controlled_protobuf,
        "controlled_cycle_count_matches": controlled_matches,
        "controlled_cycle_percentage": controlled_pct,
        "histogram_totals": histogram_totals,
        "histogram_populations": histogram_population,
        "histogram_analysis": analyze_histogram_blocks(record),
        "histogram_semantic_status": "vendor_field_names_confirmed; empirical_axes_partial; raw_bin_counts_preserved",
        "all_histograms_match_cycle_count": all_cycle_histograms_match,
        "all_cycle_histograms_match_cycle_count": all_cycle_histograms_match,
        "all_cycle_histogram_field_ids": list(all_cycle_histogram_ids),
        "controlled_histogram_field_18_total": histogram_totals.get("18"),
        "controlled_histogram_field_18_matches_field_8": controlled_histogram_matches,
        "epap_setpoint_histogram_candidate_field_5": {"confidence": "high_empirical_anchor_only", "reconstruction": epap_anchor_check, "observed_anchor": {"bin_index": 14, "EPAP_hPa": 7.0}},
        "ipap_setpoint_histogram_candidate_field_6": {"confidence": "high_empirical_anchor_only", "reconstruction": ipap_anchor_check, "observed_anchor": {"bin_index": 26, "IPAP_hPa": 17.0}},
        "tidal_volume_histogram_candidate_field_9": tidal_volume_candidate,
        "frequency_histogram_candidate_field_2": frequency_all_candidate,
        "controlled_frequency_histogram_candidate_field_18": frequency_controlled_candidate,
        "inspiratory_time_histogram_candidate_field_3": ti_candidate,
        "scope": "vendor Protobuf names and cardinalities confirmed from embedded descriptor; field_7/8 cycle counts and field_18 controlled population cross-validated on three reference sessions; fields_2/3/5/6/9/18 include explicitly qualified empirical axis evidence; exact manufacturer histogram edges/units remain unresolved",
    }


def validate_statistic_event_counts(statistic: dict, events: list[dict], session_start: datetime, duration_seconds: float) -> dict:
    """Cross-check schema-named EventStatistics counters against XML events.

    Protobuf field names/numbers are vendor-descriptor confirmed. The
    corresponding RespEvent IDs are empirical associations cross-checked on
    the three supplied VENT40 sessions; the protobuf schema does not define
    the XML event-ID namespace.
    """
    from datetime import timedelta
    from collections import Counter

    therapy_day = session_start.date()
    if session_start.hour < 12:
        therapy_day -= timedelta(days=1)
    duration_minutes = round(duration_seconds / 60)
    candidates = [
        r for r in statistic.get("records", [])
        if r.get("timestamp_utc", "").startswith(therapy_day.isoformat())
        and r.get("raw_fields", {}).get("2", [None])[0] == duration_minutes
    ]
    if len(candidates) != 1:
        return {
            "status": "ambiguous" if candidates else "unmatched",
            "therapy_day": therapy_day.isoformat(),
            "duration_minutes_wmedf": duration_minutes,
            "matching_statistic_records": len(candidates),
        }

    blocks = candidates[0].get("histogram_blocks", [])
    if not blocks:
        return {"status": "unavailable", "reason": "No StatisticsPerProgram block in daily record"}
    field19 = blocks[0].get("fields", {}).get("19", [])
    if not field19 or not isinstance(field19[0], dict):
        return {"status": "unavailable", "reason": "EventStatistics field 19 is missing"}

    paired_counts = Counter(
        str(event.get("event_id"))
        for event in events
        if event.get("pairing_status") == "paired"
    )
    confirmed_empirical_mapping = {
        "1": ("apneaObtructive", "101"),
        "4": ("hypopneaObstructive", "111"),
        "5": ("hypopneaCentral", "112"),
        "8": ("leakageEnd", "330"),
    }
    comparisons = {}
    for protobuf_field, (protobuf_name, event_id) in confirmed_empirical_mapping.items():
        raw = field19[0].get(protobuf_field, [])
        protobuf_count = int(raw[0]) if raw and isinstance(raw[0], int) else None
        xml_count = int(paired_counts.get(event_id, 0))
        comparisons[protobuf_field] = {
            "protobuf_field_name": protobuf_name,
            "protobuf_count": protobuf_count,
            "xml_event_id": event_id,
            "xml_paired_count": xml_count,
            "matches": protobuf_count == xml_count,
        }
    matched = all(item["matches"] for item in comparisons.values())
    unmapped = {
        key: value for key, value in field19[0].items()
        if key not in confirmed_empirical_mapping
    }
    return {
        "status": "validated" if matched else "partial_or_mismatch",
        "therapy_day": therapy_day.isoformat(),
        "protobuf_message": "EventStatistics",
        "field_names_and_numbers": "vendor_descriptor_confirmed",
        "xml_event_id_associations": "empirically_cross_checked_on_three_reference_sessions",
        "source": "first StatisticsPerProgram.EventStatistics message",
        "xml_counting_rule": "paired events only, grouped by event_id",
        "comparisons": comparisons,
        "unmapped_event_statistics_fields_preserved": unmapped,
        "warning": "The Protobuf field names are confirmed; the mapping from these counters to RespEvent XML IDs is an empirical cross-check, not part of the Protobuf schema.",
    }
