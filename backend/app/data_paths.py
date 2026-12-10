"""Cross-platform resolution for DeepPanda persistent `AI_DATA_DIR`, `MODELS_DIR`, and `RUNTIMES_DIR`.

Prevents bare `"/data"`, `"/models"`, or `"/runtimes"` defaults from leaking onto Windows
drive roots (`C:\\data`, `F:\\data`) when running outside Linux containers.
"""

from __future__ import annotations

import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
_WIN_DRIVE_PREFIX_RE = re.compile(r"^([A-Za-z]):[\\/]")

_BLOCKED_BRAIN_DIR_TOKENS = (
    "deeppanda-license-admin",
    "license_admin",
    ".env",
    "system32",
    "syswow64",
)


def _is_linux_container() -> bool:
    if os.name == "nt":
        return False
    return Path("/.dockerenv").exists() or Path("/run/.containerenv").exists()


def _is_drive_accessible(path: str | Path, *, raw_hint: str = "") -> bool:
    """Return False when a Windows drive letter (e.g. unplugged `F:\\` or `Q:\\` on POSIX) is offline."""
    probe_text = (raw_hint or str(path)).strip().strip('"').strip("'")
    match = _WIN_DRIVE_PREFIX_RE.match(probe_text)
    if os.name != "nt":
        return match is None
    if match:
        return Path(f"{match.group(1)}:\\").exists()
    anchor = Path(path).anchor
    return bool(not anchor or Path(anchor).exists())


def resolve_ai_data_dir(explicit: str | Path | None = None) -> Path:
    """Return the active persistent data directory without polluting Windows drive roots."""
    if explicit is not None and str(explicit).strip():
        return Path(explicit).expanduser().resolve()
    env_val = os.getenv("AI_DATA_DIR", "").strip()
    if env_val and _is_drive_accessible(env_val, raw_hint=env_val):
        return Path(env_val).expanduser().resolve()
    if _is_linux_container() or (os.name != "nt" and Path("/data").is_dir()):
        return Path("/data").resolve()
    return (REPO_ROOT / "data").resolve()


def default_fixed_native_brain_dir() -> Path:
    """Return the standard fixed per-user learning & brain directory for end users.

    On Windows, uses `%LOCALAPPDATA%\\DeepPanda\\ai_data\\native_brain` so standard
    Standalone and Microsoft Store installations keep learned weights in a permanent
    per-user location that survives application updates.
    """
    if _is_linux_container() or (os.name != "nt" and Path("/data").is_dir()):
        return (Path("/data") / "native_brain").resolve()
    if os.name == "nt":
        local_app = os.getenv("LOCALAPPDATA", "").strip()
        if local_app:
            return (Path(local_app) / "DeepPanda" / "ai_data" / "native_brain").resolve()
        return (Path.home() / "AppData" / "Local" / "DeepPanda" / "ai_data" / "native_brain").resolve()
    return (resolve_ai_data_dir() / "native_brain").resolve()


def native_brain_location_config_path() -> Path:
    """Return path to the per-user JSON file storing custom brain/learning location settings."""
    override = os.getenv("DEEPPANDA_BRAIN_LOCATION_CONFIG", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    if os.name == "nt":
        local_app = os.getenv("LOCALAPPDATA", "").strip()
        if local_app:
            return (Path(local_app) / "DeepPanda" / "native_brain_location.json").resolve()
        return (Path.home() / "AppData" / "Local" / "DeepPanda" / "native_brain_location.json").resolve()
    return (resolve_ai_data_dir() / "native_brain_location.json").resolve()


def validate_custom_brain_dir(raw_path: str | Path) -> Path:
    """Validate a user-chosen brain/learning directory for safety before saving or using it."""
    text = str(raw_path or "").strip().strip('"').strip("'")
    if not text:
        raise ValueError("Beyin / öğrenme klasörü yolu boş olamaz.")
    if ".." in Path(text).parts:
        raise ValueError("Güvenlik nedeniyle göreli üst dizin ('..') içeren yollar kabul edilmez.")
    resolved = Path(text).expanduser().resolve()
    if resolved.parent == resolved:
        raise ValueError("Doğrudan sürücü kökü (örn. C:\\ veya F:\\) seçilemez; bir alt klasör belirtin.")
    lowered = str(resolved).lower()
    for blocked in _BLOCKED_BRAIN_DIR_TOKENS:
        if blocked in lowered:
            raise ValueError(f"Koruma altındaki sistem veya anahtar dizini seçilemez: {blocked}")
    if os.name == "nt":
        win_dir = os.getenv("SystemRoot", r"C:\Windows").strip().lower()
        prog_files = os.getenv("ProgramFiles", r"C:\Program Files").strip().lower()
        prog_x86 = os.getenv("ProgramFiles(x86)", r"C:\Program Files (x86)").strip().lower()
        for sys_prefix in (win_dir, prog_files, prog_x86):
            if sys_prefix and (lowered == sys_prefix or lowered.startswith(sys_prefix + "\\")):
                raise ValueError("Windows sistem veya Program Files dizinleri öğrenme konumu olamaz.")
    return resolved


def validate_custom_gpu_python(raw_path: str | Path | None) -> Path | None:
    """Validate optional custom `.venv-native-brain` Python interpreter path."""
    text = str(raw_path or "").strip().strip('"').strip("'")
    if not text:
        return None
    if ".." in Path(text).parts:
        raise ValueError("Geçersiz Python yürütücü yolu ('..' içeremez).")
    cand = Path(text).expanduser().resolve()
    if not cand.is_file():
        raise ValueError(f"Belirtilen GPU Python yürütücüsü bulunamadı: {cand}")
    if not cand.name.lower().startswith("python"):
        raise ValueError("GPU yürütücüsü geçerli bir Python ikilisi (python / python.exe) olmalıdır.")
    return cand


def load_native_brain_location_settings() -> dict[str, Any]:
    """Load per-user custom brain location settings safely.

    During automated pytest runs without an explicit `DEEPPANDA_BRAIN_LOCATION_CONFIG`,
    host user overrides are ignored so unit tests never mutate a developer's live brain.
    """
    if os.getenv("PYTEST_CURRENT_TEST") and not os.getenv("DEEPPANDA_BRAIN_LOCATION_CONFIG", "").strip():
        return {}
    cfg_path = native_brain_location_config_path()
    if not cfg_path.is_file():
        return {}
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_native_brain_location_settings(
    brain_dir: str | Path,
    gpu_python: str | Path | None = None,
) -> dict[str, Any]:
    """Persist custom brain/learning directory (and optional GPU Python path) for this user."""
    valid_dir = validate_custom_brain_dir(brain_dir)
    valid_py = validate_custom_gpu_python(gpu_python)
    valid_dir.mkdir(parents=True, exist_ok=True)
    cfg_path = native_brain_location_config_path()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "custom_brain_dir": str(valid_dir),
        "custom_gpu_python": str(valid_py) if valid_py else "",
        "updated_at": datetime.now(UTC).isoformat(),
    }
    tmp_path = cfg_path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp_path.replace(cfg_path)
    return payload


def reset_native_brain_location_settings() -> dict[str, Any]:
    """Clear user custom override so Native Brain uses the fixed per-user default location."""
    cfg_path = native_brain_location_config_path()
    existed = cfg_path.is_file()
    if existed:
        try:
            cfg_path.unlink()
        except OSError:
            cfg_path.write_text("{}", encoding="utf-8")
    default_dir = default_fixed_native_brain_dir()
    default_dir.mkdir(parents=True, exist_ok=True)
    return {
        "reset": True,
        "had_custom_override": existed,
        "active_brain_dir": str(default_dir),
        "config_file": str(cfg_path),
    }


def describe_native_brain_location(explicit: str | Path | None = None) -> dict[str, Any]:
    """Return structured resolution details for Settings UI and diagnostics."""
    fixed_default = default_fixed_native_brain_dir()
    cfg_file = native_brain_location_config_path()
    settings = load_native_brain_location_settings()
    custom_dir_raw = str(settings.get("custom_brain_dir") or "").strip()
    custom_py_raw = str(settings.get("custom_gpu_python") or "").strip()
    env_dir_raw = os.getenv("DEEPPANDA_NATIVE_BRAIN_DIR", "").strip()

    if explicit is not None and str(explicit).strip():
        active = Path(explicit).expanduser().resolve()
        source = "explicit"
        label_tr = "Doğrudan Parametre"
    elif env_dir_raw and _is_drive_accessible(env_dir_raw, raw_hint=env_dir_raw):
        active = Path(env_dir_raw).expanduser().resolve()
        source = "env_override"
        label_tr = "Ortam Değişkeni (DEEPPANDA_NATIVE_BRAIN_DIR)"
    elif custom_dir_raw:
        try:
            if _is_drive_accessible(custom_dir_raw, raw_hint=custom_dir_raw):
                cand = validate_custom_brain_dir(custom_dir_raw)
                active = cand
                source = "user_settings"
                label_tr = "Kullanıcı Özel Konumu (Ayarlar)"
            else:
                active = fixed_default
                source = "fixed_default_unplugged_fallback"
                label_tr = "Sabit Varsayılan Alan (Harici Sürücü Takılı Değil)"
        except ValueError:
            active = fixed_default
            source = "fixed_default"
            label_tr = "Sabit Varsayılan Alan"
    else:
        active = fixed_default
        source = "fixed_default"
        label_tr = "Sabit Varsayılan Alan"

    gpu_py = resolve_native_brain_python(active)
    return {
        "active_brain_dir": str(active),
        "default_fixed_dir": str(fixed_default),
        "custom_brain_dir": custom_dir_raw,
        "custom_gpu_python": custom_py_raw,
        "resolved_gpu_python": str(gpu_py) if gpu_py else "",
        "source": source,
        "source_label_tr": label_tr,
        "is_custom": source in {"user_settings", "env_override"},
        "config_file": str(cfg_file),
        "updated_at": str(settings.get("updated_at") or ""),
    }


def resolve_native_brain_dir(explicit: str | Path | None = None) -> Path:
    """Resolve active Native Brain & learning directory (custom setting or fixed default)."""
    info = describe_native_brain_location(explicit=explicit)
    target = Path(info["active_brain_dir"])
    target.mkdir(parents=True, exist_ok=True)
    return target


def resolve_native_brain_python(active_brain_dir: Path | None = None) -> Path | None:
    """Locate isolated `.venv-native-brain` Python interpreter across custom or repo roots."""
    override = os.getenv("DEEPPANDA_NATIVE_BRAIN_PYTHON", "").strip()
    if override:
        cand = Path(override).expanduser()
        if cand.is_file():
            return cand.resolve()

    settings = load_native_brain_location_settings()
    custom_py = str(settings.get("custom_gpu_python") or "").strip()
    if custom_py:
        cand = Path(custom_py).expanduser()
        if cand.is_file():
            return cand.resolve()

    rel_candidates = (
        Path(".venv-native-brain") / "Scripts" / "python.exe",
        Path(".venv-native-brain") / "bin" / "python",
    )
    search_roots: list[Path] = []
    if active_brain_dir is not None:
        # e.g. <workspace>/data/native_brain -> check <workspace> and <workspace>/data
        search_roots.extend([active_brain_dir.parent, active_brain_dir.parent.parent])
    search_roots.append(REPO_ROOT)

    seen: set[Path] = set()
    for root in search_roots:
        try:
            r_resolved = root.resolve()
        except OSError:
            continue
        if r_resolved in seen:
            continue
        seen.add(r_resolved)
        for rel in rel_candidates:
            cand = r_resolved / rel
            if cand.is_file():
                return cand.resolve()
    return None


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
