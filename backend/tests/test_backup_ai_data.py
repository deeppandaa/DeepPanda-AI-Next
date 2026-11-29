from __future__ import annotations

from pathlib import Path
import sqlite3
import time

import pytest

from tools.backup_ai_data import (
    BackupError,
    create_backup,
    restore_backup,
    verify_backup,
)


def _populate_sample_data(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    db_path = root / "memory.db"
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT NOT NULL)")
        conn.execute("INSERT INTO notes (body) VALUES (?)", ("DeepPanda encrypted snapshot test",))
        conn.commit()
        # Keep connection open briefly while creating nested JSON state
        nested = root / "sessions" / "session_01.json"
        nested.parent.mkdir(parents=True, exist_ok=True)
        nested.write_text('{"session_id": "s1", "turns": 4}\n', encoding="utf-8")
    finally:
        conn.close()


def test_encrypted_backup_verify_and_restore_roundtrip(tmp_path: Path) -> None:
    src = tmp_path / "source_data"
    out = tmp_path / "backups"
    restored = tmp_path / "restored_data"
    passphrase = "Correct-Horse-Battery-Staple-2026!"

    _populate_sample_data(src)
    created = create_backup(src, out, passphrase, keep=5)
    archive = Path(created["archive"])
    sha_file = Path(created["sha256_file"])

    assert archive.is_file()
    assert sha_file.is_file()
    assert created["file_count"] == 2

    verified = verify_backup(archive, passphrase)
    assert verified["valid"] is True
    assert verified["file_count"] == 2

    # Wrong passphrase must fail authentication
    with pytest.raises(BackupError, match="Decryption failed"):
        verify_backup(archive, "Wrong-Passphrase-12345!")

    # Restore into clean directory and verify SQLite + JSON contents
    res = restore_backup(archive, restored, passphrase)
    assert res["restored"] is True
    assert res["restored_files"] == 2

    conn = sqlite3.connect(str(restored / "memory.db"))
    try:
        rows = conn.execute("SELECT body FROM notes").fetchall()
        assert rows == [("DeepPanda encrypted snapshot test",)]
    finally:
        conn.close()

    assert (restored / "sessions" / "session_01.json").read_text(encoding="utf-8") == '{"session_id": "s1", "turns": 4}\n'

    # Refuses restoring into non-empty target unless overwrite=True
    with pytest.raises(BackupError, match="not empty"):
        restore_backup(archive, restored, passphrase, overwrite=False)


def test_tampered_ciphertext_and_retention_pruning(tmp_path: Path) -> None:
    src = tmp_path / "src"
    out = tmp_path / "out"
    passphrase = "Retention-Test-Strong-Passphrase!"
    src.mkdir()
    (src / "state.json").write_text('{"v": 1}', encoding="utf-8")

    archives: list[Path] = []
    for idx in range(3):
        (src / "state.json").write_text(f'{{"v": {idx}}}', encoding="utf-8")
        info = create_backup(src, out, passphrase, keep=2)
        archives.append(Path(info["archive"]))
        time.sleep(0.02)

    remaining = sorted(out.glob("*.dpbak"))
    assert len(remaining) == 2

    # Tamper with ciphertext byte and update outer sha256 to prove AES-GCM catches inner tampering
    target = remaining[-1]
    raw = bytearray(target.read_bytes())
    raw[-1] ^= 0xFF
    target.write_bytes(bytes(raw))
    target.with_name(target.name + ".sha256").unlink(missing_ok=True)

    with pytest.raises(BackupError, match="Decryption failed"):
        verify_backup(target, passphrase)
