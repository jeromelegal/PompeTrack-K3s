#!/usr/bin/env python3
"""Validate the supplied VENT40 sample files against prismaTS report values."""
import json
import sys
from pathlib import Path
import numpy as np
from wmedf.decoder import decode_signals, parse_events, summarize


def main():
    if len(sys.argv) not in (3, 4):
        raise SystemExit("usage: validate_examples.py SESSION.wmedf event_SESSION.xml [out.json]")
    signal_path, event_path = map(Path, sys.argv[1:3])
    header, signals = decode_signals(signal_path)
    report = summarize(header, signals)
    report["events"] = parse_events(event_path, header.start_datetime)
    report["prismats_reference_2026_11_01"] = {
        "duration_seconds": 1 * 3600 + 54 * 60,
        "epap_median_cmH2O": 7,
        "ipap_median_cmH2O": 17,
        "respiratory_rate_median_bpm": 16,
        "tidal_volume_median_ml": 350,
        "minute_ventilation_median_l_min": 6,
        "controlled_cycles_percent": 97,
        "ahi_per_hour": 1,
        "unintentional_leak_median_l_min": 25,
        "unintentional_leak_p95_l_min": 35,
        "ti_median_seconds": 1.2,
        "ti_t_median_percent": 31,
    }
    report["comparison"] = {
        "epap_median_matches": bool(np.isclose(np.median(signals["EPAPsoll"]), 7, atol=0.1)),
        "ipap_median_matches": bool(np.isclose(np.median(signals["IPAPsoll"]), 17, atol=0.1)),
        "frequency_median_matches": bool(np.isclose(np.median(signals["Frequency"]), 16, atol=0.1)),
        "tidal_volume_approx_matches": bool(np.isclose(np.median(signals["Tidal Volume"]), 350, atol=10)),
        "minute_volume_approx_matches": bool(np.isclose(np.median(signals["Minute Volume"]), 6, atol=0.5)),
        "leak_median_matches": bool(np.isclose(np.median(signals["Leakage Flow"]), 25, atol=2)),
    }
    out = json.dumps(report, indent=2, ensure_ascii=False)
    if len(sys.argv) == 4:
        Path(sys.argv[3]).write_text(out)
    print(out)

if __name__ == "__main__":
    main()
