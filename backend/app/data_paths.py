"""Cross-platform resolution for DeepPanda persistent `AI_DATA_DIR`, `MODELS_DIR`, and `RUNTIMES_DIR`.

Prevents bare `"/data"`, `"/models"`, or `"/runtimes"` defaults from leaking onto Windows
drive roots (`C:\\data`, `F:\\data`) when running outside Linux containers.
"""

from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _is_linux_container() -> bool:
    if os.name == "nt":
        return False
    return Path("/.dockerenv").exists() or Path("/run/.containerenv").exists()


def resolve_ai_data_dir(explicit: str | Path | None = None) -> Path:
    """Return the active persistent data directory without polluting Windows drive roots."""
    if explicit is not None and str(explicit).strip():
        return Path(explicit).expanduser().resolve()
    env_val = os.getenv("AI_DATA_DIR", "").strip()
    if env_val:
        return Path(env_val).expanduser().resolve()
    if _is_linux_container() or (os.name != "nt" and Path("/data").is_dir()):
        return Path("/data").resolve()
    return (REPO_ROOT / "data").resolve()


def resolve_models_dir(explicit: str | Path | None = None) -> Path:
    """Return the active local model weights directory (`/models` in Docker, `<repo>/models` on host)."""
    if explicit is not None and str(explicit).strip():
        return Path(explicit).expanduser().resolve()
    env_val = os.getenv("DEEPPANDA_MODELS_DIR", "").strip() or os.getenv("MODELS_DIR", "").strip()
    if env_val:
        return Path(env_val).expanduser().resolve()
    if _is_linux_container() or (os.name != "nt" and Path("/models").is_dir()):
        return Path("/models").resolve()
    return (REPO_ROOT / "models").resolve()


def resolve_runtimes_dir(explicit: str | Path | None = None) -> Path:
    """Return the active local runtimes directory (`/runtimes` in Docker, `<repo>/runtimes` on host)."""
    if explicit is not None and str(explicit).strip():
        return Path(explicit).expanduser().resolve()
    env_val = os.getenv("DEEPPANDA_RUNTIMES_DIR", "").strip()
    if env_val:
        return Path(env_val).expanduser().resolve()
    if _is_linux_container() or (os.name != "nt" and Path("/runtimes").is_dir()):
        return Path("/runtimes").resolve()
    return (REPO_ROOT / "runtimes").resolve()
