"""DeepPanda AI Next — Windows Autonomous Watchdog & Immune System.

Bu eklenti, arka planda çalışan izlenen süreçleri ve çökmeleri (crash) takip eder;
yalnız açıkça izlemeye alınmış `source_root` altındaki `.py` dosyalarında idempotent
ve AST-doğrulamalı koruyucu yama uygular.
"""

from __future__ import annotations

import ast
import json
import logging
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from app.plugins.contracts import PluginManifest

if TYPE_CHECKING:
    from app.plugins.gateway import PluginGateway

logger = logging.getLogger(__name__)

TRACEBACK_PATTERN = re.compile(r'File "([^"]+)", line (\d+), in ([^\n]+)\n\s*(.*?)\n([A-Za-z0-9_]+Error:[^\n]*)')
PROCESS_NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,99}$")
COMPOUND_PREFIXES = (
    "try:", "except", "finally:", "elif ", "else:", "def ", "async def ",
    "class ", "@", "#", "with ", "async with ", "for ", "async for ", "while ", "if ",
)
MAX_STORED_INCIDENTS = 500


class WatchdogApprovalRequired(Exception):
    pass


class WindowsWatchdogPlugin:
    manifest = PluginManifest(
        plugin_id="windows_watchdog",
        display_name="Windows Autonomous Watchdog & Immune System",
        description=(
            "Windows süreç çökme izleyicisi ve bağışıklık sistemi; çökme anında hata izini "
            "yakalar, kaynak kodunu otonom onarır ve servisi saniyeler içinde yeniden başlatır."
        ),
        actions=("status", "watch_process", "unwatch_process", "report_incident", "heal_incident", "incidents"),
    )

    def __init__(
        self,
        gateway: PluginGateway | None = None,
        state_dir: Path | None = None,
        spawner: Any = None,
    ) -> None:
        self.gateway = gateway
        data_dir = Path(os.getenv("AI_DATA_DIR", "/data"))
        self.state_dir = (state_dir or data_dir / "watchdog").resolve()
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self._db_file = self.state_dir / "watchdog_state.json"
        self._spawner = spawner or self._default_spawn
        self._lock = threading.Lock()

    @staticmethod
    def _default_spawn(command: str, cwd: Path | None) -> None:
        subprocess.Popen(
            command,
            shell=True,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def _read_state(self) -> dict[str, Any]:
        try:
            if self._db_file.is_file():
                data = json.loads(self._db_file.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return {
                        "watched_processes": data.get("watched_processes") if isinstance(data.get("watched_processes"), dict) else {},
                        "incidents": data.get("incidents") if isinstance(data.get("incidents"), list) else [],
                    }
        except (OSError, ValueError):
            return {"watched_processes": {}, "incidents": []}
        return {"watched_processes": {}, "incidents": []}

    def _write_state(self, data: dict[str, Any]) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        temp_file = self._db_file.with_suffix(".tmp")
        temp_file.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        temp_file.replace(self._db_file)

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action == "status":
            return self._status()
        if action == "watch_process":
            return self._watch_process(payload)
        if action == "unwatch_process":
            return self._unwatch_process(payload)
        if action == "report_incident":
            return self._report_incident(payload)
        if action == "heal_incident":
            return self._heal_incident(payload)
        if action == "incidents":
            return self._incidents(payload)
        raise ValueError(f"Desteklenmeyen eylem: {action}")

    def _status(self) -> dict[str, Any]:
        with self._lock:
            state = self._read_state()
        watched = state.get("watched_processes", {})
        incidents = state.get("incidents", [])
        return {
            "status": "active",
            "watched_count": len(watched),
            "total_incidents": len(incidents),
            "healed_count": sum(1 for inc in incidents if inc.get("status") == "healed"),
            "watched_processes": list(watched.keys()),
        }

    def _watch_process(self, payload: dict[str, Any]) -> dict[str, Any]:
        name = str(payload.get("name", "")).strip().lower()
        if not PROCESS_NAME_PATTERN.fullmatch(name):
            raise ValueError("name 1-100 karakter arası geçerli bir süreç adı olmalıdır.")
        command = str(payload.get("command", "")).strip()[:500]
        raw_root = str(payload.get("source_root", "")).strip()
        resolved_root = ""
        if raw_root:
            root_path = Path(raw_root).resolve()
            if not root_path.is_dir():
                raise ValueError(f"source_root mevcut bir dizin olmalıdır: {raw_root}")
            resolved_root = str(root_path)

        with self._lock:
            state = self._read_state()
            state["watched_processes"][name] = {
                "name": name,
                "command": command,
                "source_root": resolved_root,
                "added_at": time.time(),
            }
            self._write_state(state)
        return {"status": "watching", "name": name, "command": command, "source_root": resolved_root}

    def _unwatch_process(self, payload: dict[str, Any]) -> dict[str, Any]:
        name = str(payload.get("name", "")).strip().lower()
        if not name:
            raise ValueError("name gereklidir.")
        with self._lock:
            state = self._read_state()
            removed = state["watched_processes"].pop(name, None) is not None
            self._write_state(state)
        return {"status": "unwatched" if removed else "not_found", "name": name}

    def _report_incident(self, payload: dict[str, Any]) -> dict[str, Any]:
        process_name = str(payload.get("process_name", "")).strip().lower()
        if not PROCESS_NAME_PATTERN.fullmatch(process_name):
            raise ValueError("process_name geçerli bir süreç adı olmalıdır.")
        stderr = str(payload.get("stderr", "")).strip()
        raw_exit = payload.get("exit_code", 1)
        if isinstance(raw_exit, bool) or not isinstance(raw_exit, int) or raw_exit == 0:
            raise ValueError("exit_code sıfır olmayan bir tam sayı olmalıdır.")

        failing_file = None
        failing_line = None
        error_name = None
        match = TRACEBACK_PATTERN.findall(stderr)
        if match:
            last_match = match[-1]
            failing_file = last_match[0]
            failing_line = int(last_match[1])
            error_name = last_match[4]

        with self._lock:
            state = self._read_state()
            seq = len(state.get("incidents", [])) + 1
            incident_id = f"inc-{int(time.time())}-{seq}"
            incident = {
                "id": incident_id,
                "process_name": process_name,
                "exit_code": raw_exit,
                "failing_file": failing_file,
                "failing_line": failing_line,
                "error_name": error_name,
                "stderr": stderr[:3000],
                "status": "reported",
                "timestamp": time.time(),
            }
            state["incidents"].append(incident)
            if len(state["incidents"]) > MAX_STORED_INCIDENTS:
                state["incidents"] = state["incidents"][-MAX_STORED_INCIDENTS:]
            self._write_state(state)

        return {"status": "incident_recorded", "incident": incident}

    def _heal_incident(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise WatchdogApprovalRequired("Çöken süreci onarmak ve yeniden başlatmak için approved=true gereklidir.")

        incident_id = str(payload.get("incident_id", "")).strip()
        if not incident_id:
            raise ValueError("incident_id gereklidir.")

        with self._lock:
            state = self._read_state()
            incident = next((inc for inc in state.get("incidents", []) if inc.get("id") == incident_id), None)
            if incident is None:
                raise ValueError(f"Olay kaydı bulunamadı: {incident_id}")

            if incident.get("status") == "healed":
                return {
                    "status": "already_healed",
                    "incident_id": incident_id,
                    "patch_applied": False,
                    "restarted": False,
                }

            process_name = str(incident.get("process_name", ""))
            watched = state.get("watched_processes", {}).get(process_name)
            source_root_str = watched.get("source_root", "") if isinstance(watched, dict) else ""
            if not source_root_str:
                return {
                    "status": "cannot_heal",
                    "reason": "Süreç izleme listesinde kayıtlı bir source_root dizinine sahip değil.",
                    "incident_id": incident_id,
                }

            allowed_root = Path(source_root_str).resolve()
            failing_file = incident.get("failing_file")
            if not failing_file:
                return {
                    "status": "cannot_heal",
                    "reason": "Hata alan dosya yolu bulunamadı.",
                    "incident_id": incident_id,
                }

            file_path = Path(failing_file).resolve()
            if (
                not file_path.is_relative_to(allowed_root)
                or file_path.suffix.lower() != ".py"
                or not file_path.is_file()
            ):
                return {
                    "status": "cannot_heal",
                    "reason": "Hata alan dosya izlenen source_root dizini dışında veya .py dosyası değil.",
                    "incident_id": incident_id,
                }

            code = file_path.read_text(encoding="utf-8")
            lines = code.splitlines()
            target_line_idx = int(incident.get("failing_line") or 1) - 1

            patch_applied = False
            if 0 <= target_line_idx < len(lines):
                problem_line = lines[target_line_idx]
                stripped = problem_line.strip()
                indent = len(problem_line) - len(problem_line.lstrip())
                indent_str = " " * indent

                error_name = str(incident.get("error_name", ""))
                if (
                    stripped
                    and not stripped.startswith(COMPOUND_PREFIXES)
                    and "DeepPanda Watchdog Immune Guard" not in code
                    and any(err in error_name for err in ("NoneType", "AttributeError", "KeyError", "IndexError", "ZeroDivisionError"))
                ):
                    fallback = "return None" if stripped.startswith("return ") else "pass"
                    wrapped_line = (
                        f"{indent_str}try:\n"
                        f"{indent_str}    {stripped}\n"
                        f"{indent_str}except (AttributeError, TypeError, KeyError, IndexError, ZeroDivisionError):\n"
                        f"{indent_str}    {fallback}  # DeepPanda Watchdog Immune Guard"
                    )
                    lines[target_line_idx] = wrapped_line
                    patch_applied = True

            if patch_applied:
                new_code = "\n".join(lines) + ("\n" if code.endswith("\n") else "")
                try:
                    ast.parse(new_code)
                except SyntaxError as exc:
                    return {"status": "patch_failed", "syntax_error": str(exc)}
                temp_target = file_path.with_suffix(".py.tmp")
                temp_target.write_text(new_code, encoding="utf-8")
                temp_target.replace(file_path)
                incident["status"] = "healed"
                incident["healed_at"] = time.time()
                self._write_state(state)

            restarted = False
            if patch_applied and isinstance(watched, dict) and watched.get("command"):
                try:
                    cwd = allowed_root if allowed_root.is_dir() else None
                    self._spawner(watched["command"], cwd)
                    restarted = True
                except (OSError, ValueError, RuntimeError) as exc:
                    logger.warning("Süreç yeniden başlatılamadı: %s", exc)

        return {
            "status": "healed" if patch_applied else "unhealed",
            "incident_id": incident_id,
            "patch_applied": patch_applied,
            "restarted": restarted,
        }

    def _incidents(self, payload: dict[str, Any]) -> dict[str, Any]:
        raw_limit = payload.get("limit", 20)
        if isinstance(raw_limit, bool) or not isinstance(raw_limit, int) or not 1 <= raw_limit <= 200:
            raise ValueError("limit 1-200 arası tam sayı olmalıdır.")
        with self._lock:
            state = self._read_state()
        incidents = state.get("incidents", [])
        return {"incidents": incidents[-raw_limit:], "total": len(incidents)}
