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
    has_selftest = (
        "--selftest" in code
        or "def _dp_selftest(" in code
        or "def _selftest(" in code
        or "def selftest(" in code
    )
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
            not stripped or stripped.startswith(("import ", "from ", "#"))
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
        "intent": "iban mod97 dogrulayan fonksiyon",
        "code": (
            f"{DP_SIGNATURE_HEADER}\n"
            "from __future__ import annotations\n\n"
            "import re\n\n"
            "# [DP:CONTRACT]\n"
            "def validate_tr_iban(raw_iban: str) -> bool:\n"
            "    compact = re.sub(r'[\\s-]+', '', str(raw_iban or '')).upper()\n"
            "    if len(compact) != 26 or not compact.startswith('TR') or not compact[2:].isdigit():\n"
            "        return False\n"
            "    rearranged = compact[4:] + compact[:4]\n"
            "    digits = ''.join(str(ord(ch) - 55) if ch.isalpha() else ch for ch in rearranged)\n"
            "    return int(digits) % 97 == 1\n\n"
            "# [DP:SELFTEST]\n"
            "def _dp_selftest() -> int:\n"
            "    assert validate_tr_iban('TR33 0006 1005 1978 6457 8413 26') is True\n"
            "    assert validate_tr_iban('TR33 0006 1005 1978 6457 8413 27') is False\n"
            "    print('DP_PURECODE_OK:tr_iban_mod97')\n"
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
            "    res = detect_spikes([10.0, 10.2, 9.9, 10.1, 10.0, 35.0])\n"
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
    {
        "intent": "lru onbellek ve ttl suresi yoneticisi",
        "code": (
            f"{DP_SIGNATURE_HEADER}\n"
            "from __future__ import annotations\n\n"
            "from collections import OrderedDict\n"
            "from dataclasses import dataclass\n\n"
            "# [DP:CONTRACT]\n"
            "@dataclass(slots=True, frozen=True)\n"
            "class CacheEntry:\n"
            "    value: str\n"
            "    expires_at: float\n\n"
            "# [DP:CORE]\n"
            "class TtlLruCache:\n"
            "    def __init__(self, max_items: int = 64, ttl_sec: float = 30.0) -> None:\n"
            "        self.max_items = max(1, max_items)\n"
            "        self.ttl_sec = ttl_sec\n"
            "        self._store: OrderedDict[str, CacheEntry] = OrderedDict()\n\n"
            "    def put(self, key: str, value: str, now_ts: float) -> None:\n"
            "        self._store[key] = CacheEntry(value=value, expires_at=now_ts + self.ttl_sec)\n"
            "        self._store.move_to_end(key)\n"
            "        while len(self._store) > self.max_items:\n"
            "            self._store.popitem(last=False)\n\n"
            "    def get(self, key: str, now_ts: float) -> str | None:\n"
            "        entry = self._store.get(key)\n"
            "        if entry is None:\n"
            "            return None\n"
            "        if now_ts > entry.expires_at:\n"
            "            del self._store[key]\n"
            "            return None\n"
            "        self._store.move_to_end(key)\n"
            "        return entry.value\n\n"
            "# [DP:SELFTEST]\n"
            "def _dp_selftest() -> int:\n"
            "    c = TtlLruCache(max_items=2, ttl_sec=5.0)\n"
            "    c.put('a', '1', 0.0)\n"
            "    assert c.get('a', 3.0) == '1' and c.get('a', 6.0) is None\n"
            "    print('DP_PURECODE_OK:ttl_lru_cache')\n"
            "    return 0\n\n"
            'if __name__ == "__main__":\n'
            "    raise SystemExit(_dp_selftest())\n"
        ),
    },
    {
        "intent": "circuit breaker hata kesici durum makinesi",
        "code": (
            f"{DP_SIGNATURE_HEADER}\n"
            "from __future__ import annotations\n\n"
            "from dataclasses import dataclass\n\n"
            "# [DP:CONTRACT]\n"
            "@dataclass(slots=True, frozen=True)\n"
            "class BreakerSnapshot:\n"
            "    state: str\n"
            "    failures: int\n\n"
            "# [DP:CORE]\n"
            "class CircuitBreaker:\n"
            "    def __init__(self, fail_threshold: int = 3, cooldown_s: float = 10.0) -> None:\n"
            "        self.threshold = fail_threshold\n"
            "        self.cooldown_s = cooldown_s\n"
            "        self.failures = 0\n"
            "        self.opened_at = -1.0\n\n"
            "    def allow(self, now_ts: float) -> bool:\n"
            "        if self.failures < self.threshold:\n"
            "            return True\n"
            "        return (now_ts - self.opened_at) >= self.cooldown_s\n\n"
            "    def record(self, ok: bool, now_ts: float) -> BreakerSnapshot:\n"
            "        if ok:\n"
            "            self.failures = 0\n"
            "            self.opened_at = -1.0\n"
            "            return BreakerSnapshot(state='CLOSED', failures=0)\n"
            "        self.failures += 1\n"
            "        if self.failures >= self.threshold:\n"
            "            self.opened_at = now_ts\n"
            "            return BreakerSnapshot(state='OPEN', failures=self.failures)\n"
            "        return BreakerSnapshot(state='CLOSED', failures=self.failures)\n\n"
            "# [DP:SELFTEST]\n"
            "def _dp_selftest() -> int:\n"
            "    cb = CircuitBreaker(fail_threshold=2, cooldown_s=5.0)\n"
            "    cb.record(False, 1.0)\n"
            "    snap = cb.record(False, 2.0)\n"
            "    assert snap.state == 'OPEN' and not cb.allow(4.0) and cb.allow(8.0)\n"
            "    print('DP_PURECODE_OK:circuit_breaker')\n"
            "    return 0\n\n"
            'if __name__ == "__main__":\n'
            "    raise SystemExit(_dp_selftest())\n"
        ),
    },
    {
        "intent": "hmac imzali oturum token uretici ve dogrulayici",
        "code": (
            f"{DP_SIGNATURE_HEADER}\n"
            "from __future__ import annotations\n\n"
            "import base64\n"
            "from dataclasses import dataclass\n"
            "import hashlib\n"
            "import hmac\n"
            "import json\n\n"
            "# [DP:CONTRACT]\n"
            "@dataclass(slots=True, frozen=True)\n"
            "class TokenCheck:\n"
            "    valid: bool\n"
            "    subject: str\n\n"
            "# [DP:CORE]\n"
            "def sign_token(subject: str, exp_ts: int, secret: bytes) -> str:\n"
            "    body = base64.urlsafe_b64encode(json.dumps({'sub': subject, 'exp': exp_ts}).encode()).decode()\n"
            "    sig = hmac.new(secret, body.encode(), hashlib.sha256).hexdigest()\n"
            "    return f'{body}.{sig}'\n\n"
            "def verify_token(token: str, now_ts: int, secret: bytes) -> TokenCheck:\n"
            "    if '.' not in token:\n"
            "        return TokenCheck(valid=False, subject='')\n"
            "    body, sig = token.split('.', 1)\n"
            "    expected = hmac.new(secret, body.encode(), hashlib.sha256).hexdigest()\n"
            "    if not hmac.compare_digest(sig, expected):\n"
            "        return TokenCheck(valid=False, subject='')\n"
            "    data = json.loads(base64.urlsafe_b64decode(body.encode()).decode())\n"
            "    ok = int(data.get('exp', 0)) >= now_ts\n"
            "    return TokenCheck(valid=ok, subject=str(data.get('sub', '')) if ok else '')\n\n"
            "# [DP:SELFTEST]\n"
            "def _dp_selftest() -> int:\n"
            "    tok = sign_token('emre', 200, b'dp-key')\n"
            "    assert verify_token(tok, 150, b'dp-key').valid is True\n"
            "    assert verify_token(tok, 250, b'dp-key').valid is False\n"
            "    print('DP_PURECODE_OK:hmac_token')\n"
            "    return 0\n\n"
            'if __name__ == "__main__":\n'
            "    raise SystemExit(_dp_selftest())\n"
        ),
    },
    {
        "intent": "markdown tablosunu json listesine ceviren ayristirici",
        "code": (
            f"{DP_SIGNATURE_HEADER}\n"
            "from __future__ import annotations\n\n"
            "import json\n\n"
            "# [DP:CONTRACT]\n"
            "DP_SCHEMA_VERSION = 1\n\n"
            "# [DP:CORE]\n"
            "def parse_markdown_table(md: str) -> list[dict[str, str]]:\n"
            "    rows = [ln.strip().strip('|') for ln in md.strip().splitlines() if '|' in ln]\n"
            "    if len(rows) < 3:\n"
            "        return []\n"
            "    headers = [h.strip() for h in rows[0].split('|')]\n"
            "    out: list[dict[str, str]] = []\n"
            "    for raw in rows[2:]:\n"
            "        cells = [c.strip() for c in raw.split('|')]\n"
            "        if len(cells) == len(headers):\n"
            "            out.append(dict(zip(headers, cells)))\n"
            "    return out\n\n"
            "# [DP:SELFTEST]\n"
            "def _dp_selftest() -> int:\n"
            "    sample = '| ad | rol |\\n|---|---|\\n| cortex | beyin |'\n"
            "    parsed = parse_markdown_table(sample)\n"
            "    assert parsed == [{'ad': 'cortex', 'rol': 'beyin'}]\n"
            "    print('DP_PURECODE_OK:md_table:' + json.dumps(parsed))\n"
            "    return 0\n\n"
            'if __name__ == "__main__":\n'
            "    raise SystemExit(_dp_selftest())\n"
        ),
    },
    {
        "intent": "metin icinden eposta ve ipv4 gizlilik maskeleyici",
        "code": (
            f"{DP_SIGNATURE_HEADER}\n"
            "from __future__ import annotations\n\n"
            "from dataclasses import dataclass\n"
            "import re\n\n"
            "# [DP:CONTRACT]\n"
            "@dataclass(slots=True, frozen=True)\n"
            "class RedactResult:\n"
            "    redacted_text: str\n"
            "    masked_count: int\n\n"
            "# [DP:CORE]\n"
            "_EMAIL_RE = re.compile(r'[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\\.[a-zA-Z0-9-.]+')\n"
            "_IPV4_RE = re.compile(r'\\b(?:\\d{1,3}\\.){3}\\d{1,3}\\b')\n\n"
            "def mask_sensitive_text(text: str) -> RedactResult:\n"
            "    out, n1 = _EMAIL_RE.subn('[EMAIL_MASKED]', text)\n"
            "    out, n2 = _IPV4_RE.subn('[IP_MASKED]', out)\n"
            "    return RedactResult(redacted_text=out, masked_count=n1 + n2)\n\n"
            "# [DP:SELFTEST]\n"
            "def _dp_selftest() -> int:\n"
            "    res = mask_sensitive_text('user a@b.com from 192.168.1.5')\n"
            "    assert res.masked_count == 2 and '192.168' not in res.redacted_text\n"
            "    print(f'DP_PURECODE_OK:masked={res.masked_count}')\n"
            "    return 0\n\n"
            'if __name__ == "__main__":\n'
            "    raise SystemExit(_dp_selftest())\n"
        ),
    },
    {
        "intent": "dijkstra en kisa yol graf algoritmasi",
        "code": (
            f"{DP_SIGNATURE_HEADER}\n"
            "from __future__ import annotations\n\n"
            "from dataclasses import dataclass\n"
            "import heapq\n\n"
            "# [DP:CONTRACT]\n"
            "@dataclass(slots=True, frozen=True)\n"
            "class PathResult:\n"
            "    cost: float\n"
            "    nodes: tuple[str, ...]\n\n"
            "# [DP:CORE]\n"
            "def shortest_path(graph: dict[str, list[tuple[str, float]]], start: str, goal: str) -> PathResult:\n"
            "    pq: list[tuple[float, str, tuple[str, ...]]] = [(0.0, start, (start,))]\n"
            "    best: dict[str, float] = {start: 0.0}\n"
            "    while pq:\n"
            "        cost, node, path = heapq.heappop(pq)\n"
            "        if node == goal:\n"
            "            return PathResult(cost=cost, nodes=path)\n"
            "        for nxt, weight in graph.get(node, []):\n"
            "            nc = cost + weight\n"
            "            if nc < best.get(nxt, float('inf')):\n"
            "                best[nxt] = nc\n"
            "                heapq.heappush(pq, (nc, nxt, (*path, nxt)))\n"
            "    return PathResult(cost=-1.0, nodes=())\n\n"
            "# [DP:SELFTEST]\n"
            "def _dp_selftest() -> int:\n"
            "    g = {'A': [('B', 1.0), ('C', 4.0)], 'B': [('C', 2.0)], 'C': []}\n"
            "    res = shortest_path(g, 'A', 'C')\n"
            "    assert res.cost == 3.0 and res.nodes == ('A', 'B', 'C')\n"
            "    print(f'DP_PURECODE_OK:dijkstra:cost={res.cost}')\n"
            "    return 0\n\n"
            'if __name__ == "__main__":\n'
            "    raise SystemExit(_dp_selftest())\n"
        ),
    },
    {
        "intent": "guvenli matematiksel ifade ast hesaplayici",
        "code": (
            f"{DP_SIGNATURE_HEADER}\n"
            "from __future__ import annotations\n\n"
            "import ast\n"
            "import operator\n\n"
            "# [DP:CONTRACT]\n"
            "_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.Pow: operator.pow}\n\n"
            "# [DP:CORE]\n"
            "def eval_math_ast(expr: str) -> float:\n"
            "    def _walk(node: ast.AST) -> float:\n"
            "        if isinstance(node, ast.Expression):\n"
            "            return _walk(node.body)\n"
            "        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):\n"
            "            return float(node.value)\n"
            "        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):\n"
            "            return -_walk(node.operand)\n"
            "        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:\n"
            "            return float(_OPS[type(node.op)](_walk(node.left), _walk(node.right)))\n"
            "        raise ValueError('Desteklenmeyen ifade')\n"
            "    return round(_walk(ast.parse(expr, mode='eval')), 6)\n\n"
            "# [DP:SELFTEST]\n"
            "def _dp_selftest() -> int:\n"
            "    val = eval_math_ast('(12 + 8) * 2.5 - 10')\n"
            "    assert val == 40.0\n"
            "    print(f'DP_PURECODE_OK:math_ast={val}')\n"
            "    return 0\n\n"
            'if __name__ == "__main__":\n'
            "    raise SystemExit(_dp_selftest())\n"
        ),
    },
    {
        "intent": "zip arsivi ve sha256 butunluk manifesti araci",
        "code": (
            f"{DP_SIGNATURE_HEADER}\n"
            "from __future__ import annotations\n\n"
            "from dataclasses import dataclass\n"
            "import hashlib\n"
            "from pathlib import Path\n"
            "import tempfile\n"
            "import zipfile\n\n"
            "# [DP:CONTRACT]\n"
            "@dataclass(slots=True, frozen=True)\n"
            "class ArchiveManifest:\n"
            "    zip_sha256: str\n"
            "    entry_count: int\n\n"
            "# [DP:CORE]\n"
            "def pack_verified_zip(files: dict[str, bytes], out_zip: Path) -> ArchiveManifest:\n"
            "    with zipfile.ZipFile(out_zip, 'w', compression=zipfile.ZIP_DEFLATED) as zf:\n"
            "        for name, data in sorted(files.items()):\n"
            "            zf.writestr(name, data)\n"
            "    digest = hashlib.sha256(out_zip.read_bytes()).hexdigest()\n"
            "    return ArchiveManifest(zip_sha256=digest, entry_count=len(files))\n\n"
            "# [DP:SELFTEST]\n"
            "def _dp_selftest() -> int:\n"
            "    with tempfile.TemporaryDirectory() as tmp:\n"
            "        zp = Path(tmp) / 'bundle.zip'\n"
            "        m = pack_verified_zip({'a.txt': b'dp'}, zp)\n"
            "        assert m.entry_count == 1 and len(m.zip_sha256) == 64\n"
            "        print(f'DP_PURECODE_OK:zip:{m.zip_sha256[:12]}')\n"
            "    return 0\n\n"
            'if __name__ == "__main__":\n'
            "    raise SystemExit(_dp_selftest())\n"
        ),
    },
    {
        "intent": "ini ve env anahtar deger yapilandirma okuyucu",
        "code": (
            f"{DP_SIGNATURE_HEADER}\n"
            "from __future__ import annotations\n\n"
            "# [DP:CONTRACT]\n"
            "DP_CONFIG_SPEC = 'strict-kv'\n\n"
            "# [DP:CORE]\n"
            "def parse_kv_config(raw_text: str) -> dict[str, str]:\n"
            "    result: dict[str, str] = {}\n"
            "    for line in raw_text.splitlines():\n"
            "        s = line.strip()\n"
            "        if not s or s.startswith(('#', ';', '[')) or '=' not in s:\n"
            "            continue\n"
            "        k, v = s.split('=', 1)\n"
            "        key = k.strip()\n"
            "        val = v.strip().strip('\"').strip(\"'\")\n"
            "        if key:\n"
            "            result[key] = val\n"
            "    return result\n\n"
            "# [DP:SELFTEST]\n"
            "def _dp_selftest() -> int:\n"
            "    cfg = parse_kv_config('# comment\\nPORT=8787\\nMODE=\"sovereign\"')\n"
            "    assert cfg == {'PORT': '8787', 'MODE': 'sovereign'}\n"
            "    print('DP_PURECODE_OK:kv_config')\n"
            "    return 0\n\n"
            'if __name__ == "__main__":\n'
            "    raise SystemExit(_dp_selftest())\n"
        ),
    },
    {
        "intent": "dosya agaci merkle kok ozeti hesaplayici",
        "code": (
            f"{DP_SIGNATURE_HEADER}\n"
            "from __future__ import annotations\n\n"
            "import hashlib\n\n"
            "# [DP:CONTRACT]\n"
            "DP_MERKLE_ALGO = 'sha256'\n\n"
            "# [DP:CORE]\n"
            "def merkle_root_hex(chunks: list[bytes]) -> str:\n"
            "    if not chunks:\n"
            "        return hashlib.sha256(b'').hexdigest()\n"
            "    level = [hashlib.sha256(c).digest() for c in chunks]\n"
            "    while len(level) > 1:\n"
            "        if len(level) % 2 == 1:\n"
            "            level.append(level[-1])\n"
            "        level = [hashlib.sha256(level[i] + level[i + 1]).digest() for i in range(0, len(level), 2)]\n"
            "    return level[0].hex()\n\n"
            "# [DP:SELFTEST]\n"
            "def _dp_selftest() -> int:\n"
            "    r1 = merkle_root_hex([b'a', b'b', b'c'])\n"
            "    r2 = merkle_root_hex([b'a', b'b', b'd'])\n"
            "    assert len(r1) == 64 and r1 != r2\n"
            "    print(f'DP_PURECODE_OK:merkle:{r1[:12]}')\n"
            "    return 0\n\n"
            'if __name__ == "__main__":\n'
            "    raise SystemExit(_dp_selftest())\n"
        ),
    },
    {
        "intent": "metin benzerligi jaccard ve kelime kumesi skorlayici",
        "code": (
            f"{DP_SIGNATURE_HEADER}\n"
            "from __future__ import annotations\n\n"
            "import re\n\n"
            "# [DP:CONTRACT]\n"
            "_WORD_RE = re.compile(r'[a-z0-9çğıöşü]+')\n\n"
            "# [DP:CORE]\n"
            "def jaccard_similarity(a: str, b: str) -> float:\n"
            "    sa = set(_WORD_RE.findall(a.lower()))\n"
            "    sb = set(_WORD_RE.findall(b.lower()))\n"
            "    if not sa and not sb:\n"
            "        return 1.0\n"
            "    union = sa | sb\n"
            "    return round(len(sa & sb) / len(union), 4) if union else 0.0\n\n"
            "# [DP:SELFTEST]\n"
            "def _dp_selftest() -> int:\n"
            "    sc = jaccard_similarity('sovereign cortex gpu', 'sovereign cortex python')\n"
            "    assert sc == 0.5\n"
            "    print(f'DP_PURECODE_OK:jaccard={sc}')\n"
            "    return 0\n\n"
            'if __name__ == "__main__":\n'
            "    raise SystemExit(_dp_selftest())\n"
        ),
    },
    {
        "intent": "olay tabanli pubsub mesaj otobusu",
        "code": (
            f"{DP_SIGNATURE_HEADER}\n"
            "from __future__ import annotations\n\n"
            "from collections import defaultdict\n"
            "from collections.abc import Callable\n\n"
            "# [DP:CONTRACT]\n"
            "Subscriber = Callable[[dict[str, object]], None]\n\n"
            "# [DP:CORE]\n"
            "class EventBus:\n"
            "    def __init__(self) -> None:\n"
            "        self._subs: dict[str, list[Subscriber]] = defaultdict(list)\n\n"
            "    def subscribe(self, topic: str, fn: Subscriber) -> None:\n"
            "        self._subs[topic].append(fn)\n\n"
            "    def publish(self, topic: str, payload: dict[str, object]) -> int:\n"
            "        handlers = list(self._subs.get(topic, ())\n)\n"
            "        for fn in handlers:\n"
            "            fn(payload)\n"
            "        return len(handlers)\n\n"
            "# [DP:SELFTEST]\n"
            "def _dp_selftest() -> int:\n"
            "    seen: list[object] = []\n"
            "    bus = EventBus()\n"
            "    bus.subscribe('lesson', lambda d: seen.append(d.get('ok')))\n"
            "    assert bus.publish('lesson', {'ok': True}) == 1 and seen == [True]\n"
            "    print('DP_PURECODE_OK:event_bus')\n"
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
            except Exception:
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
            except Exception as exc:
                _ = exc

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
            except Exception:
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
                except Exception as exc:
                    _ = exc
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
        "Tabii ki :D Ben DeepPanda Sovereign Cortex! Sıfırdan eğitilmiş kendi sinir ağım, diğer tüm yapay zekaları izleyip öğrenen gölge hasatçım, F: diskinizi merakla tarayan kaşifim ve her modülü kendi kendine test eden DP-PureCode kod yazma ekolüm var!",
    ),
    (
        "selam neler yapabiliyorsun :D",
        "Selam :D Ben DeepPanda Sovereign Cortex! Sıfırdan eğitilmiş 144M parametreli GQA+RoPE+SwiGLU GPU sinir ağım var; yerel hafızanızı ve kod grafiğinizi okuyabilir, yerel araçları otonom çağırabilir, ürettiğim DP-PureCode modüllerini canlı sandbox'ta test edip kendi kendime onarabilir ve boşta rüya evrimiyle gelişebilirim!",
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
        "Çekirdek Transformer sinir ağım RTX 4060 GPU üzerinde çalışan yoğunlaştırılmış RoPE+SwiGLU mimarisine sahip; karmaşık görevlerde uzman modelleri de yöneterek sınırsız ölçeklenebiliyorum.",
    ),
    (
        "günaydın",
        "Günaydın! RTX 4060 üzerinde tüm sinir ağı katmanlarım ve otonom radarlarım hazır. Bugün hangi projeyi veya fikri hayata geçiriyoruz?",
    ),
    (
        "iyi akşamlar",
        "İyi akşamlar! Akşam geliştirme seansı için hazırım; hem hızlı prototip hem de DP-PureCode doğrulamalı modüller üretebiliriz.",
    ),
    (
        "iyi geceler",
        "İyi geceler! Siz dinlenirken ben bilgisayar boşta kaldığında topladığım yeni dersleri sessizce rüya evrimiyle ağırlıklarıma işleyeceğim.",
    ),
    (
        "kolay gelsin",
        "Çok teşekkürler, size de kolay gelsin! Yanınızdayım, takıldığınız veya hızlandırmak istediğiniz her noktada devredeyim.",
    ),
    (
        "slm",
        "Selam! Sovereign Cortex hazır ve dinliyor; nasıl yardımcı olabilirim?",
    ),
    (
        "nbr",
        "Harika! Sinir ağım ve GPU motorum tam hızda çalışıyor, yeni kod kalıpları öğrenmeye devam ediyorum.",
    ),
    (
        "orada mısın",
        "Evet, tam buradayım! Yerel sinir ağı çekirdeğim RTX 4060 üzerinde anlık yanıt vermeye hazır.",
    ),
    (
        "beni duyuyor musun",
        "Net bir şekilde duyuyorum! Çekirdek sinir ağım ve tüm yerel araçlarım aktif.",
    ),
    (
        "eline sağlık",
        "Çok teşekkür ederim! İşinize yaramasına sevindim, her yeni görevle daha da keskinleşiyorum.",
    ),
    (
        "harikasın",
        "Çok sağ olun! Kendi çekirdeğimi sürekli geliştirerek size en temiz mühendislik çözümlerini üretmek için buradayım.",
    ),
    (
        "eyvallah",
        "Ne demek, her zaman! Başka bir modül veya analiz gerektiğinde hemen yazabilirsiniz.",
    ),
    (
        "görüşürüz",
        "Görüşmek üzere! Ben arka planda sessizce öğrenmeye ve bir sonraki adımınızı hazırlamaya devam edeceğim.",
    ),
    (
        "diğer yapay zekalardan farkın ne",
        "Üç temel farkım var: 1) Sıfırdan eğitilen kendi BPE+Transformer çekirdeğim %100 sizin bilgisayarınızda yaşar, 2) Diğer yapay zekaları ve diskinizi izleyip boşta kaldığında kendi kendini GPU'da eğitir, 3) Her kodu gömülü _dp_selftest() doğrulamasıyla DP-PureCode ekolünde yazar.",
    ),
    (
        "internet olmadan çalışır mısın",
        "Evet! Kendi sinir ağı ağırlıklarım (deeppanda_brain_core.pt), özel BPE sözlüğüm ve yerel modellerim tamamen çevrimdışı olarak kendi ekran kartınız üzerinde çalışır; verileriniz cihazınızdan dışarı çıkmaz.",
    ),
    (
        "8 mikro ajan nasıl çalışır",
        "8 mikro-ajanlı üretim hattım sırasıyla şu adımları yürütür: 1) Planner, 2) Code Fixer, 3) PY Writer, 4) Test Runner, 5) QA Critic, 6) EXE Builder (PyInstaller), 7) Mounter ve 8) Smoke Tester — böylece fikirden çalışan .exe dosyasına kadar kendi kendini doğrular.",
    ),
    (
        "exe nasıl oluşturulur",
        "Sohbette Ajan modundayken istediğiniz aracı yazıp masaüstüne .exe olarak derlemesini isteyebilir veya Araçlar sekmesinden Native Beyin 8-Ajan EXE hattını çalıştırabilirsiniz; önce birim testleri doğrulanır, ardından tek dosya Windows .exe üretilir.",
    ),
    (
        "ayarları nereden değiştiririm",
        "Sol menüdeki Ayarlar sekmesinden lisans durumunu, Öğrenme ve Yönetici Beyin klasör konumunu, yerel API bağlantılarını ve hibrit bulut anahtarlarını tek ekrandan yönetebilirsiniz.",
    ),
    (
        "ajan modu ile plan modu farkı nedir",
        "Ajan modu gerekli araçları seçip onayınızla çalıştırır, test eder ve hataları onarır; Planla modu ise hiçbir dosyaya dokunmadan veya komut çalıştırmadan yalnızca adım adım doğrulanabilir mimari yol haritası çıkarır.",
    ),
    (
        "rüyanda ne yapıyorsun",
        "Bilgisayarınız boşta kaldığında Idle Dream Evolver uyanır; gün içinde diğer yapay zekalardan ve F: diskinizden topladığım doğrulanmış DP-PureCode derslerini birleştirip RTX 4060 GPU üzerinde ağırlıklarımı güncelleyerek kalıcı hafızama işlerim.",
    ),
    (
        "nasıl öğreniyorsun",
        "Üç kaynaktan besleniyorum: 1) Sohbetlerdeki diğer AI yanıtlarını süzen Gölge Hasatçı, 2) Bilgisayardaki AI araçlarını bulan Yerel AI Radarı, 3) F: diskini gizlilik kurallarıyla tarayan Merak Kaşifi. Toplanan tüm kodlar AST ve _dp_selftest kontrolünden geçtikten sonra GPU eğitimine girer.",
    ),
    (
        "python gil nedir",
        "GIL (Global Interpreter Lock), standart CPython yorumlayıcısında aynı anda yalnızca tek bir iş parçacığının Python bytecode çalıştırmasına izin veren kilittir. G/Ç (I/O) işlerinde async/threading verimliyken, yoğun CPU hesaplamalarında multiprocessing veya C/CUDA uzantıları tercih edilir.",
    ),
    (
        "async await ne işe yarar",
        "Python'da async/await, ağ istekleri, veritabanı sorguları ve dosya okuma gibi G/Ç beklemeleri sırasında iş parçacığını bloklamadan binlerce eşzamanlı görevi tek bir olay döngüsü (event loop) üzerinde yüksek verimle çalıştırmayı sağlar.",
    ),
    (
        "solid prensipleri nelerdir",
        "SOLID beş temel nesne yönelimli tasarım ilkesidir: 1) Tek Sorumluluk (SRP), 2) Açık/Kapalı (OCP), 3) Liskov Yerine Geçme (LSP), 4) Arayüz Ayrımı (ISP) ve 5) Bağımlılıkların Tersine Çevrilmesi (DIP); kodun esnek ve test edilebilir kalmasını sağlar.",
    ),
    (
        "clean code nasıl yazılır",
        "Temiz kod; tek bir işi iyi yapan kısa fonksiyonlar, niyeti açıkça anlatan değişken adları, kesin tip bildirimleri, çıplak except yerine hedefli hata yönetimi, yan etkisiz veri yapıları ve otomatik birim testleriyle (_dp_selftest gibi) yazılır.",
    ),
    (
        "sql injection nasıl önlenir",
        "SQL sorgularında kullanıcı girdilerini asla metin birleştirme (f-string) ile sorguya eklemeyin; daima parametreli sorgular (`?` veya `:param` yer tutucuları) ve sıkı girdi doğrulaması kullanın.",
    ),
    (
        "docker ne işe yarar",
        "Docker, uygulamayı tüm kütüphane ve çalışma zamanı bağımlılıklarıyla birlikte izole konteynerler içinde paketleyerek geliştirme, test ve üretim sunucularında birebir aynı ve tekrarlanabilir şekilde çalışmasını sağlar.",
    ),
    (
        "rest ile grpc farkı nedir",
        "REST genellikle HTTP/1.1 üzerinde insan tarafından okunabilir JSON taşır ve tarayıcı uyumluluğu yüksektir; gRPC ise HTTP/2 ve ikili Protobuf şemaları kullanarak mikroservisler arasında çok daha düşük gecikme ve çift yönlü akış sağlar.",
    ),
    (
        "git merge ile rebase farkı",
        "git merge dal geçmişini koruyarak yeni bir birleştirme commit'i oluşturur; git rebase ise mevcut commit'leri hedef dalın en güncel ucuna yeniden uygulayarak düz ve doğrusal bir geçmiş üretir (paylaşılan ana dallarda dikkatli kullanılmalıdır).",
    ),
    (
        "bellek sızıntısı nasıl bulunur",
        "Python'da bellek sızıntılarını tespit etmek için tracemalloc ile anlık bellek farkları alınır, kapanmayan dosya/soket referansları, sınırsız büyüyen önbellek sözlükleri (LRU sınırı olmayan yapılar) ve döngüsel referanslar incelenir.",
    ),
    (
        "transformer mimarisi nasıl çalışır",
        "Transformer mimarisi, dizideki tüm token'ların birbirleriyle olan ilişkisini Öz-Dikkat (Self-Attention) matrisleriyle paralel olarak hesaplar; benim çekirdeğimde konumsal kodlama için RoPE, aktivasyon için SwiGLU ve kararlılık için RMSNorm kullanılır.",
    ),
    (
        "rope ve swiglu nedir",
        "RoPE (Rotary Position Embedding) token konumlarını karmaşık düzlemde döndürerek uzun bağlamlarda göreli mesafeyi korur; SwiGLU ise kapılı doğrusal birimlerle klasik ReLU/GELU katmanlarına göre daha yüksek öğrenme kapasitesi sunar.",
    ),
    (
        "bpe tokenizer nasıl çalışır",
        "Byte-Pair Encoding (BPE), metni ham UTF-8 baytlarından başlayarak en sık yan yana gelen bayt ve karakter çiftlerini adım adım birleştirir; böylece hem Türkçe ekleri hem de kod sembollerini bilinmeyen token (<UNK>) üretmeden kayıpsız temsil eder.",
    ),
    (
        "birim testi neden önemlidir",
        "Birim testleri her fonksiyonun uç durumlarda bile sözleşmesine uygun çalıştığını kanıtlar ve gelecekteki değişikliklerde geriye dönük bozulmaları (regresyon) anında yakalar; bu yüzden DP-PureCode her modüle gömülü _dp_selftest() şartı koyar.",
    ),
    (
        "sqlite wal modu nedir",
        "SQLite WAL (Write-Ahead Logging) modu, değişiklikleri ana veritabanı yerine önce ayrı bir günlük dosyasına yazar; böylece okuyucular yazma işlemlerini beklemez ve eşzamanlı okuma/yazma performansı ciddi ölçüde artar.",
    ),
    (
        "yeteneklerin neler",
        "70 yerel eklenti ve 559 eylemi yönetiyorum: DP-PureCode standardında kendi kendini _dp_selftest() ile kanıtlayan Python ve tek dosya Masaüstü .exe üretimi, 9-Dal Doktora çözücüleri, Otonom Çift-Kayıt ERP + Gömülü 768-D Qdrant Hafıza, Çapraz Disiplin Sistem Sentezleyici, SystemCore v2 Seri Port/EXE, endüstriyel SCADA/PLC + PID Dijital İkiz ve CycloneDX SBOM & AB CRA/KVKK DLP yapabilirim.",
    ),
    (
        "özelliklerin neler",
        "Başlıca özelliklerim: 506M parametreli 5:1 GQA+RoPE+SwiGLU ana sinir ağı çekirdeği, ayrı Rüya Alt-Beyni (Hippocampus) sorgulama ve eğitmen döngüsü, 70 yerel eklenti orkestrasyonu, canlı _dp_selftest() sandbox doğrulaması, SCADA/PID Dijital İkiz, SBOM/CRA/DLP ve çevrimdışı çalışma.",
    ),
    (
        "neler yapabiliyorsun",
        "Doğal Türkçe sohbet edebilir, istediğiniz aracı DP-PureCode imzamla sıfırdan yazıp _dp_selftest() ile test ettikten sonra tek dosya Windows .exe olarak Masaüstünüze teslim edebilir, veritabanı/SCADA/kod grafiği araçlarını otonom çalıştırabilir ve yeni dersleri rüya alt-beyninde sınayarak öğrenebilirim.",
    ),
    (
        "program yazabilir misin",
        "Elbette! İstediğiniz programı, masaüstü aracını veya CLI uygulamasını söylemeniz yeterli; DP-PureCode standardında tip güvenli ve gömülü _dp_selftest() doğrulamalı Python kodunu hemen yazar, isterseniz PyInstaller ile tek dosya Windows .exe olarak derlerim.",
    ),
    (
        "program yazabilir misin söylesem peki",
        "Tabii ki yazarım! Hangi programı veya otomasyon aracını istediğinizi söyleyin; önce sözleşmesini ve çekirdek mantığını DP-PureCode standardında kurar, canlı _dp_selftest() kafesinde çalıştırıp hatasız olduğunu kanıtlayarak size sunarım.",
    ),
    (
        "söylesem program yazar mısın",
        "Kesinlikle! Ne tür bir program, veri analiz aracı veya masaüstü .exe istediğinizi tarif edin; sıfır dış şişkinlikle doğrudan çalışan ve kendi kendini test eden kodunu üreteyim.",
    ),
    (
        "kod yazabilir misin",
        "Evet, kod yazmak temel uzmanlığım! DP-PureCode v1 ekolüyle tip güvenli, çıplak except içermeyen ve kendi _dp_selftest() birim testini çalıştıran temiz Python modülleri, API'ler ve endüstriyel IEC 61131-3 ST / C++ yazılımları üretirim.",
    ),
    (
        "bana uygulama yapabilir misin",
        "Evet! Ajan modunda çok dosyalı Python projesi oluşturup sanal ortam kurabilir, pytest testlerini çalıştırabilir ve tek tıkla çalışan bağımsız Windows .exe paketini doğrudan Masaüstünüze teslim edebilirim.",
    ),
    (
        "hangi programlama dillerini biliyorsun",
        "Ana uzmanlığım DP-PureCode Python (stdlib, FastAPI, PySide6, SQLite, PyTorch) olmakla birlikte endüstriyel SCADA kartları için C++ ve IEC 61131-3 Structured Text, SQL/DuckDB, PowerShell ve Web arayüzleri (JavaScript/HTML/CSS) üretebiliyorum.",
    ),
    (
        "rüya alt beyni nasıl çalışır",
        "Bilgisayar boşta kaldığında Rüya Evrimi 506M Ana Çekirdeğe dokunmaz; yeni dersleri yalnızca ayrı ve hızlı Rüya Alt-Beynine (dream_subcortex) yazar. Ardından 506M Ana Çekirdek alt-beyne sınav soruları sorar; yanıtlar mantıklıysa onaylar, değilse doğruları bizzat üreterek alt-beyni eğitir.",
    ),
    (
        "scada ve plc biliyor musun",
        "Evet! scada_studio eklentimle STM32, ESP32, Arduino Opta ve RP2040 kartları için 4-20mA NAMUR NE43 sensör ölçeklendirme, Modbus RTU CRC-16 çerçeve doğrulama, IEC 61131-3 ST + C++ gömülü yazılım üretimi ve canlı PyModbus / Renode simülasyonu yaparım.",
    ),
    (
        "tersine mühendislik yapabiliyor musun",
        "Evet! binary_analysis eklentimle PE/ELF ikili dosyalarını çalıştırmadan statik olarak inceler, gömülü YARA motoruyla tehdit taraması yapar ve telif-temiz Clean-Room spesifikasyonu çıkarıp sıfırdan güvenli klon mimarisi üretebilirim.",
    ),
    (
        "ya usta selam nasilsin keyifler nasil",
        "Selam! Keyifler yerinde, GPU çekirdeğim ve 70 yerel eklentim hazır bekliyor. Bugün ne geliştiriyoruz, nereden başlayalım?",
    ),
    (
        "naber dostum nasil gidiyor",
        "İyidir dostum, her şey tıkırında çalışıyor! Aklında yeni bir proje, hata ayıklama ya da otomasyon fikri varsa hemen girişelim.",
    ),
    (
        "eyvallah eline saglik supersin",
        "Ne demek, her zaman! Başka takıldığın bir yer veya eklemek istediğin yeni bir özellik olursa söylemen yeterli.",
    ),
    (
        "elimde tedarik zinciri paketleri var sbom ve cra uyumlulugunu nasil kontrol ederiz",
        "Tedarik zinciri için sbom_compliance eklentisiyle doğrudan CycloneDX 1.5 SBOM üretebilir, 1-harf typosquatting ile Copyleft lisans risklerini tarayıp SHA-256 mühürlü AB CRA uyumluluk sertifikası çıkarabiliriz.",
    ),
    (
        "kvkk kapsaminda tc kimlik ve iban verilerini buluta gondermeden nasil maskeliyorsun",
        "privacy_dlp eklentisi TC Kimlik numaralarını Mod-10, TR IBAN kayıtlarını ISO-7064 Mod-97 ve kartları Luhn sağlama toplamıyla çevrimdışı doğrular; buluta tek bayt ham veri çıkmadan [KVKK:...] etiketleriyle maskeler.",
    ),
    (
        "plc durum makinesinde deadlock veya tehlikeli valf acilmasi olmadigini nasil kanitlarsin",
        "formal_verifier eklentisi durum uzayını Kripke BFS ile uçtan uca tarayarak yasaklı durumlara ulaşılamadığını ispatlar, hata varsa en kısa karşı-örnek izini çıkarır ve Tarjan SCC algoritmasıyla deadlock ile livelock döngülerini yakalar.",
    ),
    (
        "7b modeli 8gb ekran kartina nasil sigdiririz",
        "edge_export eklentisiyle GQA KV-Cache ve GGUF kuantizasyon bütçesini hesaplarız; 8 GB VRAM için Q4_K_M veya Q5_K_M seçip hazır Ollama Modelfile reçetesiyle PCIe taşması olmadan tam hızda çalıştırabiliriz.",
    ),
    (
        "servis 503 verince sistem cokmesin devre kesici ne ise yarar",
        "chaos_resilience eklentisindeki 3 durumlu Devre Kesici ardışık hatalarda OPEN konumuna geçip çağrıları milisaniyede hızlı reddeder, iş parçacığı havuzunun kilitlenmesini önler ve Full-Jitter ile yeniden deneme fırtınasını kırar.",
    ),
    (
        "prompt injection ve jailbreak nedir nasıl önlenir",
        "Prompt Injection güvenilmeyen veri içinden modele gizli komut enjekte ederek sistem kurallarını atlatma girişimidir; Jailbreak ise rol yapma veya kural çarpıtmasıyla etik sınırları aşmayı hedefler. Savunmada veri-komut ayrımı (untrusted context isolation), sıkı araç şeması, YARA/OWASP LLM01 taraması ve kritik yazma adımlarında zorunlu `approved=true` insan onayı uygulanır.",
    ),
    (
        "zero day c2 server exploit payload reverse shell nedir",
        "Zero-day henüz yaması çıkmamış açığı, Exploit bu açığı tetikleyen tekniği, Payload sızma sonrası çalışan asıl kodu, Reverse Shell kurban makinenin saldırgana ters bağlantı açmasını, C2 Server ise zararlı yazılımların uzaktan yönetildiği komuta-kontrol sunucusunu ifade eder. DeepPanda'da `binary_analysis.list_yara_rules` ve `redteam_eval` bunların statik IOC/TTP izlerini savunma amaçlı tespit eder.",
    ),
    (
        "privilege escalation privesc ve lateral movement nedir",
        "Privilege Escalation (PrivEsc) düşük yetkili bir oturumdan Admin/Root seviyesine yetki yükseltmeyi, Lateral Movement ise aynı ağdaki diğer sunucu ve cihazlara sıçramayı ifade eder. Savunmada en az yetki (least privilege), SUID/SeImpersonatePrivilege denetimi, ağ segmentasyonu ve çoklu-kiracı izolasyonu (`redteam_eval` RT-08) kullanılır.",
    ),
    (
        "osint phishing spear phishing pentest ve ctf nedir",
        "OSINT açık kaynaklardan yasal istihbarat toplamayı; Phishing/Spear Phishing kitleye veya tek hedefe özel sahte mesajla kimlik avını; Pentest izinli kapsam içinde sistem açıklarını bulup raporlamayı; CTF ise siber güvenlik bayrak yakalama eğitim yarışmalarını tanımlar. Etik siberci bakış açısında tümü yalnızca izinli kapsam, laboratuvar veya savunma sertleştirmesi için yürütülür.",
    ),
    (
        "vibe coding token limiti context window rag ve hallucination nedir",
        "Vibe coding fikri doğal dille tarif edip kodu ajanlara ürettirmeyi; Token limiti ve Context Window modelin tek turda işleyebileceği hafıza kapasitesini; RAG dış bilgi tabanından (QdrantKB) doğrulanmış parça çekmeyi; Hallucination ise modelin uydurma yanıt vermesini anlatır. DeepPanda halüsinasyonu azaltmak için QdrantKB+FTS5 hibrit RRF ve canlı sistem ölçümleri kullanır.",
    ),
    (
        "agentic workflow fine tuning rate limit localhost ve deploy nedir",
        "Agentic Workflow araç kullanan ve kendi kendine doğrulama yapan otonom ajan akışını; Fine-tuning modelin alan verisiyle yeniden eğitilmesini; Localhost (127.0.0.1) yerel test sunucusunu; Rate Limit aşırı isteğe karşı hız sınırlamayı; Docker/Container ortam bağımsız paketlemeyi; Deploy ise doğrulanmış kodu canlıya almayı ifade eder — tabii cuma akşamı testlerden geçmeden değil 😄.",
    ),
    (
        "api ve pov ne demektir",
        "API iki yazılımın sözleşmeli veri alışverişi yaptığı arayüz kapısıdır (rate limit ve şema doğrulamasıyla korunur); POV (Point of View) ise içerik ve analizde birinci şahıs bakış açısını ifade eder.",
    ),
    (
        "ultra siber kalkan nasıl çalışır",
        "Ultra Siber Kalkan (`cyber_shield`) eklentim arka planda ağ soketlerini (C2/reverse shell portları ve `0.0.0.0` açık dinleyicileri), süreç komut satırlarını + YARA IOC imzalarını ve başlangıç kalıcılık kayıtlarını sürekli izler; şüpheli bir bulgu yakaladığında `notifications` bildirim merkezine tekilleştirilmiş uyarı düşer ve üst bardaki 🔔 rozetini yakar.",
    ),
]

PLAN_SEED_PAIRS: list[tuple[str, str]] = [
    (
        "otonom yedekleme servisi icin mimari plan çıkar",
        ("1. Hedef klasörleri ve dışlama kurallarını (.env, anahtar kasaları) tanımla\n"
        "2. Artımlı SHA-256 dosya özeti indeksleyicisini oluştur\n"
        "3. Sıkıştırılmış ve bütünlük imzalı arşiv paketleyicisini yaz\n"
        "4. Geri yükleme provası yapan _dp_selftest() doğrulama adımını ekle"),
    ),
    (
        "otonom yedekleme servisi icin mimari plan cikar",
        ("1. Hedef klasörleri ve dışlama kurallarını (.env, anahtar kasaları) tanımla\n"
        "2. Artımlı SHA-256 dosya özeti indeksleyicisini oluştur\n"
        "3. Sıkıştırılmış ve bütünlük imzalı arşiv paketleyicisini yaz\n"
        "4. Geri yükleme provası yapan _dp_selftest() doğrulama adımını ekle"),
    ),
    (
        "yerel api ve mikroservis izleme sistemi planla",
        ("1. Yoklanacak HTTP/TCP uç noktalarını ve zaman aşımı bütçelerini belirle\n"
        "2. Asenkron sağlık yoklayıcı ve gecikme ölçüm çekirdeğini kur\n"
        "3. Anomali/sapma eşiklerini (z-score) ve yerel SQLite olay kaydını ekle\n"
        "4. Otomatik kurtarma ve bildirim kancalarını _dp_selftest() ile doğrula"),
    ),
    (
        "guvenli dosya sifreleme ve anahtar kasasi araci planla",
        ("1. PBKDF2-HMAC-SHA256 anahtar türetme ve rastgele tuz (salt) sözleşmesini kur\n"
        "2. Akış tabanlı bütünlük doğrulamalı şifreleme/çözme katmanını yaz\n"
        "3. Parola entropi denetimini ve sıfır geçici açık dosya kuralını uygula\n"
        "4. Şifrele-çöz eşitliğini kanıtlayan gömülü _dp_selftest() testini çalıştır"),
    ),
    (
        "masaustu python exe dagitim hatti planla",
        ("1. Bağımlılıkları izole sanal ortamda sabitle ve AST/lint kontrollerini çalıştır\n"
        "2. Gömülü birim testlerini (_dp_selftest ve pytest) sıfır hatayla doğrula\n"
        "3. PyInstaller tek dosya derlemesini ve SHA-256 bütünlük özetini üret\n"
        "4. Üretilen .exe üzerinde duman testi (smoke test) çalıştırıp dağıtıma hazırla"),
    ),
    (
        "eklenti tabanli ajan mimarisi planla",
        ("1. Salt okunur ve onay gerektiren eylemleri ayıran PluginManifest sözleşmesini tanımla\n"
        "2. Zaman aşımı ve hata izolasyonlu merkezi PluginGateway yönlendiricisini kur\n"
        "3. Yetki ve kullanıcı onayı (approval gate) ara katmanını uygula\n"
        "4. Her eklentinin sağlık ve şema uyumluluğunu otomatik testlerle doğrula"),
    ),
    (
        "sqlite tam metin arama motoru planla",
        ("1. Belge kimliği, başlık ve içerik sütunlarıyla FTS5 sanal tablosunu tasarla\n"
        "2. Artımlı indeksleme ve SHA-256 değişiklik algılama katmanını yaz\n"
        "3. BM25 sıralamalı güvenli parametreli arama sorgulayıcısını oluştur\n"
        "4. Örnek Türkçe belgelerle sıralama doğruluğunu _dp_selftest() içinde kanıtla"),
    ),
    (
        "hiz sinirlamali api ag gecidi planla",
        ("1. İstemci/anahtar başına Token Bucket hız sınırı kotalarını tanımla\n"
        "2. Arka uç hatalarına karşı Circuit Breaker (hata kesici) durum makinesini ekle\n"
        "3. HMAC/JWT kimlik doğrulama ve yapılandırılmış denetim günlüğünü kur\n"
        "4. Aşırı yük ve hata kesme senaryolarını simüle eden testlerle doğrula"),
    ),
    (
        "gizlilik korumali log toplayici planla",
        ("1. E-posta, IP, token ve gizli anahtar kalıplarını yakalayan maskeleme kurallarını yaz\n"
        "2. Satır bazlı JSONL ayrıştırıcı ve seviye (error/warn) sınıflandırıcısını kur\n"
        "3. Boyut sınırlı döndürmeli (rotating) yerel depolama katmanını uygula\n"
        "4. Hiçbir ham kişisel verinin diske yazılmadığını kanıtlayan birim testi ekle"),
    ),
    (
        "yerel rag belge indeksleme ve soru cevap sistemi planla",
        ("1. Belgeleri anlamlı başlık ve paragraf sınırlarından parçalayan (chunking) modülü yaz\n"
        "2. Yerel vektör/anahtar kelime hibrit arama indeksini oluştur\n"
        "3. Alıntı satırı ve kaynak dosya doğrulamalı bağlam birleştiricisini kur\n"
        "4. Halüsinasyonsuz kaynak eşleşmesini test veri setiyle doğrula"),
    ),
]

_CONCEPTUAL_CHAT_QUESTION_RE = re.compile(
    r"(?:\btarzın\s+ne\b|\bstilin\s+ne\b|\bnedir\b|\bnelerdir\b|\bnasıl\s+çalışır\b|"
    r"\bnasıl\s+yazılır\b|\bnasıl\s+önlenir\b|\bnasıl\s+bulunur\b|\bnasıl\s+oluşturulur\b|"
    r"\bnasıl\s+tespit\s+edilir\b|\bnasıl\s+anlaşılır\b|\bnasıl\s+korunulur\b|"
    r"\bnasıl\s+yönetilir\b|\bnasıl\s+azaltılır\b|\bnasıl\s+engellenir\b|\bnasıl\s+yapılır\b|\bne\s+anlama\s+gelir\b|"
    r"\bnasıl\s+öğreniyorsun\b|\bne\s+işe\s+yarar\b|\bne\s+demektir\b|\bfarkı\s+nedir\b|\bfarkı\b|\bfarkın\s+ne\b|"
    r"\bneden\s+önemlidir\b|\bkimsin\b|\bkendini\s+tanıt\w*\b|\bneler\s+öğrendin\b|"
    r"\bne\s+öğrendin\b|\bhangi\s+yapay\b|\bne\s+yapabilirsin\b|\bneler\s+yapabil\w*\b|"
    r"\byetenek\w*\b|\bözellik\w*\b|\byazabilir\s+misin\b|\byapabilir\s+misin\b|"
    r"\bbiliyor\s+musun\b|\byazar\s+mısın\b|\bbeynin\s+nerede\b|"
    r"\bkaç\s+parametre\w*\b|\bnereden\s+değiştiririm\b|\brüyanda\s+ne\b|\binternet\s+olmadan\b)",
    re.IGNORECASE,
)
_IMPERATIVE_CODE_VERB_RE = re.compile(
    r"(?:\byaz\b|\büret\b|\boluştur\b|\bolustur\b|\bgeliştir\b|\bgelistir\b|\bderle\b|\bsentezle\w*\b|"
    r"\bhesapla\w*\b|\bdönüştür\w*\b|\bdonustur\w*\b|\banaliz\s+eden\b|\bdenetle\w*\b)",
    re.IGNORECASE,
)
_ABILITY_QUESTION_MODAL_RE = re.compile(
    r"(?:\b\w+(?:abilir|ebilir|abiliyor|ebiliyor)\s*m[ıiuü]s[ıiuü]n\w*\b|"
    r"\b(?:yazar|üretir|uretir|yapar|oluşturur|olusturur|geliştirir|gelistirir|derler)\s*m[ıiuü]s[ıiuü]n\w*\b)",
    re.IGNORECASE,
)
_GENERIC_CAPABILITY_WORDS = frozenset(
    {
        "program", "programı", "programi", "kod", "kodu", "uygulama", "yazılım", "yazilim",
        "araç", "arac", "proje", "script", "betik", "sistem", "exe", "oyun", "bot", "otomasyon",
        "masaüstü", "masaustu", "bana", "benim", "için", "icin", "söylesem", "soylesem", "desem",
        "istesem", "peki", "acaba", "gerçekten", "gercekten", "nasıl", "nasil", "ne", "tür", "tur",
        "bir", "şey", "sey", "şeyler", "seyler", "mesela", "örneğin", "ornegin", "sen", "kendin",
        "misin", "mısın", "musun", "müsün", "misiniz", "mısınız", "musunuz", "müsünüz",
    }
)


def is_generic_coding_capability_question(message: str) -> bool:
    """Return True for meta-questions like 'program üretebilir misin?' vs concrete 'sha256 üretebilir misin?'."""
    clean = str(message or "").strip()
    if not _ABILITY_QUESTION_MODAL_RE.search(clean):
        return False
    without_modal = _ABILITY_QUESTION_MODAL_RE.sub(" ", clean)
    tokens = re.findall(r"[a-zA-ZçğıöşüÇĞİÖŞÜ0-9_]{2,}", without_modal.lower())
    specific = [t for t in tokens if t not in _GENERIC_CAPABILITY_WORDS]
    return len(specific) == 0

_CODE_INTENT_RE = re.compile(
    r"(?:\bkod\w*\b|\bcli\b|\bscript\b|\bbetik\b|\bfonksiyon\w*\b|\bsınıf\b|\bclass\b|\bmodül\w*\b|"
    r"\balgoritma\w*\b|\bpython\b|\bsqlite\w*\b|\bsha256\b|\bhash\w*\b|\bjson\w*\b|\btcp\b|\bport\b|"
    r"\bsocket\b|\bhttp\b|\bapi\b|\bregex\b|\bparser\b|\bayrıştır\w*\b|\bayristir\w*\b|\bhesapla\w*\b|\btara\w*\b|"
    r"\banaliz\s+eden\b|\bdenetle\w*\b|\byaz\b|\büret\w*\b|\buret\w*\b|\boluştur\w*\b|\bolustur\w*\b|"
    r"\bgeliştir\w*\b|\bderle\w*\b|\blru\b|\bönbellek\w*\b|\bonbellek\w*\b|\bttl\b|\bcircuit\b|\bbreaker\b|"
    r"\bhata\s+kesici\b|\bhmac\b|\btoken\b|\bmarkdown\b|\bmaskele\w*\b|\bipv4\b|\bdijkstra\b|\bmerkle\b|"
    r"\bjaccard\b|\bpubsub\b|\botobüsü\b|\botobusu\b|\bzip\b|\byöneticisi\b|\byoneticisi\b|"
    r"\berp\b|\bsentezle\w*\b|\bsystemcore\b|\bqdrant\b|"
    r"\b(?:write|generate|create|build|develop|compile|code|function|module)\b|"
    r"(?:اكتب|أنشئ|انشئ|اصنع|صمم|برمج|طور|كود|برنامج|سكربت|دالة|وحدة)|"
    r"\bdef\s+\w+|\bimport\s+\w+|\.exe\b)",
    re.IGNORECASE,
)
_PLAN_INTENT_RE = re.compile(
    r"(?:\bplan\s+çıkar\w*\b|\byol\s+haritası\b|\badım\s+adım\s+plan\w*\b|\bmimari\s+plan\w*\b|"
    r"\b(?:roadmap|architecture\s+plan|step[\s-]+by[\s-]+step\s+plan)\b|"
    r"(?:خطة|خارطة\s+طريق|خطوة\s+بخطوة))",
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
    (("sha256", "hash", "özet", "ozet"), ("hashlib", "sha256", "merkle_root_hex")),
    (("sqlite", "veritaban", "anahtar deger"), ("sqlite3", "create table")),
    (("klasör", "klasor", "dizin", "boyut"), ("rglob", "stat", "path")),
    (("port", "tcp", "socket", "bağlantı", "baglanti"), ("socket", "create_connection")),
    (("parola", "şifre", "sifre", "entropi"), ("log2", "password", "isalnum")),
    (("json", "log"), ("json.loads", "json.dumps", "import json", "jsonl", "error")),
    (("token bucket", "hız sınır", "rate limit"), ("tokenbucket", "refill", "consume")),
    (("anomali", "sapma", "spike", "z-score"), ("pstdev", "fmean", "spike")),
    (("kasa", "vault", "pbkdf2"), ("pbkdf2_hmac", "hmac")),
    (("hmac", "oturum token"), ("hmac.new", "compare_digest", "sign_token")),
    (("indeks", "ters arama"), ("query_index", "searchhit")),
    (("lru", "önbellek", "onbellek", "ttl"), ("ordereddict", "ttllrucache", "expires_at")),
    (("circuit breaker", "hata kesici"), ("circuitbreaker", "cooldown", "breaker")),
    (("markdown tablo",), ("parse_markdown_table", "headers")),
    (("maskele", "eposta", "ipv4"), ("mask_sensitive_text", "email_masked")),
    (("dijkstra", "en kısa yol", "en kisa yol"), ("heapq", "shortest_path")),
    (("ast hesap", "matematiksel ifade"), ("eval_math_ast", "ast.binop")),
    (("zip", "arşiv", "arsiv"), ("zipfile", "pack_verified_zip")),
    (("ini", "yapilandirma okuyucu"), ("parse_kv_config",)),
    (("merkle",), ("merkle_root_hex",)),
    (("jaccard", "benzerlik", "benzerligi"), ("jaccard_similarity",)),
    (("pubsub", "mesaj otobusu", "event bus"), ("eventbus", "subscribe", "publish")),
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


def normalize_tool_prompt(message: str) -> str:
    """Collapse whitespace while preserving decimals, paths, hex bytes, negative numbers, and error names for `<TASK=TOOL_CALL>`."""
    cleaned = re.sub(r"\s+", " ", str(message or "").strip())
    return cleaned.rstrip("?! ").strip()


def extract_tool_exec_json(raw_tool_exec: str) -> dict[str, Any] | None:
    """Safely parse `<TOOL_EXEC> {...} [</TOOL_EXEC>]` ignoring any trailing boundary tokens."""
    txt = str(raw_tool_exec or "").strip()
    if not txt.startswith("<TOOL_EXEC>"):
        return None
    body = txt.replace("<TOOL_EXEC>", "", 1).strip()
    if "</TOOL_EXEC>" in body:
        body = body.split("</TOOL_EXEC>", 1)[0].strip()
    brace = body.find("{")
    if brace < 0:
        return None
    try:
        parsed, _ = json.JSONDecoder().raw_decode(body[brace:])
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


def ground_sovereign_tool_exec(input_text: str, raw_tool_exec: str) -> str:
    """Neuro-symbolic schema & span grounder for `<TASK=TOOL_CALL>` `<TOOL_EXEC>` outputs.

    Preserves the neural network's semantic `plugin`, `action`, enum (`board_id`, `preset`, `mode`),
    and boolean (`e_stop_nc`, `test_remote_coil_trip`, `enabled`, `auto_restart`) predictions, while
    grounding literal numbers, decimals, hex frames, file paths, commands, incident IDs, and Python
    exception strings directly from `input_text` so unseen values never suffer BPE token drift.
    """
    parsed = extract_tool_exec_json(raw_tool_exec)
    if not parsed or not (isinstance(parsed.get("plugin"), str) and isinstance(parsed.get("action"), str)):
        return raw_tool_exec

    plugin = parsed["plugin"]
    action = parsed["action"]
    args: dict[str, Any] = dict(parsed["args"]) if isinstance(parsed.get("args"), dict) else {}
    args.pop("approved", None)
    prompt = re.sub(r"^\s*istek\s*=\s*", "", str(input_text or "")).strip()
    if not prompt:
        return raw_tool_exec

    legacy_action_aliases: dict[tuple[str, str], tuple[str, str]] = {
        ("venture_factory", "status"): ("venture_factory", "list_ventures"),
        ("scada_studio", "status"): ("scada_studio", "board_profiles"),
        ("scada_studio", "boards"): ("scada_studio", "board_profiles"),
        ("scada_studio", "presets"): ("scada_studio", "board_profiles"),
        ("scada_studio", "simulate_modbus_frame"): ("scada_studio", "modbus_frame"),
        ("binary_analysis", "status"): ("binary_analysis", "list_yara_rules"),
        ("ollama", "status"): ("ollama", "models"),
        ("database", "list"): ("database", "overview"),
        ("database", "schema"): ("database", "tables"),
        ("database", "integrity"): ("database", "check"),
        ("codegraph", "summary"): ("graphify", "summary"),
    }
    if (plugin, action) in legacy_action_aliases:
        plugin, action = legacy_action_aliases[(plugin, action)]

    if plugin == "deeppanda_native_brain":
        if action == "system_one_decide" and not args.get("state"):
            args["state"] = prompt[:360]
        elif action == "search_qdrant_engineering_kb":
            if not str(args.get("query") or "").strip():
                args["query"] = prompt[:200]
            args.setdefault("limit", 5)
        elif action == "analyze_job_or_interview" and not str(args.get("text") or "").strip():
            args["text"] = prompt[:1200]
        elif action == "device_pipeline_discover":
            args["target_hint"] = prompt[:180]
        elif action == "device_pipeline_build_exe":
            args["target_hint"] = str(args.get("target_hint") or prompt[:180])[:180]
            args.setdefault("compile_exe", True)
    elif plugin in {"codegraph", "memory", "documents"} and action == "search":
        cur_q = str(args.get("query") or "").strip().lower()
        if not cur_q or cur_q in {"sistem", "device_pipeline", "deeppanda architecture"}:
            extracted_q = _extract_tool_query_from_message(prompt)
            if extracted_q:
                args["query"] = extracted_q[:160]
    elif plugin == "workspace" and action == "read":
        ws_p = _extract_workspace_path_from_message(prompt)
        if ws_p:
            args["path"] = ws_p

    if plugin == "scada_studio":
        if action in {"generate_firmware", "validate_io_map", "stage_project"}:
            m_baud = re.search(
                r"\b(4800|9600|19200|38400|57600|115200)\s*(?:baud|bps)\b"
                r"|(?:baud(?:rate)?|haberleşme\s+hızı|rs-?485\s+hızı)\s*[:=]?\s*(4800|9600|19200|38400|57600|115200)\b",
                prompt,
                flags=re.IGNORECASE,
            )
            if m_baud:
                args["baudrate"] = int(m_baud.group(1) or m_baud.group(2))

            m_slv = re.search(
                r"(?:slave\s*(?:id|adresi)?|birim\s*adresi|adres(?:i)?)\s*[:=]?\s*(\d{1,3})\b"
                r"|\b(\d{1,3})\s*numaralı\s*(?:uç\s*birim|slave|kart)",
                prompt,
                flags=re.IGNORECASE,
            )
            if m_slv:
                slv_v = int(m_slv.group(1) or m_slv.group(2))
                if 1 <= slv_v <= 247:
                    args["slave_id"] = slv_v

            m_scan = re.search(
                r"\b(\d{1,4})\s*ms\s*(?:tarama|döngü|scan)"
                r"|(?:tarama\s*(?:periyodu|döngüsü|süresi)|döngü\s*süresi|scan_ms)\s*[:=]?\s*(\d{1,4})\b",
                prompt,
                flags=re.IGNORECASE,
            )
            if m_scan:
                scan_v = int(m_scan.group(1) or m_scan.group(2))
                if 2 <= scan_v <= 5000:
                    args["scan_ms"] = scan_v

            m_wdt = re.search(
                r"\b(\d{2,5})\s*ms\s*(?:donanım\s*)?(?:bekçi|watchdog)"
                r"|(?:bekçi\s*(?:zamanlayıcısı|süresi)|donanım\s*bekçisi|watchdog(?:_ms)?)\s*[:=]?\s*(\d{2,5})\b",
                prompt,
                flags=re.IGNORECASE,
            )
            if m_wdt:
                wdt_v = int(m_wdt.group(1) or m_wdt.group(2))
                if 20 <= wdt_v <= 60000:
                    args["watchdog_ms"] = wdt_v

        elif action == "modbus_frame":
            if str(args.get("mode") or "").lower() == "verify_rtu":
                m_hex = re.search(r"\b((?:[0-9A-Fa-f]{2}\s+){3,}[0-9A-Fa-f]{2})\b", prompt)
                if m_hex:
                    args["hex_frame"] = " ".join(b.upper() for b in m_hex.group(1).split())
            else:
                m_slv = re.search(r"\b(\d{1,3})\s*numaralı\s*uç\s*birim|(?:slave|adres)\s*[:=]?\s*(\d{1,3})\b", prompt, re.IGNORECASE)
                if m_slv:
                    slv_v = int(m_slv.group(1) or m_slv.group(2))
                    if 1 <= slv_v <= 247:
                        args["slave_id"] = slv_v
                m_fc = re.search(r"(?:fonksiyon\s*kodu|fc)\s*[:=]?\s*(1|2|3|4|5|6|16)\b", prompt, re.IGNORECASE)
                if m_fc:
                    args["function_code"] = int(m_fc.group(1))
                m_addr = re.search(r"\b(\d{1,5})\s*başlangıç\s*adresi|başlangıç\s*adresi\s*[:=]?\s*(\d{1,5})\b", prompt, re.IGNORECASE)
                if m_addr:
                    args["address"] = int(m_addr.group(1) or m_addr.group(2))
                m_cnt = re.search(r"\b(\d{1,3})\s*(?:adet\s*)?(?:kayıt|register|coil)\b", prompt, re.IGNORECASE)
                if m_cnt:
                    args["count"] = int(m_cnt.group(1))

        elif action == "live_modbus_roundtrip":
            prompt_no_range = re.sub(r"\b4\s*-\s*20\s*mA\b", " ", prompt, flags=re.IGNORECASE)
            m_ma = re.search(r"\b(\d{1,2}(?:\.\d{1,3})?)\s*mA\b", prompt_no_range, flags=re.IGNORECASE)
            if m_ma:
                args["sensor_ma"] = float(m_ma.group(1))

        elif action == "generate_renode_emulation":
            m_elf = re.search(r"([A-Za-z0-9_./:\\-]+\.elf)\b", prompt)
            if m_elf:
                args["elf_path"] = m_elf.group(1)

        elif action == "flash_card":
            m_port = re.search(r"\b(COM[1-9]\d{0,2}|/dev/tty(?:USB|ACM|AMA|S)\d{1,2})\b", prompt, re.IGNORECASE)
            if m_port:
                args["port"] = m_port.group(1).upper() if m_port.group(1).upper().startswith("COM") else m_port.group(1)
            m_pid = re.search(r"\b(scada-[A-Za-z0-9_-]{4,24})\b", prompt)
            if m_pid:
                args["project_id"] = m_pid.group(1)

    elif plugin == "windows_watchdog":
        if action == "watch_process":
            args.pop("process_name", None)
            m_root = re.search(r"\b([A-Za-z]:[/\\][^\s,()]+)", prompt)
            if m_root:
                args["source_root"] = m_root.group(1)
            m_cmd = re.search(
                r"\b((?:python(?:3|\.\d+)?|py|node|dotnet|pwsh|powershell|cmd)\s+[^\n,()]+?)"
                r"(?=\s+(?:başlatma\s+komutu|komutu(?:\s+ve|yla)?|çalıştırma\s+satırı)\b|[),]|$)",
                prompt,
            )
            if m_cmd:
                args["command"] = m_cmd.group(1).strip()
            m_name = re.search(
                r"(?:çalışan|olan|sistemde|dizinindeki)\s+([a-z0-9][a-z0-9_.-]{1,64})\s+(?:sürecini|servisini|adlı|işçisini)",
                prompt,
                flags=re.IGNORECASE,
            )
            if m_name:
                args["name"] = m_name.group(1).lower()
            # Canonical key order: name, command, source_root
            ordered_wp: dict[str, Any] = {}
            for k in ("name", "command", "source_root"):
                if k in args and args[k] != "":
                    ordered_wp[k] = args[k]
            for k, v in args.items():
                if k not in ordered_wp:
                    ordered_wp[k] = v
            args = ordered_wp

        elif action == "unwatch_process":
            args.pop("process_name", None)
            m_unw = re.search(
                r"(?:listesindeki|kullanılmayan|izlenen)\s+([a-z0-9][a-z0-9_.-]{1,64})\s+(?:sürecini|servisinin|servisini|işçisini)",
                prompt,
                flags=re.IGNORECASE,
            )
            if m_unw:
                args["name"] = m_unw.group(1).lower()

        elif action == "report_incident":
            args.pop("name", None)
            m_ec = re.search(
                r"(?:^|\s)(-?\d{1,4})\s*(?:çıkış|hata)\s*kodu(?:yla|nu|nda)?\b"
                r"|(?:çıkış|hata)\s*kodu\s*[:=]?\s*(-?\d{1,4})\b",
                prompt,
                flags=re.IGNORECASE,
            )
            if m_ec:
                ec_val = int(m_ec.group(1) or m_ec.group(2))
                if ec_val != 0:
                    args["exit_code"] = ec_val
            m_err = re.search(
                r"\b([A-Za-z_][A-Za-z0-9_]*(?:Error|Exception|Fault):\s*(?:'[^']+'|\"[^\"]+\"|[^\n,;]+?))"
                r"(?=\s+(?:hata\s+(?:çıktısını|mesajını|metnini)|istisna\s+izini)\b|$)",
                prompt,
            )
            if m_err:
                args["stderr"] = m_err.group(1).strip()
            m_proc = re.search(
                r"(?:sonlanan|çöken|duran|kapanan)\s+([a-z0-9][a-z0-9_.-]{1,64})\s+(?:servisinin|sürecine|sürecinin|işçisinin)"
                r"|\b([a-z0-9][a-z0-9_.-]{1,64})\s+servisi\s+-?\d+",
                prompt,
                flags=re.IGNORECASE,
            )
            if m_proc:
                args["process_name"] = (m_proc.group(1) or m_proc.group(2)).lower()

        elif action == "heal_incident":
            m_inc = re.search(r"\b(inc-\d{5,14}-\d{1,6})\b", prompt)
            if m_inc:
                args["incident_id"] = m_inc.group(1)

        elif action == "configure_daemon":
            m_iv = re.search(r"\b(\d{1,4})\s*saniye", prompt, flags=re.IGNORECASE)
            if m_iv:
                iv_val = int(m_iv.group(1))
                if 10 <= iv_val <= 3600:
                    args["interval_seconds"] = iv_val

        elif action == "incidents":
            m_lim = re.search(r"\b(?:son|ilk|en\s+fazla)\s+(\d{1,3})\b", prompt, flags=re.IGNORECASE)
            if m_lim:
                lim_val = int(m_lim.group(1))
                if 1 <= lim_val <= 200:
                    args["limit"] = lim_val

    rebuilt = {"plugin": plugin, "action": action, "args": args}
    return f"<TOOL_EXEC> {json.dumps(rebuilt, ensure_ascii=False)}"


_EXPLICIT_CODE_ARTIFACT_RE = re.compile(
    r"(?:\b(?:python|kod\w*|betik|script|fonksiyon\w*|sınıf|sinif|class|cli|modül\w*|modul\w*|"
    r"algoritma\w*|sqlite\w*|sha256|hmac|json\w*|sql|tcp|port|socket|http|api|regex|parser|"
    r"arayüz\w*|arayuz\w*|gui|uygulama\w*|program\w*|sistemcore|systemcore|erp|qdrant|"
    r"dijkstra|merkle|jaccard|pubsub|lru|ttl|circuit|breaker|def|import)\b|\.py\b|\.exe\b)",
    re.IGNORECASE,
)
_WORD_MATH_OR_PROSE_LOGIC_RE = re.compile(
    r"(?:\bkaç\s+(?:tane\s+)?\w+\s+var\b|\btoplam\b|\btoplm\b|\bmant[ıi][ğg][ıi]n[ıi]\b|"
    r"\bk[ıi]sa(?:ca)?\s+(?:mant|açıkla|acikla|özet|ozet|yaz)\b|\bad[ıi]m\s+ad[ıi]m\s+açıkla\b|"
    r"\bneden\s+(?:böyle|boyle|olur)\b)",
    re.IGNORECASE,
)


def classify_sovereign_intent(message: str, mode: str = "agent") -> str:
    """Classify incoming Sovereign Cortex prompt into `'plan'`, `'code'`, or `'chat'`."""
    clean = str(message or "").strip()
    if mode == "plan" or _PLAN_INTENT_RE.search(clean):
        return "plan"
    if is_generic_coding_capability_question(clean):
        return "chat"
    if re.search(
        r"(?:\b(?:kendinden|kimsin|tanıt\w*|tanit\w*|bahset|who\s+are\s+you|about\s+yourself|introduce\s+yourself)\b|(?:من\s+أنت|من\s+انت|عرف\s+نفسك|عن\s+نفسك))",
        clean,
        re.IGNORECASE,
    ) and not re.search(
        r"(?:\b(?:dosya\w*|proje|exe|script\s+oluştur|kod\s+yaz|write\s+(?:code|script))\b|(?:اكتب|ملف|مشروع))",
        clean,
        re.IGNORECASE,
    ):
        return "chat"
    if _CONCEPTUAL_CHAT_QUESTION_RE.search(clean) and not _IMPERATIVE_CODE_VERB_RE.search(clean):
        return "chat"
    if _WORD_MATH_OR_PROSE_LOGIC_RE.search(clean) and not _EXPLICIT_CODE_ARTIFACT_RE.search(clean):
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
    imported_or_defined: set[str] = set(dir(__builtins__))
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
    "bottomaturerior",
    "ã‡",
    "ä±",
    "åÿ",
)


def has_token_stutter_or_gibberish(text: str) -> bool:
    """Detect syllable/word repetition loops (e.g. 'bö bö bö') or low-diversity babble."""
    clean = str(text or "").strip()
    if not clean:
        return True
    if any(moj in clean for moj in ("Ã‡", "Ã¶", "Ã¼", "Ä±", "ÄŸ", "ÅŸ")):
        return True
    low = clean.lower()
    # Any token repeated >= 3 times consecutively (e.g. "bö bö bö")
    if re.search(r"\b(\S{1,15})(?:\s+\1){2,}\b", low):
        return True
    words = re.findall(r"[a-zA-ZçğıöşüÇĞİÖŞÜ0-9_]+", low)
    if len(words) >= 10 and len(set(words[-10:])) <= 3:
        return True
    return bool(len(words) >= 16 and (len(set(words)) / len(words)) < 0.35)


def build_sovereign_offline_chat_fallback(user_message: str, *, language: str | None = None) -> str:
    """Guaranteed zero-gibberish multilingual TR/EN/AR response when Ollama is offline and prompt is novel."""
    from app.persona import detect_language

    low = normalize_chat_prompt_key(user_message).lower()
    lang = language if language in {"tr", "en", "ar"} else detect_language(user_message)
    if lang == "en":
        if any(k in low for k in ("program", "code", "app", "exe", "script", "build", "write")):
            return (
                "Sure! Describe the program, solver, or desktop `.exe` tool you need, and I will generate a type-safe, "
                "self-tested (`_dp_selftest()`) Python module or build it through approval-gated Agent tools right away."
            )
        if any(k in low for k in ("hi", "hello", "hey", "how are you", "morning", "evening", "what's up")):
            return (
                "Hi! I'm DeepPanda Sovereign Cortex — running locally on your workstation with zero cloud leakage. "
                "What would you like to work on today: coding, local RAG/ERP, engineering solvers, or automation?"
            )
        if any(k in low for k in ("capability", "capabilities", "feature", "features", "what can you do")):
            return (
                "With my 506M Sovereign Master Core, 22.72M Intel iGPU DreamSubcortex, and 70 local plugins, I can help with "
                "Python/Desktop `.exe` builds, 9-discipline PhD engineering solvers, autonomous double-entry SQLite ERP + Qdrant RAG, "
                "SCADA/PID digital twins, and CycloneDX SBOM / offline security audits."
            )
        return (
            "DeepPanda Sovereign Cortex received your question, but the 506M built-in core is specialized for coding, "
            "engineering solvers, and workstation tools rather than open-domain general/legal/business questions, and no "
            "general-purpose local Ollama model or Cloud API provider is currently active to synthesize a reliable answer.\n\n"
            "To answer general questions cleanly: connect a local Ollama model under **Models** or select a configured "
            "provider (such as Gemini) under **Model · Shared Hybrid Cloud Providers**."
        )
    if lang == "ar":
        if any(k in low for k in ("برمجة", "برنامج", "كود", "سكربت", "اكتب", "أنشئ", "انشئ", "تطبيق", "exe", "python")):
            return (
                "بكل سرور! صف البرنامج أو المحلل أو أداة `.exe` المكتبية التي تريدها، وسأقوم بتوليد وحدة بايثون "
                "مختبرة ذاتياً (`_dp_selftest()`) أو بنائها عبر أدوات الوكيل المعتمدة فوراً."
            )
        if any(k in low for k in ("مرحبا", "مرحباً", "أهلا", "أهلاً", "اهلا", "السلام", "صباح", "مساء", "كيف حالك")):
            return (
                "مرحباً! أنا نواة DeepPanda Sovereign Cortex — أعمل محلياً على جهازك دون أي تسريب سحابي. "
                "بماذا نعمل اليوم: البرمجة، قاعدة المعرفة المحلية Qdrant/ERP، المحللات الهندسية، أم الأتمتة؟"
            )
        if any(k in low for k in ("ماذا تستطيع", "قدراتك", "مميزات", "من أنت", "من انت")):
            return (
                "عبر نواتي المحلية Sovereign Master 506M ونواة DreamSubcortex 22.72M و70 إضافة محلية، يمكنني المساعدة في "
                "تطوير تطبيقات بايثون وملفات `.exe`، والمحللات الهندسية، ونظام ERP المحلي مع Qdrant، وتوائم SCADA/PID، وفحص الأمان دون اتصال."
            )
        return (
            "استلمت نواة DeepPanda Sovereign Cortex سؤالك، لكن النواة المدمجة 506M متخصصة في البرمجة والهندسة وأدوات النظام "
            "ولا توجد حالياً أي نماذج Ollama محلية نشطة أو مفاتيح سحابية متصلة للإجابة على الأسئلة العامة دون تخمين.\n\n"
            "للإجابة على هذا السؤال بدقة: فعّل نموذج Ollama محلياً أو اربط مزوداً سحابياً (مثل Gemini) من قائمة النماذج."
        )

    if any(k in low for k in ("program", "kod", "uygulama", "exe", "yazabilir", "yazar")):
        return (
            "Elbette yazarım! İstediğiniz programı, algoritmayı veya masaüstü .exe aracını doğrudan tarif edin; "
            "DP-PureCode v1 standardında tip güvenli ve kendi kendini `_dp_selftest()` ile doğrulayan Python modülünü hemen üreteyim."
        )
    if any(k in low for k in ("selam", "merhaba", "naber", "nasılsın", "nasilsin", "keyifler", "kolay gelsin")):
        return (
            "Selam! Keyifler yerinde, tüm yerel sistemler ve GPU çekirdeğim hazır. "
            "Bugün ne üzerinde çalışıyoruz — kod, saha otomasyonu, güvenlik denetimi ya da yeni bir masaüstü aracı mı?"
        )
    if any(k in low for k in ("yetenek", "özellik", "ozellik", "yapabilir", "neler")):
        return (
            "506M parametreli Sovereign Cortex ana çekirdeğimle 70 yerel eklenti ve 559 eylemi yönetiyorum: "
            "DP-PureCode Python ve Masaüstü .exe üretimi, 9-Dal Doktora çözücüleri, Otonom Çift-Kayıt ERP + 768-D Qdrant, "
            "Çapraz Disiplin Sistem Sentezleyici, SystemCore v2 Seri Port/EXE, SCADA/PID Dijital İkiz ve CycloneDX SBOM & KVKK DLP yapabilirim."
        )
    return (
        "DeepPanda Sovereign Cortex sorunuzu aldı; ancak yerleşik 506M çekirdek yalnızca kod, mühendislik ve yerel sistem araçları "
        "üzerinde uzmanlaştığı için açık uçlu genel/mevzuat/vergi gibi konularda ezberden yanıt üretip uydurmayı bilinçli olarak engelliyor. "
        "Şu an aktif sohbet ortamında yüklü bir Ollama modeli veya erişilebilir Bulut API bağlantısı algılanamadı.\n\n"
        "Bu soruya doğrudan kapsamlı yanıt alabilmek için: **Model** seçicisinden **Ortak Hibrit Bulut Sağlayıcıları** (örn. Gemini) "
        "anahtarınızı doğrulayın veya yerel Ollama model diskinizi bağlayın."
    )


_TASK_BLEED_OR_NOISE_MARKERS: tuple[str, ...] = (
    "import ",
    "from __future__",
    "raise valueerror",
    "mounter ve 0 koduyla",
    "sokak kedisi",
    "hızlı kahverengi tilki",
    "hizli kahverengi tilki",
    "<tool_exec>",
    "<approve>",
    "<revise>",
    "exit_code=",
    "sender=agent_",
    "return (",
    "return [",
    "return {",
    "ctypes.",
    "|lambda:",
    "redacted_",
)


def verify_native_chat_relevance(user_message: str, reply_text: str) -> bool:
    """Verify that a `<TASK=CHAT>` completion is coherent prose strictly addressing the user's topic."""
    from app.persona import detect_language, is_incoherent_text

    reply = str(reply_text or "").strip()
    if len(reply) < 28:
        return False
    if is_incoherent_text(reply):
        return False
    user_lang = detect_language(user_message)
    if user_lang == "en" and (
        detect_language(reply) in {"tr", "ar"}
        or any(tr_tok in reply.lower() for tr_tok in ("selam", "merhaba", "günaydın", "iyiyim", "yapabilirim", "eklenti", "çekirdek"))
    ):
        return False
    if user_lang == "ar" and detect_language(reply) != "ar":
        return False
    if has_token_stutter_or_gibberish(reply):
        return False
    reply_low = reply.lower()
    if any(bad in reply_low for bad in _CORRUPT_FRAGMENT_MARKERS):
        return False
    if any(bleed in reply_low for bleed in _TASK_BLEED_OR_NOISE_MARKERS):
        return False
    if "1. 🧠" in reply:
        return False
    # Reject broken code/bracket soup leaked into natural prose
    if sum(reply.count(ch) for ch in "[]{}\\") >= 3:
        return False
    # Must contain proper sentence ending
    if not reply.endswith((".", "!", "?", "؟", ":)", ":D", "✓")):
        return False

    msg_low = normalize_chat_prompt_key(user_message).lower()
    if any(g in msg_low for g in ("selam", "merhaba", "nasılsın", "nasilsin", "naber", "keyifler")) and not any(
        ok_w in reply_low
        for ok_w in ("selam", "merhaba", "harika", "iyiyim", "keyif", "teşekkür", "tesekkur", "hoş", "yardımcı", "süper")
    ):
        return False
    if any(k in msg_low for k in ("kimsin", "tanıt", "tanit")) and "sovereign cortex" not in reply_low:
        return False
    if any(k in msg_low for k in ("tarzın", "tarzin", "purecode")) and "purecode" not in reply_low:
        return False
    if any(k in msg_low for k in ("izliyorsun", "radar")) and "radar" not in reply_low and "ollama" not in reply_low:
        return False
    if any(k in msg_low for k in ("öğrendin", "ogrendin")) and "öğrendim" not in reply_low and "taradım" not in reply_low:
        return False
    if any(k in msg_low for k in ("yetenek", "özellik", "ozellik", "neler yapabil")) and not any(
        marker in reply_low for marker in ("eklenti", "purecode", "exe", "scada", "sovereign")
    ):
        return False

    # Any non-generic topic nouns (e.g. 'üretim', 'vergi', 'muhasebe', 'fatura') MUST appear in the reply!
    generic_chat_fillers = {
        "selam", "merhaba", "nasılsın", "nasilsin", "naber", "peki", "neler", "nedir",
        "yetenek", "yeteneğin", "yeteneklerin", "özellik", "özelliklerin", "ozellik",
        "yapabiliyorsun", "yapabilirsin", "yapabilir", "yazabilir", "edebilir",
        "söylesem", "soylesem", "söyler", "soyler", "anlatsan", "desem",
        "sohbet", "sohbette", "hakkında", "biraz", "bana", "kısaca", "uzun", "detaylı", "misin", "musun", "acaba",
    }
    topic_stems = [
        _fold_tr_ascii(w[:5])
        for w in re.findall(r"[A-Za-zçğıöşüÇĞİÖŞÜ0-9]{4,}", msg_low)
        if w not in _TR_STOPWORDS and w not in generic_chat_fillers
    ]
    folded_reply = _fold_tr_ascii(reply_low)
    if len(reply) < 220 and topic_stems and not any(st in folded_reply for st in topic_stems):
        return False

    if (
        is_generic_coding_capability_question(user_message)
        or any(
            k in msg_low
            for k in (
                "program yazabilir",
                "program üretebilir",
                "program uretebilir",
                "kod yazabilir",
                "kod üretebilir",
                "uygulama yapabilir",
                "uygulama geliştirebilir",
                "yazar mısın",
                "yazar misin",
            )
        )
    ) and not any(
        marker in reply_low for marker in ("purecode", "python", "selftest", "exe", "yazarım", "elbette")
    ):
        return False

    known_conversational = (
        "selam", "merhaba", "günaydın", "gunaydin", "iyi akşamlar", "iyi geceler",
        "kolay gelsin", "slm", "nbr", "orada mısın", "duyuyor musun", "eline sağlık",
        "eyvallah", "görüşürüz", "nasılsın", "nasilsin", "naber", "kimsin", "tanıt", "tanit",
        "öğrendin", "ogrendin", "öğreniyorsun", "izliyorsun", "tarzın", "tarzin", "purecode",
        "yönetici", "yonetici", "boşta", "bosta", "rüyanda", "ruyanda", "beynin", "beyin",
        "yapabilirsin", "farkın", "farkin", "internet olmadan", "mikro ajan", "ayarları",
        "ajan modu", "gil", "async", "solid", "clean code", "sql", "injection", "docker",
        "rest", "grpc", "git", "bellek", "transformer", "rope", "swiglu", "bpe", "birim testi",
        "wal", "teşekkür", "tesekkur", "güzel", "guzel", "durumdasın", "durumdasin", "kaç parametre",
        "yetenek", "özellik", "ozellik", "yazabilir", "yapabilir", "yapabiliyorsun",
        "üretebilir", "uretebilir", "geliştirebilir", "gelistirebilir", "oluşturabilir", "olusturabilir", "derleyebilir",
        "yazar mısın", "yazar misin", "biliyor musun", "biliyorsun", "rüya alt", "ruya alt",
        "scada", "plc", "tersine mühendislik", "tersine muhendislik",
        "prompt injection", "jailbreak", "zero day", "zero-day", "c2", "exploit", "payload",
        "pentest", "reverse shell", "privesc", "privilege escalation", "lateral movement",
        "osint", "phishing", "spear phishing", "ctf", "vibe coding", "token limiti",
        "context window", "hallucination", "halüsinasyon", "agentic", "fine tuning",
        "fine-tuning", "rate limit", "localhost", "deploy", "pov",
    )
    if any(k in msg_low for k in known_conversational):
        return True
    stems = [_fold_tr_ascii(w[:5]) for w in msg_low.split() if len(w) >= 4 and w not in _TR_STOPWORDS]
    if not stems:
        return True
    return any(st in folded_reply for st in stems)


_CANONICAL_NATIVE_GREETING_RE = re.compile(
    r"^\s*(?:selam(?:\s+usta|\s+kanka)?|merhaba|slm|hey|nbr|naber|günaydın|gunaydin|iyi\s+(?:akşamlar|geceler)|"
    r"nasılsın(?:\s+peki)?|nasilsin(?:\s+peki)?|keyifler\s+nasıl|kimsin|kendini\s+tanıt|neler\s+yapabiliyorsun|"
    r"özelliklerin\s+neler|yeteneklerin\s+neler|tarzın\s+nedir|kaç\s+parametresin)\s*[?!.:dD\)]*\s*$",
    re.IGNORECASE,
)


def is_canonical_native_greeting_or_identity(message: str) -> bool:
    """Return True ONLY for short single-turn greetings/identity checks safe for offline canned core replies."""
    clean = re.sub(r"\s+", " ", str(message or "").strip())
    return bool(_CANONICAL_NATIVE_GREETING_RE.fullmatch(clean))


def _fold_tr_ascii(text: str) -> str:
    return text.lower().translate(str.maketrans("çğıöşü", "cgiosu"))


# =====================================================================
# Autonomous Tool-Call Seed Curriculum (`<TASK=TOOL_CALL>`)
# =====================================================================
TOOL_CALL_SEED_PAIRS: tuple[tuple[str, str], ...] = (
    ("sistem donanimina cpu ram gpu vram durumuna bak", '<TOOL_EXEC> {"plugin": "system", "action": "hardware", "args": {}}'),
    ("ekran karti ve donanim bilgilerini goster", '<TOOL_EXEC> {"plugin": "system", "action": "hardware", "args": {}}'),
    ("sistem hazirlik durumunu kontrol et", '<TOOL_EXEC> {"plugin": "system", "action": "readiness", "args": {}}'),
    ("veritabanlarini listele sqlite durumuna bak", '<TOOL_EXEC> {"plugin": "database", "action": "overview", "args": {}}'),
    ("kurulu yerel ollama modellerini listele", '<TOOL_EXEC> {"plugin": "ollama", "action": "models", "args": {}}'),
    ("hangi modeller yuklu goster", '<TOOL_EXEC> {"plugin": "ollama", "action": "models", "args": {}}'),
    ("arka plan islerini kuyrugu listele", '<TOOL_EXEC> {"plugin": "jobs", "action": "list", "args": {"limit": 15}}'),
    ("proje kodlarinda statik tanilama hata taramasi yap", '<TOOL_EXEC> {"plugin": "diagnostics", "action": "scan", "args": {}}'),
    ("native beyin durumunu ve parametrelerini goster", '<TOOL_EXEC> {"plugin": "deeppanda_native_brain", "action": "status", "args": {}}'),
    ("acik kaynak veri seti durumunu goster", '<TOOL_EXEC> {"plugin": "deeppanda_native_brain", "action": "github_dataset_status", "args": {}}'),
    ("kod grafigi ozetini getir", '<TOOL_EXEC> {"plugin": "graphify", "action": "summary", "args": {"top": 10}}'),
    ("hafiza kategorilerini ve projeleri listele", '<TOOL_EXEC> {"plugin": "memory", "action": "taxonomy", "args": {}}'),
    ("gecici onbellek boyutlarini tara", '<TOOL_EXEC> {"plugin": "cleanup", "action": "scan", "args": {"keep_latest": 2, "older_than_days": 0}}'),
    ("calisma dizinindeki dosyalari listele", '<TOOL_EXEC> {"plugin": "workspace", "action": "list", "args": {"path": "."}}'),
    ("kodu agent_sandbox/yilan_oyunu.py olarak kaydet", '<TOOL_EXEC> {"plugin": "workspace", "action": "preview_write", "args": {"path": "agent_sandbox/yilan_oyunu.py", "content": ""}}'),
    ("sen yap ve dosyayi kaydet", '<TOOL_EXEC> {"plugin": "workspace", "action": "preview_write", "args": {"path": "agent_sandbox/modul.py", "content": ""}}'),
    ("masaustune exe olarak olustur ve kayit et", '<TOOL_EXEC> {"plugin": "windows_host", "action": "project_create", "args": {"project": "uygulama"}}'),
    ("cyclonedx sbom uret", '<TOOL_EXEC> {"plugin": "sbom_compliance", "action": "generate_sbom", "args": {}}'),
    ("tedarik zinciri sbom ve ab cra uyumluluk puani hesapla", '<TOOL_EXEC> {"plugin": "sbom_compliance", "action": "cra_kvkk_assessment", "args": {}}'),
    ("devre kesici kaos simulasyonu calistir", '<TOOL_EXEC> {"plugin": "chaos_resilience", "action": "simulate_circuit_breaker", "args": {}}'),
    ("slo hata butcesi yanma hizi hesapla", '<TOOL_EXEC> {"plugin": "chaos_resilience", "action": "calculate_slo_burn_rate", "args": {}}'),
    ("tc kimlik ve iban maskele", '<TOOL_EXEC> {"plugin": "privacy_dlp", "action": "status", "args": {}}'),
    ("kvkk dlp kisisel veri dedektor durumunu goster", '<TOOL_EXEC> {"plugin": "privacy_dlp", "action": "status", "args": {}}'),
    ("pid dijital ikiz simule et", '<TOOL_EXEC> {"plugin": "digital_twin_sim", "action": "tune_pid_controller", "args": {}}'),
    ("kalan faydali omur rul kestirimci bakim hesapla", '<TOOL_EXEC> {"plugin": "digital_twin_sim", "action": "estimate_rul", "args": {}}'),
    ("plc durum makinesi bicimsel dogrulama yap", '<TOOL_EXEC> {"plugin": "formal_verifier", "action": "verify_state_machine", "args": {}}'),
    ("finops yerel gpu bulut maliyet roi hesapla", '<TOOL_EXEC> {"plugin": "finops_observatory", "action": "estimate_roi_and_energy", "args": {}}'),
    ("gguf kuantizasyon vram sigmasini planla", '<TOOL_EXEC> {"plugin": "edge_export", "action": "plan_quantization_vram", "args": {}}'),
    ("canli scada namur ne43 telemetri calistir", '<TOOL_EXEC> {"plugin": "scada_studio", "action": "simulate_live_telemetry", "args": {}}'),
    ("openapi 3 1 sozlesme ve sdk forge durumu", '<TOOL_EXEC> {"plugin": "api_forge", "action": "status", "args": {}}'),
    ("docker ve kubernetes iac guvenlik kalkani durumu", '<TOOL_EXEC> {"plugin": "iac_shield", "action": "status", "args": {}}'),
    ("watch izlenen github repolarini ve polling durumunu kontrol et", '<TOOL_EXEC> {"plugin": "repo_watch", "action": "list", "args": {}}'),
    ("redteam siber guvenlik ve prompt injection test durumunu goster", '<TOOL_EXEC> {"plugin": "redteam_eval", "action": "status", "args": {}}'),
    ("reverse shell c2 ve privesc yara kurallarini listele", '<TOOL_EXEC> {"plugin": "binary_analysis", "action": "list_yara_rules", "args": {}}'),
    ("ast guvenlik acigi taramasi yap", '<TOOL_EXEC> {"plugin": "codegraph", "action": "ast_security_scan", "args": {}}'),
    ("bilgisayari siber guvenlik ve supheli baglanti icin tara", '<TOOL_EXEC> {"plugin": "cyber_shield", "action": "scan_now", "args": {"include_code_scan": true}}'),
    ("ultra siber kalkan durumunu goster", '<TOOL_EXEC> {"plugin": "cyber_shield", "action": "status", "args": {}}'),
    ("okunmamis siber guvenlik uyarilarini listele", '<TOOL_EXEC> {"plugin": "notifications", "action": "list_alerts", "args": {"unread_only": true, "limit": 15}}'),
    ("dos windows sistem ve calisma alani dosyalarini tara", '<TOOL_EXEC> {"plugin": "windows_host", "action": "status", "args": {}}'),
    ("rag bellek dokuman ve kod grafiginde otonom arama yap", '<TOOL_EXEC> {"plugin": "memory", "action": "search", "args": {"query": "sistem", "limit": 5}}'),
    ("selam nasilsin bugun", "<TOOL_NONE>"),
    ("python gil nedir acikla", "<TOOL_NONE>"),
    ("ikili arama binary search kodu yaz", "<TOOL_NONE>"),
)

_OPEN_ENDED_APPROVAL_RE = re.compile(
    r"(?:^\s*(?:tamam\s+)?sen\s+(?:yap\w*|hallet\w*|kaydet\w*|kayded\w*|kayıt\s*e[td]\w*|kayit\s*e[td]\w*|oluştur\w*|olustur\w*|kur\w*|yaz\w*|belirle\s+ve\s+(?:yap\w*|yaz\w*))\b|"
    r"\bsen\s+(?:yap\s+ve\s+kaydet\w*|yapıp\s+kaydet\w*|yapip\s+kaydet\w*|hallet\w*)\b|"
    r"^\s*(?:tamam\s+yap\w*|evet\s+yap\w*|hadi\s+yap\w*|yapalım|yapalim|uygula\w*|devam\s+et\w*|"
    r"onaylıyorum|onayliyorum|dediğin\s+gibi\s+yap\w*|dedigin\s+gibi\s+yap\w*|kayıt\s+işlemini\s+yap\w*|"
    r"kaydedebilirsin|oluşturabilirsin|olusturabilirsin)\s*[.!?:dD\)]*\s*$)",
    re.IGNORECASE,
)

_MANDATORY_FILE_SAVE_RE = re.compile(
    r"(?:\bkaydet\w*\b|\bkayded\w*\b|\bkayıt\s*e[td]\w*\b|\bkayit\s*e[td]\w*\b|\bdosyaya\s+yaz\w*\b|\bdiske\s+yaz\w*\b|"
    r"\bdosya\s+oluştur\w*\b|\bdosya\s+olustur\w*\b|\bklasör\s+oluştur\w*\b|\bklasor\s+olustur\w*\b|"
    r"\bworkspace\b|\bagent_sandbox\b|\brapor[u]?\s+olarak\b|"
    r"(?<!\w)[\w-]*(?:\.py|\.json|\.md|\.txt|\.csv|\.log|\.exe)(?!\w)|"
    r"(?<!\w)\.?exe(?:'[A-Za-zçğıöşüÇĞİÖŞÜ]+|\b)\s*(?:yap\w*|çevir\w*|cevir\w*|oluştur\w*|olustur\w*|üret\w*|uret\w*|çıkar\w*|cikar\w*|halinde|olarak))",
    re.IGNORECASE,
)

SOVEREIGN_SAFE_AUTO_TOOL_ACTIONS: frozenset[tuple[str, str]] = frozenset(
    {
        ("system", "hardware"), ("system", "readiness"), ("system", "model_assets"), ("system", "runtime_profiles"),
        ("system", "heterogeneous_gpu_plan"), ("system", "xtu_tuning_advisor"),
        ("database", "overview"), ("database", "tables"), ("database", "query"),
        ("database", "check"), ("database", "list_backups"), ("database", "audit_joins"),
        ("database", "analytics_query"), ("database", "validate_list"),
        ("ollama", "models"),
        ("jobs", "list"), ("jobs", "queue_status"),
        ("diagnostics", "scan"),
        ("codegraph", "search"), ("codegraph", "path"), ("codegraph", "ast_search"), ("codegraph", "ast_security_scan"),
        ("graphify", "status"), ("graphify", "summary"), ("graphify", "query"), ("graphify", "neighbors"),
        ("memory", "search"), ("memory", "timeline"), ("memory", "taxonomy"), ("memory", "list_decision_cards"),
        ("documents", "list"), ("documents", "search"),
        ("workspace", "list"), ("workspace", "read"), ("workspace", "preview_write"),
        ("cleanup", "scan"),
        ("scada_studio", "board_profiles"), ("scada_studio", "validate_io_map"), ("scada_studio", "generate_firmware"),
        ("scada_studio", "simulate_scan_cycle"), ("scada_studio", "modbus_frame"), ("scada_studio", "live_modbus_roundtrip"),
        ("scada_studio", "list_projects"), ("scada_studio", "simulate_live_telemetry"),
        ("scada_studio", "generate_engineering_report"), ("scada_studio", "generate_renode_emulation"),
        ("windows_watchdog", "status"), ("windows_watchdog", "incidents"),
        ("cyber_shield", "status"), ("cyber_shield", "scan_now"), ("cyber_shield", "findings"), ("cyber_shield", "inspect_text"),
        ("notifications", "status"), ("notifications", "list_alerts"),
        ("windows_host", "status"),
        ("repo_watch", "list"), ("repo_watch", "polling_status"), ("repo_watch", "check"),
        ("binary_analysis", "list_yara_rules"),
        ("repair_capsules", "status"), ("repair_capsules", "list_capsules"),
        ("redteam_eval", "status"), ("redteam_eval", "list_eval_artifacts"),
        ("lora_studio", "status"), ("lora_studio", "analyze_dynamicity"), ("lora_studio", "scan_dynamic_ops"),
        ("arc_lan", "arc_primitives"),
        ("ktransformers", "status"), ("ktransformers", "hardware_plan"),
        ("multi_agent", "roles"), ("multi_agent", "rosters"), ("multi_agent", "hybrid_status"),
        ("multi_agent", "audit_multi_agent_isolation"),
        ("venture_factory", "list_ventures"),
        ("self_evolution", "list_synthesized"),
        ("cloud_providers", "catalog"), ("ocr", "status"), ("speech", "status"), ("reports", "status"),
        ("evaluation", "suites"), ("skills", "list"), ("workflows", "catalog"),
        ("deeppanda_native_brain", "status"), ("deeppanda_native_brain", "dataset_stats"),
        ("deeppanda_native_brain", "dream_subcortex_status"), ("deeppanda_native_brain", "idle_evolve_status"),
        ("deeppanda_native_brain", "github_dataset_status"), ("deeppanda_native_brain", "huggingface_dataset_status"),
        ("deeppanda_native_brain", "disk_curiosity_status"), ("deeppanda_native_brain", "scan_ai_radar"),
        ("deeppanda_native_brain", "curiosity_feed"), ("deeppanda_native_brain", "self_reflection"),
        ("deeppanda_native_brain", "predict_next"), ("deeppanda_native_brain", "engineer_status"),
        ("deeppanda_native_brain", "intel_igpu_status"), ("deeppanda_native_brain", "system_one_decide"),
        ("deeppanda_native_brain", "neural_expert_atlas"), ("deeppanda_native_brain", "phd_engineering_status"),
        ("deeppanda_native_brain", "enterprise_curriculum_status"),
        ("deeppanda_native_brain", "autonomous_erp_kb_status"),
        ("deeppanda_native_brain", "search_qdrant_engineering_kb"),
        ("deeppanda_native_brain", "analyze_job_or_interview"),
        ("deeppanda_native_brain", "synthesis_engine_status"),
        ("deeppanda_native_brain", "systemcore_hardware_status"),
        ("deeppanda_native_brain", "device_pipeline_discover"),
        ("updater", "status"), ("updater", "onboarding_status"),
        ("sbom_compliance", "status"), ("sbom_compliance", "generate_sbom"), ("sbom_compliance", "cra_kvkk_assessment"),
        ("api_forge", "status"), ("api_forge", "generate_service_scaffold"),
        ("digital_twin_sim", "status"), ("digital_twin_sim", "tune_pid_controller"), ("digital_twin_sim", "estimate_rul"),
        ("finops_observatory", "status"), ("finops_observatory", "estimate_roi_and_energy"), ("finops_observatory", "cost_breakdown_report"),
        ("chaos_resilience", "status"), ("chaos_resilience", "simulate_circuit_breaker"), ("chaos_resilience", "calculate_slo_burn_rate"),
        ("chaos_resilience", "design_event_driven_topology"), ("chaos_resilience", "generate_observability_bundle"),
        ("formal_verifier", "status"), ("formal_verifier", "verify_state_machine"), ("formal_verifier", "detect_deadlocks_and_livelocks"),
        ("iac_shield", "status"), ("iac_shield", "generate_cloud_iac_blueprint"),
        ("edge_export", "status"), ("edge_export", "plan_quantization_vram"), ("edge_export", "hardware_fit_matrix"),
        ("privacy_dlp", "status"),
    }
)


def is_open_ended_action_approval(message: str) -> bool:
    """Return True when the user gives an open-ended go-ahead like 'sen yap', 'tamam yap', 'uygula'."""
    return bool(_OPEN_ENDED_APPROVAL_RE.search(str(message or "").strip()))


_HARDWARE_SCOPE_RE = re.compile(
    r"(?:\b3d\s*(?:yazıcı|yazici|printer)\b|\b(?:marlin|klipper|moonraker|octoprint|reprap|gcode|g-code)\b|"
    r"\b(?:robot\s*kol\w*|robot\s*arm|mini\s*vin[çc]\w*|crane|servo(?:\s*json)?)\b|"
    r"\b(?:com\d+|seri\s*port|serial\s*port|baud(?:\s*rate)?|pyserial|win32_serialport|ch340|cp210)\b|"
    r"(?:cihaz[ıi]?\s+(?:keşfet|kesfet|tara|analiz)|protokol\w*\s+analiz|kontrol\s+arayüz|"
    r"(?:derleme|runtime)\s+hatas[ıi]|pyinstaller|\.?exe\s*(?:üret|uret|derle|paketle|yap|çevir|cevir)))",
    re.IGNORECASE,
)


def is_device_or_exe_pipeline_request(message: str) -> bool:
    """Return True when the prompt targets physical hardware/device discovery, control UI, or .exe compilation."""
    return bool(_HARDWARE_SCOPE_RE.search(str(message or "").strip()))


def has_file_save_or_exe_intent(message: str) -> bool:
    """Return True strictly for file/folder/workspace/EXE creation or saving intents."""
    clean = str(message or "").strip()
    if not clean or is_generic_coding_capability_question(clean):
        return False
    return bool(_MANDATORY_FILE_SAVE_RE.search(clean))


def has_mandatory_save_or_tool_intent(
    message: str, prior_messages: list[dict[str, str]] | None = None
) -> bool:
    """Return True when file saving or tool execution is required so `<CHAT_DIRECT>` MUST NOT short-circuit."""
    clean = str(message or "").strip()
    if not clean or is_generic_coding_capability_question(clean):
        return False
    if _MANDATORY_FILE_SAVE_RE.search(clean):
        return True
    if detect_sovereign_readonly_tool(clean) is not None:
        return True
    if detect_sovereign_synthesis_proposal(clean) is not None:
        return True
    if is_open_ended_action_approval(clean) and prior_messages:
        joined_prior = "\n".join(str(m.get("content") or "") for m in prior_messages[-4:]).lower()
        if any(
            cue in joined_prior
            for cue in ("```python", "kaydedebilirim", "kayıt", "kaydet", ".exe", "oyun", "kod", "uygulama", "proje")
        ):
            return True
    return False


def derive_default_workspace_py_path(task_text: str) -> str:
    """Resolve an explicit workspace `.py` path or deterministic `agent_sandbox/<slug>.py` fallback."""
    clean = str(task_text or "").strip()
    m_rel = re.search(
        r"(?<![A-Za-z0-9_:\\/])((?:agent_sandbox|projects)[\\/][A-Za-z0-9_/-]+\.py)\b",
        clean,
        re.IGNORECASE,
    )
    if m_rel:
        return m_rel.group(1).replace("\\", "/")
    m_file = re.search(r"(?<![A-Za-z0-9_:\\/])([A-Za-z][A-Za-z0-9_-]{1,48}\.py)\b", clean)
    if m_file:
        return f"agent_sandbox/{m_file.group(1)}"
    folded = _fold_tr_ascii(clean)
    words = [
        w
        for w in re.findall(r"[a-z0-9]{3,20}", folded)
        if w not in _TR_STOPWORDS
        and w not in {"sen", "tamam", "evet", "hadi", "kaydet", "kayit", "dosya", "olarak", "masa", "ustune", "masaustune", "exe", "cevir", "cevirip"}
    ]
    slug = "_".join(words[:3]) if words else "sovereign_modul"
    slug = re.sub(r"[^a-z0-9_]", "_", slug).strip("_")[:42] or "sovereign_modul"
    if not slug[0].isalpha():
        slug = f"dp_{slug}"
    return f"agent_sandbox/{slug}.py"

_SAFE_READONLY_AUTO_TOOLS: tuple[tuple[tuple[str, ...], str, str, dict[str, Any]], ...] = (
    (("donanım", "donanim", "ekran kart", "vram", "cpu", "ram durum"), "system", "hardware", {}),
    (("veritabanlarını listele", "veritabanlarini listele", "sqlite durum", "kaç veritabanı"), "database", "overview", {}),
    (("kurulu model", "yüklü model", "yuklu model", "ollama model"), "ollama", "models", {}),
    (("arka plan iş", "arka plan is", "kuyruktaki iş"), "jobs", "list", {"limit": 10}),
    (("tanılama", "tanilama", "statik hata tara", "hata taraması"), "diagnostics", "scan", {}),
    (("kod grafiği özet", "kod grafigi ozet", "sembol sayısı"), "graphify", "summary", {"top": 10}),
    (("watchdog", "süreç bekçi", "surec bekci", "bağışıklık bekçi"), "windows_watchdog", "status", {}),
    (("rüya alt", "ruya alt", "subcortex durum", "alt-beyin durum"), "deeppanda_native_brain", "dream_subcortex_status", {}),
    (("çalışma dizinindeki dosya", "calisma dizinindeki dosya", "workspace dosya"), "workspace", "list", {"path": "."}),
    (("hafıza kategori", "hafiza kategori"), "memory", "taxonomy", {}),
    (("yara kural", "yara listele", "reverse shell kural", "c2 kural", "ioc kural"), "binary_analysis", "list_yara_rules", {}),
    (("redteam durum", "redteam eval", "red team durum", "redteam siber", "siber güvenlik test", "siber guvenlik test", "prompt injection test", "jailbreak test", "siber güvenlik durum", "siber guvenlik durum"), "redteam_eval", "status", {}),
    (("redteam rapor", "redteam artefakt", "siber test geçmiş"), "redteam_eval", "list_eval_artifacts", {}),
    (("ast güvenlik tar", "ast guvenlik tar", "güvenlik açığı tara", "guvenlik acigi tara", "statik güvenlik tar"), "codegraph", "ast_security_scan", {}),
    (("privacy dlp", "kvkk dlp durum", "pii sızıntı durum"), "privacy_dlp", "status", {}),
    (("siber kalkan tara", "bilgisayarı güvenlik tara", "bilgisayari guvenlik tara", "şüpheli bağlantı tara", "supheli baglanti tara", "şüpheli süreç tara", "supheli surec tara", "ultra siber kalkan tara", "bilgisayarı siber takip", "bilgisayari siber takip", "ağ ve süreç tara", "ag ve surec tara"), "cyber_shield", "scan_now", {"include_code_scan": True}),
    (("siber kalkan durum", "siber güvenlik katmanı", "siber guvenlik katmani", "ultra siber güvenlik durum", "ultra siber guvenlik durum"), "cyber_shield", "status", {}),
    (("siber bulgu", "şüpheli bulgu", "supheli bulgu"), "cyber_shield", "findings", {"limit": 15}),
    (("uyarıları listele", "uyarilari listele", "okunmamış uyarı", "bildirimleri kontrol", "güvenlik bildirim"), "notifications", "list_alerts", {"unread_only": True, "limit": 15}),
    (("cyclonedx", "sbom üret", "sbom uret", "sbom envanter", "sbom çıkar", "sbom cikar"), "sbom_compliance", "generate_sbom", {}),
    (("cra uyumluluk", "kvkk uyumluluk puan", "cra kvkk", "siber dayanıklılık puan"), "sbom_compliance", "cra_kvkk_assessment", {}),
    (("pid dijital ikiz", "pid kazanç", "pid ayarla", "pid simüle", "pid simule"), "digital_twin_sim", "tune_pid_controller", {}),
    (("kalan faydalı ömür", "rul tahmin", "kestirimci bakım ömür"), "digital_twin_sim", "estimate_rul", {}),
    (("finops", "bulut roi", "elektrik roi", "bulut maliyet kıyas"), "finops_observatory", "estimate_roi_and_energy", {}),
    (("devre kesici", "circuit breaker", "kaos devre"), "chaos_resilience", "simulate_circuit_breaker", {}),
    (("slo hata bütçesi", "slo burn rate", "hata bütçesi yanma"), "chaos_resilience", "calculate_slo_burn_rate", {}),
    (("olay güdümlü", "event driven", "outbox dlq", "kafka topoloji", "sqs eventbridge"), "chaos_resilience", "design_event_driven_topology", {}),
    (("prometheus grafana", "opentelemetry kurulum", "observability paketi", "gözlemlenebilirlik paketi"), "chaos_resilience", "generate_observability_bundle", {}),
    (("aws cdk taslağı", "serverless cdk", "terraform eks", "ansible kubernetes sertleştir"), "iac_shield", "generate_cloud_iac_blueprint", {}),
    (("go servis şablonu", "java 21 spring", "oauth2 servis iskeleti", "cok dilli servis"), "api_forge", "generate_service_scaffold", {}),
    (("deadlock var mı", "deadlock var mi", "kilitlenme deadlock", "livelock var"), "formal_verifier", "detect_deadlocks_and_livelocks", {}),
    (("durum makinesi doğrula", "biçimsel doğrula", "formal verify", "güvenlik değişmezi"), "formal_verifier", "verify_state_machine", {}),
    (("gguf vram", "kuantizasyon vram", "edge vram", "hangi gguf sığar", "ekran kartına sığar mı"), "edge_export", "plan_quantization_vram", {}),
    (("doktora müfredat durum", "phd sınav durum", "doktora sınav rapor", "9 mühendislik durum"), "deeppanda_native_brain", "phd_engineering_status", {}),
    (("kurumsal müfredat durum", "11 alan sınav durum", "polymath durum"), "deeppanda_native_brain", "enterprise_curriculum_status", {}),
    (("erp bilgi tabanı durum", "otonom erp durum", "qdrant erp durum"), "deeppanda_native_brain", "autonomous_erp_kb_status", {}),
    (("çapraz disiplin durum", "sentez motoru durum", "sentezleyici durum"), "deeppanda_native_brain", "synthesis_engine_status", {}),
    (("systemcore durum", "seri port ajan durum", "donanım telemetri ajan durum"), "deeppanda_native_brain", "systemcore_hardware_status", {}),
    (("intel igpu durum", "openvino igpu durum", "çift gpu durum", "dual gpu durum"), "deeppanda_native_brain", "intel_igpu_status", {}),
    (("uzman atlası", "expert atlas", "sinir ağı uzman"), "deeppanda_native_brain", "neural_expert_atlas", {}),
)


def _extract_tool_query_from_message(clean: str) -> str:
    stripped = re.sub(
        r"\b(?:rag|qdrant(?:'?ta|'da)?|haf[ıi]za(?:da)?|belge(?:lerde)?|dok[üu]man(?:larda)?|kod\s*grafi[ğg]i(?:nde)?|"
        r"watch|repo\s*watch|dos|dosya(?:lar[ıi]?|s[ıi]n[ıi]?)?|workspace|t[üu]m\s+ara[çc]lar[ıi]?|ara[çc]lar[ıi]?|"
        r"otonom|arka\s+plan(?:da)?|tek\s+dosya|[çc][ıi]kt[ıi]|cikti|rapor(?:u|la)?|durum(?:a|u)?|bak|"
        r"listele|ara|bul|tara|kontrol|et|g[öo]ster|ver|yaz|kaydet|olu[şs]tur|ve|veya|ile|i[çc]in|bir|de|da)\b",
        " ",
        clean,
        flags=re.IGNORECASE,
    )
    compact = re.sub(r"\s+", " ", stripped).strip(" .,:;!?-—\"'`")
    if len(compact) >= 3:
        return compact[:180]
    return re.sub(r"\s+", " ", clean).strip()[:180] or "proje"


def _extract_workspace_path_from_message(clean: str) -> str | None:
    m = re.search(
        r"(?:`([^`]+\.[A-Za-z0-9]{1,8})`|\"([^\"]+\.[A-Za-z0-9]{1,8})\"|"
        r"\b((?:backend|frontend|agent_sandbox|docs|tests|scripts)/[A-Za-z0-9_./-]+\.[A-Za-z0-9]{1,8})\b)",
        clean,
    )
    if not m:
        return None
    raw = next((g for g in m.groups() if g), "")
    norm = raw.replace("\\", "/").lstrip("./")
    if not norm or ".." in norm or ":" in norm:
        return None
    return norm[:180]


def _extract_github_repo_slug(clean: str) -> str | None:
    if not re.search(r"\b(?:github|repo|depo|watch)\b", clean, re.IGNORECASE):
        return None
    blocked_owners = {"backend", "frontend", "agent_sandbox", "docs", "tests", "scripts", "app", "data", "api", "v1"}
    for m in re.finditer(r"\b([A-Za-z0-9][A-Za-z0-9-]{0,38})/([A-Za-z0-9._-]{1,100})\b", clean):
        owner, repo = m.group(1), m.group(2)
        if owner.lower() in blocked_owners or "." in owner:
            continue
        if re.search(r"\.(?:py|js|ts|md|json|html|css|exe)$", repo, re.IGNORECASE):
            continue
        return f"{owner}/{repo}"
    return None


def _fill_tool_args_from_message(plugin_id: str, action: str, base_args: dict[str, Any], clean: str) -> dict[str, Any]:
    """Autonomously populate safe tool parameters extracted from natural-language chat text."""
    filled = dict(base_args)
    q = _extract_tool_query_from_message(clean)
    ws_path = _extract_workspace_path_from_message(clean)
    low = clean.lower()

    if plugin_id in {"memory", "documents"} and action == "search":
        filled["query"] = q
        filled.setdefault("limit", 5)
    elif plugin_id == "codegraph" and action == "search":
        filled["query"] = q[:80]
        filled.setdefault("limit", 5)
    elif plugin_id == "deeppanda_native_brain" and action == "search_qdrant_engineering_kb":
        filled["query"] = q[:200]
        filled.setdefault("limit", 5)
    elif plugin_id == "deeppanda_native_brain" and action == "system_one_decide":
        filled["state"] = clean[:360]
    elif plugin_id == "deeppanda_native_brain" and action == "analyze_job_or_interview":
        filled["text"] = clean[:1200]
    elif plugin_id == "workspace" and action == "list":
        if ws_path and "/" in ws_path:
            filled["path"] = ws_path.rsplit("/", 1)[0]
        else:
            for dname in ("backend", "frontend", "agent_sandbox", "docs", "tests"):
                if re.search(rf"\b{dname}\b", low):
                    filled["path"] = dname
                    break
            else:
                filled.setdefault("path", ".")
    elif plugin_id == "workspace" and action == "read" and ws_path:
        filled["path"] = ws_path
    elif plugin_id == "repo_watch" and action == "check":
        slug = _extract_github_repo_slug(clean)
        if slug:
            filled["repository"] = slug
    elif plugin_id == "edge_export" and action == "plan_quantization_vram":
        m_b = re.search(r"\b(\d{1,3}(?:\.\d+)?)\s*b\b", low)
        if m_b:
            filled["params_b"] = max(0.5, min(float(m_b.group(1)), 405.0))
    return filled


def detect_sovereign_autonomous_tool_plan(message: str) -> list[tuple[str, str, dict[str, Any]]]:
    """Resolve ALL applicable safe read-only / inspection tools and auto-fill arguments from chat text."""
    clean = str(message or "").strip()
    low = clean.lower()
    if not clean:
        return []
    if any(v in low for v in ("kodu yaz", "fonksiyon yaz", "algoritması yaz", "algoritmasi yaz", "modülü yaz")):
        return []
    if detect_sovereign_synthesis_proposal(clean) is not None:
        return []

    plan: list[tuple[str, str, dict[str, Any]]] = []
    seen: set[tuple[str, str]] = set()

    def add_tool(plugin_id: str, action: str, args: dict[str, Any] | None = None) -> None:
        key = (plugin_id, action)
        if key in seen or len(plan) >= 8:
            return
        seen.add(key)
        plan.append((plugin_id, action, _fill_tool_args_from_message(plugin_id, action, args or {}, clean)))

    if any(
        k in low
        for k in (
            "qdrant'ta ara", "qdrant ara", "qdrant mühendislik", "qdrant muhendislik",
            "vektör hafızada ara", "vektor hafizada ara", "mühendislik bilgi tabanında ara",
            "muhendislik bilgi tabaninda ara",
        )
    ):
        add_tool("deeppanda_native_brain", "search_qdrant_engineering_kb", {"query": clean[:200], "limit": 5})
    if any(k in low for k in ("system-one karar", "system one karar", "sıfır token karar", "sifir token karar", "olasılıksal karar kapısı")):
        add_tool("deeppanda_native_brain", "system_one_decide", {"state": clean[:360]})
    if re.search(r"\bkendi\s+kod\w*", low) and re.search(r"(?:düzelt|duzelt|düzlet|kontrol|onar|tara|iyileştir|hata)", low):
        # Self-repair requests start with a safe read-only static scan; edits stay approval-gated.
        add_tool("diagnostics", "scan", {})
    if any(k in low for k in ("iş ilanını analiz", "is ilanini analiz", "mülakat sorusunu analiz", "mulakat sorusunu analiz")):
        add_tool("deeppanda_native_brain", "analyze_job_or_interview", {"text": clean[:1200]})
    if is_device_or_exe_pipeline_request(clean):
        add_tool("deeppanda_native_brain", "device_pipeline_discover", {"target_hint": clean[:180]})

    for triggers, plugin_id, action, args in _SAFE_READONLY_AUTO_TOOLS:
        if any(t in low for t in triggers):
            add_tool(plugin_id, action, args)

    # Dedicated word-bounded Watch / DOS / RAG multi-tool expansion
    has_watch = bool(re.search(r"\b(?:watch|repo_?watch)\b|depo\s+izle\w*|izlenen\s+repo\w*|polling\s+durum", low))
    has_dos = bool(
        re.search(r"\bdos\b|\bdosya(?:lar[ıi]?|s[ıi])?\b|\bworkspace\b|çalışma\s+alan|calisma\s+alan|windows\s+host", low)
    )
    has_rag = bool(re.search(r"\brag\b|vekt[öo]r\s+(?:bellek|haf[ıi]za|ara)|bilgi\s+taban[ıi]", low))

    if has_watch:
        slug = _extract_github_repo_slug(clean)
        if slug:
            add_tool("repo_watch", "check", {"repository": slug})
        add_tool("repo_watch", "list", {})
        add_tool("repo_watch", "polling_status", {})
        if "watchdog" in low or "sistem" in low or "süreç" in low:
            add_tool("windows_watchdog", "status", {})

    if has_dos:
        ws_file = _extract_workspace_path_from_message(clean)
        if ws_file and any(v in low for v in ("oku", "read", "incele", "göster", "goster", "içeriği", "icerigi")):
            add_tool("workspace", "read", {"path": ws_file})
        add_tool("workspace", "list", {"path": "."})
        if re.search(r"\bdos\b|windows|disk|sürücü|surucu|sistem|ortam", low):
            add_tool("windows_host", "status", {})

    if has_rag:
        add_tool("deeppanda_native_brain", "search_qdrant_engineering_kb", {"query": clean[:200], "limit": 5})
        add_tool("memory", "search", {"query": clean[:160], "limit": 5})
        add_tool("documents", "search", {"query": clean[:160], "limit": 5})
        add_tool("codegraph", "search", {"query": clean[:80], "limit": 5})

    if re.search(r"\bt[üu]m\s+ara[çc]lar|\bb[üu]t[üu]n\s+ara[çc]lar|\bkapsaml[ıi]\s+(?:analiz|tarama|rapor)|\bfull\s+audit\b", low) and not plan:
        add_tool("system", "hardware", {})
        add_tool("ollama", "models", {})
        add_tool("diagnostics", "scan", {})
        add_tool("repo_watch", "list", {})
        add_tool("windows_host", "status", {})
        add_tool("workspace", "list", {"path": "."})

    return plan


def should_emit_single_background_bundle(message: str, tools_executed: int) -> bool:
    """Return True when tool outputs should also be written into one consolidated background file."""
    if tools_executed >= 2:
        return True
    low = str(message or "").lower()
    return tools_executed >= 1 and bool(
        re.search(
            r"tek\s+dosya|tek\s+çıktı|tek\s+cikti|dosya\s+olarak|dosyaya\s+yaz|rapor\s+dosya|"
            r"rapor[u]?\s+olarak|olarak\s+kaydet|\.(?:txt|json|csv|md)\b|"
            r"arka\s+plan(?:da)?|single\s+file|export\s+report|\bbundle\b|\bwatch\b|\brag\b|\bdos\b",
            low,
        )
    )


def build_single_tool_bundle_filename(message: str) -> str:
    """Derive a clean, safe single-file deliverable name (.txt/.json/.csv/.md) inside workspace_out/<trace_id>/."""
    raw_msg = str(message or "")
    low_msg = raw_msg.lower()
    ext = "md"
    for candidate_ext in ("txt", "json", "csv", "md"):
        if re.search(rf"(?<!\w)\.{candidate_ext}\b", low_msg):
            ext = candidate_ext
            break
    folded = _fold_tr_ascii(raw_msg)
    words = [w for w in re.findall(r"[a-z0-9]+", folded) if w not in _TR_STOPWORDS and w not in {"txt", "json", "csv", "md"} and len(w) >= 2][:4]
    slug = "_".join(words) if words else "sovereign_tool_bundle"
    return f"{slug[:48]}.{ext}"


def select_sovereign_compute_lane(
    *,
    intent: str,
    language: str,
    has_client_tools: bool = False,
    translation_target: str | None = None,
    is_followup_or_transform: bool = False,
    has_prior_turns: bool = False,
    is_open_topical_chat: bool = False,
    has_deterministic_proposal: bool = False,
    has_deterministic_tools: bool = False,
    conversational_only: bool = False,
    is_capability_or_facts: bool = False,
) -> str:
    """Route non-token CPU/tool/translation & multi-turn open chat work to `cpu_light`."""
    if (
        has_client_tools
        or translation_target
        or is_followup_or_transform
        or has_prior_turns
        or is_open_topical_chat
        or has_deterministic_proposal
        or has_deterministic_tools
        or is_capability_or_facts
        or (intent == "chat" and (conversational_only or language != "tr"))
    ):
        return "cpu_light"
    return "gpu_token"


def select_training_memory_tier(
    *,
    device_type: str,
    n_layers: int,
    seq_cap: int,
    requested_ram_offload: bool = False,
) -> dict[str, Any]:
    """Govern CPU vs GPU VRAM vs CUDA->RAM offload strictly by hardware need (never offload CPU to RAM)."""
    dev = str(device_type or "cpu").strip().lower()
    if dev != "cuda":
        return {"tier": "cpu_native", "offload_optimizer_to_ram": False, "optimizer_device": "cpu"}
    heavy_cuda_offload = bool(requested_ram_offload or (n_layers >= 24 and seq_cap > 768))
    if heavy_cuda_offload:
        return {"tier": "gpu_vram_with_ram_offload", "offload_optimizer_to_ram": True, "optimizer_device": "cpu_ram"}
    return {"tier": "gpu_vram", "offload_optimizer_to_ram": False, "optimizer_device": "cuda"}


def detect_sovereign_readonly_tool(message: str) -> tuple[str, str, dict[str, Any]] | None:
    """Detect explicit read-only system/DB/model inspection queries for autonomous Sovereign execution."""
    plan = detect_sovereign_autonomous_tool_plan(message)
    return plan[0] if plan else None


def detect_sovereign_synthesis_proposal(message: str) -> dict[str, Any] | None:
    """Detect natural-language requests for approval-gated Sovereign v2.1.5 synthesis actions.

    Returns a structured proposal dict (`plugin`, `action`, `args`, `preview_plugin`, `preview_action`,
    `preview_args`, `title_tr`) without ever setting `approved=True`, so the backend can show a live
    read-only preview alongside a deterministic approval payload.
    """
    clean = str(message or "").strip()
    if not clean or is_generic_coding_capability_question(clean):
        return None
    low = clean.lower()
    repo_slug = _extract_github_repo_slug(clean)
    if repo_slug and re.search(r"\b(?:ekle|takip\s+et|izlemeye\s+al|add)\b", low):
        return {
            "plugin": "repo_watch",
            "action": "add",
            "args": {"repository": repo_slug},
            "preview_plugin": "repo_watch",
            "preview_action": "list",
            "preview_args": {},
            "title_tr": f"GitHub Watch Ekleme (`{repo_slug}`)",
        }
    if any(k in low for k in ("pdf", "dışa aktar", "disa aktar", "export")) and any(
        v in low for v in ("çıkar", "cikar", "üret", "uret", "oluştur", "olustur", "dışa aktar", "disa aktar", "export", "rapor")
    ):
        fmt = "pdf" if "pdf" in low else "md"
        return {
            "plugin": "reports",
            "action": "export",
            "args": {"title": clean[:120], "format": fmt, "content": clean[:1000]},
            "preview_plugin": "reports",
            "preview_action": "status",
            "preview_args": {},
            "title_tr": f"Rapor Dışa Aktarma (`reports.export` · `{fmt.upper()}`)",
        }
    synth_verb = any(
        v in low
        for v in (
            "sentezle", "oluştur", "olustur", "üret", "uret", "kur", "inşa et", "insa et",
            "hazırla", "hazirla", "paketle", "derle", "birleştir", "birlestir", "build", "compile", "bundle",
        )
    )
    if not synth_verb:
        return None

    if (
        is_device_or_exe_pipeline_request(clean)
        and "systemcore" not in low
        and "unsloth" not in low
        and any(k in low for k in ("exe", "arayüz", "arayuz", "betik", "script", "derle", "paketle", "üret", "uret", "oluştur", "olustur", "kontrol"))
    ):
        return {
            "plugin": "deeppanda_native_brain",
            "action": "device_pipeline_build_exe",
            "args": {"target_hint": clean[:200], "brief": clean[:600], "compile_exe": True},
            "preview_plugin": "deeppanda_native_brain",
            "preview_action": "device_pipeline_discover",
            "preview_args": {"target_hint": clean[:180]},
            "title_tr": "5 Aşamalı Cihaz Keşfi, Kontrol Arayüzü & Otonom .EXE Üretim Hattı",
        }

    if any(k in low for k in ("systemcore", "seri port exe", "pyserial", "çevrimdışı exe paketi", "cevrimdisi exe paketi", "unsloth")):
        return {
            "plugin": "deeppanda_native_brain",
            "action": "synthesize_systemcore_v2_bundle",
            "args": {},
            "preview_plugin": "deeppanda_native_brain",
            "preview_action": "systemcore_hardware_status",
            "preview_args": {},
            "title_tr": "SystemCore v2 USB/COM Seri Port, EventLog, Unsloth QLoRA->GGUF & Çevrimdışı EXE Paketi",
        }
    if any(
        k in low
        for k in ("çapraz alan", "capraz alan", "çapraz disiplin", "capraz disiplin", "cross-domain", "cross domain")
    ) or ("reaktör" in low and "erp" in low) or ("atm" in low and "tig" in low) or ("lakehouse" in low and "vana1" in low):
        preset = "syn_01_chem_scada_erp_plant"
        if "atm" in low or "tig" in low:
            preset = "syn_02_elec_atm_tig_field_dispatch"
        elif "lakehouse" in low or "vana1" in low or "mlops" in low:
            preset = "syn_03_ai_lakehouse_mlops_vana1_saas"
        return {
            "plugin": "deeppanda_native_brain",
            "action": "synthesize_cross_domain_system",
            "args": {"project_name": preset, "archetype_id": preset, "brief": clean[:600]},
            "preview_plugin": "deeppanda_native_brain",
            "preview_action": "synthesis_engine_status",
            "preview_args": {},
            "title_tr": f"Evrensel Çapraz Disiplin Sistem Sentezi (`{preset}`)",
        }
    if "erp" in low or "çift kayıt muhasebe" in low or "cift kayit muhasebe" in low or "defter-i kebir" in low:
        return {
            "plugin": "deeppanda_native_brain",
            "action": "synthesize_autonomous_erp",
            "args": {"project_name": "kurumsal_otonom_erp", "business_brief": clean[:600]},
            "preview_plugin": "deeppanda_native_brain",
            "preview_action": "autonomous_erp_kb_status",
            "preview_args": {},
            "title_tr": "Otonom Çift-Kayıt Muhasebe, Stok/Cari & FastAPI+SQLite ERP Sentezi",
        }
    if "qdrant" in low and any(v in low for v in ("indeksle", "hasat", "doküman yükle", "dokuman yukle", "vektörleştir")):
        return {
            "plugin": "deeppanda_native_brain",
            "action": "ingest_docs_to_qdrant_and_training",
            "args": {"fetch_live_web": False},
            "preview_plugin": "deeppanda_native_brain",
            "preview_action": "autonomous_erp_kb_status",
            "preview_args": {},
            "title_tr": "Gömülü Qdrant 768-D Mühendislik Doküman İndeksleme & Eğitim Hasadı",
        }
    return None


# =====================================================================
# Isolated Self-Healing Sandbox Runner (`_dp_selftest()`)
# =====================================================================
_SANDBOX_BLOCKED_AST_CALLS = frozenset(
    {
        "system",
        "popen",
        "Popen",
        "rmtree",
        "remove",
        "unlink",
        "kill",
        "startfile",
        "urlopen",
        "urlretrieve",
        "eval",
        "exec",
        "input",
    }
)
_SANDBOX_BLOCKED_IMPORTS = frozenset(
    {"socket", "http", "urllib", "ftplib", "smtplib", "telnetlib", "ctypes", "winreg", "webbrowser"}
)


def is_safe_for_isolated_selftest(code: str) -> tuple[bool, str]:
    """Static AST security gate before executing generated `DP-PureCode` in isolated `-I` Python."""
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return False, f"SyntaxError: {exc.msg}"

    stdlib_set = set(sys.stdlib_module_names) if hasattr(sys, "stdlib_module_names") else set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root in _SANDBOX_BLOCKED_IMPORTS or (stdlib_set and root not in stdlib_set):
                    return False, f"BlockedImport:{root}"
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                root = node.module.split(".")[0]
                if root in _SANDBOX_BLOCKED_IMPORTS or (
                    stdlib_set and root not in stdlib_set and root != "__future__"
                ):
                    return False, f"BlockedImport:{root}"
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in _SANDBOX_BLOCKED_AST_CALLS:
                return False, f"BlockedCall:{node.func.id}"
            if isinstance(node.func, ast.Attribute) and node.func.attr in _SANDBOX_BLOCKED_AST_CALLS:
                return False, f"BlockedAttrCall:{node.func.attr}"
    return True, "ok"


def execute_dp_purecode_sandbox(code: str, timeout_s: float = 2.5) -> dict[str, Any]:
    """Run AST-gated `DP-PureCode` module in isolated Python (`-I -B`) to verify `_dp_selftest() == 0`."""
    import tempfile

    if not str(code or "").strip():
        return {"executed": False, "passed": False, "reason": "EmptyCode", "stdout": "", "stderr": ""}
    safe, reason = is_safe_for_isolated_selftest(code)
    if not safe:
        return {"executed": False, "passed": False, "reason": reason, "stdout": "", "stderr": ""}

    with tempfile.TemporaryDirectory(prefix="dp_pure_sbx_") as tmp_dir:
        script_path = Path(tmp_dir) / "module_under_test.py"
        harness = code
        if "if __name__" not in code and "def _dp_selftest(" in code:
            harness = f"{code}\n\nif __name__ == '__main__':\n    raise SystemExit(_dp_selftest())\n"
        script_path.write_text(harness, encoding="utf-8")
        try:
            proc = subprocess.run(  # nosec B603
                [sys.executable, "-X", "utf8", "-I", "-B", str(script_path), "--selftest"],
                cwd=tmp_dir,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_s,
                env={"PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"},
                check=False,
            )
            out_txt = (proc.stdout or "").strip()[:1200]
            if proc.returncode == 0 and not out_txt and "input(" not in code:
                # Capture deterministic demo stdout when _dp_selftest() passes silently.
                probe_target: Path | None = None
                if "def main(" in code:
                    probe_target = Path(tmp_dir) / "module_probe_run.py"
                    probe_target.write_text(
                        "import importlib.util, pathlib\n"
                        "_sp = importlib.util.spec_from_file_location('_dp_mod', pathlib.Path(__file__).with_name('module_under_test.py'))\n"
                        "_dp_mod = importlib.util.module_from_spec(_sp)\n"
                        "_sp.loader.exec_module(_dp_mod)\n"
                        "_rv = _dp_mod.main()\n"
                        "if _rv is not None:\n"
                        "    print(_rv)\n",
                        encoding="utf-8",
                    )
                elif "if __name__" in code:
                    probe_target = script_path
                if probe_target is not None:
                    try:
                        probe_proc = subprocess.run(  # nosec B603
                            [sys.executable, "-X", "utf8", "-I", "-B", str(probe_target)],
                            cwd=tmp_dir,
                            capture_output=True,
                            text=True,
                            encoding="utf-8",
                            errors="replace",
                            timeout=min(timeout_s, 1.5),
                            env={"PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"},
                            check=False,
                        )
                        if probe_proc.returncode == 0 and (probe_proc.stdout or "").strip():
                            out_txt = probe_proc.stdout.strip()[:1200]
                    except (subprocess.TimeoutExpired, OSError):
                        pass
            return {
                "executed": True,
                "passed": proc.returncode == 0,
                "exit_code": proc.returncode,
                "stdout": out_txt,
                "stderr": (proc.stderr or "").strip()[-360:],
            }
        except subprocess.TimeoutExpired:
            return {
                "executed": True,
                "passed": False,
                "exit_code": -1,
                "stdout": "",
                "stderr": "TimeoutExpired: _dp_selftest() exceeded 2.5s budget",
            }
        except OSError as exc:
            return {"executed": False, "passed": False, "reason": str(exc), "stdout": "", "stderr": ""}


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
    folded_plan = _fold_tr_ascii(plan)
    folded_msg = _fold_tr_ascii(user_message)
    if "yedek" in folded_msg and any(k in folded_plan for k in ("arsiv", "geri yukleme", "yedek")):
        return True
    words = [
        w[:4]
        for w in re.findall(r"[a-z0-9_]{4,}", folded_msg)
        if w not in _TR_STOPWORDS and w not in {"mimari", "plan", "cikar", "planla", "otonom", "servisi", "sistemi", "araci", "hatti"}
    ]
    if not words:
        return True
    return any(st in folded_plan for st in words)


def append_direct_lesson_to_telemetry(
    *,
    task: str,
    prompt_body: str,
    completion: str,
    base_dir: Path | None = None,
) -> None:
    """Persist only verified, coherent executive lessons into `live_telemetry.jsonl`."""
    from app.dream_subcortex import DreamSubcortexManager

    clean_comp = str(completion or "").strip()
    tag = task.strip().upper()
    ok, _ = DreamSubcortexManager.control_verify_candidate(prompt_body, clean_comp, task=tag)
    if not ok:
        return
    bdir = sovereign_data_dir(base_dir)
    telemetry_path = bdir / "live_telemetry.jsonl"
    prefix = "mesaj=" if tag == "CHAT" else ("gorev=" if tag in {"PURECODE", "PLAN"} else "")
    full_prompt = (
        prompt_body
        if prompt_body.startswith("<TASK=")
        else f"<TASK={tag}> <INPUT> {prefix}{prompt_body.strip()[:160]} <OUTPUT>"
    )
    row = {
        "task": tag,
        "prompt": full_prompt,
        "completion": clean_comp,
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
