"""Learning-Driven Proof of Concept (PoC / Kavram Kanıtlama) Lab Plugin.

Implements an adaptive, learning-guided PoC strategy rather than blindly running
heavy sandboxes on every trivial task:

- Tier 0 (`skip_use_proven_playbook`): Task matches a proven Playbook / past PoC with
  zero failure anti-patterns -> skip redundant PoC and reuse the verified recipe.
- Tier 1 (`run_isolated_micro_poc`): Novel domain, low playbook confidence, past failure
  anti-patterns, or high-risk logic -> test hypothesis in a disposable, time-boxed
  sandbox with zero workspace side effects.
- Tier 2 (`run_comparative_ab_poc`): Multiple competing candidate implementations ->
  benchmark candidates side-by-side on identical assertions and select the fastest passing winner.

Closed-loop learning:
- Proven PoCs promote reusable Playbooks into `memory` (`save_playbook`).
- Failed PoCs record structured `anti_patterns` so future tasks never repeat dead ends.
"""

from __future__ import annotations

import ast
import hashlib
import json
import logging
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any, ClassVar

from app.data_paths import resolve_ai_data_dir
from app.plugins.contracts import PluginManifest
from app.plugins.gateway import (
    PluginActionNotFoundError,
    PluginGateway,
    PluginNotFoundError,
)
from app.plugins.worker_lifecycle import run_thread
from app.sqlite_hardening import connect_hardened
from app.tenant_context import current_tenant_user_id

logger = logging.getLogger(__name__)


class PocApprovalRequired(Exception):
    """Raised when executing PoC code without explicit approval (`approved=true`)."""


class PocSafetyViolationError(Exception):
    """Raised when PoC code violates static sandbox safety rules."""


class PocNotFoundError(LookupError):
    """Raised when a requested PoC record is not found."""


_FORBIDDEN_POC_IMPORTS: frozenset[str] = frozenset({
    "aiohttp",
    "builtins",
    "code",
    "ctypes",
    "ftplib",
    "glob",
    "http",
    "httpx",
    "importlib",
    "inspect",
    "io",
    "marshal",
    "multiprocessing",
    "pathlib",
    "pickle",
    "pty",
    "requests",
    "runpy",
    "shutil",
    "smtplib",
    "socket",
    "ssl",
    "subprocess",
    "tarfile",
    "tempfile",
    "telnetlib",
    "urllib",
    "webbrowser",
    "websockets",
    "winreg",
    "zipfile",
})

_FORBIDDEN_POC_CALL_NAMES: frozenset[str] = frozenset({
    "__import__",
    "breakpoint",
    "compile",
    "delattr",
    "eval",
    "exec",
    "getattr",
    "globals",
    "input",
    "locals",
    "open",
    "setattr",
    "vars",
})

_FORBIDDEN_POC_CALL_RE = re.compile(
    r"(?:\b__import__\s*\(|\beval\s*\(|\bexec\s*\(|\bos\.system\s*\(|\bos\.popen\s*\(|\bos\.remove\s*\(|\bshutil\.rmtree\s*\(|\bATTACH\s+DATABASE\b)",
    re.IGNORECASE,
)

_ALLOWED_OS_ATTRS: frozenset[str] = frozenset({"environ", "name", "sep", "linesep", "pathsep"})
_ALLOWED_HYPOTHESIS_STRATEGIES: frozenset[str] = frozenset({
    "integers",
    "floats",
    "decimals",
    "text",
    "booleans",
    "binary",
    "lists",
    "tuples",
    "dictionaries",
    "sets",
    "sampled_from",
    "just",
    "none",
    "one_of",
    "fixed_dictionaries",
    "characters",
    "uuids",
    "dates",
    "datetimes",
    "times",
})


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def validate_poc_python_code(code: str, *, label: str = "code") -> None:
    """Static AST + regex safety gate ensuring PoC spikes stay strictly inside their temp sandbox."""
    if not isinstance(code, str) or not code.strip():
        raise ValueError(f"{label} boş olamaz.")
    if len(code) > 40_000:
        raise ValueError(f"{label} 40.000 karakter sınırını aşıyor.")
    if _FORBIDDEN_POC_CALL_RE.search(code):
        raise PocSafetyViolationError(f"{label} içinde yasaklı dinamik yürütme veya silme çağrısı tespit edildi.")
    try:
        tree = ast.parse(code, filename=f"<{label}>")
    except SyntaxError as exc:
        raise PocSafetyViolationError(f"{label} Python sözdizimi hatası içeriyor: satır {exc.lineno}: {exc.msg}") from exc

    os_aliases: set[str] = set()
    sqlite_aliases: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = alias.name.split(".")[0]
                if root_mod in _FORBIDDEN_POC_IMPORTS:
                    raise PocSafetyViolationError(
                        f"PoC kum havuzunda ağ/alt-süreç/dosya modülü yasaktır: '{root_mod}'."
                    )
                if root_mod == "os":
                    os_aliases.add(alias.asname or "os")
                elif root_mod == "sqlite3":
                    sqlite_aliases.add(alias.asname or "sqlite3")
        elif isinstance(node, ast.ImportFrom) and node.module:
            root_mod = node.module.split(".")[0]
            if root_mod in _FORBIDDEN_POC_IMPORTS:
                raise PocSafetyViolationError(
                    f"PoC kum havuzunda ağ/alt-süreç/dosya modülü yasaktır: '{root_mod}'."
                )
            if root_mod == "os" and any(a.name not in _ALLOWED_OS_ATTRS for a in node.names):
                raise PocSafetyViolationError("PoC kum havuzunda yalnızca os.environ okunabilir.")
            if root_mod == "sqlite3":
                raise PocSafetyViolationError("sqlite3 yalnızca `import sqlite3` ve `:memory:` ile kullanılabilir.")

    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in {"__builtins__", "__import__", "__loader__", "__spec__"}:
            raise PocSafetyViolationError(f"PoC kum havuzunda '{node.id}' erişimi yasaktır.")
        if isinstance(node, ast.Attribute):
            if node.attr.startswith("__"):
                raise PocSafetyViolationError("PoC kum havuzunda dunder öznitelik erişimi yasaktır.")
            if isinstance(node.value, ast.Name) and node.value.id in os_aliases and node.attr not in _ALLOWED_OS_ATTRS:
                raise PocSafetyViolationError(f"PoC kum havuzunda os.{node.attr} çağrısı yasaktır.")
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in _FORBIDDEN_POC_CALL_NAMES:
                raise PocSafetyViolationError(f"PoC kum havuzunda '{node.func.id}()' çağrısı yasaktır.")
            if (
                isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id in sqlite_aliases
                and node.func.attr == "connect"
                and (
                    not node.args
                    or not (isinstance(node.args[0], ast.Constant) and node.args[0].value == ":memory:")
                )
            ):
                raise PocSafetyViolationError("PoC kum havuzunda sqlite3 yalnızca ':memory:' ile bağlanabilir.")


def _validate_hypothesis_strategy_expr(strategy_expr: str) -> str:
    clean = strategy_expr.strip()
    if not clean or len(clean) > 240 or "\n" in clean or "\r" in clean:
        raise ValueError("strategy geçerli tek satırlık bir Hypothesis `st.*` ifadesi olmalıdır.")
    try:
        parsed = ast.parse(clean, mode="eval")
    except SyntaxError as exc:
        raise ValueError("strategy geçerli bir Hypothesis `st.*` ifadesi olmalıdır.") from exc
    if not (
        isinstance(parsed.body, ast.Call)
        and isinstance(parsed.body.func, ast.Attribute)
        and isinstance(parsed.body.func.value, ast.Name)
        and parsed.body.func.value.id == "st"
    ):
        raise ValueError("strategy doğrudan `st.<strateji>(...)` çağrısı olmalıdır.")
    for node in ast.walk(parsed.body):
        if isinstance(node, ast.Call):
            if not (
                isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "st"
                and node.func.attr in _ALLOWED_HYPOTHESIS_STRATEGIES
            ):
                raise ValueError("strategy içinde yalnızca izinli `st.*` strateji çağrıları kullanılabilir.")
        elif isinstance(node, (ast.Attribute, ast.Name, ast.Constant, ast.Tuple, ast.List, ast.Dict, ast.UnaryOp, ast.USub, ast.UAdd, ast.Load, ast.keyword)):
            if isinstance(node, ast.Name) and node.id != "st":
                raise ValueError(f"strategy içinde izin verilmeyen tanımlayıcı: {node.id}")
            if isinstance(node, ast.Attribute) and node.attr.startswith("_"):
                raise ValueError("strategy içinde gizli öznitelik kullanılamaz.")
        else:
            raise ValueError(f"strategy içinde desteklenmeyen AST düğümü: {type(node).__name__}")  # noqa: TRY004 - çağıranlar kullanıcı girdisi hatasını ValueError olarak eşler
    return clean


def _isolated_subprocess_env(sandbox_dir: Path) -> dict[str, str]:
    """Strip host secrets/tokens while preserving Python runtime paths inside the disposable sandbox."""
    safe_keys = {
        "PATH",
        "SYSTEMROOT",
        "WINDIR",
        "COMSPEC",
        "PATHEXT",
        "PROCESSOR_ARCHITECTURE",
        "NUMBER_OF_PROCESSORS",
    }
    env = {k: v for k, v in os.environ.items() if k.upper() in safe_keys}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["TEMP"] = str(sandbox_dir)
    env["TMP"] = str(sandbox_dir)
    env["HOME"] = str(sandbox_dir)
    env["USERPROFILE"] = str(sandbox_dir)
    return env


class PocLabPlugin:
    """Adaptive, Learning-Guided Proof of Concept (PoC) Decision & Sandbox Engine."""

    manifest = PluginManifest(
        plugin_id="poc_lab",
        display_name="PoC (Kavram Kanıtlama) Laboratuvarı",
        description=(
            "Öğrenme güdümlü görev-bazlı PoC karar motoru, sıfır kalıntılı izole kum havuzu doğrulayıcısı, "
            "A/B yaklaşım kıyaslayıcısı ve otomatik Playbook / Anti-Pattern hafıza terfisi."
        ),
        actions=(
            "status",
            "decide_poc_strategy",
            "run_poc",
            "compare_approaches",
            "run_property_fuzz",
            "list_pocs",
            "get_poc",
            "list_anti_patterns",
        ),
    )

    PLAYBOOK_SKIP_THRESHOLD: ClassVar[float] = 0.35
    MAX_TIMEOUT_SECONDS: ClassVar[float] = 15.0

    def __init__(self, gateway: PluginGateway, database_path: str | Path | None = None) -> None:
        self.gateway = gateway
        if database_path is None:
            database_path = resolve_ai_data_dir() / "poc_lab.db"
        self.database_path = Path(database_path).expanduser().resolve()
        self._init_db()

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        conn = connect_hardened(self.database_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    @staticmethod
    def _tenant() -> str:
        return current_tenant_user_id() or ""

    def _init_db(self) -> None:
        with self._connection() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS poc_runs (
                    poc_id TEXT PRIMARY KEY,
                    owner_user_id TEXT NOT NULL DEFAULT '',
                    domain TEXT NOT NULL,
                    title TEXT NOT NULL,
                    hypothesis TEXT NOT NULL,
                    mode TEXT NOT NULL DEFAULT 'single',
                    proven INTEGER NOT NULL DEFAULT 0,
                    winner_label TEXT NOT NULL DEFAULT '',
                    duration_ms REAL NOT NULL DEFAULT 0.0,
                    code_sha256 TEXT NOT NULL DEFAULT '',
                    promoted_playbook_id TEXT NOT NULL DEFAULT '',
                    summary_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_poc_runs_owner_domain ON poc_runs(owner_user_id, domain, created_at DESC);

                CREATE TABLE IF NOT EXISTS poc_anti_patterns (
                    anti_id TEXT PRIMARY KEY,
                    owner_user_id TEXT NOT NULL DEFAULT '',
                    poc_id TEXT NOT NULL,
                    domain TEXT NOT NULL,
                    title TEXT NOT NULL,
                    failure_reason TEXT NOT NULL,
                    avoidance_rule TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_poc_anti_owner_domain ON poc_anti_patterns(owner_user_id, domain, created_at DESC);
                """
            )

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action == "status":
            return await run_thread(self._status, logger)
        if action == "decide_poc_strategy":
            return await self._decide_poc_strategy(payload)
        if action == "run_poc":
            return await self._run_poc(payload)
        if action == "compare_approaches":
            return await self._compare_approaches(payload)
        if action == "run_property_fuzz":
            return await self._run_property_fuzz(payload)
        if action == "list_pocs":
            return await run_thread(partial(self._list_pocs, payload), logger)
        if action == "get_poc":
            return await run_thread(partial(self._get_poc, payload), logger)
        if action == "list_anti_patterns":
            return await run_thread(partial(self._list_anti_patterns, payload), logger)
        raise ValueError(f"Unsupported poc_lab action: {action}")

    def _status(self) -> dict[str, Any]:
        owner = self._tenant()
        with self._connection() as conn:
            total = int(conn.execute("SELECT COUNT(*) FROM poc_runs WHERE owner_user_id = ?", (owner,)).fetchone()[0])
            proven = int(
                conn.execute("SELECT COUNT(*) FROM poc_runs WHERE owner_user_id = ? AND proven = 1", (owner,)).fetchone()[0]
            )
            anti = int(conn.execute("SELECT COUNT(*) FROM poc_anti_patterns WHERE owner_user_id = ?", (owner,)).fetchone()[0])
        return {
            "status": "ready",
            "database_wal": True,
            "total_pocs": total,
            "proven_pocs": proven,
            "failed_pocs": total - proven,
            "recorded_anti_patterns": anti,
            "policy_tiers": [
                "skip_use_proven_playbook",
                "run_isolated_micro_poc",
                "run_comparative_ab_poc",
            ],
        }

    # ------------------------------------------------------------------
    # 1. Adaptive Learning-Guided PoC Decision Engine
    # ------------------------------------------------------------------
    async def _decide_poc_strategy(self, payload: dict[str, Any]) -> dict[str, Any]:
        owner = self._tenant()
        task_text = str(payload.get("task") or payload.get("scenario") or "").strip()
        if not task_text:
            raise ValueError("task veya scenario metni zorunludur.")
        domain = str(payload.get("domain") or "general").strip().lower()[:80]
        risk_tier = str(payload.get("risk_tier") or "read").strip().lower()
        candidate_count = max(1, int(payload.get("candidate_count") or 1))
        has_novel_dependency = bool(payload.get("has_novel_dependency", False))

        # Check Playbooks in MemoryPlugin
        matched_playbooks: list[dict[str, Any]] = []
        try:
            pb_res = await self.gateway.invoke(
                "memory",
                "match_playbook",
                {"scenario": task_text[:900], "domain": domain, "limit": 3},
            )
            matched_playbooks = pb_res.get("matches") or []
        except (PluginNotFoundError, PluginActionNotFoundError, ValueError):
            matched_playbooks = []

        # Check past PoC successes and Anti-Patterns in this domain
        def query_local_history() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
            with self._connection() as conn:
                proven_rows = conn.execute(
                    """
                    SELECT poc_id, title, hypothesis, duration_ms, promoted_playbook_id, created_at
                      FROM poc_runs
                     WHERE owner_user_id = ? AND domain = ? AND proven = 1
                     ORDER BY created_at DESC LIMIT 5
                    """,
                    (owner, domain),
                ).fetchall()
                anti_rows = conn.execute(
                    """
                    SELECT anti_id, title, failure_reason, avoidance_rule, created_at
                      FROM poc_anti_patterns
                     WHERE owner_user_id = ? AND domain = ?
                     ORDER BY created_at DESC LIMIT 5
                    """,
                    (owner, domain),
                ).fetchall()
                return [dict(r) for r in proven_rows], [dict(r) for r in anti_rows]

        proven_pocs, anti_patterns = await run_thread(query_local_history, logger)
        top_pb = matched_playbooks[0] if matched_playbooks else None
        top_score = float(top_pb.get("score") or 0.0) if top_pb else 0.0

        # Decision Rules:
        if candidate_count >= 2:
            strategy = "run_comparative_ab_poc"
            poc_required = True
            rationale = (
                f"{candidate_count} aday yaklaşım mevcut; ana koda dokunmadan önce izole A/B PoC ile "
                "doğruluk ve hız kazananı seçilmelidir."
            )
        elif has_novel_dependency:
            strategy = "run_isolated_micro_poc"
            poc_required = True
            rationale = "Yeni/denenmemiş bağımlılık veya mimari kısıt tespit edildi; önce izole Mikro-PoC çalıştırılmalıdır."
        elif top_score >= self.PLAYBOOK_SKIP_THRESHOLD and not anti_patterns:
            strategy = "skip_use_proven_playbook"
            poc_required = False
            rationale = (
                f"Bu görev tipi daha önce kanıtlanmış Playbook ('{top_pb['title']}', skor={top_score:.2f}) ile eşleşiyor "
                "ve kayıtlı hata deseni yok; tekrar PoC çalıştırmak yerine doğrulanmış reçete doğrudan uygulanmalıdır."
            )
        elif anti_patterns:
            strategy = "run_isolated_micro_poc"
            poc_required = True
            rationale = (
                f"'{domain}' alanında geçmişte {len(anti_patterns)} başarısız PoC / anti-pattern kaydı var; "
                "aynı hatayı tekrarlamamak için kaçınma kurallarıyla izole Mikro-PoC zorunludur."
            )
        elif risk_tier == "read" and proven_pocs:
            strategy = "skip_use_proven_playbook"
            poc_required = False
            rationale = "Salt-okunur düşük riskli görev ve alanda kanıtlanmış geçmiş PoC mevcut; PoC atlanabilir."
        else:
            strategy = "run_isolated_micro_poc"
            poc_required = True
            rationale = (
                f"'{domain}' alanında bu görev için yeterli güvenilirlikte kanıtlanmış Playbook bulunamadı "
                f"(en yüksek eşleşme={top_score:.2f}); önce hızlı izole Mikro-PoC ile hipotez kanıtlanmalıdır."
            )

        return {
            "domain": domain,
            "strategy": strategy,
            "poc_required": poc_required,
            "rationale": rationale,
            "matched_playbook": top_pb,
            "proven_domain_pocs": proven_pocs,
            "known_anti_patterns": anti_patterns,
        }

    # ------------------------------------------------------------------
    # 2. Disposable Zero-Trace Sandbox Runner
    # ------------------------------------------------------------------
    @classmethod
    def _execute_in_sandbox(
        cls,
        *,
        implementation_code: str,
        test_code: str,
        timeout_seconds: float,
    ) -> dict[str, Any]:
        validate_poc_python_code(implementation_code, label="implementation_code")
        if test_code.strip():
            validate_poc_python_code(test_code, label="test_code")

        timeout_s = max(1.0, min(float(timeout_seconds), cls.MAX_TIMEOUT_SECONDS))
        with tempfile.TemporaryDirectory(prefix="dp_poc_sandbox_") as tmp_dir:
            sb = Path(tmp_dir)
            (sb / "poc_module.py").write_text(implementation_code, encoding="utf-8")
            harness_lines = [
                "import json, sys, time, traceback",
                "sys.path.insert(0, '.')",
                "import poc_module",
                "from poc_module import *",
                "t0 = time.perf_counter()",
            ]
            if test_code.strip():
                harness_lines.append(test_code)
            harness_lines.append('print("__POC_OK_MS__=" + str(round((time.perf_counter() - t0) * 1000.0, 3)))')
            runner_file = sb / "_run_poc_check.py"
            runner_file.write_text("\n".join(harness_lines) + "\n", encoding="utf-8")

            t_wall = time.perf_counter()
            try:
                proc = subprocess.run(
                    [sys.executable, "-I", str(runner_file)],
                    cwd=str(sb),
                    env=_isolated_subprocess_env(sb),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=timeout_s,
                    check=False,
                )
                wall_ms = round((time.perf_counter() - t_wall) * 1000.0, 3)
                stdout = proc.stdout[-4000:]
                stderr = proc.stderr[-4000:]
                proven = proc.returncode == 0 and "__POC_OK_MS__=" in stdout
                inner_ms = wall_ms
                for ln in stdout.splitlines():
                    if ln.startswith("__POC_OK_MS__="):
                        try:
                            inner_ms = float(ln.split("=", 1)[1])
                        except ValueError:
                            inner_ms = wall_ms
                return {
                    "proven": proven,
                    "exit_code": proc.returncode,
                    "wall_ms": wall_ms,
                    "execution_ms": inner_ms,
                    "stdout": stdout,
                    "stderr": stderr,
                    "timed_out": False,
                }
            except subprocess.TimeoutExpired:
                return {
                    "proven": False,
                    "exit_code": -1,
                    "wall_ms": round(timeout_s * 1000.0, 3),
                    "execution_ms": round(timeout_s * 1000.0, 3),
                    "stdout": "",
                    "stderr": f"PoC kum havuzu {timeout_s} sn zaman aşımına uğradı.",
                    "timed_out": True,
                }

    async def _run_poc(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise PocApprovalRequired("İzole PoC kodu çalıştırmak için approved=true gereklidir.")
        owner = self._tenant()
        domain = str(payload.get("domain") or "general").strip().lower()[:80]
        title = str(payload.get("title") or "Mikro-PoC Deneyi").strip()[:160]
        hypothesis = str(payload.get("hypothesis") or title).strip()[:600]
        impl_code = str(payload.get("implementation_code") or "")
        test_code = str(payload.get("test_code") or "")
        timeout_s = float(payload.get("timeout_seconds") or 8.0)
        promote_on_success = bool(payload.get("promote_to_playbook", True))

        exec_res = await run_thread(
            partial(
                self._execute_in_sandbox,
                implementation_code=impl_code,
                test_code=test_code,
                timeout_seconds=timeout_s,
            ),
            logger,
        )
        code_sha = hashlib.sha256((impl_code + "\n---\n" + test_code).encode("utf-8")).hexdigest()
        poc_id = f"poc-{uuid.uuid4().hex[:14]}"
        now = _utc_now()

        promoted_playbook_id = ""
        recorded_anti_id = ""

        if exec_res["proven"] and promote_on_success:
            constraints = [str(c) for c in (payload.get("constraints") or ["PoC kum havuzunda doğrulandı"]) if str(c).strip()]
            steps = [str(s) for s in (payload.get("playbook_steps") or [f"PoC doğrulandı: {hypothesis}"]) if str(s).strip()]
            try:
                pb = await self.gateway.invoke(
                    "memory",
                    "save_playbook",
                    {
                        "approved": True,
                        "domain": domain,
                        "title": f"[PoC Kanıtlı] {title}",
                        "trigger_pattern": hypothesis,
                        "steps": steps,
                        "constraints": constraints,
                    },
                )
                promoted_playbook_id = str(pb.get("playbook_id") or "")
            except (PluginNotFoundError, PluginActionNotFoundError, ValueError):
                promoted_playbook_id = ""
        elif not exec_res["proven"]:
            recorded_anti_id = f"anti-{uuid.uuid4().hex[:12]}"
            err_lines = [ln.strip() for ln in (exec_res["stderr"] or exec_res["stdout"]).splitlines() if ln.strip()]
            fail_reason = err_lines[-1][:400] if err_lines else f"Çıkış kodu={exec_res['exit_code']}"
            avoidance = str(
                payload.get("avoidance_rule")
                or f"'{title}' yaklaşımı başarısız oldu ({fail_reason}); alternatif algoritma veya sınır kontrolü kullanın."
            )[:500]
            with self._connection() as conn:
                conn.execute(
                    """
                    INSERT INTO poc_anti_patterns (
                        anti_id, owner_user_id, poc_id, domain, title, failure_reason, avoidance_rule, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (recorded_anti_id, owner, poc_id, domain, title, fail_reason, avoidance, now),
                )

        summary_obj = {
            **exec_res,
            "hypothesis": hypothesis,
            "promoted_playbook_id": promoted_playbook_id,
            "recorded_anti_pattern_id": recorded_anti_id,
        }
        with self._connection() as conn:
            conn.execute(
                """
                INSERT INTO poc_runs (
                    poc_id, owner_user_id, domain, title, hypothesis, mode, proven,
                    winner_label, duration_ms, code_sha256, promoted_playbook_id, summary_json, created_at
                ) VALUES (?, ?, ?, ?, ?, 'single', ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    poc_id,
                    owner,
                    domain,
                    title,
                    hypothesis,
                    1 if exec_res["proven"] else 0,
                    "single" if exec_res["proven"] else "",
                    exec_res["execution_ms"],
                    code_sha,
                    promoted_playbook_id,
                    json.dumps(summary_obj, ensure_ascii=False),
                    now,
                ),
            )

        return {
            "poc_id": poc_id,
            "domain": domain,
            "title": title,
            "hypothesis": hypothesis,
            "proven": exec_res["proven"],
            "execution_ms": exec_res["execution_ms"],
            "wall_ms": exec_res["wall_ms"],
            "code_sha256": code_sha,
            "promoted_playbook_id": promoted_playbook_id,
            "recorded_anti_pattern_id": recorded_anti_id,
            "sandbox_zero_residue": True,
            "stdout": exec_res["stdout"],
            "stderr": exec_res["stderr"],
        }

    # ------------------------------------------------------------------
    # 3. Comparative Multi-Candidate A/B PoC Spike
    # ------------------------------------------------------------------
    async def _compare_approaches(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise PocApprovalRequired("Karşılaştırmalı A/B PoC çalıştırmak için approved=true gereklidir.")
        owner = self._tenant()
        domain = str(payload.get("domain") or "general").strip().lower()[:80]
        title = str(payload.get("title") or "A/B Mimari Kıyaslama PoC").strip()[:160]
        hypothesis = str(payload.get("hypothesis") or title).strip()[:600]
        test_code = str(payload.get("test_code") or "")
        candidates = payload.get("candidates")
        if not isinstance(candidates, list) or not 2 <= len(candidates) <= 6:
            raise ValueError("candidates 2 ile 6 arasında aday yaklaşım içeren bir liste olmalıdır.")

        timeout_s = float(payload.get("timeout_seconds") or 8.0)
        results: list[dict[str, Any]] = []
        for idx, cand in enumerate(candidates):
            if not isinstance(cand, dict):
                raise TypeError(f"Aday #{idx} sözlük olmalıdır.")
            label = str(cand.get("label") or f"candidate_{idx + 1}").strip()[:80]
            code = str(cand.get("implementation_code") or "")
            run_out = await run_thread(
                partial(
                    self._execute_in_sandbox,
                    implementation_code=code,
                    test_code=test_code,
                    timeout_seconds=timeout_s,
                ),
                logger,
            )
            results.append(
                {
                    "label": label,
                    "proven": run_out["proven"],
                    "execution_ms": run_out["execution_ms"],
                    "wall_ms": run_out["wall_ms"],
                    "exit_code": run_out["exit_code"],
                    "stderr_preview": run_out["stderr"][:300],
                }
            )

        passing = [r for r in results if r["proven"]]
        passing.sort(key=lambda x: x["execution_ms"])
        winner = passing[0] if passing else None
        winner_label = winner["label"] if winner else ""

        promoted_playbook_id = ""
        if winner and payload.get("promote_to_playbook", True):
            loser_notes = [
                f"Kaçın: {r['label']} ({'başarısız' if not r['proven'] else str(r['execution_ms']) + ' ms daha yavaş'})"
                for r in results
                if r["label"] != winner_label
            ]
            try:
                pb = await self.gateway.invoke(
                    "memory",
                    "save_playbook",
                    {
                        "approved": True,
                        "domain": domain,
                        "title": f"[A/B PoC Kazananı: {winner_label}] {title}",
                        "trigger_pattern": hypothesis,
                        "steps": [
                            f"Kazanan yaklaşımı uygula: {winner_label} ({winner['execution_ms']} ms)",
                            *loser_notes,
                        ],
                        "constraints": ["A/B PoC kum havuzunda doğrulandı"],
                    },
                )
                promoted_playbook_id = str(pb.get("playbook_id") or "")
            except (PluginNotFoundError, PluginActionNotFoundError, ValueError):
                promoted_playbook_id = ""

        poc_id = f"pocab-{uuid.uuid4().hex[:12]}"
        now = _utc_now()
        summary = {
            "hypothesis": hypothesis,
            "candidates": results,
            "winner": winner,
            "promoted_playbook_id": promoted_playbook_id,
        }
        with self._connection() as conn:
            conn.execute(
                """
                INSERT INTO poc_runs (
                    poc_id, owner_user_id, domain, title, hypothesis, mode, proven,
                    winner_label, duration_ms, code_sha256, promoted_playbook_id, summary_json, created_at
                ) VALUES (?, ?, ?, ?, ?, 'comparative_ab', ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    poc_id,
                    owner,
                    domain,
                    title,
                    hypothesis,
                    1 if winner is not None else 0,
                    winner_label,
                    winner["execution_ms"] if winner else 0.0,
                    hashlib.sha256(json.dumps(candidates, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest(),
                    promoted_playbook_id,
                    json.dumps(summary, ensure_ascii=False),
                    now,
                ),
            )
        return {
            "poc_id": poc_id,
            "domain": domain,
            "title": title,
            "proven": winner is not None,
            "winner": winner,
            "candidates": results,
            "promoted_playbook_id": promoted_playbook_id,
        }

    def _list_pocs(self, payload: dict[str, Any]) -> dict[str, Any]:
        owner = self._tenant()
        domain = str(payload.get("domain") or "").strip().lower()
        limit = max(1, min(int(payload.get("limit") or 30), 200))
        with self._connection() as conn:
            if domain:
                rows = conn.execute(
                    """
                    SELECT poc_id, domain, title, hypothesis, mode, proven, winner_label, duration_ms, promoted_playbook_id, created_at
                      FROM poc_runs WHERE owner_user_id = ? AND domain = ? ORDER BY created_at DESC LIMIT ?
                    """,
                    (owner, domain, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT poc_id, domain, title, hypothesis, mode, proven, winner_label, duration_ms, promoted_playbook_id, created_at
                      FROM poc_runs WHERE owner_user_id = ? ORDER BY created_at DESC LIMIT ?
                    """,
                    (owner, limit),
                ).fetchall()
        items = []
        for r in rows:
            d = dict(r)
            d["proven"] = bool(d["proven"])
            items.append(d)
        return {"pocs": items}

    def _get_poc(self, payload: dict[str, Any]) -> dict[str, Any]:
        owner = self._tenant()
        poc_id = str(payload.get("poc_id") or "").strip()
        with self._connection() as conn:
            row = conn.execute(
                "SELECT * FROM poc_runs WHERE poc_id = ? AND owner_user_id = ?",
                (poc_id, owner),
            ).fetchone()
        if row is None:
            raise PocNotFoundError(f"PoC kaydı bulunamadı: {poc_id}")
        d = dict(row)
        d["proven"] = bool(d["proven"])
        d["summary"] = json.loads(d.pop("summary_json", "{}") or "{}")
        return {"poc": d}

    def _list_anti_patterns(self, payload: dict[str, Any]) -> dict[str, Any]:
        owner = self._tenant()
        domain = str(payload.get("domain") or "").strip().lower()
        limit = max(1, min(int(payload.get("limit") or 30), 200))
        with self._connection() as conn:
            if domain:
                rows = conn.execute(
                    "SELECT * FROM poc_anti_patterns WHERE owner_user_id = ? AND domain = ? ORDER BY created_at DESC LIMIT ?",
                    (owner, domain, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM poc_anti_patterns WHERE owner_user_id = ? ORDER BY created_at DESC LIMIT ?",
                    (owner, limit),
                ).fetchall()
        return {"anti_patterns": [dict(r) for r in rows]}

    async def _run_property_fuzz(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Run Hypothesis (MPL-2.0) property-based fuzz testing with minimal counterexample shrinking."""
        target = str(payload.get("target") or "scada_4_20ma_and_crc16").strip()
        max_examples = max(10, min(500, int(payload.get("max_examples", 100))))

        if target == "custom":
            if payload.get("approved") is not True:
                raise PocApprovalRequired("Özel Hypothesis fuzz kodu çalıştırmak için approved=true gereklidir.")
            custom_code = str(payload.get("code") or "")
            validate_poc_python_code(custom_code, label="code")
            return await run_thread(partial(self._run_custom_hypothesis_sandbox, payload, custom_code, max_examples), logger)

        return await run_thread(partial(self._run_builtin_hypothesis_suite, target, max_examples), logger)

    def _run_builtin_hypothesis_suite(self, target: str, max_examples: int) -> dict[str, Any]:
        import hypothesis
        from hypothesis import HealthCheck, given, settings
        from hypothesis import strategies as st

        t0 = time.perf_counter()
        executed = 0

        if target == "scada_4_20ma_and_crc16":
            from app.plugins.scada_studio import (
                append_modbus_crc16,
                compute_modbus_crc16,
                scale_4_20ma,
            )

            @settings(max_examples=max_examples, database=None, suppress_health_check=[HealthCheck.too_slow])
            @given(
                ma=st.floats(min_value=-50.0, max_value=100.0, allow_nan=False, allow_infinity=False),
                emin=st.floats(min_value=-100.0, max_value=100.0, allow_nan=False, allow_infinity=False),
                span=st.floats(min_value=0.1, max_value=1000.0, allow_nan=False, allow_infinity=False),
                pdu=st.binary(min_size=2, max_size=32),
            )
            def check_scada_invariants(ma: float, emin: float, span: float, pdu: bytes) -> None:
                nonlocal executed
                executed += 1
                emax = emin + span
                val, status = scale_4_20ma(ma, emin, emax)
                assert emin - 1e-3 <= val <= emax + 1e-3
                if ma < 3.6:
                    assert status == "WIRE_BREAK_UNDER_3_6MA"
                elif ma > 20.5:
                    assert status == "OVERRANGE_ABOVE_20_5MA"
                else:
                    assert status == "OK"
                framed = append_modbus_crc16(pdu)
                recv_crc = framed[-2] | (framed[-1] << 8)
                assert recv_crc == compute_modbus_crc16(pdu)
                # residue property: CRC-16 over (pdu + crc_lsb_msb) is always 0!
                assert compute_modbus_crc16(framed) == 0

            check_scada_invariants()

        elif target == "sql_join_list_guard":
            from app.sql_join_guard import inspect_list_for_non_numeric

            @settings(max_examples=max_examples, database=None, suppress_health_check=[HealthCheck.too_slow])
            @given(
                nums=st.lists(st.integers(min_value=-10_000, max_value=10_000), min_size=1, max_size=15),
                rogue=st.text(alphabet="abcdefghijklmnopqrstuvwxyz_", min_size=1, max_size=12),
            )
            def check_sql_list_invariants(nums: list[int], rogue: str) -> None:
                nonlocal executed
                executed += 1
                clean_rep = inspect_list_for_non_numeric(nums, mode="strict", strict_integer=True)
                assert clean_rep["valid"] is True
                assert clean_rep["normalized_numbers"] == nums
                mixed_rep = inspect_list_for_non_numeric([*nums, rogue], mode="auto", strict_integer=True)
                assert mixed_rep["hard_error"] is True
                assert mixed_rep["invalid_count"] == 1
                assert mixed_rep["normalized_numbers"] == nums

            check_sql_list_invariants()

        elif target == "pricing_decimal_margin":
            from decimal import Decimal

            from app.plugins.shopify_cj import ShopifyCjPlugin

            with tempfile.TemporaryDirectory() as td:
                cj = ShopifyCjPlugin(store_path=Path(td) / "cj.json", database_path=Path(td) / "cj.db")

                @settings(max_examples=max_examples, database=None, suppress_health_check=[HealthCheck.too_slow])
                @given(
                    cost=st.decimals(min_value=Decimal("0.50"), max_value=Decimal("500.00"), places=2, allow_nan=False, allow_infinity=False),
                    ship=st.decimals(min_value=Decimal("0.00"), max_value=Decimal("100.00"), places=2, allow_nan=False, allow_infinity=False),
                    sale=st.decimals(min_value=Decimal("0.50"), max_value=Decimal("900.00"), places=2, allow_nan=False, allow_infinity=False),
                )
                def check_pricing_invariants(cost: Decimal, ship: Decimal, sale: Decimal) -> None:
                    nonlocal executed
                    executed += 1
                    res = cj._evaluate_pricing_sync(
                        {
                            "sku": "FUZZ-SKU",
                            "supplier_cost": str(cost),
                            "shipping_cost": str(ship),
                            "sale_price": str(sale),
                            "emit_alert": False,
                        }
                    )
                    if sale <= cost + ship:
                        assert res["safe_to_sell"] is False

                check_pricing_invariants()
        else:
            raise ValueError(
                f"Bilinmeyen fuzz hedefi: {target}. Seçenekler: scada_4_20ma_and_crc16, sql_join_list_guard, pricing_decimal_margin, custom"
            )

        return {
            "engine": f"Hypothesis {hypothesis.__version__} Property-Based Fuzzer (MPL-2.0)",
            "target": target,
            "proven": True,
            "examples_executed": executed,
            "shrunk_counterexample": None,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }

    def _run_custom_hypothesis_sandbox(
        self, payload: dict[str, Any], custom_code: str, max_examples: int
    ) -> dict[str, Any]:
        """Execute user-provided `check_property(x)` under Hypothesis inside an isolated sandbox."""
        validate_poc_python_code(custom_code, label="code")
        domain = str(payload.get("domain") or "fuzz_testing").strip().lower()[:64]
        title = str(payload.get("title") or "Hypothesis Fuzz Deneyi").strip()[:160]
        strategy_expr = _validate_hypothesis_strategy_expr(
            str(payload.get("strategy") or "st.integers(min_value=-1000, max_value=1000)")
        )

        harness = (
            "import sys, json\n"
            "sys.path.insert(0, '.')\n"
            "from hypothesis import given, settings, HealthCheck, strategies as st\n"
            "import user_fuzz\n"
            "count = 0\n"
            f"@settings(max_examples={max_examples}, database=None, suppress_health_check=[HealthCheck.too_slow])\n"
            f"@given(val={strategy_expr})\n"
            "def _runner(val):\n"
            "    global count\n"
            "    count += 1\n"
            "    user_fuzz.check_property(val)\n"
            "try:\n"
            "    _runner()\n"
            "    print('DP_FUZZ_JSON:' + json.dumps({'proven': True, 'examples': count}))\n"
            "except Exception as exc:\n"
            "    print('DP_FUZZ_JSON:' + json.dumps({'proven': False, 'examples': count, 'error': str(exc)[:600]}))\n"
            "    sys.exit(1)\n"
        )

        t0 = time.perf_counter()
        with tempfile.TemporaryDirectory(prefix="dp-hyp-fuzz-") as sdir:
            s_path = Path(sdir)
            (s_path / "user_fuzz.py").write_text(custom_code, encoding="utf-8")
            (s_path / "_run_fuzz.py").write_text(harness, encoding="utf-8")
            #Note: Python `-I` isolates user site, so pass site-packages via PYTHONPATH only for `hypothesis`!
            env = _isolated_subprocess_env(s_path)
            site_dirs = [p for p in sys.path if "site-packages" in p]
            if site_dirs:
                env["PYTHONPATH"] = os.pathsep.join(site_dirs)
            proc = subprocess.run(
                [sys.executable, "-I", "_run_fuzz.py"],
                cwd=s_path,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.MAX_TIMEOUT_SECONDS,
                check=False,
            )

        dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        parsed_res: dict[str, Any] = {"proven": proc.returncode == 0, "examples": 0, "error": proc.stderr[-400:]}
        for ln in (proc.stdout or "").splitlines():
            if ln.startswith("DP_FUZZ_JSON:"):
                parsed_res = json.loads(ln.removeprefix("DP_FUZZ_JSON:"))

        poc_id = f"poc-{uuid.uuid4().hex[:12]}"
        owner = self._tenant()
        now = _utc_now()
        proven = bool(parsed_res.get("proven"))
        with self._connection() as conn:
            conn.execute(
                "INSERT INTO poc_runs VALUES (?, ?, ?, ?, ?, 'hypothesis_fuzz', ?, ?, ?, ?, '', ?, ?)",
                (
                    poc_id,
                    owner,
                    domain,
                    title,
                    f"Hypothesis({strategy_expr})",
                    int(proven),
                    "hypothesis" if proven else "",
                    dur_ms,
                    hashlib.sha256(custom_code.encode("utf-8")).hexdigest(),
                    json.dumps(parsed_res, ensure_ascii=False),
                    now,
                ),
            )
            if not proven:
                conn.execute(
                    "INSERT INTO poc_anti_patterns VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        f"anti-{uuid.uuid4().hex[:12]}",
                        owner,
                        poc_id,
                        domain,
                        title,
                        str(parsed_res.get("error") or "Property violation"),
                        f"Hypothesis karşı-örneğini ({parsed_res.get('error', '')[:120]}) ele almadan üretime alma.",
                        now,
                    ),
                )

        return {
            "poc_id": poc_id,
            "proven": proven,
            "examples_executed": parsed_res.get("examples", 0),
            "shrunk_failure": None if proven else parsed_res.get("error"),
            "elapsed_ms": dur_ms,
        }
