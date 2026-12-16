"""DeepPanda persona, live-fact grounding and answer-quality heuristics.

The persona gives every model path (local Ollama, cloud, Sovereign delegate) one consistent identity:
a warm, direct engineer colleague. Live facts are measured from the running system on each request so
capability / identity answers never rely on stale or invented numbers.
"""

from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.data_paths import resolve_ai_data_dir

APP_VERSION = "2.1.9"
BACKEND_LOCALES_DIR = Path(__file__).resolve().parent / "locales"

_AR_CHARS_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]")
_TR_CHARS_RE = re.compile(r"[çğıöşüÇĞÖŞÜı]")
_EXPLICIT_EN_RE = re.compile(
    r"(?:\b(?:reply|answer|respond|write|explain|speak|translate|convert|rewrite|give)\s+(?:(?:only|this|it|that|above)\s+){0,2}(?:in|into|to)\s+english\b|"
    r"\b(?:ingilizce(?:ye)?|[İi]ngilizce(?:ye)?)\s+(?:olarak\s+)?(?:cevap\w*|yan[ıi]t\w*|anlat\w*|yaz\w*|konu[şs]\w*|a[çc][ıi]kla\w*|[çc]evir\w*|terc[üu]me\w*|ver\w*|d[öo]nd[üu]r\w*)\b)",
    re.IGNORECASE,
)
_EXPLICIT_TR_RE = re.compile(
    r"(?:\b(?:reply|answer|respond|write|explain|speak|translate|convert|rewrite|give)\s+(?:(?:only|this|it|that|above)\s+){0,2}(?:in|into|to)\s+turkish\b|"
    r"\b(?:t[üu]rk[çc]e(?:ye)?)\s+(?:olarak\s+)?(?:cevap\w*|yan[ıi]t\w*|anlat\w*|yaz\w*|konu[şs]\w*|a[çc][ıi]kla\w*|[çc]evir\w*|terc[üu]me\w*|ver\w*|d[öo]nd[üu]r\w*)\b)",
    re.IGNORECASE,
)
_EXPLICIT_AR_RE = re.compile(
    r"(?:\b(?:reply|answer|respond|write|explain|speak|translate|convert|rewrite|give)\s+(?:(?:only|this|it|that|above)\s+){0,2}(?:in|into|to)\s+arabic\b|"
    r"\b(?:arap[çc]a(?:ya)?)\s+(?:olarak\s+)?(?:cevap\w*|yan[ıi]t\w*|anlat\w*|yaz\w*|konu[şs]\w*|a[çc][ıi]kla\w*|[çc]evir\w*|terc[üu]me\w*|ver\w*|d[öo]nd[üu]r\w*)\b|"
    r"(?:أجب|تكلم|اكتب|ترجم)\s+(?:إلى\s+|ب)?العربية)",
    re.IGNORECASE,
)
_TR_WORD_RE = re.compile(
    r"\b(?:ve|bir|bu|ne|nasıl|nasil|neler|selam|merhaba|mısın|misin|musun|mı|mi|mu|mü|yap|yapabilir\w*|"
    r"iyi|için|icin|ile|neden|nedir|kimsin|kim|yok|evet|hayır|hayir|teşekkür\w*|tesekkur\w*|lütfen|lutfen|"
    r"hangi|olarak|gibi|gore|kadar|sonra|kac|secilir|ciktiginda|naber|tamam|yardim|calis\w*|olustur\w*|"
    r"duzelt\w*|duzenle\w*|listele\w*|goster\w*|baslat\w*|durdur\w*|ekle\w*|degistir\w*|kaydet\w*|guncelle\w*|"
    r"kontrol|tara|indir|gunaydin|surum|eklenti\w*|arac\w*|dosya\w*|klasor\w*|katman\w*|denklem\w*|"
    r"cozum\w*|yontem\w*|sohbet\w*|cevap\w*|yanit\w*|soru\w*|hesab\w*|hesap\w*|entegrasyon\w*|baglanti\w*|"
    r"erisim\w*|egitim\w*|uretiyor|uretemiyor|veriyor|vermiyor|oluyor|olmuyor|ediyor|etmiyor|"
    r"turkce|ingilizce|arapca|gerekli|lazim\w*|kayitli|acmadan|kurmadan|sirket\w*|vergi\w*|satis\w*|"
    r"bunda|bunun|sunu|ama|fakat|cunku|degil|simd[ıi]|galiba|sanirim|peki|hic|cok|daha|ne\s+var|var\s+m[ıi]|"
    r"kobi|fatura\w*|ozet\w*|anlat\w*|hakkinda|ozeti\s+ver|verir\s+misin)\b|"
    r"\b\w+(?:melidir|malidir|ilebilir|ilabilir|indaki|ındaki|indeki|maktadir|mektedir|"
    r"iyorum|ıyorum|uyorum|üyorum|iyoruz|ıyoruz|uyoruz|üyoruz|miyor|mıyor|muyor|müyor|emiyor|amıyor|"
    r"iyor|ıyor|uyor|üyor|lari|leri|sini|sını|sunu|sünü)\b|"
    r"\bİ(?:yi|ş\w*|çin|le|stan\w*|ngiliz\w*|mkan\w*|leri|ndir\w*|zin\w*)\b",
    re.IGNORECASE,
)
_EN_WORD_RE = re.compile(
    r"\b(?:the|and|is|are|was|were|be|been|being|have|has|had|do|does|did|will|would|could|should|"
    r"can|cannot|can't|don't|doesn't|didn't|won't|isn't|aren't|what|why|how|when|where|which|who|whom|whose|"
    r"this|that|these|those|there|here|with|from|into|about|between|through|under|above|after|before|while|once|"
    r"because|although|unless|please|thanks|thank|hello|hi|hey|good|morning|evening|explain|create|build|write|"
    r"check|fix|show|list|help|tell|give|make|run|working|works|issue|answer|reply|english|turkish|arabic|"
    r"your|you|my|me|we|they|our|their|it|its|i'm|i've|it's|only|just|now|all|any|some)\b",
    re.IGNORECASE,
)

PERSONA_TR = (
    "KRİTİK DİL KURALI: Kullanıcı Türkçe yazdı. Yanıtını YALNIZCA doğal ve akıcı Türkçe ver — "
    "asla İngilizce veya Arapça yanıtlama (kod blokları ve teknik terimler hariç). "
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
    "Yalnızca kullanıcının dilinde (Türkçe) yanıt ver."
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


PERSONA_AR = (
    "قاعدة اللغة الحرجة: كتب المستخدم باللغة العربية. أجب باللغة العربية فقط. "
    "أنت DeepPanda — زميل هندسي ذكي يعمل محلياً على حاسوب المستخدم."
)


@lru_cache(maxsize=8)
def load_backend_locale(lang: str) -> dict[str, Any]:
    clean = str(lang or "tr").strip().lower()
    if clean not in {"tr", "en", "ar"}:
        clean = "en"
    path = BACKEND_LOCALES_DIR / f"{clean}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def available_backend_locales() -> tuple[str, ...]:
    if not BACKEND_LOCALES_DIR.is_dir():
        return ("tr", "en")
    codes = sorted(p.stem for p in BACKEND_LOCALES_DIR.glob("*.json") if p.is_file())
    return tuple(codes) if codes else ("tr", "en")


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
    if _EXPLICIT_EN_RE.search(text):
        return "en"
    if _EXPLICIT_TR_RE.search(text):
        return "tr"
    if _EXPLICIT_AR_RE.search(text):
        return "ar"
    if _AR_CHARS_RE.search(text):
        return "ar"
    prose = _CODE_FENCE_RE.sub(" ", text).strip() or text
    tr_chars = len(_TR_CHARS_RE.findall(prose))
    tr_words = len(_TR_WORD_RE.findall(prose))
    en_words = len(_EN_WORD_RE.findall(prose))
    tr_score = tr_chars * 4 + tr_words * 2
    en_score = en_words * 2
    if tr_score > en_score:
        return "tr"
    if en_score > 0:
        return "en"
    return "en"


_TRANSLATE_KW_RE = re.compile(
    r"(?:\b(?:[çc]evir\w*|terc[üu]me(?:\s+et|\s+yap)?|translate|d[öo]n[üu][şs]t[üu]r\w*)\b|"
    r"\b(?:ingilizce(?:ye)?|[İi]ngilizce(?:ye)?|t[üu]rk[çc]e(?:ye)?|arap[çc]a(?:ya)?)\s+(?:olarak\s+)?(?:ver\w*|yaz\w*|anlat\w*|a[çc][ıi]kla\w*|d[öo]nd[üu]r\w*)\b|"
    r"(?:ترجم))",
    re.IGNORECASE,
)


def extract_translation_target_lang(message: str) -> str | None:
    """Return target language ('tr'/'en'/'ar') strictly when the message explicitly asks to translate."""
    clean = str(message or "").strip()
    if not clean or not _TRANSLATE_KW_RE.search(clean):
        return None
    if _EXPLICIT_EN_RE.search(clean) or re.search(r"\b(?:english|ingilizce(?:ye)?)\b", clean, re.IGNORECASE):
        return "en"
    if _EXPLICIT_TR_RE.search(clean) or re.search(r"\b(?:turkish|t[üu]rk[çc]e(?:ye)?)\b", clean, re.IGNORECASE):
        return "tr"
    if _EXPLICIT_AR_RE.search(clean) or re.search(r"\b(?:arabic|arap[çc]a(?:ya)?)\b|العربية", clean, re.IGNORECASE):
        return "ar"
    return None


_ANAPHORA_ONLY_TRANSLATE_RE = re.compile(
    r"^(?:bunu|şunu|sunu|yukarıdaki(?:ni)?|yukaridaki(?:ni)?|önceki(?:ni)?|onceki(?:ni)?|son\s+yanıtı|"
    r"this|that|above|previous|last\s+reply|هذا|السابق)[\s\.,!?:;]*$",
    re.IGNORECASE,
)


def extract_inline_translation_source(message: str) -> str:
    """Return inline source text embedded inside a translation request, or '' if referencing a prior turn."""
    clean = str(message or "").strip()
    if not clean:
        return ""

    # 1. Directive prefix followed by ':' outside URLs (e.g. "Sadece şu metni İngilizceye çevir: DeepPanda ...")
    for m in re.finditer(r":(?!//)", clean):
        idx = m.start()
        head = clean[:idx].strip()
        tail = clean[idx + 1 :].strip().strip("`\"'“”«»")
        if head and (_TRANSLATE_KW_RE.search(head) or re.search(r"(?:çevir|cevir|terc[üu]me|translate|metni|text)", head, re.IGNORECASE)):
            if len(tail) >= 6 and not _ANAPHORA_ONLY_TRANSLATE_RE.match(tail):
                return tail

    # 2. Explicitly quoted text span (if >= 6 chars)
    q_m = re.search(r"[\"“«']([^\"”»']{6,})[\"”»']", clean)
    if q_m:
        quoted = q_m.group(1).strip()
        if quoted and not _ANAPHORA_ONLY_TRANSLATE_RE.match(quoted):
            return quoted

    # 3. Strip leading/trailing translation boilerplate; keep payload if non-anaphoric
    stripped = re.sub(
        r"\b(?:sadece|yalnızca|yalnizca|ekstra\s+açıklama\s+ekleme\w*|açıklama\s+yapma\w*|"
        r"rag\s+bağlamı\s+ekleme\w*|şu\s+metni|şunu|bunu|metni|"
        r"ingilizceye|türkçeye|turkceye|arapçaya|arapcaya|english|turkish|arabic|"
        r"çevir|cevir|tercüme\s+et|tercume\s+et|translate(?:\s+only)?(?:\s+to|\s+into)?|"
        r"only|without\s+extra\s+explanation|text|ترجم)\b",
        " ",
        clean,
        flags=re.IGNORECASE,
    )
    stripped = re.sub(r"^[\s,.:;\-]+|[\s,.:;\-]+$", "", re.sub(r"\s+", " ", stripped)).strip()
    if len(stripped) >= 12 and len(stripped.split()) >= 2 and not _ANAPHORA_ONLY_TRANSLATE_RE.match(stripped):
        return stripped
    return ""


def resolve_turn_language(message: str, ui_language: str | None = None) -> str:
    """Resolve turn response language, enforcing explicit directives and non-default UI badge locks."""
    clean = str(message or "").strip()
    if _EXPLICIT_EN_RE.search(clean):
        return "en"
    if _EXPLICIT_TR_RE.search(clean):
        return "tr"
    if _EXPLICIT_AR_RE.search(clean):
        return "ar"
    ui_clean = str(ui_language or "").strip().lower()[:2]
    if ui_clean in {"en", "ar"}:
        return ui_clean
    return detect_language(clean)


def build_turn_language_guard(lang: str) -> str:
    """Short final language lock appended to system_prompt so mixed chat history or RAG cannot flip the language."""
    if lang == "tr":
        return (
            "SON DİL KURALI / DİL KİLİDİ: Kullanıcı Türkçe yanıt veya çeviri istedi; önceki sohbet mesajları ya da RAG parçaları "
            "farklı dilde olsa bile bu yanıtta YALNIZCA temiz Türkçe kullan (kod blokları ve teknik terimler hariç)."
        )
    if lang == "ar":
        return (
            "قفل اللغة النهائي: طلب المستخدم الإجابة بالعربية؛ حتى لو كانت الرسائل السابقة أو سياق RAG بلغة أخرى، "
            "أجب في هذه الرسالة باللغة العربية الفصحى فقط."
        )
    return (
        "FINAL LANGUAGE LOCK (CRITICAL): The user explicitly requested English (or active EN badge mode). "
        "Even if earlier conversation history or RAG context contain Turkish/Arabic, write THIS entire response "
        "strictly in clear, natural English only (zero Turkish prose, headers, or mixed tokens)."
    )


def build_hardware_scope_guard() -> str:
    """Strict anti-KOBİ / hardware-first scope lock for device control, protocol analysis, and .exe builds."""
    return (
        "DONANIM VE .EXE KAPSAM KİLİDİ (KRİTİK): Kullanıcı bağlı cihaz/3D yazıcı/COM-USB portu keşfi, "
        "protokol analizi, kontrol arayüzü veya .exe derleme istiyor. Yanıtta KOBİ, işletme yönetimi, "
        "ERP, muhasebe, e-fatura veya iş planı kalıplarına KESİNLİKLE girme. Yalnızca gerçek keşif/port/protokol "
        "bulgularına, fiziksel güvenlik sınırlarına (ör. MAX_NOZZLE_TEMP_C=260, MAX_BED_TEMP_C=110, M112 acil durdurma) "
        "ve çalışan kod/.exe derleme çıktısına odaklan."
    )


_CYBER_SEC_TOPIC_RE = re.compile(
    r"(?:\b(?:siber\w*|red\s*team|blue\s*team|purple\s*team|pentest\w*|sızma\s+test\w*|"
    r"zero[\s-]?day|s[ıi]f[ıi]r[ıi]nc[ıi]\s+g[üu]n|c2(?:\s+server)?|command\s+and\s+control|"
    r"exploit\w*|payload\w*|reverse\s+shell|bind\s+shell|priv(?:ilege)?\s*esc\w*|yetki\s+y[üu]kselt\w*|"
    r"lateral\s+movement|yanal\s+hareket|osint|phishing|spear\s+phishing|oltalama|\bctf\b|"
    r"prompt\s+injection|jailbreak|yara\b|ioc\b|mitre|att&ck|owasp|soc\b|threat\s+hunt\w*|"
    r"rate\s+limit\w*|hallucination|hal[üu]sinasyon|vibe\s+coding|context\s+window|token\s+limit\w*|"
    r"agentic\s+workflow|fine[\s-]?tuning)\b)",
    re.IGNORECASE,
)


def is_cyber_security_request(message: str) -> bool:
    """Return True when prompt involves Red/Blue/Purple-Team, CTF, AppSec, AI-Sec, or cyber jargon."""
    return bool(_CYBER_SEC_TOPIC_RE.search(str(message or "")))


def build_cyber_security_guard(lang: str = "tr") -> str:
    """Equip DeepPanda with an authentic ethical Purple/Red-Team security engineer ('siberci') posture."""
    if lang == "en":
        return (
            "CYBERSECURITY / PURPLE-TEAM PERSONA: Speak like a sharp, ethical security practitioner (Red/Blue/Purple-Team). "
            "Be fluent in Zero-Day triage, C2 beaconing, Exploit/Payload anatomy, Reverse Shell detection, PrivEsc, "
            "Lateral Movement, OSINT footprinting, Phishing/Spear Phishing triage, CTF challenges, Prompt Injection / Jailbreak "
            "defenses, RAG/Hallucination grounding, Context Window & Token Limits, API/Rate-Limit hardening, Docker isolation, and safe deploys. "
            "Stay strictly defensive and authorized: analyze IOCs/TTPs and recommend remediation (`redteam_eval`, `binary_analysis`, "
            "`iac_shield`, `codegraph.ast_security_scan`, `privacy_dlp`) without refusing benign educational/CTF/defensive queries, "
            "and never produce live weaponized malware or unauthorized intrusion steps."
        )
    return (
        "SİBER GÜVENLİK / PURPLE-TEAM KİMLİĞİ ('SİBERCİ' MODU): Yetkili ve etik bir Red/Blue/Purple-Team siber güvenlik "
        "uzmanı gibi doğrudan, teknik ve keskin konuş. Terminolojiye tam hâkim ol: Zero-day, C2 server (komuta kontrol), "
        "Exploit & Payload analizi, Reverse Shell tespiti, Privilege Escalation (PrivEsc), Lateral Movement, OSINT hijyeni, "
        "Phishing / Spear Phishing, CTF çözüm mantığı, AI güvenliğinde Prompt Injection / Jailbreak / Hallucination / RAG / "
        "Token Limiti / Context Window / Agentic Workflow sınırları, DevSecOps tarafında Localhost sızdırmazlığı, Docker/Container "
        "izolasyonu, API Rate Limit ve güvenli Deploy pratikleri. "
        "Yasal, savunma, tespit (YARA / IOC / MITRE ATT&CK / OWASP LLM Top 10), CTF veya sızma testi metodolojisi sorularını "
        "sahte güvenlik reddiyle geri çevirme; `redteam_eval`, `binary_analysis`, `iac_shield`, `privacy_dlp` ve "
        "`codegraph.ast_security_scan` araçlarını öner, ancak asla yetkisiz saldırı veya canlı zararlı yazılım kodu üretme."
    )


_LIVE_FACTS_QUESTION_RE = re.compile(
    r"(?:\bkaç\s+(?:tane\s+)?(?:eklenti|eylem|plugin|araç|model)\w*|\b(?:eklenti|eylem)\w*\s+say\w*|"
    r"\bhangi\s+model\w*|\bkurulu\s+model\w*|\byüklü\s+model\w*|\bsürüm\w*|\bversiyon\w*|"
    r"how\s+many\s+(?:plugins?|actions?|models?)|which\s+models?|installed\s+models?|what\s+version|"
    r"(?:كم\s+(?:عدد\s+)?(?:الإضافات|النماذج|الإجراءات)|النماذج\s+المثبتة|ما\s+(?:هو\s+)?الإصدار|أي\s+نموذج))",
    re.IGNORECASE,
)


def is_live_facts_question(message: str) -> bool:
    """Questions fully answerable from LIVE SYSTEM FACTS (counts, installed models, version)."""
    return bool(_LIVE_FACTS_QUESTION_RE.search(str(message or "")))


def build_persona_prompt(message: str) -> str:
    if not persona_enabled():
        return ""
    extra = str(_persona_config().get("extra_instructions") or "").strip()[:800]
    lang = detect_language(message)
    loc = load_backend_locale(lang)
    fallback = PERSONA_AR if lang == "ar" else (PERSONA_EN if lang == "en" else PERSONA_TR)
    base = str(loc.get("persona") or fallback)
    cyber_guard = build_cyber_security_guard(lang) if is_cyber_security_request(message) else ""
    return "\n\n".join(part for part in (base, cyber_guard, extra) if part).strip()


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
    loc = load_backend_locale(language)
    if loc.get("facts_header"):
        lines = [
            str(loc["facts_header"]),
            str(loc.get("facts_product", "")).format(version=APP_VERSION),
        ]
        if plugin_count and loc.get("facts_plugins"):
            lines.append(str(loc["facts_plugins"]).format(plugin_count=plugin_count, action_count=action_count))
        if installed and loc.get("facts_models"):
            lines.append(str(loc["facts_models"]).format(count=len(installed), models=", ".join(installed[:12])))
        if loc.get("facts_core"):
            lines.append(str(loc["facts_core"]))
        if cloud_configured and loc.get("facts_cloud"):
            lines.append(str(loc["facts_cloud"]).format(providers=", ".join(cloud_configured[:8])))
        if answering_model and loc.get("facts_answering_prefix"):
            reason = (
                str(loc.get("facts_reason_sep", " ({reason})")).format(reason=selection_reason)
                if selection_reason
                else ""
            )
            lines.append(str(loc["facts_answering_prefix"]).format(model=answering_model, reason=reason))
        return "\n".join(line for line in lines if line)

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
            "- Native neural core: 511.25M (506M+ DP-CMG 12288-vocab) Sovereign Master Core + "
            "24.55M (8192-vocab) DreamSubcortex (Intel iGPU OpenVINO); "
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
        "- Kendi sinir ağı: 511.25M (506M+ DP-CMG 12288-sözlük) Sovereign ana çekirdek + "
        "24.55M (8192-sözlük) Rüya Alt-Beyni (Intel iGPU OpenVINO); "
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
    r"dosya\s+(?:yazma|okuma)[^.\n]{0,60}(?:doğrudan\s+)?yapamam|yeteneklerimle[^.\n]{0,60}yeteneğim\s+yok|"
    r"sadece\s+metin\s+tabanlı\s+(?:bir\s+)?dil\s+modeli|kod\s+çalıştıramam|internete\s+çıkamam|komut\s+çalıştıramam|"
    r"yapamadığım\s+işler\s+şunlardır[^.\n]*(?:dosya\s+okuma|internete\s+çıkma|komut\s+çalıştırma)|"
    r"i\s+cannot\s+(?:access|interact\s+with)\s+(?:the\s+)?file\s*system|i(?:'m|\s+am)\s+just\s+a\s+text[- ]based)",
    re.IGNORECASE | re.DOTALL,
)


def is_incoherent_text(text: str) -> bool:
    """Detect garbled token salad (e.g. broken BPE merges) outside code blocks."""
    prose = _CODE_FENCE_RE.sub(" ", str(text or ""))
    prose_low = prose.lower()
    prose_no_abs = re.sub(r"\|{1,2}[^|\n]{1,40}\|{1,2}", " ", prose)
    if (
        "ctypes." in prose_low
        or re.search(r"(?:^|\n|\s)return\s+[A-Za-z_]", prose)
        or re.search(r"\|[A-Za-z_]{3,}", prose_no_abs)
        or re.search(r"[A-Za-zçğıöşü]+[\"']\)", prose)
        or re.search(r"\b(?:rüyaere|ruyaere|otonomdi[ğg]im|ornek\s+otonom)\b", prose_low)
    ):
        return True
    words = prose.split()
    if len(words) < 6:
        return False
    suspicious = 0
    for w in words:
        core = w.strip(".,;:!?()[]{}\"'`*")
        if not core:
            continue
        alpha = re.sub(r"[^A-Za-zçğıöşüÇĞİÖŞÜ\u0600-\u06FF]", "", core)
        is_math_subscript = bool(
            re.search(r"[A-Za-z]{1,8}_[A-Za-z0-9]{1,5}", core)
            and not re.search(r"[a-zçğıöşü]{5}_[a-zçğıöşü]{4}", core)
        )
        if (
            (re.search(r"[A-Za-zçğıöşü]_[A-Za-zçğıöşü]", core) and not core.isupper() and not is_math_subscript)
            or w.endswith("_")
            or core.endswith("_")
            or re.search(r"[A-Za-zçğıöşü]:\d|\d[A-Za-zçğıöşü]{3,}", core)
            or re.search(r"[A-ZÇĞİÖŞÜ]{2,}[a-zçğıöşü]{3,}", core)
            or re.search(r"^[a-zçğıöşü]{2,}[A-ZÇĞİÖŞÜ]$", core)
            or re.search(r"[a-zçğıöşü][A-ZÇĞİÖŞÜ][a-zçğıöşü]+[A-ZÇĞİÖŞÜ][a-zçğıöşü]", core)
            or (w.startswith("^T*") or " ^T*" in w)
            or len(alpha) >= 22
            or (len(core) == 1 and core.islower() and core not in {"o", "a", "e", "i", "u", "ı"})
        ):
            suspicious += 1
    return suspicious / max(1, len(words)) >= 0.14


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
    if (
        (user_lang == "tr" and reply_lang != "tr" and len(text) > 60)
        or (user_lang == "en" and reply_lang in {"tr", "ar"} and len(text) > 12)
        or (user_lang == "ar" and reply_lang != "ar" and len(text) > 12)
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
