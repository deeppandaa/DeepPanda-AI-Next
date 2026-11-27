"""Centralized SQLite WAL hardening, integrity verification, and atomic multi-DB backup/restore."""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

DB_FILE_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,120}\.(?:db|sqlite3?)")
SNAPSHOT_ID_PATTERN = re.compile(r"snapshot-\d{8}-\d{6}-[a-f0-9]{6}")


def tighten_db_permissions(path: Path) -> None:
    """Restrict SQLite database and WAL/SHM sidecars to owner read/write where supported."""
    for candidate in (path, Path(f"{path}-wal"), Path(f"{path}-shm")):
        if candidate.exists() and not candidate.is_symlink():
            with contextlib.suppress(OSError):
                os.chmod(candidate, 0o600)


def apply_hardened_pragmas(
    connection: sqlite3.Connection,
    *,
    synchronous: str = "NORMAL",
    busy_timeout_ms: int = 5000,
) -> dict[str, Any]:
    """Apply crash-safe, concurrent-friendly SQLite pragmas on an open read-write connection."""
    sync_mode = synchronous.upper()
    if sync_mode not in {"NORMAL", "FULL", "EXTRA"}:
        raise ValueError(f"Unsupported SQLite synchronous mode: {synchronous}")
    timeout_ms = max(1000, min(60_000, int(busy_timeout_ms)))
    connection.execute(f"PRAGMA busy_timeout = {timeout_ms}")
    journal_row = connection.execute("PRAGMA journal_mode = WAL").fetchone()
    connection.execute(f"PRAGMA synchronous = {sync_mode}")
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA temp_store = MEMORY")
    connection.execute("PRAGMA wal_autocheckpoint = 1000")
    return {
        "journal_mode": str(journal_row[0]).lower() if journal_row else "unknown",
        "synchronous": sync_mode.lower(),
        "busy_timeout_ms": timeout_ms,
        "foreign_keys": bool(connection.execute("PRAGMA foreign_keys").fetchone()[0]),
    }


def connect_hardened(
    path: str | Path,
    *,
    synchronous: str = "NORMAL",
    busy_timeout_ms: int = 5000,
    timeout: float = 10.0,
) -> sqlite3.Connection:
    """Open a SQLite database with WAL, busy_timeout, foreign_keys, and 0600 permissions."""
    db_path = Path(path).expanduser().resolve()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=timeout)
    try:
        apply_hardened_pragmas(conn, synchronous=synchronous, busy_timeout_ms=busy_timeout_ms)
    except Exception:
        conn.close()
        raise
    tighten_db_permissions(db_path)
    return conn


def discover_database_files(data_dir: str | Path) -> list[Path]:
    root = Path(data_dir).expanduser().resolve()
    if not root.is_dir():
        return []
    return [
        item
        for item in sorted(root.iterdir())
        if item.is_file() and not item.is_symlink() and DB_FILE_PATTERN.fullmatch(item.name)
    ]


def harden_database_file(
    path: str | Path,
    *,
    run_quick_check: bool = True,
    run_optimize: bool = True,
) -> dict[str, Any]:
    """Upgrade a single SQLite file to WAL mode and verify structural + foreign-key health."""
    db_path = Path(path).expanduser().resolve()
    if not db_path.is_file() or db_path.is_symlink():
        raise FileNotFoundError(f"SQLite database file not found: {db_path}")

    conn = connect_hardened(db_path)
    try:
        journal_mode = str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()
        page_count = int(conn.execute("PRAGMA page_count").fetchone()[0])
        page_size = int(conn.execute("PRAGMA page_size").fetchone()[0])
        freelist_count = int(conn.execute("PRAGMA freelist_count").fetchone()[0])
        quick_messages = (
            [str(r[0]) for r in conn.execute("PRAGMA quick_check(20)").fetchall()]
            if run_quick_check
            else ["skipped"]
        )
        fk_violations = len(conn.execute("PRAGMA foreign_key_check").fetchall()) if run_quick_check else 0
        if run_optimize:
            conn.execute("PRAGMA optimize")
        ckpt = conn.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()
        conn.commit()
    finally:
        conn.close()
    tighten_db_permissions(db_path)

    wal_path = Path(f"{db_path}-wal")
    wal_bytes = wal_path.stat().st_size if wal_path.is_file() and not wal_path.is_symlink() else 0
    ok = (not run_quick_check) or (quick_messages == ["ok"] and fk_violations == 0)
    return {
        "name": db_path.name,
        "size_bytes": db_path.stat().st_size,
        "wal_bytes": wal_bytes,
        "journal_mode": journal_mode,
        "page_count": page_count,
        "page_size": page_size,
        "freelist_pages": freelist_count,
        "quick_check": quick_messages,
        "foreign_key_violations": fk_violations,
        "checkpoint": list(ckpt) if ckpt else None,
        "ok": ok and journal_mode == "wal",
    }


def harden_all_databases(
    data_dir: str | Path,
    *,
    run_quick_check: bool = True,
    run_optimize: bool = True,
) -> dict[str, Any]:
    """Harden every SQLite database under data_dir and return a health summary."""
    root = Path(data_dir).expanduser().resolve()
    reports: list[dict[str, Any]] = []
    for db_file in discover_database_files(root):
        try:
            reports.append(
                harden_database_file(db_file, run_quick_check=run_quick_check, run_optimize=run_optimize)
            )
        except (OSError, sqlite3.Error, ValueError) as exc:
            logger.warning("SQLite hardening skipped/failed for %s: %s", db_file.name, exc)
            reports.append({"name": db_file.name, "ok": False, "error": str(exc)})
    healthy = sum(1 for item in reports if item.get("ok") is True)
    all_wal = bool(reports) and all(item.get("journal_mode") == "wal" for item in reports)
    return {
        "data_dir": str(root),
        "total": len(reports),
        "healthy": healthy,
        "all_wal": all_wal,
        "databases": reports,
    }


def run_database_maintenance(
    db_path: str | Path,
    *,
    vacuum: bool = False,
) -> dict[str, Any]:
    """Run WAL TRUNCATE checkpoint, ANALYZE, PRAGMA optimize, and optional VACUUM on one database."""
    target = Path(db_path).expanduser().resolve()
    if not target.is_file() or target.is_symlink():
        raise FileNotFoundError(f"Veritabanı bulunamadı: {target.name}")
    before_bytes = target.stat().st_size
    conn = connect_hardened(target)
    try:
        ckpt = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        conn.execute("ANALYZE")
        conn.execute("PRAGMA optimize")
        conn.commit()
        if vacuum:
            conn.isolation_level = None
            conn.execute("VACUUM")
        quick = [str(r[0]) for r in conn.execute("PRAGMA quick_check(20)").fetchall()]
    finally:
        conn.close()
    tighten_db_permissions(target)
    after_bytes = target.stat().st_size
    return {
        "database": target.name,
        "vacuum_ran": vacuum,
        "before_bytes": before_bytes,
        "after_bytes": after_bytes,
        "reclaimed_bytes": max(0, before_bytes - after_bytes),
        "checkpoint": list(ckpt) if ckpt else None,
        "ok": quick == ["ok"],
        "messages": quick,
    }


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def atomic_backup_all(
    data_dir: str | Path,
    *,
    keep_snapshots: int = 10,
    label: str = "manual",
) -> dict[str, Any]:
    """Create a consistent online hot-backup snapshot of all SQLite DBs with SHA-256 manifest."""
    root = Path(data_dir).expanduser().resolve()
    backups_root = root / "db-backups"
    backups_root.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        os.chmod(backups_root, 0o700)

    snapshot_id = f"snapshot-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
    staging_dir = backups_root / f".{snapshot_id}.tmp"
    final_dir = backups_root / snapshot_id
    staging_dir.mkdir(parents=True, exist_ok=False)

    entries: list[dict[str, Any]] = []
    total_bytes = 0
    try:
        for src_path in discover_database_files(root):
            dst_path = staging_dir / src_path.name
            src_conn = sqlite3.connect(f"{src_path.as_uri()}?mode=ro", uri=True, timeout=10.0)
            dst_conn = sqlite3.connect(dst_path, timeout=10.0)
            try:
                src_conn.backup(dst_conn)
                check_rows = [str(r[0]) for r in dst_conn.execute("PRAGMA quick_check(20)").fetchall()]
                if check_rows != ["ok"]:
                    raise sqlite3.DatabaseError(f"Backup quick_check failed for {src_path.name}: {check_rows}")
            finally:
                dst_conn.close()
                src_conn.close()
            tighten_db_permissions(dst_path)
            size_b = dst_path.stat().st_size
            sha = _file_sha256(dst_path)
            total_bytes += size_b
            entries.append({"name": src_path.name, "size_bytes": size_b, "sha256": sha})

        manifest = {
            "version": 1,
            "snapshot_id": snapshot_id,
            "label": str(label)[:80],
            "created_at": round(time.time(), 2),
            "database_count": len(entries),
            "total_bytes": total_bytes,
            "databases": entries,
        }
        manifest_path = staging_dir / "manifest.json"
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        tighten_db_permissions(manifest_path)
        staging_dir.rename(final_dir)
    except Exception:
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise

    keep = max(1, min(100, int(keep_snapshots)))
    existing = sorted(
        [d for d in backups_root.iterdir() if d.is_dir() and not d.is_symlink() and SNAPSHOT_ID_PATTERN.fullmatch(d.name)],
        key=lambda item: item.name,
        reverse=True,
    )
    pruned: list[str] = []
    for old_dir in existing[keep:]:
        shutil.rmtree(old_dir, ignore_errors=True)
        pruned.append(old_dir.name)

    return {
        "snapshot_id": snapshot_id,
        "path": str(final_dir),
        "database_count": len(entries),
        "total_bytes": total_bytes,
        "databases": entries,
        "pruned_snapshots": pruned,
    }


def list_backup_snapshots(data_dir: str | Path) -> dict[str, Any]:
    root = Path(data_dir).expanduser().resolve()
    backups_root = root / "db-backups"
    snapshots: list[dict[str, Any]] = []
    if backups_root.is_dir():
        for snap_dir in sorted(backups_root.iterdir(), key=lambda p: p.name, reverse=True):
            if not snap_dir.is_dir() or snap_dir.is_symlink() or not SNAPSHOT_ID_PATTERN.fullmatch(snap_dir.name):
                continue
            manifest_file = snap_dir / "manifest.json"
            if not manifest_file.is_file():
                continue
            with contextlib.suppress(OSError, ValueError):
                meta = json.loads(manifest_file.read_text(encoding="utf-8"))
                if isinstance(meta, dict):
                    snapshots.append({
                        "snapshot_id": snap_dir.name,
                        "label": meta.get("label", "manual"),
                        "created_at": meta.get("created_at"),
                        "database_count": meta.get("database_count", 0),
                        "total_bytes": meta.get("total_bytes", 0),
                    })
    return {"backups_dir": str(backups_root), "snapshots": snapshots}


def verify_backup_snapshot(data_dir: str | Path, snapshot_id: str) -> dict[str, Any]:
    if not isinstance(snapshot_id, str) or not SNAPSHOT_ID_PATTERN.fullmatch(snapshot_id):
        raise ValueError("Geçersiz yedek kimliği (snapshot_id).")
    root = Path(data_dir).expanduser().resolve()
    snap_dir = (root / "db-backups" / snapshot_id).resolve()
    if snap_dir.parent != (root / "db-backups").resolve() or not snap_dir.is_dir() or snap_dir.is_symlink():
        raise FileNotFoundError(f"Yedek paketi bulunamadı: {snapshot_id}")
    manifest_file = snap_dir / "manifest.json"
    if not manifest_file.is_file():
        raise FileNotFoundError(f"Yedek manifest.json bulunamadı: {snapshot_id}")
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    results: list[dict[str, Any]] = []
    all_ok = True
    for entry in manifest.get("databases", []):
        name = str(entry.get("name", ""))
        expected_sha = str(entry.get("sha256", ""))
        db_file = (snap_dir / name).resolve()
        if db_file.parent != snap_dir or not db_file.is_file() or db_file.is_symlink() or not DB_FILE_PATTERN.fullmatch(name):
            results.append({"name": name, "ok": False, "error": "Yedek dosyası eksik veya geçersiz."})
            all_ok = False
            continue
        actual_sha = _file_sha256(db_file)
        if actual_sha != expected_sha:
            results.append({"name": name, "ok": False, "error": "SHA-256 özeti uyuşmuyor."})
            all_ok = False
            continue
        conn = sqlite3.connect(f"{db_file.as_uri()}?mode=ro", uri=True, timeout=10.0)
        try:
            integrity = [str(r[0]) for r in conn.execute("PRAGMA integrity_check(20)").fetchall()]
        finally:
            conn.close()
        db_ok = integrity == ["ok"]
        if not db_ok:
            all_ok = False
        results.append({"name": name, "ok": db_ok, "sha256_verified": True, "integrity": integrity})
    return {"snapshot_id": snapshot_id, "verified": all_ok, "databases": results}


def restore_backup_snapshot(
    data_dir: str | Path,
    snapshot_id: str,
    *,
    databases: list[str] | None = None,
) -> dict[str, Any]:
    """Verify a backup snapshot, take a pre-restore safety snapshot, and atomically restore."""
    verification = verify_backup_snapshot(data_dir, snapshot_id)
    if not verification["verified"]:
        raise ValueError(f"Yedek doğrulaması başarısız olduğu için geri yükleme reddedildi: {snapshot_id}")

    root = Path(data_dir).expanduser().resolve()
    snap_dir = (root / "db-backups" / snapshot_id).resolve()
    manifest = json.loads((snap_dir / "manifest.json").read_text(encoding="utf-8"))
    available = {str(item["name"]) for item in manifest.get("databases", [])}
    selected = sorted(available) if not databases else []
    if databases:
        for name in databases:
            if not isinstance(name, str) or name not in available:
                raise ValueError(f"Yedekte bulunmayan veritabanı seçildi: {name}")
            selected.append(name)

    safety = atomic_backup_all(root, keep_snapshots=15, label=f"pre-restore-{snapshot_id[-6:]}")
    restored: list[str] = []
    for name in selected:
        src_file = snap_dir / name
        dst_file = root / name
        src_conn = sqlite3.connect(f"{src_file.as_uri()}?mode=ro", uri=True, timeout=10.0)
        dst_conn = connect_hardened(dst_file)
        try:
            src_conn.backup(dst_conn)
            apply_hardened_pragmas(dst_conn)
            dst_conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            dst_conn.commit()
        finally:
            dst_conn.close()
            src_conn.close()
        tighten_db_permissions(dst_file)
        restored.append(name)

    return {
        "restored": True,
        "snapshot_id": snapshot_id,
        "safety_snapshot_id": safety["snapshot_id"],
        "restored_databases": restored,
    }
