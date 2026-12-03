from __future__ import annotations

import json
import logging
import os
import re
import socket
import sqlite3
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import urlparse

from app.data_paths import resolve_ai_data_dir
from app.plugins.contracts import PluginManifest
from app.plugins.gateway import PluginGateway
from app.plugins.worker_lifecycle import run_thread
from app.tenant_context import current_tenant_user_id

logger = logging.getLogger(__name__)


class JobApprovalRequired(Exception):
    pass


class JobNotFoundError(Exception):
    pass


def _encode_resp_cmd(parts: list[str]) -> bytes:
    out = [f"*{len(parts)}\r\n".encode()]
    for part in parts:
        raw = part.encode("utf-8")
        out.append(f"${len(raw)}\r\n".encode())
        out.append(raw + b"\r\n")
    return b"".join(out)


def _read_resp_sync(sock_file: Any) -> int | str | None:
    line = sock_file.readline()
    if not line:
        raise ConnectionError("Empty RESP response from Redis.")
    prefix = line[:1]
    body = line[1:].rstrip(b"\r\n").decode("utf-8", errors="replace")
    if prefix == b":":
        return int(body)
    if prefix == b"+":
        return body
    if prefix == b"-":
        raise RuntimeError(f"Redis error: {body}")
    if prefix == b"$":
        length = int(body)
        if length < 0:
            return None
        data = sock_file.read(length + 2)
        return data[:-2].decode("utf-8", errors="replace")
    return body


class JobsPlugin:
    manifest = PluginManifest(
        plugin_id="jobs",
        display_name="Background Jobs",
        description="Redis + SQLite çift katmanlı iş kuyruğu, işçi kalp atışı (lease), cooperative cancel ve kurtarma.",
        actions=(
            "create", "list", "get", "claim", "dequeue_next", "heartbeat", "progress",
            "complete", "fail", "cancel", "retry", "queue_status",
            "recovery_candidates", "recover_stale", "auto_recover_expired_leases", "record_memory",
        ),
    )

    terminal_statuses: ClassVar[frozenset[str]] = frozenset({"cancelled", "succeeded", "failed"})
    max_input_bytes: ClassVar[int] = 50_000
    max_result_bytes: ClassVar[int] = 50_000
    max_events: ClassVar[int] = 500

    def __init__(
        self,
        database_path: str | Path | None = None,
        gateway: PluginGateway | None = None,
        *,
        redis_url: str | None = None,
        lease_ttl_seconds: int = 300,
    ) -> None:
        self.gateway = gateway
        if database_path is None:
            data_root = resolve_ai_data_dir()
            database_path = data_root / "jobs.db"
        self.database_path = Path(database_path).expanduser().resolve()
        raw_redis = os.getenv("REDIS_URL", "") if redis_url is None else redis_url
        self.redis_url = raw_redis.strip()
        self.lease_ttl_seconds = max(5, int(lease_ttl_seconds))
        self._redis_backoff_until: float = 0.0

    def _parsed_redis(self) -> tuple[str, int, str, int] | None:
        if not self.redis_url:
            return None
        parsed = urlparse(self.redis_url)
        if parsed.scheme != "redis" or not parsed.hostname:
            return None
        db_str = (parsed.path or "/0").lstrip("/") or "0"
        return (
            parsed.hostname,
            parsed.port or 6379,
            parsed.password or "",
            int(db_str) if db_str.isdigit() else 0,
        )

    def _redis_pipeline(self, commands: list[list[str]], *, ignore_backoff: bool = False) -> list[int | str | None] | None:
        if not ignore_backoff and time.monotonic() < self._redis_backoff_until:
            return None
        cfg = self._parsed_redis()
        if cfg is None:
            return None
        host, port, password, db_idx = cfg
        try:
            with socket.create_connection((host, port), timeout=0.8) as sock:
                sock.settimeout(0.8)
                with sock.makefile("rwb") as sf:
                    if password:
                        sf.write(_encode_resp_cmd(["AUTH", password]))
                        sf.flush()
                        _read_resp_sync(sf)
                    if db_idx > 0:
                        sf.write(_encode_resp_cmd(["SELECT", str(db_idx)]))
                        sf.flush()
                        _read_resp_sync(sf)
                    for cmd in commands:
                        sf.write(_encode_resp_cmd(cmd))
                    sf.flush()
                    return [_read_resp_sync(sf) for _ in commands]
        except (OSError, RuntimeError, ValueError) as exc:
            self._redis_backoff_until = time.monotonic() + 10.0
            logger.debug("Jobs Redis broker unavailable (falling back to SQLite): %s", exc)
            return None

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        actions = {
            "create": self._create,
            "list": self._list,
            "get": self._get,
            "claim": self._claim,
            "dequeue_next": self._dequeue_next,
            "heartbeat": self._heartbeat,
            "progress": self._progress,
            "complete": self._complete,
            "fail": self._fail,
            "cancel": self._cancel,
            "retry": self._retry,
            "queue_status": self._queue_status,
            "recovery_candidates": self._recovery_candidates,
            "recover_stale": self._recover_stale,
            "auto_recover_expired_leases": self._auto_recover_expired_leases,
            "record_memory": self._record_memory,
        }
        handler = actions.get(action)
        if handler is None:
            raise ValueError(f"Unsupported jobs action: {action}")
        result = await run_thread(partial(handler, payload), logger)
        if action == "retry" and self.gateway is not None:
            consumer = {
                "media_video": "media",
                "product_media_batch": "media",
                "shopify_cj_sync": "shopify_cj",
                "evaluation": "evaluation",
                "research": "research",
                "github_research": "research",
            }.get(result["kind"])
            if consumer is not None:
                await self.gateway.invoke(consumer, "resume_job", {"approved": True, "job_id": result["job_id"]})
                result["status"] = "running"
        return result

    def _connect(self) -> sqlite3.Connection:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.database_path, timeout=5)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                job_id TEXT PRIMARY KEY,
                parent_job_id TEXT REFERENCES jobs(job_id),
                kind TEXT NOT NULL,
                input_json TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN (
                    'queued','running','cancel_requested','cancelled','succeeded','failed'
                )),
                progress INTEGER NOT NULL DEFAULT 0 CHECK(progress BETWEEN 0 AND 100),
                worker_id TEXT NOT NULL DEFAULT '',
                result_json TEXT NOT NULL DEFAULT 'null',
                error TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                owner_user_id TEXT NOT NULL DEFAULT ''
            )
            """
        )
        job_cols = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(jobs)").fetchall()
        }
        if "owner_user_id" not in job_cols:
            connection.execute(
                "ALTER TABLE jobs ADD COLUMN owner_user_id TEXT NOT NULL DEFAULT ''"
            )
        connection.execute("CREATE INDEX IF NOT EXISTS idx_jobs_owner ON jobs(owner_user_id, updated_at DESC)")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS job_events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id TEXT NOT NULL REFERENCES jobs(job_id) ON DELETE CASCADE,
                event TEXT NOT NULL,
                detail_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute("CREATE INDEX IF NOT EXISTS idx_jobs_updated ON jobs(updated_at)")
        connection.execute("CREATE INDEX IF NOT EXISTS idx_job_events_job ON job_events(job_id,event_id)")
        return connection

    @contextmanager
    def _connection(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            if write:
                connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _create(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise JobApprovalRequired("Creating a background job requires approved=true.")
        kind = payload.get("kind")
        if not isinstance(kind, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{1,39}", kind):
            raise ValueError("kind must be a lowercase job type identifier (2-40 characters).")
        job_input = payload.get("input", {})
        if not isinstance(job_input, dict):
            raise TypeError("input must be a JSON object.")
        input_json = self._json(job_input, self.max_input_bytes, "input")
        job_id = uuid.uuid4().hex
        owner = current_tenant_user_id()
        with self._connection(write=True) as connection:
            now = self._now()
            connection.execute(
                "INSERT INTO jobs(job_id,kind,input_json,status,created_at,updated_at,owner_user_id) VALUES (?,?,?,'queued',?,?,?)",
                (job_id, kind, input_json, now, now, owner),
            )
            self._event(connection, job_id, "created", {"kind": kind}, now)
        self._redis_pipeline([
            ["LPUSH", f"dp:jobs:queue:{kind}", job_id],
            ["LPUSH", "dp:jobs:queue:all", job_id],
        ])
        return {"job_id": job_id, "kind": kind, "input": job_input, "status": "queued", "progress": 0, "created_at": now}

    def _list(self, payload: dict[str, Any]) -> dict[str, Any]:
        limit = self._limit(payload.get("limit"), default=50, maximum=100)
        status = payload.get("status")
        owner = current_tenant_user_id()
        query = "SELECT job_id,parent_job_id,kind,status,progress,worker_id,error,created_at,updated_at FROM jobs WHERE 1=1"
        values: list[Any] = []
        if owner:
            query += " AND owner_user_id=?"
            values.append(owner)
        if status is not None:
            if status not in {"queued", "running", "cancel_requested", *self.terminal_statuses}:
                raise ValueError("status is not a known job state.")
            query += " AND status=?"
            values.append(status)
        query += " ORDER BY updated_at DESC LIMIT ?"
        values.append(limit)
        with self._connection() as connection:
            rows = connection.execute(query, values).fetchall()
        return {"jobs": [dict(row) for row in rows]}

    def _get(self, payload: dict[str, Any]) -> dict[str, Any]:
        job_id = self._job_id(payload.get("job_id"))
        owner = current_tenant_user_id()
        with self._connection() as connection:
            if owner:
                row = connection.execute(
                    "SELECT * FROM jobs WHERE job_id=? AND owner_user_id=?",
                    (job_id, owner),
                ).fetchone()
            else:
                row = connection.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
            if row is None:
                raise JobNotFoundError("Job was not found.")
            events = connection.execute(
                "SELECT event_id,event,detail_json,created_at FROM job_events WHERE job_id=? ORDER BY event_id",
                (job_id,),
            ).fetchall()
        job = dict(row)
        job["input"] = json.loads(job.pop("input_json"))
        job["result"] = json.loads(job.pop("result_json"))
        job["events"] = [
            {"event_id": event["event_id"], "event": event["event"], "detail": json.loads(event["detail_json"]), "created_at": event["created_at"]}
            for event in events
        ]
        return {"job": job}

    def _claim(self, payload: dict[str, Any]) -> dict[str, Any]:
        job_id = self._job_id(payload.get("job_id"))
        worker_id = self._text(payload.get("worker_id"), "worker_id", 100)
        owner = current_tenant_user_id()
        with self._connection(write=True) as connection:
            now = self._now()
            job = self._job(connection, job_id, owner_user_id=owner)
            if job["status"] != "queued":
                raise ValueError("Only queued jobs can be claimed.")
            connection.execute(
                "UPDATE jobs SET status='running',worker_id=?,updated_at=? WHERE job_id=?",
                (worker_id, now, job_id),
            )
            self._event(connection, job_id, "claimed", {"worker_id": worker_id}, now)
        self._redis_pipeline([
            ["SET", f"dp:jobs:lease:{job_id}", worker_id, "PX", str(self.lease_ttl_seconds * 1000)],
        ])
        return {"job_id": job_id, "status": "running", "worker_id": worker_id, "updated_at": now}

    def _dequeue_next(self, payload: dict[str, Any]) -> dict[str, Any]:
        worker_id = self._text(payload.get("worker_id"), "worker_id", 100)
        kind_filter = str(payload.get("kind") or "").strip()
        if kind_filter and not re.fullmatch(r"[a-z][a-z0-9_-]{1,39}", kind_filter):
            raise ValueError("kind must be a valid lowercase job type identifier.")
        q_key = f"dp:jobs:queue:{kind_filter}" if kind_filter else "dp:jobs:queue:all"

        candidate_ids: list[str] = []
        for _ in range(5):
            popped = self._redis_pipeline([["RPOP", q_key]])
            if not popped or not isinstance(popped[0], str) or not re.fullmatch(r"[a-f0-9]{32}", popped[0]):
                break
            candidate_ids.append(popped[0])
            break

        claimed_row: dict[str, Any] | None = None
        broker_source = "sqlite_fallback"
        with self._connection(write=True) as connection:
            now = self._now()
            row: sqlite3.Row | None = None
            for cid in candidate_ids:
                sql = "SELECT * FROM jobs WHERE job_id=? AND status='queued'"
                params: list[Any] = [cid]
                if kind_filter:
                    sql += " AND kind=?"
                    params.append(kind_filter)
                row = connection.execute(sql, params).fetchone()
                if row is not None:
                    broker_source = "redis_queue"
                    break
            if row is None:
                sql = "SELECT * FROM jobs WHERE status='queued'"
                params = []
                if kind_filter:
                    sql += " AND kind=?"
                    params.append(kind_filter)
                sql += " ORDER BY created_at ASC, rowid ASC LIMIT 1"
                row = connection.execute(sql, params).fetchone()
            if row is not None:
                jid = row["job_id"]
                connection.execute(
                    "UPDATE jobs SET status='running',worker_id=?,updated_at=? WHERE job_id=?",
                    (worker_id, now, jid),
                )
                self._event(connection, jid, "claimed", {"worker_id": worker_id, "source": broker_source}, now)
                claimed_row = {
                    "job_id": jid,
                    "kind": row["kind"],
                    "input": json.loads(row["input_json"]),
                    "status": "running",
                    "worker_id": worker_id,
                    "broker_source": broker_source,
                    "updated_at": now,
                }
        if claimed_row is None:
            return {"claimed": False, "job": None}
        self._redis_pipeline([
            ["SET", f"dp:jobs:lease:{claimed_row['job_id']}", worker_id, "PX", str(self.lease_ttl_seconds * 1000)],
        ])
        return {"claimed": True, "job": claimed_row}

    def _heartbeat(self, payload: dict[str, Any]) -> dict[str, Any]:
        job_id = self._job_id(payload.get("job_id"))
        worker_id = self._text(payload.get("worker_id"), "worker_id", 100)
        with self._connection(write=True) as connection:
            job = self._job(connection, job_id)
            if job["worker_id"] != worker_id:
                raise ValueError("Job is owned by a different worker.")
            if job["status"] not in self.terminal_statuses:
                self._owned_job(connection, job_id, worker_id)
                connection.execute(
                    "UPDATE jobs SET updated_at=? WHERE job_id=? AND worker_id=? "
                    "AND status IN ('running','cancel_requested')",
                    (self._now(), job_id, worker_id),
                )
            job = self._job(connection, job_id)
        lease_renewed = False
        if job["status"] in {"running", "cancel_requested"}:
            res = self._redis_pipeline([
                ["SET", f"dp:jobs:lease:{job_id}", worker_id, "PX", str(self.lease_ttl_seconds * 1000)],
            ])
            lease_renewed = bool(res and res[0] == "OK")
        return {
            "job_id": job_id,
            "status": job["status"],
            "updated_at": job["updated_at"],
            "redis_lease_renewed": lease_renewed,
        }

    def _progress(self, payload: dict[str, Any]) -> dict[str, Any]:
        job_id = self._job_id(payload.get("job_id"))
        worker_id = self._text(payload.get("worker_id"), "worker_id", 100)
        progress = payload.get("progress")
        if isinstance(progress, bool) or not isinstance(progress, int) or not 0 <= progress <= 99:
            raise ValueError("progress must be an integer from 0 to 99; use complete for 100.")
        message = payload.get("message", "")
        if not isinstance(message, str) or len(message) > 500:
            raise ValueError("message must be a string up to 500 characters.")
        with self._connection(write=True) as connection:
            now = self._now()
            job = self._owned_job(connection, job_id, worker_id)
            if job["status"] == "cancel_requested":
                connection.execute(
                    "UPDATE jobs SET status='cancelled',updated_at=? WHERE job_id=?",
                    (now, job_id),
                )
                self._event(connection, job_id, "cancelled", {"worker_id": worker_id, "observed_by_worker": True}, now)
                self._redis_pipeline([["DEL", f"dp:jobs:lease:{job_id}"]])
                return {"job_id": job_id, "status": "cancelled", "progress": job["progress"], "updated_at": now}
            if progress < job["progress"]:
                raise ValueError("progress cannot move backwards.")
            connection.execute("UPDATE jobs SET progress=?,updated_at=? WHERE job_id=?", (progress, now, job_id))
            self._event(connection, job_id, "progress", {"progress": progress, "message": message}, now)
        self._redis_pipeline([
            ["SET", f"dp:jobs:lease:{job_id}", worker_id, "PX", str(self.lease_ttl_seconds * 1000)],
        ])
        return {"job_id": job_id, "status": "running", "progress": progress, "updated_at": now}

    def _complete(self, payload: dict[str, Any]) -> dict[str, Any]:
        job_id = self._job_id(payload.get("job_id"))
        worker_id = self._text(payload.get("worker_id"), "worker_id", 100)
        result = payload.get("result")
        result_json = self._json(result, self.max_result_bytes, "result")
        with self._connection(write=True) as connection:
            now = self._now()
            job = self._owned_job(connection, job_id, worker_id)
            if job["status"] == "cancel_requested":
                connection.execute("UPDATE jobs SET status='cancelled',updated_at=? WHERE job_id=?", (now, job_id))
                self._event(connection, job_id, "cancelled", {"worker_id": worker_id, "observed_by_worker": True}, now)
                self._redis_pipeline([["DEL", f"dp:jobs:lease:{job_id}"]])
                return {"job_id": job_id, "status": "cancelled", "updated_at": now}
            connection.execute(
                "UPDATE jobs SET status='succeeded',progress=100,result_json=?,updated_at=? WHERE job_id=?",
                (result_json, now, job_id),
            )
            self._event(connection, job_id, "completed", {"result": json.loads(result_json)}, now)
        self._redis_pipeline([["DEL", f"dp:jobs:lease:{job_id}"]])
        return {"job_id": job_id, "status": "succeeded", "progress": 100, "updated_at": now}

    def _fail(self, payload: dict[str, Any]) -> dict[str, Any]:
        job_id = self._job_id(payload.get("job_id"))
        worker_id = self._text(payload.get("worker_id"), "worker_id", 100)
        error = payload.get("error")
        if not isinstance(error, str) or not error.strip() or len(error) > 2_000:
            raise ValueError("error must be a non-empty string up to 2000 characters.")
        with self._connection(write=True) as connection:
            now = self._now()
            job = self._owned_job(connection, job_id, worker_id)
            if job["status"] == "cancel_requested":
                connection.execute("UPDATE jobs SET status='cancelled',updated_at=? WHERE job_id=?", (now, job_id))
                self._event(connection, job_id, "cancelled", {"worker_id": worker_id, "observed_by_worker": True}, now)
                self._redis_pipeline([["DEL", f"dp:jobs:lease:{job_id}"]])
                return {"job_id": job_id, "status": "cancelled", "updated_at": now}
            connection.execute("UPDATE jobs SET status='failed',error=?,updated_at=? WHERE job_id=?", (error, now, job_id))
            self._event(connection, job_id, "failed", {"error": error}, now)
        self._redis_pipeline([["DEL", f"dp:jobs:lease:{job_id}"]])
        return {"job_id": job_id, "status": "failed", "error": error, "updated_at": now}

    def _cancel(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise JobApprovalRequired("Cancelling a background job requires approved=true.")
        job_id = self._job_id(payload.get("job_id"))
        owner = current_tenant_user_id()
        with self._connection(write=True) as connection:
            now = self._now()
            job = self._job(connection, job_id, owner_user_id=owner)
            if job["status"] == "queued":
                status = "cancelled"
            elif job["status"] == "running":
                status = "cancel_requested"
            elif job["status"] == "cancel_requested":
                return {"job_id": job_id, "status": "cancel_requested", "updated_at": job["updated_at"]}
            else:
                raise ValueError("Terminal jobs cannot be cancelled.")
            connection.execute("UPDATE jobs SET status=?,updated_at=? WHERE job_id=?", (status, now, job_id))
            self._event(connection, job_id, status, {"approved": True}, now)
        if status == "cancelled":
            self._redis_pipeline([["DEL", f"dp:jobs:lease:{job_id}"]])
        return {"job_id": job_id, "status": status, "updated_at": now}

    def _retry(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise JobApprovalRequired("Retrying a background job requires approved=true.")
        parent_id = self._job_id(payload.get("job_id"))
        owner = current_tenant_user_id()
        job_id = uuid.uuid4().hex
        with self._connection(write=True) as connection:
            now = self._now()
            parent = self._job(connection, parent_id, owner_user_id=owner)
            if parent["status"] not in {"failed", "cancelled"}:
                raise ValueError("Only failed or cancelled jobs can be retried.")
            connection.execute(
                "INSERT INTO jobs(job_id,parent_job_id,kind,input_json,status,created_at,updated_at,owner_user_id) "
                "VALUES (?,?,?,?, 'queued',?,?,?)",
                (job_id, parent_id, parent["kind"], parent["input_json"], now, now, parent["owner_user_id"]),
            )
            self._event(connection, job_id, "retry_created", {"parent_job_id": parent_id}, now)
            self._event(connection, parent_id, "retried_as", {"job_id": job_id}, now)
        self._redis_pipeline([
            ["LPUSH", f"dp:jobs:queue:{parent['kind']}", job_id],
            ["LPUSH", "dp:jobs:queue:all", job_id],
        ])
        return {"job_id": job_id, "parent_job_id": parent_id, "kind": parent["kind"], "status": "queued", "progress": 0, "created_at": now}

    def _queue_status(self, _payload: dict[str, Any]) -> dict[str, Any]:
        with self._connection() as connection:
            counts = {
                row["status"]: int(row["c"])
                for row in connection.execute("SELECT status, COUNT(*) AS c FROM jobs GROUP BY status").fetchall()
            }
            running_rows = connection.execute(
                "SELECT job_id, kind, worker_id, progress, updated_at FROM jobs "
                "WHERE status IN ('running','cancel_requested') ORDER BY updated_at DESC LIMIT 30"
            ).fetchall()

        ping = self._redis_pipeline([["PING"], ["LLEN", "dp:jobs:queue:all"]], ignore_backoff=True)
        redis_online = bool(ping and ping[0] == "PONG")
        redis_queue_depth = int(ping[1]) if redis_online and isinstance(ping[1], int) else 0

        active_leases: list[dict[str, Any]] = []
        if running_rows:
            pttl_cmds = [["PTTL", f"dp:jobs:lease:{r['job_id']}"] for r in running_rows]
            pttl_res = self._redis_pipeline(pttl_cmds) if redis_online else None
            for idx, r in enumerate(running_rows):
                ttl_ms = int(pttl_res[idx]) if (pttl_res and isinstance(pttl_res[idx], int)) else None
                active_leases.append({
                    "job_id": r["job_id"],
                    "kind": r["kind"],
                    "worker_id": r["worker_id"],
                    "progress": r["progress"],
                    "updated_at": r["updated_at"],
                    "redis_lease_pttl_ms": ttl_ms,
                    "lease_alive": None if ttl_ms is None else ttl_ms > 0,
                })

        return {
            "durable_store": "sqlite",
            "database_path": str(self.database_path),
            "redis_configured": bool(self._parsed_redis()),
            "redis_online": redis_online,
            "redis_queue_depth": redis_queue_depth,
            "lease_ttl_seconds": self.lease_ttl_seconds,
            "sqlite_counts": counts,
            "active_workers": active_leases,
        }

    def _auto_recover_expired_leases(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise JobApprovalRequired("Auto-recovering expired worker leases requires approved=true.")
        stale_seconds = max(5, min(int(payload.get("stale_after_seconds", self.lease_ttl_seconds)), 604_800))
        now = datetime.now(UTC)
        cutoff = (now - timedelta(seconds=stale_seconds)).isoformat(timespec="seconds")
        now_text = now.isoformat(timespec="seconds")

        with self._connection() as connection:
            running = connection.execute(
                "SELECT job_id, kind, status, worker_id, updated_at FROM jobs WHERE status IN ('running','cancel_requested')"
            ).fetchall()

        ping = self._redis_pipeline([["PING"]], ignore_backoff=True)
        redis_online = bool(ping and ping[0] == "PONG")
        expired_ids: set[str] = set()
        if running and redis_online:
            pttls = self._redis_pipeline([["PTTL", f"dp:jobs:lease:{r['job_id']}"] for r in running])
            if pttls:
                for idx, r in enumerate(running):
                    if pttls[idx] == -2:
                        expired_ids.add(r["job_id"])

        for r in running:
            if r["updated_at"] < cutoff:
                expired_ids.add(r["job_id"])

        recovered: list[dict[str, str]] = []
        if expired_ids:
            with self._connection(write=True) as connection:
                for jid in sorted(expired_ids):
                    row = connection.execute(
                        "SELECT * FROM jobs WHERE job_id=? AND status IN ('running','cancel_requested')",
                        (jid,),
                    ).fetchone()
                    if row is None:
                        continue
                    if row["status"] == "cancel_requested":
                        connection.execute("UPDATE jobs SET status='cancelled',updated_at=? WHERE job_id=?", (now_text, jid))
                        self._event(connection, jid, "cancelled", {"reason": "Lease expired during cancel."}, now_text)
                        recovered.append({"job_id": jid, "status": "cancelled"})
                    else:
                        reason = "Worker heartbeat lease expired in Redis/SQLite monitor."
                        connection.execute(
                            "UPDATE jobs SET status='failed',error=?,updated_at=? WHERE job_id=?",
                            (reason, now_text, jid),
                        )
                        self._event(connection, jid, "lease_expired", {"reason": reason, "worker_id": row["worker_id"]}, now_text)
                        recovered.append({"job_id": jid, "status": "failed"})
            self._redis_pipeline([["DEL", f"dp:jobs:lease:{item['job_id']}"] for item in recovered])

        return {
            "recovered_count": len(recovered),
            "redis_lease_checked": redis_online,
            "stale_after_seconds": stale_seconds,
            "jobs": recovered,
        }

    @staticmethod
    def _stale_window(payload: dict[str, Any]) -> tuple[int, str, str]:
        lease_seconds = payload.get("stale_after_seconds", 900)
        if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int):
            raise TypeError("stale_after_seconds must be an integer.")
        lease_seconds = max(60, min(lease_seconds, 604_800))
        now = datetime.now(UTC)
        cutoff = (now - timedelta(seconds=lease_seconds)).isoformat(timespec="seconds")
        now_text = now.isoformat(timespec="seconds")
        return lease_seconds, cutoff, now_text

    @staticmethod
    def _stale_jobs(connection: sqlite3.Connection, cutoff: str, limit: int | None = None) -> list[sqlite3.Row]:
        query = (
            "SELECT job_id,kind,status,progress,worker_id,updated_at,COUNT(*) OVER () AS candidate_count FROM jobs "
            "WHERE status IN ('running','cancel_requested') AND updated_at < ? ORDER BY updated_at,job_id"
        )
        parameters: list[Any] = [cutoff]
        if limit is not None:
            query += " LIMIT ?"
            parameters.append(limit)
        return connection.execute(query, parameters).fetchall()

    def _recovery_candidates(self, payload: dict[str, Any]) -> dict[str, Any]:
        lease_seconds, cutoff, now_text = self._stale_window(payload)
        limit = self._limit(payload.get("limit"), default=50, maximum=100)
        with self._connection() as connection:
            rows = self._stale_jobs(connection, cutoff, limit)
        candidates = [
            {key: row[key] for key in ("job_id", "kind", "status", "progress", "worker_id", "updated_at")}
            | {"recovery_status": "cancelled" if row["status"] == "cancel_requested" else "failed"}
            for row in rows
        ]
        return {
            "candidate_count": rows[0]["candidate_count"] if rows else 0,
            "lease_seconds": lease_seconds, "cutoff": cutoff, "observed_at": now_text, "jobs": candidates,
        }

    def _recover_stale(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise JobApprovalRequired("Recovering stale jobs requires approved=true.")
        lease_seconds, cutoff, now_text = self._stale_window(payload)
        recovered: list[dict[str, str]] = []
        with self._connection(write=True) as connection:
            jobs = self._stale_jobs(connection, cutoff)
            for job in jobs:
                if job["status"] == "cancel_requested":
                    status = "cancelled"
                    event = "cancelled"
                    detail = {"reason": "Cancellation completed during stale-job recovery."}
                else:
                    status = "failed"
                    event = "lease_expired"
                    detail = {
                        "reason": "Worker lease expired; job was not automatically retried.",
                        "worker_id": job["worker_id"],
                    }
                    connection.execute(
                        "UPDATE jobs SET status='failed',error=?,updated_at=? WHERE job_id=?",
                        (detail["reason"], now_text, job["job_id"]),
                    )
                if status == "cancelled":
                    connection.execute(
                        "UPDATE jobs SET status='cancelled',updated_at=? WHERE job_id=?",
                        (now_text, job["job_id"]),
                    )
                self._event(connection, job["job_id"], event, detail, now_text)
                recovered.append({"job_id": job["job_id"], "status": status})
        return {"recovered_count": len(recovered), "lease_seconds": lease_seconds, "jobs": recovered}

    def _record_memory(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise JobApprovalRequired("Recording a research memory requires approved=true.")
        job_id = self._job_id(payload.get("job_id"))
        memory_id = payload.get("memory_id")
        if isinstance(memory_id, bool) or not isinstance(memory_id, int) or memory_id <= 0:
            raise ValueError("memory_id must be a positive integer.")
        with self._connection(write=True) as connection:
            now = self._now()
            job = self._job(connection, job_id, owner_user_id=current_tenant_user_id())
            if job["status"] != "succeeded" or job["kind"] not in {"research", "github_research"}:
                raise ValueError("Only completed research jobs can be saved to memory.")
            events = connection.execute(
                "SELECT detail_json FROM job_events WHERE job_id=? AND event='memory_saved' ORDER BY event_id",
                (job_id,),
            ).fetchall()
            if events:
                detail = json.loads(events[0]["detail_json"])
                return {"job_id": job_id, "memory_id": detail["memory_id"], "saved": True, "already_saved": True}
            self._event(connection, job_id, "memory_saved", {"memory_id": memory_id}, now)
            connection.execute("UPDATE jobs SET updated_at=? WHERE job_id=?", (now, job_id))
        return {"job_id": job_id, "memory_id": memory_id, "saved": True, "already_saved": False}

    def _job(self, connection: sqlite3.Connection, job_id: str, *, owner_user_id: str = "") -> sqlite3.Row:
        if owner_user_id:
            job = connection.execute(
                "SELECT * FROM jobs WHERE job_id=? AND owner_user_id=?",
                (job_id, owner_user_id),
            ).fetchone()
        else:
            job = connection.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        if job is None:
            raise JobNotFoundError("Job was not found.")
        return job

    def _owned_job(self, connection: sqlite3.Connection, job_id: str, worker_id: str) -> sqlite3.Row:
        job = self._job(connection, job_id, owner_user_id=current_tenant_user_id())
        if job["worker_id"] != worker_id:
            raise ValueError("Job is owned by a different worker.")
        if job["status"] not in {"running", "cancel_requested"}:
            raise ValueError("Job is not running.")
        return job

    def _event(self, connection: sqlite3.Connection, job_id: str, event: str, detail: dict[str, Any], created_at: str) -> None:
        connection.execute(
            "INSERT INTO job_events(job_id,event,detail_json,created_at) VALUES (?,?,?,?)",
            (job_id, event, json.dumps(detail, ensure_ascii=False), created_at),
        )
        connection.execute(
            "DELETE FROM job_events WHERE job_id=? AND event_id NOT IN "
            "(SELECT event_id FROM job_events WHERE job_id=? ORDER BY event_id DESC LIMIT ?)",
            (job_id, job_id, self.max_events),
        )

    @staticmethod
    def _job_id(value: Any) -> str:
        if not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{32}", value):
            raise ValueError("job_id must be a valid job identifier.")
        return value

    @staticmethod
    def _text(value: Any, key: str, max_length: int) -> str:
        if not isinstance(value, str) or not value.strip() or len(value) > max_length:
            raise ValueError(f"{key} must be a non-empty string up to {max_length} characters.")
        return value.strip()

    @staticmethod
    def _json(value: Any, max_bytes: int, key: str) -> str:
        try:
            result = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{key} must be JSON serializable.") from exc
        if len(result.encode("utf-8")) > max_bytes:
            raise ValueError(f"{key} exceeds the {max_bytes}-byte limit.")
        return result

    @staticmethod
    def _limit(value: Any, default: int, maximum: int) -> int:
        if value is None:
            return default
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError("limit must be an integer.")
        return max(1, min(value, maximum))

    @staticmethod
    def _now() -> str:
        return datetime.now(UTC).isoformat(timespec="seconds")