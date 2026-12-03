"""HMAC-signed, preflight-checked, and transactionally reversible Repair Capsules."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import sqlite3
import tempfile
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any, ClassVar

from app.data_paths import resolve_ai_data_dir
from app.plugins.contracts import PluginManifest
from app.plugins.worker_lifecycle import run_thread

logger = logging.getLogger(__name__)


class RepairCapsuleApprovalRequired(Exception):
    pass


class RepairCapsuleSignatureError(Exception):
    pass


class RepairCapsuleNotFoundError(Exception):
    pass


BLOCKED_SEGMENTS: frozenset[str] = frozenset({
    ".git", ".venv", ".tools", "node_modules", "runtimes", "license_admin", "data",
})


def _is_blocked_rel_path(rel_parts: tuple[str, ...]) -> bool:
    if not rel_parts:
        return True
    for part in rel_parts:
        low = part.lower()
        if part in {".", ".."} or low in BLOCKED_SEGMENTS:
            return True
        if low == ".env" or (low.startswith(".env.") and low != ".env.example") or low.endswith(".env"):
            return True
    return False


class RepairCapsulesPlugin:
    """Declarative, HMAC-SHA256 signed, preflight-verified, and reversible repair capsules."""

    manifest = PluginManifest(
        plugin_id="repair_capsules",
        display_name="İmzalı Onarım Kapsülleri",
        description=(
            "HMAC-SHA256 imzalı, ön-kontrollü (preflight), kurcalama korumalı ve tek tıkla "
            "geri alınabilen (rollback) deklaratif dosya/JSON/yapılandırma onarım kapsülleri."
        ),
        actions=(
            "status",
            "list_capsules",
            "create_capsule",
            "verify_capsule",
            "preflight_capsule",
            "apply_capsule",
            "rollback_capsule",
        ),
    )

    supported_ops: ClassVar[frozenset[str]] = frozenset({"file_write", "json_set", "text_replace"})
    max_ops: ClassVar[int] = 20

    def __init__(
        self,
        database_path: str | Path | None = None,
        workspace_root: str | Path | None = None,
        secret_key: str | None = None,
    ) -> None:
        data_root = resolve_ai_data_dir()
        self.database_path = Path(database_path or (data_root / "repair_capsules.db")).expanduser().resolve()
        raw_ws = workspace_root or os.getenv("DIAGNOSTICS_ROOT")
        if raw_ws:
            self.workspace_root = Path(raw_ws).expanduser().resolve()
        else:
            fallback_ws = Path(__file__).resolve().parents[3]
            if fallback_ws == Path(fallback_ws.anchor):
                fallback_ws = Path("/workspace")
            self.workspace_root = fallback_ws
        self._explicit_secret = secret_key
        self._key_file = data_root / "repair_capsules_hmac.key"

    def _signing_secret(self) -> bytes:
        if self._explicit_secret:
            return self._explicit_secret.encode("utf-8")
        env_sec = os.getenv("REPAIR_CAPSULE_SECRET", "").strip()
        if env_sec:
            return env_sec.encode("utf-8")
        self._key_file.parent.mkdir(parents=True, exist_ok=True)
        if self._key_file.is_file():
            return self._key_file.read_text(encoding="utf-8").strip().encode("utf-8")
        generated = secrets.token_hex(32)
        fd, tmp = tempfile.mkstemp(dir=str(self._key_file.parent), prefix=".rc-key-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(generated)
            os.chmod(tmp, 0o600)
            os.replace(tmp, self._key_file)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        return generated.encode("utf-8")

    def _connect(self) -> sqlite3.Connection:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.database_path, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS repair_capsules (
                capsule_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                description TEXT NOT NULL,
                operations_json TEXT NOT NULL,
                signature_sha256 TEXT NOT NULL,
                status TEXT NOT NULL,
                rollback_journal_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        return conn

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _sign_payload(self, capsule_id: str, title: str, operations: list[dict[str, Any]], created_at: str) -> str:
        canonical = json.dumps(
            {
                "capsule_id": capsule_id,
                "title": title,
                "operations": operations,
                "created_at": created_at,
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return hmac.new(self._signing_secret(), canonical, hashlib.sha256).hexdigest()

    def _resolve_target(self, rel_path: str) -> Path:
        if self.workspace_root == Path(self.workspace_root.anchor):
            raise ValueError("Çalışma alanı kökü dosya sistemi kökü olamaz.")
        cleaned = str(rel_path or "").strip().replace("\\", "/").lstrip("/")
        if not cleaned or len(cleaned) > 260 or ":" in cleaned:
            raise ValueError("Geçerli bir göreli dosya yolu gereklidir.")
        parts = tuple(p for p in cleaned.split("/") if p)
        if any(p != p.rstrip(" .") for p in parts) or _is_blocked_rel_path(parts):
            raise ValueError(f"Korunan veya izin verilmeyen hedef yol: {rel_path}")
        cur = self.workspace_root
        for part in parts:
            cur = cur / part
            if cur.is_symlink() or getattr(cur, "is_junction", lambda: False)():
                raise ValueError("Sembolik bağlantı / junction hedeflerine onarım uygulanamaz.")
        candidate = (self.workspace_root / Path(*parts)).resolve()
        if not candidate.is_relative_to(self.workspace_root) or candidate == self.workspace_root:
            raise ValueError("Hedef yol çalışma alanı dışına çıkamaz.")
        if _is_blocked_rel_path(candidate.relative_to(self.workspace_root).parts):
            raise ValueError(f"Korunan veya izin verilmeyen hedef yol: {rel_path}")
        return candidate

    def _normalize_operations(self, raw_ops: Any) -> list[dict[str, Any]]:
        if not isinstance(raw_ops, list) or not 1 <= len(raw_ops) <= self.max_ops:
            raise ValueError(f"operations 1 ile {self.max_ops} adım içeren bir liste olmalıdır.")
        normalized: list[dict[str, Any]] = []
        for idx, op in enumerate(raw_ops):
            if not isinstance(op, dict):
                raise TypeError(f"operations[{idx}] bir nesne olmalıdır.")
            op_type = str(op.get("op") or "").strip()
            if op_type not in self.supported_ops:
                raise ValueError(f"Desteklenmeyen kapsül adımı: {op_type}. Seçenekler: {', '.join(sorted(self.supported_ops))}")
            path_str = str(op.get("path") or "").strip()
            self._resolve_target(path_str)

            if op_type == "file_write":
                content = op.get("content")
                if not isinstance(content, str) or len(content) > 250_000:
                    raise ValueError("file_write content en fazla 250 KB metin olmalıdır.")
                entry: dict[str, Any] = {"op": "file_write", "path": path_str, "content": content}
                if op.get("expected_before_sha256"):
                    entry["expected_before_sha256"] = str(op["expected_before_sha256"]).strip().lower()
                normalized.append(entry)
            elif op_type == "json_set":
                key_path = str(op.get("key_path") or op.get("pointer") or "").strip()
                if not re.fullmatch(r"[A-Za-z0-9_.-]{1,120}", key_path):
                    raise ValueError("json_set için geçerli bir key_path (örn: settings.timeout) zorunludur.")
                encoded_val = json.dumps(op.get("value"))
                if len(encoded_val) > 250_000:
                    raise ValueError("json_set value en fazla 250 KB olabilir.")
                normalized.append({"op": "json_set", "path": path_str, "key_path": key_path, "value": op.get("value")})
            elif op_type == "text_replace":
                find_s = op.get("find")
                rep_s = op.get("replace", "")
                if not isinstance(find_s, str) or not find_s or not isinstance(rep_s, str):
                    raise ValueError("text_replace için boş olmayan 'find' ve metin 'replace' zorunludur.")
                if len(find_s) > 100_000 or len(rep_s) > 250_000:
                    raise ValueError("text_replace alanları boyut sınırını aşıyor.")
                normalized.append({"op": "text_replace", "path": path_str, "find": find_s, "replace": rep_s})
        return normalized

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        handlers = {
            "status": self._status,
            "list_capsules": partial(self._list_capsules, payload),
            "create_capsule": partial(self._create_capsule, payload),
            "verify_capsule": partial(self._verify_capsule, payload),
            "preflight_capsule": partial(self._preflight_capsule, payload),
            "apply_capsule": partial(self._apply_capsule, payload),
            "rollback_capsule": partial(self._rollback_capsule, payload),
        }
        handler = handlers.get(action)
        if handler is None:
            raise ValueError(f"Unsupported repair_capsules action: {action}")
        return await run_thread(handler, logger)

    def _status(self) -> dict[str, Any]:
        with self._connection() as conn:
            total = conn.execute("SELECT COUNT(*) FROM repair_capsules").fetchone()[0]
            applied = conn.execute("SELECT COUNT(*) FROM repair_capsules WHERE status='applied'").fetchone()[0]
            rolled_back = conn.execute("SELECT COUNT(*) FROM repair_capsules WHERE status='rolled_back'").fetchone()[0]
        return {
            "status": "ready",
            "hmac_algorithm": "HMAC-SHA256",
            "workspace_root": str(self.workspace_root),
            "total_capsules": total,
            "active_applied_capsules": applied,
            "rolled_back_capsules": rolled_back,
            "supported_operations": sorted(self.supported_ops),
        }

    def _load_row(self, capsule_id: str) -> dict[str, Any]:
        cid = str(capsule_id or "").strip()
        if not cid:
            raise ValueError("capsule_id zorunludur.")
        with self._connection() as conn:
            row = conn.execute("SELECT * FROM repair_capsules WHERE capsule_id=?", (cid,)).fetchone()
        if row is None:
            raise RepairCapsuleNotFoundError(f"Onarım kapsülü bulunamadı: {cid}")
        return dict(row)

    def _verify_row(self, row: dict[str, Any]) -> list[dict[str, Any]]:
        ops: list[dict[str, Any]] = json.loads(row["operations_json"])
        expected = self._sign_payload(row["capsule_id"], row["title"], ops, row["created_at"])
        if not hmac.compare_digest(expected, str(row["signature_sha256"])):
            raise RepairCapsuleSignatureError("Kapsül HMAC-SHA256 imzası geçersiz veya içerik kurcalanmış!")
        return ops

    def _create_capsule(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise RepairCapsuleApprovalRequired("Onarım kapsülü oluşturmak için approved=true gereklidir.")
        title = str(payload.get("title") or "").strip()
        if not 3 <= len(title) <= 160:
            raise ValueError("title 3 ile 160 karakter arasında olmalıdır.")
        description = str(payload.get("description") or "").strip()[:1_000]
        ops = self._normalize_operations(payload.get("operations"))
        capsule_id = f"cap-{uuid.uuid4().hex[:12]}"
        now = datetime.now(UTC).isoformat(timespec="seconds")
        sig = self._sign_payload(capsule_id, title, ops, now)

        with self._connection() as conn:
            conn.execute(
                "INSERT INTO repair_capsules VALUES(?,?,?,?,?,'ready','[]',?,?)",
                (capsule_id, title, description, json.dumps(ops, ensure_ascii=False), sig, now, now),
            )
        return {
            "status": "created",
            "capsule_id": capsule_id,
            "title": title,
            "operation_count": len(ops),
            "signature_sha256": sig,
            "created_at": now,
        }

    def _list_capsules(self, payload: dict[str, Any]) -> dict[str, Any]:
        limit_raw = payload.get("limit", 30)
        limit = max(1, min(int(limit_raw) if isinstance(limit_raw, int) and not isinstance(limit_raw, bool) else 30, 100))
        with self._connection() as conn:
            rows = conn.execute("SELECT * FROM repair_capsules ORDER BY updated_at DESC LIMIT ?", (limit,)).fetchall()
        return {
            "capsules": [
                {
                    "capsule_id": r["capsule_id"],
                    "title": r["title"],
                    "description": r["description"],
                    "status": r["status"],
                    "operation_count": len(json.loads(r["operations_json"])),
                    "signature_sha256": r["signature_sha256"],
                    "created_at": r["created_at"],
                    "updated_at": r["updated_at"],
                }
                for r in rows
            ]
        }

    def _verify_capsule(self, payload: dict[str, Any]) -> dict[str, Any]:
        row = self._load_row(str(payload.get("capsule_id") or ""))
        ops = self._verify_row(row)
        return {
            "verified": True,
            "capsule_id": row["capsule_id"],
            "status": row["status"],
            "operation_count": len(ops),
            "signature_sha256": row["signature_sha256"],
        }

    def _preflight_capsule(self, payload: dict[str, Any]) -> dict[str, Any]:
        row = self._load_row(str(payload.get("capsule_id") or ""))
        ops = self._verify_row(row)
        checks: list[dict[str, Any]] = []
        all_ready = True

        for idx, op in enumerate(ops):
            target = self._resolve_target(op["path"])
            exists = target.is_file()
            op_type = op["op"]
            ok = True
            detail = "Hazır"

            if op_type == "file_write" and op.get("expected_before_sha256"):
                if not exists:
                    ok, detail = False, "Beklenen mevcut dosya bulunamadı."
                else:
                    actual_sha = hashlib.sha256(target.read_bytes()).hexdigest()
                    if actual_sha != op["expected_before_sha256"]:
                        ok, detail = False, "Dosya özeti (TOCTOU SHA-256) eşleşmiyor."
            elif op_type == "json_set" and exists:
                try:
                    loaded = json.loads(target.read_text(encoding="utf-8"))
                    if not isinstance(loaded, dict):
                        ok, detail = False, "Hedef JSON kök nesnesi bir sözlük (dict) değil."
                except (OSError, ValueError) as exc:
                    ok, detail = False, f"Geçersiz JSON dosyası: {exc}"
            elif op_type == "text_replace":
                if not exists:
                    ok, detail = False, "Metin değiştirilecek hedef dosya mevcut değil."
                elif op["find"] not in target.read_text(encoding="utf-8", errors="strict"):
                    ok, detail = False, "Aranan 'find' dizgesi hedef dosyada bulunamadı."

            if not ok:
                all_ready = False
            checks.append({"step": idx, "op": op_type, "path": op["path"], "exists": exists, "ready": ok, "detail": detail})

        return {
            "capsule_id": row["capsule_id"],
            "signature_verified": True,
            "ready_to_apply": all_ready and row["status"] in {"ready", "rolled_back"},
            "capsule_status": row["status"],
            "checks": checks,
        }

    @staticmethod
    def _atomic_write_bytes(target: Path, data: bytes) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(target.parent), prefix=".rc-apply-")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
            os.replace(tmp, target)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    @classmethod
    def _restore_journal_entries(cls, entries: list[dict[str, Any]], workspace_root: Path) -> int:
        restored = 0
        for snap in reversed(entries):
            rel = snap["path"]
            target = (workspace_root / Path(*rel.replace("\\", "/").split("/"))).resolve()
            if not target.is_relative_to(workspace_root):
                continue
            if snap["existed"]:
                raw = base64.b64decode(snap["before_b64"])
                cls._atomic_write_bytes(target, raw)
            else:
                target.unlink(missing_ok=True)
            restored += 1
        return restored

    def _apply_capsule(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise RepairCapsuleApprovalRequired("Onarım kapsülünü uygulamak için approved=true gereklidir.")
        row = self._load_row(str(payload.get("capsule_id") or ""))
        ops = self._verify_row(row)
        if row["status"] == "applied":
            return {"status": "already_applied", "capsule_id": row["capsule_id"]}

        preflight = self._preflight_capsule({"capsule_id": row["capsule_id"]})
        if not preflight["ready_to_apply"]:
            failed_reasons = [c["detail"] for c in preflight["checks"] if not c["ready"]]
            raise ValueError(f"Preflight başarısız: {'; '.join(failed_reasons)}")

        journal: list[dict[str, Any]] = []
        now = datetime.now(UTC).isoformat(timespec="seconds")
        try:
            for op in ops:
                target = self._resolve_target(op["path"])
                existed = target.is_file()
                if existed and target.stat().st_size > 1_000_000:
                    raise ValueError(f"Hedef dosya 1 MB kapsül sınırını aşıyor: {op['path']}")
                before_bytes = target.read_bytes() if existed else b""
                journal.append({
                    "path": op["path"],
                    "existed": existed,
                    "before_sha256": hashlib.sha256(before_bytes).hexdigest() if existed else "",
                    "before_b64": base64.b64encode(before_bytes).decode("ascii") if existed else "",
                })

                if op["op"] == "file_write":
                    new_bytes = op["content"].encode("utf-8")
                elif op["op"] == "json_set":
                    doc = json.loads(before_bytes.decode("utf-8")) if existed and before_bytes.strip() else {}
                    keys = op["key_path"].split(".")
                    cursor = doc
                    for k in keys[:-1]:
                        if not isinstance(cursor.get(k), dict):
                            cursor[k] = {}
                        cursor = cursor[k]
                    cursor[keys[-1]] = op["value"]
                    new_bytes = (json.dumps(doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
                else:  # text_replace
                    old_text = before_bytes.decode("utf-8")
                    if op["find"] not in old_text:
                        raise ValueError(f"Metin eşleşmesi bulunamadı: {op['path']}")
                    new_bytes = old_text.replace(op["find"], op["replace"], 1).encode("utf-8")

                self._atomic_write_bytes(target, new_bytes)

            with self._connection() as conn:
                conn.execute(
                    "UPDATE repair_capsules SET status='applied', rollback_journal_json=?, updated_at=? WHERE capsule_id=?",
                    (json.dumps(journal, ensure_ascii=False), now, row["capsule_id"]),
                )
        except Exception:
            self._restore_journal_entries(journal, self.workspace_root)
            raise
        return {
            "status": "applied",
            "capsule_id": row["capsule_id"],
            "steps_applied": len(journal),
            "reversible": True,
            "updated_at": now,
        }

    def _rollback_capsule(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise RepairCapsuleApprovalRequired("Onarım kapsülünü geri almak için approved=true gereklidir.")
        row = self._load_row(str(payload.get("capsule_id") or ""))
        self._verify_row(row)
        if row["status"] != "applied":
            raise ValueError("Yalnızca 'applied' durumundaki kapsüller geri alınabilir.")
        journal: list[dict[str, Any]] = json.loads(row["rollback_journal_json"])
        restored = self._restore_journal_entries(journal, self.workspace_root)
        now = datetime.now(UTC).isoformat(timespec="seconds")
        with self._connection() as conn:
            conn.execute(
                "UPDATE repair_capsules SET status='rolled_back', updated_at=? WHERE capsule_id=?",
                (now, row["capsule_id"]),
            )
        return {
            "status": "rolled_back",
            "capsule_id": row["capsule_id"],
            "files_restored": restored,
            "updated_at": now,
        }
