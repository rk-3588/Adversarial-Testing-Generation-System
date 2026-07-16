"""Small dependency-free loader for role-specific OpenAI-compatible settings."""

from __future__ import annotations

import os
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


def load_env_file(path: str | Path | None, *, override: bool = True) -> Path | None:
    """Load simple KEY=VALUE entries and return the resolved path when present."""
    if not path:
        return None
    env_path = Path(path).expanduser()
    if not env_path.is_absolute():
        env_path = (ROOT / env_path).resolve()
    if not env_path.exists():
        return None

    for raw_line in env_path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key:
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        if override or key not in os.environ:
            os.environ[key] = value
    return env_path
