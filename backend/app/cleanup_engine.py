"""Selective, category-based storage & SQLite cache cleanup engine for long-running DeepPanda deployments."""

from __future__ import annotations

import contextlib
import os
import shutil
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.data_paths import resolve_ai_data_dir
from app.sqlite_hardening import discover_database_files, run_database_maintenance


@dataclass(frozen=True)
class CleanupCategory:
    index: int
    category_id: str
    title: str
    description: str
    safety_note: str


CLEANUP_CATEGORIES: tuple[CleanupCategory, ...] = (
    CleanupCategory(
        1,
        "program_venvs",
        "Geçici Proje Sanal Ortamları (.tools/venvs/program-*)",
        "Sohbetten üretilen test/deneme projelerinin izole Python sanal ortamları.",
        "Ana .venv ve gpu-benchmark korunur; en güncel keep_latest proje ortamı saklanabilir.",
    ),
    CleanupCategory(
        2,
        "pkg_caches",
        "Pip & NPM İndirme Önbellekleri (_tmp/pip-cache, npm-cache)",
        "İndirilmiş Python wheel ve Node paket arşiv önbellekleri.",
        "Kurulu paketleri bozmaz; yalnızca tekrar indirilebilir önbellek arşivlerini siler.",
    ),
    CleanupCategory(
        3,
        "program_builds",
        "Eski EXE / PyInstaller Derleme Klasörleri (data/program-builds)",
        "Önceki EXE paketleme denemelerinin ara work/ ve eski çıktı klasörleri.",
        "Proje başına en son keep_latest derleme korunur; Masaüstüne teslim edilen EXE'lere dokunulmaz.",
    ),
    CleanupCategory(
        4,
        "temp_scratch",
        "Geçici Çalışma, İndirme & Test Kırıntıları (_tmp/temp, test-data, önbellekler)",
        "Geçici çalışma dosyaları, yarım indirmeler, .pytest_cache ve .ruff_cache.",
        "Kilit (.lock) dosyalarına ve aktif kaynak kodlarına dokunulmaz.",
    ),
    CleanupCategory(
        5,
        "old_backups",
        "Eski Yedekler & Koşucu Günlükleri (workspace-backups, autonomous_runners, windows-host)",
        "Biriken eski dosya yedekleri, host işlem kayıtları ve tamamlanmış koşucu izleri.",
        "Her klasörde en yeni keep_latest kayıt korunur; yalnızca daha eski olanlar budanır.",
    ),
    CleanupCategory(
        6,
        "search_media_ephemeral",
        "Arama / Görsel Önbelleği & Tamamlanmış Eski İş Günlükleri (assets, jobs, prefix_cache)",
        "Geçici görsel/arama varlıkları, KV prefix önbelleği, okunmuş uyarılar ve bitmiş eski iş kayıtları.",
        "Kalıcı belgeler (documents.db), aktif (running/queued) işler ve onaylı hafızalar korunur.",
    ),
    CleanupCategory(
        7,
        "sqlite_compact",
        "Boş Sohbet Oturumları & SQLite WAL + VACUUM Sıkıştırma (/data/*.db)",
        "Mesaj içermeyen boş oturumları temizler ve tüm SQLite veritabanlarında boş sayfaları diske iade eder.",
        "Onaylı hafızalar (memories), playbook'lar ve dolu sohbet geçmişleri kesinlikle korunur.",
    ),
)

CATEGORY_BY_ID: dict[str, CleanupCategory] = {item.category_id: item for item in CLEANUP_CATEGORIES}
CATEGORY_BY_INDEX: dict[int, CleanupCategory] = {item.index: item for item in CLEANUP_CATEGORIES}


def parse_category_selection(raw: str | list[str] | tuple[str, ...] | None) -> list[str]:
    """Resolve user selection ('1,2,7', ['program_venvs', '2'], or 'all') into ordered category IDs."""
    if raw is None:
        return []
    tokens: list[str] = []
    if isinstance(raw, str):
        for part in raw.replace(";", ",").split(","):
            cleaned = part.strip().lower()
            if cleaned:
                tokens.append(cleaned)
    else:
        for item in raw:
            for part in str(item).replace(";", ",").split(","):
                cleaned = part.strip().lower()
                if cleaned:
                    tokens.append(cleaned)
    if not tokens:
        return []
    if "all" in tokens or "tümü" in tokens or "tumu" in tokens or "*" in tokens:
        return [cat.category_id for cat in CLEANUP_CATEGORIES]

    resolved: list[str] = []
    for token in tokens:
        if token.isdigit():
            idx = int(token)
            if idx not in CATEGORY_BY_INDEX:
                raise ValueError(f"Geçersiz temizlik kategori numarası: {idx} (1-{len(CLEANUP_CATEGORIES)} arası olmalı).")
            cid = CATEGORY_BY_INDEX[idx].category_id
        elif token in CATEGORY_BY_ID:
            cid = token
        else:
            raise ValueError(
                f"Bilinmeyen temizlik kategorisi: '{token}'. Geçerli değerler: "
                + ", ".join(f"{c.index}={c.category_id}" for c in CLEANUP_CATEGORIES)
            )
        if cid not in resolved:
            resolved.append(cid)
    return resolved


def _is_link_or_junction(path: Path) -> bool:
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def _safe_tree_stats(path: Path) -> tuple[int, int]:
    if not path.exists() or _is_link_or_junction(path):
        return 0, 0
    if path.is_file():
        with contextlib.suppress(OSError):
            return 1, path.stat().st_size
        return 0, 0
    count = 0
    total = 0
    with contextlib.suppress(OSError):
        for item in path.rglob("*"):
            if item.is_file() and not _is_link_or_junction(item):
                with contextlib.suppress(OSError):
                    total += item.stat().st_size
                    count += 1
    return count, total


def _delete_path_safely(path: Path) -> tuple[int, int]:
    files, size = _safe_tree_stats(path)
    if files == 0 and not path.exists():
        return 0, 0
    if _is_link_or_junction(path):
        return 0, 0
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
    elif path.is_file():
        with contextlib.suppress(OSError):
            path.unlink(missing_ok=True)
    rem_files, rem_size = _safe_tree_stats(path)
    return max(0, files - rem_files), max(0, size - rem_size)


def _prune_sorted_children(
    folder: Path,
    *,
    keep_latest: int,
    cutoff_ts: float | None,
    dry_run: bool,
    predicate: Any = None,
) -> tuple[int, int]:
    if not folder.is_dir() or _is_link_or_junction(folder):
        return 0, 0
    children = []
    with contextlib.suppress(OSError):
        for child in folder.iterdir():
            if _is_link_or_junction(child):
                continue
            if predicate is not None and not predicate(child):
                continue
            with contextlib.suppress(OSError):
                children.append((child.stat().st_mtime, child))
    children.sort(key=lambda pair: pair[0], reverse=True)
    candidates = children[max(0, keep_latest):]
    if cutoff_ts is not None:
        candidates = [(mtime, p) for mtime, p in candidates if mtime <= cutoff_ts]

    total_items = 0
    total_bytes = 0
    for _mtime, target in candidates:
        if dry_run:
            f_cnt, b_cnt = _safe_tree_stats(target)
            total_items += max(1, f_cnt)
            total_bytes += b_cnt
        else:
            f_cnt, b_cnt = _delete_path_safely(target)
            total_items += max(1 if b_cnt else 0, f_cnt)
            total_bytes += b_cnt
    return total_items, total_bytes


def _resolve_roots(
    data_dir: str | Path | None = None,
    workspace_root: str | Path | None = None,
) -> tuple[Path, Path | None]:
    d_root = resolve_ai_data_dir(data_dir)
    ws_env = workspace_root or os.getenv("DIAGNOSTICS_ROOT")
    if ws_env:
        w_cand = Path(ws_env).expanduser().resolve()
        w_root = w_cand if w_cand.is_dir() else None
    else:
        repo_guess = Path(__file__).resolve().parents[2]
        w_root = repo_guess if (repo_guess / "backend").is_dir() else None
    return d_root, w_root


def _process_category(
    category_id: str,
    *,
    data_dir: Path,
    workspace_root: Path | None,
    keep_latest: int,
    older_than_days: int,
    dry_run: bool,
) -> dict[str, Any]:
    meta = CATEGORY_BY_ID[category_id]
    cutoff = (time.time() - older_than_days * 86400) if older_than_days > 0 else None
    items = 0
    reclaim_bytes = 0
    notes: list[str] = []

    if category_id == "program_venvs":
        if workspace_root is not None:
            venvs_dir = workspace_root / ".tools" / "venvs"
            cnt, sz = _prune_sorted_children(
                venvs_dir,
                keep_latest=keep_latest,
                cutoff_ts=cutoff,
                dry_run=dry_run,
                predicate=lambda p: p.is_dir() and p.name.startswith("program-"),
            )
            items += cnt
            reclaim_bytes += sz

    elif category_id == "pkg_caches":
        if workspace_root is not None:
            for rel in (
                Path("_tmp") / "pip-cache",
                Path("_tmp") / "npm-cache",
                Path(".tools") / "npm-cache",
            ):
                target = workspace_root / rel
                if target.exists() and not target.is_symlink():
                    if dry_run:
                        fc, bc = _safe_tree_stats(target)
                    else:
                        fc, bc = _delete_path_safely(target)
                    items += fc
                    reclaim_bytes += bc

    elif category_id == "program_builds":
        if workspace_root is not None:
            builds_root = workspace_root / "data" / "program-builds"
            if builds_root.is_dir() and not builds_root.is_symlink():
                for proj_dir in sorted(builds_root.iterdir()):
                    if not proj_dir.is_dir() or proj_dir.is_symlink():
                        continue
                    cnt, sz = _prune_sorted_children(
                        proj_dir,
                        keep_latest=keep_latest,
                        cutoff_ts=cutoff,
                        dry_run=dry_run,
                    )
                    items += cnt
                    reclaim_bytes += sz
                    # Also clean PyInstaller intermediate work/ folders inside retained builds
                    for build_sub in proj_dir.iterdir():
                        work_dir = build_sub / "work"
                        if build_sub.is_dir() and work_dir.is_dir() and not work_dir.is_symlink():
                            fc, bc = _safe_tree_stats(work_dir) if dry_run else _delete_path_safely(work_dir)
                            items += fc
                            reclaim_bytes += bc

    elif category_id == "temp_scratch":
        if workspace_root is not None:
            scratch_dirs = (
                workspace_root / "_tmp" / "temp",
                workspace_root / "_tmp" / "test-data",
                workspace_root / "_tmp" / "downloads",
                workspace_root / "_tmp" / "audit-inspect",
                workspace_root / ".tools" / "temp",
                workspace_root / ".pytest_cache",
                workspace_root / ".ruff_cache",
            )
            for target in scratch_dirs:
                if target.exists() and not target.is_symlink():
                    fc, bc = _safe_tree_stats(target) if dry_run else _delete_path_safely(target)
                    items += fc
                    reclaim_bytes += bc
            # Clean _tmp/windows-launcher-* staging dirs
            tmp_root = workspace_root / "_tmp"
            if tmp_root.is_dir() and not tmp_root.is_symlink():
                for child in tmp_root.iterdir():
                    if child.name.startswith(("windows-launcher-", "consolidate-", "live-check-")) and not child.is_symlink():
                        fc, bc = _safe_tree_stats(child) if dry_run else _delete_path_safely(child)
                        items += fc
                        reclaim_bytes += bc

    elif category_id == "old_backups":
        backup_targets: list[Path] = [
            data_dir / "workspace-backups",
            data_dir / "autonomous_runners",
            data_dir / "db-backups",
        ]
        if workspace_root is not None:
            backup_targets.extend([
                workspace_root / "data" / "windows-host",
                workspace_root / "data" / "backups",
            ])
        seen: set[Path] = set()
        allowed_roots = [data_dir] + ([workspace_root] if workspace_root is not None else [])
        for folder in backup_targets:
            if _is_link_or_junction(folder) or (folder.parent != folder and _is_link_or_junction(folder.parent)):
                continue
            resolved = folder.resolve()
            if not any(resolved.is_relative_to(r) for r in allowed_roots):
                continue
            if resolved in seen:
                continue
            seen.add(resolved)
            cnt, sz = _prune_sorted_children(
                folder,
                keep_latest=max(1, keep_latest),
                cutoff_ts=cutoff,
                dry_run=dry_run,
            )
            items += cnt
            reclaim_bytes += sz

    elif category_id == "search_media_ephemeral":
        # 1. Temporary assets older than cutoff (beyond keep_latest)
        assets_dir = data_dir / "assets"
        cnt_a, sz_a = _prune_sorted_children(
            assets_dir,
            keep_latest=keep_latest,
            cutoff_ts=cutoff,
            dry_run=dry_run,
        )
        items += cnt_a
        reclaim_bytes += sz_a

        # 2. Ephemeral SQLite rows (completed/failed/cancelled jobs, prefix cache, read alerts, old webhooks)
        row_targets = (
            ("kt_prefix_cache.db", "kt_prefix_cache", "1=1", None),
            ("notifications.db", "alerts", "read_at IS NOT NULL", None),
            ("jobs.db", "jobs", "status IN ('completed', 'failed', 'cancelled')", "job_id"),
            ("shopier-events.db", "webhook_events", "1=1", None),
            ("shopify-events.db", "webhook_events", "1=1", None),
        )
        for db_name, table, where_clause, id_col in row_targets:
            db_file = data_dir / db_name
            if not db_file.is_file() or db_file.is_symlink():
                continue
            with contextlib.suppress(sqlite3.Error):
                conn = sqlite3.connect(db_file, timeout=5.0)
                try:
                    exists = conn.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
                    ).fetchone()
                    if not exists:
                        continue
                    total_rows = int(conn.execute(f'SELECT COUNT(*) FROM "{table}" WHERE {where_clause}').fetchone()[0])
                    removable = max(0, total_rows - keep_latest)
                    if removable > 0:
                        items += removable
                        if not dry_run:
                            conn.execute(
                                f'DELETE FROM "{table}" WHERE rowid IN ('
                                f'SELECT rowid FROM "{table}" WHERE {where_clause} ORDER BY rowid ASC LIMIT ?'
                                f')',
                                (removable,),
                            )
                            if db_name == "jobs.db" and id_col == "job_id":
                                conn.execute(
                                    "DELETE FROM job_events WHERE NOT EXISTS ("
                                    "SELECT 1 FROM jobs j WHERE j.job_id = job_events.job_id"
                                    ")"
                                )
                            conn.commit()
                finally:
                    conn.close()

    elif category_id == "sqlite_compact":
        # Count/remove 0-message empty chat_sessions (never touch memories, playbooks, or non-empty chats)
        mem_db = data_dir / "memory.db"
        if mem_db.is_file() and not mem_db.is_symlink():
            with contextlib.suppress(sqlite3.Error):
                conn = sqlite3.connect(mem_db, timeout=5.0)
                try:
                    empty_sessions = int(
                        conn.execute(
                            "SELECT COUNT(*) FROM chat_sessions s "
                            "WHERE NOT EXISTS (SELECT 1 FROM chat_messages m WHERE m.session_id = s.session_id)"
                        ).fetchone()[0]
                    )
                    items += empty_sessions
                    if empty_sessions > 0 and not dry_run:
                        conn.execute(
                            "DELETE FROM chat_sessions WHERE NOT EXISTS ("
                            "SELECT 1 FROM chat_messages m WHERE m.session_id = chat_sessions.session_id"
                            ")"
                        )
                        conn.commit()
                finally:
                    conn.close()

        for db_file in discover_database_files(data_dir):
            wal_file = Path(f"{db_file}-wal")
            wal_b = wal_file.stat().st_size if wal_file.is_file() and not wal_file.is_symlink() else 0
            if dry_run:
                with contextlib.suppress(sqlite3.Error):
                    conn = sqlite3.connect(f"{db_file.as_uri()}?mode=ro", uri=True, timeout=5.0)
                    try:
                        freelist = int(conn.execute("PRAGMA freelist_count").fetchone()[0])
                        psize = int(conn.execute("PRAGMA page_size").fetchone()[0])
                        reclaim_bytes += freelist * psize + wal_b
                        if freelist > 0 or wal_b > 0:
                            items += 1
                    finally:
                        conn.close()
            else:
                with contextlib.suppress(OSError, sqlite3.Error):
                    maint = run_database_maintenance(db_file, vacuum=True)
                    reclaim_bytes += int(maint.get("reclaimed_bytes", 0)) + wal_b
                    items += 1
        notes.append("Kalıcı hafızalar (memories) ve dolu sohbetler korundu.")

    return {
        "index": meta.index,
        "id": meta.category_id,
        "title": meta.title,
        "description": meta.description,
        "safety_note": meta.safety_note,
        "items": items,
        "bytes": reclaim_bytes,
        "megabytes": round(reclaim_bytes / (1024 * 1024), 2),
        "notes": notes,
    }


def scan_cleanup_categories(
    *,
    data_dir: str | Path | None = None,
    workspace_root: str | Path | None = None,
    keep_latest: int = 2,
    older_than_days: int = 0,
) -> dict[str, Any]:
    """Read-only scan of all 7 selectable cleanup categories."""
    d_root, w_root = _resolve_roots(data_dir, workspace_root)
    keep = max(0, min(100, int(keep_latest)))
    days = max(0, min(3650, int(older_than_days)))
    rows = [
        _process_category(
            cat.category_id,
            data_dir=d_root,
            workspace_root=w_root,
            keep_latest=keep,
            older_than_days=days,
            dry_run=True,
        )
        for cat in CLEANUP_CATEGORIES
    ]
    total_bytes = sum(int(r["bytes"]) for r in rows)
    return {
        "mode": "dry_run",
        "mutated": False,
        "data_dir": str(d_root),
        "workspace_root": str(w_root) if w_root else None,
        "keep_latest": keep,
        "older_than_days": days,
        "total_reclaimable_bytes": total_bytes,
        "total_reclaimable_mb": round(total_bytes / (1024 * 1024), 2),
        "categories": rows,
    }


def run_selective_cleanup(
    categories: str | list[str] | tuple[str, ...],
    *,
    data_dir: str | Path | None = None,
    workspace_root: str | Path | None = None,
    keep_latest: int = 2,
    older_than_days: int = 0,
) -> dict[str, Any]:
    """Execute cleanup strictly on the user-selected categories."""
    selected_ids = parse_category_selection(categories)
    if not selected_ids:
        raise ValueError("Temizlenecek en az bir kategori seçilmelidir.")
    d_root, w_root = _resolve_roots(data_dir, workspace_root)
    keep = max(0, min(100, int(keep_latest)))
    days = max(0, min(3650, int(older_than_days)))

    # Ensure sqlite_compact runs last if selected so freed pages from #6 are also vacuumed!
    ordered_ids = [cid for cid in selected_ids if cid != "sqlite_compact"]
    if "sqlite_compact" in selected_ids:
        ordered_ids.append("sqlite_compact")

    results = [
        _process_category(
            cid,
            data_dir=d_root,
            workspace_root=w_root,
            keep_latest=keep,
            older_than_days=days,
            dry_run=False,
        )
        for cid in ordered_ids
    ]
    reclaimed_bytes = sum(int(r["bytes"]) for r in results)
    reclaimed_items = sum(int(r["items"]) for r in results)
    return {
        "mode": "executed",
        "mutated": True,
        "selected_categories": ordered_ids,
        "keep_latest": keep,
        "older_than_days": days,
        "reclaimed_items": reclaimed_items,
        "reclaimed_bytes": reclaimed_bytes,
        "reclaimed_mb": round(reclaimed_bytes / (1024 * 1024), 2),
        "results": results,
    }
