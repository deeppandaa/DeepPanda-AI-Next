"""Agency-Agents & NEXUS Multi-Agent Doctrine Engine (MIT-compatible).

Integrates key architectural mechanisms inspired by `msitarzewski/agency-agents` (MIT):
1. 18-Division Specialist Taxonomy (`AGENCY_DIVISIONS`) & Frontmatter Agent Parser.
2. NEXUS Scenario Team Rosters (`NEXUS_ROSTERS`: startup_mvp, ai_code_security_audit,
   embedded_scada_firmware, enterprise_feature, incident_response).
3. Structured NEXUS Agent-to-Agent Handoff & QA Verdict Envelopes (`build_nexus_handoff`).
4. Evidence-Forced `Reality Checker` Gate (`evaluate_reality_check` — defaults to `NEEDS_WORK`,
   blocks fantasy approvals, AST syntax errors, stubbed functions, and AI vibe-code CWE flaws).
5. Venture Factory Product, Tiered Pricing & Launch Readiness Auditor (`audit_venture_readiness`).
"""

from __future__ import annotations

import ast
import hashlib
import math
import os
import re
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

AGENCY_DIVISIONS: dict[str, dict[str, str]] = {
    "academic": {"label": "Academic", "tr_label": "Akademik Araştırma", "icon": "GraduationCap", "color": "#8B5CF6"},
    "design": {"label": "Design", "tr_label": "Tasarım & UX", "icon": "PenTool", "color": "#EC4899"},
    "engineering": {"label": "Engineering", "tr_label": "Yazılım & Donanım Mühendisliği", "icon": "Code", "color": "#3B82F6"},
    "finance": {"label": "Finance", "tr_label": "Finans & Mali Analiz", "icon": "DollarSign", "color": "#22C55E"},
    "game-development": {"label": "Game Development", "tr_label": "Oyun Geliştirme", "icon": "Gamepad2", "color": "#A855F7"},
    "gis": {"label": "GIS", "tr_label": "Coğrafi Bilgi Sistemleri", "icon": "Map", "color": "#14B8A6"},
    "healthcare": {"label": "Healthcare", "tr_label": "Sağlık Teknolojileri", "icon": "Stethoscope", "color": "#0D9488"},
    "marketing": {"label": "Marketing", "tr_label": "Pazarlama & Büyüme", "icon": "Megaphone", "color": "#F97316"},
    "paid-media": {"label": "Paid Media", "tr_label": "Performans Reklamcılığı", "icon": "Target", "color": "#EAB308"},
    "product": {"label": "Product", "tr_label": "Ürün Yönetimi", "icon": "Box", "color": "#D946EF"},
    "project-management": {"label": "Project Management", "tr_label": "Proje & Stüdyo Yönetimi", "icon": "ClipboardList", "color": "#0EA5E9"},
    "research": {"label": "Research", "tr_label": "Derin Araştırma", "icon": "Search", "color": "#7C3AED"},
    "sales": {"label": "Sales", "tr_label": "Satış & Gelir", "icon": "TrendingUp", "color": "#10B981"},
    "security": {"label": "Security", "tr_label": "Siber Güvenlik & AppSec", "icon": "ShieldCheck", "color": "#EF4444"},
    "spatial-computing": {"label": "Spatial Computing", "tr_label": "Uzamsal Bilişim & XR", "icon": "Boxes", "color": "#06B6D4"},
    "specialized": {"label": "Specialized", "tr_label": "Özel Uzmanlık & Orkestrasyon", "icon": "Sparkles", "color": "#6366F1"},
    "support": {"label": "Support", "tr_label": "Operasyon & Destek", "icon": "LifeBuoy", "color": "#84CC16"},
    "testing": {"label": "Testing", "tr_label": "Test, Kanıt & Kalite Güvence", "icon": "FlaskConical", "color": "#F59E0B"},
}

NON_DIVISION_DIRS: frozenset[str] = frozenset({
    ".git",
    ".github",
    "integrations",
    "strategy",
    "examples",
    "scripts",
    "docs",
    "node_modules",
    "__pycache__",
})

NEXUS_ROSTERS: dict[str, dict[str, Any]] = {
    "startup_mvp": {
        "slug": "startup_mvp",
        "title": "Startup MVP Build (NEXUS-Sprint)",
        "mode": "NEXUS-Sprint",
        "summary": "Fikirden çalışan ürüne hızlı teslimat; kalite kapısını (Reality Checker) atlamadan uçtan uca geliştirme.",
        "stages": (
            {
                "id": "planner",
                "agent_slug": "project-manager-senior",
                "name": "Kıdemli Proje Yöneticisi & Sprint Önceliklendirici",
                "division": "project-management",
                "routing_area": "planning",
                "instruction": (
                    "İsteği somut teslimatlara, kapsam sınırlarına ve ölçülebilir kabul ölçütlerine (Acceptance Criteria) ayır. "
                    "Henüz kod yazma; her kriterin nasıl kanıtlanacağını belirt."
                ),
            },
            {
                "id": "architect",
                "agent_slug": "engineering-backend-architect",
                "name": "Sistem & UX Mimarı",
                "division": "engineering",
                "routing_area": "source_grounded",
                "instruction": (
                    "Modül sınırlarını, veri şemalarını, hata sözleşmelerini ve güvenlik/izolasyon kurallarını tasarla."
                ),
            },
            {
                "id": "developer",
                "agent_slug": "engineering-senior-developer",
                "name": "Kıdemli Uygulama Geliştirici",
                "division": "engineering",
                "routing_area": "code_change",
                "instruction": (
                    "Kabul ölçütlerini eksiksiz karşılayan, yer tutucu (TODO/pass/NotImplementedError) içermeyen çalışır "
                    "Python kodunu (```python ... ```) ve birim testlerini üret."
                ),
            },
            {
                "id": "reality_checker",
                "agent_slug": "testing-reality-checker",
                "name": "Reality Checker (Kanıt Zorunlu Kalite Kapısı)",
                "division": "testing",
                "routing_area": "code_change",
                "instruction": (
                    "Varsayılan kararın 'NEEDS_WORK' olsun. Hayali 'A+ / kusursuz' onaylarını reddet. "
                    "Kodun tüm kabul ölçütlerini karşıladığını, yer tutucu içermediğini, test ve güvenlik kontrollerini "
                    "somut kanıtla doğrula; eksik varsa düzeltilecek maddeleri açıkça listele, tam ise 'VERDICT: PASS' yaz."
                ),
            },
            {
                "id": "synthesizer",
                "agent_slug": "agents-orchestrator",
                "name": "NEXUS Orkestratör & Teslimat Sentezleyici",
                "division": "specialized",
                "routing_area": "answer",
                "instruction": (
                    "Reality Checker kanıtlarından geçmiş nihai çözümü, doğrulanmış kod/test bloklarını ve "
                    "ölçülebilir teslimat özetini net Türkçe ile birleştir."
                ),
            },
        ),
    },
    "ai_code_security_audit": {
        "slug": "ai_code_security_audit",
        "title": "AI & Vibe-Code CWE Güvenlik Denetimi (NEXUS-Hardening)",
        "mode": "NEXUS-Hardening",
        "summary": (
            "Yapay zekâ asistanlarının sık ürettiği gömülü sırlar (CWE-798), eksik kiracı izolasyonu (CWE-284), "
            "SQL enjeksiyonu/NULL tuzakları (CWE-89) ve prompt-injection açıklarını (CWE-77) avlar ve yamalar."
        ),
        "stages": (
            {
                "id": "planner",
                "agent_slug": "security-architect",
                "name": "Güvenlik Mimarı (Tehdit Modelleme)",
                "division": "security",
                "routing_area": "planning",
                "instruction": (
                    "Hedef kod/istekteki güven sınırlarını, kiracı izolasyonu (owner_user_id/RLS), kimlik doğrulama, "
                    "gizli anahtar ve komut/sorgu yüzeylerini tehdit modeli olarak çıkar."
                ),
            },
            {
                "id": "architect",
                "agent_slug": "security-ai-generated-code-auditor",
                "name": "AI Üretimi Kod Güvenlik Denetçisi (CWE Avcısı)",
                "division": "security",
                "routing_area": "source_grounded",
                "instruction": (
                    "Demo odaklı kısayolları yakala: sabit kodlanmış API anahtarları (CWE-798), parametresiz SQL / NOT IN "
                    "tuzakları (CWE-89), kabuk enjeksiyonu (CWE-78), eksik kiracı filtresi (CWE-284) ve sistem istemine "
                    "doğrudan kullanıcı verisi ekleme (CWE-77) noktalarını CWE kodlarıyla eşle."
                ),
            },
            {
                "id": "developer",
                "agent_slug": "security-appsec-engineer",
                "name": "AppSec Yama Mühendisi",
                "division": "security",
                "routing_area": "code_change",
                "instruction": (
                    "Tespit edilen tüm CWE bulgularını kapatan, savunmacı, parametreli ve güvenli Python uygulamasını "
                    "(```python ... ```) ve saldırı vektörlerini doğrulayan güvenlik testlerini üret."
                ),
            },
            {
                "id": "reality_checker",
                "agent_slug": "testing-reality-checker",
                "name": "Reality Checker (Güvenlik Yeniden Tarama Kapısı)",
                "division": "testing",
                "routing_area": "code_change",
                "instruction": (
                    "Varsayılan kararın 'NEEDS_WORK' olsun. Yamalı kodda hiçbir gömülü sır, eval/exec, shell=True, "
                    "güvensiz SQL veya yer tutucu kalmadığını denetle. Kanıt tam ise 'VERDICT: PASS', değilse 'VERDICT: NEEDS_WORK' döndür."
                ),
            },
            {
                "id": "synthesizer",
                "agent_slug": "security-compliance-auditor",
                "name": "Güvenlik & Uyumluluk Sentezleyici",
                "division": "security",
                "routing_area": "answer",
                "instruction": (
                    "CWE bulgu-yama matrisini, doğrulanmış güvenli nihai kod bloklarını ve kalan operasyonel önerileri Türkçe raporla."
                ),
            },
        ),
    },
    "embedded_scada_firmware": {
        "slug": "embedded_scada_firmware",
        "title": "Deterministik Gömülü & SCADA RTU/PLC Mühendisliği (NEXUS-Embedded)",
        "mode": "NEXUS-Embedded",
        "summary": (
            "STM32, ESP32, RP2040 ve IEC 61131-3 PLC sistemleri için statik bellekli, watchdog korumalı, "
            "NC E_STOP mandallı ve NAMUR NE43 uyumlu deterministik kontrol/firmware hattı."
        ),
        "stages": (
            {
                "id": "planner",
                "agent_slug": "engineering-iot-fleet-engineer",
                "name": "Endüstriyel Saha & Donanım Planlayıcı",
                "division": "engineering",
                "routing_area": "planning",
                "instruction": (
                    "Hedef MCU/PLC kısıtlarını, G/Ç pinlerini, Modbus yazmaç adreslerini, tarama çevrimi süresini "
                    "ve fiziksel NC E_STOP / arıza-güvenli (fail-safe) gereksinimlerini çıkar."
                ),
            },
            {
                "id": "architect",
                "agent_slug": "engineering-embedded-firmware-engineer",
                "name": "Gömülü Firmware & RTOS Mimarı",
                "division": "engineering",
                "routing_area": "source_grounded",
                "instruction": (
                    "Başlatma (init) sonrası dinamik bellek ayırma (malloc/new) yasağı, sonsuz bloklama yasağı, "
                    "donanım watchdog besleme, NAMUR NE43 (3.6-21.0 mA) arıza algılama ve CRC-16 bütünlük kurallarını tasarla."
                ),
            },
            {
                "id": "developer",
                "agent_slug": "engineering-embedded-firmware-engineer",
                "name": "Deterministik Firmware & Simülasyon Geliştirici",
                "division": "engineering",
                "routing_area": "code_change",
                "instruction": (
                    "Mimarideki tüm donanım güvenliği kurallarına uyan deterministik kontrol/simülasyon kodunu "
                    "ve sınır değer (E_STOP, tel kopması <3.6mA, taşma >21mA) doğrulama testlerini üret."
                ),
            },
            {
                "id": "reality_checker",
                "agent_slug": "testing-reality-checker",
                "name": "Reality Checker (Donanım & Saha Güvenlik Kapısı)",
                "division": "testing",
                "routing_area": "code_change",
                "instruction": (
                    "Varsayılan kararın 'NEEDS_WORK' olsun. Dinamik bellek, sonsuz döngü zaman aşımı eksikliği, "
                    "E_STOP atlaması veya eksik sınır testi varsa reddet; tam kanıt varsa 'VERDICT: PASS' döndür."
                ),
            },
            {
                "id": "synthesizer",
                "agent_slug": "agents-orchestrator",
                "name": "Saha Devreye Alma (Commissioning) Sentezleyici",
                "division": "specialized",
                "routing_area": "answer",
                "instruction": (
                    "Doğrulanmış kontrol/firmware kodunu, yazmaç tablosunu ve saha devreye alma kontrol listesini Türkçe sun."
                ),
            },
        ),
    },
    "enterprise_feature": {
        "slug": "enterprise_feature",
        "title": "Kurumsal Özellik & Minimum Etki Mühendisliği (NEXUS-Sprint)",
        "mode": "NEXUS-Sprint",
        "summary": "Mevcut üretim sistemine geriye dönük uyumluluğu bozmadan modüler özellik ve regresyon testi ekler.",
        "stages": (
            {
                "id": "planner",
                "agent_slug": "product-sprint-prioritizer",
                "name": "Ürün Sprint Önceliklendirici",
                "division": "product",
                "routing_area": "planning",
                "instruction": "Mevcut sözleşmeleri bozmayan minimum kapsamı ve ölçülebilir kabul ölçütlerini tanımla.",
            },
            {
                "id": "architect",
                "agent_slug": "engineering-software-architect",
                "name": "Kurumsal Yazılım Mimarı",
                "division": "engineering",
                "routing_area": "source_grounded",
                "instruction": "Geriye dönük uyumluluk, şema evrimi, hata yönetimi ve gözlemlenebilirlik sınırlarını tasarla.",
            },
            {
                "id": "developer",
                "agent_slug": "engineering-minimal-change-engineer",
                "name": "Minimum Değişiklik Mühendisi",
                "division": "engineering",
                "routing_area": "code_change",
                "instruction": "Yan etkisiz, temiz tipli uygulama kodunu ve regresyon testlerini üret.",
            },
            {
                "id": "reality_checker",
                "agent_slug": "testing-api-tester",
                "name": "API & Regresyon Reality Checker",
                "division": "testing",
                "routing_area": "code_change",
                "instruction": "Sözleşme kırılmalarını, uç durumları ve test kanıtlarını denetle; tam ise 'VERDICT: PASS' döndür.",
            },
            {
                "id": "synthesizer",
                "agent_slug": "engineering-technical-writer",
                "name": "Teknik Yayın Sentezleyici",
                "division": "engineering",
                "routing_area": "answer",
                "instruction": "Nihai doğrulanmış kodu, geçiş notlarını ve doğrulama özetini Türkçe birleştir.",
            },
        ),
    },
    "incident_response": {
        "slug": "incident_response",
        "title": "Canlı Arıza Müdahale & Geri Alma (NEXUS-Micro)",
        "mode": "NEXUS-Micro",
        "summary": "Üretim arızalarında kök neden analizi, güvenli geri alma (rollback) ve kalıcı önleyici yama üretir.",
        "stages": (
            {
                "id": "planner",
                "agent_slug": "engineering-incident-response-commander",
                "name": "Olay Müdahale Komutanı",
                "division": "engineering",
                "routing_area": "planning",
                "instruction": "Etki alanını (blast radius), acil durdurma/izolasyon adımlarını ve doğrulama kriterlerini belirle.",
            },
            {
                "id": "architect",
                "agent_slug": "engineering-database-reliability-engineer",
                "name": "Güvenilirlik & Veri Bütünlüğü Mimarı",
                "division": "engineering",
                "routing_area": "source_grounded",
                "instruction": "Kök nedeni, veri kaybı riskini ve %100 geri alınabilir (reversible) onarım stratejisini tasarla.",
            },
            {
                "id": "developer",
                "agent_slug": "engineering-sre",
                "name": "SRE Onarım Geliştirici",
                "division": "engineering",
                "routing_area": "code_change",
                "instruction": "Kök nedeni gideren güvenli onarım + geri alma kodunu ve arızayı yeniden üreten regresyon testini yaz.",
            },
            {
                "id": "reality_checker",
                "agent_slug": "testing-reality-checker",
                "name": "Reality Checker (Olay Kapanış Kapısı)",
                "division": "testing",
                "routing_area": "code_change",
                "instruction": "Onarımın geri alınabilirliğini, yan etkisizliğini ve regresyon test kanıtını denetle ('VERDICT: PASS' / 'NEEDS_WORK').",
            },
            {
                "id": "synthesizer",
                "agent_slug": "project-management-studio-operations",
                "name": "Post-Mortem & Runbook Sentezleyici",
                "division": "project-management",
                "routing_area": "answer",
                "instruction": "Kök neden özetini, doğrulanmış onarım kodunu ve kalıcı önleme adımlarını Türkçe sun.",
            },
        ),
    },
}

_PY_BLOCK_RE = re.compile(r"```(?:python|py)\s*\n(.*?)```", re.DOTALL | re.IGNORECASE)
_ANY_CODE_BLOCK_RE = re.compile(r"```([a-zA-Z0-9_+-]*)\s*\n(.*?)```", re.DOTALL)

_FANTASY_APPROVAL_RE = re.compile(
    r"(?:\b(?:9[89]|100)\s*/\s*100\b|\bA\+\b|zero\s+issues\s+found|sıfır\s+hata\s+bulundu|"
    r"100%\s+production\s+ready|%100\s+üretime\s+hazır|kusursuz\s+ve\s+eksiksiz)",
    re.IGNORECASE,
)

_STUB_BODY_RE = re.compile(
    r"(?:\bTODO\b|\bFIXME\b|raise\s+NotImplementedError|pass\s*#\s*(?:todo|implement|placeholder))",
    re.IGNORECASE,
)

_CWE_RULES: tuple[tuple[str, str, str, re.Pattern[str]], ...] = (
    (
        "CWE-798",
        "high",
        "Sabit kodlanmış gizli anahtar / API jetonu tespit edildi.",
        re.compile(
            r"(?:\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{16,}\b|\bgh[pousr]_[A-Za-z0-9]{20,}\b|"
            r"\bAKIA[0-9A-Z]{16}\b|(?:api_key|secret_key|access_token|password)\s*=\s*['\"][^'\"]{10,}['\"])",
            re.IGNORECASE,
        ),
    ),
    (
        "CWE-95",
        "high",
        "Güvensiz dinamik kod yürütme (`eval` / `exec`) tespit edildi.",
        re.compile(r"\b(?:eval|exec)\s*\("),
    ),
    (
        "CWE-78",
        "high",
        "Kabuk enjeksiyonuna açık `shell=True` alt süreç çağrısı tespit edildi.",
        re.compile(r"\bsubprocess\.(?:run|Popen|call|check_output|check_call)\b[^;\n]*\bshell\s*=\s*True\b"),
    ),
    (
        "CWE-502",
        "high",
        "Güvenilmeyen veri serileştirme (`pickle.loads` / `yaml.load` SafeLoader olmadan) tespit edildi.",
        re.compile(r"\bpickle\.loads?\s*\("),
    ),
    (
        "CWE-89",
        "high",
        "Parametresiz f-string SQL birleştirme veya NULL tuzaklı `NOT IN (SELECT ...)` sorgusu tespit edildi.",
        re.compile(
            r"(?:f\"[^\n\"]*(?:SELECT|UPDATE|DELETE|INSERT)\b[^\n\"]*\{|"
            r"f'[^\n']*(?:SELECT|UPDATE|DELETE|INSERT)\b[^\n']*\{|"
            r"\bNOT\s+IN\s*\(\s*SELECT\b)",
            re.IGNORECASE,
        ),
    ),
)

_EMBEDDED_DYN_MEM_RE = re.compile(r"\b(?:malloc|calloc|realloc)\s*\(|\bnew\s+[A-Z][A-Za-z0-9_]*\s*[\(\[]")

_SAFE_STDLIB_TEST_MODULES: frozenset[str] = frozenset({
    "abc",
    "base64",
    "bisect",
    "collections",
    "contextlib",
    "copy",
    "dataclasses",
    "datetime",
    "decimal",
    "enum",
    "fractions",
    "hashlib",
    "heapq",
    "hmac",
    "itertools",
    "json",
    "math",
    "re",
    "statistics",
    "string",
    "textwrap",
    "time",
    "typing",
    "unittest",
    "uuid",
})

_FORBIDDEN_SANDBOX_CALLS: frozenset[str] = frozenset({
    "open",
    "eval",
    "exec",
    "compile",
    "__import__",
    "input",
    "breakpoint",
    "getattr",
    "setattr",
    "delattr",
    "globals",
    "locals",
    "vars",
})

_FORBIDDEN_SANDBOX_NAMES: frozenset[str] = frozenset({
    "__builtins__",
    "__import__",
    "__loader__",
    "__spec__",
})


def _try_isolated_stdlib_self_test(py_blocks: list[str]) -> tuple[bool, str]:
    """Safely execute self-contained pure-stdlib Python unit tests in `-I` isolated mode.

    Returns `(ran, error_or_ok_summary)`:
    - `(False, "")` if imports/calls are outside the pure-stdlib allowlist (skip execution safely).
    - `(True, "")` if executed and exited with code 0.
    - `(True, "<failure details>")` if executed and unit tests / assertions failed!
    """
    if not py_blocks:
        return False, ""
    if os.getenv("DEEPPANDA_PUBLIC_WEB_MODE", "").strip().lower() in {"1", "true", "yes", "on"}:
        return False, ""
    combined = "\n\n".join(py_blocks)
    if not re.search(r"\b(?:unittest|assert\b|assertEqual|TestCase)\b", combined):
        return False, ""
    try:
        tree = ast.parse(combined)
    except SyntaxError:
        return False, ""

    uses_unittest = False
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                root_mod = parts[0]
                if root_mod not in _SAFE_STDLIB_TEST_MODULES:
                    return False, ""
                if root_mod == "unittest":
                    if len(parts) > 1:
                        return False, ""
                    uses_unittest = True
        elif isinstance(node, ast.ImportFrom):
            parts = (node.module or "").split(".")
            root_mod = parts[0]
            if node.level != 0 or root_mod not in _SAFE_STDLIB_TEST_MODULES:
                return False, ""
            if root_mod == "unittest":
                if len(parts) > 1 or any(a.name not in {"TestCase", "main"} for a in node.names):
                    return False, ""
                uses_unittest = True
        elif (
            (isinstance(node, ast.Name) and node.id in _FORBIDDEN_SANDBOX_NAMES)
            or (
                isinstance(node, ast.Attribute)
                and (node.attr.startswith("__") or node.attr in {"open", "system", "popen", "loader", "mock"})
            )
            or (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in _FORBIDDEN_SANDBOX_CALLS
            )
        ):
            return False, ""

    runner_src = combined
    if uses_unittest and "unittest.main" not in runner_src:
        runner_src += '\n\nif __name__ == "__main__":\n    unittest.main()\n'

    try:
        with tempfile.TemporaryDirectory(prefix="dp-rc-test-") as td:
            script = Path(td) / "rc_verify.py"
            script.write_text(runner_src, encoding="utf-8")
            clean_env = {
                k: os.environ[k]
                for k in ("PATH", "SYSTEMROOT", "WINDIR")
                if k in os.environ
            }
            clean_env.update({
                "PYTHONUTF8": "1",
                "PYTHONDONTWRITEBYTECODE": "1",
                "TEMP": td,
                "TMP": td,
            })
            proc = subprocess.run(
                [sys.executable, "-I", str(script)],
                cwd=td,
                env=clean_env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=6,
                check=False,
            )
    except subprocess.TimeoutExpired:
        return True, "İzole Python test koşumu 6 saniyede zaman aşımına uğradı (olası sonsuz döngü)."
    except OSError:
        return False, ""

    if proc.returncode == 0:
        return True, ""
    tail = "\n".join((proc.stdout + "\n" + proc.stderr).strip().splitlines()[-8:])[:420]
    return True, f"İzole çalışma zamanı birim testi başarısız oldu (çıkış={proc.returncode}): {tail}"


def utc_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def list_nexus_rosters() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for slug, spec in NEXUS_ROSTERS.items():
        out.append(
            {
                "slug": slug,
                "title": spec["title"],
                "mode": spec["mode"],
                "summary": spec["summary"],
                "stage_count": len(spec["stages"]),
                "stages": [
                    {
                        "id": st["id"],
                        "agent_slug": st["agent_slug"],
                        "name": st["name"],
                        "division": st["division"],
                        "division_label": AGENCY_DIVISIONS.get(st["division"], {}).get("tr_label", st["division"]),
                        "routing_area": st["routing_area"],
                    }
                    for st in spec["stages"]
                ],
            }
        )
    return out


def extract_acceptance_criteria(plan_text: str, *, max_items: int = 8) -> list[str]:
    criteria: list[str] = []
    for raw_line in plan_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        cleaned = re.sub(r"^(?:[-*•]|\d+[.)])\s*(?:\[[ xX]\]\s*)?", "", line).strip()
        if cleaned != line and len(cleaned) >= 8:
            criteria.append(cleaned[:240])
            if len(criteria) >= max_items:
                break
    if not criteria and plan_text.strip():
        sentences = [s.strip() for s in re.split(r"[.\n]+", plan_text.strip()) if len(s.strip()) >= 10]
        criteria = [s[:240] for s in sentences[: min(4, max_items)]]
    return criteria


def build_nexus_handoff(
    *,
    from_agent: str,
    from_division: str,
    to_agent: str,
    to_division: str,
    phase: str,
    summary: str,
    acceptance_criteria: list[str] | None = None,
    evidence: list[str] | None = None,
    blocking_issues: list[str] | None = None,
    verdict: str = "HANDOFF",
    attempt: int = 1,
    priority: str = "High",
) -> dict[str, Any]:
    ts = utc_iso()
    digest = hashlib.sha256(f"{from_agent}:{to_agent}:{phase}:{attempt}:{summary[:200]}".encode()).hexdigest()[:12]
    return {
        "handoff_id": f"nxs-{digest}",
        "from_agent": from_agent,
        "from_division": from_division,
        "to_agent": to_agent,
        "to_division": to_division,
        "phase": phase,
        "priority": priority,
        "attempt": attempt,
        "verdict": verdict,
        "timestamp": ts,
        "summary": summary.strip()[:2_500],
        "acceptance_criteria": list(acceptance_criteria or [])[:10],
        "evidence": list(evidence or [])[:12],
        "blocking_issues": list(blocking_issues or [])[:12],
    }


def render_handoff_markdown(handoff: dict[str, Any]) -> str:
    verdict = handoff.get("verdict", "HANDOFF")
    header = (
        f"# NEXUS QA Verdict: {verdict}"
        if verdict in {"PASS", "NEEDS_WORK", "FAIL"}
        else "# NEXUS Handoff Document"
    )
    lines = [
        header,
        f"- From: {handoff['from_agent']} ({handoff['from_division']})",
        f"- To: {handoff['to_agent']} ({handoff['to_division']})",
        f"- Phase: {handoff['phase']} | Attempt: {handoff.get('attempt', 1)} | Priority: {handoff.get('priority', 'High')}",
        "",
        "## Durum Özeti",
        handoff.get("summary", ""),
    ]
    criteria = handoff.get("acceptance_criteria") or []
    if criteria:
        lines.append("\n## Kabul Ölçütleri")
        lines.extend(f"- [ ] {item}" for item in criteria)
    evidence = handoff.get("evidence") or []
    if evidence:
        lines.append("\n## Kanıtlar")
        lines.extend(f"- [x] {item}" for item in evidence)
    issues = handoff.get("blocking_issues") or []
    if issues:
        lines.append("\n## Düzeltilmesi Zorunlu Bulgular (Blocking Issues)")
        lines.extend(f"- [!] {item}" for item in issues)
    return "\n".join(lines)


def _has_ast_empty_function_stub(tree: ast.AST) -> list[str]:
    stubs: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            # Skip docstring if sole statement is followed by pass/...
            effective = (
                body[1:]
                if (
                    len(body) >= 2
                    and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)
                )
                else body
            )
            if len(effective) == 1:
                stmt = effective[0]
                if isinstance(stmt, ast.Pass) and not node.name.startswith("_"):
                    stubs.append(f"Fonksiyon '{node.name}' yalnızca `pass` içeriyor (tamamlanmamış gövde).")
                elif (
                    isinstance(stmt, ast.Expr)
                    and isinstance(stmt.value, ast.Constant)
                    and stmt.value.value is Ellipsis
                ):
                    stubs.append(f"Fonksiyon '{node.name}' yalnızca `...` yer tutucusu içeriyor.")
    return stubs


def evaluate_reality_check(
    candidate_text: str,
    *,
    reviewer_text: str = "",
    roster: str = "startup_mvp",
    require_code: bool = False,
) -> dict[str, Any]:
    """Deterministic Evidence-Forced Reality Checker (`testing-reality-checker` doctrine).

    Defaults to `NEEDS_WORK` until concrete evidence and zero blocking flaws are verified.
    """
    text = str(candidate_text or "")
    rev = str(reviewer_text or "")
    combined_for_fantasy = f"{text}\n{rev}"

    evidence_items: list[str] = []
    blocking_issues: list[str] = []
    cwe_findings: list[dict[str, str]] = []
    fantasy_flags: list[str] = []

    if not text.strip():
        return {
            "verdict": "NEEDS_WORK",
            "default_posture": "NEEDS_WORK",
            "realistic_grade": "F",
            "score": 0.0,
            "evidence_items": [],
            "blocking_issues": ["Aday çıktı tamamen boş."],
            "cwe_findings": [],
            "fantasy_flags": [],
        }

    py_blocks = [b.strip() for b in _PY_BLOCK_RE.findall(text) if b.strip()]
    any_blocks = [(lang.lower(), body.strip()) for lang, body in _ANY_CODE_BLOCK_RE.findall(text) if body.strip()]

    if require_code and not any_blocks:
        blocking_issues.append("Kod çıktısı istendi ancak doğrulanabilir kod bloğu (```...```) üretilmedi.")

    valid_py_count = 0
    has_test_evidence = False
    for idx, block in enumerate(py_blocks, start=1):
        try:
            tree = ast.parse(block)
            valid_py_count += 1
            stubs = _has_ast_empty_function_stub(tree)
            blocking_issues.extend(stubs)
            if re.search(r"\b(?:unittest|pytest|assert\b|assertEqual|TestCase)\b", block):
                has_test_evidence = True
        except SyntaxError as exc:
            blocking_issues.append(f"Python kod bloğu #{idx} sözdizimi hatası içeriyor: {exc.msg} (satır {exc.lineno}).")

    if valid_py_count > 0:
        evidence_items.append(f"{valid_py_count} adet Python kod bloğu `ast.parse` doğrulamasından geçti.")
    elif any_blocks:
        langs = ", ".join(sorted({lang or "code" for lang, _ in any_blocks}))
        evidence_items.append(f"{len(any_blocks)} adet yapılandırılmış kod bloğu ({langs}) mevcut.")

    if has_test_evidence:
        evidence_items.append("Birim test / `assert` doğrulama ifadeleri kod içinde kanıtlandı.")
        if valid_py_count == len(py_blocks) and not blocking_issues:
            ran_sandbox, sandbox_err = _try_isolated_stdlib_self_test(py_blocks)
            if ran_sandbox:
                if sandbox_err:
                    blocking_issues.append(sandbox_err)
                else:
                    evidence_items.append("İzole Python (`-I`) çalışma zamanı birim testleri 0 hata ile çalıştı ve geçti.")

    # Check stub markers inside code blocks
    for idx, (_lang, body) in enumerate(any_blocks, start=1):
        if _STUB_BODY_RE.search(body):
            blocking_issues.append(
                f"Kod bloğu #{idx} tamamlanmamış yer tutucu (`TODO` / `FIXME` / `NotImplementedError`) içeriyor."
            )

    # CWE static security scan across candidate code/text
    scan_target = "\n\n".join(body for _lang, body in any_blocks) if any_blocks else text
    for cwe_id, severity, message, pattern in _CWE_RULES:
        match = pattern.search(scan_target)
        if match:
            snippet = match.group(0)[:60]
            cwe_findings.append({"cwe": cwe_id, "severity": severity, "message": message, "evidence": snippet})
            blocking_issues.append(f"[{cwe_id}] {message}")

    if roster == "embedded_scada_firmware" and scan_target and _EMBEDDED_DYN_MEM_RE.search(scan_target):
        cwe_findings.append(
            {
                "cwe": "CWE-400",
                "severity": "high",
                "message": "Deterministik gömülü/RTOS modunda çalışma zamanı dinamik bellek (`malloc`/`new`) yasaktır.",
                "evidence": _EMBEDDED_DYN_MEM_RE.search(scan_target).group(0)[:40],  # type: ignore[union-attr]
            }
        )
        blocking_issues.append("[CWE-400] Gömülü/SCADA modunda dinamik bellek ayırma (`malloc`/`new`) tespit edildi.")

    # Anti-Fantasy check: inflated claims without matching verification evidence
    for m in _FANTASY_APPROVAL_RE.finditer(combined_for_fantasy):
        phrase = m.group(0)
        if valid_py_count == 0 or not has_test_evidence or blocking_issues:
            fantasy_flags.append(f"Kanıtsız abartılı onay ifadesi yakalandı: '{phrase}'")

    if fantasy_flags and not evidence_items:
        blocking_issues.append(
            "Hayali onay (Fantasy Approval) reddedildi: Somut kod/test/yapısal kanıt olmadan mükemmellik iddiası."
        )

    # Structured structure evidence for non-code prose tasks
    if not any_blocks and len(text.strip()) >= 120:
        structured_markers = len(re.findall(r"(?:^#{1,4}\s+\S+|^\s*[-*]\s+\S+|^\s*\d+[.)]\s+\S+)", text, re.MULTILINE))
        if structured_markers >= 3:
            evidence_items.append(f"Yapılandırılmış teknik analiz ({structured_markers} maddeli kanıt/adım yapısı) doğrulandı.")

    # Incorporate explicit reviewer rejection signals
    rev_upper = rev.upper()
    if rev.strip():
        if "VERDICT: NEEDS_WORK" in rev_upper or "VERDICT: FAIL" in rev_upper:
            blocking_issues.append("Bağımsız denetçi (Reality Checker) 'NEEDS_WORK' kararı verdi.")
            for raw_line in rev.splitlines():
                stripped = raw_line.strip()
                if stripped.startswith(("- [!]", "- [ ]", "BLOCKING:", "EKSİK:", "HATA:")):
                    blocking_issues.append(stripped[:220])
        elif "VERDICT: PASS" in rev_upper and not blocking_issues:
            evidence_items.append("Bağımsız denetçi (Reality Checker) kanıt kontrolünü onayladı (VERDICT: PASS).")

    # Default to NEEDS_WORK unless zero blocking issues AND >=1 concrete evidence item
    verdict = "PASS" if (not blocking_issues and not cwe_findings and len(evidence_items) >= 1) else "NEEDS_WORK"

    score = 55.0
    if valid_py_count > 0:
        score += 18.0
    if has_test_evidence:
        score += 14.0
    if len(evidence_items) >= 2:
        score += 6.0
    score -= 22.0 * len(cwe_findings)
    score -= 15.0 * max(0, len(blocking_issues) - len(cwe_findings))
    score -= 8.0 * len(fantasy_flags)
    score = round(max(0.0, min(96.0, score)), 1)

    if verdict != "PASS":
        realistic_grade = "D" if score < 45 else "C"
    elif score >= 88 and has_test_evidence:
        realistic_grade = "A-"
    elif score >= 78:
        realistic_grade = "B+"
    else:
        realistic_grade = "B"

    return {
        "verdict": verdict,
        "default_posture": "NEEDS_WORK",
        "realistic_grade": realistic_grade,
        "score": score,
        "python_blocks_verified": valid_py_count,
        "has_test_evidence": has_test_evidence,
        "evidence_items": evidence_items,
        "blocking_issues": list(dict.fromkeys(blocking_issues)),
        "cwe_findings": cwe_findings,
        "fantasy_flags": fantasy_flags,
    }


def audit_venture_readiness(
    venture_info: dict[str, Any],
    venture_path: Path,
    *,
    fx_try_per_usd: float = 36.0,
) -> dict[str, Any]:
    """NEXUS Startup-MVP + Specialized Pricing Analyst + Reality Checker audit for Venture Factory."""
    app_file = venture_path / "app.py"
    guard_file = venture_path / "license_guard.py"
    app_code = app_file.read_text(encoding="utf-8", errors="replace") if app_file.is_file() else ""
    guard_code = guard_file.read_text(encoding="utf-8", errors="replace") if guard_file.is_file() else ""

    wrapped = f"```python\n{app_code}\n```" if app_code.strip() else ""
    rc = evaluate_reality_check(wrapped, roster="ai_code_security_audit", require_code=True)

    base_try = float(venture_info.get("price_try") or 299.0)
    if not math.isfinite(base_try) or base_try <= 0:
        base_try = 299.0
    fx = fx_try_per_usd if (math.isfinite(fx_try_per_usd) and fx_try_per_usd > 0) else 36.0
    annual_usd = max(9.0, round(base_try / fx, 2))
    monthly_usd = max(5.0, round(annual_usd / 8.5, 2))
    lifetime_usd = round(annual_usd * 2.4, 2)

    pricing_tiers = [
        {
            "tier": "Starter Monthly",
            "plan": "monthly",
            "price_try": round(base_try / 8.5, 2),
            "price_usd": monthly_usd,
            "positioning": "Düşük sürtünmeli bireysel başlangıç aboneliği",
        },
        {
            "tier": "Pro Annual (Anchor)",
            "plan": "annual",
            "price_try": round(base_try, 2),
            "price_usd": annual_usd,
            "positioning": "Ana gelir çıpası (~3.5 ay fiyat avantajı + VANA1 çevrimdışı lisans)",
        },
        {
            "tier": "Enterprise Lifetime",
            "plan": "lifetime",
            "price_try": round(base_try * 2.4, 2),
            "price_usd": lifetime_usd,
            "positioning": "Tek seferlik kurumsal/ömür boyu paket + öncelikli güncelleme",
        },
    ]

    has_ed25519_guard = "Ed25519PublicKey" in guard_code and "VANA1" in guard_code
    has_cli_entrypoint = "def main" in app_code
    desc = str(venture_info.get("description") or "").strip()
    has_clear_value_prop = len(desc) >= 12
    packaged = bool(venture_info.get("package_file") or venture_info.get("exe_file") or venture_info.get("gumroad_bundle"))

    checklist = [
        {"id": "ast_syntax_clean", "passed": rc["python_blocks_verified"] >= 1 and not rc["cwe_findings"], "label": "AST sözdizimi ve CWE güvenlik taraması temiz"},
        {"id": "ed25519_license_guard", "passed": has_ed25519_guard, "label": "Çevrimdışı Ed25519 VANA1 lisans koruması bağlı"},
        {"id": "cli_or_app_entrypoint", "passed": has_cli_entrypoint, "label": "Çalıştırılabilir `main()` giriş noktası mevcut"},
        {"id": "value_proposition", "passed": has_clear_value_prop, "label": "Ürün değer önerisi ve açıklama tanımlı"},
        {"id": "distribution_artifact", "passed": packaged, "label": "Dağıtım paketi (.zip / .exe / Gumroad bundle) hazır"},
    ]

    blocking: list[str] = list(rc["blocking_issues"])
    if not has_ed25519_guard:
        blocking.append("`license_guard.py` içinde Ed25519 `VANA1` doğrulaması eksik.")
    if not has_cli_entrypoint:
        blocking.append("`app.py` içinde standart `main()` giriş noktası bulunamadı.")

    passed_checks = sum(1 for item in checklist if item["passed"])
    readiness_score = round((passed_checks / len(checklist)) * 100.0, 1)
    launch_verdict = "PASS" if not blocking else "NEEDS_WORK"

    return {
        "venture": venture_info.get("name", venture_path.name),
        "title": venture_info.get("title", ""),
        "nexus_roster": "startup_mvp",
        "launch_verdict": launch_verdict,
        "readiness_score": readiness_score,
        "reality_check": rc,
        "pricing_strategy": {
            "analyst_role": "specialized-pricing-analyst",
            "anchor_plan": "annual",
            "tiers": pricing_tiers,
            "estimated_gross_margin_pct": 94.0,
        },
        "checklist": checklist,
        "blocking_issues": blocking,
    }
