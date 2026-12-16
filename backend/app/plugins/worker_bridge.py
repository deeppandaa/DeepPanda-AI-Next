"""Worker Bridge Plugin — dispatches structured read/write/convert/inspect tasks to DeepPandaWorker.exe."""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import uuid
from functools import partial
from pathlib import Path
from typing import Any

from app.data_paths import REPO_ROOT, resolve_ai_data_dir
from app.plugins.contracts import PluginManifest
from app.plugins.worker_lifecycle import run_thread

logger = logging.getLogger(__name__)
_MUTATING_ACTIONS = frozenset({"write", "convert"})


class WorkerBridgeApprovalRequired(Exception):
    """Raised when a mutating write or convert worker action lacks explicit user approval."""


def _find_worker_binary() -> tuple[list[str], str]:
    """Locate standalone DeepPandaWorker.exe or fallback to python script execution."""
    candidates = [
        REPO_ROOT / "DeepPandaWorker.exe",
        Path.cwd() / "DeepPandaWorker.exe",
        Path(__file__).resolve().parents[3] / "DeepPandaWorker.exe",
    ]
    for exe in candidates:
        if exe.is_file():
            return [str(exe)], "exe"
    script_candidates = [
        REPO_ROOT / "tools" / "deeppanda_worker_exe.py",
        Path(__file__).resolve().parents[3] / "tools" / "deeppanda_worker_exe.py",
    ]
    for script in script_candidates:
        if script.is_file():
            return [sys.executable, str(script)], "python_script"
    raise FileNotFoundError("DeepPandaWorker.exe veya tools/deeppanda_worker_exe.py bulunamadı.")


class WorkerBridgePlugin:
    """Routes structured read/write/convert tasks to DeepPandaWorker.exe and returns verified AI receipts."""

    manifest = PluginManifest(
        plugin_id="worker_bridge",
        display_name="DeepPanda Worker EXE Bridge",
        description=(
            "Özel DeepPandaWorker.exe aracılığıyla dosya okuma, yazma, biçim dönüştürme (JSON/CSV/TSV/MD/HTML/Base64/ZIP) "
            "ve doğrulamalı geri bildirim fişi üretir."
        ),
        actions=("status", "execute", "receipts"),
    )

    def __init__(self, receipt_dir: str | Path | None = None) -> None:
        self._receipt_dir = (
            Path(receipt_dir).expanduser().resolve()
            if receipt_dir is not None
            else (resolve_ai_data_dir() / "worker-receipts").resolve()
        )

    def _run_sync(self, task: dict[str, Any]) -> dict[str, Any]:
        cmd, worker_mode = _find_worker_binary()
        env = dict(os.environ)
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        raw_input = json.dumps(task, ensure_ascii=False).encode("utf-8")
        proc = subprocess.run(
            cmd,
            input=raw_input,
            capture_output=True,
            timeout=60,
            env=env,
            check=False,
        )
        stdout = proc.stdout.decode("utf-8", errors="replace").strip()
        stderr = proc.stderr.decode("utf-8", errors="replace").strip()
        if not stdout:
            raise ValueError(f"DeepPandaWorker çıktı vermedi (kod={proc.returncode}): {stderr[:240]}")
        receipt = json.loads(stdout)
        if not isinstance(receipt, dict):
            raise ValueError("DeepPandaWorker geçerli JSON geri bildirim fişi döndürmedi.")
        receipt["worker_mode"] = worker_mode
        receipt["exit_code"] = proc.returncode
        return receipt

    def _persist_receipt(self, receipt: dict[str, Any]) -> str:
        self._receipt_dir.mkdir(parents=True, exist_ok=True)
        receipt_id = uuid.uuid4().hex[:12]
        out = self._receipt_dir / f"{receipt_id}.json"
        out.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
        return str(out)

    async def invoke(self, action: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        data = dict(payload or {})
        if action == "status":
            cmd, worker_mode = _find_worker_binary()
            res = await run_thread(partial(self._run_sync, {"action": "status"}), logger)
            res["binary_path"] = cmd[0]
            res["worker_mode"] = worker_mode
            res["receipt_dir"] = str(self._receipt_dir)
            return res

        if action == "receipts":
            limit = max(1, min(int(data.get("limit") or 10), 50))
            if not self._receipt_dir.is_dir():
                return {"receipts": [], "count": 0}
            files = sorted(self._receipt_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]
            items: list[dict[str, Any]] = []
            for fp in files:
                try:
                    items.append(json.loads(fp.read_text(encoding="utf-8")))
                except (OSError, ValueError):
                    continue
            return {"receipts": items, "count": len(items)}

        if action != "execute":
            raise ValueError(f"Unsupported worker_bridge action: {action}")

        task_action = str(data.get("action") or "").strip().casefold()
        if not task_action:
            raise ValueError("'action' alanı zorunludur (read, write, convert, inspect, status).")
        if task_action in _MUTATING_ACTIONS and not bool(data.get("approved")):
            raise WorkerBridgeApprovalRequired(
                f"DeepPandaWorker '{task_action}' işlemi dosya yazma/dönüştürme için açık onay gerektirir."
            )
        if task_action in {"read", "inspect"} and not bool(data.get("approved")):
            raw_read = str(data.get("input_path") or data.get("path") or "").strip()
            if raw_read:
                resolved_read = Path(os.path.expandvars(raw_read)).expanduser().resolve()
                trusted_roots = (
                    REPO_ROOT.resolve(),
                    resolve_ai_data_dir().resolve(),
                    (Path.home() / "Desktop").resolve(),
                    Path.cwd().resolve(),
                )
                if not any(
                    resolved_read == root or root in resolved_read.parents for root in trusted_roots
                ):
                    raise WorkerBridgeApprovalRequired(
                        "Çalışma alanı/Masaüstü dışındaki yolları okumak veya incelemek için açık onay gerekir."
                    )

        worker_payload = {k: v for k, v in data.items() if k != "approved"}
        receipt = await run_thread(partial(self._run_sync, worker_payload), logger)
        if task_action in _MUTATING_ACTIONS or not receipt.get("ok"):
            receipt["receipt_file"] = await run_thread(partial(self._persist_receipt, receipt), logger)
        if not receipt.get("ok"):
            raise ValueError(str(receipt.get("error") or receipt.get("summary") or "DeepPandaWorker başarısız oldu."))
        return receipt
