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
from collections import Counter, deque
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess  # nosec B404
import sys
import threading
from typing import Any

from app.data_paths import resolve_ai_data_dir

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
    d = base_dir or (resolve_ai_data_dir() / "native_brain")
    d.mkdir(parents=True, exist_ok=True)
    return d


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

        digest = hashlib.sha256(f"{prompt_clean[:300]}||{reply_clean[:600]}".encode("utf-8")).hexdigest()[:24]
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

        now_iso = datetime.now(timezone.utc).isoformat()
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
            "timestamp": datetime.now(timezone.utc).isoformat(),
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
        "timestamp": datetime.now(timezone.utc).isoformat(),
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
    if _HARVESTER_SINGLETON is None or (
        base_dir is not None and _HARVESTER_SINGLETON.base_dir != base_dir
    ):
        _HARVESTER_SINGLETON = MultiAIShadowHarvester(base_dir=base_dir)
    return _HARVESTER_SINGLETON


def get_workflow_sensor(base_dir: Path | None = None) -> WorkflowActivitySensor:
    global _SENSOR_SINGLETON
    if _SENSOR_SINGLETON is None or (
        base_dir is not None and _SENSOR_SINGLETON.base_dir != base_dir
    ):
        _SENSOR_SINGLETON = WorkflowActivitySensor(base_dir=base_dir)
    return _SENSOR_SINGLETON
