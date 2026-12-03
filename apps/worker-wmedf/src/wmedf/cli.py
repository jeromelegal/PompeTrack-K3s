from __future__ import annotations

import argparse
import json
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Sequence

from .exporter import VERSION, build_session_export


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="wmedf-decode",
        description=(
            "Decode a Löwenstein prisma VENT WMEDF session using the same "
            "v0.3.1 export contract as the HTTP API."
        ),
    )
    parser.add_argument("wmedf", type=Path, help="Source WMEDF file")
    parser.add_argument("--events", type=Path, help="Optional RespEvent XML file")
    parser.add_argument(
        "--therapy-log", type=Path,
        help="Optional device therapy.log for recording-boundary cross-checks",
    )
    parser.add_argument(
        "--statistic", type=Path,
        help="Optional prisma statistic.proto export",
    )
    parser.add_argument(
        "--out", type=Path, default=Path("/output"),
        help="Output directory (default: /output)",
    )
    parser.add_argument(
        "--zip", action="store_true", dest="create_zip",
        help="Also create a ZIP beside the output directory",
    )
    parser.add_argument(
        "--zip-path", type=Path,
        help="Create the export ZIP at this exact path (implies --zip)",
    )
    parser.add_argument("--version", action="version", version=f"worker-wmedf {VERSION}")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    for label, path in (
        ("WMEDF", args.wmedf),
        ("events XML", args.events),
        ("therapy log", args.therapy_log),
        ("statistic Protobuf", args.statistic),
    ):
        if path is not None and not path.is_file():
            parser.error(f"{label} file does not exist or is not a regular file: {path}")

    if args.out.exists() and not args.out.is_dir():
        parser.error(f"Output path exists and is not a directory: {args.out}")

    try:
        result = build_session_export(
            args.wmedf,
            args.out,
            args.events,
            args.therapy_log,
            args.statistic,
            signal_filename=args.wmedf.name,
            events_filename=args.events.name if args.events else None,
            therapy_log_filename=args.therapy_log.name if args.therapy_log else None,
            statistic_filename=args.statistic.name if args.statistic else None,
        )

        zip_path = args.zip_path
        if zip_path is not None or args.create_zip:
            if zip_path is None:
                zip_path = args.out.parent / f"{args.out.name}.zip"
            zip_path.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(
                zip_path, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=3
            ) as archive:
                for name in result["files"]:
                    archive.write(args.out / name, arcname=name)

    except (OSError, ValueError, ImportError, ET.ParseError) as exc:
        parser.exit(2, f"{parser.prog}: error: {exc}\n")

    payload = {
        "status": "ok",
        "version": VERSION,
        "session_id": result["session_id"],
        "output": str(args.out),
        "archive": str(zip_path) if zip_path is not None else None,
        "files": result["files"],
        "summary": result["summary"],
    }
    print(json.dumps(payload, ensure_ascii=False, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
