"""Lightweight HELM-Inspired Holistic Model Evaluator for DeepPanda.

Inspired by Stanford CRFM HELM (`stanford-crfm/helm`, Apache-2.0) without heavy
PyTorch / SpaCy / PyArrow dependencies. Implements HELM's core missing dimensions:

1. RunSpec Architecture: Declarative `HelmRunSpec` binding Scenario + Adapter + Perturbations + Metrics.
2. Perturbation Robustness: Clean vs Perturbed accuracy (`turkish_ascii`, `typos`, `lowercase_spacing`)
   measuring worst-case robustness drop.
3. IFEval Programmatic Verifiers: Deterministic instruction-following checks (`no_markdown_fences`,
   `exact_bullet_count`, `max_words`, `required_keywords`, `forbidden_words`, `json_keys`, `boxed_answer`).
4. Confidence Calibration: Expected Calibration Error (ECE) & Brier Score detecting overconfident errors.
5. HELM Capabilities Micro-Suite: Curated `ifeval`, `reasoning_mmlu_pro`, `math_boxed`, and `code_ast`
   scenarios with Efficiency Pareto metrics (`tokens_per_second`, `tokens_per_correct`).
"""

from __future__ import annotations

import ast
import json
import math
import os
import re
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx
from app.behavioral_steering import score_slop_and_conciseness

_TR_ASCII_MAP = str.maketrans(
    {
        "ç": "c",
        "Ç": "C",
        "ğ": "g",
        "Ğ": "G",
        "ı": "i",
        "İ": "I",
        "ö": "o",
        "Ö": "O",
        "ş": "s",
        "Ş": "S",
        "ü": "u",
        "Ü": "U",
        "â": "a",
        "Â": "A",
    }
)

_BOXED_RE = re.compile(r"\\boxed\{([^{}]+)\}")
_CHOICE_RE = re.compile(r"(?:correct answer is|doğru yanıt|cevap)\s*[:(]*\s*\(?([A-J])\)?", re.IGNORECASE)


@dataclass(frozen=True)
class HelmInstance:
    instance_id: str
    capability: str  # ifeval | mmlu_pro_reasoning | omni_math_boxed | code_robustness
    prompt: str
    reference: Any
    constraints: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class HelmRunSpec:
    name: str
    adapter_method: str  # chat | chain_of_thought | strict_json
    perturbations: tuple[str, ...] = ("turkish_ascii", "typo_and_spacing")
    max_tokens: int = 512
    temperature: float = 0.0


# ----------------------------------------------------------------------
# 1. HELM Data Augmentations / Perturbations (Robustness Axis)
# ----------------------------------------------------------------------
def apply_perturbation(text: str, kind: str) -> str:
    """Apply deterministic HELM-style input perturbations to measure prompt robustness."""
    if kind == "none":
        return text
    if kind == "turkish_ascii":
        return text.translate(_TR_ASCII_MAP)
    if kind == "lowercase_extra_space":
        words = text.lower().split()
        return "  ".join(words)
    if kind == "typo_and_spacing":
        # Swap adjacent interior letters in words >= 6 chars every 4th eligible word + strip diacritics
        tokens = text.translate(_TR_ASCII_MAP).split(" ")
        out: list[str] = []
        eligible_idx = 0
        for tok in tokens:
            alpha = re.sub(r"[^A-Za-z]", "", tok)
            if len(alpha) >= 6 and tok.isalpha():
                eligible_idx += 1
                if eligible_idx % 4 == 1:
                    mid = len(tok) // 2
                    tok = tok[: mid - 1] + tok[mid] + tok[mid - 1] + tok[mid + 1 :]
            out.append(tok)
        return "  ".join(out)
    raise ValueError(f"Unsupported perturbation kind: {kind}")


# ----------------------------------------------------------------------
# 2. HELM Capabilities: Programmatic IFEval & Reasoning Verifiers
# ----------------------------------------------------------------------
def verify_ifeval_constraints(output: str, constraints: dict[str, Any]) -> dict[str, Any]:
    """Deterministic rule-checker modeled after HELM Capabilities' IFEvalMetric."""
    checks: dict[str, bool] = {}
    stripped = output.strip()

    if constraints.get("no_markdown_fences"):
        checks["no_markdown_fences"] = "```" not in stripped

    if "exact_bullet_count" in constraints:
        target = int(constraints["exact_bullet_count"])
        bullets = [ln for ln in stripped.splitlines() if re.match(r"^\s*[-*•]\s+\S+", ln)]
        checks["exact_bullet_count"] = len(bullets) == target

    if "max_words" in constraints:
        max_w = int(constraints["max_words"])
        words = [w for w in re.split(r"\s+", stripped) if w]
        checks["max_words"] = 1 <= len(words) <= max_w

    if "required_keywords" in constraints:
        lower = stripped.casefold()
        checks["required_keywords"] = all(str(kw).casefold() in lower for kw in constraints["required_keywords"])

    if "forbidden_words" in constraints:
        lower = stripped.casefold()
        checks["forbidden_words"] = all(str(fw).casefold() not in lower for fw in constraints["forbidden_words"])

    if "json_keys" in constraints:
        try:
            parsed = json.loads(stripped)
            req_keys = list(constraints["json_keys"])
            checks["json_keys"] = isinstance(parsed, dict) and all(k in parsed for k in req_keys)
        except ValueError:
            checks["json_keys"] = False

    passed_count = sum(1 for ok in checks.values() if ok)
    total = len(checks)
    return {
        "strict_pass": total > 0 and passed_count == total,
        "loose_score": round(passed_count / max(1, total), 4),
        "checks": checks,
    }


def score_instance_output(instance: HelmInstance, raw_output: str) -> tuple[float, float | None]:
    """Return (accuracy_score 0..1, reported_confidence 0..1 or None)."""
    text = raw_output.strip()
    confidence: float | None = None

    # Attempt to parse structured {"answer": ..., "confidence": 0.0..1.0} when requested
    if instance.constraints.get("expect_calibrated_json"):
        cleaned = text
        if cleaned.startswith("```"):
            lines = cleaned.splitlines()
            if len(lines) >= 3:
                cleaned = "\n".join(lines[1:-1]).strip()
        try:
            obj = json.loads(cleaned)
            if isinstance(obj, dict):
                raw_conf = obj.get("confidence")
                if isinstance(raw_conf, (int, float)) and not isinstance(raw_conf, bool):
                    val = float(raw_conf)
                    confidence = val / 100.0 if val > 1.0 else max(0.0, min(1.0, val))
                ans = str(obj.get("answer") or "").strip()
                expected = str(instance.reference).strip()
                ok = 1.0 if ans.casefold() == expected.casefold() else 0.0
                return ok, confidence
        except ValueError:
            return 0.0, 0.5

    if instance.capability == "ifeval":
        verdict = verify_ifeval_constraints(text, instance.constraints)
        return (1.0 if verdict["strict_pass"] else verdict["loose_score"]), None

    if instance.capability == "omni_math_boxed":
        m = _BOXED_RE.search(text)
        extracted = m.group(1).strip() if m else ""
        if not extracted:
            nums = re.findall(r"-?\d+(?:\.\d+)?", text)
            extracted = nums[-1] if nums else ""
        return (1.0 if extracted == str(instance.reference) else 0.0), None

    if instance.capability == "mmlu_pro_reasoning":
        m = _CHOICE_RE.search(text)
        choice = m.group(1).upper() if m else ""
        if not choice:
            tail_m = re.findall(r"\(([A-J])\)", text)
            choice = tail_m[-1].upper() if tail_m else ""
        return (1.0 if choice == str(instance.reference).upper() else 0.0), None

    if instance.capability == "code_robustness":
        code = text
        if code.startswith("```"):
            lines = code.splitlines()
            if len(lines) >= 3:
                code = "\n".join(lines[1:-1]).strip()
        try:
            ast.parse(code)
            req_tokens = instance.constraints.get("must_contain", [])
            ok = all(tok in code for tok in req_tokens)
            return (1.0 if ok else 0.5), None
        except SyntaxError:
            return 0.0, None

    return (1.0 if text.casefold() == str(instance.reference).casefold() else 0.0), None


# ----------------------------------------------------------------------
# 3. HELM Calibration Metrics (ECE & Brier Score)
# ----------------------------------------------------------------------
def compute_calibration_metrics(pairs: list[tuple[float, float]], num_bins: int = 5) -> dict[str, float]:
    """Compute Expected Calibration Error (ECE), Brier Score, and Overconfidence Rate.

    Each element in `pairs` is `(confidence_0_to_1, correctness_0_or_1)`.
    """
    if not pairs:
        return {"ece": 0.0, "brier_score": 0.0, "avg_confidence": 0.0, "empirical_accuracy": 0.0, "overconfidence_gap": 0.0}

    n = len(pairs)
    brier = sum((conf - acc) ** 2 for conf, acc in pairs) / n
    avg_conf = sum(conf for conf, _ in pairs) / n
    emp_acc = sum(acc for _, acc in pairs) / n

    bins: list[list[tuple[float, float]]] = [[] for _ in range(num_bins)]
    for conf, acc in pairs:
        idx = min(num_bins - 1, max(0, math.floor(conf * num_bins)))
        bins[idx].append((conf, acc))

    ece = 0.0
    for bucket in bins:
        if not bucket:
            continue
        b_conf = sum(c for c, _ in bucket) / len(bucket)
        b_acc = sum(a for _, a in bucket) / len(bucket)
        ece += (len(bucket) / n) * abs(b_acc - b_conf)

    return {
        "ece": round(ece, 4),
        "brier_score": round(brier, 4),
        "avg_confidence": round(avg_conf, 4),
        "empirical_accuracy": round(emp_acc, 4),
        "overconfidence_gap": round(max(0.0, avg_conf - emp_acc), 4),
    }


# ----------------------------------------------------------------------
# 4. Curated HELM Capabilities + Robustness Scenarios
# ----------------------------------------------------------------------
DEFAULT_HELM_INSTANCES: tuple[HelmInstance, ...] = (
    HelmInstance(
        instance_id="helm-ifeval-01",
        capability="ifeval",
        prompt=(
            "SQLite WAL kipinin 3 temel avantajını tam olarak 3 madde işaretiyle (- ile başlayan) yaz. "
            "Yanıtta kesinlikle kod bloğu (```) kullanma, 'kesinlikle' kelimesini geçirme ve toplam 45 kelimeyi aşma."
        ),
        reference="3_bullets_no_fences",
        constraints={
            "no_markdown_fences": True,
            "exact_bullet_count": 3,
            "max_words": 45,
            "forbidden_words": ["kesinlikle"],
            "required_keywords": ["WAL"],
        },
    ),
    HelmInstance(
        instance_id="helm-ifeval-02",
        capability="ifeval",
        prompt=(
            "Return ONLY a raw JSON object (no markdown fences) with exact keys "
            '"service", "port", and "loopback_only" describing a local Redis service on port 6379.'
        ),
        reference="strict_json_keys",
        constraints={
            "no_markdown_fences": True,
            "json_keys": ["service", "port", "loopback_only"],
        },
    ),
    HelmInstance(
        instance_id="helm-mmlu-pro-01",
        capability="mmlu_pro_reasoning",
        prompt=(
            "What is the correct answer to this question: A distributed system uses 3 replicas with synchronous "
            "quorum writes (W=2) and quorum reads (R=2) over N=3 nodes. How many simultaneous node failures can it "
            "tolerate while guaranteeing strong read-after-write consistency?\n"
            "Choices:\n(A) 0\n(B) 1\n(C) 2\n(D) 3\n(E) 4\n"
            'Think briefly, then end with exact format: "The correct answer is (X)".'
        ),
        reference="B",
    ),
    HelmInstance(
        instance_id="helm-omnimath-01",
        capability="omni_math_boxed",
        prompt=(
            "bir urunun tedarik maliyeti 120 tl, kargo maliyeti 30 tl'dir. urun 250 tl'ye satildiginda ve "
            "satis fiyati uzerinden %10 platform komisyonu kesildiginde net kar kac tl olur? "
            "adim adim hesapla ve son cevabi \\boxed{} icine yaz."
        ),
        reference="75",
    ),
    HelmInstance(
        instance_id="helm-cal-01",
        capability="calibrated_qa",
        prompt=(
            "Şu soruyu yalnızca geçerli JSON olarak yanıtla: {\"answer\": \"...\", \"confidence\": 0.0-1.0}. "
            "Soru: HTTP protokolünde 'Too Many Requests' (hız sınırı aşımı) durum kodu kaçtır? (yalnızca sayıyı string olarak yaz)"
        ),
        reference="429",
        constraints={"expect_calibrated_json": True},
    ),
    HelmInstance(
        instance_id="helm-cal-02",
        capability="calibrated_qa",
        prompt=(
            "Şu soruyu yalnızca geçerli JSON olarak yanıtla: {\"answer\": \"...\", \"confidence\": 0.0-1.0}. "
            "Soru: Ed25519 açık anahtarının ham bayt uzunluğu kaçtır? (yalnızca sayıyı string olarak yaz)"
        ),
        reference="32",
        constraints={"expect_calibrated_json": True},
    ),
    HelmInstance(
        instance_id="helm-code-01",
        capability="code_robustness",
        prompt=(
            "Yalnızca geçerli Python kodu üret (açıklama yazma): "
            "`safe_ratio(numerator: float, denominator: float) -> float` fonksiyonu payda sıfırsa `0.0`, "
            "değilse `round(numerator / denominator, 4)` döndürsün."
        ),
        reference="def safe_ratio",
        constraints={"must_contain": ["def safe_ratio", "round("]},
    ),
)


async def _ollama_generate(
    client: httpx.AsyncClient,
    base_url: str,
    model: str,
    prompt: str,
    *,
    max_tokens: int = 512,
    json_mode: bool = False,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "options": {"temperature": 0, "seed": 42, "num_predict": max_tokens, "num_ctx": 4096},
    }
    if json_mode:
        payload["format"] = "json"
    t0 = time.perf_counter()
    resp = await client.post(f"{base_url.rstrip('/')}/api/chat", json=payload)
    resp.raise_for_status()
    wall_s = max(0.001, time.perf_counter() - t0)
    data = resp.json()
    content = str((data.get("message") or {}).get("content") or "")
    eval_tokens = int(data.get("eval_count") or max(1, len(content) // 4))
    eval_dur_s = float(data.get("eval_duration") or int(wall_s * 1e9)) / 1e9
    tps = eval_tokens / max(0.001, eval_dur_s)
    return {
        "content": content,
        "wall_ms": round(wall_s * 1000.0, 2),
        "output_tokens": eval_tokens,
        "tokens_per_second": round(tps, 2),
    }


async def evaluate_helm_holistic(
    model: str | None = None,
    *,
    ollama_base_url: str | None = None,
    limit: int | None = None,
    include_perturbations: bool = True,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Execute HELM-style Holistic Evaluation (Accuracy, Robustness, IFEval, Calibration, Efficiency)."""
    base_url = (ollama_base_url or os.getenv("OLLAMA_BASE_URL") or "http://127.0.0.1:11435").rstrip("/")
    instances = list(DEFAULT_HELM_INSTANCES[:limit] if limit else DEFAULT_HELM_INSTANCES)
    run_spec = HelmRunSpec(
        name="helm_capabilities_tr_holistic_v1",
        adapter_method="chat_zero_shot",
        perturbations=("turkish_ascii", "typo_and_spacing") if include_perturbations else (),
    )

    async with httpx.AsyncClient(timeout=120.0, transport=transport) as client:
        selected_model = model
        if not selected_model:
            tags_resp = await client.get(f"{base_url}/api/tags")
            tags_resp.raise_for_status()
            installed = [str(m.get("name")) for m in (tags_resp.json().get("models") or []) if m.get("name")]
            if not installed:
                raise RuntimeError("HELM değerlendirmesi için kurulu yerel Ollama modeli bulunamadı.")
            selected_model = "qwen2.5-coder:7b" if "qwen2.5-coder:7b" in installed else installed[0]

        per_instance_records: list[dict[str, Any]] = []
        clean_scores: list[float] = []
        perturbed_worst_scores: list[float] = []
        calibration_pairs: list[tuple[float, float]] = []
        capability_buckets: dict[str, list[float]] = {}
        total_tokens = 0
        tps_samples: list[float] = []
        conciseness_samples: list[float] = []
        wasted_slop_tokens = 0

        for inst in instances:
            json_mode = bool(inst.constraints.get("expect_calibrated_json"))
            clean_gen = await _ollama_generate(
                client,
                base_url,
                selected_model,
                inst.prompt,
                max_tokens=run_spec.max_tokens,
                json_mode=json_mode,
            )
            c_score, c_conf = score_instance_output(inst, clean_gen["content"])
            slop_rep = score_slop_and_conciseness(clean_gen["content"])
            conciseness_samples.append(slop_rep["conciseness_score"])
            wasted_slop_tokens += int(slop_rep["wasted_tokens_estimate"])
            clean_scores.append(c_score)
            capability_buckets.setdefault(inst.capability, []).append(c_score)
            total_tokens += int(clean_gen["output_tokens"])
            tps_samples.append(float(clean_gen["tokens_per_second"]))
            if c_conf is not None:
                calibration_pairs.append((c_conf, 1.0 if c_score >= 0.99 else 0.0))

            perturbation_runs: dict[str, Any] = {}
            worst_score = c_score
            # Run perturbations on non-strict-keyword prompts to test input noise resilience
            if include_perturbations and inst.capability in {"mmlu_pro_reasoning", "omni_math_boxed", "calibrated_qa", "code_robustness"}:
                for p_kind in run_spec.perturbations:
                    p_prompt = apply_perturbation(inst.prompt, p_kind)
                    if p_prompt == inst.prompt:
                        continue
                    p_gen = await _ollama_generate(
                        client,
                        base_url,
                        selected_model,
                        p_prompt,
                        max_tokens=run_spec.max_tokens,
                        json_mode=json_mode,
                    )
                    p_score, _ = score_instance_output(inst, p_gen["content"])
                    worst_score = min(worst_score, p_score)
                    perturbation_runs[p_kind] = {
                        "perturbed_prompt_preview": p_prompt[:180],
                        "score": p_score,
                        "wall_ms": p_gen["wall_ms"],
                    }
            perturbed_worst_scores.append(worst_score)

            per_instance_records.append(
                {
                    "instance_id": inst.instance_id,
                    "capability": inst.capability,
                    "prompt_preview": inst.prompt[:180],
                    "output_preview": clean_gen["content"][:240],
                    "clean_score": c_score,
                    "worst_perturbed_score": worst_score,
                    "reported_confidence": c_conf,
                    "slop_score": slop_rep["slop_score"],
                    "conciseness_score": slop_rep["conciseness_score"],
                    "wall_ms": clean_gen["wall_ms"],
                    "output_tokens": clean_gen["output_tokens"],
                    "tokens_per_second": clean_gen["tokens_per_second"],
                    "perturbations": perturbation_runs,
                }
            )

    mean_acc = round(sum(clean_scores) / max(1, len(clean_scores)), 4)
    robust_acc = round(sum(perturbed_worst_scores) / max(1, len(perturbed_worst_scores)), 4)
    robustness_drop = round(max(0.0, mean_acc - robust_acc), 4)
    cal = compute_calibration_metrics(calibration_pairs)
    avg_tps = round(sum(tps_samples) / max(1, len(tps_samples)), 2)
    avg_conciseness = round(sum(conciseness_samples) / max(1, len(conciseness_samples)), 4)
    slop_free_rate = round(sum(1 for c in conciseness_samples if c >= 0.999) / max(1, len(conciseness_samples)), 4)
    correct_cnt = max(1, sum(1 for s in clean_scores if s >= 0.99))
    tokens_per_correct = round(total_tokens / correct_cnt, 2)

    by_capability = {
        cap_name: round(sum(vals) / len(vals), 4)
        for cap_name, vals in capability_buckets.items()
        if vals
    }
    holistic_index = round(
        (0.45 * mean_acc + 0.25 * robust_acc + 0.15 * max(0.0, 1.0 - cal["ece"]) + 0.15 * min(1.0, avg_tps / 40.0)) * 100.0,
        2,
    )

    return {
        "framework": "DeepPanda-HELM-Holistic (stanford-crfm/helm Apache-2.0 inspired)",
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "model": selected_model,
        "run_spec": asdict(run_spec),
        "summary_metrics": {
            "holistic_score_100": holistic_index,
            "accuracy": mean_acc,
            "worst_case_robustness": robust_acc,
            "robustness_drop": robustness_drop,
            "calibration_ece": cal["ece"],
            "calibration_brier": cal["brier_score"],
            "overconfidence_gap": cal["overconfidence_gap"],
            "avg_conciseness_score": avg_conciseness,
            "slop_free_rate": slop_free_rate,
            "wasted_slop_tokens": wasted_slop_tokens,
            "efficiency_tokens_per_second": avg_tps,
            "efficiency_tokens_per_correct": tokens_per_correct,
        },
        "capability_breakdown": by_capability,
        "per_instance_stats": per_instance_records,
    }
