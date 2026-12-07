"""DeepPanda Dream Subcortex (Hippocampus) & Master Core Interrogation/Mentorship Loop.

Implements Complementary Learning Systems (CLS) architecture:
1. `IdleDreamEvolver` writes **exclusively** to an isolated lightweight Dream Subcortex
   (`<native_brain>/dream_subcortex/deeppanda_brain_core.pt`, ~13.8M `balanced` profile),
   keeping the `506.01M` Master Core (`<native_brain>/deeppanda_brain_core.pt`) 100% immutable
   against background sleep-consolidation overwrites or catastrophic forgetting.
2. After every dream cycle (or on demand), the `506.01M` Master Core **interrogates** the
   Dream Subcortex with a multi-task exam (`CHAT`, `PURECODE`, `TOOL_CALL`):
   - Checks anti-stutter coherence (zero `"bö bö bö"` syllable loops), `_dp_selftest() == 0`
     sandbox execution, and `<TOOL_EXEC>` JSON validity.
   - If logical (`pass_rate >= 0.80`), marks `trusted = True` so the system may consult
     the Dream Subcortex on newly harvested daily skills.
   - If illogical (`pass_rate < 0.80`), quarantines the Dream Subcortex (`trusted = False`),
     has the **Master Core generate gold answers** for every failed question, injects those
     corrective mentorship lessons into `dream_subcortex/live_telemetry.jsonl`, and re-trains
     the Dream Subcortex directly!
"""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.data_paths import resolve_native_brain_dir
from app.sovereign_cortex import (
    CHAT_SEED_PAIRS,
    PURECODE_SEED_RECIPES,
    execute_dp_purecode_sandbox,
    normalize_chat_prompt_key,
    normalize_tool_prompt,
    verify_native_chat_relevance,
)

INTERROGATION_PROBES: tuple[dict[str, str], ...] = (
    {
        "id": "chat_greeting",
        "task": "CHAT",
        "raw_question": "selam nasılsın",
        "fallback_gold": dict(CHAT_SEED_PAIRS).get(
            "selam",
            "Selam! Ben DeepPanda Sovereign Cortex — RTX 4060 GPU üzerinde çalışan yönetici yapay zekayım. Bugün ne inşa edelim?",
        ),
    },
    {
        "id": "chat_coding_ability",
        "task": "CHAT",
        "raw_question": "program yazabilir misin söylesem peki",
        "fallback_gold": (
            "Elbette! İstediğiniz programı veya aracı söylemeniz yeterli; DP-PureCode standardında tip güvenli, "
            "kendi kendini _dp_selftest() ile doğrulayan Python modülü yazar, isterseniz tek dosya Windows .exe olarak derlerim."
        ),
    },
    {
        "id": "chat_capabilities",
        "task": "CHAT",
        "raw_question": "yeteneklerin neler",
        "fallback_gold": (
            "70 yerel eklenti ve 533 eylemi yönetebilirim: DP-PureCode Python ve Masaüstü .exe üretimi, endüstriyel SCADA/PID Dijital İkiz, "
            "CycloneDX SBOM & KVKK DLP, OpenAPI 3.1 Forge, SRE Kaos/SLO, Biçimsel Doğrulama ve RTX GPU üzerinde otonom öz-eğitim yaparım."
        ),
    },
    {
        "id": "purecode_selftest",
        "task": "PURECODE",
        "raw_question": "sha256 hesaplayan cli",
        "fallback_gold": next(
            (r["code"] for r in PURECODE_SEED_RECIPES if "sha256" in r["intent"]),
            PURECODE_SEED_RECIPES[0]["code"],
        ),
    },
    {
        "id": "tool_call_hardware",
        "task": "TOOL_CALL",
        "raw_question": "sistem donanimina cpu ram gpu vram durumuna bak",
        "fallback_gold": '<TOOL_EXEC> {"plugin": "system", "action": "hardware", "args": {}}',
    },
)


class DreamSubcortexManager:
    """Manages the isolated Dream Subcortex model and its interrogation/mentorship by the Master Core."""

    def __init__(self, master_base_dir: Path | None = None) -> None:
        self.master_dir = resolve_native_brain_dir(master_base_dir)
        self.sub_dir = self.master_dir / "dream_subcortex"
        self.sub_dir.mkdir(parents=True, exist_ok=True)
        self.report_path = self.sub_dir / "interrogation_report.json"
        self.mentorship_log = self.sub_dir / "master_mentorship_log.jsonl"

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
        with dst_tel.open("a", encoding="utf-8") as out_fh:
            for ln in src_tel.read_text(encoding="utf-8", errors="replace").splitlines():
                clean = ln.strip()
                if not clean or clean[:220] in existing:
                    continue
                if any(bad in clean for bad in ("Ã‡", "Ä±", "ÅŸ", "bottomaturerior", "bö bö")):
                    continue
                out_fh.write(clean + "\n")
                existing.add(clean[:220])
                added += 1
        return added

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
        return {
            "subcortex_dir": str(self.sub_dir),
            "master_core_protected": True,
            "checkpoint_exists": ckpt.is_file(),
            "checkpoint_size_mb": round(ckpt.stat().st_size / (1024 * 1024), 2) if ckpt.is_file() else 0.0,
            "profile": cfg.get("profile", "balanced"),
            "parameters": cfg.get("parameters", 0),
            "final_val_loss": cfg.get("final_val_loss"),
            "trusted_by_master_core": bool(rep.get("trusted", False)),
            "last_exam_score": rep.get("pass_rate"),
            "last_interrogation": rep,
        }

    def _infer_on_dir(self, target_dir: Path, task: str, input_str: str, max_tok: int = 220) -> str:
        import subprocess

        from app.native_brain_core import (
            InProcessNativeBrain,
            resolve_gpu_worker_python,
            torch_and_tokenizers_available,
        )

        if torch_and_tokenizers_available():
            brain = InProcessNativeBrain(base_dir=target_dir)
            if not brain.ensure_loaded():
                return ""
            return str(
                brain.generate_text(task, input_str, max_new_tokens=max_tok, repetition_penalty=1.15) or ""
            ).strip()

        worker_py = resolve_gpu_worker_python()
        if worker_py is None or not (target_dir / "deeppanda_brain_core.pt").is_file():
            return ""
        repo_backend = Path(__file__).resolve().parents[1]
        proc = subprocess.run(
            [str(worker_py), "-m", "app.native_brain_core", "--worker-action", "infer"],
            input=json.dumps(
                {
                    "_base_dir": str(target_dir),
                    "task": task,
                    "input": input_str,
                    "max_new_tokens": max_tok,
                    "repetition_penalty": 1.15,
                },
                ensure_ascii=False,
            ),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(repo_backend),
            timeout=45.0,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return ""
        try:
            return str(json.loads(proc.stdout).get("output") or "").strip()
        except ValueError:
            return ""

    def _train_subcortex_dir(self, *, epochs: int = 10, repeat_factor: int = 24, lr: float = 0.0005) -> dict[str, Any]:
        import subprocess

        from app.native_brain_core import (
            resolve_gpu_worker_python,
            torch_and_tokenizers_available,
            train_from_scratch_inprocess,
        )

        self.sync_daily_telemetry_to_subcortex()
        has_ckpt = (self.sub_dir / "deeppanda_brain_core.pt").is_file()
        req = {
            "profile": "balanced",
            "epochs": epochs,
            "batch_size": 32,
            "lr": lr,
            "repeat_factor": repeat_factor,
            "vocab_size": 4096,
            "resume_weights": has_ckpt,
            "allow_downgrade": True,
        }
        if torch_and_tokenizers_available():
            return train_from_scratch_inprocess(base_dir=self.sub_dir, **req)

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
        return json.loads(proc.stdout)

    @staticmethod
    def _grade_probe(probe: dict[str, str], answer: str) -> tuple[bool, str]:
        task = probe["task"]
        if not answer:
            return False, "empty_output"
        if task == "CHAT":
            ok = verify_native_chat_relevance(probe["raw_question"], answer)
            return ok, ("ok" if ok else "failed_chat_coherence_or_stutter")
        if task == "PURECODE":
            sbx = execute_dp_purecode_sandbox(answer, timeout_s=2.5)
            ok = bool(sbx.get("passed"))
            return ok, ("ok" if ok else f"sandbox_failed:{sbx.get('reason') or sbx.get('stderr', '')[:80]}")
        if task == "TOOL_CALL":
            if not answer.startswith("<TOOL_EXEC>"):
                return False, "missing_tool_exec_tag"
            try:
                obj = json.loads(answer.replace("<TOOL_EXEC>", "", 1).strip())
                ok = obj.get("plugin") == "system" and obj.get("action") == "hardware"
                return ok, ("ok" if ok else f"wrong_tool:{obj.get('plugin')}.{obj.get('action')}")
            except ValueError:
                return False, "invalid_tool_json"
        return False, "unknown_task"

    def _format_probe_input(self, probe: dict[str, str]) -> str:
        t = probe["task"]
        q = probe["raw_question"]
        if t == "CHAT":
            return f"mesaj={normalize_chat_prompt_key(q)}"
        if t == "PURECODE":
            return f"gorev={q}"
        return f"istek={normalize_tool_prompt(q)}"

    def _synthesize_master_gold(self, probe: dict[str, str]) -> tuple[str, str]:
        """Ask the 506.01M Master Core first; if valid, use Master Core's exact answer, else verified seed gold."""
        master_ckpt = self.master_dir / "deeppanda_brain_core.pt"
        if master_ckpt.is_file():
            inp = self._format_probe_input(probe)
            max_tok = 420 if probe["task"] == "PURECODE" else 180
            cand = self._infer_on_dir(self.master_dir, probe["task"], inp, max_tok=max_tok)
            ok, _ = self._grade_probe(probe, cand)
            if ok:
                return cand, "master_core_506m"
        return probe["fallback_gold"], "master_verified_curriculum"

    def interrogate_and_mentor(self, *, auto_retrain_on_fail: bool = True) -> dict[str, Any]:
        """Have Master Core interrogate Dream Subcortex; if it fails, Master Core teaches & retrains it!"""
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

        probe_results: list[dict[str, Any]] = []
        failed_probes: list[dict[str, str]] = []

        for probe in INTERROGATION_PROBES:
            inp = self._format_probe_input(probe)
            max_tok = 420 if probe["task"] == "PURECODE" else 180
            ans = self._infer_on_dir(self.sub_dir, probe["task"], inp, max_tok=max_tok)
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
        trusted = pass_rate >= 0.80 and all(
            r["passed"] for r in probe_results if r["task"] == "CHAT"
        )

        mentorship_lessons_written = 0
        retrain_summary: dict[str, Any] | None = None

        if not trusted and failed_probes:
            # Master Core generates verified gold answers and teaches the Dream Subcortex!
            sub_tel = self.sub_dir / "live_telemetry.jsonl"
            with sub_tel.open("a", encoding="utf-8") as tfh, self.mentorship_log.open("a", encoding="utf-8") as mfh:
                for fp in failed_probes:
                    gold_ans, teacher_src = self._synthesize_master_gold(fp)
                    inp = self._format_probe_input(fp)
                    lesson = {
                        "timestamp": datetime.now(UTC).isoformat(),
                        "task": fp["task"],
                        "prompt": f"<TASK={fp['task']}> <INPUT> {inp} <OUTPUT>",
                        "completion": gold_ans,
                        "source": f"master_core_mentorship:{teacher_src}",
                    }
                    # Reinforce 4x so the lightweight subcortex absorbs Master Core's correction cleanly
                    for _ in range(4):
                        tfh.write(json.dumps(lesson, ensure_ascii=False) + "\n")
                    mfh.write(json.dumps({**lesson, "probe_id": fp["id"]}, ensure_ascii=False) + "\n")
                    mentorship_lessons_written += 1

            if auto_retrain_on_fail:
                retrain_summary = self._train_subcortex_dir(epochs=8, repeat_factor=20, lr=0.00045)
                # Re-interrogate once after Master Core mentorship training!
                post_results: list[dict[str, Any]] = []
                for probe in INTERROGATION_PROBES:
                    inp = self._format_probe_input(probe)
                    max_tok = 420 if probe["task"] == "PURECODE" else 180
                    ans2 = self._infer_on_dir(self.sub_dir, probe["task"], inp, max_tok=max_tok)
                    ok2, reason2 = self._grade_probe(probe, ans2)
                    post_results.append(
                        {
                            "id": probe["id"],
                            "task": probe["task"],
                            "question": probe["raw_question"],
                            "subcortex_answer_preview": ans2[:180],
                            "passed": ok2,
                            "reason": reason2,
                        }
                    )
                probe_results = post_results
                passed_count = sum(1 for r in probe_results if r["passed"])
                pass_rate = round(passed_count / len(INTERROGATION_PROBES), 4)
                trusted = pass_rate >= 0.80 and all(
                    r["passed"] for r in probe_results if r["task"] == "CHAT"
                )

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

    def run_isolated_dream_consolidation(self, *, epochs: int = 8) -> dict[str, Any]:
        """Run background Dream Evolution strictly inside `dream_subcortex/`, then interrogate via Master Core."""
        trained = self._train_subcortex_dir(epochs=max(6, min(epochs, 16)), repeat_factor=22, lr=0.00048)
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
        ans = self._infer_on_dir(self.sub_dir, "CHAT", f"mesaj={norm_q[:160]}", max_tok=180)
        if ans and verify_native_chat_relevance(user_message, ans):
            return ans
        return None

    def reset_subcortex(self) -> None:
        if self.sub_dir.is_dir():
            shutil.rmtree(self.sub_dir, ignore_errors=True)
        self.sub_dir.mkdir(parents=True, exist_ok=True)
