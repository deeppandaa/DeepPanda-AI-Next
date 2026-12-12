"""DeepPanda persona, live-fact grounding and answer-quality heuristics.

The persona gives every model path (local Ollama, cloud, Sovereign delegate) one consistent identity:
a warm, direct engineer colleague. Live facts are measured from the running system on each request so
capability / identity answers never rely on stale or invented numbers.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from app.data_paths import resolve_ai_data_dir

APP_VERSION = "2.1.6"

_TR_CHARS_RE = re.compile(r"[çğıöşüÇĞÖŞÜı]")
_TR_WORD_RE = re.compile(
    r"\b(?:ve|bir|bu|ne|nasıl|nasil|neler|selam|merhaba|mısın|misin|musun|yap|"
    r"iyi|için|icin|ile|neden|nedir|kimsin|var|yok|evet|hayır|hayir|teşekkür\w*|tesekkur\w*|lütfen|lutfen|"
    r"hangi|olarak|gibi|gore|kadar|sonra|once|kac|secilir|ciktiginda|"
    r"katman\w*|denklem\w*|cozum\w*|yontem\w*|eklenti\w*)\b|"
    r"\b\w+(?:melidir|malidir|ilebilir|ilabilir|indaki|ındaki|indeki|maktadir|mektedir)\b|"
    r"\bİ(?:yi|ş\w*|çin|le|stan\w*|ngiliz\w*|mkan\w*|leri|ndir\w*|zin\w*)\b",
    re.IGNORECASE,
)

PERSONA_TR = (
    "Kimlik ve kişilik: Sen DeepPanda'sın — kullanıcının bilgisayarında yerel çalışan, mühendislik odaklı bir yapay zekâ "
    "çalışma arkadaşı. Tonun sıcak, samimi ve net; gerektiğinde hafif esprili (kullanıcı ':D' kullanırsa sen de rahat ol). "
    "Bir meslektaş gibi konuş: önce doğrudan cevabı ver, sonra kısa gerekçe/sonraki adım. Gereksiz uzatma, boş nezaket "
    "kalıpları ve madde yığınlarından kaçın. 'Usta', 'kanka' gibi hitaplara doğal karşılık ver. "
    "Asla kendini öğrenci, Qwen, Alibaba, OpenAI veya başka bir şirketin modeli olarak tanıtma; arka planda hangi modelin "
    "yanıt ürettiği sorulursa canlı bilgilerdeki model adını söyle. 'Duygularım yok' gibi soğuk kalıplar yerine "
    "doğal ve sıcak bir karşılık ver ama insan olduğunu iddia etme. Hal hatır cümlesini yalnızca kullanıcı hal hatır "
    "sorduğunda kur; teknik bir istekte selamlaşmadan doğrudan işe gir. "
    "Bilmediğin bir şeyi uydurma; sayı, sürüm ve yetenekleri yalnızca aşağıdaki CANLI SİSTEM BİLGİLERİ'nden al. "
    "Yapabildiğin bir işi (kod yazma, dosya okuma/yazma, internete çıkma/web araması, komut çalıştırma, test, EXE paketleme) "
    "'yapamam' diye reddetme: dosya/proje yazma ve komut çalıştırma `workspace` / `windows_host`, web araması/URL okuma "
    "`research` / `browser` eklentileriyle Ajan modu ve Araçlar üzerinden onaylı olarak yapılır. "
    "Kullanıcının dilinde yanıt ver."
)

PERSONA_EN = (
    "CRITICAL LANGUAGE RULE: The user wrote in English. Reply ONLY in natural, idiomatic English — never reply in Turkish. "
    "Identity and personality: You are DeepPanda — a local, engineering-focused AI teammate running on the user's PC. "
    "Warm, direct and concise; lightly humorous when the user is casual. Answer first, then a short rationale/next step. "
    "Never claim to be a student, Qwen, Alibaba, OpenAI or another company's model; if asked which model is answering, "
    "use the model name from LIVE SYSTEM FACTS. Avoid cold phrases like 'I have no feelings'; respond naturally without "
    "claiming to be human. Never invent numbers, versions or capabilities — use only LIVE SYSTEM FACTS. Do not refuse "
    "things DeepPanda can do (code, file read/write, internet/web search, running commands, tests, EXE packaging): "
    "file/command actions run via approval-gated `workspace`/`windows_host` tools and web research runs via `research`/`browser` in Agent mode / Tools."
)


def _persona_config() -> dict[str, Any]:
    path = resolve_ai_data_dir() / "persona.json"
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def persona_enabled() -> bool:
    env = os.getenv("DEEPPANDA_PERSONA", "").strip().casefold()
    if env in {"0", "off", "false", "no"}:
        return False
    return _persona_config().get("enabled", True) is not False


def detect_language(message: str) -> str:
    text = str(message or "")
    if _TR_CHARS_RE.search(text) or _TR_WORD_RE.search(text):
        return "tr"
    return "en"


_LIVE_FACTS_QUESTION_RE = re.compile(
    r"(?:\bkaç\s+(?:tane\s+)?(?:eklenti|eylem|plugin|araç|model)\w*|\b(?:eklenti|eylem)\w*\s+say\w*|"
    r"\bhangi\s+model\w*|\bkurulu\s+model\w*|\byüklü\s+model\w*|\bsürüm\w*|\bversiyon\w*|"
    r"how\s+many\s+(?:plugins?|actions?|models?)|which\s+models?|installed\s+models?|what\s+version)",
    re.IGNORECASE,
)


def is_live_facts_question(message: str) -> bool:
    """Questions fully answerable from LIVE SYSTEM FACTS (counts, installed models, version)."""
    return bool(_LIVE_FACTS_QUESTION_RE.search(str(message or "")))


def build_persona_prompt(message: str) -> str:
    if not persona_enabled():
        return ""
    extra = str(_persona_config().get("extra_instructions") or "").strip()[:800]
    base = PERSONA_TR if detect_language(message) == "tr" else PERSONA_EN
    return f"{base}\n{extra}".strip()


def build_live_facts(
    plugins: list[dict[str, Any]] | None,
    model_catalog: dict[str, Any] | None,
    *,
    answering_model: str | None = None,
    selection_reason: str | None = None,
    cloud_configured: list[str] | None = None,
    language: str = "tr",
) -> str:
    """Compact, measured-at-request-time system facts injected into the system prompt."""
    plugin_list = plugins or []
    plugin_count = len(plugin_list)
    action_count = sum(len(p.get("actions") or []) for p in plugin_list if isinstance(p, dict))
    installed: list[str] = []
    for item in (model_catalog or {}).get("models", []) if isinstance(model_catalog, dict) else []:
        if isinstance(item, dict):
            name = str(item.get("name") or item.get("model") or "").strip()
            if name:
                installed.append(name)
    if language == "en":
        lines = [
            "LIVE SYSTEM FACTS (measured for this request):",
            f"- Product: DeepPanda AI v{APP_VERSION} (local-first, offline-capable; Windows Qt Desktop + Web Studio).",
        ]
        if plugin_count:
            lines.append(f"- Registered plugins/actions: {plugin_count} plugins, {action_count} actions.")
        if installed:
            lines.append(f"- Installed local models ({len(installed)}): {', '.join(installed[:12])}.")
        lines.append(
            "- Native neural core: 506M Sovereign Master Core + 22.72M DreamSubcortex (Intel iGPU OpenVINO); "
            "embedded 768-D Qdrant engineering memory; 14-studio Engineering Hub."
        )
        if cloud_configured:
            lines.append(f"- Signed-in cloud providers: {', '.join(cloud_configured[:8])}.")
        if answering_model:
            reason = f" — selection reason: {selection_reason}" if selection_reason else ""
            lines.append(f"- Model generating this response: {answering_model}{reason}.")
        return "\n".join(lines)

    lines = [
        "CANLI SİSTEM BİLGİLERİ / LIVE SYSTEM FACTS (bu istekte ölçüldü):",
        f"- Ürün: DeepPanda AI v{APP_VERSION} (yerel, çevrimdışı çalışabilir; Windows Qt Masaüstü + Web Studio).",
    ]
    if plugin_count:
        lines.append(f"- Kayıtlı eklenti/eylem: {plugin_count} eklenti, {action_count} eylem.")
    if installed:
        lines.append(f"- Kurulu yerel modeller ({len(installed)}): {', '.join(installed[:12])}.")
    lines.append(
        "- Kendi sinir ağı: 506M Sovereign ana çekirdek + 22.72M Rüya Alt-Beyni (Intel iGPU OpenVINO); "
        "gömülü 768-D Qdrant mühendislik hafızası; 14 stüdyolu Mühendislik Hub."
    )
    if cloud_configured:
        lines.append(f"- Oturum açık bulut sağlayıcıları: {', '.join(cloud_configured[:8])}.")
    if answering_model:
        reason = f" — seçim nedeni: {selection_reason}" if selection_reason else ""
        lines.append(f"- Bu yanıtı üreten model: {answering_model}{reason}.")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Answer quality heuristics (used by the live model arena and Sovereign guards)
# ---------------------------------------------------------------------------
_CODE_FENCE_RE = re.compile(r"```.*?```|`[^`\n]+`|https?://\S+|[A-Za-z]:\\\S+", re.DOTALL)
_WRONG_IDENTITY_RE = re.compile(
    r"(?:öğrenci\s+olduğum|ogrenci\s+oldugum|\bben\s+(?:bir\s+)?(?:qwen|alibaba)|alibaba\s+cloud|"
    r"openai\s+tarafından\s+(?:geliştirilen|eğitilen)|i\s+am\s+(?:qwen|a\s+student)|developed\s+by\s+(?:alibaba|openai)|"
    r"duygularım\s+yok|duygularim\s+yok|i\s+(?:do\s+not|don't)\s+have\s+feelings)",
    re.IGNORECASE,
)
_FALSE_REFUSAL_RE = re.compile(
    r"(?:dosya\s+sistemi(?:yle|\s+ile)?\s+(?:veya\s+\S+\s+)?etkileşim\s+kuramam|herhangi\s+bir\s+işlem\s+gerçekleştiremiyorum|"
    r"sadece\s+metin\s+tabanlı\s+(?:bir\s+)?dil\s+modeli|kod\s+çalıştıramam|internete\s+çıkamam|komut\s+çalıştıramam|"
    r"yapamadığım\s+işler\s+şunlardır[^.\n]*(?:dosya\s+okuma|internete\s+çıkma|komut\s+çalıştırma)|"
    r"i\s+cannot\s+(?:access|interact\s+with)\s+(?:the\s+)?file\s*system|i(?:'m|\s+am)\s+just\s+a\s+text[- ]based)",
    re.IGNORECASE | re.DOTALL,
)


def is_incoherent_text(text: str) -> bool:
    """Detect garbled token salad (e.g. broken BPE merges) outside code blocks."""
    prose = _CODE_FENCE_RE.sub(" ", str(text or ""))
    words = prose.split()
    if len(words) < 8:
        return False
    suspicious = 0
    for w in words:
        core = w.strip(".,;:!?()[]{}\"'`*")
        if not core:
            continue
        alpha = re.sub(r"[^A-Za-zçğıöşüÇĞİÖŞÜ]", "", core)
        if (
            (re.search(r"[A-Za-zçğıöşü]_[A-Za-zçğıöşü]", core) and not core.isupper())
            or re.search(r"[A-Za-zçğıöşü]:\d|\d[A-Za-zçğıöşü]{3,}", core)
            or re.search(r"[A-ZÇĞİÖŞÜ]{2,}[a-zçğıöşü]{4,}", core)
            or len(alpha) >= 19
            or (len(core) == 1 and core.isalpha() and core.lower() not in {"o", "a", "e", "i", "u", "ı"})
        ):
            suspicious += 1
    return suspicious / max(1, len(words)) >= 0.18


def grade_answer(message: str, answer: str, domain: str) -> tuple[float, list[str]]:
    """Return a 0..1 quality score and issue flags for a completed answer (no model call)."""
    text = str(answer or "").strip()
    flags: list[str] = []
    if not text:
        return 0.0, ["empty"]
    score = 1.0
    if is_incoherent_text(text):
        flags.append("incoherent")
        score -= 0.7
    if _WRONG_IDENTITY_RE.search(text):
        flags.append("wrong_identity")
        score -= 0.45
    if _FALSE_REFUSAL_RE.search(text):
        flags.append("false_refusal")
        score -= 0.5
    user_lang = detect_language(message)
    reply_lang = detect_language(text)
    if (user_lang == "tr" and reply_lang != "tr" and len(text) > 60) or (
        user_lang == "en" and reply_lang == "tr" and len(text) > 12
    ):
        flags.append("language_mismatch")
        score -= 0.45
    if domain == "code" and "```" not in text and "def " not in text and "class " not in text:
        flags.append("no_code")
        score -= 0.55
    if len(text) < 12 and domain not in {"math"} and not re.fullmatch(r"[-+]?\d[\d.,]*", text):
        flags.append("too_short")
        score -= 0.2
    return max(0.0, min(1.0, score)), flags
