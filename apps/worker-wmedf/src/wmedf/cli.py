from __future__ import annotations
import argparse, json
from pathlib import Path
import pandas as pd
from .decoder import read_header, decode_signals, signals_to_frame, parse_events, session_metadata, summarize, summarize_events
from .statistic import decode_statistic, validate_breath_cycle_histograms, validate_statistic_event_counts


def main():
    parser = argparse.ArgumentParser(description="Decode Löwenstein prisma VENT WMEDF files")
    parser.add_argument("wmedf", type=Path)
    parser.add_argument("--events", type=Path)
    parser.add_argument("--therapy-log", type=Path, help="Optional device logs/therapy.log for boundary cross-check")
    parser.add_argument("--statistic", type=Path, help="Optional prisma statistic.proto export")
    parser.add_argument("--out", type=Path, default=Path("/output"))
    parser.add_argument("--include-debug", action="store_true")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    header, signals = decode_signals(args.wmedf)
    metadata = session_metadata(header, args.events, args.therapy_log, args.wmedf.name)
    summary = summarize(header, signals, metadata)
    (args.out / "header.json").write_text(json.dumps(header.to_dict(), indent=2, ensure_ascii=False))
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False))
    frame = signals_to_frame(header, signals, include_debug=args.include_debug)
    frame.to_csv(args.out / "signals.csv", index=False)
    try:
        frame.to_parquet(args.out / "signals.parquet", index=False)
    except ImportError:
        pass
    statistic = None
    if args.statistic:
        statistic = decode_statistic(args.statistic)
        summary["statistic_proto"] = {k: v for k, v in statistic.items() if k not in ("records", "configuration_json")}
        summary["breath_cycle_validation"] = validate_breath_cycle_histograms(statistic, signals, header.start_datetime, summary["duration_seconds"])
        (args.out / "statistic.json").write_text(json.dumps(statistic, indent=2, ensure_ascii=False))
        (args.out / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False))
    if args.events:
        events = parse_events(args.events, header.start_datetime)
        summary["event_summary"] = summarize_events(
            events, summary["duration_seconds"]
        )
        if statistic is not None:
            summary["protobuf_event_validation"] = validate_statistic_event_counts(
                statistic, events, header.start_datetime, summary["duration_seconds"]
            )
        (args.out / "events.json").write_text(json.dumps(events, indent=2, ensure_ascii=False))
        pd.DataFrame(events).to_csv(args.out / "events.csv", index=False)
        (args.out / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False))
    print(json.dumps({"status":"ok", "summary":summary, "output":str(args.out)}, ensure_ascii=False))

if __name__ == "__main__":
    main()
