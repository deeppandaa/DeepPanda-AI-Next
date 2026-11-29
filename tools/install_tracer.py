"""DeepPanda Install Tracer — CLI-first kurulum izi, anlık görüntü, fark ve onaylı kalıntı temizleyici.

Akış:
    discover  -> snapshot (before) -> [kurulum/kaldırma] -> snapshot (after)
              -> diff -> preview-clean -> clean --plan-id <ID> --approved

Güvenlik ilkeleri:
- Varsayılan olarak salt-okunurdur; yalnızca `clean --approved` gerçek silme yapar.
- Sembolik bağlantılar, NTFS junction / reparse noktaları takip edilmez ve silinmez.
- Sürücü kökleri, Windows sistem klasörleri, kullanıcı profil kökleri ve DeepPanda gizli anahtar/veri
  dosyaları sabit engel listesindedir (blocklist).
- `preview-clean` her uygun dosyanın SHA-256 özetiyle tek kullanımlık plan üretir; `clean --approved`
  silmeden hemen önce SHA-256 ve boyut eşleşmesini (TOCTOU) yeniden doğrular.
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    import winreg
except ImportError:  # pragma: no cover - non-Windows fallback
    winreg = None  # type: ignore[assignment]

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STATE_DIR = REPO_ROOT / "data" / "install-tracer"
MAX_HASH_FILE_BYTES = 16 * 1024 * 1024  # 16 MiB
DEFAULT_MAX_FILES = 15_000
DEFAULT_PLAN_TTL_SECONDS = 900  # 15 minutes
PROTECTED_FILE_NAMES = {
    ".env",
    ".freellmapi.env",
    ".ai-next-cloud.env",
    "cloud-providers.json",
    "shopier.json",
    "shopify.json",
    "license.json",
    "license_private_key.b64",
    "settings.ini",
}
PROTECTED_DIR_NAMES = {"license_admin", "deeppanda-docker-data", ".git"}


class TracerUsageError(ValueError):
    """Raised on invalid CLI inputs or safety violations (exit code 2)."""


@dataclass(frozen=True)
class SafetyVerdict:
    allowed: bool
    reason: str = ""


def _is_reparse_or_link(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        st = os.lstat(path)
        reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
        file_attrs = getattr(st, "st_file_attributes", 0)
        return bool(file_attrs & reparse_flag)
    except OSError:
        return True


def _sha256_file(path: Path, max_bytes: int = MAX_HASH_FILE_BYTES) -> tuple[str | None, int]:
    st = os.lstat(path)
    size = int(st.st_size)
    if size > max_bytes:
        return None, size
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(65536):
            digest.update(chunk)
    return digest.hexdigest(), size


def _atomic_write_json(target: Path, payload: dict[str, Any]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(f".{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(target)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)


def _append_audit_jsonl(state_dir: Path, event: dict[str, Any]) -> Path:
    audit_log = Path(state_dir).resolve() / "audit.jsonl"
    audit_log.parent.mkdir(parents=True, exist_ok=True)
    canonical = json.dumps(event, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    record = {
        **event,
        "event_sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
    }
    with audit_log.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return audit_log


def _system_protected_roots() -> list[Path]:
    protected: list[Path] = []
    for env_name in ("SystemRoot", "WINDIR", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "ProgramData"):
        val = os.getenv(env_name)
        if val:
            protected.append(Path(val).resolve())
    user_profile = os.getenv("USERPROFILE")
    if user_profile:
        up = Path(user_profile).resolve()
        protected.extend([up, up / "Desktop", up / "Documents", up / "Downloads"])
    return protected


def _check_target_safety(target: Path, allowed_roots: list[Path]) -> SafetyVerdict:
    if _is_reparse_or_link(target):
        return SafetyVerdict(False, "Sembolik bağlantı veya NTFS junction/reparse noktası reddedildi.")
    for anc in target.parents:
        if anc == anc.parent:
            break
        if _is_reparse_or_link(anc):
            return SafetyVerdict(False, "Üst dizinde sembolik bağlantı veya NTFS junction tespit edildi.")

    resolved = target.resolve()
    if resolved.parent == resolved:
        return SafetyVerdict(False, "Sürücü kök dizini silinemez.")

    lower_parts = {part.lower() for part in resolved.parts}
    if lower_parts & PROTECTED_DIR_NAMES:
        return SafetyVerdict(False, "Korunan dizin adı (license_admin / .git / docker-data) engellendi.")

    if resolved.name.lower() in PROTECTED_FILE_NAMES or (
        resolved.name.lower().endswith(".env") and not resolved.name.lower().endswith(".example")
    ):
        return SafetyVerdict(False, "Korunan yapılandırma veya anahtar dosyası engellendi.")

    for sys_root in _system_protected_roots():
        if resolved == sys_root:
            return SafetyVerdict(False, f"Korunan sistem/profil kök dizini: {sys_root}")
        # Block Windows OS directory tree unconditionally
        win_dir = os.getenv("SystemRoot") or os.getenv("WINDIR")
        if win_dir and resolved.is_relative_to(Path(win_dir).resolve()):
            return SafetyVerdict(False, "Windows işletim sistemi dizini altındaki öğeler silinemez.")

    if not allowed_roots:
        return SafetyVerdict(False, "İzinli kök dizin listesi (allowed_roots) boş olamaz.")

    in_allowed = any(resolved.is_relative_to(root) and resolved != root for root in allowed_roots)
    if not in_allowed:
        return SafetyVerdict(False, "Hedef izinli kök dizinlerin (allowed_roots) dışında.")

    return SafetyVerdict(True, "ok")


def _read_windows_uninstall_entries(query: str = "", limit: int = 200) -> list[dict[str, str]]:
    if winreg is None or os.name != "nt":
        return []
    needle = query.strip().casefold()
    entries: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    hives = [
        ("HKCU", winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
        ("HKLM", winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
        ("HKLM_WOW64", winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    for hive_label, hive, subkey_path in hives:
        try:
            with winreg.OpenKey(hive, subkey_path, 0, winreg.KEY_READ) as parent_key:
                count, _, _ = winreg.QueryInfoKey(parent_key)
                for idx in range(count):
                    try:
                        sub_name = winreg.EnumKey(parent_key, idx)
                        with winreg.OpenKey(parent_key, sub_name, 0, winreg.KEY_READ) as item_key:
                            display_name = _reg_str(item_key, "DisplayName")
                            if not display_name:
                                continue
                            version = _reg_str(item_key, "DisplayVersion")
                            publisher = _reg_str(item_key, "Publisher")
                            install_loc = _reg_str(item_key, "InstallLocation")
                            uninstall_str = _reg_str(item_key, "UninstallString")
                            haystack = f"{display_name} {publisher} {install_loc} {sub_name}".casefold()
                            if needle and needle not in haystack:
                                continue
                            dedup = (display_name, version, install_loc)
                            if dedup in seen:
                                continue
                            seen.add(dedup)
                            entries.append({
                                "hive": hive_label,
                                "key": sub_name,
                                "name": display_name,
                                "version": version,
                                "publisher": publisher,
                                "install_location": install_loc,
                                "uninstall_string": uninstall_str,
                            })
                            if len(entries) >= limit:
                                return entries
                    except OSError:
                        continue
        except OSError:
            continue
    entries.sort(key=lambda item: item["name"].casefold())
    return entries[:limit]


def _reg_str(key: Any, value_name: str) -> str:
    if winreg is None:
        return ""
    try:
        val, _kind = winreg.QueryValueEx(key, value_name)
        return str(val).strip() if val is not None else ""
    except OSError:
        return ""


def _snapshot_registry_keys(raw_keys: list[str]) -> dict[str, dict[str, str]]:
    if winreg is None or os.name != "nt" or not raw_keys:
        return {}
    captured: dict[str, dict[str, str]] = {}
    hive_map = {
        "HKCU": winreg.HKEY_CURRENT_USER,
        "HKEY_CURRENT_USER": winreg.HKEY_CURRENT_USER,
        "HKLM": winreg.HKEY_LOCAL_MACHINE,
        "HKEY_LOCAL_MACHINE": winreg.HKEY_LOCAL_MACHINE,
    }
    for spec in raw_keys:
        norm = spec.strip().replace("/", "\\")
        hive_name, sep, sub_path = norm.partition("\\")
        hive = hive_map.get(hive_name.upper())
        if not sep or hive is None or not sub_path.lower().startswith("software\\"):
            raise TracerUsageError(
                f"Yalnız HKCU\\Software\\... veya HKLM\\Software\\... anahtarları izlenebilir: {spec}"
            )
        values: dict[str, str] = {}
        try:
            with winreg.OpenKey(hive, sub_path, 0, winreg.KEY_READ) as handle:
                _, val_count, _ = winreg.QueryInfoKey(handle)
                for idx in range(min(val_count, 500)):
                    name, data, reg_type = winreg.EnumValue(handle, idx)
                    values[name or "(Default)"] = f"{reg_type}:{data!r}"
            captured[f"{hive_name.upper()}\\{sub_path}"] = values
        except FileNotFoundError:
            captured[f"{hive_name.upper()}\\{sub_path}"] = {}
        except OSError as exc:
            captured[f"{hive_name.upper()}\\{sub_path}"] = {"__error__": str(exc)}
    return captured


def _directory_footprint(root: Path, max_entries: int = 400) -> list[dict[str, Any]]:
    if not root.exists() or not root.is_dir() or _is_reparse_or_link(root):
        return []
    items: list[dict[str, Any]] = []
    try:
        children = sorted(root.iterdir(), key=lambda p: p.name.casefold())
    except OSError:
        return []
    for child in children[:max_entries]:
        reparse = _is_reparse_or_link(child)
        size_bytes = 0
        file_count = 0
        if not reparse and child.is_file():
            try:
                size_bytes = child.stat().st_size
                file_count = 1
            except OSError:
                size_bytes = 0
        elif not reparse and child.is_dir():
            # Bounded shallow size sample (up to 500 files per child folder)
            try:
                for dirpath, dirnames, filenames in os.walk(child, followlinks=False):
                    dirnames[:] = [d for d in dirnames if not _is_reparse_or_link(Path(dirpath) / d)]
                    for fn in filenames:
                        fp = Path(dirpath) / fn
                        if _is_reparse_or_link(fp):
                            continue
                        file_count += 1
                        try:
                            size_bytes += fp.stat().st_size
                        except OSError:
                            pass
                        if file_count >= 500:
                            break
                    if file_count >= 500:
                        break
            except OSError:
                pass
        items.append({
            "name": child.name,
            "path": str(child.resolve() if not reparse else child),
            "kind": "reparse" if reparse else ("dir" if child.is_dir() else "file"),
            "sampled_files": file_count,
            "sampled_bytes": size_bytes,
            "sample_truncated": file_count >= 500,
        })
    return items


def cmd_discover(
    *,
    query: str = "",
    roots: list[Path] | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    if limit < 1 or limit > 1_000:
        raise TracerUsageError("--limit 1 ile 1000 arasında olmalıdır.")
    default_roots = [p for p in (REPO_ROOT / ".tools", REPO_ROOT / "_tmp") if p.exists()]
    target_roots = [Path(r).expanduser() for r in (roots or default_roots)]
    programs = _read_windows_uninstall_entries(query=query, limit=limit)

    footprints: list[dict[str, Any]] = []
    needle = query.strip().casefold()
    for root in target_roots:
        entries = _directory_footprint(root)
        if needle:
            entries = [e for e in entries if needle in e["name"].casefold() or needle in e["path"].casefold()]
        footprints.append({
            "root": str(root),
            "exists": root.exists(),
            "entries": entries[:limit],
            "entry_count": len(entries),
        })

    # Identify missing install_location folders vs existing uninstall entries
    broken_install_locations = [
        {"name": p["name"], "install_location": p["install_location"]}
        for p in programs
        if p["install_location"] and not Path(p["install_location"]).exists()
    ]

    return {
        "command": "discover",
        "read_only": True,
        "query": query,
        "program_count": len(programs),
        "programs": programs,
        "broken_install_locations": broken_install_locations,
        "footprints": footprints,
    }


def cmd_snapshot(
    *,
    label: str,
    roots: list[Path],
    registry_keys: list[str] | None = None,
    state_dir: Path = DEFAULT_STATE_DIR,
    max_files: int = DEFAULT_MAX_FILES,
    out_path: Path | None = None,
) -> dict[str, Any]:
    clean_label = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in label.strip())[:48] or "snap"
    if not roots:
        raise TracerUsageError("En az bir --roots dizini belirtilmelidir.")
    if max_files < 1 or max_files > 200_000:
        raise TracerUsageError("--max-files 1 ile 200000 arasında olmalıdır.")

    resolved_roots: list[Path] = []
    for raw_root in roots:
        candidate = Path(raw_root).expanduser()
        if _is_reparse_or_link(candidate):
            raise TracerUsageError(f"Sembolik bağlantı / junction kök olarak kullanılamaz: {candidate}")
        resolved = candidate.resolve()
        if resolved.exists() and not resolved.is_dir():
            raise TracerUsageError(f"Snapshot kökü bir dizin olmalıdır: {resolved}")
        resolved_roots.append(resolved)

    files_map: dict[str, dict[str, Any]] = {}
    dirs_list: list[str] = []
    skipped_reparse: list[str] = []
    total_bytes = 0
    truncated = False

    for root in resolved_roots:
        if not root.exists():
            continue
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            current_dir = Path(dirpath)
            safe_subdirs: list[str] = []
            for dname in sorted(dirnames):
                sub = current_dir / dname
                if _is_reparse_or_link(sub):
                    skipped_reparse.append(str(sub))
                    continue
                resolved_sub = sub.resolve()
                dirs_list.append(str(resolved_sub))
                safe_subdirs.append(dname)
            dirnames[:] = safe_subdirs

            for fname in sorted(filenames):
                fpath = current_dir / fname
                if _is_reparse_or_link(fpath):
                    skipped_reparse.append(str(fpath))
                    continue
                if len(files_map) >= max_files:
                    truncated = True
                    break
                try:
                    resolved_file = fpath.resolve()
                    st = os.lstat(resolved_file)
                    sha256, size = _sha256_file(resolved_file)
                    total_bytes += size
                    files_map[str(resolved_file)] = {
                        "path": str(resolved_file),
                        "size_bytes": size,
                        "mtime_ns": int(st.st_mtime_ns),
                        "sha256": sha256,
                    }
                except OSError:
                    continue
            if truncated:
                break
        if truncated:
            break

    reg_snapshot = _snapshot_registry_keys(registry_keys or [])
    snapshot_id = f"{int(time.time())}-{clean_label}-{uuid.uuid4().hex[:8]}"
    snapshot_path = (Path(state_dir).resolve() / "snapshots" / f"{snapshot_id}.json")
    record = {
        "snapshot_id": snapshot_id,
        "label": clean_label,
        "created_at": time.time(),
        "roots": [str(r) for r in resolved_roots],
        "file_count": len(files_map),
        "dir_count": len(dirs_list),
        "total_bytes": total_bytes,
        "truncated": truncated,
        "skipped_reparse_points": skipped_reparse[:200],
        "files": files_map,
        "dirs": sorted(set(dirs_list)),
        "registry": reg_snapshot,
    }
    _atomic_write_json(snapshot_path, record)
    if out_path is not None:
        _atomic_write_json(Path(out_path).expanduser().resolve(), record)
    return {
        "command": "snapshot",
        "snapshot_id": snapshot_id,
        "snapshot_path": str(Path(out_path).expanduser().resolve()) if out_path is not None else str(snapshot_path),
        "label": clean_label,
        "roots": record["roots"],
        "file_count": record["file_count"],
        "dir_count": record["dir_count"],
        "total_bytes": total_bytes,
        "registry_key_count": len(reg_snapshot),
        "truncated": truncated,
    }


def _load_record(id_or_path: str, subdir: str, state_dir: Path) -> dict[str, Any]:
    candidate = Path(id_or_path)
    if not candidate.is_file():
        safe_name = candidate.name if candidate.suffix == ".json" else f"{id_or_path}.json"
        candidate = Path(state_dir).resolve() / subdir / safe_name
    if not candidate.is_file():
        raise TracerUsageError(f"{subdir} kaydı bulunamadı: {id_or_path}")
    try:
        data = json.loads(candidate.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise TracerUsageError(f"Kayıt okunamadı ({candidate}): {exc}") from exc
    if not isinstance(data, dict):
        raise TracerUsageError(f"Geçersiz kayıt biçimi: {candidate}")
    return data


def cmd_diff(
    *,
    before: str,
    after: str,
    state_dir: Path = DEFAULT_STATE_DIR,
    out_path: Path | None = None,
) -> dict[str, Any]:
    snap_before = _load_record(before, "snapshots", state_dir)
    snap_after = _load_record(after, "snapshots", state_dir)

    before_files: dict[str, dict[str, Any]] = snap_before.get("files", {})
    after_files: dict[str, dict[str, Any]] = snap_after.get("files", {})
    before_dirs = set(snap_before.get("dirs", []))
    after_dirs = set(snap_after.get("dirs", []))

    added_files = [after_files[p] for p in sorted(set(after_files) - set(before_files))]
    removed_files = [before_files[p] for p in sorted(set(before_files) - set(after_files))]
    modified_files: list[dict[str, Any]] = []
    for path in sorted(set(before_files) & set(after_files)):
        b_item, a_item = before_files[path], after_files[path]
        changed = (
            b_item.get("sha256") != a_item.get("sha256")
            if (b_item.get("sha256") and a_item.get("sha256"))
            else (b_item.get("size_bytes") != a_item.get("size_bytes") or b_item.get("mtime_ns") != a_item.get("mtime_ns"))
        )
        if changed:
            modified_files.append({
                "path": path,
                "before_size": b_item.get("size_bytes"),
                "after_size": a_item.get("size_bytes"),
                "before_sha256": b_item.get("sha256"),
                "after_sha256": a_item.get("sha256"),
            })

    added_dirs = sorted(after_dirs - before_dirs)
    removed_dirs = sorted(before_dirs - after_dirs)

    before_reg: dict[str, dict[str, str]] = snap_before.get("registry", {})
    after_reg: dict[str, dict[str, str]] = snap_after.get("registry", {})
    reg_added: dict[str, dict[str, str]] = {}
    reg_modified: dict[str, dict[str, dict[str, str]]] = {}
    reg_removed: dict[str, list[str]] = {}
    for reg_key in sorted(set(before_reg) | set(after_reg)):
        b_vals = before_reg.get(reg_key, {})
        a_vals = after_reg.get(reg_key, {})
        added_v = {k: a_vals[k] for k in sorted(set(a_vals) - set(b_vals))}
        removed_v = sorted(set(b_vals) - set(a_vals))
        mod_v = {
            k: {"before": b_vals[k], "after": a_vals[k]}
            for k in sorted(set(a_vals) & set(b_vals))
            if b_vals[k] != a_vals[k]
        }
        if added_v:
            reg_added[reg_key] = added_v
        if mod_v:
            reg_modified[reg_key] = mod_v
        if removed_v:
            reg_removed[reg_key] = removed_v

    diff_id = f"diff-{int(time.time())}-{uuid.uuid4().hex[:8]}"
    diff_path = Path(state_dir).resolve() / "diffs" / f"{diff_id}.json"
    total_added_bytes = sum(int(item.get("size_bytes", 0)) for item in added_files)
    diff_record = {
        "command": "diff",
        "diff_id": diff_id,
        "diff_path": str(diff_path),
        "created_at": time.time(),
        "before_snapshot_id": snap_before.get("snapshot_id"),
        "after_snapshot_id": snap_after.get("snapshot_id"),
        "roots": snap_after.get("roots", []),
        "summary": {
            "added_files": len(added_files),
            "modified_files": len(modified_files),
            "removed_files": len(removed_files),
            "added_dirs": len(added_dirs),
            "removed_dirs": len(removed_dirs),
            "total_added_bytes": total_added_bytes,
            "registry_keys_changed": len(set(reg_added) | set(reg_modified) | set(reg_removed)),
        },
        "added_files": added_files,
        "modified_files": modified_files,
        "removed_files": removed_files,
        "added_dirs": added_dirs,
        "removed_dirs": removed_dirs,
        "registry": {
            "added": reg_added,
            "modified": reg_modified,
            "removed": reg_removed,
        },
    }
    _atomic_write_json(diff_path, diff_record)
    if out_path is not None:
        resolved_out = Path(out_path).expanduser().resolve()
        diff_record["out_path"] = str(resolved_out)
        _atomic_write_json(resolved_out, diff_record)
    return diff_record


SAFE_HKCU_PREFIX = "HKCU\\SOFTWARE\\"
BLOCKED_HKCU_PREFIXES = (
    "HKCU\\SOFTWARE\\MICROSOFT\\WINDOWS",
    "HKCU\\SOFTWARE\\CLASSES",
    "HKCU\\SOFTWARE\\POLICIES",
)


def _check_registry_key_safety(reg_key: str) -> SafetyVerdict:
    normalized = reg_key.strip().replace("/", "\\")
    upper = normalized.upper()
    if not upper.startswith(SAFE_HKCU_PREFIX):
        return SafetyVerdict(False, "Yalnızca HKCU\\Software altındaki kullanıcı anahtarları temizlenebilir (HKLM engelli).")
    for blocked_prefix in BLOCKED_HKCU_PREFIXES:
        if upper.startswith(blocked_prefix):
            return SafetyVerdict(False, f"Korunan Windows kullanıcı kayıt dalı: {blocked_prefix}")
    parts = [p for p in normalized.split("\\") if p]
    if len(parts) < 3:
        return SafetyVerdict(False, "Kök HKCU\\Software doğrudan silinemez; en az alt uygulama anahtarı gerekir.")
    return SafetyVerdict(True)


def _export_reg_backup(entries: list[dict[str, Any]], dest_reg: Path, dest_json: Path) -> None:
    import ast as _ast

    dest_reg.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write_json(dest_json, {"exported_at": time.time(), "entries": entries})
    reg_lines = ["Windows Registry Editor Version 5.00", ""]
    for item in entries:
        full_key = str(item["key"]).replace("\r", "").replace("\n", "").replace("HKCU\\", "HKEY_CURRENT_USER\\", 1)
        reg_lines.append(f"[{full_key}]")
        for vname, vraw in item.get("expected_values", {}).items():
            clean_vname = str(vname).replace("\r", "").replace("\n", "")
            safe_vname = "@" if clean_vname == "(Default)" else '"' + clean_vname.replace("\\", "\\\\").replace('"', '\\"') + '"'
            reg_lines.append(f"; snapshot={str(vraw).replace(chr(13), '').replace(chr(10), '')}")
            if isinstance(vraw, str) and ":" in vraw:
                rtype_str, _, rlit = vraw.partition(":")
                try:
                    rtype = int(rtype_str)
                    parsed_val = _ast.literal_eval(rlit)
                except (ValueError, SyntaxError):
                    continue
                if rtype == 1 and isinstance(parsed_val, str):
                    esc = parsed_val.replace("\\", "\\\\").replace('"', '\\"').replace("\r", "").replace("\n", "")
                    reg_lines.append(f'{safe_vname}="{esc}"')
                elif rtype == 4 and isinstance(parsed_val, int):
                    reg_lines.append(f"{safe_vname}=dword:{parsed_val & 0xFFFFFFFF:08x}")
                elif rtype == 3 and isinstance(parsed_val, (bytes, bytearray)):
                    hex_bytes = ",".join(f"{b:02x}" for b in parsed_val)
                    reg_lines.append(f"{safe_vname}=hex:{hex_bytes}")
                elif rtype in {2, 7, 11}:
                    if isinstance(parsed_val, int) and rtype == 11:
                        raw_q = (parsed_val & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "little")
                        reg_lines.append(f"{safe_vname}=hex(b):{','.join(f'{b:02x}' for b in raw_q)}")
                    elif isinstance(parsed_val, str) and rtype == 2:
                        raw_e = (parsed_val + "\x00").encode("utf-16-le")
                        reg_lines.append(f"{safe_vname}=hex(2):{','.join(f'{b:02x}' for b in raw_e)}")
                    elif isinstance(parsed_val, list) and rtype == 7:
                        raw_m = ("\x00".join(str(x) for x in parsed_val) + "\x00\x00").encode("utf-16-le")
                        reg_lines.append(f"{safe_vname}=hex(7):{','.join(f'{b:02x}' for b in raw_m)}")
        reg_lines.append("")
    dest_reg.write_text("\r\n".join(reg_lines), encoding="utf-16")


def cmd_preview_clean(
    *,
    diff_ref: str | None = None,
    explicit_paths: list[Path] | None = None,
    allowed_roots: list[Path] | None = None,
    allow_modified: bool = False,
    include_registry: bool = False,
    ttl_seconds: int = DEFAULT_PLAN_TTL_SECONDS,
    state_dir: Path = DEFAULT_STATE_DIR,
    out_path: Path | None = None,
) -> dict[str, Any]:
    if bool(diff_ref) == bool(explicit_paths):
        raise TracerUsageError("Tam olarak biri verilmelidir: --diff veya --paths.")
    if ttl_seconds < 30 or ttl_seconds > 86_400:
        raise TracerUsageError("--ttl-seconds 30 ile 86400 arasında olmalıdır.")

    candidate_files: list[tuple[Path, str | None]] = []
    candidate_dirs: list[Path] = []
    candidate_registry: dict[str, dict[str, str]] = {}
    inferred_roots: list[Path] = []

    if diff_ref:
        diff_data = _load_record(diff_ref, "diffs", state_dir)
        inferred_roots = [Path(r).resolve() for r in diff_data.get("roots", [])]
        for item in diff_data.get("added_files", []):
            candidate_files.append((Path(item["path"]), item.get("sha256")))
        for dpath in diff_data.get("added_dirs", []):
            candidate_dirs.append(Path(dpath))
        if include_registry:
            candidate_registry = dict((diff_data.get("registry") or {}).get("added") or {})
    else:
        for raw_target in explicit_paths or []:
            p = Path(raw_target).expanduser()
            if _is_reparse_or_link(p):
                candidate_files.append((p, None))
                continue
            if p.is_file():
                candidate_files.append((p, None))
            elif p.is_dir():
                candidate_dirs.append(p)
                for dirpath, dirnames, filenames in os.walk(p, followlinks=False):
                    cur = Path(dirpath)
                    safe_d: list[str] = []
                    for dn in sorted(dirnames):
                        sub = cur / dn
                        if _is_reparse_or_link(sub):
                            candidate_files.append((sub, None))
                        else:
                            candidate_dirs.append(sub)
                            safe_d.append(dn)
                    dirnames[:] = safe_d
                    for fn in sorted(filenames):
                        candidate_files.append((cur / fn, None))
            else:
                candidate_files.append((p, None))

    roots = [Path(r).expanduser().resolve() for r in allowed_roots] if allowed_roots else inferred_roots
    if not roots:
        raise TracerUsageError(
            "--paths ile önizleme yaparken silme sınırını belirlemek için --allowed-roots zorunludur."
        )

    eligible_files: list[dict[str, Any]] = []
    eligible_dirs: list[str] = []
    blocked: list[dict[str, str]] = []
    missing: list[str] = []

    seen_files: set[str] = set()
    for fpath, expected_sha in candidate_files:
        key = str(fpath)
        if key in seen_files:
            continue
        seen_files.add(key)
        if not fpath.exists() and not fpath.is_symlink():
            missing.append(key)
            continue
        verdict = _check_target_safety(fpath, roots)
        if not verdict.allowed:
            blocked.append({"path": key, "reason": verdict.reason})
            continue
        resolved = fpath.resolve()
        if not resolved.is_file():
            blocked.append({"path": str(resolved), "reason": "Normal dosya değil."})
            continue
        live_sha, live_size = _sha256_file(resolved)
        if live_sha is None:
            blocked.append({
                "path": str(resolved),
                "reason": f"Dosya SHA-256 doğrulama sınırını ({MAX_HASH_FILE_BYTES} bayt) aşıyor.",
            })
            continue
        if expected_sha is not None and live_sha != expected_sha and not allow_modified:
            blocked.append({
                "path": str(resolved),
                "reason": "Dosya snapshot sonrasında değişmiş (--allow-modified verilmedi).",
            })
            continue
        eligible_files.append({
            "path": str(resolved),
            "size_bytes": live_size,
            "sha256": live_sha,
        })

    # Sort directories deepest-first so empty child directories unwind cleanly
    seen_dirs: set[str] = set()
    for dpath in sorted(candidate_dirs, key=lambda p: len(p.parts), reverse=True):
        if not dpath.exists() and not dpath.is_symlink():
            continue
        verdict = _check_target_safety(dpath, roots)
        if not verdict.allowed:
            blocked.append({"path": str(dpath), "reason": verdict.reason})
            continue
        resolved_dir = str(dpath.resolve())
        if resolved_dir not in seen_dirs:
            seen_dirs.add(resolved_dir)
            eligible_dirs.append(resolved_dir)

    eligible_registry: list[dict[str, Any]] = []
    for reg_key, added_vals in sorted(candidate_registry.items()):
        r_verdict = _check_registry_key_safety(reg_key)
        if not r_verdict.allowed:
            blocked.append({"path": reg_key, "reason": r_verdict.reason})
            continue
        eligible_registry.append({
            "key": reg_key,
            "value_names": sorted(added_vals.keys()),
            "expected_values": added_vals,
        })

    now = time.time()
    plan_id = f"clean-{int(now)}-{uuid.uuid4().hex[:8]}"
    plan_path = Path(state_dir).resolve() / "plans" / f"{plan_id}.json"
    total_reclaim_bytes = sum(int(item["size_bytes"]) for item in eligible_files)
    plan_body = {
        "command": "preview-clean",
        "plan_id": plan_id,
        "plan_path": str(plan_path),
        "status": "pending",
        "mutated": False,
        "created_at": now,
        "expires_at": now + ttl_seconds,
        "allowed_roots": [str(r) for r in roots],
        "source_diff": diff_ref,
        "include_registry": include_registry,
        "summary": {
            "eligible_files": len(eligible_files),
            "eligible_dirs": len(eligible_dirs),
            "eligible_registry_keys": len(eligible_registry),
            "blocked_targets": len(blocked),
            "missing_targets": len(missing),
            "reclaimable_bytes": total_reclaim_bytes,
        },
        "eligible_files": eligible_files,
        "eligible_dirs": eligible_dirs,
        "eligible_registry": eligible_registry,
        "blocked_targets": blocked,
        "missing_targets": missing,
    }
    _atomic_write_json(plan_path, plan_body)
    if out_path is not None:
        resolved_out = Path(out_path).expanduser().resolve()
        plan_body["out_path"] = str(resolved_out)
        _atomic_write_json(resolved_out, plan_body)
    return plan_body


def cmd_clean(
    *,
    plan_id: str,
    approved: bool,
    backup: bool = False,
    state_dir: Path = DEFAULT_STATE_DIR,
) -> dict[str, Any]:
    if approved is not True:
        raise TracerUsageError(
            "Silme işlemi için açık onay zorunludur: `clean --plan-id <ID> --approved` bayrağını ekleyin."
        )

    plans_dir = (Path(state_dir).resolve() / "plans").resolve()
    raw_plan = Path(plan_id.strip())
    safe_name = raw_plan.name if raw_plan.suffix == ".json" else f"{raw_plan.name}.json"
    plan_path = (plans_dir / safe_name).resolve()
    if plan_path.parent != plans_dir or not plan_path.is_file():
        raise TracerUsageError(f"Geçerli temizlik planı bulunamadı: {plan_id}")
    plan = _load_record(str(plan_path), "plans", state_dir)

    if plan.get("status") != "pending":
        raise TracerUsageError(f"Temizlik planı zaten kullanılmış veya geçersiz (durum={plan.get('status')}).")

    now = time.time()
    if now > float(plan.get("expires_at", 0)):
        plan["status"] = "expired"
        _atomic_write_json(plan_path, plan)
        raise TracerUsageError("Temizlik planının 15 dakikalık geçerlilik süresi doldu; yeniden `preview-clean` çalıştırın.")

    allowed_roots = [Path(r).resolve() for r in plan.get("allowed_roots", [])]
    backup_root = Path(state_dir).resolve() / "backups" / str(plan["plan_id"])

    removed_files: list[str] = []
    skipped_changed: list[dict[str, str]] = []
    already_missing: list[str] = []
    errors: list[dict[str, str]] = []
    reclaimed_bytes = 0

    for idx, entry in enumerate(plan.get("eligible_files", [])):
        fpath = Path(entry["path"])
        if not fpath.exists() and not fpath.is_symlink():
            already_missing.append(str(fpath))
            continue
        verdict = _check_target_safety(fpath, allowed_roots)
        if not verdict.allowed:
            skipped_changed.append({"path": str(fpath), "reason": verdict.reason})
            continue
        try:
            live_sha, live_size = _sha256_file(fpath)
        except OSError as exc:
            errors.append({"path": str(fpath), "error": str(exc)})
            continue
        if live_sha != entry.get("sha256") or live_size != entry.get("size_bytes"):
            skipped_changed.append({
                "path": str(fpath),
                "reason": "TOCTOU koruması: dosya preview-clean sonrasında değiştiği için silinmedi.",
            })
            continue
        try:
            if backup:
                backup_root.mkdir(parents=True, exist_ok=True)
                shutil.copy2(fpath, backup_root / f"{idx:04d}_{fpath.name}")
            fpath.unlink()
            removed_files.append(str(fpath))
            reclaimed_bytes += live_size
        except OSError as exc:
            errors.append({"path": str(fpath), "error": str(exc)})

    removed_dirs: list[str] = []
    skipped_nonempty_dirs: list[str] = []
    for raw_dir in sorted(plan.get("eligible_dirs", []), key=lambda s: len(Path(s).parts), reverse=True):
        dpath = Path(raw_dir)
        if not dpath.exists():
            continue
        verdict = _check_target_safety(dpath, allowed_roots)
        if not verdict.allowed:
            skipped_changed.append({"path": raw_dir, "reason": verdict.reason})
            continue
        try:
            dpath.rmdir()
            removed_dirs.append(raw_dir)
        except OSError:
            skipped_nonempty_dirs.append(raw_dir)

    removed_registry_values: list[str] = []
    removed_registry_keys: list[str] = []
    registry_backup_path: str | None = None
    planned_reg = plan.get("eligible_registry") or []
    if planned_reg:
        reg_file = backup_root / "registry_backup.reg"
        reg_json = backup_root / "registry_backup.json"
        _export_reg_backup(planned_reg, reg_file, reg_json)
        registry_backup_path = str(reg_file)
        if os.name == "nt":
            import winreg

            for reg_entry in sorted(planned_reg, key=lambda item: len(str(item["key"]).split("\\")), reverse=True):
                full_key = str(reg_entry["key"])
                r_verdict = _check_registry_key_safety(full_key)
                if not r_verdict.allowed:
                    skipped_changed.append({"path": full_key, "reason": r_verdict.reason})
                    continue
                sub_path = full_key.split("\\", 1)[1]
                expected_map: dict[str, str] = reg_entry.get("expected_values") or {}
                try:
                    with winreg.OpenKey(
                        winreg.HKEY_CURRENT_USER, sub_path, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE
                    ) as handle:
                        for vname, exp_repr in expected_map.items():
                            raw_name = "" if vname == "(Default)" else vname
                            try:
                                cur_data, cur_type = winreg.QueryValueEx(handle, raw_name)
                            except FileNotFoundError:
                                already_missing.append(f"{full_key}\\{vname}")
                                continue
                            if f"{cur_type}:{cur_data!r}" != exp_repr:
                                skipped_changed.append({
                                    "path": f"{full_key}\\{vname}",
                                    "reason": "TOCTOU koruması: kayıt değeri preview sonrasında değişmiş.",
                                })
                                continue
                            winreg.DeleteValue(handle, raw_name)
                            removed_registry_values.append(f"{full_key}\\{vname}")
                    # Remove subkey only if completely empty (0 subkeys and 0 values)
                    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, sub_path, 0, winreg.KEY_READ) as chk:
                        sub_count, val_count, _ = winreg.QueryInfoKey(chk)
                    if sub_count == 0 and val_count == 0:
                        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub_path)
                        removed_registry_keys.append(full_key)
                except FileNotFoundError:
                    already_missing.append(full_key)
                except OSError as exc:
                    errors.append({"path": full_key, "error": str(exc)})

    plan["status"] = "executed"
    plan["executed_at"] = time.time()
    _atomic_write_json(plan_path, plan)

    audit_path = Path(state_dir).resolve() / "audit" / f"{plan['plan_id']}.json"
    result = {
        "command": "clean",
        "status": "completed" if not errors else "completed_with_errors",
        "approved": True,
        "plan_id": plan["plan_id"],
        "backup_dir": str(backup_root) if (backup and removed_files) or registry_backup_path else None,
        "registry_backup_path": registry_backup_path,
        "audit_path": str(audit_path),
        "summary": {
            "removed_files": len(removed_files),
            "removed_dirs": len(removed_dirs),
            "removed_registry_values": len(removed_registry_values),
            "removed_registry_keys": len(removed_registry_keys),
            "reclaimed_bytes": reclaimed_bytes,
            "skipped_changed": len(skipped_changed),
            "skipped_nonempty_dirs": len(skipped_nonempty_dirs),
            "already_missing": len(already_missing),
            "errors": len(errors),
        },
        "removed_files": removed_files,
        "removed_dirs": removed_dirs,
        "removed_registry_values": removed_registry_values,
        "removed_registry_keys": removed_registry_keys,
        "skipped_changed": skipped_changed,
        "skipped_nonempty_dirs": skipped_nonempty_dirs,
        "already_missing": already_missing,
        "errors": errors,
    }
    _atomic_write_json(audit_path, result)
    audit_jsonl_path = _append_audit_jsonl(
        state_dir,
        {
            "timestamp": time.time(),
            "command": "clean",
            "plan_id": plan["plan_id"],
            "summary": result["summary"],
            "audit_path": str(audit_path),
        },
    )
    result["audit_jsonl_path"] = str(audit_jsonl_path)
    return result


RECOVERY_MOUNT_RE = re.compile(r"^(?:HKLM|HKU)\\DP_RECOVERY_[A-Z0-9_-]{1,48}$", re.IGNORECASE)
KNOWN_SYSTEM_HIVES = ("SOFTWARE", "SYSTEM", "SAM", "SECURITY", "DEFAULT")


def _resolve_offline_path(path: Path) -> Path:
    expanded = path.expanduser()
    if os.name == "nt" and expanded.drive and len(expanded.drive) == 2:
        import ctypes

        buf = ctypes.create_unicode_buffer(1024)
        if ctypes.windll.kernel32.QueryDosDeviceW(expanded.drive, buf, 1024):
            raw_target = buf.value
            if raw_target.startswith("\\??\\"):
                real_base = Path(raw_target[4:])
                rel = expanded.as_posix()[len(expanded.drive) :].lstrip("/")
                return (real_base / rel).resolve()
    return expanded.resolve()


def _validate_offline_windows_root(windows_root: Path) -> Path:
    if _is_reparse_or_link(windows_root):
        raise TracerUsageError(f"Çevrimdışı Windows kökü sembolik bağlantı / junction olamaz: {windows_root}")
    resolved = _resolve_offline_path(windows_root)
    if not resolved.is_dir():
        raise TracerUsageError(f"Çevrimdışı Windows dizini bulunamadı: {resolved}")
    live_sysroot = os.getenv("SystemRoot") or os.getenv("WINDIR")
    if live_sysroot and resolved == Path(live_sysroot).resolve():
        raise TracerUsageError(
            f"Canlı çalışan Windows dizini ({resolved}) çevrimdışı kurtarma hedefi olarak bağlanamaz!"
        )
    return resolved


def _validate_offline_hive_file(hive_path: Path, windows_root: Path | None = None) -> Path:
    if _is_reparse_or_link(hive_path):
        raise TracerUsageError(f"Hive dosyası sembolik bağlantı / junction olamaz: {hive_path}")
    resolved = _resolve_offline_path(hive_path)
    if not resolved.is_file():
        raise TracerUsageError(f"Çevrimdışı kayıt kovuğu (hive) dosyası bulunamadı: {resolved}")
    live_sysroot = os.getenv("SystemRoot") or os.getenv("WINDIR")
    if live_sysroot:
        live_root = Path(live_sysroot).resolve()
        if resolved == live_root or live_root in resolved.parents:
            raise TracerUsageError("Canlı sistem C:\\Windows altındaki aktif hive dosyalarına doğrudan müdahale engellendi.")
    if windows_root is not None:
        w_root = _validate_offline_windows_root(windows_root)
        allowed_bases = {w_root, w_root.parent}
        if not any(base in resolved.parents for base in allowed_bases):
            raise TracerUsageError(f"Hive dosyası hedef kurtarma diski kapsamı dışında: {resolved}")
    return resolved


def _reg_exe() -> str:
    sys_root = Path(os.getenv("SystemRoot") or r"C:\Windows")
    cand = sys_root / "System32" / "reg.exe"
    return str(cand if cand.is_file() else "reg.exe")


def cmd_recovery(
    *,
    action: str,
    windows_root: Path | None = None,
    hive_path: Path | None = None,
    mount_key: str = "",
    backup_id: str = "",
    approved: bool = False,
    state_dir: Path = DEFAULT_STATE_DIR,
) -> dict[str, Any]:
    """Offline secondary Windows disk & registry hive recovery (`--mode recovery`)."""
    state_root = Path(state_dir).resolve()
    backups_dir = state_root / "recovery-backups"

    if action == "probe":
        if windows_root is None:
            raise TracerUsageError("probe için --windows-root (örn: D:\\Windows) zorunludur.")
        w_root = _validate_offline_windows_root(windows_root)
        cfg_dir = w_root / "System32" / "config"
        discovered_hives: list[dict[str, Any]] = []
        if cfg_dir.is_dir() and not _is_reparse_or_link(cfg_dir):
            for h_name in KNOWN_SYSTEM_HIVES:
                cand = cfg_dir / h_name
                if cand.is_file() and not _is_reparse_or_link(cand):
                    sha, sz = _sha256_file(cand, max_bytes=256 * 1024 * 1024)
                    discovered_hives.append({"kind": "system_hive", "name": h_name, "path": str(cand), "size_bytes": sz, "sha256": sha})
        users_dir = w_root.parent / "Users"
        if users_dir.is_dir() and not _is_reparse_or_link(users_dir):
            for user_sub in sorted(users_dir.iterdir()):
                if not user_sub.is_dir() or _is_reparse_or_link(user_sub):
                    continue
                ntuser = user_sub / "NTUSER.DAT"
                if ntuser.is_file() and not _is_reparse_or_link(ntuser):
                    sha, sz = _sha256_file(ntuser, max_bytes=256 * 1024 * 1024)
                    discovered_hives.append({
                        "kind": "user_hive",
                        "name": f"{user_sub.name}/NTUSER.DAT",
                        "path": str(ntuser),
                        "size_bytes": sz,
                        "sha256": sha,
                    })
        return {
            "command": "recovery",
            "action": "probe",
            "mode": "recovery",
            "read_only": True,
            "mutated": False,
            "windows_root": str(w_root),
            "hive_count": len(discovered_hives),
            "hives": discovered_hives,
        }

    if action == "hive-backup":
        if hive_path is None:
            raise TracerUsageError("hive-backup için --hive-path zorunludur.")
        src = _validate_offline_hive_file(hive_path, windows_root)
        sha_src, sz_src = _sha256_file(src, max_bytes=512 * 1024 * 1024)
        if sha_src is None:
            raise TracerUsageError("Hive dosyası 512 MiB yedekleme sınırını aşıyor.")
        backups_dir.mkdir(parents=True, exist_ok=True)
        b_id = f"hivbak-{int(time.time())}-{uuid.uuid4().hex[:8]}"
        dst_hiv = backups_dir / f"{b_id}.hiv"
        shutil.copy2(src, dst_hiv)
        sha_dst, sz_dst = _sha256_file(dst_hiv, max_bytes=512 * 1024 * 1024)
        if sha_dst != sha_src or sz_dst != sz_src:
            dst_hiv.unlink(missing_ok=True)
            raise TracerUsageError("Yedeklenen hive dosyasının SHA-256 doğrulaması başarısız oldu!")
        preexisting_companions = sorted(
            p.name for p in src.parent.glob(f"{src.name}*") if p.is_file() and p.name != src.name
        )
        manifest = {
            "backup_id": b_id,
            "created_at": time.time(),
            "source_hive": str(src),
            "backup_file": str(dst_hiv),
            "size_bytes": sz_dst,
            "sha256": sha_dst,
            "preexisting_companions": preexisting_companions,
        }
        _atomic_write_json(backups_dir / f"{b_id}.json", manifest)
        audit_jsonl = _append_audit_jsonl(state_root, {"timestamp": time.time(), "command": "recovery.hive-backup", **manifest})
        return {
            "command": "recovery",
            "action": "hive-backup",
            "mode": "recovery",
            "target_disk_mutated": False,
            "audit_jsonl_path": str(audit_jsonl),
            **manifest,
        }

    if action == "hive-mount":
        if approved is not True:
            raise TracerUsageError("Çevrimdışı hive bağlamak (reg load) için --approved bayrağı zorunludur.")
        if hive_path is None:
            raise TracerUsageError("hive-mount için --hive-path zorunludur.")
        norm_key = mount_key.strip().replace("/", "\\").upper()
        if not RECOVERY_MOUNT_RE.fullmatch(norm_key):
            raise TracerUsageError(
                "mount-key yalnızca izole 'HKLM\\DP_RECOVERY_<AD>' veya 'HKU\\DP_RECOVERY_<AD>' biçiminde olabilir."
            )
        src = _validate_offline_hive_file(hive_path, windows_root)
        proc = subprocess.run(
            [_reg_exe(), "load", norm_key, str(src)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
        if proc.returncode != 0:
            raise TracerUsageError(f"reg load başarısız (kod={proc.returncode}): {(proc.stderr or proc.stdout).strip()}")
        audit_jsonl = _append_audit_jsonl(
            state_root,
            {"timestamp": time.time(), "command": "recovery.hive-mount", "mount_key": norm_key, "hive_path": str(src)},
        )
        return {
            "command": "recovery",
            "action": "hive-mount",
            "mode": "recovery",
            "mounted": True,
            "mount_key": norm_key,
            "hive_path": str(src),
            "audit_jsonl_path": str(audit_jsonl),
        }

    if action == "hive-unmount":
        if approved is not True:
            raise TracerUsageError("Çevrimdışı hive ayırmak (reg unload) için --approved bayrağı zorunludur.")
        norm_key = mount_key.strip().replace("/", "\\").upper()
        if not RECOVERY_MOUNT_RE.fullmatch(norm_key):
            raise TracerUsageError(
                "mount-key yalnızca izole 'HKLM\\DP_RECOVERY_<AD>' veya 'HKU\\DP_RECOVERY_<AD>' biçiminde olabilir."
            )
        gc.collect()
        proc = subprocess.run(
            [_reg_exe(), "unload", norm_key],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
        if proc.returncode != 0:
            raise TracerUsageError(f"reg unload başarısız (kod={proc.returncode}): {(proc.stderr or proc.stdout).strip()}")
        audit_jsonl = _append_audit_jsonl(
            state_root,
            {"timestamp": time.time(), "command": "recovery.hive-unmount", "mount_key": norm_key},
        )
        return {
            "command": "recovery",
            "action": "hive-unmount",
            "mode": "recovery",
            "unmounted": True,
            "mount_key": norm_key,
            "audit_jsonl_path": str(audit_jsonl),
        }

    if action == "hive-restore":
        if approved is not True:
            raise TracerUsageError("Hive yedeğini geri yüklemek için --approved bayrağı zorunludur.")
        clean_bid = backup_id.strip()
        if not clean_bid or not re.fullmatch(r"hivbak-\d+-[0-9a-f]{8}", clean_bid):
            raise TracerUsageError("hive-restore için geçerli --backup-id (hivbak-...) zorunludur.")
        meta_path = (backups_dir / f"{clean_bid}.json").resolve()
        if meta_path.parent != backups_dir.resolve() or not meta_path.is_file():
            raise TracerUsageError(f"Kurtarma yedeği bulunamadı: {backup_id}")
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        bak_file = Path(str(meta["backup_file"])).resolve()
        if not bak_file.is_file():
            raise TracerUsageError("Kurtarma yedek (.hiv) dosyası eksik.")
        live_bak_sha, _ = _sha256_file(bak_file, max_bytes=512 * 1024 * 1024)
        if live_bak_sha != meta.get("sha256"):
            raise TracerUsageError("Kurtarma yedeğinin SHA-256 bütünlüğü bozulmuş; geri yükleme iptal edildi!")
        dst = _validate_offline_hive_file(hive_path or Path(str(meta["source_hive"])), windows_root)
        # Pre-restore safety snapshot inside state_dir (zero residual files on target disk!)
        pre_safety = backups_dir / f"pre-restore-{int(time.time())}-{uuid.uuid4().hex[:6]}.hiv"
        shutil.copy2(dst, pre_safety)
        shutil.copy2(bak_file, dst)
        # Clean transient kernel NtLoadKey transaction log artifacts (.LOG1/.LOG2/.blf/.regtrans-ms) not present at backup time
        preexisting = set(meta.get("preexisting_companions") or [])
        transient_suffixes = {".LOG", ".LOG1", ".LOG2", ".BLF", ".REGTRANS-MS"}
        for comp in dst.parent.glob(f"{dst.name}*"):
            if (
                comp.is_file()
                and comp.name != dst.name
                and comp.name not in preexisting
                and comp.suffix.upper() in transient_suffixes
            ):
                comp.unlink(missing_ok=True)
        restored_sha, restored_sz = _sha256_file(dst, max_bytes=512 * 1024 * 1024)
        if restored_sha != meta.get("sha256"):
            raise TracerUsageError("Geri yüklenen hive dosyasının SHA-256 doğrulaması başarısız oldu!")
        audit_jsonl = _append_audit_jsonl(
            state_root,
            {
                "timestamp": time.time(),
                "command": "recovery.hive-restore",
                "backup_id": backup_id,
                "restored_hive": str(dst),
                "sha256": restored_sha,
                "safety_copy": str(pre_safety),
            },
        )
        return {
            "command": "recovery",
            "action": "hive-restore",
            "mode": "recovery",
            "restored": True,
            "backup_id": backup_id,
            "restored_hive": str(dst),
            "size_bytes": restored_sz,
            "sha256": restored_sha,
            "safety_copy": str(pre_safety),
            "audit_jsonl_path": str(audit_jsonl),
        }

    raise TracerUsageError(f"Bilinmeyen recovery eylemi: {action}")


def _format_human(result: dict[str, Any]) -> str:
    cmd = result.get("command")
    if cmd == "discover":
        lines = [
            f"[OK] Kurulum Keşfi (salt-okunur): {result['program_count']} kayıtlı uygulama bulundu.",
            f"     Eksik kurulum klasörü olan kayıt sayısı: {len(result['broken_install_locations'])}",
        ]
        for fp in result.get("footprints", []):
            lines.append(f"  Kök: {fp['root']} (mevcut={fp['exists']}, öğe={fp['entry_count']})")
            for entry in fp.get("entries", [])[:15]:
                lines.append(
                    f"    - [{entry['kind']}] {entry['name']} ({entry['sampled_files']} dosya, {entry['sampled_bytes']} B)"
                )
        return "\n".join(lines)
    if cmd == "snapshot":
        return (
            f"[OK] Snapshot alındı: {result['snapshot_id']}\n"
            f"     Dosya: {result['file_count']} · Klasör: {result['dir_count']} · "
            f"Boyut: {result['total_bytes']} B · Kayıt: {result['snapshot_path']}"
        )
    if cmd == "diff":
        s = result["summary"]
        return (
            f"[OK] Fark raporu hazır: {result['diff_id']}\n"
            f"     Eklenen dosya: {s['added_files']} ({s['total_added_bytes']} B) · "
            f"Değişen: {s['modified_files']} · Silinen: {s['removed_files']} · "
            f"Eklenen klasör: {s['added_dirs']}"
        )
    if cmd == "preview-clean":
        s = result["summary"]
        return (
            f"[ÖNİZLEME] Temizlik planı oluşturuldu (silme yapılmadı): {result['plan_id']}\n"
            f"           Uygun dosya: {s['eligible_files']} · Uygun klasör: {s['eligible_dirs']} · "
            f"Engellenen: {s['blocked_targets']} · Kazanılacak: {s['reclaimable_bytes']} B\n"
            f"           Uygulamak için: python tools/install_tracer.py clean --plan-id {result['plan_id']} --approved"
        )
    if cmd == "clean":
        s = result["summary"]
        return (
            f"[TAMAMLANDI] Onaylı temizlik yürütüldü: {result['plan_id']}\n"
            f"             Silinen dosya: {s['removed_files']} · Silinen boş klasör: {s['removed_dirs']} · "
            f"Kazanılan: {s['reclaimed_bytes']} B · TOCTOU atlanan: {s['skipped_changed']}"
        )
    return json.dumps(result, ensure_ascii=False, indent=2)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="install_tracer.py",
        description="DeepPanda CLI-first kurulum izleyici, kalıntı temizleyici ve çevrimdışı kurtarma (--mode recovery) aracı.",
    )
    parser.add_argument(
        "--mode",
        choices=["normal", "recovery"],
        default="normal",
        help="Çalışma kipi: normal (varsayılan) veya recovery (çevrimdışı Windows diski & hive kurtarma).",
    )
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="Bağımsız tek dosya (.exe) doğrulaması için sonlu kendi-kendini sınama kipini çalıştırır.",
    )
    sub = parser.add_subparsers(dest="subcommand", required=False)

    p_disc = sub.add_parser("discover", help="Kurulu programları ve izlenen klasör ayak izlerini salt-okunur listeler.")
    p_disc.add_argument("--query", default="", help="Ad/yayımcı/yol filtresi.")
    p_disc.add_argument("--roots", nargs="*", type=Path, help="İncelenecek kök klasörler.")
    p_disc.add_argument("--limit", type=int, default=100, help="Maksimum sonuç sayısı (1-1000).")
    p_disc.add_argument("--json", action="store_true", help="Yapılandırılmış JSON çıktısı üret.")

    p_snap = sub.add_parser("snapshot", help="Seçili kök klasörlerin ve isteğe bağlı kayıt anahtarlarının SHA-256 görüntüsünü alır.")
    p_snap.add_argument("--label", default="state", help="Snapshot etiketi (örn: before, after).")
    p_snap.add_argument("--roots", nargs="+", type=Path, help="İzlenecek kök klasörler.")
    p_snap.add_argument("--target", nargs="+", type=Path, dest="target_roots", help="--roots için uyumluluk takma adı.")
    p_snap.add_argument("--out", type=Path, default=None, help="Snapshot JSON çıktısının kaydedileceği ek dosya yolu.")
    p_snap.add_argument("--registry-keys", nargs="*", default=[], help="İsteğe bağlı HKCU\\Software\\... anahtarları.")
    p_snap.add_argument("--max-files", type=int, default=DEFAULT_MAX_FILES, help="Maksimum dosya sınırı.")
    p_snap.add_argument("--state-dir", type=Path, default=DEFAULT_STATE_DIR, help="Snapshot kayıt dizini.")
    p_snap.add_argument("--json", action="store_true", help="Yapılandırılmış JSON çıktısı üret.")

    p_diff = sub.add_parser("diff", help="İki snapshot arasındaki dosya, klasör ve registry farklarını hesaplar.")
    p_diff.add_argument("--before", required=True, help="Önceki snapshot kimliği veya JSON yolu.")
    p_diff.add_argument("--after", required=True, help="Sonraki snapshot kimliği veya JSON yolu.")
    p_diff.add_argument("--out", type=Path, default=None, help="Diff JSON çıktısının kaydedileceği ek dosya yolu.")
    p_diff.add_argument("--state-dir", type=Path, default=DEFAULT_STATE_DIR, help="Durum dizini.")
    p_diff.add_argument("--json", action="store_true", help="Yapılandırılmış JSON çıktısı üret.")

    p_prev = sub.add_parser("preview-clean", help="Silme yapmadan SHA-256 kilitli tek kullanımlık temizlik planı üretir.")
    p_prev.add_argument("--diff", dest="diff_ref", help="Diff kimliği veya JSON yolu.")
    p_prev.add_argument("--paths", nargs="+", type=Path, help="Doğrudan temizlenecek hedef yollar.")
    p_prev.add_argument("--allowed-roots", nargs="+", type=Path, help="Silmeye izin verilen üst kök dizinler.")
    p_prev.add_argument("--allow-modified", action="store_true", help="Snapshot sonrası değişen ekli dosyaları da plana dahil et.")
    p_prev.add_argument("--include-registry", action="store_true", help="Diff içindeki güvenli HKCU\\Software kayıt eklemelerini de (.reg yedekli) plana dahil et.")
    p_prev.add_argument("--ttl-seconds", type=int, default=DEFAULT_PLAN_TTL_SECONDS, help="Plan geçerlilik süresi (sn).")
    p_prev.add_argument("--out", type=Path, default=None, help="Plan JSON çıktısının kaydedileceği ek dosya yolu.")
    p_prev.add_argument("--state-dir", type=Path, default=DEFAULT_STATE_DIR, help="Durum dizini.")
    p_prev.add_argument("--json", action="store_true", help="Yapılandırılmış JSON çıktısı üret.")

    p_clean = sub.add_parser("clean", help="Önizlenmiş planı TOCTOU SHA-256 kontrolü ve açık onayla yürütür.")
    p_clean.add_argument("--plan-id", default="", help="preview-clean tarafından üretilen plan kimliği veya yolu.")
    p_clean.add_argument("--diff", dest="diff_ref", default=None, help="Doğrudan diff dosyasından tek kullanımlık plan üretip temizler.")
    p_clean.add_argument("--allowed-roots", nargs="+", type=Path, default=None, help="Silmeye izin verilen üst kök dizinler.")
    p_clean.add_argument("--approved", action="store_true", help="Gerçek silme onayı (zorunlu).")
    p_clean.add_argument("--backup", action="store_true", help="Silmeden önce yedek kopya al.")
    p_clean.add_argument("--state-dir", type=Path, default=DEFAULT_STATE_DIR, help="Durum dizini.")
    p_clean.add_argument("--json", action="store_true", help="Yapılandırılmış JSON çıktısı üret.")

    p_rec = sub.add_parser(
        "recovery",
        help="Çevrimdışı ikincil Windows diski (örn: D:\\Windows) ve kayıt kovuğu (reg load/unload) kurtarma işlemleri.",
    )
    p_rec.add_argument(
        "recovery_action",
        choices=["probe", "hive-backup", "hive-mount", "hive-unmount", "hive-restore"],
        help="Çevrimdışı kurtarma eylemi.",
    )
    p_rec.add_argument("--windows-root", type=Path, default=None, help="Çevrimdışı Windows dizini (örn: D:\\Windows).")
    p_rec.add_argument("--hive-path", type=Path, default=None, help="Hedef çevrimdışı hive dosyası yolu.")
    p_rec.add_argument("--mount-key", default="HKU\\DP_RECOVERY_HIVE", help="Geçici reg load anahtarı (HKU\\DP_RECOVERY_*).")
    p_rec.add_argument("--backup-id", default="", help="Geri yüklenecek hive yedek kimliği (hivbak-...).")
    p_rec.add_argument("--approved", action="store_true", help="Bağlama/ayırma/geri yükleme için zorunlu onay.")
    p_rec.add_argument("--state-dir", type=Path, default=DEFAULT_STATE_DIR, help="Yedek ve denetim kayıt dizini.")
    p_rec.add_argument("--json", action="store_true", help="Yapılandırılmış JSON çıktısı üret.")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "self_test", False):
        verdict = _check_target_safety(Path("C:/Windows/System32"), [Path("C:/Windows")])
        payload = {
            "ok": not verdict.allowed,
            "tool": "DeepPanda-InstallTracer-Recovery",
            "mode": args.mode,
            "system_root_guard_active": not verdict.allowed,
        }
        print(json.dumps(payload, ensure_ascii=False))
        return 0 if payload["ok"] else 1
    if not args.subcommand:
        parser.error("Bir alt komut belirtilmelidir (discover, snapshot, diff, preview-clean, clean, recovery) veya --self-test kullanılmalıdır.")
    as_json = bool(getattr(args, "json", False))
    try:
        if args.subcommand == "discover":
            result = cmd_discover(query=args.query, roots=args.roots, limit=args.limit)
        elif args.subcommand == "snapshot":
            merged_roots = [*(args.roots or []), *(args.target_roots or [])]
            result = cmd_snapshot(
                label=args.label,
                roots=merged_roots,
                registry_keys=args.registry_keys,
                state_dir=args.state_dir,
                max_files=args.max_files,
                out_path=args.out,
            )
        elif args.subcommand == "diff":
            result = cmd_diff(
                before=args.before,
                after=args.after,
                state_dir=args.state_dir,
                out_path=args.out,
            )
        elif args.subcommand == "preview-clean":
            result = cmd_preview_clean(
                diff_ref=args.diff_ref,
                explicit_paths=args.paths,
                allowed_roots=args.allowed_roots,
                allow_modified=args.allow_modified,
                include_registry=args.include_registry,
                ttl_seconds=args.ttl_seconds,
                state_dir=args.state_dir,
                out_path=args.out,
            )
        elif args.subcommand == "clean":
            target_plan_id = args.plan_id
            if not target_plan_id and args.diff_ref:
                auto_plan = cmd_preview_clean(
                    diff_ref=args.diff_ref,
                    explicit_paths=None,
                    allowed_roots=args.allowed_roots,
                    allow_modified=False,
                    include_registry=False,
                    ttl_seconds=DEFAULT_PLAN_TTL_SECONDS,
                    state_dir=args.state_dir,
                )
                target_plan_id = str(auto_plan["plan_id"])
            if not target_plan_id:
                raise TracerUsageError("clean komutu için --plan-id veya --diff belirtilmelidir.")
            result = cmd_clean(
                plan_id=target_plan_id,
                approved=args.approved,
                backup=args.backup,
                state_dir=args.state_dir,
            )
        elif args.subcommand == "recovery":
            result = cmd_recovery(
                action=args.recovery_action,
                windows_root=args.windows_root,
                hive_path=args.hive_path,
                mount_key=args.mount_key,
                backup_id=args.backup_id,
                approved=args.approved,
                state_dir=args.state_dir,
            )
        else:  # pragma: no cover
            raise TracerUsageError(f"Bilinmeyen alt komut: {args.subcommand}")
    except TracerUsageError as exc:
        if as_json:
            print(json.dumps({"status": "error", "command": args.subcommand, "error": str(exc)}, ensure_ascii=False, indent=2))
        else:
            print(f"[HATA] {exc}", file=sys.stderr)
        return 2

    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(_format_human(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
