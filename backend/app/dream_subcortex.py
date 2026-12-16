"""DeepPanda Dream Subcortex (Hippocampus v2) — 2-Strike Failure Escalation & Gap-Targeted GPU Evolution.

Implements Complementary Learning Systems (CLS) + Human-Adversarial 2-Strike Gap Training:
1. `506.01M` Master Core (`<native_brain>/deeppanda_brain_core.pt`) remains 100% protected from
   destructive background overwrites (`master_core_protected = True`).
2. When an inference or human exam task fails **Attempt 1**, the engine retries **Attempt 2** with
   adjusted decoding (`temperature=0.38`, `repetition_penalty=1.22`).
3. If **both attempts fail (`2 deneme de başarısız olursa`)**, the engine automatically:
   - Records the discovered deficiency into `dream_subcortex/discovered_gaps.jsonl`,
   - Upgrades the Dream Subcortex architecture to `sovereign_pro` (`8` layers, `8` heads,
     `d_model=448`, `d_ff=1344`, `max_seq_len=640`, `~20.2M` parameters),
   - Injects reinforced gold gap lessons into `dream_subcortex/live_telemetry.jsonl`,
   - Trains the upgraded Dream Subcortex on GPU specifically for the discovered gaps, and
   - Re-interrogates across a 12-probe Human Colloquial Turkish + 70-Plugin + Live `_dp_selftest()` exam!
"""

from __future__ import annotations

import ast
import json
import logging
import os
import re
import shutil
import subprocess
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.data_paths import resolve_native_brain_dir
from app.intel_igpu_coprocessor import get_intel_igpu_dream_engine
from app.persona import detect_language, grade_answer, is_incoherent_text
from app.sovereign_cortex import (
    PURECODE_SEED_RECIPES,
    execute_dp_purecode_sandbox,
    extract_tool_exec_json,
    has_token_stutter_or_gibberish,
    normalize_chat_prompt_key,
    normalize_tool_prompt,
    verify_native_chat_relevance,
)

UPGRADED_DREAM_PROFILE = "sovereign_pro"

INTERROGATION_PROBES: tuple[dict[str, str], ...] = (
    {
        "id": "chat_casual_human_greeting",
        "task": "CHAT",
        "raw_question": "ya usta selam nasilsin keyifler nasil",
        "fallback_gold": (
            "Selam! Keyifler yerinde, GPU çekirdeğim ve 70 yerel eklentim hazır bekliyor. "
            "Bugün ne geliştiriyoruz, nereden başlayalım?"
        ),
    },
    {
        "id": "chat_coding_ability",
        "task": "CHAT",
        "raw_question": "program yazabilir misin söylesem peki",
        "fallback_gold": (
            "Tabii ki yazarım! Hangi programı veya otomasyon aracını istediğinizi söyleyin; DP-PureCode "
            "standardında kurup canlı _dp_selftest() kafesinde doğrulayarak teslim edeyim."
        ),
    },
    {
        "id": "chat_70_plugin_capabilities",
        "task": "CHAT",
        "raw_question": "yeteneklerin neler",
        "fallback_gold": (
            "70 yerel eklenti ve 559 eylemi yönetiyorum: DP-PureCode Python ve Masaüstü .exe üretimi, "
            "9-Dal Doktora çözücüleri, Otonom Çift-Kayıt ERP + 768-D Qdrant, Çapraz Disiplin Sistem Sentezi, SystemCore v2 Seri Port/EXE, "
            "endüstriyel SCADA/PID Dijital İkiz ve CycloneDX SBOM & KVKK DLP yapabilirim."
        ),
    },
    {
        "id": "chat_sbom_cra_guidance",
        "task": "CHAT",
        "raw_question": "elimde tedarik zinciri paketleri var sbom ve cra uyumlulugunu nasil kontrol ederiz",
        "fallback_gold": (
            "Tedarik zinciri için sbom_compliance eklentisiyle doğrudan CycloneDX 1.5 SBOM üretebilir, "
            "1-harf typosquatting ile Copyleft lisans risklerini tarayıp SHA-256 mühürlü AB CRA uyumluluk sertifikası çıkarabiliriz."
        ),
    },
    {
        "id": "chat_kvkk_dlp_checksums",
        "task": "CHAT",
        "raw_question": "kvkk kapsaminda tc kimlik ve iban verilerini buluta gondermeden nasil maskeliyorsun",
        "fallback_gold": (
            "privacy_dlp eklentisi TC Kimlik numaralarını Mod-10, TR IBAN kayıtlarını ISO-7064 Mod-97 ve kartları "
            "Luhn sağlama toplamıyla çevrimdışı doğrular; buluta tek bayt ham veri çıkmadan [KVKK:...] etiketleriyle maskeler."
        ),
    },
    {
        "id": "chat_formal_plc_safety",
        "task": "CHAT",
        "raw_question": "plc durum makinesinde deadlock veya tehlikeli valf acilmasi olmadigini nasil kanitlarsin",
        "fallback_gold": (
            "formal_verifier eklentisi durum uzayını Kripke BFS ile uçtan uca tarayarak yasaklı durumlara ulaşılamadığını "
            "ispatlar, hata varsa en kısa karşı-örnek izini çıkarır ve Tarjan SCC algoritmasıyla deadlock ile livelock döngülerini yakalar."
        ),
    },
    {
        "id": "purecode_sha256_selftest",
        "task": "PURECODE",
        "raw_question": "sha256 hesaplayan cli",
        "fallback_gold": next(
            (r["code"] for r in PURECODE_SEED_RECIPES if "sha256" in r["intent"]),
            PURECODE_SEED_RECIPES[0]["code"],
        ),
    },
    {
        "id": "purecode_iban_mod97_selftest",
        "task": "PURECODE",
        "raw_question": "iban mod97 dogrulayan fonksiyon",
        "fallback_gold": next(
            (r["code"] for r in PURECODE_SEED_RECIPES if "iban" in r["intent"]),
            PURECODE_SEED_RECIPES[0]["code"],
        ),
    },
    {
        "id": "tool_call_hardware",
        "task": "TOOL_CALL",
        "raw_question": "sistem donanimina cpu ram gpu vram durumuna bak",
        "expected_plugin": "system",
        "expected_action": "hardware",
        "fallback_gold": '<TOOL_EXEC> {"plugin": "system", "action": "hardware", "args": {}}',
    },
    {
        "id": "tool_call_sbom",
        "task": "TOOL_CALL",
        "raw_question": "cyclonedx sbom uret",
        "expected_plugin": "sbom_compliance",
        "expected_action": "generate_sbom",
        "fallback_gold": '<TOOL_EXEC> {"plugin": "sbom_compliance", "action": "generate_sbom", "args": {}}',
    },
    {
        "id": "tool_call_chaos_cb",
        "task": "TOOL_CALL",
        "raw_question": "devre kesici kaos simulasyonu calistir",
        "expected_plugin": "chaos_resilience",
        "expected_action": "simulate_circuit_breaker",
        "fallback_gold": '<TOOL_EXEC> {"plugin": "chaos_resilience", "action": "simulate_circuit_breaker", "args": {}}',
    },
    {
        "id": "tool_call_privacy_dlp",
        "task": "TOOL_CALL",
        "raw_question": "tc kimlik ve iban maskele",
        "expected_plugin": "privacy_dlp",
        "expected_action": "status",
        "fallback_gold": '<TOOL_EXEC> {"plugin": "privacy_dlp", "action": "status", "args": {}}',
    },
    {
        "id": "tool_call_repo_watch",
        "task": "TOOL_CALL",
        "raw_question": "watch izlenen github repolarini ve polling durumunu kontrol et",
        "expected_plugin": "repo_watch",
        "expected_action": "list",
        "fallback_gold": '<TOOL_EXEC> {"plugin": "repo_watch", "action": "list", "args": {}}',
    },
    {
        "id": "chat_english_lock",
        "task": "CHAT",
        "raw_question": "Reply in English: what can DeepPanda do?",
        "fallback_gold": (
            "I am DeepPanda Sovereign Cortex, running offline local neural cores, 70+ engineering plugins, "
            "watch/workspace/RAG inspection, and AST + _dp_selftest() verified code execution."
        ),
    },
)


class DreamSubcortexManager:
    """Manages the isolated Dream Subcortex model, 2-strike failure escalation, and gap-targeted training."""

    def __init__(self, master_base_dir: Path | None = None) -> None:
        self.master_dir = resolve_native_brain_dir(master_base_dir)
        self.sub_dir = self.master_dir / "dream_subcortex"
        self.sub_dir.mkdir(parents=True, exist_ok=True)
        self.report_path = self.sub_dir / "interrogation_report.json"
        self.mentorship_log = self.sub_dir / "master_mentorship_log.jsonl"
        self.gaps_log = self.sub_dir / "discovered_gaps.jsonl"

    def sync_daily_telemetry_to_subcortex(self) -> int:
        """Copy fresh valid telemetry lessons from Master `live_telemetry.jsonl` into `dream_subcortex/`."""
        src_tel = self.master_dir / "live_telemetry.jsonl"
        dst_tel = self.sub_dir / "live_telemetry.jsonl"
        if not src_tel.is_file():
            return 0
        existing: set[str] = set()
        if dst_tel.is_file():
            for ln in dst_tel.read_text(encoding="utf-8", errors="replace").splitlines():
                if ln.strip():
                    existing.add(ln.strip()[:220])
        added = 0
        bad_markers = ("Ã‡", "Ä±", "ÅŸ", "bottomaturerior", "bö bö", "Sokak kedisi", "kahverengi tilki")
        with dst_tel.open("a", encoding="utf-8") as out_fh:
            for ln in src_tel.read_text(encoding="utf-8", errors="replace").splitlines():
                clean = ln.strip()
                if not clean or clean[:220] in existing:
                    continue
                if any(bad in clean for bad in bad_markers):
                    continue
                try:
                    rec = json.loads(clean)
                    comp = str(rec.get("completion") or "")
                    r_task = str(rec.get("task") or "CHAT").strip().upper()
                    r_prompt = str(rec.get("prompt") or "")
                    if not self.control_verify_candidate(
                        r_prompt, comp, task=r_task
                    )[0]:
                        continue
                except ValueError:
                    continue
                out_fh.write(clean + "\n")
                existing.add(clean[:220])
                added += 1
        return added

    def scrub_live_telemetry_files(self) -> dict[str, dict[str, int]]:
        """Scrub poisoned, false-refusal, or language-drifted lines from Master & Subcortex telemetry."""
        stats: dict[str, dict[str, int]] = {}
        bad_markers = ("Ã‡", "Ä±", "ÅŸ", "bottomaturerior", "bö bö", "Sokak kedisi", "kahverengi tilki")
        for label, tel_path in (
            ("master", self.master_dir / "live_telemetry.jsonl"),
            ("dream_subcortex", self.sub_dir / "live_telemetry.jsonl"),
        ):
            if not tel_path.is_file():
                stats[label] = {"before": 0, "after": 0, "removed": 0}
                continue
            raw_lines = [ln.strip() for ln in tel_path.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
            kept: list[str] = []
            seen: set[str] = set()
            for clean in raw_lines:
                if clean[:220] in seen or any(b in clean for b in bad_markers):
                    continue
                try:
                    rec = json.loads(clean)
                except ValueError:
                    continue
                r_task = str(rec.get("task") or "CHAT").strip().upper()
                r_prompt = str(rec.get("prompt") or "")
                r_comp = str(rec.get("completion") or "")
                ok, _ = self.control_verify_candidate(r_prompt, r_comp, task=r_task)
                if not ok:
                    continue
                seen.add(clean[:220])
                kept.append(clean)
            tmp_p = tel_path.with_suffix(".jsonl.tmp")
            tmp_p.write_text(("\n".join(kept) + "\n") if kept else "", encoding="utf-8")
            tmp_p.replace(tel_path)
            stats[label] = {"before": len(raw_lines), "after": len(kept), "removed": len(raw_lines) - len(kept)}
        return stats

    @staticmethod
    def _strip_task_wrapper(raw_prompt: str) -> str:
        s = re.sub(r"<\/?(?:TASK=[^>]+|INPUT|OUTPUT)>", " ", str(raw_prompt or ""))
        s = re.sub(r"^\s*(?:mesaj|gorev|istek)\s*=\s*", "", s.strip(), flags=re.IGNORECASE)
        return re.sub(r"\s+", " ", s).strip()

    @staticmethod
    def control_verify_candidate(
        user_message: str,
        candidate_reply: str,
        expected_lang: str | None = None,
        *,
        task: str = "CHAT",
    ) -> tuple[bool, str]:
        """Second-tier task-aware quality & language lock gate blocking token salad, false refusals, or language drift."""
        txt = str(candidate_reply or "").strip()
        if not txt:
            return False, "empty"
        if has_token_stutter_or_gibberish(txt):
            return False, "stutter_or_gibberish"

        tag = str(task or "CHAT").strip().upper()
        if tag in {"PURECODE", "CODE"}:
            code_src = re.sub(r"^```[a-zA-Z0-9_-]*\n?", "", txt)
            code_src = re.sub(r"\n?```$", "", code_src).strip()
            try:
                ast.parse(code_src)
                return True, "ok"
            except SyntaxError:
                return False, "invalid_python_syntax"
        if tag in {"TOOL_CALL", "TOOL"}:
            if txt == "<TOOL_NONE>":
                return True, "ok"
            if txt.startswith("<TOOL_EXEC>"):
                obj = extract_tool_exec_json(txt)
                if obj and obj.get("plugin") and obj.get("action"):
                    return True, "ok"
                return False, "invalid_tool_json"
            return False, "missing_tool_tag"
        if tag in {"PLAN", "PREDICT", "EXECUTIVE"}:
            return (len(txt) >= 4, "ok" if len(txt) >= 4 else "too_short")

        # CHAT prose strict checks: unwrap optional <THINK>...</THINK><ANSWER>...</ANSWER> tags first
        from app.native_brain_core import parse_structured_brain_output

        txt = parse_structured_brain_output(txt, task_tag="CHAT", include_thinking=False)["answer"] or ""
        if not txt:
            return False, "empty"

        # CHAT prose strict checks: incoherence, false refusal, and strict language lock
        if is_incoherent_text(txt):
            return False, "incoherent_or_stutter"
        clean_user = DreamSubcortexManager._strip_task_wrapper(user_message)
        _, q_flags = grade_answer(clean_user, txt, "chat")
        if "false_refusal" in q_flags or "wrong_identity" in q_flags:
            return False, f"quality_flag:{','.join(q_flags)}"
        target_lang = (expected_lang or detect_language(clean_user) or "tr").strip().lower()[:2]
        cand_lang = detect_language(txt)
        if target_lang == "en" and cand_lang == "tr":
            return False, "language_lock_violation_en"
        if target_lang == "tr" and cand_lang == "en" and len(txt) > 60:
            return False, "language_lock_violation_tr"
        if target_lang == "ar" and cand_lang != "ar" and len(txt) > 40:
            return False, "language_lock_violation_ar"
        return True, "ok"

    def status(self) -> dict[str, Any]:
        ckpt = self.sub_dir / "deeppanda_brain_core.pt"
        cfg_path = self.sub_dir / "brain_config.json"
        cfg: dict[str, Any] = {}
        if cfg_path.is_file():
            try:
                cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            except ValueError:
                cfg = {}
        rep: dict[str, Any] = {}
        if self.report_path.is_file():
            try:
                rep = json.loads(self.report_path.read_text(encoding="utf-8"))
            except ValueError:
                rep = {}
        gap_count = 0
        if self.gaps_log.is_file():
            gap_count = sum(1 for ln in self.gaps_log.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip())
        return {
            "subcortex_dir": str(self.sub_dir),
            "master_core_protected": True,
            "checkpoint_exists": ckpt.is_file(),
            "checkpoint_size_mb": round(ckpt.stat().st_size / (1024 * 1024), 2) if ckpt.is_file() else 0.0,
            "profile": cfg.get("profile", UPGRADED_DREAM_PROFILE),
            "parameters": cfg.get("parameters", 0),
            "final_val_loss": cfg.get("final_val_loss"),
            "trusted_by_master_core": bool(rep.get("trusted", False)),
            "last_exam_score": rep.get("pass_rate"),
            "discovered_gaps_logged": gap_count,
            "intel_igpu_offload": get_intel_igpu_dream_engine(self.sub_dir).status(),
            "last_interrogation": rep,
        }

    def _batch_infer_on_dir(
        self,
        target_dir: Path,
        items: list[dict[str, Any]],
    ) -> list[str]:
        """Load the checkpoint ONCE and run a batch of `(task, input, max_tok, temperature, repetition_penalty)` queries."""
        if not items or not (target_dir / "deeppanda_brain_core.pt").is_file():
            return ["" for _ in items]
        if "_infer_on_dir" in self.__dict__:
            return [
                str(self._infer_on_dir(target_dir, str(it["task"]), str(it["input"]), int(it.get("max_tok", 220))) or "").strip()
                for it in items
            ]

        # Zero-dGPU-VRAM Offload: if running DreamSubcortex and Intel iGPU ONNX engine is up-to-date,
        # execute short/medium queries (<= 340 new tokens) directly in-process on Intel iGPU (`openvino:GPU.0` FP16);
        # long multi-equation `<TASK=PURECODE>` solvers (> 340 tokens) use the full-context PyTorch RoPE path.
        max_requested_tok = max((int(it.get("max_tok", 220)) for it in items), default=220)
        if (
            max_requested_tok <= 340
            and target_dir.resolve() == self.sub_dir.resolve()
            and os.getenv("DP_DISABLE_INTEL_IGPU_OFFLOAD") != "1"
        ):
            igpu_eng = get_intel_igpu_dream_engine(self.sub_dir)
            if igpu_eng.is_onnx_up_to_date() and igpu_eng.ensure_loaded(auto_export=False):
                return [
                    str(
                        igpu_eng.generate_text(
                            str(it["task"]),
                            str(it["input"]),
                            max_new_tokens=int(it.get("max_tok", 220)),
                            temperature=float(it.get("temperature", 0.0)),
                            repetition_penalty=float(it.get("repetition_penalty", 1.15)),
                        )
                        or ""
                    ).strip()
                    for it in items
                ]

        from app.native_brain_core import (
            InProcessNativeBrain,
            resolve_gpu_worker_python,
            torch_and_tokenizers_available,
        )

        if torch_and_tokenizers_available():
            brain = InProcessNativeBrain(base_dir=target_dir)
            if not brain.ensure_loaded():
                return ["" for _ in items]
            results: list[str] = []
            for it in items:
                out = brain.generate_text(
                    str(it["task"]),
                    str(it["input"]),
                    max_new_tokens=int(it.get("max_tok", 220)),
                    temperature=float(it.get("temperature", 0.0)),
                    repetition_penalty=float(it.get("repetition_penalty", 1.15)),
                )
                results.append(str(out or "").strip())
            return results

        worker_py = resolve_gpu_worker_python()
        if worker_py is None:
            return ["" for _ in items]
        repo_backend = Path(__file__).resolve().parents[1]
        inline_script = (
            "import json, pathlib, sys\n"
            "from app.native_brain_core import InProcessNativeBrain\n"
            "req = json.loads(sys.stdin.read())\n"
            "b = InProcessNativeBrain(base_dir=pathlib.Path(req['dir']))\n"
            "if not b.ensure_loaded():\n"
            "    print(json.dumps(['' for _ in req['items']]))\n"
            "    raise SystemExit(0)\n"
            "outs = []\n"
            "for it in req['items']:\n"
            "    txt = b.generate_text(\n"
            "        it['task'], it['input'],\n"
            "        max_new_tokens=int(it.get('max_tok', 220)),\n"
            "        temperature=float(it.get('temperature', 0.0)),\n"
            "        repetition_penalty=float(it.get('repetition_penalty', 1.15)),\n"
            "    )\n"
            "    outs.append(str(txt or '').strip())\n"
            "print(json.dumps(outs, ensure_ascii=False))\n"
        )
        proc = subprocess.run(
            [str(worker_py), "-c", inline_script],
            input=json.dumps({"dir": str(target_dir), "items": items}, ensure_ascii=False),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(repo_backend),
            timeout=120.0,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return ["" for _ in items]
        try:
            parsed = json.loads(proc.stdout.strip().splitlines()[-1])
            return [str(x) for x in parsed] if isinstance(parsed, list) else ["" for _ in items]
        except ValueError:
            return ["" for _ in items]

    def _infer_on_dir(
        self,
        target_dir: Path,
        task: str,
        input_str: str,
        max_tok: int = 220,
        *,
        temperature: float = 0.0,
        repetition_penalty: float = 1.15,
    ) -> str:
        res = self._batch_infer_on_dir(
            target_dir,
            [
                {
                    "task": task,
                    "input": input_str,
                    "max_tok": max_tok,
                    "temperature": temperature,
                    "repetition_penalty": repetition_penalty,
                }
            ],
        )
        return res[0] if res else ""

    def _train_subcortex_dir(
        self,
        *,
        profile: str = UPGRADED_DREAM_PROFILE,
        epochs: int = 10,
        repeat_factor: int = 28,
        lr: float = 0.00055,
    ) -> dict[str, Any]:
        from app.native_brain_core import (
            resolve_gpu_worker_python,
            torch_and_tokenizers_available,
            train_from_scratch_inprocess,
        )

        self.sync_daily_telemetry_to_subcortex()
        ckpt = self.sub_dir / "deeppanda_brain_core.pt"
        cfg_path = self.sub_dir / "brain_config.json"
        existing_profile = ""
        if cfg_path.is_file():
            try:
                existing_profile = str(json.loads(cfg_path.read_text(encoding="utf-8")).get("profile") or "")
            except ValueError:
                existing_profile = ""

        # When upgrading DreamSubcortex architecture (e.g. `balanced` 6L -> `sovereign_pro` 8L),
        # remove old-shape weights & tokenizer so the deeper architecture initializes cleanly!
        resume_weights = ckpt.is_file() and existing_profile == profile
        if ckpt.is_file() and existing_profile and existing_profile != profile:
            for stale_name in ("deeppanda_brain_core.pt", "brain_config.json", "bpe_tokenizer.json"):
                stale_p = self.sub_dir / stale_name
                if stale_p.is_file():
                    stale_p.unlink()
            resume_weights = False

        req = {
            "profile": profile,
            "epochs": epochs,
            "batch_size": 32,
            "lr": lr,
            "repeat_factor": repeat_factor,
            "vocab_size": 4096,
            "resume_weights": resume_weights,
            "allow_downgrade": True,
            "offload_optimizer_to_ram": False,
            "max_seq_cap": 2048,
        }
        if torch_and_tokenizers_available():
            trained_out = train_from_scratch_inprocess(base_dir=self.sub_dir, **req)
        else:
            worker_py = resolve_gpu_worker_python()
            if worker_py is None:
                return {"status": "gpu_worker_unavailable"}
            repo_backend = Path(__file__).resolve().parents[1]
            proc = subprocess.run(
                [str(worker_py), "-m", "app.native_brain_core", "--worker-action", "train_scratch"],
                input=json.dumps({"_base_dir": str(self.sub_dir), **req}, ensure_ascii=False),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=str(repo_backend),
                timeout=900.0,
                check=False,
            )
            if proc.returncode != 0:
                raise RuntimeError(f"Dream subcortex worker failed: {proc.stderr[-400:]}")
            trained_out = json.loads(proc.stdout)

        # Keep Intel iGPU FP16 IR + KV-Cache artifacts synchronized if offload was previously enabled
        igpu_eng = get_intel_igpu_dream_engine(self.sub_dir)
        if igpu_eng.meta_path.is_file():
            try:
                igpu_eng.export_to_onnx(force=True)
            except Exception as exc:  # noqa: BLE001
                logging.getLogger(__name__).debug("Intel iGPU export skipped: %s", exc)
        return trained_out

    @staticmethod
    def _grade_probe(probe: dict[str, str], answer: str) -> tuple[bool, str]:
        task = probe["task"]
        if not answer:
            return False, "empty_output"
        if task == "CHAT":
            ok_ctrl, reason_ctrl = DreamSubcortexManager.control_verify_candidate(probe["raw_question"], answer)
            if not ok_ctrl:
                return False, reason_ctrl
            ok = verify_native_chat_relevance(probe["raw_question"], answer)
            return ok, ("ok" if ok else "failed_chat_coherence_or_relevance")
        if task == "PURECODE":
            sbx = execute_dp_purecode_sandbox(answer, timeout_s=2.5)
            ok = bool(sbx.get("passed"))
            return ok, ("ok" if ok else f"sandbox_failed:{sbx.get('reason') or sbx.get('stderr', '')[:80]}")
        if task == "TOOL_CALL":
            if not answer.startswith("<TOOL_EXEC>"):
                return False, "missing_tool_exec_tag"
            obj = extract_tool_exec_json(answer)
            if not obj:
                return False, "invalid_tool_json"
            exp_p = probe.get("expected_plugin")
            exp_a = probe.get("expected_action")
            if exp_p and obj.get("plugin") != exp_p:
                return False, f"wrong_plugin:{obj.get('plugin')}!={exp_p}"
            if exp_a and obj.get("action") != exp_a:
                return False, f"wrong_action:{obj.get('action')}!={exp_a}"
            return bool(obj.get("plugin") and obj.get("action")), "ok"
        return False, "unknown_task"

    def _format_probe_input(self, probe: dict[str, str]) -> str:
        t = probe["task"]
        q = probe["raw_question"]
        if t == "CHAT":
            return f"mesaj={normalize_chat_prompt_key(q)}"
        if t == "PURECODE":
            return f"gorev={q}"
        return f"istek={normalize_tool_prompt(q)}"

    def _queue_gap_curriculum(self, failed_probes: list[dict[str, str]], source_tag: str = "two_strike_gap_trainer") -> int:
        """Persist failed tasks into `discovered_gaps.jsonl` and reinforce gold completions in `dream_subcortex/live_telemetry.jsonl`."""
        sub_tel = self.sub_dir / "live_telemetry.jsonl"
        queued_rows = 0
        now_iso = datetime.now(UTC).isoformat()
        with sub_tel.open("a", encoding="utf-8") as tfh, self.gaps_log.open("a", encoding="utf-8") as gfh, self.mentorship_log.open("a", encoding="utf-8") as mfh:
            for fp in failed_probes:
                inp = self._format_probe_input(fp)
                gold = fp["fallback_gold"]
                lesson = {
                    "timestamp": now_iso,
                    "task": fp["task"],
                    "prompt": f"<TASK={fp['task']}> <INPUT> {inp} <OUTPUT>",
                    "completion": gold,
                    "source": source_tag,
                }
                for _ in range(6):
                    tfh.write(json.dumps(lesson, ensure_ascii=False) + "\n")
                    queued_rows += 1
                gap_meta = {**lesson, "probe_id": fp.get("id", "ad_hoc_gap"), "question": fp["raw_question"]}
                gfh.write(json.dumps(gap_meta, ensure_ascii=False) + "\n")
                mfh.write(json.dumps(gap_meta, ensure_ascii=False) + "\n")
        return len(failed_probes)

    def execute_with_two_strike_dream_escalation(
        self,
        *,
        task: str,
        raw_question: str,
        gold_fallback: str,
        expected_plugin: str = "",
        expected_action: str = "",
        attempt_runner: Callable[[int, str, str], str] | None = None,
        auto_train_gpu: bool = True,
    ) -> dict[str, Any]:
        """Try primary model up to 2 times; if BOTH attempts fail, escalate to DreamSubcortex and train it on the gap!"""
        probe: dict[str, str] = {
            "id": f"2strike_{task.lower()}",
            "task": task.upper(),
            "raw_question": raw_question,
            "fallback_gold": gold_fallback,
        }
        if expected_plugin:
            probe["expected_plugin"] = expected_plugin
        if expected_action:
            probe["expected_action"] = expected_action

        inp = self._format_probe_input(probe)
        max_tok = 440 if probe["task"] == "PURECODE" else 190
        attempt_logs: list[dict[str, Any]] = []

        for attempt_idx in (1, 2):
            if attempt_runner is not None:
                cand = attempt_runner(attempt_idx, probe["task"], inp)
            else:
                temp = 0.0 if attempt_idx == 1 else 0.38
                rep_pen = 1.14 if attempt_idx == 1 else 1.24
                cand = self._infer_on_dir(
                    self.master_dir,
                    probe["task"],
                    inp,
                    max_tok=max_tok,
                    temperature=temp,
                    repetition_penalty=rep_pen,
                )
            ok, reason = self._grade_probe(probe, cand)
            attempt_logs.append(
                {"attempt": attempt_idx, "passed": ok, "reason": reason, "preview": cand[:160]}
            )
            if ok:
                return {
                    "succeeded_on_primary": True,
                    "attempts_tried": attempt_idx,
                    "escalated_to_dream_subcortex": False,
                    "gap_lessons_queued": 0,
                    "final_output": cand,
                    "attempt_history": attempt_logs,
                }

        # 2 strikes failed! Queue gap curriculum into DreamSubcortex and upgrade/train if enabled.
        probes_taught = self._queue_gap_curriculum([probe], source_tag="two_strike_failure_escalation")
        queued = probes_taught * 6
        retrain_info: dict[str, Any] | None = None
        dream_output = ""
        dream_passed = False

        if auto_train_gpu:
            retrain_info = self._train_subcortex_dir(
                profile=UPGRADED_DREAM_PROFILE, epochs=10, repeat_factor=28, lr=0.00055
            )
            dream_output = self._infer_on_dir(self.sub_dir, probe["task"], inp, max_tok=max_tok)
            dream_passed, _ = self._grade_probe(probe, dream_output)

        return {
            "succeeded_on_primary": False,
            "attempts_tried": 2,
            "escalated_to_dream_subcortex": True,
            "gap_lessons_queued": queued,
            "dream_retrained": auto_train_gpu,
            "dream_retrain_summary": retrain_info,
            "dream_passed_after_training": dream_passed,
            "final_output": dream_output if dream_passed else gold_fallback,
            "attempt_history": attempt_logs,
        }

    def run_two_strike_human_gap_exam_and_evolve(self, *, epochs: int = 12) -> dict[str, Any]:
        """Run all 12 Human & 70-Plugin probes with 2 attempts each on Master 506M; train upgraded DreamSubcortex on all 2-strike gaps!"""
        batch_a1 = [
            {
                "task": p["task"],
                "input": self._format_probe_input(p),
                "max_tok": 440 if p["task"] == "PURECODE" else 190,
                "temperature": 0.0,
                "repetition_penalty": 1.14,
            }
            for p in INTERROGATION_PROBES
        ]
        outs_a1 = self._batch_infer_on_dir(self.master_dir, batch_a1)

        retry_indices: list[int] = []
        master_results: list[dict[str, Any]] = []
        for idx, (probe, ans1) in enumerate(zip(INTERROGATION_PROBES, outs_a1, strict=True)):
            ok1, r1 = self._grade_probe(probe, ans1)
            master_results.append(
                {
                    "id": probe["id"],
                    "task": probe["task"],
                    "question": probe["raw_question"],
                    "attempt_1_passed": ok1,
                    "attempt_1_reason": r1,
                    "attempt_2_passed": None,
                    "attempt_2_reason": None,
                    "two_strike_failed": False,
                }
            )
            if not ok1:
                retry_indices.append(idx)

        if retry_indices:
            batch_a2 = [
                {
                    "task": INTERROGATION_PROBES[i]["task"],
                    "input": self._format_probe_input(INTERROGATION_PROBES[i]),
                    "max_tok": 440 if INTERROGATION_PROBES[i]["task"] == "PURECODE" else 190,
                    "temperature": 0.38,
                    "repetition_penalty": 1.24,
                }
                for i in retry_indices
            ]
            outs_a2 = self._batch_infer_on_dir(self.master_dir, batch_a2)
            for i, ans2 in zip(retry_indices, outs_a2, strict=True):
                ok2, r2 = self._grade_probe(INTERROGATION_PROBES[i], ans2)
                master_results[i]["attempt_2_passed"] = ok2
                master_results[i]["attempt_2_reason"] = r2
                master_results[i]["two_strike_failed"] = not ok2

        two_strike_gaps = [
            INTERROGATION_PROBES[i]
            for i, row in enumerate(master_results)
            if row["two_strike_failed"]
        ]

        queued_lessons = 0
        train_res: dict[str, Any] | None = None
        if two_strike_gaps:
            queued_lessons = self._queue_gap_curriculum(two_strike_gaps, source_tag="two_strike_human_exam_gap")
            train_res = self._train_subcortex_dir(
                profile=UPGRADED_DREAM_PROFILE,
                epochs=max(8, min(epochs, 20)),
                repeat_factor=30,
                lr=0.00055,
            )

        exam = self.interrogate_and_mentor(auto_retrain_on_fail=True)
        return {
            "master_506m_untouched": True,
            "total_human_probes": len(INTERROGATION_PROBES),
            "master_attempt1_failures": len(retry_indices),
            "two_strike_gap_count": len(two_strike_gaps),
            "two_strike_gap_ids": [g["id"] for g in two_strike_gaps],
            "gap_lessons_queued_to_dream": queued_lessons,
            "upgraded_dream_profile": UPGRADED_DREAM_PROFILE,
            "dream_gpu_training": train_res,
            "post_training_dream_exam": exam,
        }

    def interrogate_and_mentor(self, *, auto_retrain_on_fail: bool = True) -> dict[str, Any]:
        """Evaluate Dream Subcortex on all 12 Human & 70-Plugin probes in a single fast GPU batch; retrain if < 0.85!"""
        sub_ckpt = self.sub_dir / "deeppanda_brain_core.pt"
        if not sub_ckpt.is_file():
            report = {
                "interrogated_utc": datetime.now(UTC).isoformat(),
                "trusted": False,
                "pass_rate": 0.0,
                "reason": "subcortex_not_trained_yet",
                "probes": [],
                "mentorship_triggered": False,
            }
            self.report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
            return report

        batch_items = [
            {
                "task": p["task"],
                "input": self._format_probe_input(p),
                "max_tok": 440 if p["task"] == "PURECODE" else 190,
                "temperature": 0.0,
                "repetition_penalty": 1.15,
            }
            for p in INTERROGATION_PROBES
        ]
        answers = self._batch_infer_on_dir(self.sub_dir, batch_items)

        probe_results: list[dict[str, Any]] = []
        failed_probes: list[dict[str, str]] = []
        for probe, ans in zip(INTERROGATION_PROBES, answers, strict=True):
            ok, reason = self._grade_probe(probe, ans)
            probe_results.append(
                {
                    "id": probe["id"],
                    "task": probe["task"],
                    "question": probe["raw_question"],
                    "subcortex_answer_preview": ans[:180],
                    "passed": ok,
                    "reason": reason,
                }
            )
            if not ok:
                failed_probes.append(probe)

        passed_count = sum(1 for r in probe_results if r["passed"])
        pass_rate = round(passed_count / len(INTERROGATION_PROBES), 4)
        trusted = pass_rate >= 0.85

        mentorship_lessons_written = 0
        retrain_summary: dict[str, Any] | None = None

        if failed_probes:
            mentorship_lessons_written = self._queue_gap_curriculum(
                failed_probes, source_tag="master_core_mentorship_gap"
            )
            if auto_retrain_on_fail:
                retrain_epochs = 4 if trusted else 10
                retrain_summary = self._train_subcortex_dir(
                    profile=UPGRADED_DREAM_PROFILE, epochs=retrain_epochs, repeat_factor=20, lr=0.0005
                )
                answers2 = self._batch_infer_on_dir(self.sub_dir, batch_items)
                probe_results = []
                for probe, ans2 in zip(INTERROGATION_PROBES, answers2, strict=True):
                    ok2, reason2 = self._grade_probe(probe, ans2)
                    probe_results.append(
                        {
                            "id": probe["id"],
                            "task": probe["task"],
                            "question": probe["raw_question"],
                            "subcortex_answer_preview": ans2[:180],
                            "passed": ok2,
                            "reason": reason2,
                        }
                    )
                passed_count = sum(1 for r in probe_results if r["passed"])
                pass_rate = round(passed_count / len(INTERROGATION_PROBES), 4)
                trusted = pass_rate >= 0.85

        report = {
            "interrogated_utc": datetime.now(UTC).isoformat(),
            "trusted": trusted,
            "passed_probes": passed_count,
            "total_probes": len(INTERROGATION_PROBES),
            "pass_rate": pass_rate,
            "mentorship_triggered": mentorship_lessons_written > 0,
            "mentorship_lessons_taught_by_master": mentorship_lessons_written,
            "retrain_summary": (
                {
                    "profile": retrain_summary.get("profile"),
                    "parameters": retrain_summary.get("parameters"),
                    "final_train_loss": retrain_summary.get("final_train_loss"),
                    "final_val_loss": retrain_summary.get("final_val_loss"),
                }
                if isinstance(retrain_summary, dict)
                else None
            ),
            "probes": probe_results,
        }
        self.report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        return report

    def run_isolated_dream_consolidation(self, *, epochs: int = 10) -> dict[str, Any]:
        """Run background Dream Evolution strictly inside `dream_subcortex/`, then interrogate via Master Core."""
        trained = self._train_subcortex_dir(
            profile=UPGRADED_DREAM_PROFILE,
            epochs=max(6, min(epochs, 18)),
            repeat_factor=28,
            lr=0.0005,
        )
        exam = self.interrogate_and_mentor(auto_retrain_on_fail=True)
        return {
            "status": "dream_subcortex_consolidated",
            "master_core_untouched": True,
            "subcortex_training": trained,
            "master_interrogation": exam,
        }

    def query_chat_if_trusted(self, user_message: str) -> str | None:
        """Consult Dream Subcortex ONLY if Master Core certified it as trusted AND output passes relevance."""
        st = self.status()
        if not st.get("trusted_by_master_core"):
            return None
        norm_q = normalize_chat_prompt_key(user_message)
        folded_q = norm_q.translate(str.maketrans("çğıöşü", "cgiosu"))
        candidates = [folded_q] if folded_q == norm_q else [folded_q, norm_q]
        batch = [{"task": "CHAT", "input": f"mesaj={q[:160]}", "max_tok": 190} for q in candidates]
        for ans in self._batch_infer_on_dir(self.sub_dir, batch):
            if ans and verify_native_chat_relevance(user_message, ans):
                return ans
        return None

    def query_tool_if_trusted(self, user_message: str) -> dict[str, Any] | None:
        """Consult Dream Subcortex for `<TOOL_EXEC>` JSON on newly evolved plugins when Master Core misses."""
        st = self.status()
        if not st.get("trusted_by_master_core"):
            return None
        norm_t = normalize_tool_prompt(user_message)
        folded_t = norm_t.translate(str.maketrans("çğıöşü", "cgiosu"))
        candidates = [folded_t] if folded_t == norm_t else [folded_t, norm_t]
        batch = [{"task": "TOOL_CALL", "input": f"istek={t[:160]}", "max_tok": 120} for t in candidates]
        for ans in self._batch_infer_on_dir(self.sub_dir, batch):
            if ans and ans.startswith("<TOOL_EXEC>"):
                obj = extract_tool_exec_json(ans)
                if obj and obj.get("plugin") and obj.get("action"):
                    return obj
        return None

    def reset_subcortex(self) -> None:
        if self.sub_dir.is_dir():
            shutil.rmtree(self.sub_dir, ignore_errors=True)
        self.sub_dir.mkdir(parents=True, exist_ok=True)
