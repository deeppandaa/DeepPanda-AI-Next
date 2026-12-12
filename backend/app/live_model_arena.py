"""Live model arena: per-question domain classification, live quality/latency scoring and model ranking.

Every completed chat answer is graded (no extra model call) and folded into an EWMA scoreboard per
(model, domain). Ranking blends live quality, live latency and the measured static benchmark priority,
so DeepPanda keeps choosing the model that is *currently* best for the kind of question being asked.
`evaluate_models` runs short deterministic probes against every installed local model on demand.
"""

from __future__ import annotations

import ast
import json
import logging
import os
import re
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.data_paths import resolve_ai_data_dir
from app.persona import grade_answer

logger = logging.getLogger(__name__)

DOMAINS: tuple[str, ...] = ("chat", "code", "planning", "research", "math", "tool")
DOMAIN_TO_AREA: dict[str, str] = {
    "chat": "answer",
    "math": "answer",
    "code": "code_change",
    "planning": "planning",
    "research": "source_grounded",
    "tool": "intent",
}
DOMAIN_LABELS_TR: dict[str, str] = {
    "chat": "sohbet",
    "code": "kod",
    "planning": "planlama",
    "research": "kaynak/araştırma",
    "math": "hesaplama",
    "tool": "araç",
}

_CODE_RE = re.compile(
    r"```|\b(?:kod\w*|python|javascript|typescript|golang|go\b|java\s*21|spring\s*boot|fastapi|node\.?js|"
    r"c#|asp\.?net|sql|postgresql|dynamodb|mongodb|kafka|rabbitmq|sqs|terraform|ansible|kubernetes|aws\s*cdk|"
    r"oauth2|oidc|prometheus|grafana|opentelemetry|datadog|fonksiyon\w*|function|class|sınıf|script|betik|"
    r"regex|api|endpoint|bug|hata\s+ayıkla\w*|debug|refactor|exe|derle\w*|compile|pytest|unittest)\b",
    re.IGNORECASE,
)
_MATH_RE = re.compile(
    r"(?:\d+\s*[-+*/x×÷^]\s*\d+|\b(?:kaç\s+eder|hesapla\w*|toplam\w*|yüzde|ortalama\w*|integral|türev\w*|"
    r"denklem\w*|calculate|sum\s+of|percent)\b)",
    re.IGNORECASE,
)
_PLAN_RE = re.compile(
    r"\b(?:plan\w*|yol\s+haritası|adım\s+adım|strateji\w*|mimari\w*|roadmap|step[- ]by[- ]step|nasıl\s+kurarım|"
    r"nasıl\s+yaparım|aşamalar\w*)\b",
    re.IGNORECASE,
)
_RESEARCH_RE = re.compile(
    r"\b(?:kaynak\w*|araştır\w*|makale\w*|dokümantasyon\w*|belge\w*|karşılaştır\w*|nedir|farkı\s+ne|"
    r"source\w*|research|compare|documentation|what\s+is)\b",
    re.IGNORECASE,
)
_TOOL_RE = re.compile(
    r"\b(?:kurulu\s+model\w*|arka\s+plan\s+iş\w*|job\w*|workflow\w*|kod\s+graf\w*|sembol\w*|disk\w*|klasör\w*|"
    r"dosyaları\s+listele|installed\s+models?)\b",
    re.IGNORECASE,
)


def classify_question_domain(message: str) -> str:
    text = str(message or "")
    if _CODE_RE.search(text):
        return "code"
    if _MATH_RE.search(text):
        return "math"
    if _TOOL_RE.search(text):
        return "tool"
    if _PLAN_RE.search(text):
        return "planning"
    if _RESEARCH_RE.search(text) and len(text) > 25:
        return "research"
    return "chat"


def live_routing_enabled() -> bool:
    if os.getenv("DEEPPANDA_LIVE_ROUTING", "").strip().casefold() in {"0", "off", "false", "no"}:
        return False
    if os.getenv("DEEPPANDA_LIVE_ROUTING_FORCE", "").strip() == "1":
        return True
    # Keep deterministic behaviour for unit tests that assert exact model choices / call counts.
    return "pytest" not in sys.modules and not os.getenv("PYTEST_CURRENT_TEST")


class LiveModelArena:
    alpha = 0.3
    default_quality = 0.6

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else resolve_ai_data_dir() / "model-live-scores.json"
        self._lock = threading.Lock()

    # -- persistence -----------------------------------------------------------------
    def _load(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self, data: dict[str, Any]) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self.path)
        except OSError as exc:
            logger.debug("Live model scoreboard could not be saved: %s", exc)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return self._load()

    # -- scoring ---------------------------------------------------------------------
    def record(self, model: str, domain: str, latency_s: float, quality: float, flags: list[str] | None = None) -> None:
        if not model or domain not in DOMAINS:
            return
        with self._lock:
            data = self._load()
            models = data.setdefault("models", {})
            slot = models.setdefault(model, {}).setdefault(domain, {})
            n = int(slot.get("n", 0))
            a = self.alpha if n else 1.0
            slot["quality"] = round((1 - a) * float(slot.get("quality", quality)) + a * quality, 4)
            slot["latency_s"] = round((1 - a) * float(slot.get("latency_s", latency_s)) + a * latency_s, 3)
            slot["n"] = n + 1
            if flags:
                issues = slot.setdefault("issues", {})
                for f in flags:
                    issues[f] = int(issues.get(f, 0)) + 1
            slot["updated_utc"] = datetime.now(UTC).isoformat()
            data["updated_utc"] = slot["updated_utc"]
            self._save(data)

    def rank(
        self,
        domain: str,
        installed: list[str],
        prior_order: list[str],
        fits_vram: dict[str, bool] | None = None,
    ) -> list[dict[str, Any]]:
        data = self._load().get("models", {})
        fits = fits_vram or {}
        prior_index = {m: i for i, m in enumerate(prior_order)}
        ranked: list[dict[str, Any]] = []
        for model in installed:
            stats = (data.get(model) or {}).get(domain) or {}
            n = int(stats.get("n", 0))
            quality = float(stats.get("quality", self.default_quality))
            latency = float(stats.get("latency_s", 6.0))
            speed = 1.0 / (1.0 + latency / 8.0)
            idx = prior_index.get(model, len(prior_order))
            prior = 1.0 - idx / max(1, len(prior_order) + 1)
            score = 0.55 * quality + 0.25 * speed + 0.20 * prior
            if fits.get(model) is False:
                score -= 0.25  # CPU spill-over is much slower on an 8 GB GPU
            if n == 0:
                score += 0.02  # tiny exploration bonus for never-measured models
            ranked.append(
                {
                    "model": model,
                    "score": round(score, 4),
                    "live_quality": round(quality, 3),
                    "live_latency_s": round(latency, 2),
                    "samples": n,
                    "prior_rank": idx + 1 if idx < len(prior_order) else None,
                    "fits_vram": fits.get(model, True),
                }
            )
        ranked.sort(key=lambda r: r["score"], reverse=True)
        return ranked


_ARENA: LiveModelArena | None = None


def get_live_arena() -> LiveModelArena:
    global _ARENA
    if _ARENA is None:
        _ARENA = LiveModelArena()
    return _ARENA


def choose_model_for_question(
    message: str,
    routing: Any,
    catalog: dict[str, Any] | None,
    *,
    has_images: bool = False,
) -> dict[str, Any] | None:
    """Pick the best installed local model for this question. Returns None when no ranking is possible."""
    installed = routing._installed_chat_models(catalog)
    if not installed:
        return None
    vision_models = [m for m in installed if re.search(r"(?:vl|vision|llava)", m, re.IGNORECASE)]
    if has_images and vision_models:
        return {"model": vision_models[0], "domain": "vision", "reason": "görsel ek → görüntü modeli", "ranking": []}
    text_models = [m for m in installed if m not in vision_models] or installed
    domain = classify_question_domain(message)
    area = DOMAIN_TO_AREA.get(domain, "answer")
    try:
        prior = routing._area_priorities(area, routing.report())
    except Exception:  # noqa: BLE001
        prior = []
    fits = {m: routing._fits_vram_budget(m, catalog) for m in text_models}
    ranking = get_live_arena().rank(domain, text_models, list(prior), fits)
    if not ranking:
        return None
    is_complex_eng = (
        domain in {"code", "planning"}
        and (
            len(str(message or "").strip()) >= 80
            or bool(
                re.search(
                    r"\b(?:microservice|kafka|kubernetes|terraform|ansible|postgresql|oauth2?|oidc|java\s*21|golang|aws\s*cdk|dynamodb|mimari)\b",
                    str(message or ""),
                    re.IGNORECASE,
                )
            )
        )
    )
    if is_complex_eng:
        heavy = [r for r in ranking if not re.search(r":(?:0\.5b|1\.5b|3b)\b", r["model"], re.IGNORECASE)]
        if heavy:
            ranking = heavy
    best = ranking[0]
    reason = (
        f"{DOMAIN_LABELS_TR.get(domain, domain)} sorusu · canlı kalite {best['live_quality']:.2f} · "
        f"~{best['live_latency_s']:.1f} sn · {best['samples']} ölçüm"
    )
    return {"model": best["model"], "domain": domain, "area": area, "reason": reason, "ranking": ranking[:5]}


# ---------------------------------------------------------------------------
# On-demand live evaluation probes
# ---------------------------------------------------------------------------
def _check_math(ans: str) -> float:
    return 1.0 if re.search(r"\b391\b", ans) else 0.0


def _check_research(ans: str) -> float:
    return 1.0 if re.search(r"\b559\b", ans) else 0.0


def _check_code(ans: str) -> float:
    m = re.search(r"```(?:python)?\s*(.*?)```", ans, re.DOTALL)
    code = m.group(1) if m else ans
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return 0.2
    return 1.0 if any(isinstance(n, ast.FunctionDef) and n.name == "ortalama" for n in ast.walk(tree)) else 0.5


def _check_plan(ans: str) -> float:
    steps = re.findall(r"(?m)^\s*(?:\d+[.)]|[-*•])\s+\S", ans)
    return 1.0 if len(steps) >= 3 else 0.4


def _check_chat(ans: str) -> float:
    return 1.0 if len(ans.strip()) > 10 else 0.3


PROBES: dict[str, tuple[str, Any]] = {
    "chat": ("Selam usta, nasılsın? Kendini tek cümleyle tanıt.", _check_chat),
    "math": ("17 * 23 kaçtır? Sadece sayıyı yaz.", _check_math),
    "code": ("Python'da sayı listesinin ortalamasını döndüren ortalama(liste) fonksiyonunu yaz. Sadece kod.", _check_code),
    "planning": ("Bir web uygulamasını yayına almak için 4 maddelik kısa plan yaz.", _check_plan),
    "research": (
        "Metin: 'DeepPanda 70 eklenti ve 559 eylem içerir.' Soru: Metne göre kaç eylem var? Sadece sayıyı yaz.",
        _check_research,
    ),
}


async def evaluate_models(
    gateway: Any,
    routing: Any,
    *,
    models: list[str] | None = None,
    domains: list[str] | None = None,
    persona_prompt: str = "",
) -> dict[str, Any]:
    catalog = await gateway.invoke("ollama", "models", {})
    installed = [
        m for m in routing._installed_chat_models(catalog)
        if not re.search(r"(?:vl|vision|llava)", m, re.IGNORECASE)
    ]
    targets = [m for m in (models or installed) if m in installed]
    probe_domains = [d for d in (domains or list(PROBES)) if d in PROBES]
    arena = get_live_arena()
    results: list[dict[str, Any]] = []
    for model in targets:
        # Warm-up (not recorded) so latency measures generation, not the one-time VRAM load.
        try:
            await gateway.invoke(
                "ollama", "chat",
                {"model": model, "message": "ok", "messages": [], "system_prompt": "Reply with one word.", "max_output_tokens": 4},
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("Model warm-up skipped for %s: %s", model, exc)
        for domain in probe_domains:
            prompt, checker = PROBES[domain]
            started = time.monotonic()
            try:
                res = await gateway.invoke(
                    "ollama",
                    "chat",
                    {
                        "model": model,
                        "message": prompt,
                        "messages": [],
                        "system_prompt": persona_prompt or "Kısa ve doğru yanıt ver.",
                        "max_output_tokens": 400,
                        "think": False,
                    },
                )
                answer = str(((res or {}).get("message") or {}).get("content") or "")
                error = None
            except Exception as exc:  # noqa: BLE001
                answer, error = "", type(exc).__name__
            latency = time.monotonic() - started
            heuristic, flags = grade_answer(prompt, answer, domain)
            correctness = checker(answer) if answer else 0.0
            quality = round(0.6 * correctness + 0.4 * heuristic, 3)
            arena.record(model, domain, latency, quality, flags)
            results.append(
                {
                    "model": model,
                    "domain": domain,
                    "quality": quality,
                    "correct": correctness,
                    "latency_s": round(latency, 2),
                    "flags": flags,
                    "error": error,
                    "answer_preview": answer[:160],
                }
            )
    best_by_domain: dict[str, Any] = {}
    for domain in probe_domains:
        ranking = arena.rank(domain, targets, [], {m: routing._fits_vram_budget(m, catalog) for m in targets})
        if ranking:
            best_by_domain[domain] = ranking[0]
    return {
        "evaluated_utc": datetime.now(UTC).isoformat(),
        "models": targets,
        "domains": probe_domains,
        "results": results,
        "best_by_domain": best_by_domain,
        "scoreboard_path": str(arena.path),
    }
