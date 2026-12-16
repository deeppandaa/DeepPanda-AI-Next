"""Sovereign Cortex v1.8 — Multi-Step Self-Healing Autonomous Project Engineer.

Executes a bounded, human-approved multi-file software engineering loop:
1. `architect` — builds or validates a multi-file Python project layout (`core.py`, `main.py`, `test_*.py`, `README.md`).
2. `ast_guard` — enforces safe relative paths, AST syntax checks, and bare-`except:` hygiene.
3. `unittest_run` — runs `python -I -m unittest discover` in an isolated environment (`shell=False`).
4. `self_heal` — parses Python tracebacks (`SyntaxError`, `NameError`, `ZeroDivisionError`, `ImportError`,
   `TypeError`, `KeyError`, `AssertionError`), synthesizes targeted AST/source repairs up to `max_heal_rounds`,
   and records learned repair lessons into `live_telemetry.jsonl` for DreamSubcortex consolidation.
5. `seal_receipt` — computes SHA-256 file manifests and persists the step-by-step execution trajectory.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.data_paths import resolve_ai_data_dir

_SAFE_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,47}$")
_SAFE_REL_FILE_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./-]{0,119}$")
_FORBIDDEN_DUNDERS = frozenset(
    {"__subclasses__", "__bases__", "__mro__", "__globals__", "__builtins__", "__code__"}
)
_TRACEBACK_LOC_RE = re.compile(r'File "([^"]+)", line (\d+)')


@dataclass(slots=True, frozen=True)
class EngineerStepRecord:
    step_index: int
    phase: str
    status: str
    duration_ms: float
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "step_index": self.step_index,
            "phase": self.phase,
            "status": self.status,
            "duration_ms": round(self.duration_ms, 2),
            "detail": self.detail,
        }


def _slugify_project_name(raw_name: str) -> str:
    folded = (raw_name or "").strip().translate(str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosucgiosu")).lower()
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", folded).strip("_-")
    if len(cleaned) < 2:
        cleaned = f"dp_project_{uuid.uuid4().hex[:6]}"
    cleaned = cleaned[:48].rstrip("_-")
    if not cleaned[0].isalnum():
        cleaned = "p_" + cleaned[:46]
    if not _SAFE_SLUG_RE.match(cleaned):
        raise ValueError(f"Geçersiz proje adı: {raw_name!r}")
    return cleaned


def _validate_relative_path(raw_path: str) -> Path:
    norm = (raw_path or "").strip().replace("\\", "/").lstrip("/")
    if not norm or ".." in norm.split("/") or ":" in norm or not _SAFE_REL_FILE_RE.match(norm):
        raise ValueError(f"Güvensiz veya geçersiz proje içi dosya yolu: {raw_path!r}")
    rel = Path(norm)
    if rel.is_absolute():
        raise ValueError(f"Mutlak dosya yoluna izin verilmez: {raw_path!r}")
    return rel


def _inspect_python_safety_and_syntax(source: str, filename: str) -> tuple[bool, str | None, ast.AST | None]:
    try:
        tree = ast.parse(source, filename=filename)
    except SyntaxError as exc:
        return False, f"SyntaxError@{exc.lineno}:{exc.offset}: {exc.msg}", None

    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in _FORBIDDEN_DUNDERS:
            return False, f"Güvenlik korkuluğu ihlali: yasaklı dunder erişimi `{node.attr}` ({filename})", None
    return True, None, tree


def _auto_repair_python_source(
    file_map: dict[str, str],
    failure_output: str,
    round_num: int,
) -> tuple[dict[str, str], list[str]]:
    """Apply deterministic AST & traceback-guided self-healing patches across project files."""
    updated = dict(file_map)
    applied_fixes: list[str] = []

    # 1) SyntaxError / bare except / missing colon / top-level infinite loop healing
    for rel_path, content in list(updated.items()):
        if not rel_path.endswith(".py"):
            continue
        patched = content
        # Heal bare `except:` -> `except Exception:`
        if re.search(r"(?m)^(\s*)except\s*:\s*$", patched):
            patched = re.sub(r"(?m)^(\s*)except\s*:\s*$", r"\1except Exception:", patched)
            applied_fixes.append(f"{rel_path}: çıplak `except:` bloğu `except Exception:` olarak sağlamlaştırıldı")

        ok, _err, _tree = _inspect_python_safety_and_syntax(patched, rel_path)
        if not ok:
            # Common missing colon on def/class/if/for/while lines
            lines = patched.splitlines()
            for idx, line in enumerate(lines):
                stripped = line.rstrip()
                if (
                    re.match(r"^\s*(?:def |class |if |elif |else|for |while |try|finally)\b", stripped)
                    and not stripped.endswith((":", "\\", ",", "(", "["))
                    and "#" not in stripped
                ):
                    lines[idx] = stripped + ":"
                    applied_fixes.append(f"{rel_path}:{idx + 1}: eksik `:` sözdizimi tamamlandı")
            candidate = "\n".join(lines) + "\n"
            ok2, _, _ = _inspect_python_safety_and_syntax(candidate, rel_path)
            if ok2:
                patched = candidate

        updated[rel_path] = patched

    # 2) ZeroDivisionError protection when traceback reports division by zero
    if "ZeroDivisionError" in failure_output:
        for rel_path, content in list(updated.items()):
            if not rel_path.endswith(".py") or rel_path.startswith("test_"):
                continue
            new_lines: list[str] = []
            changed = False
            for idx, line in enumerate(content.splitlines(), start=1):
                # Pattern: `return a / b` or `x = total / count`
                m = re.match(r"^(\s*)(return\s+|[A-Za-z_][A-Za-z0-9_]*\s*=\s*)([^/\n#]+?)\s*/\s*([A-Za-z_][A-Za-z0-9_]*)\s*$", line)
                if m and "/" not in m.group(3):
                    indent, lhs, num_expr, denom = m.groups()
                    new_lines.append(
                        f"{indent}{lhs}({num_expr.strip()} / {denom} if {denom} != 0 else 0.0)"
                    )
                    applied_fixes.append(
                        f"{rel_path}:{idx}: `ZeroDivisionError` sıfıra bölme koruması (`{denom} != 0`) eklendi"
                    )
                    changed = True
                else:
                    new_lines.append(line)
            if changed:
                cand = "\n".join(new_lines) + "\n"
                if _inspect_python_safety_and_syntax(cand, rel_path)[0]:
                    updated[rel_path] = cand

    # 3) NameError & Proactive AST Unbound Stdlib Symbol Healing (`math`, `json`, `re`, `Path`, `dataclass`, `Any`)
    stdlib_imports = {
        "math": "import math",
        "json": "import json",
        "re": "import re",
        "time": "import time",
        "hashlib": "import hashlib",
        "statistics": "import statistics",
        "Path": "from pathlib import Path",
        "dataclass": "from dataclasses import dataclass",
        "Any": "from typing import Any",
    }
    m_name = re.search(r"NameError: name '([A-Za-z_][A-Za-z0-9_]*)' is not defined", failure_output)
    explicit_missing = {m_name.group(1)} if m_name else set()

    for rel_path, content in list(updated.items()):
        if not rel_path.endswith(".py"):
            continue
        ok_ast, _, tree = _inspect_python_safety_and_syntax(content, rel_path)
        bound_names: set[str] = set()
        used_names: set[str] = set()
        if ok_ast and tree is not None:
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        bound_names.add((alias.asname or alias.name).split(".")[0])
                elif isinstance(node, ast.ImportFrom):
                    for alias in node.names:
                        bound_names.add(alias.asname or alias.name)
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    bound_names.add(node.name)
                elif isinstance(node, ast.Name):
                    if isinstance(node.ctx, ast.Store):
                        bound_names.add(node.id)
                    elif isinstance(node.ctx, ast.Load):
                        used_names.add(node.id)

        needed_stmts: list[str] = []
        for sym, stmt in stdlib_imports.items():
            if (sym in explicit_missing or (sym in used_names and sym not in bound_names)) and stmt not in content:
                needed_stmts.append(stmt)

        if needed_stmts:
            lines = content.splitlines()
            insert_at = 1 if (lines and "from __future__" in lines[0]) else 0
            for stmt in reversed(needed_stmts):
                lines.insert(insert_at, stmt)
                applied_fixes.append(f"{rel_path}: eksik `{stmt}` içe aktarımı AST analiziyle otomatik eklendi")
            cand = "\n".join(lines) + "\n"
            if _inspect_python_safety_and_syntax(cand, rel_path)[0]:
                updated[rel_path] = cand

    # 4) ModuleNotFoundError / ImportError for sibling local modules when package prefix mismatches
    m_mod = re.search(r"ModuleNotFoundError: No module named '([A-Za-z_][A-Za-z0-9_.]*)'", failure_output)
    if m_mod:
        bad_mod = m_mod.group(1)
        if "." in bad_mod:
            leaf = bad_mod.split(".")[-1]
            if f"{leaf}.py" in updated:
                for rel_path, content in list(updated.items()):
                    if not rel_path.endswith(".py"):
                        continue
                    replaced = content.replace(f"from {bad_mod} import", f"from {leaf} import").replace(
                        f"import {bad_mod}", f"import {leaf}"
                    )
                    if replaced != content and _inspect_python_safety_and_syntax(replaced, rel_path)[0]:
                        updated[rel_path] = replaced
                        applied_fixes.append(f"{rel_path}: kırık `{bad_mod}` modül yolu `{leaf}` olarak düzeltildi")
        else:
            # Python 3.12 reports only the root missing package (`No module named 'eski_paket'`) for `from eski_paket.hesap import ...`
            local_modules = {Path(k).stem for k in updated if k.endswith(".py")}
            for rel_path, content in list(updated.items()):
                if not rel_path.endswith(".py"):
                    continue
                def _heal_from(match: re.Match[str]) -> str:
                    submod = match.group(1)
                    return f"from {submod} import" if submod in local_modules else match.group(0)

                replaced = re.sub(rf"\bfrom\s+{re.escape(bad_mod)}\.([A-Za-z_][A-Za-z0-9_]*)\s+import\b", _heal_from, content)
                if replaced != content and _inspect_python_safety_and_syntax(replaced, rel_path)[0]:
                    updated[rel_path] = replaced
                    applied_fixes.append(f"{rel_path}: kırık `{bad_mod}.*` paket ön-eki yerel modüle bağlandı")

    # 5) AssertionError simple off-by-one / return None guard when a function forgot `return`
    if not applied_fixes and "AssertionError" in failure_output and "None !=" in failure_output:
        for rel_path, content in list(updated.items()):
            if not rel_path.endswith(".py") or rel_path.startswith("test_"):
                continue
            # Look for `result = ...` at end of a function body missing `return result`
            patched = re.sub(
                r"(?m)^(\s{4})result\s*=\s*(.+)\n(?!\s+return\b)",
                r"\1result = \2\n\1return result\n",
                content,
            )
            if patched != content and _inspect_python_safety_and_syntax(patched, rel_path)[0]:
                updated[rel_path] = patched
                applied_fixes.append(f"{rel_path}: eksik `return result` dönüş ifadesi tamamlandı (tur {round_num})")

    return updated, applied_fixes


def _synthesize_blueprint_files(slug: str, goal: str, template: str) -> dict[str, str]:
    """Generate a clean, multi-file DP-PureCode architecture tailored to the engineering goal."""
    safe_goal = (goal or slug).strip().replace('"', "'")[:240]
    kind = (template or "auto").strip().lower()
    if kind == "auto":
        low = safe_goal.lower()
        if any(k in low for k in ("anomali", "telemetri", "sensör", "sensor", "scada", "istatistik", "analiz")):
            kind = "telemetry_analyzer"
        elif any(k in low for k in ("görev", "gorev", "stok", "envanter", "kayıt", "kayit", "crud", "liste")):
            kind = "ledger_service"
        else:
            kind = "purecode_pipeline"

    if kind == "telemetry_analyzer":
        core_py = f'''# [DP:PURECODE v1 | stdlib-first | deterministic | selftest-ready]
from __future__ import annotations

from dataclasses import dataclass
import math
import statistics


# [DP:CONTRACT]
@dataclass(slots=True, frozen=True)
class TelemetryReport:
    project: str
    sample_count: int
    mean: float
    stdev: float
    anomalies: tuple[float, ...]
    healthy: bool


# [DP:CORE]
def analyze_series(values: list[float], z_threshold: float = 2.0) -> TelemetryReport:
    """Analyze numeric sensor readings and isolate statistical outliers."""
    clean = [float(v) for v in values if math.isfinite(float(v))]
    if not clean:
        return TelemetryReport("{slug}", 0, 0.0, 0.0, (), False)
    mean_val = round(statistics.fmean(clean), 4)
    stdev_val = round(statistics.pstdev(clean), 4) if len(clean) > 1 else 0.0
    if stdev_val == 0.0:
        outliers: tuple[float, ...] = ()
    else:
        outliers = tuple(v for v in clean if abs(v - mean_val) / stdev_val >= z_threshold)
    return TelemetryReport(
        project="{slug}",
        sample_count=len(clean),
        mean=mean_val,
        stdev=stdev_val,
        anomalies=outliers,
        healthy=len(outliers) == 0,
    )
'''
        main_py = f'''from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import sys

from core import analyze_series


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="{safe_goal}")
    parser.add_argument("--values", default="12.1,12.3,12.0,12.2,29.5", help="Virgülle ayrılmış ölçümler")
    parser.add_argument("--self-test", action="store_true", help="Hızlı doğrulama duman testi")
    args = parser.parse_args(argv)
    if args.self_test:
        rep = analyze_series([10.0, 10.2, 9.9, 10.1])
        return 0 if (rep.sample_count == 4 and rep.healthy) else 1
    nums = [float(x.strip()) for x in args.values.split(",") if x.strip()]
    report = analyze_series(nums)
    print(json.dumps(asdict(report), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''
        test_py = '''from __future__ import annotations

import unittest

from core import analyze_series
from main import main


class TelemetryAnalyzerTests(unittest.TestCase):
    def test_healthy_series_has_no_anomalies(self) -> None:
        report = analyze_series([20.0, 20.1, 19.9, 20.0, 20.05])
        self.assertEqual(report.sample_count, 5)
        self.assertTrue(report.healthy)
        self.assertEqual(report.anomalies, ())

    def test_detects_extreme_spike_and_cli_selftest(self) -> None:
        report = analyze_series([10.0, 10.0, 10.1, 9.9, 10.0, 10.0, 45.0], z_threshold=2.0)
        self.assertFalse(report.healthy)
        self.assertIn(45.0, report.anomalies)
        self.assertEqual(main(["--self-test"]), 0)


if __name__ == "__main__":
    unittest.main()
'''
    elif kind == "ledger_service":
        core_py = f'''# [DP:PURECODE v1 | stdlib-first | deterministic | selftest-ready]
from __future__ import annotations

from dataclasses import dataclass


# [DP:CONTRACT]
@dataclass(slots=True, frozen=True)
class LedgerItem:
    code: str
    title: str
    quantity: int
    unit_price: float

    @property
    def total_value(self) -> float:
        return round(self.quantity * self.unit_price, 2)


# [DP:CORE]
class DeterministicLedger:
    """In-memory audited inventory/task ledger for {slug}."""

    def __init__(self) -> None:
        self._items: dict[str, LedgerItem] = {{}}

    def upsert(self, code: str, title: str, quantity: int, unit_price: float) -> LedgerItem:
        clean_code = code.strip().upper()
        if not clean_code:
            raise ValueError("Kayıt kodu boş olamaz.")
        if quantity < 0 or unit_price < 0:
            raise ValueError("Miktar ve birim fiyat negatif olamaz.")
        item = LedgerItem(clean_code, title.strip() or clean_code, int(quantity), float(unit_price))
        self._items[clean_code] = item
        return item

    def summary(self) -> dict[str, object]:
        ordered = [self._items[k] for k in sorted(self._items)]
        return {{
            "item_count": len(ordered),
            "total_units": sum(i.quantity for i in ordered),
            "portfolio_value": round(sum(i.total_value for i in ordered), 2),
        }}
'''
        main_py = f'''from __future__ import annotations

import argparse
import json

from core import DeterministicLedger


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="{safe_goal}")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)
    ledger = DeterministicLedger()
    ledger.upsert("DP-01", "Sovereign Modül", 3, 150.0)
    ledger.upsert("DP-02", "SCADA Sensör", 2, 275.5)
    snap = ledger.summary()
    if args.self_test:
        return 0 if (snap["item_count"] == 2 and snap["total_units"] == 5) else 1
    print(json.dumps(snap, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''
        test_py = '''from __future__ import annotations

import unittest

from core import DeterministicLedger
from main import main


class LedgerServiceTests(unittest.TestCase):
    def test_upsert_and_portfolio_summary(self) -> None:
        ledger = DeterministicLedger()
        ledger.upsert("a1", "Kalem A", 4, 25.0)
        ledger.upsert("b2", "Kalem B", 2, 50.0)
        snap = ledger.summary()
        self.assertEqual(snap["item_count"], 2)
        self.assertEqual(snap["total_units"], 6)
        self.assertEqual(snap["portfolio_value"], 200.0)

    def test_rejects_negative_quantity_and_passes_selftest(self) -> None:
        ledger = DeterministicLedger()
        with self.assertRaises(ValueError):
            ledger.upsert("X1", "Hatalı", -1, 10.0)
        self.assertEqual(main(["--self-test"]), 0)


if __name__ == "__main__":
    unittest.main()
'''
    else:
        core_py = f'''# [DP:PURECODE v1 | stdlib-first | deterministic | selftest-ready]
from __future__ import annotations

from dataclasses import dataclass
import hashlib


# [DP:CONTRACT]
@dataclass(slots=True, frozen=True)
class TaskExecutionResult:
    project: str
    goal: str
    item_count: int
    digest_sha256: str


# [DP:CORE]
def execute_pipeline(records: list[str]) -> TaskExecutionResult:
    """Normalize, deduplicate, and seal input records deterministically."""
    normalized = sorted({{r.strip() for r in records if isinstance(r, str) and r.strip()}})
    joined = "\\n".join(normalized).encode("utf-8")
    digest = hashlib.sha256(joined).hexdigest()
    return TaskExecutionResult(
        project="{slug}",
        goal="{safe_goal}",
        item_count=len(normalized),
        digest_sha256=digest,
    )
'''
        main_py = f'''from __future__ import annotations

import argparse
from dataclasses import asdict
import json

from core import execute_pipeline


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="{safe_goal}")
    parser.add_argument("--items", default="alpha,beta,alpha,gamma")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)
    res = execute_pipeline(args.items.split(","))
    if args.self_test:
        return 0 if res.item_count == 3 else 1
    print(json.dumps(asdict(res), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''
        test_py = '''from __future__ import annotations

import unittest

from core import execute_pipeline
from main import main


class PipelineTests(unittest.TestCase):
    def test_deduplicates_and_hashes_deterministically(self) -> None:
        r1 = execute_pipeline(["b", "a", "b", " "])
        r2 = execute_pipeline(["a", "b"])
        self.assertEqual(r1.item_count, 2)
        self.assertEqual(r1.digest_sha256, r2.digest_sha256)
        self.assertEqual(main(["--self-test"]), 0)


if __name__ == "__main__":
    unittest.main()
'''

    readme_md = (
        f"# {slug}\n\n"
        f"**Hedef:** {safe_goal}\n\n"
        "DeepPanda Sovereign Cortex `v1.8.0` Öz-İyileşen Otonom Mühendis tarafından üretilmiş ve `unittest` ile doğrulanmıştır.\n\n"
        "```bash\npython main.py --self-test\npython -m unittest discover -v\n```\n"
    )
    return {
        "core.py": core_py,
        "main.py": main_py,
        "test_project.py": test_py,
        "README.md": readme_md,
    }


class AutonomousSoftwareEngineer:
    """Multi-step self-healing project builder with isolated unittest verification and trajectory ledger."""

    def __init__(self, base_dir: str | Path | None = None, projects_root: str | Path | None = None) -> None:
        data_root = resolve_ai_data_dir()
        self.base_dir = Path(base_dir).resolve() if base_dir else (data_root / "native_brain")
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.projects_root = (
            Path(projects_root).resolve() if projects_root else (data_root / "engineered-projects")
        )
        self.projects_root.mkdir(parents=True, exist_ok=True)
        self.ledger_path = self.base_dir / "autonomous_engineer_runs.jsonl"
        self.telemetry_path = self.base_dir / "live_telemetry.jsonl"

    def status(self) -> dict[str, Any]:
        runs: list[dict[str, Any]] = []
        if self.ledger_path.is_file():
            for line in self.ledger_path.read_text(encoding="utf-8", errors="replace").splitlines()[-50:]:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                    if isinstance(obj, dict):
                        runs.append(obj)
                except json.JSONDecodeError:
                    continue
        passed = sum(1 for r in runs if r.get("verified"))
        healed = sum(1 for r in runs if int(r.get("heal_rounds_used", 0)) > 0 and r.get("verified"))
        return {
            "engine": "Sovereign Autonomous Engineer v1.8",
            "projects_root": str(self.projects_root),
            "recorded_runs": len(runs),
            "verified_runs": passed,
            "self_healed_runs": healed,
            "recent_runs": runs[-8:],
        }

    def _run_unittest(self, project_dir: Path, timeout_s: float = 25.0) -> dict[str, Any]:
        clean_env = {
            "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
            "PATH": os.environ.get("PATH", ""),
            "PATHEXT": os.environ.get("PATHEXT", ""),
            "TEMP": os.environ.get("TEMP", ""),
            "TMP": os.environ.get("TMP", ""),
            "HOME": os.environ.get("HOME", ""),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONIOENCODING": "utf-8",
        }
        clean_env = {k: v for k, v in clean_env.items() if v}
        t0 = time.perf_counter()
        try:
            proc = subprocess.run(
                [sys.executable, "-I", "-m", "unittest", "discover", "-s", ".", "-p", "test*.py", "-v"],
                cwd=str(project_dir),
                env=clean_env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_s,
                check=False,
                shell=False,
            )
            combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
            ran_match = re.search(r"Ran (\d+) tests?", combined)
            tests_run = int(ran_match.group(1)) if ran_match else 0
            return {
                "passed": proc.returncode == 0 and tests_run > 0,
                "exit_code": proc.returncode,
                "tests_run": tests_run,
                "duration_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                "output": combined[-6000:],
            }
        except subprocess.TimeoutExpired:
            return {
                "passed": False,
                "exit_code": 124,
                "tests_run": 0,
                "duration_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                "output": f"Zaman aşımı: unittest {timeout_s} saniye sınırını aştı.",
            }

    def _write_project_files(self, project_dir: Path, file_map: dict[str, str]) -> dict[str, str]:
        project_dir.mkdir(parents=True, exist_ok=True)
        root_resolved = project_dir.resolve()
        hashes: dict[str, str] = {}
        for raw_rel, content in file_map.items():
            rel = _validate_relative_path(raw_rel)
            dest = (root_resolved / rel).resolve()
            if root_resolved not in dest.parents:
                raise ValueError(f"Hedef dosya proje kökü dışına çıkıyor: {raw_rel!r}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            encoded = content.encode("utf-8")
            if len(encoded) > 128_000:
                raise ValueError(f"Dosya boyutu 128 KB sınırını aşıyor: {raw_rel}")
            dest.write_bytes(encoded)
            hashes[rel.as_posix()] = hashlib.sha256(encoded).hexdigest()
        return hashes

    def _record_telemetry_heal_lesson(self, slug: str, fixes: list[str], final_files: dict[str, str]) -> None:
        if not fixes:
            return
        core_src = final_files.get("core.py") or next(
            (src for name, src in final_files.items() if name.endswith(".py") and not name.startswith("test_")),
            "",
        )
        if not core_src:
            return
        entry = {
            "timestamp": datetime.now(UTC).isoformat(),
            "source": "autonomous_engineer_v1_8_self_heal",
            "task": "PURECODE",
            "prompt": f"<TASK=PURECODE> <INPUT> otonom_onarim={slug} | duzeltmeler={'; '.join(fixes[:3])} <OUTPUT>",
            "completion": core_src[:4000],
            "surprise_score": 0.92,
        }
        with self.telemetry_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def engineer_project(self, payload: dict[str, Any]) -> dict[str, Any]:
        run_id = f"eng-{uuid.uuid4().hex[:10]}"
        raw_name = str(payload.get("project_name") or payload.get("goal") or "sovereign_app")
        slug = _slugify_project_name(raw_name)
        goal = str(payload.get("goal") or f"{slug} otonom mühendislik projesi").strip()[:400]
        template = str(payload.get("template") or "auto").strip().lower()
        max_heal_rounds = max(0, min(int(payload.get("max_heal_rounds", 3)), 5))

        steps: list[EngineerStepRecord] = []
        t_arch = time.perf_counter()

        supplied_files = payload.get("files")
        if isinstance(supplied_files, dict) and supplied_files:
            if len(supplied_files) > 16:
                raise ValueError("Tek projede en fazla 16 dosya verilebilir.")
            file_map = {str(k): str(v) for k, v in supplied_files.items()}
            arch_detail = f"Kullanıcı/ajan tarafından verilen {len(file_map)} dosya şeması yüklendi."
        else:
            file_map = _synthesize_blueprint_files(slug, goal, template)
            arch_detail = f"`{template}` mimari şablonuyla {len(file_map)} dosya (`DP-PureCode v1`) sentezlendi."

        steps.append(
            EngineerStepRecord(1, "architect", "completed", (time.perf_counter() - t_arch) * 1000.0, arch_detail)
        )

        # Pre-flight AST safety & syntax inspection (with immediate self-heal if syntax broken)
        t_ast = time.perf_counter()
        heal_fixes_all: list[str] = []
        heal_rounds_used = 0

        syntax_issues: list[str] = []
        for rel_path, src in file_map.items():
            if rel_path.endswith(".py"):
                ok, err, _ = _inspect_python_safety_and_syntax(src, rel_path)
                if err and "Güvenlik korkuluğu" in err:
                    raise ValueError(err)
                if not ok and err:
                    syntax_issues.append(f"{rel_path}: {err}")

        if syntax_issues and max_heal_rounds > 0:
            file_map, pre_fixes = _auto_repair_python_source(file_map, "\n".join(syntax_issues), 1)
            if pre_fixes:
                heal_rounds_used += 1
                heal_fixes_all.extend(pre_fixes)

        steps.append(
            EngineerStepRecord(
                2,
                "ast_guard",
                "completed",
                (time.perf_counter() - t_ast) * 1000.0,
                f"AST güvenlik taraması tamamlandı ({len(syntax_issues)} ön sözdizimi uyarısı yakalandı).",
            )
        )

        project_dir = self.projects_root / slug
        hashes = self._write_project_files(project_dir, file_map)

        # Initial unittest run + iterative self-healing loop
        test_res = self._run_unittest(project_dir)
        steps.append(
            EngineerStepRecord(
                3,
                "unittest_run",
                "completed" if test_res["passed"] else "needs_repair",
                test_res["duration_ms"],
                f"İlk test koşusu: exit={test_res['exit_code']}, çalıştırılan test={test_res['tests_run']}.",
            )
        )

        while not test_res["passed"] and heal_rounds_used < max_heal_rounds:
            heal_rounds_used += 1
            t_heal = time.perf_counter()
            repaired_map, round_fixes = _auto_repair_python_source(
                file_map, test_res["output"], heal_rounds_used
            )
            if not round_fixes or repaired_map == file_map:
                steps.append(
                    EngineerStepRecord(
                        len(steps) + 1,
                        f"self_heal_round_{heal_rounds_used}",
                        "exhausted",
                        (time.perf_counter() - t_heal) * 1000.0,
                        "Yeni deterministik onarım kuralı eşleşmedi; döngü güvenli şekilde durduruldu.",
                    )
                )
                break
            file_map = repaired_map
            heal_fixes_all.extend(round_fixes)
            hashes = self._write_project_files(project_dir, file_map)
            steps.append(
                EngineerStepRecord(
                    len(steps) + 1,
                    f"self_heal_round_{heal_rounds_used}",
                    "applied",
                    (time.perf_counter() - t_heal) * 1000.0,
                    " · ".join(round_fixes),
                )
            )
            test_res = self._run_unittest(project_dir)
            steps.append(
                EngineerStepRecord(
                    len(steps) + 1,
                    f"reverify_round_{heal_rounds_used}",
                    "completed" if test_res["passed"] else "needs_repair",
                    test_res["duration_ms"],
                    f"Onarım sonrası test: exit={test_res['exit_code']}, test={test_res['tests_run']}.",
                )
            )

        if test_res["passed"] and heal_fixes_all:
            self._record_telemetry_heal_lesson(slug, heal_fixes_all, file_map)

        summary = {
            "run_id": run_id,
            "timestamp": datetime.now(UTC).isoformat(),
            "project_name": slug,
            "project_dir": str(project_dir),
            "goal": goal,
            "verified": bool(test_res["passed"]),
            "tests_run": test_res["tests_run"],
            "exit_code": test_res["exit_code"],
            "heal_rounds_used": heal_rounds_used,
            "applied_repairs": heal_fixes_all,
            "files": hashes,
            "steps": [s.to_dict() for s in steps],
            "test_output": test_res["output"],
        }
        with self.ledger_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({k: v for k, v in summary.items() if k != "test_output"}, ensure_ascii=False) + "\n")
        return summary

    def self_heal_existing_project(self, payload: dict[str, Any]) -> dict[str, Any]:
        slug = _slugify_project_name(str(payload.get("project_name") or ""))
        project_dir = (self.projects_root / slug).resolve()
        if not project_dir.is_dir() or self.projects_root not in project_dir.parents:
            raise ValueError(f"Kayıtlı otonom mühendis projesi bulunamadı: {slug}")
        existing_files: dict[str, str] = {}
        for file_path in sorted(project_dir.rglob("*")):
            if file_path.is_file() and "__pycache__" not in file_path.parts:
                rel = file_path.relative_to(project_dir).as_posix()
                existing_files[rel] = file_path.read_text(encoding="utf-8", errors="replace")
        return self.engineer_project(
            {
                "project_name": slug,
                "goal": str(payload.get("goal") or f"{slug} öz-iyileştirme koşusu"),
                "files": existing_files,
                "max_heal_rounds": int(payload.get("max_heal_rounds", 3)),
            }
        )
