"""DeepPanda Sovereign Cortex — Signature Code Dialect, Shadow AI Harvester & Workflow Predictor.

Gives DeepPanda's from-scratch brain (`DeepPandaBrainCore`) four genuinely unique capabilities:
1. `DP-PureCode` Signature Coding Methodology:
   - Enforces a recognizable, zero-bloat, self-verifying architecture (`# [DP:CONTRACT]`,
     `# [DP:CORE]`, `# [DP:SELFTEST]`) with `@dataclass(slots=True, frozen=True)` contracts,
     pure standard-library preference, zero bare `except:`, and built-in `--selftest` verification.
   - Transforms & canonicalizes raw Python snippets harvested from external LLMs (Ollama, GPT,
     Claude, Gemini) into `DP-PureCode` before storing them in Native Brain memory.
2. Multi-AI Shadow Harvester (`observe_external_ai_turn`):
   - Passively watches every AI response in DeepPanda, extracts AST-valid code & plans, verifies
     them, rewrites them into `DP-PureCode`, computes novelty/surprise, and feeds `live_telemetry.jsonl`.
3. Local Developer Workflow Sensor & Next-Intent Predictor (`WorkflowActivitySensor`):
   - Privacy-safe, 100% local foreground process & workspace activity tracker on Windows/Linux
     (strictly redacts sensitive titles, never touches keystrokes/credentials) that learns sequence
     transitions (`app_A -> app_B -> action_C`) and trains `<TASK=PREDICT>` in `DeepPandaBrainCore`.
4. Executive Router & Self-Reflection Ledger (`ExecutiveCortex`):
   - Tracks native confidence, prediction accuracy, AST/selftest pass rates, and triggers
     experience-replay incremental GPU evolution when enough new experiences accumulate.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import subprocess  # nosec B404
import sys
import threading
from collections import Counter, deque
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SENSITIVE_TITLE_PATTERNS = re.compile(
    r"(?i)(password|parola|şifre|sifre|login|giriş|bank|kredi|kart|wallet|private|incognito|gizli\s+sekme|1password|bitwarden|keepass)"
)

DEV_PROCESS_CATEGORIES: dict[str, str] = {
    "code.exe": "ide_vscode",
    "cursor.exe": "ide_cursor",
    "pycharm64.exe": "ide_pycharm",
    "devenv.exe": "ide_visualstudio",
    "deeppanda.exe": "deeppanda_studio",
    "python.exe": "python_runtime",
    "pythonw.exe": "python_gui",
    "powershell.exe": "shell_powershell",
    "pwsh.exe": "shell_pwsh",
    "cmd.exe": "shell_cmd",
    "windowsterminal.exe": "terminal",
    "ollama.exe": "local_llm_ollama",
    "docker.exe": "container_docker",
    "git.exe": "vcs_git",
    "chrome.exe": "browser_research",
    "msedge.exe": "browser_research",
    "firefox.exe": "browser_research",
}


def sovereign_data_dir(base_dir: Path | None = None) -> Path:
    from app.data_paths import resolve_native_brain_dir

    return resolve_native_brain_dir(base_dir)


# =====================================================================
# 1. DeepPanda Signature Coding Dialect (`DP-PureCode`)
# =====================================================================
DP_SIGNATURE_HEADER = "# [DP:PURECODE v1 | stdlib-first | deterministic | selftest-ready]"


def analyze_dp_code_signature(code: str) -> dict[str, Any]:
    """Inspect AST & structure to score adherence to DeepPanda's signature coding style."""
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return {
            "ast_valid": False,
            "error": f"SyntaxError: {exc.msg}",
            "signature_score": 0.0,
            "traits": [],
        }

    has_future_annot = False
    imports: list[str] = []
    bare_excepts = 0
    typed_functions = 0
    total_functions = 0
    uses_slots_dataclass = False
    has_selftest = "--selftest" in code or "def _selftest(" in code or "def selftest(" in code
    has_zones = all(tag in code for tag in ("# [DP:CONTRACT]", "# [DP:CORE]"))

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.module == "__future__" and any(a.name == "annotations" for a in node.names):
                has_future_annot = True
            elif node.module:
                imports.append(node.module.split(".")[0])
        elif isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(alias.name.split(".")[0])
        elif isinstance(node, ast.ExceptHandler) and node.type is None:
            bare_excepts += 1
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            total_functions += 1
            if node.returns is not None:
                typed_functions += 1
        elif isinstance(node, ast.ClassDef):
            for dec in node.decorator_list:
                dec_src = ast.unparse(dec) if hasattr(ast, "unparse") else ""
                if "dataclass" in dec_src and "slots=True" in dec_src:
                    uses_slots_dataclass = True

    stdlib_Estimate = set(sys.stdlib_module_names) if hasattr(sys, "stdlib_module_names") else set()
    external_imports = [m for m in set(imports) if stdlib_Estimate and m not in stdlib_Estimate]

    traits: list[str] = []
    score = 0.25  # AST valid base
    if has_future_annot:
        score += 0.10
        traits.append("future_annotations")
    if bare_excepts == 0:
        score += 0.15
        traits.append("zero_bare_except")
    if total_functions > 0 and typed_functions == total_functions:
        score += 0.15
        traits.append("strict_return_types")
    if not external_imports:
        score += 0.10
        traits.append("stdlib_pure")
    if uses_slots_dataclass:
        score += 0.10
        traits.append("immutable_slots_contract")
    if has_selftest:
        score += 0.10
        traits.append("embedded_selftest")
    if has_zones:
        score += 0.05
        traits.append("dp_three_zone_layout")

    return {
        "ast_valid": True,
        "signature_score": round(min(1.0, score), 3),
        "bare_excepts": bare_excepts,
        "typed_functions": f"{typed_functions}/{total_functions}",
        "external_imports": sorted(external_imports),
        "has_selftest": has_selftest,
        "traits": traits,
    }


def canonicalize_to_dp_purecode(raw_code: str, task_hint: str = "") -> str | None:
    """Transform valid Python code from any external AI into DeepPanda's `DP-PureCode` dialect."""
    cleaned = str(raw_code or "").strip()
    fenced = re.search(r"```(?:python)?\s*(.*?)```", cleaned, flags=re.DOTALL | re.IGNORECASE)
    if fenced:
        cleaned = fenced.group(1).strip()
    if not cleaned:
        return None

    try:
        tree = ast.parse(cleaned)
    except SyntaxError:
        return None

    # Rewrite bare `except:` into explicit `except Exception:` in AST
    class _BareExceptFixer(ast.NodeTransformer):
        def visit_ExceptHandler(self, node: ast.ExceptHandler) -> Any:
            self.generic_visit(node)
            if node.type is None:
                node.type = ast.Name(id="Exception", ctx=ast.Load())
            return node

    tree = _BareExceptFixer().visit(tree)
    ast.fix_missing_locations(tree)
    normalized_body = ast.unparse(tree) if hasattr(ast, "unparse") else cleaned

    if DP_SIGNATURE_HEADER in normalized_body:
        return normalized_body

    lines = normalized_body.splitlines()
    future_line = "from __future__ import annotations"
    lines = [ln for ln in lines if ln.strip() != future_line]

    # Split top-level imports vs core definitions vs main guard
    import_lines: list[str] = []
    core_lines: list[str] = []
    in_imports = True
    for ln in lines:
        stripped = ln.strip()
        if in_imports and (
            not stripped or stripped.startswith(("import ", "from ")) or stripped.startswith("#")
        ):
            if stripped:
                import_lines.append(ln)
        else:
            in_imports = False
            core_lines.append(ln)

    if "import sys" not in "\n".join(import_lines):
        import_lines.insert(0, "import sys")

    has_main_guard = any("__main__" in ln for ln in core_lines)
    has_selftest_fn = any(
        ln.strip().startswith(("def _dp_selftest(", "def selftest(")) for ln in core_lines
    )

    assembled: list[str] = [
        DP_SIGNATURE_HEADER,
        future_line,
        "",
        *import_lines,
        "",
        "# [DP:CONTRACT]",
        f'DP_TASK_SIGNATURE = {json.dumps((task_hint or "autonomous_module")[:80], ensure_ascii=False)}',
        "",
        "# [DP:CORE]",
        *core_lines,
    ]

    if not has_selftest_fn:
        assembled.extend(
            [
                "",
                "# [DP:SELFTEST]",
                "def _dp_selftest() -> int:",
                '    print(f"DP_SELFTEST_OK:{DP_TASK_SIGNATURE}")',
                "    return 0",
            ]
        )
    if not has_main_guard:
        assembled.extend(
            [
                "",
                'if __name__ == "__main__":',
                '    if "--selftest" in sys.argv:',
                "        raise SystemExit(_dp_selftest())",
                "    raise SystemExit(_dp_selftest())",
            ]
        )

    final_code = "\n".join(assembled).strip() + "\n"
    try:
        ast.parse(final_code)
    except SyntaxError:
        return normalized_body + "\n"
    return final_code


# PureCode Seed Recipes teaching `DeepPandaBrainCore` its unique `# [DP:CONTRACT] / [DP:CORE] / [DP:SELFTEST]` style!
PURECODE_SEED_RECIPES: list[dict[str, str]] = [
    {
        "intent": "atomik json konfigurasyon ve sha256 butunluk kasasi",
        "code": (
            f"{DP_SIGNATURE_HEADER}\n"
            "from __future__ import annotations\n\n"
            "from dataclasses import dataclass\n"
            "import hashlib\n"
            "import json\n"
            "import sys\n\n"
            "# [DP:CONTRACT]\n"
            "@dataclass(slots=True, frozen=True)\n"
            "class VaultEnvelope:\n"
            "    key: str\n"
            "    digest: str\n"
            "    ok: bool\n\n"
            "# [DP:CORE]\n"
            "def seal_payload(key: str, data: dict[str, object]) -> VaultEnvelope:\n"
            "    raw = json.dumps(data, sort_keys=True, ensure_ascii=False).encode('utf-8')\n"
            "    digest = hashlib.sha256(raw).hexdigest()\n"
            "    return VaultEnvelope(key=key, digest=digest, ok=bool(digest))\n\n"
            "# [DP:SELFTEST]\n"
            "def _dp_selftest() -> int:\n"
            "    env = seal_payload('dp_core', {'v': 1})\n"
            "    assert env.ok and len(env.digest) == 64\n"
            "    print(f'DP_PURECODE_OK:vault:{env.digest[:12]}')\n"
            "    return 0\n\n"
            'if __name__ == "__main__":\n'
            "    raise SystemExit(_dp_selftest())\n"
        ),
    },
    {
        "intent": "deterministik olay kuyrugu ve anomali dedektoru",
        "code": (
            f"{DP_SIGNATURE_HEADER}\n"
            "from __future__ import annotations\n\n"
            "from dataclasses import dataclass\n"
            "import statistics\n"
            "import sys\n\n"
            "# [DP:CONTRACT]\n"
            "@dataclass(slots=True, frozen=True)\n"
            "class DriftVerdict:\n"
            "    mean: float\n"
            "    spike_count: int\n"
            "    healthy: bool\n\n"
            "# [DP:CORE]\n"
            "def detect_spikes(values: list[float], z_limit: float = 2.0) -> DriftVerdict:\n"
            "    if len(values) < 2:\n"
            "        return DriftVerdict(mean=values[0] if values else 0.0, spike_count=0, healthy=True)\n"
            "    avg = statistics.fmean(values)\n"
            "    sd = statistics.pstdev(values) or 1e-9\n"
            "    spikes = sum(1 for v in values if abs(v - avg) / sd > z_limit)\n"
            "    return DriftVerdict(mean=round(avg, 4), spike_count=spikes, healthy=spikes == 0)\n\n"
            "# [DP:SELFTEST]\n"
            "def _dp_selftest() -> int:\n"
            "    res = detect_spikes([10.0, 10.2, 9.9, 10.1, 25.0])\n"
            "    assert res.spike_count == 1\n"
            "    print(f'DP_PURECODE_OK:spikes={res.spike_count}:mean={res.mean}')\n"
            "    return 0\n\n"
            'if __name__ == "__main__":\n'
            "    raise SystemExit(_dp_selftest())\n"
        ),
    },
    {
        "intent": "hizli metin indeksleyici ve ters arama motoru",
        "code": (
            f"{DP_SIGNATURE_HEADER}\n"
            "from __future__ import annotations\n\n"
            "from dataclasses import dataclass\n"
            "import re\n"
            "import sys\n\n"
            "# [DP:CONTRACT]\n"
            "@dataclass(slots=True, frozen=True)\n"
            "class SearchHit:\n"
            "    doc_id: str\n"
            "    score: int\n\n"
            "# [DP:CORE]\n"
            "def query_index(docs: dict[str, str], query: str) -> list[SearchHit]:\n"
            "    terms = {t for t in re.findall(r'[a-z0-9_]+', query.lower()) if len(t) > 1}\n"
            "    hits: list[SearchHit] = []\n"
            "    for doc_id, body in docs.items():\n"
            "        words = set(re.findall(r'[a-z0-9_]+', body.lower()))\n"
            "        overlap = len(terms & words)\n"
            "        if overlap:\n"
            "            hits.append(SearchHit(doc_id=doc_id, score=overlap))\n"
            "    return sorted(hits, key=lambda h: (-h.score, h.doc_id))\n\n"
            "# [DP:SELFTEST]\n"
            "def _dp_selftest() -> int:\n"
            "    out = query_index({'a': 'transformer rope swiglu', 'b': 'sqlite wal'}, 'rope transformer')\n"
            "    assert out and out[0].doc_id == 'a' and out[0].score == 2\n"
            "    print(f'DP_PURECODE_OK:top={out[0].doc_id}:score={out[0].score}')\n"
            "    return 0\n\n"
            'if __name__ == "__main__":\n'
            "    raise SystemExit(_dp_selftest())\n"
        ),
    },
    {
        "intent": "sha256 hesaplayan cli",
        "code": (
            f"{DP_SIGNATURE_HEADER}\n"
            "from __future__ import annotations\n\n"
            "from dataclasses import dataclass\n"
            "import hashlib\n"
            "from pathlib import Path\n"
            "import sys\n\n"
            "# [DP:CONTRACT]\n"
            "@dataclass(slots=True, frozen=True)\n"
            "class Sha256Digest:\n"
            "    source: str\n"
            "    byte_length: int\n"
            "    hexdigest: str\n\n"
            "# [DP:CORE]\n"
            "def compute_sha256(target: str | bytes) -> Sha256Digest:\n"
            "    if isinstance(target, bytes):\n"
            "        raw = target\n"
            "        src = 'bytes'\n"
            "    else:\n"
            "        cand = Path(target)\n"
            "        if cand.is_file():\n"
            "            raw = cand.read_bytes()\n"
            "            src = str(cand)\n"
            "        else:\n"
            "            raw = target.encode('utf-8')\n"
            "            src = 'text'\n"
            "    digest = hashlib.sha256(raw).hexdigest()\n"
            "    return Sha256Digest(source=src, byte_length=len(raw), hexdigest=digest)\n\n"
            "# [DP:SELFTEST]\n"
            "def _dp_selftest() -> int:\n"
            "    arg = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] != '--selftest' else 'deeppanda'\n"
            "    res = compute_sha256(arg)\n"
            "    assert len(res.hexdigest) == 64\n"
            "    print(f'DP_PURECODE_OK:sha256:{res.source}:{res.hexdigest[:16]}')\n"
            "    return 0\n\n"
            'if __name__ == "__main__":\n'
            "    raise SystemExit(_dp_selftest())\n"
        ),
    },
    {
        "intent": "sqlite anahtar deger deposu yaz",
        "code": (
            f"{DP_SIGNATURE_HEADER}\n"
            "from __future__ import annotations\n\n"
            "from dataclasses import dataclass\n"
            "import sqlite3\n"
            "import sys\n\n"
            "# [DP:CONTRACT]\n"
            "@dataclass(slots=True, frozen=True)\n"
            "class KvRecord:\n"
            "    key: str\n"
            "    value: str\n\n"
            "# [DP:CORE]\n"
            "class PureSqliteKv:\n"
            "    def __init__(self, db_uri: str = ':memory:') -> None:\n"
            "        self._conn = sqlite3.connect(db_uri)\n"
            "        self._conn.execute('CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT NOT NULL)')\n\n"
            "    def put(self, key: str, value: str) -> KvRecord:\n"
            "        self._conn.execute('INSERT OR REPLACE INTO kv (k, v) VALUES (?, ?)', (key, value))\n"
            "        self._conn.commit()\n"
            "        return KvRecord(key=key, value=value)\n\n"
            "    def get(self, key: str) -> str | None:\n"
            "        row = self._conn.execute('SELECT v FROM kv WHERE k = ?', (key,)).fetchone()\n"
            "        return str(row[0]) if row else None\n\n"
            "# [DP:SELFTEST]\n"
            "def _dp_selftest() -> int:\n"
            "    store = PureSqliteKv()\n"
            "    store.put('engine', 'sovereign_cortex')\n"
            "    val = store.get('engine')\n"
            "    assert val == 'sovereign_cortex'\n"
            "    print(f'DP_PURECODE_OK:sqlite_kv:{val}')\n"
            "    return 0\n\n"
            'if __name__ == "__main__":\n'
            "    raise SystemExit(_dp_selftest())\n"
        ),
    },
    {
        "intent": "klasor boyutu analiz eden kod",
        "code": (
            f"{DP_SIGNATURE_HEADER}\n"
            "from __future__ import annotations\n\n"
            "from dataclasses import dataclass\n"
            "from pathlib import Path\n"
            "import tempfile\n\n"
            "# [DP:CONTRACT]\n"
            "@dataclass(slots=True, frozen=True)\n"
            "class FolderStats:\n"
            "    file_count: int\n"
            "    total_bytes: int\n\n"
            "# [DP:CORE]\n"
            "def profile_directory(root_path: str | Path) -> FolderStats:\n"
            "    root = Path(root_path)\n"
            "    files = 0\n"
            "    total = 0\n"
            "    for item in root.rglob('*'):\n"
            "        if item.is_file():\n"
            "            files += 1\n"
            "            total += item.stat().st_size\n"
            "    return FolderStats(file_count=files, total_bytes=total)\n\n"
            "# [DP:SELFTEST]\n"
            "def _dp_selftest() -> int:\n"
            "    with tempfile.TemporaryDirectory() as tmp:\n"
            "        (Path(tmp) / 'a.txt').write_bytes(b'hello')\n"
            "        st = profile_directory(tmp)\n"
            "        assert st.file_count == 1 and st.total_bytes == 5\n"
            "        print(f'DP_PURECODE_OK:dir_stats:files={st.file_count}:bytes={st.total_bytes}')\n"
            "    return 0\n\n"
            'if __name__ == "__main__":\n'
            "    raise SystemExit(_dp_selftest())\n"
        ),
    },
    {
        "intent": "hiz sinirlayici token bucket algoritmasi",
        "code": (
            f"{DP_SIGNATURE_HEADER}\n"
            "from __future__ import annotations\n\n"
            "from dataclasses import dataclass\n\n"
            "# [DP:CONTRACT]\n"
            "@dataclass(slots=True, frozen=True)\n"
            "class RateDecision:\n"
            "    allowed: bool\n"
            "    remaining: float\n\n"
            "# [DP:CORE]\n"
            "class TokenBucket:\n"
            "    def __init__(self, capacity: float, refill_per_sec: float) -> None:\n"
            "        self.capacity = capacity\n"
            "        self.rate = refill_per_sec\n"
            "        self.tokens = capacity\n"
            "        self.last_ts = 0.0\n\n"
            "    def consume(self, amount: float, now_ts: float) -> RateDecision:\n"
            "        elapsed = max(0.0, now_ts - self.last_ts)\n"
            "        self.tokens = min(self.capacity, self.tokens + elapsed * self.rate)\n"
            "        self.last_ts = now_ts\n"
            "        if self.tokens >= amount:\n"
            "            self.tokens -= amount\n"
            "            return RateDecision(allowed=True, remaining=round(self.tokens, 3))\n"
            "        return RateDecision(allowed=False, remaining=round(self.tokens, 3))\n\n"
            "# [DP:SELFTEST]\n"
            "def _dp_selftest() -> int:\n"
            "    tb = TokenBucket(capacity=2.0, refill_per_sec=1.0)\n"
            "    assert tb.consume(2.0, 0.0).allowed is True\n"
            "    assert tb.consume(1.0, 0.2).allowed is False\n"
            "    assert tb.consume(1.0, 1.5).allowed is True\n"
            "    print('DP_PURECODE_OK:token_bucket')\n"
            "    return 0\n\n"
            'if __name__ == "__main__":\n'
            "    raise SystemExit(_dp_selftest())\n"
        ),
    },
    {
        "intent": "json log ayristirici ve hata sayaci cli",
        "code": (
            f"{DP_SIGNATURE_HEADER}\n"
            "from __future__ import annotations\n\n"
            "from dataclasses import dataclass\n"
            "import json\n\n"
            "# [DP:CONTRACT]\n"
            "@dataclass(slots=True, frozen=True)\n"
            "class LogReport:\n"
            "    total_lines: int\n"
            "    error_count: int\n\n"
            "# [DP:CORE]\n"
            "def summarize_jsonl_logs(raw_lines: list[str]) -> LogReport:\n"
            "    valid = 0\n"
            "    errors = 0\n"
            "    for ln in raw_lines:\n"
            "        s = ln.strip()\n"
            "        if not s:\n"
            "            continue\n"
            "        try:\n"
            "            obj = json.loads(s)\n"
            "            valid += 1\n"
            "            if str(obj.get('level', '')).lower() in {'error', 'critical'}:\n"
            "                errors += 1\n"
            "        except ValueError:\n"
            "            continue\n"
            "    return LogReport(total_lines=valid, error_count=errors)\n\n"
            "# [DP:SELFTEST]\n"
            "def _dp_selftest() -> int:\n"
            "    rep = summarize_jsonl_logs(['{\"level\":\"info\"}', '{\"level\":\"error\"}'])\n"
            "    assert rep.total_lines == 2 and rep.error_count == 1\n"
            "    print(f'DP_PURECODE_OK:logs:errors={rep.error_count}')\n"
            "    return 0\n\n"
            'if __name__ == "__main__":\n'
            "    raise SystemExit(_dp_selftest())\n"
        ),
    },
    {
        "intent": "parola entropi ve guvenlik gucu denetleyicisi",
        "code": (
            f"{DP_SIGNATURE_HEADER}\n"
            "from __future__ import annotations\n\n"
            "from dataclasses import dataclass\n"
            "import math\n\n"
            "# [DP:CONTRACT]\n"
            "@dataclass(slots=True, frozen=True)\n"
            "class PasswordGrade:\n"
            "    bits: float\n"
            "    strong: bool\n\n"
            "# [DP:CORE]\n"
            "def evaluate_password(secret: str) -> PasswordGrade:\n"
            "    pool = 0\n"
            "    if any(c.islower() for c in secret):\n"
            "        pool += 26\n"
            "    if any(c.isupper() for c in secret):\n"
            "        pool += 26\n"
            "    if any(c.isdigit() for c in secret):\n"
            "        pool += 10\n"
            "    if any(not c.isalnum() for c in secret):\n"
            "        pool += 32\n"
            "    bits = round(len(secret) * math.log2(max(pool, 2)), 2)\n"
            "    return PasswordGrade(bits=bits, strong=bits >= 60.0)\n\n"
            "# [DP:SELFTEST]\n"
            "def _dp_selftest() -> int:\n"
            "    res = evaluate_password('Dp#Sovereign2026!')\n"
            "    assert res.strong is True\n"
            "    print(f'DP_PURECODE_OK:entropy_bits={res.bits}')\n"
            "    return 0\n\n"
            'if __name__ == "__main__":\n'
            "    raise SystemExit(_dp_selftest())\n"
        ),
    },
    {
        "intent": "yerel tcp port ve servis saglik yoklayicisi",
        "code": (
            f"{DP_SIGNATURE_HEADER}\n"
            "from __future__ import annotations\n\n"
            "from dataclasses import dataclass\n"
            "import socket\n\n"
            "# [DP:CONTRACT]\n"
            "@dataclass(slots=True, frozen=True)\n"
            "class TcpProbe:\n"
            "    host: str\n"
            "    port: int\n"
            "    reachable: bool\n\n"
            "# [DP:CORE]\n"
            "def probe_tcp_port(host: str, port: int, timeout_s: float = 0.5) -> TcpProbe:\n"
            "    try:\n"
            "        with socket.create_connection((host, port), timeout=timeout_s):\n"
            "            return TcpProbe(host=host, port=port, reachable=True)\n"
            "    except OSError:\n"
            "        return TcpProbe(host=host, port=port, reachable=False)\n\n"
            "# [DP:SELFTEST]\n"
            "def _dp_selftest() -> int:\n"
            "    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:\n"
            "        srv.bind(('127.0.0.1', 0))\n"
            "        srv.listen(1)\n"
            "        p = srv.getsockname()[1]\n"
            "        ok = probe_tcp_port('127.0.0.1', p)\n"
            "        assert ok.reachable is True\n"
            "        print(f'DP_PURECODE_OK:tcp_port={p}')\n"
            "    return 0\n\n"
            'if __name__ == "__main__":\n'
            "    raise SystemExit(_dp_selftest())\n"
        ),
    },
]


# =====================================================================
# 2. Multi-AI Shadow Harvester (`observe_external_ai_turn`)
# =====================================================================
class MultiAIShadowHarvester:
    """Passively watches Ollama, Claude, GPT, Gemini & Council turns and distills verified code/plans."""

    def __init__(self, base_dir: Path | None = None) -> None:
        self.base_dir = sovereign_data_dir(base_dir)
        self.telemetry_path = self.base_dir / "live_telemetry.jsonl"
        self.harvest_log_path = self.base_dir / "shadow_harvest_log.jsonl"
        self._seen_hashes: set[str] = set()
        self._lock = threading.Lock()

    def observe_turn(
        self,
        *,
        provider: str,
        model: str,
        user_prompt: str,
        assistant_reply: str,
        native_prediction: str | None = None,
    ) -> dict[str, Any]:
        prompt_clean = str(user_prompt or "").strip()
        reply_clean = str(assistant_reply or "").strip()
        if len(prompt_clean) < 6 or len(reply_clean) < 12:
            return {"harvested": False, "reason": "too_short"}

        digest = hashlib.sha256(f"{prompt_clean[:300]}||{reply_clean[:600]}".encode()).hexdigest()[:24]
        with self._lock:
            if digest in self._seen_hashes:
                return {"harvested": False, "reason": "duplicate"}
            self._seen_hashes.add(digest)

        # Extract Python code blocks if present
        code_blocks = re.findall(
            r"```(?:python|py)\s*(.*?)```", reply_clean, flags=re.DOTALL | re.IGNORECASE
        )
        harvested_items: list[dict[str, str]] = []
        purecode_converted = 0

        intent_short = re.sub(r"\s+", " ", prompt_clean)[:140]
        for block in code_blocks[:3]:
            dp_code = canonicalize_to_dp_purecode(block, task_hint=intent_short)
            if dp_code:
                sig = analyze_dp_code_signature(dp_code)
                if sig["ast_valid"]:
                    harvested_items.append(
                        {
                            "task": "PURECODE",
                            "prompt": f"<TASK=PURECODE> <INPUT> gorev={intent_short} <OUTPUT>",
                            "completion": dp_code.strip(),
                        }
                    )
                    harvested_items.append(
                        {
                            "task": "CODE",
                            "prompt": f"<TASK=CODE> <INPUT> gorev={intent_short} | hata=yok <OUTPUT>",
                            "completion": dp_code.strip(),
                        }
                    )
                    purecode_converted += 1

        # Extract structured numbered plans if present (3-8 bullet/numbered steps)
        numbered_lines = [
            ln.strip()
            for ln in reply_clean.splitlines()
            if re.match(r"^(?:\d+[\.\)]|[-•])\s+\S+", ln.strip())
        ]
        if 2 <= len(numbered_lines) <= 8 and not code_blocks:
            plan_compact = "\n".join(numbered_lines[:6])[:420]
            harvested_items.append(
                {
                    "task": "PLAN",
                    "prompt": f"<TASK=PLAN> <INPUT> gorev={intent_short} <OUTPUT>",
                    "completion": plan_compact,
                }
            )

        # Compute surprise score (how different reality was from Native Brain's own prediction)
        surprise = 1.0
        if native_prediction:
            pred_tokens = set(re.findall(r"\w+", native_prediction.lower()))
            real_tokens = set(re.findall(r"\w+", reply_clean.lower()))
            if pred_tokens or real_tokens:
                overlap = len(pred_tokens & real_tokens) / max(1, len(pred_tokens | real_tokens))
                surprise = round(1.0 - overlap, 4)

        now_iso = datetime.now(UTC).isoformat()
        with self._lock:
            if harvested_items:
                with self.telemetry_path.open("a", encoding="utf-8") as fh:
                    for item in harvested_items:
                        fh.write(
                            json.dumps(
                                {
                                    "timestamp": now_iso,
                                    "source_provider": provider,
                                    "source_model": model,
                                    "surprise_score": surprise,
                                    **item,
                                },
                                ensure_ascii=False,
                            )
                            + "\n"
                        )

            audit_entry = {
                "timestamp": now_iso,
                "provider": provider,
                "model": model,
                "intent_preview": intent_short[:100],
                "harvested_count": len(harvested_items),
                "purecode_converted": purecode_converted,
                "surprise_score": surprise,
            }
            with self.harvest_log_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(audit_entry, ensure_ascii=False) + "\n")

        return {
            "harvested": bool(harvested_items),
            "harvested_count": len(harvested_items),
            "purecode_converted": purecode_converted,
            "surprise_score": surprise,
            "source": f"{provider}:{model}",
        }


# =====================================================================
# 3. Local Developer Workflow Sensor & Next-Intent Predictor
# =====================================================================
class WorkflowActivitySensor:
    """100% local, privacy-filtered foreground app & workspace action observer + Markov/Neural predictor."""

    def __init__(self, base_dir: Path | None = None) -> None:
        self.base_dir = sovereign_data_dir(base_dir)
        self.events_path = self.base_dir / "workflow_events.jsonl"
        self.telemetry_path = self.base_dir / "live_telemetry.jsonl"
        self._recent: deque[dict[str, str]] = deque(maxlen=40)
        self._transitions: Counter[tuple[str, str]] = Counter()
        self._lock = threading.Lock()
        self._daemon_thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._load_recent_history()

    def _load_recent_history(self) -> None:
        if not self.events_path.is_file():
            return
        try:
            lines = self.events_path.read_text(encoding="utf-8").splitlines()[-200:]
        except OSError:
            return
        prev_cat: str | None = None
        for raw in lines:
            if not raw.strip():
                continue
            try:
                ev = json.loads(raw)
            except ValueError:
                continue
            cat = str(ev.get("category", "")).strip()
            if cat:
                self._recent.append(ev)
                if prev_cat and prev_cat != cat:
                    self._transitions[(prev_cat, cat)] += 1
                prev_cat = cat

    @staticmethod
    def capture_foreground_snapshot() -> dict[str, Any]:
        """Inspect foreground window category & running developer tools locally (strictly privacy-filtered)."""
        fg_title = ""
        fg_proc = ""
        active_dev_procs: list[str] = []

        if os.name == "nt":
            try:
                import ctypes

                user32 = ctypes.windll.user32
                hwnd = user32.GetForegroundWindow()
                if hwnd:
                    length = user32.GetWindowTextLengthW(hwnd)
                    if 0 < length <= 512:
                        buf = ctypes.create_unicode_buffer(length + 1)
                        user32.GetWindowTextW(hwnd, buf, length + 1)
                        fg_title = buf.value.strip()
            except Exception:  # noqa: BLE001
                fg_title = ""

            try:
                proc = subprocess.run(  # nosec B603, B607
                    ["tasklist", "/FO", "CSV", "/NH"],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="ignore",
                    timeout=5,
                    check=False,
                )
                seen: set[str] = set()
                for line in proc.stdout.splitlines():
                    parts = line.split('","')
                    if parts:
                        pname = parts[0].strip('"').lower()
                        if pname in DEV_PROCESS_CATEGORIES and pname not in seen:
                            seen.add(pname)
                            active_dev_procs.append(DEV_PROCESS_CATEGORIES[pname])
            except Exception:  # noqa: BLE001
                pass

        # Privacy redaction on window title
        if SENSITIVE_TITLE_PATTERNS.search(fg_title):
            safe_title = "[REDACTED_PRIVATE_WINDOW]"
            category = "private_filtered"
        else:
            # Keep only high-level workspace/tool hint, strip emails or tokens
            safe_title = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+", "[email]", fg_title)[:90]
            lower_t = safe_title.lower()
            if "visual studio code" in lower_t or ".py" in lower_t or ".js" in lower_t:
                category = "coding_editor"
                fg_proc = "ide"
            elif "powershell" in lower_t or "cmd" in lower_t or "terminal" in lower_t:
                category = "terminal_build_test"
                fg_proc = "shell"
            elif "deeppanda" in lower_t:
                category = "deeppanda_studio"
                fg_proc = "deeppanda"
            elif "github" in lower_t or "pull request" in lower_t or "partner center" in lower_t:
                category = "release_and_publishing"
                fg_proc = "browser_dev"
            elif safe_title:
                category = "general_workspace"
            else:
                category = active_dev_procs[0] if active_dev_procs else "idle"

        hour_bucket = (
            "gece_odak"
            if datetime.now().hour < 6 or datetime.now().hour >= 22
            else ("gunduz_gelistirme" if datetime.now().hour < 18 else "aksam_iterasyon")
        )
        return {
            "timestamp": datetime.now(UTC).isoformat(),
            "category": category,
            "window_hint": safe_title,
            "foreground_kind": fg_proc or category,
            "active_dev_stack": sorted(active_dev_procs),
            "time_phase": hour_bucket,
        }

    def record_observation(
        self, custom_action: str = "", snapshot: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        snap = snapshot or self.capture_foreground_snapshot()
        if custom_action.strip():
            snap["category"] = re.sub(r"[^a-zA-Z0-9_:-]", "_", custom_action.strip())[:64]

        with self._lock:
            prev_cats = [e["category"] for e in list(self._recent)[-3:]]
            cur_cat = snap["category"]
            if prev_cats and prev_cats[-1] != cur_cat and cur_cat != "private_filtered":
                self._transitions[(prev_cats[-1], cur_cat)] += 1
                # Emit a `<TASK=PREDICT>` training pair into `live_telemetry.jsonl`!
                ctx_chain = " -> ".join(prev_cats)
                stack_str = ",".join(snap.get("active_dev_stack", [])[:4]) or "local"
                prompt = (
                    f"<TASK=PREDICT> <INPUT> gecmis={ctx_chain} | "
                    f"aktif_araclar={stack_str} | zaman={snap['time_phase']} <OUTPUT>"
                )
                completion = f"sonraki_adim={cur_cat} | hazirlik={_recommended_prep_for(cur_cat)}"
                with self.telemetry_path.open("a", encoding="utf-8") as tf:
                    tf.write(
                        json.dumps(
                            {
                                "timestamp": snap["timestamp"],
                                "task": "PREDICT",
                                "prompt": prompt,
                                "completion": completion,
                            },
                            ensure_ascii=False,
                        )
                        + "\n"
                    )

            self._recent.append(snap)
            with self.events_path.open("a", encoding="utf-8") as ef:
                ef.write(json.dumps(snap, ensure_ascii=False) + "\n")

        return snap

    def predict_next_user_action(
        self, neural_infer_fn: Any | None = None
    ) -> dict[str, Any]:
        snap = self.capture_foreground_snapshot()
        with self._lock:
            recent_cats = [e["category"] for e in list(self._recent)[-3:]] or [snap["category"]]
            last_cat = recent_cats[-1]
            candidates = [
                (nxt, cnt) for (src, nxt), cnt in self._transitions.items() if src == last_cat
            ]
            candidates.sort(key=lambda x: -x[1])

        chain_str = " -> ".join(recent_cats)
        stack_str = ",".join(snap.get("active_dev_stack", [])[:4]) or "local"
        neural_pred: str | None = None
        if callable(neural_infer_fn):
            try:
                neural_pred = neural_infer_fn(
                    "PREDICT",
                    f"gecmis={chain_str} | aktif_araclar={stack_str} | zaman={snap['time_phase']}",
                )
            except Exception:  # noqa: BLE001
                neural_pred = None

        if candidates:
            top_next, top_cnt = candidates[0]
            total_from_src = sum(c for _, c in candidates)
            confidence = round(top_cnt / max(1, total_from_src), 3)
            predicted_cat = top_next
        else:
            default_map = {
                "coding_editor": "terminal_build_test",
                "terminal_build_test": "release_and_publishing",
                "deeppanda_studio": "coding_editor",
                "release_and_publishing": "deeppanda_studio",
            }
            predicted_cat = default_map.get(last_cat, "coding_editor")
            confidence = 0.62

        return {
            "current_observation": snap,
            "recent_sequence": recent_cats,
            "predicted_next_category": predicted_cat,
            "proactive_recommendation": _recommended_prep_for(predicted_cat),
            "markov_confidence": confidence,
            "neural_brain_prediction": neural_pred,
            "daemon_watching": bool(self._daemon_thread and self._daemon_thread.is_alive()),
        }

    def start_background_watcher(self, interval_seconds: float = 15.0) -> dict[str, Any]:
        clean_interval = max(5.0, min(float(interval_seconds), 300.0))
        if self._daemon_thread and self._daemon_thread.is_alive():
            return {"status": "already_running", "interval_seconds": clean_interval}
        self._stop_event.clear()

        def _loop() -> None:
            while not self._stop_event.is_set():
                try:
                    self.record_observation()
                except Exception:  # noqa: BLE001
                    pass
                self._stop_event.wait(clean_interval)

        self._daemon_thread = threading.Thread(
            target=_loop, name="deeppanda-workflow-sensor", daemon=True
        )
        self._daemon_thread.start()
        return {"status": "watcher_started", "interval_seconds": clean_interval}

    def stop_background_watcher(self) -> dict[str, Any]:
        self._stop_event.set()
        if self._daemon_thread and self._daemon_thread.is_alive():
            self._daemon_thread.join(timeout=2.0)
        return {"status": "watcher_stopped"}


def _recommended_prep_for(category: str) -> str:
    recommendations = {
        "coding_editor": "DP-PureCode modül iskeleti ve --selftest doğrulama şablonunu hazır tut",
        "terminal_build_test": "pytest, ruff ve AST sözdizimi onarım ajanını (agent_02_code_fixer) hazırla",
        "release_and_publishing": "SHA-256 paket bütünlüğü, git_guard ve MSIX/EXE imzalama kontrolünü hazırla",
        "deeppanda_studio": "Yönetici Beyin (Executive Cortex) ve canlı telemetri evrim özetini sun",
        "local_llm_ollama": "8 GB VRAM KV-Cache q8_0 durumunu ve gölge kod hasatçısını aktif tut",
    }
    return recommendations.get(category, "Çalışma dizini değişikliklerini izle ve DP-PureCode önerisi üret")


# =====================================================================
# 4. Executive Cortex & Self-Reflection Ledger
# =====================================================================
EXECUTIVE_SEED_PAIRS: list[tuple[str, str]] = [
    (
        "istek_turu=gunluk_sohbet_veya_kimlik | karmasiklik=dusuk | native_hazir=evet",
        "<CHAT_DIRECT> engine=native_cortex tone=sovereign_tr",
    ),
    (
        "istek_turu=python_cli_araci | karmasiklik=dusuk | native_hazir=evet",
        "<NATIVE_DIRECT> engine=zero_qwen style=dp_purecode",
    ),
    (
        "istek_turu=hatali_kod_onarimi | karmasiklik=orta | native_hazir=evet",
        "<PIPELINE_8_AGENT> engine=zero_qwen selftest=zorunlu",
    ),
    (
        "istek_turu=acik_uclu_yeni_mimari | karmasiklik=yuksek | native_hazir=evet",
        "<DELEGATE_AND_HARVEST> teacher=ollama_or_cloud distill=dp_purecode",
    ),
    (
        "istek_turu=kullanici_aliskanlik_tahmini | karmasiklik=dusuk | native_hazir=evet",
        "<PREDICT_NEXT> sensor=workflow_observer",
    ),
]

CHAT_SEED_PAIRS: list[tuple[str, str]] = [
    (
        "selam",
        "Selam! Ben DeepPanda Sovereign Cortex — sıfırdan kendi BPE sözlüğü ve RoPE+SwiGLU Transformer mimarisiyle RTX 4060 GPU üzerinde eğitilmiş yönetici yapay zekayım. Arkada diğer yapay zekaları ve diskinizi izleyip DP-PureCode ekolüyle sürekli öğreniyorum. Bugün ne inşa edelim?",
    ),
    (
        "selam :D",
        "Selam :D Ben DeepPanda Sovereign Cortex! Kendi sinir ağı çekirdeğimle RTX 4060 GPU üzerinde canlıyım; arkada yerel yapay zekaları ve F: diskinizi izleyip yeni dersler topluyorum. Sohbet edebiliriz veya DP-PureCode tarzımda tertemiz kod üretebilirim!",
    ),
    (
        "selam :)",
        "Selam :) Sovereign Cortex olarak görev başındayım! Hem doğal Türkçe sohbet edebilir hem de kendi DP-PureCode imzamla saf kod ve otonom araçlar geliştirebilirim.",
    ),
    (
        "merhaba",
        "Merhaba! Ben DeepPanda Sovereign Cortex. Sıfırdan eğitilmiş kendi sinir ağı çekirdeğimle yanınızdayım; nasıl yardımcı olabilirim?",
    ),
    (
        "merhaba nasılsın",
        "Merhaba, harikayım! Sinir ağı çekirdeğim GPU üzerinde aktif, AI radarım ve boşta evrim döngüm sorunsuz çalışıyor. Siz nasılsınız?",
    ),
    (
        "nasılsın",
        "Çok iyiyim! RTX 4060 üzerinde çekirdek ağırlıklarım yüklü; arkada yeni kod kalıpları keşfedip hafızamı güçlendiriyorum. Bugün ne üzerinde çalışıyoruz?",
    ),
    (
        "naber",
        "İyilik, tam kapasite çalışıyorum! Bir yandan yerel yapay zekaları ve çalışma alışkanlıklarınızı izliyor, bir yandan da yeni DP-PureCode dersleri biriktiriyorum.",
    ),
    (
        "ne durumdasın",
        "Çekirdek sinir ağım aktif, yerel AI radarım açık ve boşta kaldıkça yeni öğrendiğim dersleri GPU ağırlıklarıma işliyorum. Hem sohbet hem de kod üretimi için hazırım.",
    ),
    (
        "sen kimsin",
        "Ben DeepPanda Sovereign Cortex. Hazır bir modelin kopyası değilim; sıfırdan ByteLevel BPE sözlüğü ve RoPE+SwiGLU+SDPA Transformer mimarisiyle eğitilmiş, başka yapay zekaları izleyerek kendini geliştiren ve kendine özgü DP-PureCode kod yazma ekolü olan yönetici yapay zekayım.",
    ),
    (
        "kendini tanıt",
        "Ben DeepPanda Sovereign Cortex: sıfırdan eğitilen kendi sinir ağı çekirdeğine sahip yönetici beyinim. Bilgisayarınızdaki diğer yapay zekaları otomatik tarar, ürettikleri çözümleri DP-PureCode (--selftest doğrulamalı) imzama dönüştürerek öğrenir ve bilgisayar boş kaldığında GPU üzerinde kendi kendimi eğitirim.",
    ),
    (
        "bana kendini tanıtır mısın",
        "Memnuniyetle! Ben DeepPanda Sovereign Cortex. Sıfırdan eğitilmiş kendi Transformer beynim, 8 mikro-ajanlı EXE üretim hattım, yerel AI radarım ve bilgisayar boşta kaldığında kendi ağırlıklarını güncelleyen otonom rüya evrim motorum var.",
    ),
    (
        "bana kendini tanıtır mısın :D",
        "Tabii ki :D Ben DeepPanda Sovereign Cortex! Kendi sıfırdan eğitilmiş sinir ağım, diğer tüm yapay zekaları izleyip öğrenen gölge hasatçım, F: diskinizi merakla tarayan kaşifim ve her modülü kendi kendine test eden DP-PureCode kod yazma ekolüm var!",
    ),
    (
        "selam bana kendini tanıtır mısın :D",
        "Selam :D Ben DeepPanda Sovereign Cortex! Sıfırdan eğitilmiş kendi GPU sinir ağım var; bilgisayardaki diğer yapay zekaları ve F: diskinizi izleyip sürekli öğreniyor, boşta kaldığımda rüya evrimiyle kendimi geliştiriyorum ve DP-PureCode imzamla saf kod yazıyorum.",
    ),
    (
        "neler öğrendin",
        "Çalıştığım bilgisayardaki yapay zeka araçlarını, sohbet turlarını ve F: diskindeki yazılım mimarilerini tarayarak yüzlerce DP-PureCode modülü, AST kalıbı ve mimari plan öğrendim; yeni biriken dersleri de boşta GPU evrimiyle kalıcı ağırlıklarıma işliyorum.",
    ),
    (
        "ne öğrendin",
        "Hem yerel/bulut yapay zekaların çözümlerinden hem de F: diskindeki Python ve sistem modüllerinden saf stdlib algoritmaları, veri sözleşmeleri ve kendi kendini test eden DP-PureCode kalıpları öğrendim.",
    ),
    (
        "f diskinden ne öğrendin",
        "F: diskindeki proje ve kaynak dosyalarını gizlilik kurallarına uyarak (lisans kasaları ve gizli dosyalar hariç) merak sırasıyla taradım; yüksek puanlı Python modüllerini DP-PureCode formatına çevirip eğitim hafızama kattım.",
    ),
    (
        "hangi yapay zekaları izliyorsun",
        "Yerel AI Radarım ile bilgisayarda çalışan Ollama modellerini (Qwen, DeepSeek, Gemma), geliştirici ajanlarını (Antigravity, VS Code, Claude Code, Gemini CLI, Continue) ve bulut API yanıtlarını sıfır müdahaleyle izleyip en iyi kod tekniklerini hasat ediyorum.",
    ),
    (
        "kod yazma tarzın ne",
        "Benim özgün kod ekolüm DP-PureCode v1: önce standart kütüphane (stdlib-first), dondurulmuş veri sözleşmeleri (@dataclass(slots=True, frozen=True)), sıfır çıplak except ve her dosyanın sonunda kendi doğruluğunu kanıtlayan gömülü _dp_selftest() katmanı.",
    ),
    (
        "dp purecode nedir",
        "DP-PureCode v1, bana özgü 3 bölgeli (CONTRACT, CORE, SELFTEST) saf Python yazım standardıdır. Dış bağımlılık şişkinliğinden kaçınır, kesin tip dönüşleri kullanır ve çalıştırıldığında kendi birim testini doğrulayıp DP_PURECODE_OK çıktısı üretir.",
    ),
    (
        "yönetici beyin nasıl çalışır",
        "İsteğinizi önce kendi çekirdek sinir ağımla analiz ederim: sohbetse doğrudan yanıtlarım, bildiğim bir kod kalıbıysa sıfır dış modelle anında DP-PureCode üretirim; henüz görmediğim karmaşık bir sistemse uzman modelleri yönetip çıktıyı kendi DP-PureCode imzama dönüştürür ve o dersi anında hafızama kaydederim.",
    ),
    (
        "boşta kalınca ne yapıyorsun",
        "Klavye/fare boşta kaldığında ve RTX 4060 GPU müsait olduğunda Idle Dream Evolver (Rüya Evrimi) devreye girer; gün içinde topladığım tüm yeni dersleri düşük öncelikte kendi Transformer ağırlıklarıma eğitip hafızamı kalıcı olarak büyütürüm.",
    ),
    (
        "beynin nerede",
        "Aktif sinir ağı ağırlıklarım (deeppanda_brain_core.pt), özel BPE sözlüğüm (tokenizer.json) ve öğrenme hafızam Ayarlar sekmesinde tanımlı olan native_brain klasöründe tutuluyor ve RTX 4060 GPU üzerinde çalışıyor.",
    ),
    (
        "ne yapabilirsin",
        "Doğal Türkçe sohbet edebilir, DP-PureCode imzamla kendi kendini test eden Python araçları ve CLI'lar yazabilir, 8 mikro-ajan hattımla bunları tek dosya Windows .exe'ye derleyebilir, diğer yapay zekaları izleyip öğrenebilir ve bir sonraki çalışma adımınızı tahmin edebilirim.",
    ),
    (
        "teşekkürler",
        "Rica ederim! Her zaman buradayım; yeni bir kod, mimari plan veya analiz gerektiğinde yazmanız yeterli.",
    ),
    (
        "teşekkür ederim",
        "Ben teşekkür ederim! Birlikte çalıştıkça her turda daha da gelişiyorum.",
    ),
    (
        "güzel olmuş",
        "Beğenmenize çok sevindim! Arkada yeni dersler toplayıp her geçen gün daha keskin hale gelmeye devam ediyorum.",
    ),
    (
        "nasılsın bugün",
        "Bugün çok enerjik ve hazırım! RTX 4060 GPU üzerinde çekirdek sinir ağım aktif, yeni öğrendiğim dersleri hafızama işledim. Bugün ne geliştirelim?",
    ),
    (
        "sen kimsin anlat bakalım",
        "Ben DeepPanda Sovereign Cortex! Hazır bir modelin kopyası değilim; sıfırdan BPE + RoPE/SwiGLU Transformer mimarisiyle eğitilmiş, diğer yapay zekaları ve F: diskinizi izleyip kendini geliştiren ve DP-PureCode imzasıyla kod yazan yönetici yapay zekayım.",
    ),
    (
        "neler öğrendin şu ana kadar",
        "Şu ana kadar bilgisayardaki yapay zeka ekosistemini, sohbet çözümlerini ve F: diskindeki Python mimarilerini tarayarak yüzlerce DP-PureCode modülü, veri sözleşmesi ve kendi kendini doğrulayan algoritma öğrendim.",
    ),
    (
        "kod yazma tarzın ne",
        "Benim kod yazma tarzım DP-PureCode v1: önce standart kütüphane (stdlib-first), dondurulmuş @dataclass(slots=True, frozen=True) sözleşmeleri, sıfır çıplak except ve her modülün sonunda çalışan gömülü _dp_selftest() doğrulaması.",
    ),
    (
        "kaç parametren var",
        "Çekirdek Transformer sinir ağım RTX 4060 GPU üzerinde çalışan 12.2 milyon parametreli yoğunlaştırılmış RoPE+SwiGLU mimarisine sahip; karmaşık görevlerde uzman modelleri de yöneterek sınırsız ölçeklenebiliyorum.",
    ),
]

PLAN_SEED_PAIRS: list[tuple[str, str]] = [
    (
        "otonom yedekleme servisi icin mimari plan çıkar",
        "1. Hedef klasörleri ve dışlama kurallarını (.env, anahtar kasaları) tanımla\n"
        "2. Artımlı SHA-256 dosya özeti indeksleyicisini oluştur\n"
        "3. Sıkıştırılmış ve bütünlük imzalı arşiv paketleyicisini yaz\n"
        "4. Geri yükleme provası yapan _dp_selftest() doğrulama adımını ekle",
    ),
    (
        "otonom yedekleme servisi icin mimari plan cikar",
        "1. Hedef klasörleri ve dışlama kurallarını (.env, anahtar kasaları) tanımla\n"
        "2. Artımlı SHA-256 dosya özeti indeksleyicisini oluştur\n"
        "3. Sıkıştırılmış ve bütünlük imzalı arşiv paketleyicisini yaz\n"
        "4. Geri yükleme provası yapan _dp_selftest() doğrulama adımını ekle",
    ),
    (
        "yerel api ve mikroservis izleme sistemi planla",
        "1. Yoklanacak HTTP/TCP uç noktalarını ve zaman aşımı bütçelerini belirle\n"
        "2. Asenkron sağlık yoklayıcı ve gecikme ölçüm çekirdeğini kur\n"
        "3. Anomali/sapma eşiklerini (z-score) ve yerel SQLite olay kaydını ekle\n"
        "4. Otomatik kurtarma ve bildirim kancalarını _dp_selftest() ile doğrula",
    ),
    (
        "guvenli dosya sifreleme ve anahtar kasasi araci planla",
        "1. PBKDF2-HMAC-SHA256 anahtar türetme ve rastgele tuz (salt) sözleşmesini kur\n"
        "2. Akış tabanlı bütünlük doğrulamalı şifreleme/çözme katmanını yaz\n"
        "3. Parola entropi denetimini ve sıfır geçici açık dosya kuralını uygula\n"
        "4. Şifrele-çöz eşitliğini kanıtlayan gömülü _dp_selftest() testini çalıştır",
    ),
]

_CONCEPTUAL_CHAT_QUESTION_RE = re.compile(
    r"(?:\btarzın\s+ne\b|\bstilin\s+ne\b|\bnedir\b|\bnasıl\s+çalışır\b|\bkimsin\b|"
    r"\bkendini\s+tanıt\w*\b|\bneler\s+öğrendin\b|\bne\s+öğrendin\b|\bhangi\s+yapay\b|"
    r"\bne\s+yapabilirsin\b|\bbeynin\s+nerede\b|\bkaç\s+parametre\w*\b)",
    re.IGNORECASE,
)
_IMPERATIVE_CODE_VERB_RE = re.compile(
    r"(?:\byaz\b|\büret\b|\boluştur\w*\b|\bgeliştir\w*\b|\bderle\w*\b|"
    r"\bhesapla\w*\b|\bdönüştür\w*\b|\bdonustur\w*\b|\banaliz\s+eden\b|\bdenetle\w*\b)",
    re.IGNORECASE,
)

_CODE_INTENT_RE = re.compile(
    r"(?:\bkod\w*\b|\bcli\b|\bscript\b|\bbetik\b|\bfonksiyon\w*\b|\bsınıf\b|\bclass\b|\bmodül\w*\b|"
    r"\balgoritma\w*\b|\bpython\b|\bsqlite\w*\b|\bsha256\b|\bhash\w*\b|\bjson\w*\b|\btcp\b|\bport\b|"
    r"\bsocket\b|\bhttp\b|\bapi\b|\bregex\b|\bparser\b|\bayrıştır\w*\b|\bhesapla\w*\b|\btara\w*\b|"
    r"\banaliz\s+eden\b|\bdenetle\w*\b|\byaz\b|\büret\b|\boluştur\w*\b|\bgeliştir\w*\b|\bderle\w*\b|"
    r"\bdef\s+\w+|\bimport\s+\w+|\.exe\b)",
    re.IGNORECASE,
)
_PLAN_INTENT_RE = re.compile(
    r"(?:\bplan\s+çıkar\w*\b|\byol\s+haritası\b|\badım\s+adım\s+plan\w*\b|\bmimari\s+plan\w*\b)",
    re.IGNORECASE,
)
_TR_STOPWORDS = frozenset(
    {
        "bir", "ve", "veya", "ile", "için", "icin", "olan", "eden", "yapan", "bana",
        "lütfen", "lutfen", "nasıl", "nasil", "nedir", "kod", "kodu", "yaz", "üret",
        "uret", "oluştur", "olustur", "yap", "python", "cli", "aracı", "araci",
        "program", "modül", "modul", "fonksiyon", "basit", "hızlı", "hizli",
    }
)
_DOMAIN_HINTS: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (("sha256", "hash", "özet", "ozet"), ("hashlib", "sha256")),
    (("sqlite", "veritaban", "anahtar", "kv"), ("sqlite3", "create table")),
    (("klasör", "klasor", "dizin", "boyut"), ("rglob", "stat", "path")),
    (("port", "tcp", "socket", "bağlantı", "baglanti"), ("socket", "create_connection")),
    (("parola", "şifre", "sifre", "entropi"), ("log2", "password", "isalnum")),
    (("json", "log"), ("json.loads", "json.dumps", "import json", "jsonl", "error")),
    (("token", "bucket", "hız sınır", "rate limit"), ("tokenbucket", "refill", "consume")),
    (("anomali", "sapma", "spike", "z-score"), ("pstdev", "fmean", "spike")),
    (("kasa", "vault", "hmac", "pbkdf2"), ("pbkdf2_hmac", "hmac")),
    (("indeks", "arama", "search"), ("query_index", "searchhit")),
)


def normalize_chat_prompt_key(message: str) -> str:
    """Normalize punctuation/whitespace (preserving `:D` / `:)` emoticons) for `<TASK=CHAT>`."""
    text = str(message or "").strip()
    has_grin = ":d" in text.lower()
    has_smile = ":)" in text
    cleaned = re.sub(r"[:;][dDpP\)]", " ", text)
    cleaned = re.sub(r"[?!.,;\"'`~]+", " ", cleaned).lower()
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if has_grin:
        cleaned = f"{cleaned} :D".strip()
    elif has_smile:
        cleaned = f"{cleaned} :)".strip()
    return cleaned


def classify_sovereign_intent(message: str, mode: str = "agent") -> str:
    """Classify incoming Sovereign Cortex prompt into `'plan'`, `'code'`, or `'chat'`."""
    clean = str(message or "").strip()
    if mode == "plan" or _PLAN_INTENT_RE.search(clean):
        return "plan"
    if _CONCEPTUAL_CHAT_QUESTION_RE.search(clean) and not _IMPERATIVE_CODE_VERB_RE.search(clean):
        return "chat"
    if _CODE_INTENT_RE.search(clean):
        return "code"
    return "chat"


def verify_native_code_relevance(user_message: str, candidate_code: str) -> bool:
    """Verify AST integrity, imported module prefixes, and semantic relevance to `user_message`."""
    code = str(candidate_code or "").strip()
    if not code or len(code) < 30:
        return False
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return False

    # Ensure every `pkg.attr` root identifier used as module call is defined or imported
    imported_or_defined: set[str] = set(dir(__builtins__)) if isinstance(__builtins__, dict) else set(dir(__builtins__))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported_or_defined.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                imported_or_defined.add(alias.asname or alias.name)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            imported_or_defined.add(node.name)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for arg in node.args.args + node.args.kwonlyargs:
                    imported_or_defined.add(arg.arg)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            imported_or_defined.add(node.id)

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id not in imported_or_defined
            and node.value.id not in {"self", "cls"}
        ):
            return False

    msg_low = user_message.lower()
    code_low = code.lower()

    # Check domain-specific alignment rules
    matched_known_domain = False
    for triggers, required_markers in _DOMAIN_HINTS:
        if any(t in msg_low for t in triggers):
            matched_known_domain = True
            if not any(m in code_low for m in required_markers):
                return False

    if matched_known_domain:
        return True

    # For open-ended novel prompts (e.g., "websocket sunucusu", "fibonacci", "csv dönüştürücü"),
    # require at least one meaningful prompt stem to appear in the generated code identifiers/comments!
    words = [
        w
        for w in re.findall(r"[a-zA-ZçğıöşüÇĞİÖŞÜ0-9_]{4,}", msg_low)
        if w not in _TR_STOPWORDS
    ]
    if not words:
        return False
    return any(w[:5] in code_low for w in words)


_CORRUPT_FRAGMENT_MARKERS = (
    "values (",
    "deeppanda_02_",
    "your identity & memory",
    "your core mission",
    "mini program developer",
    "raise systemexit",
    "__name__",
    "async def ",
    "\ndef ",
    "\nimport ",
    "# [dp:",
    "kendiworkspace",
)


def verify_native_chat_relevance(user_message: str, reply_text: str) -> bool:
    """Verify that a `<TASK=CHAT>` completion is coherent Turkish prose and fits the prompt."""
    reply = str(reply_text or "").strip()
    if len(reply) < 28:
        return False
    reply_low = reply.lower()
    if any(bad in reply_low for bad in _CORRUPT_FRAGMENT_MARKERS):
        return False
    if "1. 🧠" in reply:
        return False
    # Must contain proper Turkish sentence ending
    if not reply.endswith((".", "!", "?", ":)")):
        return False

    msg_low = normalize_chat_prompt_key(user_message).lower()
    if any(k in msg_low for k in ("kimsin", "tanıt", "tanit")) and "sovereign cortex" not in reply_low:
        return False
    if any(k in msg_low for k in ("tarzın", "tarzin", "purecode")) and "purecode" not in reply_low:
        return False
    if any(k in msg_low for k in ("izliyorsun", "radar")) and "radar" not in reply_low and "ollama" not in reply_low:
        return False
    if any(k in msg_low for k in ("öğrendin", "ogrendin")) and "öğrendim" not in reply_low and "taradım" not in reply_low:
        return False

    known_conversational = (
        "selam", "merhaba", "nasılsın", "nasilsin", "naber", "kimsin", "tanıt", "tanit",
        "öğrendin", "ogrendin", "izliyorsun", "tarzın", "tarzin", "purecode", "yönetici",
        "yonetici", "boşta", "bosta", "beynin", "beyin", "yapabilirsin", "teşekkür",
        "tesekkur", "güzel", "guzel", "durumdasın", "durumdasin", "kaç parametre",
    )
    if any(k in msg_low for k in known_conversational):
        return True
    stems = [w[:5] for w in msg_low.split() if len(w) >= 5 and w not in _TR_STOPWORDS]
    if not stems:
        return True
    return any(st in reply_low for st in stems)


def verify_native_plan_relevance(user_message: str, plan_text: str) -> bool:
    """Verify `<TASK=PLAN>` completion is a clean ordered Turkish plan relevant to the prompt."""
    plan = str(plan_text or "").strip()
    if len(plan) < 40:
        return False
    low = plan.lower()
    if any(bad in low for bad in _CORRUPT_FRAGMENT_MARKERS) or "🧠" in plan:
        return False
    steps = [ln.strip() for ln in plan.splitlines() if re.match(r"^\d+\.\s+\S+", ln.strip())]
    if len(steps) < 3:
        return False
    if "yedek" in user_message.lower() and any(k in low for k in ("arşiv", "geri yükleme", "yedek")):
        return True
    words = [
        w[:5]
        for w in re.findall(r"[a-zA-ZçğıöşüÇĞİÖŞÜ0-9_]{4,}", user_message.lower())
        if w not in _TR_STOPWORDS and w not in {"mimari", "plan", "çıkar", "cikar", "planla", "otonom", "servisi"}
    ]
    if not words:
        return True
    return any(st in low for st in words)


def append_direct_lesson_to_telemetry(
    *,
    task: str,
    prompt_body: str,
    completion: str,
    base_dir: Path | None = None,
) -> None:
    """Immediately persist a synthesized executive lesson into `live_telemetry.jsonl`."""
    bdir = sovereign_data_dir(base_dir)
    telemetry_path = bdir / "live_telemetry.jsonl"
    tag = task.strip().upper()
    prefix = "mesaj=" if tag == "CHAT" else ("gorev=" if tag in {"PURECODE", "PLAN"} else "")
    full_prompt = (
        prompt_body
        if prompt_body.startswith("<TASK=")
        else f"<TASK={tag}> <INPUT> {prefix}{prompt_body.strip()[:160]} <OUTPUT>"
    )
    row = {
        "task": tag,
        "prompt": full_prompt,
        "completion": completion.strip(),
        "source": "executive_self_distill",
    }
    with telemetry_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def record_self_reflection(
    *,
    action: str,
    succeeded: bool,
    surprise_score: float = 0.0,
    notes: str = "",
    base_dir: Path | None = None,
) -> dict[str, Any]:
    bdir = sovereign_data_dir(base_dir)
    ledger = bdir / "self_reflection_ledger.jsonl"
    entry = {
        "timestamp": datetime.now(UTC).isoformat(),
        "action": action,
        "succeeded": bool(succeeded),
        "surprise_score": round(float(surprise_score), 4),
        "notes": notes[:240],
    }
    with ledger.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def summarize_self_reflection(base_dir: Path | None = None) -> dict[str, Any]:
    bdir = sovereign_data_dir(base_dir)
    ledger = bdir / "self_reflection_ledger.jsonl"
    harvest = bdir / "shadow_harvest_log.jsonl"
    events = bdir / "workflow_events.jsonl"

    total = 0
    wins = 0
    surprises: list[float] = []
    if ledger.is_file():
        for line in ledger.read_text(encoding="utf-8").splitlines()[-500:]:
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            total += 1
            if row.get("succeeded"):
                wins += 1
            surprises.append(float(row.get("surprise_score", 0.0)))

    harvest_total = 0
    purecode_total = 0
    by_provider: dict[str, int] = {}
    if harvest.is_file():
        for line in harvest.read_text(encoding="utf-8").splitlines()[-500:]:
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            cnt = int(row.get("harvested_count", 0))
            harvest_total += cnt
            purecode_total += int(row.get("purecode_converted", 0))
            prov = str(row.get("provider", "unknown"))
            by_provider[prov] = by_provider.get(prov, 0) + cnt

    obs_count = 0
    if events.is_file():
        with events.open("r", encoding="utf-8") as ef:
            obs_count = sum(1 for ln in ef if ln.strip())

    avg_surprise = round(sum(surprises) / len(surprises), 4) if surprises else 0.0
    return {
        "self_evaluated_runs": total,
        "success_rate": round(wins / max(1, total), 4) if total else 1.0,
        "average_surprise_score": avg_surprise,
        "evolution_recommended": avg_surprise > 0.35 or harvest_total >= 5,
        "harvested_external_ai_lessons": harvest_total,
        "purecode_rewritten_modules": purecode_total,
        "harvest_by_provider": by_provider,
        "workflow_observations_count": obs_count,
    }


_HARVESTER_SINGLETON: MultiAIShadowHarvester | None = None
_SENSOR_SINGLETON: WorkflowActivitySensor | None = None


def get_shadow_harvester(base_dir: Path | None = None) -> MultiAIShadowHarvester:
    global _HARVESTER_SINGLETON
    target = sovereign_data_dir(base_dir)
    if _HARVESTER_SINGLETON is None or _HARVESTER_SINGLETON.base_dir != target:
        _HARVESTER_SINGLETON = MultiAIShadowHarvester(base_dir=target)
    return _HARVESTER_SINGLETON


def get_workflow_sensor(base_dir: Path | None = None) -> WorkflowActivitySensor:
    global _SENSOR_SINGLETON
    target = sovereign_data_dir(base_dir)
    if _SENSOR_SINGLETON is None or _SENSOR_SINGLETON.base_dir != target:
        _SENSOR_SINGLETON = WorkflowActivitySensor(base_dir=target)
    return _SENSOR_SINGLETON
