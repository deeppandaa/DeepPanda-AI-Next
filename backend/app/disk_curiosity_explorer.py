"""DeepPanda Curiosity-Driven Disk Explorer (`DiskCuriosityExplorer`).

Autonomously explores configured drives/directories (such as `F:\\`) in safe, bounded
batches ranked by a structural **Curiosity Score**, extracting:
- Compact, self-contained Python functions/dataclasses -> rewritten into `DP-PureCode`
- Architectural Markdown blueprints (`.md`) -> distilled into `<TASK=PLAN>` summaries
- Executables (`.exe`) & local model manifests (`Modelfile*`) -> static tech-stack lessons

Strict Security & Vault Boundaries:
- Never enters `$RECYCLE.BIN`, `System Volume Information`, `*License-Admin*`, `*Docker-Data*`,
  `license_admin`, `.git`, `.venv*`, `node_modules`, `runtimes`, `_tmp`, or `__pycache__`.
- Never reads `.env*`, `*secret*`, `*private_key*`, `*.pem`, `*.pfx`, `*.key`, or files containing
  API key / credential token patterns.
"""

from __future__ import annotations

import ast
import json
import os
import re
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.ai_radar_and_curiosity import inspect_pe_binary_static
from app.sovereign_cortex import (
    analyze_dp_code_signature,
    canonicalize_to_dp_purecode,
    record_self_reflection,
)

FORBIDDEN_DIR_NAMES = frozenset(
    {
        "$recycle.bin",
        "system volume information",
        "deeppanda-license-admin",
        "deeppanda-docker-data",
        "license_admin",
        ".git",
        ".venv",
        ".venv-native-brain",
        ".tools",
        "node_modules",
        "runtimes",
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        "_tmp",
        "_build",
        "_arsiv",
        "backups",
    }
)

FORBIDDEN_FILE_PATTERNS = re.compile(
    r"(?i)(^\.env|\.env$|secret|private_key|credentials|id_rsa|\.pem$|\.pfx$|\.key$|\.dpbak$|license\.json$|settings\.ini$|shopier\.json$|shopify\.json$|cloud-providers\.json$)"
)

SECRET_CONTENT_GUARD = re.compile(
    r"(?:sk-[A-Za-z0-9]{20,}|AIza[0-9A-Za-z\-_]{30,}|ghp_[A-Za-z0-9]{25,}|BEGIN\s+(?:RSA|OPENSSH|EC|PRIVATE)\s+KEY|VANA1\.[A-Za-z0-9_\-]{20,})"
)


def _is_safe_dir_name(name: str) -> bool:
    low = name.strip().lower()
    if not low or low in FORBIDDEN_DIR_NAMES:
        return False
    if low.startswith(".venv") or "license-admin" in low or "docker-data" in low:
        return False
    return True


def _is_safe_file(path: Path) -> bool:
    name = path.name
    if FORBIDDEN_FILE_PATTERNS.search(name):
        return False
    return True


def _extract_curious_python_units(code_text: str) -> tuple[float, list[dict[str, str]]]:
    """Score a Python module's structural curiosity and extract clean standalone functions/classes."""
    try:
        tree = ast.parse(code_text)
    except SyntaxError:
        return 0.0, []

    curiosity = 0.20
    units: list[dict[str, str]] = []
    lines = code_text.splitlines()

    # Collect top-level stdlib imports so extracted snippets remain valid AST
    stdlib_names = set(getattr(os.sys, "stdlib_module_names", ()))
    safe_imports: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            mods = [a.name.split(".")[0] for a in node.names]
            if all((not stdlib_names) or m in stdlib_names for m in mods):
                safe_imports.append(ast.unparse(node))
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            root_mod = node.module.split(".")[0]
            if root_mod != "__future__" and ((not stdlib_names) or root_mod in stdlib_names):
                safe_imports.append(ast.unparse(node))

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            start = getattr(node, "lineno", 0)
            end = getattr(node, "end_lineno", 0)
            span = end - start + 1
            if not (3 <= span <= 55):
                continue
            snippet = "\n".join(lines[start - 1 : end])
            doc = ast.get_docstring(node) or ""
            is_dataclass = any(
                "dataclass" in (ast.unparse(d) if hasattr(ast, "unparse") else "")
                for d in getattr(node, "decorator_list", [])
            )
            has_return_annot = getattr(node, "returns", None) is not None
            if is_dataclass:
                curiosity += 0.20
            if has_return_annot:
                curiosity += 0.15
            if isinstance(node, ast.AsyncFunctionDef):
                curiosity += 0.10
            if doc:
                curiosity += 0.10

            # Build standalone snippet with needed stdlib imports
            full_unit = ("\n".join(safe_imports[:8]) + "\n\n" + snippet).strip()
            units.append(
                {
                    "symbol": node.name,
                    "doc": doc.splitlines()[0][:100] if doc else "",
                    "code": full_unit,
                }
            )

    return round(min(1.0, curiosity), 3), units[:3]


def _extract_markdown_blueprint(md_text: str, stem: str) -> dict[str, str] | None:
    low_md = md_text[:1500].lower()
    if any(
        noise in low_md
        for noise in ("your identity", "your core mission", "agent personality", "system prompt:")
    ):
        return None
    headings: list[str] = []
    for raw in md_text.splitlines():
        s = raw.strip()
        if s.startswith(("# ", "## ", "### ")):
            clean_h = re.sub(r"^#+\s*", "", s).strip()
            if 4 <= len(clean_h) <= 90:
                headings.append(clean_h)
        if len(headings) >= 6:
            break
    if len(headings) < 2:
        return None
    numbered = "\n".join(f"{i + 1}. {h}" for i, h in enumerate(headings[:5]))
    return {
        "title": headings[0],
        "intent": f"{stem.replace('_', ' ').replace('-', ' ').lower()} mimari plani",
        "plan": numbered,
    }


class DiskCuriosityExplorer:
    """Incremental, privacy-guarded curiosity scanner for `F:\\` or custom roots."""

    def __init__(self, base_dir: Path | None = None) -> None:
        from app.data_paths import resolve_native_brain_dir

        self.base_dir = resolve_native_brain_dir(base_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.index_path = self.base_dir / "disk_curiosity_index.json"
        self.discoveries_path = self.base_dir / "disk_curiosity_discoveries.jsonl"
        self.telemetry_path = self.base_dir / "live_telemetry.jsonl"
        self._lock = threading.Lock()
        self._state = self._load_index()

    def _load_index(self) -> dict[str, Any]:
        default_roots = ["F:\\"] if Path("F:\\").exists() else [str(Path(__file__).resolve().parents[2])]
        defaults: dict[str, Any] = {
            "watch_roots": default_roots,
            "auto_explore_enabled": True,
            "explored_files": {},
            "total_lessons_learned": 0,
            "last_scan_utc": None,
        }
        if self.index_path.is_file():
            try:
                loaded = json.loads(self.index_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    defaults.update(loaded)
            except ValueError:
                pass
        return defaults

    def _save_index(self) -> None:
        tmp = self.index_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._state, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.index_path)

    def configure_roots(self, roots: list[str], auto_explore_enabled: bool = True) -> dict[str, Any]:
        valid_roots: list[str] = []
        for r in roots:
            cand = Path(str(r).strip())
            if cand.exists() and cand.is_dir():
                valid_roots.append(str(cand))
        if not valid_roots:
            raise ValueError("En az bir geçerli ve erişilebilir disk/klasör yolu belirtilmelidir.")
        with self._lock:
            self._state["watch_roots"] = valid_roots
            self._state["auto_explore_enabled"] = bool(auto_explore_enabled)
            self._save_index()
        return self.status()

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "watch_roots": list(self._state.get("watch_roots", [])),
                "auto_explore_enabled": bool(self._state.get("auto_explore_enabled", True)),
                "explored_files_count": len(self._state.get("explored_files", {})),
                "total_lessons_learned": int(self._state.get("total_lessons_learned", 0)),
                "last_scan_utc": self._state.get("last_scan_utc"),
            }

    def explore_batch(
        self,
        *,
        target_root: str | None = None,
        max_items_to_learn: int = 20,
        max_walk_files: int = 2500,
    ) -> dict[str, Any]:
        """Walk target drive/root safely, pick top curious unexplored items, and learn from them."""
        roots = (
            [Path(target_root)]
            if target_root and str(target_root).strip()
            else [Path(r) for r in self._state.get("watch_roots", [])]
        )
        cap_learn = max(1, min(int(max_items_to_learn), 80))
        cap_walk = max(50, min(int(max_walk_files), 15_000))

        candidates: list[tuple[float, Path, str, float]] = []
        walked = 0
        skipped_protected = 0

        with self._lock:
            explored_map: dict[str, float] = dict(self._state.get("explored_files", {}))

        for root in roots:
            if not root.exists():
                continue
            for current, dirs, files in os.walk(root, topdown=True):
                before_d = len(dirs)
                dirs[:] = [d for d in dirs if _is_safe_dir_name(d)]
                skipped_protected += before_d - len(dirs)

                for fname in files:
                    walked += 1
                    if walked > cap_walk:
                        break
                    fpath = Path(current) / fname
                    if not _is_safe_file(fpath):
                        skipped_protected += 1
                        continue
                    suffix = fpath.suffix.lower()
                    is_modelfile = fname.lower().startswith("modelfile")
                    if suffix not in {".py", ".md", ".exe"} and not is_modelfile:
                        continue
                    try:
                        st = fpath.stat()
                    except OSError:
                        continue
                    mtime = round(st.st_mtime, 2)
                    key = str(fpath)
                    if explored_map.get(key) == mtime:
                        continue

                    # Heuristic pre-score so most intriguing files are studied first
                    pre_score = 0.30
                    low_path = key.lower()
                    if suffix == ".py" and 50 <= st.st_size <= 90_000 and "test_" not in fname.lower():
                        pre_score = 0.85
                    elif is_modelfile:
                        pre_score = 0.80
                    elif suffix == ".md" and 200 <= st.st_size <= 80_000:
                        pre_score = 0.70
                    elif suffix == ".exe" and st.st_size <= 250 * 1024 * 1024:
                        pre_score = 0.75
                    else:
                        continue

                    if any(k in low_path for k in ("plugin", "agent", "brain", "cortex", "dynamic", "scada", "lora", "ollama")):
                        pre_score += 0.12

                    kind = "modelfile" if is_modelfile else suffix.lstrip(".")
                    candidates.append((round(min(1.0, pre_score), 3), fpath, kind, mtime))
                if walked > cap_walk:
                    break

        # Sort highest curiosity first!
        candidates.sort(key=lambda item: -item[0])

        learned_entries: list[dict[str, Any]] = []
        telemetry_rows: list[dict[str, Any]] = []
        now_iso = datetime.now(UTC).isoformat()

        for pre_score, fpath, kind, mtime in candidates:
            if len(learned_entries) >= cap_learn:
                break
            key = str(fpath)

            if kind == "py":
                try:
                    raw_py = fpath.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    explored_map[key] = mtime
                    continue
                if SECRET_CONTENT_GUARD.search(raw_py):
                    skipped_protected += 1
                    explored_map[key] = mtime
                    continue

                cur_score, units = _extract_curious_python_units(raw_py)
                explored_map[key] = mtime
                if not units:
                    continue

                unit = units[0]
                dp_code = canonicalize_to_dp_purecode(
                    unit["code"], task_hint=f"{fpath.stem}.{unit['symbol']}"
                )
                if dp_code and analyze_dp_code_signature(dp_code)["ast_valid"]:
                    intent = f"{fpath.stem.replace('_', ' ')} {unit['symbol'].replace('_', ' ')} modulu"
                    telemetry_rows.append(
                        {
                            "timestamp": now_iso,
                            "task": "PURECODE",
                            "source_provider": "disk_curiosity_explorer",
                            "source_file": key,
                            "prompt": f"<TASK=PURECODE> <INPUT> gorev={intent} <OUTPUT>",
                            "completion": dp_code.strip(),
                        }
                    )
                    learned_entries.append(
                        {
                            "kind": "python_purecode",
                            "file": key,
                            "symbol": unit["symbol"],
                            "curiosity_score": max(pre_score, cur_score),
                        }
                    )

            elif kind in {"md", "modelfile"}:
                try:
                    raw_txt = fpath.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    explored_map[key] = mtime
                    continue
                explored_map[key] = mtime
                if SECRET_CONTENT_GUARD.search(raw_txt):
                    skipped_protected += 1
                    continue

                if kind == "modelfile":
                    params = [
                        ln.strip()
                        for ln in raw_txt.splitlines()
                        if ln.strip().startswith(("FROM ", "PARAMETER "))
                    ]
                    if params:
                        telemetry_rows.append(
                            {
                                "timestamp": now_iso,
                                "task": "PLAN",
                                "source_provider": "disk_curiosity_explorer",
                                "source_file": key,
                                "prompt": f"<TASK=PLAN> <INPUT> gorev={fpath.name} yerel model profil yapilandirmasi <OUTPUT>",
                                "completion": "\n".join(f"{i + 1}. {p}" for i, p in enumerate(params[:6])),
                            }
                        )
                        learned_entries.append(
                            {
                                "kind": "ollama_modelfile",
                                "file": key,
                                "curiosity_score": pre_score,
                            }
                        )
                else:
                    bp = _extract_markdown_blueprint(raw_txt, fpath.stem)
                    if bp:
                        telemetry_rows.append(
                            {
                                "timestamp": now_iso,
                                "task": "PLAN",
                                "source_provider": "disk_curiosity_explorer",
                                "source_file": key,
                                "prompt": f"<TASK=PLAN> <INPUT> gorev={bp['intent']} <OUTPUT>",
                                "completion": bp["plan"],
                            }
                        )
                        learned_entries.append(
                            {
                                "kind": "markdown_architecture",
                                "file": key,
                                "title": bp["title"],
                                "curiosity_score": pre_score,
                            }
                        )

            elif kind == "exe":
                pe = inspect_pe_binary_static(fpath)
                explored_map[key] = mtime
                if pe.get("ok") and pe.get("is_pe"):
                    stack_str = ", ".join(pe.get("tech_stack", []))
                    telemetry_rows.append(
                        {
                            "timestamp": now_iso,
                            "task": "PLAN",
                            "source_provider": "disk_curiosity_explorer",
                            "source_file": key,
                            "prompt": f"<TASK=PLAN> <INPUT> gorev={fpath.name} ikili yazilim mimarisi <OUTPUT>",
                            "completion": (
                                f"1. Mimari: {pe.get('arch')} ({pe.get('subsystem')})\n"
                                f"2. Teknoloji: {stack_str}\n"
                                f"3. Boyut: {pe.get('size_mb')} MB"
                            ),
                        }
                    )
                    learned_entries.append(
                        {
                            "kind": "executable_architecture",
                            "file": key,
                            "tech_stack": pe.get("tech_stack", []),
                            "curiosity_score": pe.get("curiosity_score", pre_score),
                        }
                    )

        with self._lock:
            self._state["explored_files"] = explored_map
            self._state["total_lessons_learned"] = int(
                self._state.get("total_lessons_learned", 0)
            ) + len(telemetry_rows)
            self._state["last_scan_utc"] = now_iso
            self._save_index()

            if telemetry_rows:
                with self.telemetry_path.open("a", encoding="utf-8") as tf:
                    for row in telemetry_rows:
                        tf.write(json.dumps(row, ensure_ascii=False) + "\n")

            if learned_entries:
                with self.discoveries_path.open("a", encoding="utf-8") as df:
                    for entry in learned_entries:
                        df.write(
                            json.dumps({"timestamp": now_iso, **entry}, ensure_ascii=False) + "\n"
                        )

        if telemetry_rows:
            record_self_reflection(
                action="disk_curiosity_explore",
                succeeded=True,
                surprise_score=0.55,
                notes=f"roots={[str(r) for r in roots]} learned={len(telemetry_rows)}",
                base_dir=self.base_dir,
            )

        return {
            "scanned_utc": now_iso,
            "roots_scanned": [str(r) for r in roots],
            "files_walked": walked,
            "protected_items_skipped": skipped_protected,
            "candidates_found": len(candidates),
            "new_lessons_queued_for_idle_gpu": len(telemetry_rows),
            "total_explored_files": len(explored_map),
            "learned_highlights": learned_entries,
        }


_DISK_EXPLORER_SINGLETON: DiskCuriosityExplorer | None = None


def get_disk_curiosity_explorer(base_dir: Path | None = None) -> DiskCuriosityExplorer:
    global _DISK_EXPLORER_SINGLETON
    from app.data_paths import resolve_native_brain_dir

    target = resolve_native_brain_dir(base_dir)
    if _DISK_EXPLORER_SINGLETON is None or _DISK_EXPLORER_SINGLETON.base_dir != target:
        _DISK_EXPLORER_SINGLETON = DiskCuriosityExplorer(base_dir=target)
    return _DISK_EXPLORER_SINGLETON
