from __future__ import annotations

import os
from pathlib import Path


def read_secret_from_file(
    secret_file_name: str,
    *,
    env_name: str | None = None,
    required: bool = True,
) -> str:
    """Read a mounted secret, with an environment fallback for local runs."""
    if env_name:
        value = os.getenv(env_name)
        if value:
            return value.strip()

    configured_path = os.getenv(f"{secret_file_name}_FILE")
    candidates = [Path(configured_path)] if configured_path else []
    candidates.append(Path("/var/run/secrets") / secret_file_name)
    for path in candidates:
        if path.is_file():
            value = path.read_text(encoding="utf-8").strip()
            if value:
                return value

    if required:
        searched = ", ".join(str(path) for path in candidates)
        raise FileNotFoundError(
            f"Secret {secret_file_name} absent (fichiers vérifiés: {searched})"
        )
    return ""
