"""DeepPanda Idle-Aware Autonomous Consolidation Daemon (`IdleDreamEvolver`).

Watches `live_telemetry.jsonl` for newly harvested lessons and automatically triggers
low-priority GPU Experience-Replay consolidation ONLY when:
1. New unabsorbed lessons exist (`pending_lessons >= min_new_lessons`),
2. The user's keyboard/mouse has been idle (`Win32 GetLastInputInfo >= min_user_idle_seconds`),
3. The NVIDIA GPU is not busy (`gpu_util_pct <= max_gpu_util_pct` and `free_vram_mb >= 2048`),
4. The minimum cooldown between dream cycles has elapsed.
"""

from __future__ import annotations

import ctypes
import json
import os
import subprocess  # nosec B404
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

BELOW_NORMAL_PRIORITY_CLASS = 0x00004000


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]


def get_user_idle_seconds() -> float:
    """Return seconds since last keyboard/mouse input on Windows (`0.0` if unavailable)."""
    if os.name != "nt":
        return 999.0
    try:
        lii = _LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(_LASTINPUTINFO)
        if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
            tick_now = ctypes.windll.kernel32.GetTickCount() & 0xFFFFFFFF
            elapsed_ms = (tick_now - lii.dwTime) & 0xFFFFFFFF
            return round(elapsed_ms / 1000.0, 2)
    except Exception:  # noqa: BLE001
        return 0.0
    return 0.0


def query_gpu_idle_metrics() -> dict[str, Any]:
    """Query NVIDIA GPU utilization % and free VRAM MB via `nvidia-smi` if present."""
    try:
        proc = subprocess.run(  # nosec B603, B607
            [
                "nvidia-smi",
                "--query-gpu=utilization.gpu,memory.free,memory.total",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
            timeout=4,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            first = proc.stdout.strip().splitlines()[0]
            parts = [p.strip() for p in first.split(",")]
            if len(parts) >= 3:
                util = float(parts[0])
                free_mb = float(parts[1])
                total_mb = float(parts[2])
                return {
                    "gpu_detected": True,
                    "gpu_utilization_pct": util,
                    "free_vram_mb": free_mb,
                    "total_vram_mb": total_mb,
                    "gpu_is_idle": util <= 25.0 and free_mb >= 2048.0,
                }
    except Exception:  # noqa: BLE001
        pass
    return {
        "gpu_detected": False,
        "gpu_utilization_pct": 0.0,
        "free_vram_mb": 0.0,
        "total_vram_mb": 0.0,
        "gpu_is_idle": True,
    }


def _count_nonempty_lines(path: Path) -> int:
    if not path.is_file():
        return 0
    try:
        with path.open("r", encoding="utf-8") as fh:
            return sum(1 for ln in fh if ln.strip())
    except OSError:
        return 0


class IdleDreamEvolver:
    """Background sleep-consolidation scheduler for DeepPanda Sovereign Cortex."""

    def __init__(self, base_dir: Path | None = None) -> None:
        from app.data_paths import resolve_native_brain_dir

        self.base_dir = resolve_native_brain_dir(base_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.telemetry_path = self.base_dir / "live_telemetry.jsonl"
        self.state_path = self.base_dir / "idle_dream_state.json"
        self.dream_log_path = self.base_dir / "dream_consolidation_log.jsonl"

        self._lock = threading.Lock()
        self._daemon_thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._running_consolidation = False
        self._evolve_callback: Callable[[dict[str, Any]], dict[str, Any]] | None = None
        self._state = self._load_state()

    def _load_state(self) -> dict[str, Any]:
        defaults: dict[str, Any] = {
            "enabled": True,
            "min_user_idle_seconds": 120.0,
            "min_new_lessons": 4,
            "cooldown_seconds": 600.0,
            "check_interval_seconds": 45.0,
            "epochs_per_dream": 8,
            "last_absorbed_telemetry_lines": 0,
            "last_dream_epoch_ts": 0.0,
            "last_dream_utc": None,
            "total_dream_cycles": 0,
            "last_dream_loss": None,
        }
        if self.state_path.is_file():
            try:
                loaded = json.loads(self.state_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    defaults.update(loaded)
            except ValueError:
                pass
        return defaults

    def _save_state(self) -> None:
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._state, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.state_path)

    def bind_evolve_callback(
        self, callback: Callable[[dict[str, Any]], dict[str, Any]]
    ) -> None:
        self._evolve_callback = callback

    def status(self) -> dict[str, Any]:
        total_lines = _count_nonempty_lines(self.telemetry_path)
        user_idle = get_user_idle_seconds()
        gpu = query_gpu_idle_metrics()
        with self._lock:
            absorbed = int(self._state.get("last_absorbed_telemetry_lines", 0))
            pending = max(0, total_lines - absorbed)
            min_idle = float(self._state.get("min_user_idle_seconds", 120.0))
            min_lessons = int(self._state.get("min_new_lessons", 4))
            cooldown = float(self._state.get("cooldown_seconds", 600.0))
            since_last = time.time() - float(self._state.get("last_dream_epoch_ts", 0.0))
            cooldown_ready = since_last >= cooldown
            ready_when_idle = (
                bool(self._state.get("enabled", True))
                and pending >= min_lessons
                and cooldown_ready
                and gpu["gpu_is_idle"]
            )
            return {
                "daemon_active": bool(self._daemon_thread and self._daemon_thread.is_alive()),
                "currently_consolidating": self._running_consolidation,
                "enabled": bool(self._state.get("enabled", True)),
                "total_telemetry_lines": total_lines,
                "absorbed_telemetry_lines": absorbed,
                "pending_unabsorbed_lessons": pending,
                "user_idle_seconds": user_idle,
                "min_user_idle_seconds": min_idle,
                "min_new_lessons": min_lessons,
                "cooldown_remaining_seconds": round(max(0.0, cooldown - since_last), 1),
                "gpu_status": gpu,
                "ready_on_next_idle_window": ready_when_idle,
                "total_dream_cycles": int(self._state.get("total_dream_cycles", 0)),
                "last_dream_utc": self._state.get("last_dream_utc"),
                "last_dream_loss": self._state.get("last_dream_loss"),
            }

    def check_and_consolidate_once(self, *, ignore_user_idle: bool = False) -> dict[str, Any]:
        """Evaluate all idle & pending-lesson gates; consolidate on GPU if ready."""
        if self._evolve_callback is None:
            return {"triggered": False, "reason": "no_evolve_callback_bound"}

        with self._lock:
            if self._running_consolidation:
                return {"triggered": False, "reason": "already_consolidating"}
            if not self._state.get("enabled", True) and not ignore_user_idle:
                return {"triggered": False, "reason": "disabled"}

            total_lines = _count_nonempty_lines(self.telemetry_path)
            absorbed = int(self._state.get("last_absorbed_telemetry_lines", 0))
            pending = max(0, total_lines - absorbed)
            min_lessons = int(self._state.get("min_new_lessons", 4))
            if pending < min_lessons and not (ignore_user_idle and pending > 0):
                return {
                    "triggered": False,
                    "reason": "not_enough_new_lessons",
                    "pending_lessons": pending,
                    "required": min_lessons,
                }

            cooldown = float(self._state.get("cooldown_seconds", 600.0))
            since_last = time.time() - float(self._state.get("last_dream_epoch_ts", 0.0))
            if not ignore_user_idle and since_last < cooldown:
                return {
                    "triggered": False,
                    "reason": "cooldown_active",
                    "cooldown_remaining_seconds": round(cooldown - since_last, 1),
                }

            min_idle = float(self._state.get("min_user_idle_seconds", 120.0))
            user_idle = get_user_idle_seconds()
            if not ignore_user_idle and user_idle < min_idle:
                return {
                    "triggered": False,
                    "reason": "user_active",
                    "user_idle_seconds": user_idle,
                    "required_idle_seconds": min_idle,
                }

            gpu = query_gpu_idle_metrics()
            if not gpu["gpu_is_idle"]:
                return {"triggered": False, "reason": "gpu_busy", "gpu_status": gpu}

            self._running_consolidation = True
            epochs = int(self._state.get("epochs_per_dream", 8))

        try:
            res = self._evolve_callback(
                {
                    "profile": "balanced",
                    "epochs": epochs,
                    "repeat_factor": 20,
                    "_low_priority": True,
                }
            )
            train_sum = res.get("training_summary", res)
            final_loss = train_sum.get("final_train_loss")
            now_iso = datetime.now(UTC).isoformat()
            new_total_lines = _count_nonempty_lines(self.telemetry_path)

            with self._lock:
                self._state["last_absorbed_telemetry_lines"] = new_total_lines
                self._state["last_dream_epoch_ts"] = time.time()
                self._state["last_dream_utc"] = now_iso
                self._state["total_dream_cycles"] = int(self._state.get("total_dream_cycles", 0)) + 1
                self._state["last_dream_loss"] = final_loss
                self._save_state()

            dream_entry = {
                "timestamp": now_iso,
                "cycle": self._state["total_dream_cycles"],
                "lessons_consolidated": pending,
                "total_telemetry_lines": new_total_lines,
                "epochs": epochs,
                "final_train_loss": final_loss,
                "final_val_loss": train_sum.get("final_val_loss"),
                "elapsed_seconds": train_sum.get("elapsed_seconds"),
            }
            with self.dream_log_path.open("a", encoding="utf-8") as df:
                df.write(json.dumps(dream_entry, ensure_ascii=False) + "\n")

            return {"triggered": True, "dream_summary": dream_entry}
        finally:
            with self._lock:
                self._running_consolidation = False

    def configure(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            if "enabled" in payload:
                self._state["enabled"] = bool(payload["enabled"])
            if "min_user_idle_seconds" in payload:
                self._state["min_user_idle_seconds"] = max(
                    10.0, min(float(payload["min_user_idle_seconds"]), 3600.0)
                )
            if "min_new_lessons" in payload:
                self._state["min_new_lessons"] = max(1, min(int(payload["min_new_lessons"]), 200))
            if "cooldown_seconds" in payload:
                self._state["cooldown_seconds"] = max(
                    60.0, min(float(payload["cooldown_seconds"]), 86400.0)
                )
            if "epochs_per_dream" in payload:
                self._state["epochs_per_dream"] = max(2, min(int(payload["epochs_per_dream"]), 30))
            self._save_state()

        if payload.get("consolidate_if_pending_now") is True:
            dream_res = self.check_and_consolidate_once(ignore_user_idle=True)
            return {**self.status(), "immediate_consolidation": dream_res}
        return self.status()

    def start_daemon(self, check_interval_seconds: float | None = None) -> dict[str, Any]:
        with self._lock:
            if check_interval_seconds is not None:
                self._state["check_interval_seconds"] = max(
                    15.0, min(float(check_interval_seconds), 600.0)
                )
                self._save_state()
            interval = float(self._state.get("check_interval_seconds", 45.0))

        if self._daemon_thread and self._daemon_thread.is_alive():
            return {"status": "already_running", "check_interval_seconds": interval}

        self._stop_event.clear()

        def _loop() -> None:
            while not self._stop_event.is_set():
                try:
                    self.check_and_consolidate_once(ignore_user_idle=False)
                except Exception:  # noqa: BLE001
                    pass
                self._stop_event.wait(interval)

        self._daemon_thread = threading.Thread(
            target=_loop, name="deeppanda-idle-dream-evolver", daemon=True
        )
        self._daemon_thread.start()
        return {"status": "idle_dream_daemon_started", "check_interval_seconds": interval}

    def stop_daemon(self) -> dict[str, Any]:
        self._stop_event.set()
        if self._daemon_thread and self._daemon_thread.is_alive():
            self._daemon_thread.join(timeout=2.0)
        return {"status": "idle_dream_daemon_stopped"}


_DREAM_SINGLETON: IdleDreamEvolver | None = None


def get_idle_dream_evolver(base_dir: Path | None = None) -> IdleDreamEvolver:
    global _DREAM_SINGLETON
    from app.data_paths import resolve_native_brain_dir

    target = resolve_native_brain_dir(base_dir)
    if _DREAM_SINGLETON is None or _DREAM_SINGLETON.base_dir != target:
        _DREAM_SINGLETON = IdleDreamEvolver(base_dir=target)
    return _DREAM_SINGLETON
