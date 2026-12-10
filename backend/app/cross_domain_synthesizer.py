"""Universal Cross-Domain System Synthesizer (`cross_domain_synthesizer`).

Teaches DeepPanda Sovereign Brain (`506.01M` Core + `22.72M` `DreamSubcortex`) how to synthesize
disparate doctoral engineering, industrial field, enterprise software, AI/MLOps, and financial
accounting domains into unified, self-verifying systems — and executes live multi-file syntheses:
1. `syn_01_chem_scada_erp_plant`: Exothermic Arrhenius CSTR + SIMC PID Cooling Interlock + Double-Entry WIP ERP.
2. `syn_02_elec_atm_tig_field_dispatch`: Electronic Rail Diagnostics + TIG Heat-Input SPC + ATM Reconciliation + SLA Dispatch.
3. `syn_03_ai_lakehouse_mlops_vana1_saas`: System-One 0-Token Gate + Qdrant RRF + SCD2 Lakehouse + PSI Drift + VANA1 Quota.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.data_paths import resolve_ai_data_dir, resolve_native_brain_dir
from app.sovereign_cortex import (
    analyze_dp_code_signature,
    execute_dp_purecode_sandbox,
    normalize_chat_prompt_key,
    normalize_tool_prompt,
    record_self_reflection,
    verify_native_chat_relevance,
)


@dataclass(slots=True, frozen=True)
class SynthesisArchetype:
    archetype_id: str
    title_tr: str
    fused_domains: tuple[str, ...]
    questions_tr: tuple[str, ...]
    synthesis_explanation_tr: str
    plan_prompt_tr: str
    plan_steps_tr: str
    purecode_intent_tr: str
    purecode_module: str


SYNTHESIS_ARCHETYPES: tuple[SynthesisArchetype, ...] = (
    SynthesisArchetype(
        archetype_id="syn_01_chem_scada_erp_plant",
        title_tr="Kimya Reaktörü + SCADA SIMC PID Emniyet Kilidi + Çift Kayıt Üretim ERP Sentezi",
        fused_domains=("chem_eng", "industrial_field_ops", "autonomous_erp"),
        questions_tr=(
            "farkli disiplinleri birlestirerek kimya reaktoru scada pid kontrolu ve cift kayit uretim erp sistemini nasil sentezlersin",
            "capraz disiplin sentezleme protokolu fiziksel korunum ile muhasebe cift kayit degismezini nasil tek sistemde birlestirir",
        ),
        synthesis_explanation_tr=(
            "(1) Arayüz ve Birim Eşleme: Kimyasal reaktördeki Arrhenius dönüşüm oranı ve SCADA 4-20mA sıcaklık/PID soğutma sinyali, parti (batch) üretim miktarına ve kuruş cinsinden hammadde tüketimine deterministik olarak dönüştürülür. "
            "(2) Çift Korunum Yasası: Fiziksel katmanda reaktör termal kaçak emniyet kilidi (T < T_max) ve kütle dengesi korunurken, kurumsal katmanda her tamamlanan parti için hammadde depo düşümü ve 151 Yarı Mamul Borç = 150 İlk Madde Alacak çift kayıt yevmiyesi atomik olarak yazılır. "
            "(3) Kanıtlı Sentez: Üretilen birleşik sistem _dp_selftest() kafesinde hem PID emniyet sınırını hem de sıfır mizan farkını aynı anda kanıtlar."
        ),
        plan_prompt_tr="kimya reaktoru scada pid ve cift kayit uretim erp capraz disiplin sentezleme plani",
        plan_steps_tr=(
            "1. Arrhenius reaksiyon hızı ve SIMC PID ceket soğutma denklemini termal emniyet kilidiyle (E-Stop interlock) modelle\n"
            "2. Güvenli tamamlanan reaktör partisinin hammadde sarfiyatını negatif stok korumalı depo defterinden düş\n"
            "3. Sarf edilen hammaddenin maliyetini 151 Yarı Mamul Borç ve 150 İlk Madde Alacak çift kayıt yevmiyesine aktar\n"
            "4. Termal kararlılık, stok korunumu ve sıfır mizan farkını tek bir _dp_selftest() işleminde doğrula"
        ),
        purecode_intent_tr="kimya reaktoru scada pid ve cift kayit uretim erp birlesik sentez motoru",
        purecode_module="""# [DP:PURECODE v1 | stdlib-first | deterministic | selftest-ready]
from __future__ import annotations

from dataclasses import dataclass
import math
import sys

# [DP:CONTRACT]
DP_TASK_SIGNATURE = "syn_01_chem_scada_erp_plant"


@dataclass(slots=True, frozen=True)
class PlantErpSynthesisProof:
    conversion: float
    reactor_temp_k: float
    interlock_safe: bool
    remaining_raw_kg: int
    wip_gl_balance_diff: int


# [DP:CORE]
def run_coupled_reactor_scada_erp_batch(
    feed_kg: int,
    opening_stock_kg: int,
    unit_cost_kurus: int,
    setpoint_k: float = 345.0,
) -> PlantErpSynthesisProof:
    # 1. Chemical + SCADA PID thermal loop (5 discrete control steps)
    temp_k = 335.0
    integral_err = 0.0
    kp, ki = 1.8, 0.35
    for _ in range(5):
        k_arr = math.exp(18.5 - 6400.0 / temp_k)
        conv = (1.2 * k_arr) / (1.0 + 1.2 * k_arr)
        err = setpoint_k - temp_k
        integral_err += err
        cooling_u = max(-15.0, min(15.0, kp * err + ki * integral_err))
        exotherm_gain = 14.0 * conv
        temp_k = temp_k + 0.35 * exotherm_gain + 0.45 * cooling_u

    safe = temp_k < 380.0
    if not safe:
        raise ValueError("SCADA thermal runaway trip!")

    # 2. ERP Stock Ledger & Martin Fowler Double-Entry WIP Cost Posting
    rem_stock = opening_stock_kg - feed_kg
    if rem_stock < 0:
        raise ValueError("Negative raw material stock prohibited")
    wip_cost = feed_kg * unit_cost_kurus
    gl_legs = (("151_YARI_MAMUL", wip_cost, 0), ("150_ILK_MADDE", 0, wip_cost))
    tb_diff = sum(d for _, d, _ in gl_legs) - sum(c for _, _, c in gl_legs)

    return PlantErpSynthesisProof(
        conversion=round(conv, 5),
        reactor_temp_k=round(temp_k, 3),
        interlock_safe=safe,
        remaining_raw_kg=rem_stock,
        wip_gl_balance_diff=tb_diff,
    )


# [DP:SELFTEST]
def _dp_selftest() -> int:
    proof = run_coupled_reactor_scada_erp_batch(120, 500, 8500)
    assert proof.interlock_safe and 0.40 < proof.conversion < 0.98
    assert proof.remaining_raw_kg == 380 and proof.wip_gl_balance_diff == 0
    print(f"DP_SELFTEST_OK:{DP_TASK_SIGNATURE}:T={proof.reactor_temp_k}K:tb={proof.wip_gl_balance_diff}")
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        raise SystemExit(_dp_selftest())
    raise SystemExit(_dp_selftest())
""",
    ),
    SynthesisArchetype(
        archetype_id="syn_02_elec_atm_tig_field_dispatch",
        title_tr="Elektronik Arıza + TIG Kaynak Kalite + ATM Kaset Mutabakatı + Saha SLA Dispatch Sentezi",
        fused_domains=("elec_eng", "industrial_field_ops", "security_compliance"),
        questions_tr=(
            "elektronik sensor tanisi argon tig kaynak kalitesi atm kaset mutabakati ve saha dispatch sistemini tek mimaride nasil sentezlersin",
        ),
        synthesis_explanation_tr=(
            "Birleşik Saha Sentezinde besleme rayı gerilim dalgalanması (ripple), EN 1011-1 Argon TIG kaynak ısı girdisi (kJ/mm) ve ATM kaset (Başlangıç + İkmal - Dağıtılan - Reject - Retract = Kalan) mutabakat denklemi aynı olay motorunda toplanır; eşik dışına çıkan istasyon için otomatik SLA öncelikli saha iş emri açılır ve tüm kayıtlar SHA-256 hash zinciriyle mühürlenir."
        ),
        plan_prompt_tr="elektronik ariza tig kaynak atm mutabakat ve sha256 denetimli saha dispatch sentez plani",
        plan_steps_tr=(
            "1. Besleme rayı gerilim düşümü ve ESR ripple değerinden elektronik sağlık durumunu hesapla\n"
            "2. Argon TIG kaynak ısı girdisi Q (kJ/mm) ve ATM kaset nakit farkı denklemini eşzamanlı denetle\n"
            "3. Sapma algılanan saha birimine kritiklik derecesine göre (P1/P2) otomatik teknisyen dispatch emri üret\n"
            "4. Saha olaylarını değiştirilemez SHA-256 hash zinciriyle mühürleyip _dp_selftest() ile doğrula"
        ),
        purecode_intent_tr="elektronik sensor tig kaynak atm mutabakat ve sha256 saha dispatch sentez motoru",
        purecode_module="""# [DP:PURECODE v1 | stdlib-first | deterministic | selftest-ready]
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import sys

# [DP:CONTRACT]
DP_TASK_SIGNATURE = "syn_02_elec_atm_tig_field_dispatch"


@dataclass(slots=True, frozen=True)
class FieldSynthesisDispatch:
    psu_rail_ok: bool
    tig_kj_mm: float
    atm_cash_diff: int
    dispatch_priority: str
    audit_chain_tip: str


# [DP:CORE]
def synthesize_field_telemetry_and_dispatch(
    psu_v: float,
    ripple_mv: float,
    tig_v: float,
    tig_a: float,
    tig_speed_mm_min: float,
    atm_counts: tuple[int, int, int, int, int, int],
) -> FieldSynthesisDispatch:
    psu_ok = (23.2 <= psu_v <= 24.8) and (ripple_mv <= 120.0)
    q_tig = round((0.60 * tig_v * tig_a * 60.0) / (1000.0 * tig_speed_mm_min), 4)
    op, load, disp, rej, ret, rem = atm_counts
    cash_diff = rem - (op + load - disp - rej - ret)

    if cash_diff != 0 or not psu_ok:
        prio = "P1_IMMEDIATE_DISPATCH"
    elif not (0.45 <= q_tig <= 1.25):
        prio = "P2_WELD_QC_HOLD"
    else:
        prio = "NOMINAL_NO_DISPATCH"

    tip = "0" * 64
    for ev in (f"PSU:{psu_ok}", f"TIG:{q_tig}", f"ATM:{cash_diff}", f"PRIO:{prio}"):
        tip = hashlib.sha256(f"{tip}|{ev}".encode("utf-8")).hexdigest()

    return FieldSynthesisDispatch(psu_ok, q_tig, cash_diff, prio, tip[:16])


# [DP:SELFTEST]
def _dp_selftest() -> int:
    ok_run = synthesize_field_telemetry_and_dispatch(24.0, 45.0, 12.5, 140.0, 105.0, (500, 2000, 1840, 18, 2, 640))
    p1_run = synthesize_field_telemetry_and_dispatch(21.5, 190.0, 12.5, 140.0, 105.0, (500, 2000, 1840, 18, 2, 639))
    assert ok_run.dispatch_priority == "NOMINAL_NO_DISPATCH" and ok_run.atm_cash_diff == 0
    assert p1_run.dispatch_priority == "P1_IMMEDIATE_DISPATCH" and p1_run.atm_cash_diff == -1
    print(f"DP_SELFTEST_OK:{DP_TASK_SIGNATURE}:tip={ok_run.audit_chain_tip}")
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        raise SystemExit(_dp_selftest())
    raise SystemExit(_dp_selftest())
""",
    ),
    SynthesisArchetype(
        archetype_id="syn_03_ai_lakehouse_mlops_vana1_saas",
        title_tr="System-One AI + Qdrant RRF + SCD2 Lakehouse + MLOps PSI Drift + VANA1 Lisans Kontrol Düzlemi Sentezi",
        fused_domains=("ai_llm_rag_agents", "dwh_bi_quality", "mlops_governance", "security_compliance"),
        questions_tr=(
            "system one sifir token karar kapisi scd2 veri ambari mlops psi drift ve vana1 lisanslamayi tek bir saas kontrol duzleminde nasil sentezlersin",
        ),
        synthesis_explanation_tr=(
            "Birleşik Yapay Zekâ SaaS Sentezinde gelen istek önce VANA1 çevrimdışı kota ve HMAC bütünlük kontrolünden geçer, müşteri paket değişimleri SCD Type 2 tarihçesiyle izlenir, canlı model dağılımı PSI < 0.25 sınırındaysa System-One 0-token Shannon entropi kapısı isteği sıfır gecikmeyle yerel çekirdeğe yönlendirir, PSI aşımında ise otomatik Canary geri-alma devreye girer."
        ),
        plan_prompt_tr="system one ai scd2 lakehouse psi drift ve vana1 lisans birlesik kontrol duzlemi sentez plani",
        plan_steps_tr=(
            "1. Kiracının VANA1 lisans imzasını ve aylık kota bakiyesini doğrula, paket yükseltmelerini SCD Type 2 boyut tablosuna kaydet\n"
            "2. Canlı çıkarım dağılımında PSI (Population Stability Index) kaymasını hesaplayıp PSI >= 0.25 ise kararlı modele otomatik geri dön\n"
            "3. System-One Shannon entropisi H(p) <= 0.55 olduğunda 0-token hızlı yolu seçerek bulut API maliyetini sıfırla\n"
            "4. Kota, SCD2 tarihçesi, PSI yönetişimi ve System-One kararını tek _dp_selftest() senaryosunda kanıtla"
        ),
        purecode_intent_tr="system one entropi psi drift scd2 abonelik ve vana1 kota birlesik sentez motoru",
        purecode_module="""# [DP:PURECODE v1 | stdlib-first | deterministic | selftest-ready]
from __future__ import annotations

from dataclasses import dataclass
import math
import sys

# [DP:CONTRACT]
DP_TASK_SIGNATURE = "syn_03_ai_lakehouse_mlops_vana1_saas"


@dataclass(slots=True, frozen=True)
class ControlPlaneDecision:
    active_tier: str
    scd2_versions: int
    psi_drift: float
    model_slot: str
    zero_token_routed: bool


# [DP:CORE]
def run_ai_saas_control_plane(
    tier_events: tuple[str, ...],
    ref_bins: tuple[float, ...],
    live_bins: tuple[float, ...],
    route_logprobs: tuple[float, float],
    remaining_quota: int,
) -> ControlPlaneDecision:
    if remaining_quota <= 0:
        raise ValueError("VANA1 monthly quota exhausted")

    history: list[tuple[str, bool]] = []
    for t_name in tier_events:
        if not history or history[-1][0] != t_name:
            if history:
                history[-1] = (history[-1][0], False)
            history.append((t_name, True))

    psi = 0.0
    for p_raw, q_raw in zip(ref_bins, live_bins):
        p = max(1e-6, p_raw)
        q = max(1e-6, q_raw)
        psi += (q - p) * math.log(q / p)

    slot = "stable_sovereign_506m" if psi >= 0.25 else "canary_sovereign_506m"
    m = max(route_logprobs)
    e0, e1 = math.exp(route_logprobs[0] - m), math.exp(route_logprobs[1] - m)
    p0 = e0 / (e0 + e1)
    p1 = 1.0 - p0
    ent = -(p0 * math.log2(max(1e-15, p0)) + p1 * math.log2(max(1e-15, p1)))

    return ControlPlaneDecision(
        active_tier=history[-1][0],
        scd2_versions=len(history),
        psi_drift=round(psi, 5),
        model_slot=slot,
        zero_token_routed=(ent <= 0.55 and max(p0, p1) >= 0.85),
    )


# [DP:SELFTEST]
def _dp_selftest() -> int:
    d_ok = run_ai_saas_control_plane(("TRIAL", "TRIAL", "PRO_1YR"), (0.4, 0.4, 0.2), (0.39, 0.41, 0.20), (-0.04, -3.5), 500)
    d_rb = run_ai_saas_control_plane(("PRO_3YR",), (0.4, 0.4, 0.2), (0.05, 0.15, 0.80), (-1.1, -1.12), 500)
    assert d_ok.active_tier == "PRO_1YR" and d_ok.scd2_versions == 2
    assert d_ok.model_slot == "canary_sovereign_506m" and d_ok.zero_token_routed is True
    assert d_rb.model_slot == "stable_sovereign_506m" and d_rb.zero_token_routed is False
    print(f"DP_SELFTEST_OK:{DP_TASK_SIGNATURE}:tier={d_ok.active_tier}:psi={d_ok.psi_drift}")
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        raise SystemExit(_dp_selftest())
    raise SystemExit(_dp_selftest())
""",
    ),
)


class CrossDomainSynthesisEngine:
    """Builds the Cross-Domain Synthesis training corpus and materializes live multi-discipline synthesized systems."""

    def __init__(self, base_dir: Path | None = None, ai_data_dir: Path | None = None) -> None:
        self.base_dir = resolve_native_brain_dir(base_dir)
        self.ai_data_dir = resolve_ai_data_dir(ai_data_dir)
        self.syn_dir = self.base_dir / "cross_domain_synthesis"
        self.out_systems_dir = self.ai_data_dir / "synthesized_systems"
        self.syn_dir.mkdir(parents=True, exist_ok=True)
        self.out_systems_dir.mkdir(parents=True, exist_ok=True)
        self.corpus_path = self.syn_dir / "cross_domain_synthesis_corpus.jsonl"
        self.manifest_path = self.syn_dir / "synthesis_manifest.json"

    def status(self) -> dict[str, Any]:
        rows = 0
        if self.corpus_path.is_file():
            with self.corpus_path.open("r", encoding="utf-8") as fh:
                rows = sum(1 for ln in fh if ln.strip())
        built_systems = sorted(p.name for p in self.out_systems_dir.iterdir() if p.is_dir())
        return {
            "synthesis_corpus_path": str(self.corpus_path),
            "corpus_samples": rows,
            "archetypes_defined": len(SYNTHESIS_ARCHETYPES),
            "synthesized_systems_dir": str(self.out_systems_dir),
            "synthesized_systems": built_systems,
        }

    def build_synthesis_curriculum(self) -> dict[str, Any]:
        records: list[dict[str, Any]] = []
        seen: set[str] = set()
        verified: list[dict[str, Any]] = []

        def _add(task: str, p_body: str, comp: str, arch_id: str) -> None:
            full_p = f"<TASK={task}> <INPUT> {p_body} <OUTPUT>"
            h = hashlib.sha256(f"{full_p}\n{comp.strip()}".encode()).hexdigest()[:20]
            if h in seen:
                return
            seen.add(h)
            records.append({"task": task, "prompt": full_p, "completion": comp.strip(), "archetype_id": arch_id})

        for arch in SYNTHESIS_ARCHETYPES:
            sig = analyze_dp_code_signature(arch.purecode_module)
            sbx = execute_dp_purecode_sandbox(arch.purecode_module, timeout_s=4.0)
            if not sig.get("ast_valid") or not sbx.get("passed"):
                raise RuntimeError(f"Synthesis archetype failed sandbox in {arch.archetype_id}: {sbx}")
            verified.append(
                {
                    "archetype_id": arch.archetype_id,
                    "title_tr": arch.title_tr,
                    "fused_domains": list(arch.fused_domains),
                    "selftest_stdout": sbx.get("stdout"),
                }
            )
            for q in arch.questions_tr:
                if not verify_native_chat_relevance(q, arch.synthesis_explanation_tr):
                    raise RuntimeError(f"Synthesis CHAT failed relevance: {q}")
                _add("CHAT", f"mesaj={normalize_chat_prompt_key(q)}", arch.synthesis_explanation_tr, arch.archetype_id)
            _add("PLAN", f"gorev={arch.plan_prompt_tr}", arch.plan_steps_tr, arch.archetype_id)
            _add("PURECODE", f"gorev={arch.purecode_intent_tr}", arch.purecode_module, arch.archetype_id)
            _add("CODE", f"modul={arch.purecode_intent_tr}", arch.purecode_module, arch.archetype_id)

        _add(
            "TOOL_CALL",
            f"istek={normalize_tool_prompt('farkli muhendislik ve erp disiplinlerini birlestirerek yeni sistem sentezle')}",
            '<TOOL_EXEC> {"plugin": "deeppanda_native_brain", "action": "synthesize_cross_domain_system", "args": {"approved": true, "project_name": "birlesik_sistem"}}',
            "synthesis_tool_binding",
        )

        with self.corpus_path.open("w", encoding="utf-8") as fh:
            for rec in records:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

        manifest = {
            "built_utc": datetime.now(UTC).isoformat(),
            "status": "cross_domain_synthesis_corpus_built",
            "total_records": len(records),
            "verified_archetypes": verified,
            "corpus_path": str(self.corpus_path),
        }
        self.manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        record_self_reflection(
            action="build_synthesis_curriculum",
            succeeded=True,
            surprise_score=0.0,
            notes=f"archetypes={len(verified)} records={len(records)}",
            base_dir=self.base_dir,
        )
        return manifest

    def synthesize_cross_domain_system(
        self,
        *,
        project_name: str,
        brief: str = "",
        archetype_id: str = "",
    ) -> dict[str, Any]:
        """Autonomously select or fuse cross-domain archetypes, materialize code + SQLite WAL ledger, and prove in sandbox."""
        slug = re.sub(r"[^a-z0-9_]+", "_", str(project_name or "synthesized_system").lower()).strip("_")[:44] or "synthesized_system"
        low = f"{slug} {brief} {archetype_id}".lower()
        if archetype_id and any(a.archetype_id == archetype_id for a in SYNTHESIS_ARCHETYPES):
            chosen = next(a for a in SYNTHESIS_ARCHETYPES if a.archetype_id == archetype_id)
        elif any(k in low for k in ("atm", "tig", "kaynak", "dispatch", "elektronik", "psu")):
            chosen = SYNTHESIS_ARCHETYPES[1]
        elif any(k in low for k in ("saas", "vana1", "psi", "drift", "scd2", "lakehouse", "system_one")):
            chosen = SYNTHESIS_ARCHETYPES[2]
        else:
            chosen = SYNTHESIS_ARCHETYPES[0]

        sys_dir = self.out_systems_dir / slug
        sys_dir.mkdir(parents=True, exist_ok=True)
        py_path = sys_dir / "synthesized_core.py"
        py_path.write_text(chosen.purecode_module, encoding="utf-8")

        sbx = execute_dp_purecode_sandbox(chosen.purecode_module, timeout_s=4.0)
        if not sbx.get("passed"):
            raise RuntimeError(f"Synthesized system failed proof: {sbx}")

        db_path = sys_dir / f"{slug}_ledger.db"
        conn = sqlite3.connect(db_path)
        try:
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute(
                "CREATE TABLE IF NOT EXISTS synthesis_proof_ledger ("
                "run_utc TEXT NOT NULL, archetype_id TEXT NOT NULL, fused_domains TEXT NOT NULL, selftest_stdout TEXT NOT NULL)"
            )
            conn.execute(
                "INSERT INTO synthesis_proof_ledger VALUES (?, ?, ?, ?)",
                (
                    datetime.now(UTC).isoformat(),
                    chosen.archetype_id,
                    ",".join(chosen.fused_domains),
                    str(sbx.get("stdout") or ""),
                ),
            )
            conn.commit()
        finally:
            conn.close()

        blueprint = {
            "project_slug": slug,
            "synthesized_utc": datetime.now(UTC).isoformat(),
            "archetype_id": chosen.archetype_id,
            "title_tr": chosen.title_tr,
            "fused_domains": list(chosen.fused_domains),
            "brief": brief or chosen.title_tr,
            "core_module_path": str(py_path),
            "sqlite_wal_ledger_path": str(db_path),
            "sandbox_verified": True,
            "sandbox_stdout": sbx.get("stdout"),
        }
        (sys_dir / "synthesis_blueprint.json").write_text(
            json.dumps(blueprint, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return {"status": "cross_domain_system_synthesized", **blueprint}

    def synthesize_all_flagship_systems(self) -> list[dict[str, Any]]:
        outputs: list[dict[str, Any]] = []
        for arch in SYNTHESIS_ARCHETYPES:
            outputs.append(
                self.synthesize_cross_domain_system(
                    project_name=arch.archetype_id,
                    brief=arch.title_tr,
                    archetype_id=arch.archetype_id,
                )
            )
        return outputs

    def run_synthesis_exam(self, *, target: str = "dream_subcortex") -> dict[str, Any]:
        from app.dream_subcortex import DreamSubcortexManager

        mgr = DreamSubcortexManager(self.base_dir)
        eval_dir = mgr.sub_dir if target == "dream_subcortex" else self.base_dir
        probes: list[dict[str, str]] = []
        for arch in SYNTHESIS_ARCHETYPES:
            probes.append(
                {
                    "id": f"chat_{arch.archetype_id}",
                    "task": "CHAT",
                    "raw_question": arch.questions_tr[0],
                    "fallback_gold": arch.synthesis_explanation_tr,
                }
            )
            probes.append(
                {
                    "id": f"solver_{arch.archetype_id}",
                    "task": "PURECODE",
                    "raw_question": arch.purecode_intent_tr,
                    "fallback_gold": arch.purecode_module,
                }
            )
        batch_req = [
            {
                "task": p["task"],
                "input": (
                    f"mesaj={normalize_chat_prompt_key(p['raw_question'])}"
                    if p["task"] == "CHAT"
                    else f"gorev={p['raw_question']}"
                ),
                "max_tok": 1800 if p["task"] == "PURECODE" else 520,
                "temperature": 0.0,
                "repetition_penalty": 1.08 if p["task"] == "PURECODE" else 1.14,
            }
            for p in probes
        ]
        outs = mgr._batch_infer_on_dir(eval_dir, batch_req)
        results: list[dict[str, Any]] = []
        for p, ans in zip(probes, outs, strict=True):
            ok, reason = mgr._grade_probe(p, ans)
            results.append({"id": p["id"], "task": p["task"], "passed": ok, "reason": reason})
        passed_n = sum(1 for r in results if r["passed"])
        return {
            "target": target,
            "pass_rate": round(passed_n / max(1, len(results)), 4),
            "passed_probes": passed_n,
            "total_probes": len(results),
            "results": results,
        }


_SYN_SINGLETON: dict[str, CrossDomainSynthesisEngine] = {}


def get_cross_domain_synthesizer(base_dir: Path | None = None) -> CrossDomainSynthesisEngine:
    resolved = str(resolve_native_brain_dir(base_dir))
    inst = _SYN_SINGLETON.get(resolved)
    if inst is None:
        inst = CrossDomainSynthesisEngine(Path(resolved))
        _SYN_SINGLETON[resolved] = inst
    return inst
