"""Authenticated AES-256-GCM backup, verification, and restore tool for DeepPanda `ai_data`.

Features:
- Atomic online snapshot of live SQLite databases (WAL-safe via `sqlite3.Connection.backup`)
- Per-file SHA-256 manifest (`manifest.json`) bundled inside the encrypted payload
- PBKDF2-HMAC-SHA256 (600,000 iterations, 16-byte salt) + AES-256-GCM (12-byte nonce, header AAD)
- Companion `<archive>.sha256` outer checksum file
- Safe extraction with strict path-traversal, Windows reserved-name, ADS, and symlink rejection
- Retention rotation (`--keep N`)
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import shutil
import sqlite3
import struct
import sys
import tarfile
import tempfile
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

MAGIC = b"DPBK0001"
PBKDF2_ITERATIONS = 600_000
SALT_LEN = 16
NONCE_LEN = 12
KEY_LEN = 32
SQLITE_EXTENSIONS = frozenset({".db", ".sqlite", ".sqlite3"})
TRANSIENT_SUFFIXES = ("-wal", "-shm", "-journal", ".lock", ".tmp")
WINDOWS_RESERVED_NAMES = frozenset(
    {
        "con",
        "prn",
        "aux",
        "nul",
        *(f"com{i}" for i in range(1, 10)),
        *(f"lpt{i}" for i in range(1, 10)),
    }
)


class BackupError(RuntimeError):
    """Raised when backup creation, verification, or restoration fails."""


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _derive_key(passphrase: str, salt: bytes, iterations: int = PBKDF2_ITERATIONS) -> bytes:
    if len(passphrase.strip()) < 8:
        raise BackupError("Backup passphrase must be at least 8 characters long.")
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=KEY_LEN,
        salt=salt,
        iterations=iterations,
    )
    return kdf.derive(passphrase.encode("utf-8"))


def _validate_rel_posix_path(rel_posix: str) -> PurePosixPath:
    if not rel_posix or "\\" in rel_posix or ":" in rel_posix or "\x00" in rel_posix:
        raise BackupError(f"Unsafe relative archive path: {rel_posix!r}")
    posix = PurePosixPath(rel_posix)
    if posix.is_absolute() or ".." in posix.parts:
        raise BackupError(f"Path traversal rejected in archive path: {rel_posix!r}")
    for part in posix.parts:
        if not part or part in {".", ".."} or part.endswith((" ", ".")):
            raise BackupError(f"Invalid path component {part!r} in {rel_posix!r}")
        stem = part.split(".", 1)[0].lower()
        if stem in WINDOWS_RESERVED_NAMES:
            raise BackupError(f"Reserved Windows device name rejected: {rel_posix!r}")
    return posix


def _is_sqlite_file(path: Path) -> bool:
    if path.suffix.lower() in SQLITE_EXTENSIONS:
        try:
            with path.open("rb") as fh:
                header = fh.read(16)
            return header == b"SQLite format 3\x00" or path.stat().st_size == 0
        except OSError:
            return False
    return False


def _snapshot_sqlite_db(src_db: Path, dst_db: Path) -> None:
    dst_db.parent.mkdir(parents=True, exist_ok=True)
    if src_db.stat().st_size == 0:
        dst_db.write_bytes(b"")
        return
    src_uri = f"{src_db.resolve().as_uri()}?mode=ro"
    src_conn = sqlite3.connect(src_uri, uri=True, timeout=15.0)
    try:
        src_conn.execute("PRAGMA trusted_schema = OFF")
        dst_conn = sqlite3.connect(str(dst_db))
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
    finally:
        src_conn.close()


def _stage_source_directory(source_dir: Path, stage_dir: Path) -> list[dict[str, Any]]:
    source_root = source_dir.resolve()
    if not source_root.is_dir():
        raise BackupError(f"Source directory does not exist: {source_root}")

    entries: list[dict[str, Any]] = []
    for item in sorted(source_root.rglob("*")):
        if item.is_symlink() or not item.is_file():
            continue
        lower_name = item.name.lower()
        if lower_name.endswith(TRANSIENT_SUFFIXES):
            continue
        rel_posix = item.relative_to(source_root).as_posix()
        _validate_rel_posix_path(rel_posix)
        staged_target = stage_dir / "files" / rel_posix
        staged_target.parent.mkdir(parents=True, exist_ok=True)
        if _is_sqlite_file(item):
            _snapshot_sqlite_db(item, staged_target)
            kind = "sqlite"
        else:
            shutil.copy2(item, staged_target)
            kind = "file"
        entries.append(
            {
                "path": rel_posix,
                "size": staged_target.stat().st_size,
                "sha256": _sha256_file(staged_target),
                "kind": kind,
            }
        )
    return entries


def create_backup(
    source_dir: Path,
    output_dir: Path,
    passphrase: str,
    *,
    keep: int = 0,
    prefix: str = "deeppanda-ai-data",
) -> dict[str, Any]:
    output_root = output_dir.resolve()
    output_root.mkdir(parents=True, exist_ok=True)

    created_utc = datetime.now(UTC)
    stamp = created_utc.strftime("%Y%m%dT%H%M%SZ")
    archive_path = output_root / f"{prefix}-{stamp}.dpbak"
    counter = 1
    while archive_path.exists():
        archive_path = output_root / f"{prefix}-{stamp}-{counter}.dpbak"
        counter += 1

    with tempfile.TemporaryDirectory(prefix="dp-backup-stage-") as tmp_str:
        stage_dir = Path(tmp_str)
        file_entries = _stage_source_directory(source_dir, stage_dir)
        manifest = {
            "format_version": 1,
            "product": "DeepPanda AI Next",
            "created_utc": created_utc.isoformat(),
            "file_count": len(file_entries),
            "total_bytes": sum(int(e["size"]) for e in file_entries),
            "files": file_entries,
        }
        manifest_bytes = json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8")

        tar_buffer = io.BytesIO()
        with tarfile.open(fileobj=tar_buffer, mode="w:gz", format=tarfile.PAX_FORMAT) as tf:
            manifest_info = tarfile.TarInfo(name="manifest.json")
            manifest_info.size = len(manifest_bytes)
            manifest_info.mtime = int(created_utc.timestamp())
            tf.addfile(manifest_info, io.BytesIO(manifest_bytes))

            for entry in file_entries:
                rel = entry["path"]
                staged_file = stage_dir / "files" / rel
                info = tarfile.TarInfo(name=f"files/{rel}")
                info.size = staged_file.stat().st_size
                info.mtime = int(staged_file.stat().st_mtime)
                info.mode = 0o600
                with staged_file.open("rb") as fh:
                    tf.addfile(info, fh)

        plaintext = tar_buffer.getvalue()

    salt = os.urandom(SALT_LEN)
    nonce = os.urandom(NONCE_LEN)
    key = _derive_key(passphrase, salt, PBKDF2_ITERATIONS)
    header = MAGIC + struct.pack(">I", PBKDF2_ITERATIONS) + salt + nonce
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, header)
    blob = header + ciphertext

    archive_path.write_bytes(blob)
    archive_sha256 = _sha256_bytes(blob)
    sha_path = archive_path.with_name(archive_path.name + ".sha256")
    sha_path.write_text(f"{archive_sha256}  {archive_path.name}\n", encoding="ascii")

    pruned: list[str] = []
    if keep > 0:
        existing = sorted(
            output_root.glob(f"{prefix}-*.dpbak"),
            key=lambda p: (p.stat().st_mtime_ns, p.name),
            reverse=True,
        )
        for old_archive in existing[keep:]:
            old_sha = old_archive.with_name(old_archive.name + ".sha256")
            old_archive.unlink(missing_ok=True)
            old_sha.unlink(missing_ok=True)
            pruned.append(old_archive.name)

    return {
        "archive": str(archive_path),
        "sha256_file": str(sha_path),
        "archive_sha256": archive_sha256,
        "archive_bytes": len(blob),
        "file_count": manifest["file_count"],
        "total_bytes": manifest["total_bytes"],
        "pruned": pruned,
    }


def _decrypt_archive(archive_path: Path, passphrase: str) -> bytes:
    target = archive_path.resolve()
    if not target.is_file():
        raise BackupError(f"Backup archive not found: {target}")

    sha_file = target.with_name(target.name + ".sha256")
    blob = target.read_bytes()
    if sha_file.is_file():
        expected = sha_file.read_text(encoding="ascii").strip().split()[0].lower()
        actual = _sha256_bytes(blob).lower()
        if expected != actual:
            raise BackupError(f"Outer SHA-256 mismatch: expected {expected}, got {actual}")

    header_len = len(MAGIC) + 4 + SALT_LEN + NONCE_LEN
    if len(blob) < header_len + 16:
        raise BackupError("Archive is truncated or invalid.")
    if blob[: len(MAGIC)] != MAGIC:
        raise BackupError("Invalid archive magic header (not a DeepPanda .dpbak archive).")

    iterations = struct.unpack(">I", blob[len(MAGIC) : len(MAGIC) + 4])[0]
    if iterations < 100_000 or iterations > 10_000_000:
        raise BackupError(f"Refusing unreasonable PBKDF2 iteration count: {iterations}")
    offset = len(MAGIC) + 4
    salt = blob[offset : offset + SALT_LEN]
    nonce = blob[offset + SALT_LEN : offset + SALT_LEN + NONCE_LEN]
    header = blob[:header_len]
    ciphertext = blob[header_len:]

    key = _derive_key(passphrase, salt, iterations)
    try:
        return AESGCM(key).decrypt(nonce, ciphertext, header)
    except InvalidTag as exc:
        raise BackupError("Decryption failed: invalid passphrase or tampered archive.") from exc


def verify_backup(archive_path: Path, passphrase: str) -> dict[str, Any]:
    plaintext = _decrypt_archive(archive_path, passphrase)
    with tarfile.open(fileobj=io.BytesIO(plaintext), mode="r:gz") as tf:
        members = {m.name: m for m in tf.getmembers()}
        if "manifest.json" not in members:
            raise BackupError("Encrypted payload is missing manifest.json.")
        manifest_fh = tf.extractfile(members["manifest.json"])
        if manifest_fh is None:
            raise BackupError("Unable to read manifest.json from payload.")
        manifest = json.loads(manifest_fh.read().decode("utf-8"))

        files = manifest.get("files", [])
        if not isinstance(files, list):
            raise BackupError("Invalid manifest file list.")

        for entry in files:
            rel = str(entry["path"])
            _validate_rel_posix_path(rel)
            member_name = f"files/{rel}"
            member = members.get(member_name)
            if member is None or not member.isfile():
                raise BackupError(f"Missing or non-regular tar member: {member_name}")
            fh = tf.extractfile(member)
            if fh is None:
                raise BackupError(f"Could not read tar member: {member_name}")
            data = fh.read()
            if len(data) != int(entry["size"]):
                raise BackupError(f"Size mismatch for {rel}: expected {entry['size']}, got {len(data)}")
            actual_hash = _sha256_bytes(data)
            if actual_hash != entry["sha256"]:
                raise BackupError(f"SHA-256 mismatch for {rel}: expected {entry['sha256']}, got {actual_hash}")

    return {
        "valid": True,
        "archive": str(archive_path.resolve()),
        "created_utc": manifest.get("created_utc"),
        "file_count": manifest.get("file_count", 0),
        "total_bytes": manifest.get("total_bytes", 0),
    }


def restore_backup(
    archive_path: Path,
    target_dir: Path,
    passphrase: str,
    *,
    overwrite: bool = False,
) -> dict[str, Any]:
    plaintext = _decrypt_archive(archive_path, passphrase)
    dest_root = target_dir.resolve()
    if dest_root.exists() and any(dest_root.iterdir()) and not overwrite:
        raise BackupError(f"Target directory {dest_root} is not empty (pass --overwrite to allow).")
    dest_root.mkdir(parents=True, exist_ok=True)

    restored_count = 0
    with tarfile.open(fileobj=io.BytesIO(plaintext), mode="r:gz") as tf:
        members = {m.name: m for m in tf.getmembers()}
        manifest_member = members.get("manifest.json")
        if manifest_member is None:
            raise BackupError("Encrypted payload is missing manifest.json.")
        manifest_fh = tf.extractfile(manifest_member)
        if manifest_fh is None:
            raise BackupError("Unable to read manifest.json.")
        manifest = json.loads(manifest_fh.read().decode("utf-8"))

        for member in tf.getmembers():
            if not member.isfile():
                raise BackupError(f"Refusing non-regular tar entry: {member.name}")

        for entry in manifest.get("files", []):
            rel = str(entry["path"])
            safe_rel = _validate_rel_posix_path(rel)
            member = members.get(f"files/{rel}")
            if member is None or not member.isfile():
                raise BackupError(f"Missing payload member for {rel}")
            fh = tf.extractfile(member)
            if fh is None:
                raise BackupError(f"Cannot extract {rel}")
            data = fh.read()
            if len(data) != int(entry["size"]) or _sha256_bytes(data) != entry["sha256"]:
                raise BackupError(f"Integrity verification failed for {rel}")

            out_path = (dest_root / Path(*safe_rel.parts)).resolve()
            if dest_root not in out_path.parents:
                raise BackupError(f"Resolved output path escapes target root: {out_path}")
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(data)
            restored_count += 1

    return {
        "restored": True,
        "target_dir": str(dest_root),
        "restored_files": restored_count,
        "created_utc": manifest.get("created_utc"),
    }


def _resolve_passphrase(env_name: str, passphrase_file: Path | None) -> str:
    if passphrase_file is not None:
        return passphrase_file.read_text(encoding="utf-8").strip()
    val = os.environ.get(env_name, "").strip()
    if not val:
        raise BackupError(
            f"Passphrase environment variable {env_name!r} is not set (or pass --passphrase-file)."
        )
    return val


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="DeepPanda encrypted ai_data backup & restore utility.")
    sub = parser.add_subparsers(dest="command", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--passphrase-env",
        default="DEEPPANDA_BACKUP_PASSPHRASE",
        help="Environment variable holding the encryption passphrase.",
    )
    common.add_argument(
        "--passphrase-file",
        type=Path,
        default=None,
        help="Optional path to a file containing the passphrase.",
    )

    p_backup = sub.add_parser("backup", parents=[common], help="Create encrypted .dpbak snapshot.")
    p_backup.add_argument("--source", type=Path, default=Path("data"), help="Source data directory.")
    p_backup.add_argument("--output-dir", type=Path, default=Path("backups"), help="Output backup directory.")
    p_backup.add_argument("--keep", type=int, default=7, help="Number of recent backups to retain (0=unlimited).")

    p_verify = sub.add_parser("verify", parents=[common], help="Verify outer SHA-256, AES-GCM tag, and manifest.")
    p_verify.add_argument("--archive", type=Path, required=True, help="Path to .dpbak archive.")

    p_restore = sub.add_parser("restore", parents=[common], help="Decrypt, verify, and restore .dpbak archive.")
    p_restore.add_argument("--archive", type=Path, required=True, help="Path to .dpbak archive.")
    p_restore.add_argument("--target", type=Path, required=True, help="Destination directory.")
    p_restore.add_argument("--overwrite", action="store_true", help="Allow restoring into non-empty directory.")

    args = parser.parse_args(argv)
    try:
        passphrase = _resolve_passphrase(args.passphrase_env, args.passphrase_file)
        if args.command == "backup":
            result = create_backup(args.source, args.output_dir, passphrase, keep=args.keep)
        elif args.command == "verify":
            result = verify_backup(args.archive, passphrase)
        else:
            result = restore_backup(args.archive, args.target, passphrase, overwrite=args.overwrite)
    except BackupError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}), file=sys.stderr)
        return 1

    print(json.dumps({"ok": True, **result}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
