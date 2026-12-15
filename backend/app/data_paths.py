"""Cross-platform resolution for DeepPanda persistent `AI_DATA_DIR`, `MODELS_DIR`, and `RUNTIMES_DIR`.

Prevents bare `"/data"`, `"/models"`, or `"/runtimes"` defaults from leaking onto Windows
drive roots (`C:\\data`, `F:\\data`) when running outside Linux containers.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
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


def _windows_local_deeppanda_dir() -> Path:
    """Resolve per-user `%LOCALAPPDATA%\\DeepPanda` safely even when HOME/USERPROFILE are unset."""
    local_app = os.getenv("LOCALAPPDATA", "").strip()
    if local_app:
        return (Path(local_app) / "DeepPanda").resolve()
    profile = os.getenv("USERPROFILE", "").strip() or os.getenv("HOME", "").strip()
    if profile:
        return (Path(profile) / "AppData" / "Local" / "DeepPanda").resolve()
    try:
        return (Path.home() / "AppData" / "Local" / "DeepPanda").resolve()
    except RuntimeError:
        return (resolve_ai_data_dir() / "DeepPanda").resolve()


def default_fixed_native_brain_dir() -> Path:
    """Return the standard fixed per-user learning & brain directory for end users.

    On Windows, uses `%LOCALAPPDATA%\\DeepPanda\\ai_data\\native_brain` so standard
    Standalone and Microsoft Store installations keep learned weights in a permanent
    per-user location that survives application updates.
    """
    if _is_linux_container() or (os.name != "nt" and Path("/data").is_dir()):
        return (Path("/data") / "native_brain").resolve()
    if os.name == "nt":
        return (_windows_local_deeppanda_dir() / "ai_data" / "native_brain").resolve()
    return (resolve_ai_data_dir() / "native_brain").resolve()


def _per_user_config_path(filename: str, env_override: str) -> Path:
    """Return path to a per-user JSON settings file in `%LOCALAPPDATA%\\DeepPanda` or AI data dir."""
    override = os.getenv(env_override, "").strip()
    if override:
        return Path(override).expanduser().resolve()
    if os.name == "nt":
        return (_windows_local_deeppanda_dir() / filename).resolve()
    return (resolve_ai_data_dir() / filename).resolve()


def native_brain_location_config_path() -> Path:
    """Return path to the per-user JSON file storing custom brain/learning location settings."""
    return _per_user_config_path("native_brain_location.json", "DEEPPANDA_BRAIN_LOCATION_CONFIG")


def models_location_config_path() -> Path:
    """Return path to the per-user JSON file storing custom local models & Ollama path settings."""
    return _per_user_config_path("models_location.json", "DEEPPANDA_MODELS_LOCATION_CONFIG")


def cloud_providers_shared_config_path() -> Path:
    """Return path to the per-user shared JSON file storing Cloud API keys across Windows installs."""
    return _per_user_config_path("cloud-providers.json", "DEEPPANDA_CLOUD_STORE")


def ai_routing_policy_config_path() -> Path:
    """Return path to the per-user JSON file storing default AI routing & advisor integration policy."""
    return _per_user_config_path("ai_routing_policy.json", "DEEPPANDA_AI_ROUTING_POLICY_CONFIG")


DEFAULT_AI_ROUTING_POLICY: dict[str, Any] = {
    "default_mode": "own_models_first",
    "primary_model": "deeppanda-sovereign",
    "priority_advisor": "gemini",
    "fallback_local_model": "qwen2.5-coder:7b",
    "auto_harvest_advisor_lessons": True,
}


def load_ai_routing_policy() -> dict[str, Any]:
    """Load persisted AI routing policy (Own Models -> Priority Advisor -> Local Fallback)."""
    import sys as _sys

    policy = dict(DEFAULT_AI_ROUTING_POLICY)
    if (os.getenv("PYTEST_CURRENT_TEST") or "pytest" in _sys.modules) and not os.getenv(
        "DEEPPANDA_AI_ROUTING_POLICY_CONFIG"
    ):
        return policy
    raw = _load_per_user_json(ai_routing_policy_config_path, "DEEPPANDA_AI_ROUTING_POLICY_CONFIG")
    if not raw:
        return policy
    mode = str(raw.get("default_mode") or "").strip()
    if mode in {"own_models_first", "mutant_first", "ollama_first"}:
        policy["default_mode"] = mode
    advisor = str(raw.get("priority_advisor") or "").strip().lower()
    if advisor and re.fullmatch(r"[a-z0-9_-]{1,40}", advisor):
        policy["priority_advisor"] = advisor
    fb_model = str(raw.get("fallback_local_model") or "").strip()
    if fb_model and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,100}(?::[A-Za-z0-9._-]{1,40})?", fb_model):
        policy["fallback_local_model"] = fb_model
    if isinstance(raw.get("auto_harvest_advisor_lessons"), bool):
        policy["auto_harvest_advisor_lessons"] = raw["auto_harvest_advisor_lessons"]
    policy["updated_at"] = str(raw.get("updated_at") or "")
    return policy


def save_ai_routing_policy(updates: dict[str, Any]) -> dict[str, Any]:
    """Validate and persist AI routing & priority advisor integration settings."""
    current = load_ai_routing_policy()
    mode = str(updates.get("default_mode") or current["default_mode"]).strip()
    if mode not in {"own_models_first", "mutant_first", "ollama_first"}:
        raise ValueError("default_mode 'own_models_first', 'mutant_first' veya 'ollama_first' olmalıdır.")
    advisor = str(updates.get("priority_advisor") or current["priority_advisor"]).strip().lower()
    if not re.fullmatch(r"[a-z0-9_-]{1,40}", advisor):
        raise ValueError("priority_advisor geçersiz sağlayıcı adı.")
    fb_model = str(updates.get("fallback_local_model") or current["fallback_local_model"]).strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,100}(?::[A-Za-z0-9._-]{1,40})?", fb_model):
        raise ValueError("fallback_local_model geçersiz yerel model adı.")
    harvest = updates.get("auto_harvest_advisor_lessons", current["auto_harvest_advisor_lessons"])
    if not isinstance(harvest, bool):
        raise TypeError("auto_harvest_advisor_lessons true/false olmalıdır.")
    payload: dict[str, Any] = {
        "default_mode": mode,
        "primary_model": "deeppanda-mutant" if mode == "mutant_first" else "deeppanda-sovereign",
        "priority_advisor": advisor,
        "fallback_local_model": fb_model,
        "auto_harvest_advisor_lessons": harvest,
        "updated_at": datetime.now(UTC).isoformat(),
    }
    return _write_per_user_json(ai_routing_policy_config_path(), payload)


def config_file_path() -> Path:
    """Return path to permanent user configuration (`config.json`) separated from runtime state."""
    return _per_user_config_path("config.json", "DEEPPANDA_CONFIG_PATH")


def runtime_state_file_path() -> Path:
    """Return path to volatile execution telemetry (`runtime_state.json`), reset cleanly at startup."""
    return _per_user_config_path("runtime_state.json", "DEEPPANDA_RUNTIME_STATE_PATH")


def load_persistent_config(app_version: str = "2.1.9") -> dict[str, Any]:
    """Load or initialize permanent `config.json` (server, localization, models, RAG) without volatile state."""
    import sys as _sys

    routing = load_ai_routing_policy()
    defaults: dict[str, Any] = {
        "version": str(app_version or "2.1.9"),
        "server": {
            "host": "127.0.0.1",
            "port": int(os.getenv("DEEPPANDA_API_PORT", "8787") or 8787),
            "request_timeout_sec": 120,
            "advisor_timeout_sec": 14.0,
        },
        "localization": {
            "default_language": "tr",
            "enforce_requested_language": True,
            "disable_rag_on_translation": True,
        },
        "models": {
            "primary": routing.get("primary_model", "deeppanda-sovereign"),
            "priority_advisor": routing.get("priority_advisor", "gemini"),
            "fallback_order": [
                str(routing.get("priority_advisor") or "gemini"),
                str(routing.get("fallback_local_model") or "qwen2.5-coder:7b"),
            ],
            "routing_mode": routing.get("default_mode", "own_models_first"),
        },
        "rag": {
            "enabled": True,
            "collection": "QdrantKB",
            "max_chunks": 2,
            "min_score": 0.044,
            "sanitize_noisy_chunks": True,
        },
    }
    if (os.getenv("PYTEST_CURRENT_TEST") or "pytest" in _sys.modules) and not os.getenv("DEEPPANDA_CONFIG_PATH"):
        return defaults
    existing = _load_per_user_json(config_file_path, "DEEPPANDA_CONFIG_PATH")
    if isinstance(existing, dict) and existing:
        merged = dict(defaults)
        for sec in ("server", "localization", "models", "rag"):
            if isinstance(existing.get(sec), dict):
                merged[sec] = {**defaults[sec], **existing[sec]}
        merged["version"] = str(app_version or existing.get("version") or "2.1.9")
        if existing.get("version") != merged["version"] or not config_file_path().is_file():
            _write_per_user_json(config_file_path(), merged)
        return merged
    return _write_per_user_json(config_file_path(), defaults)


def reset_runtime_state(*, active_language: str = "tr") -> dict[str, Any]:
    """Reset volatile `runtime_state.json` cleanly to idle on startup so stale errors/tasks never persist."""
    import sys as _sys

    clean_state: dict[str, Any] = {
        "session_id": None,
        "service_status": "idle",
        "active_model": None,
        "active_language": (active_language or "tr").strip().lower()[:2] or "tr",
        "multi_task": {
            "total_steps": 0,
            "completed_steps": 0,
            "current_step": None,
        },
        "last_error": None,
        "updated_at": datetime.now(UTC).isoformat(),
    }
    if (os.getenv("PYTEST_CURRENT_TEST") or "pytest" in _sys.modules) and not os.getenv(
        "DEEPPANDA_RUNTIME_STATE_PATH"
    ):
        return clean_state
    return _write_per_user_json(runtime_state_file_path(), clean_state)


def update_runtime_state(
    *,
    session_id: str | None = None,
    service_status: str = "idle",
    active_model: str | None = None,
    active_language: str | None = None,
    total_steps: int = 0,
    completed_steps: int = 0,
    current_step: str | None = None,
    last_error: str | None = None,
) -> dict[str, Any]:
    """Persist volatile runtime turn progress (`runtime_state.json`) outside permanent `config.json`."""
    import sys as _sys

    state: dict[str, Any] = {
        "session_id": session_id,
        "service_status": service_status,
        "active_model": active_model,
        "active_language": (active_language or "tr").strip().lower()[:2] or "tr",
        "multi_task": {
            "total_steps": max(0, int(total_steps)),
            "completed_steps": max(0, int(completed_steps)),
            "current_step": current_step,
        },
        "last_error": str(last_error)[:400] if last_error else None,
        "updated_at": datetime.now(UTC).isoformat(),
    }
    if (os.getenv("PYTEST_CURRENT_TEST") or "pytest" in _sys.modules) and not os.getenv(
        "DEEPPANDA_RUNTIME_STATE_PATH"
    ):
        return state
    return _write_per_user_json(runtime_state_file_path(), state)


def _validate_user_storage_dir(
    raw_path: str | Path,
    *,
    empty_msg: str,
    sys_msg: str,
) -> Path:
    """Validate a user-chosen storage folder path against traversal and protected system roots."""
    text = str(raw_path or "").strip().strip('"').strip("'")
    if not text:
        raise ValueError(empty_msg)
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
                raise ValueError(sys_msg)
    return resolved


def validate_custom_brain_dir(raw_path: str | Path) -> Path:
    """Validate a user-chosen brain/learning directory for safety before saving or using it."""
    return _validate_user_storage_dir(
        raw_path,
        empty_msg="Beyin / öğrenme klasörü yolu boş olamaz.",
        sys_msg="Windows sistem veya Program Files dizinleri öğrenme konumu olamaz.",
    )


def validate_custom_models_dir(raw_path: str | Path) -> Path:
    """Validate a user-chosen models or Ollama directory for safety before saving or using it."""
    return _validate_user_storage_dir(
        raw_path,
        empty_msg="Modeller klasörü yolu boş olamaz.",
        sys_msg="Windows sistem veya Program Files dizinleri model klasörü olamaz.",
    )


_ALLOWED_MODEL_FILE_EXTS = frozenset({".gguf", ".safetensors", ".bin", ".onnx", ".pt"})


def validate_custom_model_file(raw_path: str | Path | None) -> Path | None:
    """Validate an optional selected local model weight file (`.gguf`, `.safetensors`, etc.)."""
    text = str(raw_path or "").strip().strip('"').strip("'")
    if not text:
        return None
    if ".." in Path(text).parts:
        raise ValueError("Geçersiz model dosya yolu ('..' içeremez).")
    cand = Path(text).expanduser().resolve()
    if not cand.is_file():
        raise ValueError(f"Seçilen model dosyası bulunamadı: {cand}")
    if cand.suffix.lower() not in _ALLOWED_MODEL_FILE_EXTS:
        allowed = ", ".join(sorted(_ALLOWED_MODEL_FILE_EXTS))
        raise ValueError(f"Desteklenmeyen model dosya uzantısı ({cand.suffix}); desteklenenler: {allowed}")
    return cand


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


def _load_per_user_json(cfg_path_fn: Callable[[], Path], test_env_override: str) -> dict[str, Any]:
    """Load a per-user JSON settings file, ignoring host state in isolated pytest runs."""
    if os.getenv("PYTEST_CURRENT_TEST") and not os.getenv(test_env_override, "").strip():
        return {}
    cfg_path = cfg_path_fn()
    if not cfg_path.is_file():
        return {}
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_per_user_json(cfg_path: Path, payload: dict[str, Any]) -> dict[str, Any]:
    """Atomically persist a per-user JSON settings file."""
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = cfg_path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp_path.replace(cfg_path)
    return payload


def _clear_per_user_json(cfg_path: Path) -> bool:
    """Remove or clear a per-user JSON override file and return whether it existed."""
    existed = cfg_path.is_file()
    if existed:
        try:
            cfg_path.unlink()
        except OSError:
            cfg_path.write_text("{}", encoding="utf-8")
    return existed


def load_native_brain_location_settings() -> dict[str, Any]:
    """Load per-user custom brain location settings safely."""
    return _load_per_user_json(native_brain_location_config_path, "DEEPPANDA_BRAIN_LOCATION_CONFIG")


def save_native_brain_location_settings(
    brain_dir: str | Path,
    gpu_python: str | Path | None = None,
) -> dict[str, Any]:
    """Persist custom brain/learning directory (and optional GPU Python path) for this user."""
    valid_dir = validate_custom_brain_dir(brain_dir)
    valid_py = validate_custom_gpu_python(gpu_python)
    valid_dir.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "custom_brain_dir": str(valid_dir),
        "custom_gpu_python": str(valid_py) if valid_py else "",
        "updated_at": datetime.now(UTC).isoformat(),
    }
    return _write_per_user_json(native_brain_location_config_path(), payload)


def reset_native_brain_location_settings() -> dict[str, Any]:
    """Clear user custom override so Native Brain uses the fixed per-user default location."""
    cfg_path = native_brain_location_config_path()
    existed = _clear_per_user_json(cfg_path)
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


def default_fixed_models_dir() -> Path:
    """Return the standard default local models directory (`/models` in Docker, `<repo>/models` on host)."""
    if _is_linux_container() or (os.name != "nt" and Path("/models").is_dir()):
        return Path("/models").resolve()
    return (REPO_ROOT / "models").resolve()


def load_models_location_settings() -> dict[str, Any]:
    """Load per-user custom local models & Ollama directory settings safely."""
    return _load_per_user_json(models_location_config_path, "DEEPPANDA_MODELS_LOCATION_CONFIG")


def save_models_location_settings(
    models_dir: str | Path,
    ollama_models_dir: str | Path | None = None,
    selected_model_file: str | Path | None = None,
) -> dict[str, Any]:
    """Persist user-selected local models root, Ollama models folder, and optional model file."""
    valid_models = validate_custom_models_dir(models_dir)
    valid_models.mkdir(parents=True, exist_ok=True)
    raw_ollama = str(ollama_models_dir or "").strip()
    valid_ollama = validate_custom_models_dir(raw_ollama) if raw_ollama else None
    if valid_ollama is not None:
        valid_ollama.mkdir(parents=True, exist_ok=True)
    valid_file = validate_custom_model_file(selected_model_file)
    existing = load_models_location_settings()
    known_models: list[str] = []
    for item in [str(valid_models), *(existing.get("known_models_dirs") or []), str(existing.get("custom_models_dir") or "")]:
        s = str(item or "").strip()
        if s and s not in known_models:
            known_models.append(s)
    known_ollama: list[str] = []
    for item in [str(valid_ollama) if valid_ollama else "", *(existing.get("known_ollama_dirs") or []), str(existing.get("custom_ollama_models_dir") or "")]:
        s = str(item or "").strip()
        if s and s not in known_ollama:
            known_ollama.append(s)
    payload: dict[str, Any] = {
        "custom_models_dir": str(valid_models),
        "custom_ollama_models_dir": str(valid_ollama) if valid_ollama else "",
        "selected_model_file": str(valid_file) if valid_file else "",
        "known_models_dirs": known_models[:12],
        "known_ollama_dirs": known_ollama[:12],
        "updated_at": datetime.now(UTC).isoformat(),
    }
    return _write_per_user_json(models_location_config_path(), payload)


def reset_models_location_settings() -> dict[str, Any]:
    """Clear user custom models override so DeepPanda uses the default models location."""
    cfg_path = models_location_config_path()
    existed = _clear_per_user_json(cfg_path)
    default_dir = default_fixed_models_dir()
    return {
        "reset": True,
        "had_custom_override": existed,
        "active_models_dir": str(default_dir),
        "config_file": str(cfg_path),
    }


def _auto_discovery_allowed() -> bool:
    if os.getenv("PYTEST_CURRENT_TEST") or os.getenv("DEEPPANDA_DISABLE_MODEL_DISCOVERY") == "1":
        return False
    import sys as _sys

    return "pytest" not in _sys.modules and not _is_linux_container()


def _count_ollama_manifests(ollama_dir: Path) -> int:
    manifests = ollama_dir / "manifests"
    blobs = ollama_dir / "blobs"
    if not manifests.is_dir() or not blobs.is_dir():
        return 0
    try:
        if not any(blobs.iterdir()):
            return 0
        count = 0
        for p in manifests.rglob("*"):
            if p.is_file():
                count += 1
                if count >= 64:
                    break
        return count
    except OSError:
        return 0


def _count_gguf_files(models_dir: Path) -> int:
    if not models_dir.is_dir():
        return 0
    try:
        count = 0
        for _ in models_dir.rglob("*.gguf"):
            count += 1
            if count >= 32:
                break
        return count
    except OSError:
        return 0


def discover_existing_models_and_ollama_dirs() -> tuple[Path | None, Path | None]:
    """Scan saved history, Windows registry/env, and mounted drives (e.g. C:, F:) for existing model stores."""
    settings = load_models_location_settings()
    raw_candidates: list[str] = []
    for key in ("custom_ollama_models_dir", "custom_models_dir"):
        val = str(settings.get(key) or "").strip()
        if val:
            raw_candidates.append(val)
    for key in ("known_ollama_dirs", "known_models_dirs"):
        for item in settings.get(key) or []:
            s = str(item or "").strip()
            if s:
                raw_candidates.append(s)
    for env_name in ("OLLAMA_MODELS", "DEEPPANDA_MODELS_DIR", "MODELS_DIR"):
        ev = os.getenv(env_name, "").strip()
        if ev:
            raw_candidates.append(ev)

    if os.name == "nt":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Environment") as reg_key:
                for reg_name in ("OLLAMA_MODELS", "DEEPPANDA_MODELS_DIR"):
                    try:
                        val, _ = winreg.QueryValueEx(reg_key, reg_name)
                        if isinstance(val, str) and val.strip():
                            raw_candidates.append(val.strip())
                    except OSError:
                        pass
        except OSError:
            pass

    raw_candidates.append(str(REPO_ROOT / "models"))
    if os.name == "nt":
        local_dp = _windows_local_deeppanda_dir()
        raw_candidates.extend([
            str(local_dp / "models"),
            str(local_dp.parent / "Programs" / "DeepPanda" / "models"),
        ])
        for letter in "DEFGHIJKLMNOPQRSTUVWXYZC":
            drive = Path(f"{letter}:\\")
            if drive.exists():
                raw_candidates.extend([
                    f"{letter}:\\DeepPanda Agentic Al\\models",
                    f"{letter}:\\DeepPanda Agentic AI\\models",
                    f"{letter}:\\DeepPanda\\models",
                    f"{letter}:\\DeepPanda-Models",
                    f"{letter}:\\models",
                    f"{letter}:\\ollama\\models",
                ])
    try:
        raw_candidates.append(str(Path.home() / ".ollama" / "models"))
    except RuntimeError:
        pass

    seen: set[str] = set()
    best_ollama: tuple[int, Path] | None = None
    best_models: tuple[int, Path] | None = None
    for raw in raw_candidates:
        if not raw or not _is_drive_accessible(raw, raw_hint=raw):
            continue
        try:
            cand = Path(raw).expanduser().resolve()
        except OSError:
            continue
        key = str(cand).casefold()
        if key in seen or not cand.is_dir():
            continue
        seen.add(key)

        ollama_cands = [cand] if cand.name.casefold() == "ollama" or (cand / "manifests").is_dir() else [cand / "ollama"]
        for ol in ollama_cands:
            m_count = _count_ollama_manifests(ol)
            if m_count > 0:
                if best_ollama is None or m_count > best_ollama[0]:
                    best_ollama = (m_count, ol)
                parent_models = ol.parent if ol.name.casefold() == "ollama" else ol
                if parent_models.is_dir() and (best_models is None or m_count * 10 > best_models[0]):
                    best_models = (m_count * 10, parent_models)

        if cand.name.casefold() != "ollama":
            gguf_cnt = _count_gguf_files(cand)
            if gguf_cnt > 0 and (best_models is None or gguf_cnt > best_models[0]):
                best_models = (gguf_cnt, cand)

    return (best_models[1] if best_models else None), (best_ollama[1] if best_ollama else None)


def resolve_ollama_models_dir(
    explicit: str | Path | None = None,
    *,
    active_models_dir: Path | None = None,
) -> Path:
    """Return active Ollama models root (user setting -> OLLAMA_MODELS env -> auto-discovered -> `<models_dir>/ollama`)."""
    if explicit is not None and str(explicit).strip():
        return Path(explicit).expanduser().resolve()
    settings = load_models_location_settings()
    custom_ollama = str(settings.get("custom_ollama_models_dir") or "").strip()
    if custom_ollama and _is_drive_accessible(custom_ollama, raw_hint=custom_ollama):
        try:
            cand = validate_custom_models_dir(custom_ollama)
            if _count_ollama_manifests(cand) > 0 or not _auto_discovery_allowed():
                return cand
        except ValueError:
            pass
    env_val = os.getenv("OLLAMA_MODELS", "").strip()
    if env_val and _is_drive_accessible(env_val, raw_hint=env_val):
        cand_env = Path(env_val).expanduser().resolve()
        if _count_ollama_manifests(cand_env) > 0 or not _auto_discovery_allowed():
            return cand_env
    base = active_models_dir if active_models_dir is not None else resolve_models_dir()
    default_ol = (base / "ollama").resolve()
    if _count_ollama_manifests(default_ol) > 0 or not _auto_discovery_allowed():
        return default_ol
    _, discovered_ol = discover_existing_models_and_ollama_dirs()
    return discovered_ol if discovered_ol is not None else default_ol


def describe_models_location(explicit: str | Path | None = None) -> dict[str, Any]:
    """Return structured resolution and inventory details for the Models location card."""
    fixed_default = default_fixed_models_dir()
    cfg_file = models_location_config_path()
    settings = load_models_location_settings()
    custom_dir_raw = str(settings.get("custom_models_dir") or "").strip()
    custom_ollama_raw = str(settings.get("custom_ollama_models_dir") or "").strip()
    selected_file_raw = str(settings.get("selected_model_file") or "").strip()
    env_dir_raw = os.getenv("DEEPPANDA_MODELS_DIR", "").strip() or os.getenv("MODELS_DIR", "").strip()

    if explicit is not None and str(explicit).strip():
        active = Path(explicit).expanduser().resolve()
        source = "explicit"
        label_tr = "Doğrudan Parametre"
    elif env_dir_raw and _is_drive_accessible(env_dir_raw, raw_hint=env_dir_raw):
        active = Path(env_dir_raw).expanduser().resolve()
        source = "env_override"
        label_tr = "Ortam Değişkeni (DEEPPANDA_MODELS_DIR)"
    elif custom_dir_raw:
        try:
            if _is_drive_accessible(custom_dir_raw, raw_hint=custom_dir_raw):
                active = validate_custom_models_dir(custom_dir_raw)
                source = "user_settings"
                label_tr = "Kullanıcı Özel Konumu (Ayarlar)"
            else:
                active = fixed_default
                source = "fixed_default_unplugged_fallback"
                label_tr = "Varsayılan Alan (Harici Sürücü Takılı Değil)"
        except ValueError:
            active = fixed_default
            source = "fixed_default"
            label_tr = "Varsayılan Alan"
    else:
        active = fixed_default
        source = "fixed_default"
        label_tr = "Varsayılan Alan"

    active_ollama = resolve_ollama_models_dir(active_models_dir=active)
    gguf_count = 0
    ollama_manifest_count = 0
    if active.is_dir():
        try:
            gguf_count = sum(1 for _ in active.rglob("*.gguf"))
        except OSError:
            gguf_count = 0
    manifests_dir = active_ollama / "manifests"
    if manifests_dir.is_dir():
        try:
            ollama_manifest_count = sum(1 for p in manifests_dir.rglob("*") if p.is_file())
        except OSError:
            ollama_manifest_count = 0

    selected_exists = bool(
        selected_file_raw
        and _is_drive_accessible(selected_file_raw, raw_hint=selected_file_raw)
        and Path(selected_file_raw).is_file()
    )
    return {
        "active_models_dir": str(active),
        "default_fixed_dir": str(fixed_default),
        "custom_models_dir": custom_dir_raw,
        "active_ollama_models_dir": str(active_ollama),
        "custom_ollama_models_dir": custom_ollama_raw,
        "selected_model_file": selected_file_raw,
        "selected_model_file_exists": selected_exists,
        "gguf_count": gguf_count,
        "ollama_manifest_count": ollama_manifest_count,
        "source": source,
        "source_label_tr": label_tr,
        "is_custom": source in {"user_settings", "env_override"},
        "config_file": str(cfg_file),
        "updated_at": str(settings.get("updated_at") or ""),
    }


def resolve_models_dir(explicit: str | Path | None = None) -> Path:
    """Return the active local model weights directory (`/models` in Docker, user setting, env, or auto-discovered)."""
    if explicit is not None and str(explicit).strip():
        return Path(explicit).expanduser().resolve()
    env_val = os.getenv("DEEPPANDA_MODELS_DIR", "").strip() or os.getenv("MODELS_DIR", "").strip()
    if env_val and _is_drive_accessible(env_val, raw_hint=env_val):
        cand_env = Path(env_val).expanduser().resolve()
        if not _auto_discovery_allowed() or _count_ollama_manifests(cand_env / "ollama") > 0 or _count_gguf_files(cand_env) > 0:
            return cand_env
    settings = load_models_location_settings()
    custom_raw = str(settings.get("custom_models_dir") or "").strip()
    if custom_raw and _is_drive_accessible(custom_raw, raw_hint=custom_raw):
        try:
            cand_custom = validate_custom_models_dir(custom_raw)
            if not _auto_discovery_allowed() or _count_ollama_manifests(cand_custom / "ollama") > 0 or _count_gguf_files(cand_custom) > 0:
                return cand_custom
        except ValueError:
            pass
    fixed = default_fixed_models_dir()
    if _auto_discovery_allowed() and _count_ollama_manifests(fixed / "ollama") == 0 and _count_gguf_files(fixed) == 0:
        discovered_models, _ = discover_existing_models_and_ollama_dirs()
        if discovered_models is not None:
            return discovered_models
    return fixed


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
