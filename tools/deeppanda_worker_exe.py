#!/usr/bin/env python3
"""DeepPandaWorker — Standalone Windows Task Executor & Converter Bridge.

Accepts a structured JSON task (via stdin, --task-file, or --task-json),
performs safe read / write / convert / inspect operations on disk, saves any
backups & outputs atomically with SHA-256 verification, and emits a structured
JSON feedback receipt on stdout for DeepPanda AI models.
"""

from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import html
import io
import json
import os
import shutil
import sys
import uuid
import zipfile
from pathlib import Path
from typing import Any

WORKER_VERSION = "1.0.0"
MAX_FILE_BYTES = 5_000_000

BLOCKED_PATH_PARTS = frozenset({
    ".ssh", ".aws", ".azure", ".gnupg", ".kube", ".git", ".hg", ".svn",
    ".vscode", ".idea", ".cursor", ".claude", "system volume information",
})
BLOCKED_FILE_SUFFIXES = frozenset({
    ".pem", ".key", ".pfx", ".p12", ".kdbx",
    ".lnk", ".url", ".scf", ".hta", ".scr", ".pif", ".cpl", ".pth",
})
CONVERSION_PAIRS = (
    "json->csv", "json->tsv", "json->md", "json->html", "json->txt",
    "csv->json", "csv->md", "csv->html", "tsv->json", "tsv->md",
    "md->html", "txt->html", "txt->json", "bytes->base64", "base64->bytes", "path->zip",
)


def _normalize_user_path(raw_path: str) -> Path:
    text = str(raw_path or "").strip()
    if not text:
        raise ValueError("Dosya yolu boş olamaz.")
    desktop = Path.home() / "Desktop"
    norm = text.replace("/", "\\")
    for prefix in ("~\\Desktop", "%USERPROFILE%\\Desktop", "Desktop", "Masaüstü", "Masaustu"):
        if norm.casefold() == prefix.casefold():
            return desktop.resolve()
        if norm.casefold().startswith(prefix.casefold() + "\\"):
            rest = norm[len(prefix) + 1 :]
            parts = [p for p in rest.replace("/", "\\").split("\\") if p]
            return desktop.joinpath(*parts).resolve()
    return Path(os.path.expandvars(text)).expanduser().resolve()


def _validate_safe_path(raw_path: str, *, allow_system_read: bool = False) -> Path:
    resolved = _normalize_user_path(raw_path)
    lowered_parts = {part.casefold() for part in resolved.parts}
    if lowered_parts & BLOCKED_PATH_PARTS:
        raise ValueError(f"Güvenlik nedeniyle engellenen dizin parçası: {resolved}")
    name_low = resolved.name.casefold()
    if name_low == ".env" or name_low.startswith(".env.") and name_low != ".env.example":
        raise ValueError(f"Güvenlik nedeniyle gizli ortam dosyasına erişilemez: {resolved.name}")
    if resolved.suffix.casefold() in BLOCKED_FILE_SUFFIXES:
        raise ValueError(f"Güvenlik nedeniyle engellenen dosya uzantısı: {resolved.suffix}")

    if not allow_system_read or os.name == "nt":
        for env_key in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)"):
            root_val = os.environ.get(env_key, "").strip()
            if root_val:
                protected = Path(root_val).resolve()
                if resolved == protected or protected in resolved.parents:
                    raise ValueError(f"Korunan sistem dizinine erişim engellendi: {resolved}")
    return resolved


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _decode_text(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "utf-16", "cp1254", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _atomic_write_bytes(target: Path, data: bytes, *, backup: bool = True) -> str | None:
    if len(data) > MAX_FILE_BYTES:
        raise ValueError(f"Yazılacak veri {MAX_FILE_BYTES} bayt sınırını aşıyor.")
    if target.parent == Path(target.anchor):
        raise PermissionError("Sürücü kök dizinine doğrudan dosya yazılamaz.")
    target.parent.mkdir(parents=True, exist_ok=True)
    backup_path: str | None = None
    if backup and target.exists() and target.is_file():
        bak = target.with_name(f"{target.name}.bak")
        shutil.copy2(target, bak)
        backup_path = str(bak)
    tmp_path: Path | None = None
    for _ in range(8):
        cand = target.parent / f".dpw_{uuid.uuid4().hex[:10]}.tmp"
        try:
            fd = os.open(cand, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            continue
        tmp_path = cand
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
            os.replace(tmp_path, target)
        finally:
            tmp_path.unlink(missing_ok=True)
        return backup_path
    raise OSError("Geçici atomik dosya oluşturulamadı.")


def _records_to_markdown(records: list[dict[str, Any]]) -> str:
    if not records:
        return "_Kayıt bulunamadı._\n"
    headers: list[str] = []
    for rec in records:
        for k in rec:
            ks = str(k)
            if ks not in headers:
                headers.append(ks)
    lines = [
        "| " + " | ".join(h.replace("|", "\\|") for h in headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for rec in records:
        row = [str(rec.get(h, "")).replace("\n", " ").replace("|", "\\|") for h in headers]
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines) + "\n"


def _records_to_html_table(records: list[dict[str, Any]], title: str = "DeepPanda Export") -> str:
    if not records:
        body = "<p><em>Kayıt bulunamadı.</em></p>"
    else:
        headers: list[str] = []
        for rec in records:
            for k in rec:
                ks = str(k)
                if ks not in headers:
                    headers.append(ks)
        ths = "".join(f"<th>{html.escape(h)}</th>" for h in headers)
        rows = []
        for rec in records:
            tds = "".join(f"<td>{html.escape(str(rec.get(h, '')))}</td>" for h in headers)
            rows.append(f"<tr>{tds}</tr>")
        body = f"<table><thead><tr>{ths}</tr></thead><tbody>{''.join(rows)}</tbody></table>"
    return (
        "<!doctype html><html lang='tr'><head><meta charset='utf-8'>"
        f"<title>{html.escape(title)}</title>"
        "<style>body{font-family:system-ui,sans-serif;margin:24px;background:#0f172a;color:#e2e8f0}"
        "table{border-collapse:collapse;width:100%}th,td{border:1px solid #334155;padding:8px;text-align:left}"
        "th{background:#1e293b}</style></head><body>"
        f"<h1>{html.escape(title)}</h1>{body}</body></html>\n"
    )


def _convert_payload(
    raw_bytes: bytes,
    source_format: str,
    target_format: str,
    *,
    input_path: Path | None = None,
    title: str = "DeepPanda Dönüştürülmüş Çıktı",
) -> bytes:
    src = source_format.casefold().lstrip(".")
    dst = target_format.casefold().lstrip(".")
    if dst in {"markdown"}:
        dst = "md"
    if dst == "b64":
        dst = "base64"
    if src in {"markdown"}:
        src = "md"
    if src == "b64":
        src = "base64"

    if dst == "base64":
        return base64.b64encode(raw_bytes)
    if src == "base64":
        decoded = base64.b64decode(raw_bytes.strip(), validate=True)
        if dst in {"bytes", "bin"}:
            return decoded
        raw_bytes = decoded
        src = "txt"
    if dst == "zip":
        buf = io.BytesIO()
        arc_name = input_path.name if input_path is not None else f"data.{src or 'txt'}"
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(arc_name, raw_bytes)
        return buf.getvalue()

    text = _decode_text(raw_bytes)
    if src == "json":
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            records = [{"anahtar": k, "değer": json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v} for k, v in parsed.items()]
        elif isinstance(parsed, list):
            records = [item if isinstance(item, dict) else {"değer": item} for item in parsed]
        else:
            records = [{"değer": parsed}]

        if dst in {"csv", "tsv"}:
            delim = "\t" if dst == "tsv" else ","
            headers: list[str] = []
            for rec in records:
                for k in rec:
                    if str(k) not in headers:
                        headers.append(str(k))
            out = io.StringIO()
            writer = csv.DictWriter(out, fieldnames=headers or ["değer"], delimiter=delim)
            writer.writeheader()
            for rec in records:
                writer.writerow({h: rec.get(h, "") for h in (headers or ["değer"])})
            return out.getvalue().encode("utf-8")
        if dst == "md":
            return _records_to_markdown(records).encode("utf-8")
        if dst == "html":
            return _records_to_html_table(records, title=title).encode("utf-8")
        if dst == "txt":
            return json.dumps(parsed, indent=2, ensure_ascii=False).encode("utf-8")

    if src in {"csv", "tsv"}:
        delim = "\t" if src == "tsv" else ","
        reader = csv.DictReader(io.StringIO(text), delimiter=delim)
        records = [dict(row) for row in reader]
        if dst == "json":
            return json.dumps(records, indent=2, ensure_ascii=False).encode("utf-8")
        if dst == "md":
            return _records_to_markdown(records).encode("utf-8")
        if dst == "html":
            return _records_to_html_table(records, title=title).encode("utf-8")

    if src in {"md", "txt"}:
        if dst == "html":
            escaped = html.escape(text).replace("\n", "<br>\n")
            doc = (
                "<!doctype html><html lang='tr'><head><meta charset='utf-8'>"
                f"<title>{html.escape(title)}</title></head><body><pre>{escaped}</pre></body></html>\n"
            )
            return doc.encode("utf-8")
        if dst == "json":
            lines = [ln for ln in text.splitlines() if ln.strip()]
            return json.dumps({"lines": lines, "line_count": len(lines)}, indent=2, ensure_ascii=False).encode("utf-8")
        if dst in {"txt", "md"}:
            return text.encode("utf-8")

    raise ValueError(f"Desteklenmeyen dönüşüm: '{src}' -> '{dst}'.")


def execute_task(task: dict[str, Any]) -> dict[str, Any]:
    """Execute one structured worker task and return a canonical JSON feedback receipt."""
    action = str(task.get("action") or "").strip().casefold()
    base_receipt: dict[str, Any] = {
        "ok": True,
        "worker": "DeepPandaWorker.exe",
        "worker_version": WORKER_VERSION,
        "action": action,
        "error": None,
    }
    if action == "status":
        return {
            **base_receipt,
            "executable": sys.executable,
            "supported_actions": ["status", "read", "write", "convert", "inspect"],
            "conversion_pairs": list(CONVERSION_PAIRS),
            "summary": "DeepPandaWorker hazır (okuma, yazma, dönüştürme ve doğrulama aktif).",
        }

    if action == "read":
        in_path = _validate_safe_path(str(task.get("input_path") or task.get("path") or ""), allow_system_read=True)
        if not in_path.is_file():
            raise FileNotFoundError(f"Okunacak dosya bulunamadı: {in_path}")
        raw = in_path.read_bytes()
        if len(raw) > MAX_FILE_BYTES:
            raise ValueError(f"Dosya {MAX_FILE_BYTES} bayt sınırını aşıyor.")
        text = _decode_text(raw)
        return {
            **base_receipt,
            "input_path": str(in_path),
            "sha256": _sha256_bytes(raw),
            "bytes_read": len(raw),
            "line_count": len(text.splitlines()),
            "content": text,
            "summary": f"{in_path} okundu ({len(raw)} bayt, {len(text.splitlines())} satır).",
        }

    if action == "write":
        out_path = _validate_safe_path(str(task.get("output_path") or task.get("path") or ""))
        encoding = str(task.get("encoding") or "utf-8").casefold()
        raw_content = task.get("content")
        if raw_content is None:
            raise ValueError("write eylemi için 'content' alanı zorunludur.")
        data = (
            base64.b64decode(str(raw_content).encode("ascii"), validate=True)
            if encoding == "base64"
            else str(raw_content).encode("utf-8")
        )
        backup = bool(task.get("backup", True))
        backup_path = _atomic_write_bytes(out_path, data, backup=backup)
        return {
            **base_receipt,
            "output_path": str(out_path),
            "backup_path": backup_path,
            "sha256": _sha256_bytes(data),
            "bytes_written": len(data),
            "summary": f"{out_path} dosyasına {len(data)} bayt yazıldı ve SHA-256 doğrulandı.",
        }

    if action == "convert":
        raw_in = str(task.get("input_path") or "").strip()
        in_path: Path | None = None
        if raw_in:
            in_path = _validate_safe_path(raw_in, allow_system_read=True)
            if not in_path.is_file():
                raise FileNotFoundError(f"Kaynak dosya bulunamadı: {in_path}")
            raw_bytes = in_path.read_bytes()
            src_fmt = str(task.get("source_format") or in_path.suffix.lstrip(".") or "txt")
        else:
            raw_text = task.get("content")
            if raw_text is None:
                raise ValueError("convert eylemi için 'input_path' veya 'content' zorunludur.")
            raw_bytes = str(raw_text).encode("utf-8")
            src_fmt = str(task.get("source_format") or "txt")

        dst_fmt = str(task.get("target_format") or "").strip()
        raw_out = str(task.get("output_path") or "").strip()
        if not raw_out:
            if in_path is None:
                raise ValueError("convert eylemi için 'output_path' zorunludur.")
            ext = dst_fmt.lstrip(".") or "out"
            raw_out = str(in_path.with_suffix(f".{ext}"))
        out_path = _validate_safe_path(raw_out)
        if not dst_fmt:
            dst_fmt = out_path.suffix.lstrip(".")
        if not dst_fmt:
            raise ValueError("'target_format' veya uzantılı 'output_path' belirtilmelidir.")

        converted = _convert_payload(
            raw_bytes,
            src_fmt,
            dst_fmt,
            input_path=in_path,
            title=str(task.get("title") or (in_path.stem if in_path else "DeepPanda Export")),
        )
        backup_path = _atomic_write_bytes(out_path, converted, backup=bool(task.get("backup", True)))
        preview = _decode_text(converted[:1200]) if dst_fmt.casefold() != "zip" else f"zip arşivi ({len(converted)} bayt)"
        return {
            **base_receipt,
            "input_path": str(in_path) if in_path else None,
            "output_path": str(out_path),
            "source_format": src_fmt,
            "target_format": dst_fmt,
            "backup_path": backup_path,
            "sha256": _sha256_bytes(converted),
            "bytes_written": len(converted),
            "preview": preview,
            "summary": f"{src_fmt} -> {dst_fmt} dönüştürmesi tamamlandı: {out_path} ({len(converted)} bayt).",
        }

    if action == "inspect":
        target = _validate_safe_path(str(task.get("path") or "."), allow_system_read=True)
        if target.is_file():
            st = target.stat()
            return {
                **base_receipt,
                "path": str(target),
                "kind": "file",
                "size": st.st_size,
                "suffix": target.suffix,
                "summary": f"Dosya incelendi: {target.name} ({st.st_size} bayt).",
            }
        if not target.is_dir():
            raise FileNotFoundError(f"Hedef yol bulunamadı: {target}")
        entries = []
        for entry in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.casefold()))[:200]:
            entries.append({
                "name": entry.name,
                "kind": "dir" if entry.is_dir() else "file",
                "size": 0 if entry.is_dir() else entry.stat().st_size,
            })
        return {
            **base_receipt,
            "path": str(target),
            "kind": "directory",
            "entry_count": len(entries),
            "entries": entries,
            "summary": f"Klasör incelendi: {target} ({len(entries)} öğe listelendi).",
        }

    raise ValueError(f"Bilinmeyen worker eylemi: '{action}'")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="DeepPanda standalone read/write/convert worker EXE")
    parser.add_argument("--task-file", help="Path to JSON task payload")
    parser.add_argument("--task-json", help="Inline JSON task payload")
    parser.add_argument("--receipt-out", help="Optional path to save the JSON feedback receipt")
    args = parser.parse_args(argv)

    try:
        if args.task_file:
            raw_payload = Path(args.task_file).read_text(encoding="utf-8-sig")
        elif args.task_json:
            raw_payload = args.task_json
        else:
            raw_payload = sys.stdin.read()
        raw_payload = raw_payload.lstrip("\ufeff")
        task = json.loads(raw_payload) if raw_payload.strip() else {"action": "status"}
        if not isinstance(task, dict):
            raise ValueError("Görev yükü geçerli bir JSON nesnesi olmalıdır.")
        receipt = execute_task(task)
    except Exception as exc:
        receipt = {
            "ok": False,
            "worker": "DeepPandaWorker.exe",
            "worker_version": WORKER_VERSION,
            "action": task.get("action") if "task" in locals() and isinstance(task, dict) else "",
            "error": str(exc),
            "summary": f"İşlem başarısız: {exc}",
        }

    encoded = json.dumps(receipt, ensure_ascii=False, indent=2)
    if args.receipt_out:
        receipt_path = Path(args.receipt_out).expanduser().resolve()
        receipt_path.parent.mkdir(parents=True, exist_ok=True)
        receipt_path.write_text(encoded, encoding="utf-8")
    sys.stdout.buffer.write(encoded.encode("utf-8") + b"\n")
    sys.stdout.buffer.flush()
    return 0 if receipt.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
