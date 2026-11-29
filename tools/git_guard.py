"""Git pre-commit & CI repository hygiene guard for DeepPanda AI Next.

Blocks accidental commits containing:
1. Forbidden secret/state files (.env*, *.pem, *.key, *private_key*, settings.ini, etc.)
2. Oversized binaries or archives (> 10 MiB by default)
3. Leaked credentials/tokens (GitHub PATs, OpenAI/Anthropic keys, Google AIza keys, AWS keys, PEM private keys)
4. Python AST syntax errors, misplaced `from __future__ import` statements, or non-empty `backend/app/plugins/__init__.py`
5. Ruff lint errors (`F,E9,B`) on staged `.py` files (when `--staged` is active and ruff is available)
"""

from __future__ import annotations

import argparse
import ast
from dataclasses import dataclass
from pathlib import PurePosixPath
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
from typing import Iterable, Sequence

DEFAULT_MAX_BYTES = 10 * 1024 * 1024  # 10 MiB

FORBIDDEN_FILENAME_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("dotenv secret file", re.compile(r"^\.env(?:\..+)?$", re.IGNORECASE)),
    ("private key file", re.compile(r"(?:^|[_.-])private_key|(?:^|\.)(?:pem|key|pfx|p12)$", re.IGNORECASE)),
    ("runtime settings file", re.compile(r"^(?:settings\.ini|license\.json|trial_state\.json)$", re.IGNORECASE)),
)

ALLOWED_EXAMPLE_SUFFIXES = (".example", ".sample", ".template")

SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("GitHub Personal Access Token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,255}\b")),
    ("GitHub Fine-Grained PAT", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{50,255}\b")),
    ("OpenAI API Key", re.compile(r"\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{36,255}\b")),
    ("Anthropic API Key", re.compile(r"\bsk-ant-api\d{2}-[A-Za-z0-9_-]{40,255}\b")),
    ("Google API Key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("AWS Access Key ID", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Slack Token", re.compile(r"\bxox[baprs]-[0-9]{10,13}-[0-9]{10,13}-[A-Za-z0-9]{24,64}\b")),
    (
        "PEM Private Key Block",
        re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |ENCRYPTED )?PRIVATE KEY-----"),
    ),
)

SKIP_SECRET_SCAN_EXTENSIONS = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".ico",
        ".webp",
        ".woff",
        ".woff2",
        ".ttf",
        ".pdf",
        ".zip",
        ".gz",
        ".nupkg",
        ".exe",
        ".dll",
        ".pyd",
        ".so",
        ".db",
        ".sqlite",
        ".sqlite3",
    }
)

INLINE_ALLOW_MARKER = "git-guard: allow-secret"


@dataclass(frozen=True)
class GuardViolation:
    rel_path: str
    category: str
    detail: str
    line: int | None = None

    def format(self) -> str:
        loc = f"{self.rel_path}:{self.line}" if self.line else self.rel_path
        return f"[{self.category}] {loc} -> {self.detail}"


def _run_git(repo_root: Path, args: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def list_staged_files(repo_root: Path) -> list[str]:
    proc = _run_git(repo_root, ["diff", "--cached", "--name-only", "-z", "--diff-filter=ACMR"])
    if proc.returncode != 0:
        raise RuntimeError(f"git diff --cached failed: {proc.stderr.strip()}")
    return [entry for entry in proc.stdout.split("\0") if entry]


def list_tracked_files(repo_root: Path) -> list[str]:
    proc = _run_git(repo_root, ["ls-files", "-z"])
    if proc.returncode != 0:
        raise RuntimeError(f"git ls-files failed: {proc.stderr.strip()}")
    return [entry for entry in proc.stdout.split("\0") if entry]


def is_forbidden_filename(rel_path: str) -> str | None:
    posix = PurePosixPath(rel_path.replace("\\", "/"))
    name = posix.name
    lower_name = name.lower()
    if lower_name.endswith(ALLOWED_EXAMPLE_SUFFIXES):
        return None
    for label, pattern in FORBIDDEN_FILENAME_PATTERNS:
        if pattern.search(name):
            return label
    return None


def _is_test_fixture_path(rel_path: str) -> bool:
    norm = rel_path.replace("\\", "/").lower()
    parts = norm.split("/")
    return "tests" in parts or Path(norm).name.startswith("test_")


def scan_text_for_secrets(rel_path: str, text: str) -> list[GuardViolation]:
    violations: list[GuardViolation] = []
    is_test = _is_test_fixture_path(rel_path)
    for lineno, line in enumerate(text.splitlines(), start=1):
        if INLINE_ALLOW_MARKER in line:
            continue
        for label, pattern in SECRET_PATTERNS:
            if is_test and label == "PEM Private Key Block":
                continue
            match = pattern.search(line)
            if match:
                token = match.group(0)
                redacted = token[:8] + "..." + token[-4:] if len(token) > 14 else token[:6] + "..."
                violations.append(
                    GuardViolation(
                        rel_path=rel_path,
                        category="SECRET",
                        detail=f"Detected {label} ({redacted})",
                        line=lineno,
                    )
                )
    return violations


def check_python_ast_and_hygiene(rel_path: str, source: str) -> list[GuardViolation]:
    violations: list[GuardViolation] = []
    norm = rel_path.replace("\\", "/")
    try:
        tree = ast.parse(source, filename=rel_path)
    except SyntaxError as exc:
        violations.append(
            GuardViolation(
                rel_path=rel_path,
                category="PYTHON_AST",
                detail=f"SyntaxError: {exc.msg}",
                line=exc.lineno or 1,
            )
        )
        return violations

    # Verify `from __future__ import ...` only appears before any non-docstring top-level statement
    seen_non_future_stmt = False
    for idx, stmt in enumerate(tree.body):
        if (
            idx == 0
            and isinstance(stmt, ast.Expr)
            and isinstance(stmt.value, ast.Constant)
            and isinstance(stmt.value.value, str)
        ):
            continue
        if isinstance(stmt, ast.ImportFrom) and stmt.module == "__future__":
            if seen_non_future_stmt:
                violations.append(
                    GuardViolation(
                        rel_path=rel_path,
                        category="PYTHON_FUTURE",
                        detail="`from __future__ import` must appear at top of module",
                        line=stmt.lineno,
                    )
                )
        else:
            seen_non_future_stmt = True

    # Guard `backend/app/plugins/__init__.py` from eager side-effect plugin imports
    if norm == "backend/app/plugins/__init__.py":
        for stmt in tree.body:
            if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str):
                continue
            if isinstance(stmt, ast.ImportFrom) and stmt.module in {"__future__", "app.plugins.gateway"}:
                continue
            if isinstance(stmt, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "__all__" for t in stmt.targets
            ):
                continue
            violations.append(
                GuardViolation(
                    rel_path=rel_path,
                    category="PLUGIN_INIT",
                    detail="backend/app/plugins/__init__.py must remain side-effect free (only PluginGateway export allowed)",
                    line=getattr(stmt, "lineno", 1),
                )
            )
    return violations


def _find_ruff_binary(repo_root: Path) -> str | None:
    candidates = [
        repo_root / ".venv" / "Scripts" / "ruff.exe",
        repo_root / ".venv" / "bin" / "ruff",
    ]
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    return shutil.which("ruff")


def run_ruff_on_files(repo_root: Path, py_rel_paths: Sequence[str]) -> list[GuardViolation]:
    if not py_rel_paths:
        return []
    filtered = [
        p
        for p in py_rel_paths
        if not p.replace("\\", "/").startswith(("tools/node_modules/", ".venv/", "runtimes/"))
    ]
    if not filtered:
        return []
    ruff_bin = _find_ruff_binary(repo_root)
    if not ruff_bin:
        return []
    proc = subprocess.run(
        [ruff_bin, "check", "--select", "F,E9,B", "--output-format", "concise", *filtered],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode == 0:
        return []
    violations: list[GuardViolation] = []
    for raw in proc.stdout.splitlines():
        line = raw.strip()
        if not line:
            continue
        violations.append(
            GuardViolation(
                rel_path=filtered[0] if len(filtered) == 1 else "ruff",
                category="RUFF",
                detail=line,
            )
        )
    return violations


def inspect_paths(
    repo_root: Path,
    rel_paths: Iterable[str],
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
    run_ruff: bool = False,
) -> list[GuardViolation]:
    violations: list[GuardViolation] = []
    py_files: list[str] = []

    for rel_path in rel_paths:
        norm = rel_path.replace("\\", "/")
        full_path = repo_root / norm
        if not full_path.exists() or not full_path.is_file():
            continue

        forbidden_reason = is_forbidden_filename(norm)
        if forbidden_reason:
            violations.append(
                GuardViolation(
                    rel_path=norm,
                    category="FORBIDDEN_FILE",
                    detail=f"Refusing to commit {forbidden_reason}",
                )
            )
            continue

        size = full_path.stat().st_size
        if size > max_bytes:
            mb = size / (1024 * 1024)
            limit_mb = max_bytes / (1024 * 1024)
            violations.append(
                GuardViolation(
                    rel_path=norm,
                    category="LARGE_FILE",
                    detail=f"File size {mb:.2f} MiB exceeds limit of {limit_mb:.2f} MiB",
                )
            )
            continue

        suffix = full_path.suffix.lower()
        if suffix not in SKIP_SECRET_SCAN_EXTENSIONS:
            try:
                raw_bytes = full_path.read_bytes()
            except OSError as exc:
                violations.append(
                    GuardViolation(rel_path=norm, category="IO_ERROR", detail=str(exc))
                )
                continue
            if b"\x00" not in raw_bytes[:8192]:
                text = raw_bytes.decode("utf-8", errors="replace")
                violations.extend(scan_text_for_secrets(norm, text))
                if suffix == ".py":
                    violations.extend(check_python_ast_and_hygiene(norm, text))
                    py_files.append(norm)

    if run_ruff and py_files:
        violations.extend(run_ruff_on_files(repo_root, py_files))

    return violations


PRE_COMMIT_HOOK_SCRIPT = """#!/bin/sh
# Managed by DeepPanda tools/git_guard.py
set -e
REPO_ROOT="$(git rev-parse --show-toplevel)"
if [ -x "$REPO_ROOT/.venv/Scripts/python.exe" ]; then
  exec "$REPO_ROOT/.venv/Scripts/python.exe" "$REPO_ROOT/tools/git_guard.py" --staged
elif [ -x "$REPO_ROOT/.venv/bin/python" ]; then
  exec "$REPO_ROOT/.venv/bin/python" "$REPO_ROOT/tools/git_guard.py" --staged
else
  exec python3 "$REPO_ROOT/tools/git_guard.py" --staged
fi
"""


def install_pre_commit_hook(repo_root: Path) -> Path:
    git_dir = repo_root / ".git"
    if not git_dir.is_dir():
        raise RuntimeError(f"Not a git repository root: {repo_root}")
    hooks_dir = git_dir / "hooks"
    hooks_dir.mkdir(parents=True, exist_ok=True)
    hook_path = hooks_dir / "pre-commit"
    hook_path.write_text(PRE_COMMIT_HOOK_SCRIPT.replace("\r\n", "\n"), encoding="utf-8", newline="\n")
    current_mode = hook_path.stat().st_mode
    hook_path.chmod(current_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return hook_path


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="DeepPanda Git secret, size, and AST guard.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--staged", action="store_true", help="Check staged files (default for pre-commit).")
    mode.add_argument("--check-repo", action="store_true", help="Check all git-tracked files in the repository.")
    mode.add_argument("--install-hook", action="store_true", help="Install .git/hooks/pre-commit hook.")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1], help="Repository root path.")
    parser.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES, help="Max allowed file size in bytes.")
    parser.add_argument("--no-ruff", action="store_true", help="Skip Ruff lint check on staged Python files.")
    args = parser.parse_args(argv)

    repo_root = args.root.resolve()
    if args.install_hook:
        hook_path = install_pre_commit_hook(repo_root)
        print(f"[git_guard] Installed pre-commit hook: {hook_path}")
        return 0

    if args.check_repo:
        targets = list_tracked_files(repo_root)
        run_ruff = False
    else:
        targets = list_staged_files(repo_root)
        run_ruff = not args.no_ruff

    if not targets:
        print("[git_guard] OK (0 files to inspect).")
        return 0

    violations = inspect_paths(repo_root, targets, max_bytes=args.max_bytes, run_ruff=run_ruff)
    if violations:
        print(f"[git_guard] BLOCKED — {len(violations)} policy violation(s) detected:", file=sys.stderr)
        for item in violations:
            print(f"  - {item.format()}", file=sys.stderr)
        return 1

    print(f"[git_guard] OK ({len(targets)} file(s) passed secret, size, and AST checks).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
