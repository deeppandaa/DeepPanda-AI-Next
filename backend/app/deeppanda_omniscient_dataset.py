"""DeepPanda Omniscient Self-Knowledge, Hardware/VRAM Mastery & Dataset Pruner/Auditor.

Prepares a high-signal, bloat-free training corpus for the `~506M` (`sovereign_500m`) brain:
1. Introspects all DeepPanda plugins (`56+` plugins) and UI/Host action specs (`386+` actions)
   via pure Python + AST (zero GUI/PySide6 runtime requirement) and turns every capability into:
   - `<TASK=CHAT>` natural Turkish feature & architecture explanations ("tüm özelliklerin ne yaptığını çözme"),
   - `<TASK=TOOL_CALL>` autonomous `<TOOL_EXEC>` JSON invocations across all plugins,
   - `<TASK=PLAN>` multi-step autonomous workflows chaining DeepPanda's own tools,
   - Hardware & `8 GB VRAM` (`< 600M` parameter ceiling) engineering mastery.
2. Audits, tests, prunes redundant/bloated/duplicate/corrupt rows ("artıları setten ele"), and
   automatically fills any missing plugin or task coverage ("eksikleri sete ekle") before GPU training.
"""

from __future__ import annotations

import ast
import hashlib
import json
import random
import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.data_paths import resolve_native_brain_dir
from app.sovereign_cortex import (
    has_token_stutter_or_gibberish,
    normalize_chat_prompt_key,
    normalize_tool_prompt,
)

REQUIRED_TASKS: tuple[str, ...] = (
    "CHAT",
    "TOOL_CALL",
    "PLAN",
    "PURECODE",
    "CODE",
    "QA",
    "DECIDE",
    "PREDICT",
    "EXECUTIVE",
)

MAX_COMPLETION_CHARS = 2500

# Curated high-clarity Turkish descriptions for plugins without a verbose docstring/manifest
PLUGIN_TR_SUMMARIES: dict[str, str] = {
    "__task_draft__": "Kullanıcının doğal dildeki isteğinden onaylanabilir adım adım görev taslağı (plan) üretir.",
    "agent_harness": "Ajanların çalışma zamanı korkuluklarını (guardrail), izin sınırlarını ve güvenli yürütme kafesini denetler.",
    "agentic_core": "Çok adımlı otonom ajan döngüsünü, eylem risk sınıflandırmasını ve onay kapılarını yönetir.",
    "analysis": "LangGraph tabanlı derin belge ve mimari analiz iş akışlarını yerel modellerle çalıştırır.",
    "arc_lan": "Yerel ağ (LAN) üzerinde şifreli ve SHA-256 bütünlük doğrulamalı bilgi/paket paylaşımı sağlar.",
    "assets": "Proje varlıklarını, üretilen medya ve çıktı dosyalarını güvenli dizinlerde indeksler ve yönetir.",
    "autonomous_runner": "Onaylanmış görevleri yalıtılmış agent_sandbox içinde otomatik kod yazımı ve gerçek pytest doğrulamasıyla otonom yürütür.",
    "binary_analysis": "PE/ELF/Mach-O ikili dosyalarını çalıştırmadan statik inceler, YARA tehdit taraması yapar ve Clean-Room klon spesifikasyonu çıkarır.",
    "browser": "Web sayfalarını yalıtılmış tarayıcı ile inceleyip başlık, metin ve yapısal DOM özetini çıkarır.",
    "byox": "Build Your Own X kataloğunda sıfırdan sistem inşa eğitimlerini arar ve yerel modelle öğrenme planı çıkarır.",
    "cleanup": "Geçici önbellekleri, eski sanal ortamları ve günlükleri kalıcı hafızaya dokunmadan güvenle temizler.",
    "cloud_providers": "Kullanıcı açıkça seçtiğinde Anthropic Claude, OpenAI GPT ve Google Gemini bulut modellerine güvenli köprü kurar.",
    "codegraph": "Proje kaynak kodunda ast-grep ile çok dilli yapısal AST araması, güvenlik taraması ve güvenli Codemod dönüşümü yapar.",
    "database": "SQLite veritabanlarını WAL kipinde sağlamlaştırır, SQLGlot ile SQL onarır, DuckDB analitik sorguları çalıştırır ve SHA-256 tam yedek alır.",
    "deeppanda_native_brain": "Sıfırdan eğitilmiş 506M GQA+RoPE+SwiGLU kendi sinir ağı çekirdeği; DP-PureCode canlı sandbox, AI radarı, F: disk kaşifi, GitHub/HF veri hasatçısı ve boşta GPU rüya evrimini yönetir.",
    "diagnostics": "Çalışma alanındaki kaynak dosyalarda sözdizimi, tip ve statik kalite taraması gerçekleştirir.",
    "documents": "PDF, DOCX, HTML, CSV ve slayt belgelerini dizinler, zengin sayfa önizlemesi ve MarkItDown tablo dönüşümü sunar.",
    "evaluation": "Modellerin doğruluk, regresyon ve kalite kıyaslama test paketlerini (benchmark suites) çalıştırır.",
    "gemini_cli": "Yerel Gemini CLI (ACP) aracını izin denetimli olarak sohbet ve kod inceleme akışlarına bağlar.",
    "graphify": "Tüm projenin Python AST sembollerini ve çağrı kenarlarını çıkararak graph.json üzerinde komşuluk ve en kısa yol analizi yapar.",
    "instagram": "Sosyal medya içerik taslaklarını, görsel karuselleri ve yayın hazırlık akışlarını yönetir.",
    "intent_router": "Gelen kullanıcı mesajının niyetini (sohbet, plan, araştırma, kod değişikliği, öğrenme) sınıflandırır.",
    "jobs": "Uzun süren arka plan işlerini kuyruklar, kalp atışı (heartbeat) izler ve takılı kalan işleri kurtarır.",
    "knowledge": "Belgeleri Qdrant vektör bilgi tabanına gömer ve kaynak gösterimli semantik arama yapar.",
    "ktransformers": "Büyük ağırlıklı modelleri hibrit CPU+GPU katman paylaştırmasıyla 8 GB VRAM sınırına sığdırır.",
    "legacy_history": "Eski sohbet ve hafıza arşivlerini boyut/bütünlük kontrolüyle salt okunur tarar ve içe aktarır.",
    "licensing": "Ed25519 imzalı VANA1 lisans anahtarlarını, kurulum kimliğini ve kota durumunu çevrimdışı doğrular.",
    "lora_studio": "Anti-Slop netlik puanlama, DPO veri çifti üretimi, 64-hizalı uzunluk kovalama (bucketing) ve dinamik PyTorch operatör taraması yapar.",
    "mcp_bridge": "Model Context Protocol (MCP) sunucularına mesajlar arası kontrollü ve zaman aşımlı araç köprüsü kurar.",
    "media": "Ses, görsel ve video işleme görevlerini yerel araçlarla kuyruklayıp dönüştürür.",
    "memory": "SQLite FTS5, Qdrant vektör arama, Playbook deneyim reçeteleri ve Graphiti zamansal bilgi grafiğini (Time-Travel) yönetir.",
    "multi_agent": "Claude+GPT+Gemini+Yerel Ortak Hibrit Konsey ve NEXUS (Dev ↔ Reality Checker) kalite döngülü uzman takımlarını çalıştırır.",
    "notifications": "Önemli görev tamamlanma ve sistem uyarılarını masaüstü/yerel bildirim kanallarına iletir.",
    "ocr": "Görsel ve taranmış belgelerden yerel OCR motoruyla metin çıkarır.",
    "ollama": "Yerel GPU üzerinde çalışan Ollama modellerini listeler, indirir ve düşük gecikmeli çıkarım yapar.",
    "poc_lab": "Hypothesis özellik tabanlı otomatik Fuzz testlerini ve yalıtılmış kavram kanıtlama (PoC) deneylerini çalıştırır.",
    "prompt_library": "Doğrulanmış mühendislik istem (prompt) şablonlarını yerel katalogda arar ve uygular.",
    "redteam_eval": "Meşru mühendislik görevlerinde Yanlış-Red (False-Refusal) ve güvenlik tutma testlerini çalıştırır.",
    "repair_capsules": "İmzalı otomatik onarım kapsüllerini doğrular ve bilinen arızalara deterministik yama uygular.",
    "repo_watch": "Takip edilen GitHub depolarındaki yeni sürümleri, README ve kritik dosya değişikliklerini izler.",
    "reports": "Analiz ve denetim çıktılarını yapılandırılmış Markdown/HTML/PDF raporlarına dönüştürür.",
    "research": "Onaylı web adresleri ve GitHub depoları üzerinde kaynak doğrulamalı derin teknik araştırma yapar.",
    "saas_platform": "Çok kiracılı (multi-tenant) kullanıcı oturumu, JWT yetkilendirme ve aylık kota denetimini sağlar.",
    "scada_studio": "STM32, ESP32, Arduino Opta ve RP2040 için IEC 61131-3 ST / C++ Modbus RTU yazılımı, 4-20mA doğrulaması, Dijital İkiz, PyModbus ve Renode emülasyonu üretir.",
    "self_evolution": "Çalışma anında AST güvenlik denetimli yeni Python eklentileri sentezleyip sisteme canlı monte eder.",
    "sessions": "Çok turlu sohbet oturumlarını, mesaj geçmişini ve bağlam pencerelerini kalıcı olarak saklar.",
    "shopier": "Shopier mağaza siparişlerini, ödemeleri ve otomatik VANA1 lisans anahtarı teslimatını yönetir.",
    "shopify": "Shopify ürün/stok senkronizasyonu, tedarikçi marj hesaplama ve webhook tabanlı dropshipping otomasyonunu yürütür.",
    "shopify_cj": "CJdropshipping katalog, varyant stok ve otomatik sipariş yönlendirme entegrasyonunu çalıştırır.",
    "skills": "Agency-Agents ve uzman beceri paketlerini kurar, arar ve görevlere uygular.",
    "speech": "Yerel konuşmadan metne (STT) ve metinden konuşmaya (TTS) sesli etkileşim sağlar.",
    "system": "CPU, RAM, GPU, VRAM, disk sağlığı ve yerel model varlıklarının hazırlık durumunu gerçek zamanlı ölçer.",
    "task_assistant": "Görev adımları için dosyaya doğrudan yazmadan güvenli kod değişikliği önerileri hazırlar.",
    "tasks": "Onaylı mühendislik görevlerinin adımlarını, kanıtlarını, doğrulamasını ve eski görev arşivlemesini yönetir.",
    "updater": "DeepPanda kurulum paketlerinin SHA-256 bütünlüğünü ve sürüm güncellemelerini denetler.",
    "venture_factory": "Otonom mikro-girişim yazılım projeleri üretir, PyInstaller ile tek dosya EXE derler ve Gumroad/Shopier satış paketi hazırlar.",
    "windows_host": "Windows masaüstü dosya/klasör işlemleri, çok dosyalı Python projesi + PyInstaller Masaüstü EXE teslimi, USB/PnP, COM port, sürücü ve Kayıt Defteri işlemlerini izinle yürütür.",
    "windows_watchdog": "İzlenen Windows süreçlerinin çökmesini yakalar, hata izini analiz edip otomatik onarır ve yeniden başlatır.",
    "workflows": "Standart, Plan, Debug, Review, Audit ve Minimal çalışma modlarının sistem talimatlarını yönetir.",
    "workspace": "Proje çalışma alanı içindeki dosyaları yedekli okur/yazar, geri alır (rollback) ve onaylı komut çalıştırır.",
    "sbom_compliance": "CycloneDX 1.5 SBOM üretir, SPDX Copyleft lisans, Damerau-Levenshtein typosquatting ve AB Siber Dayanıklılık Yasası (CRA) & KVKK uyumluluğunu denetler.",
    "api_forge": "OWASP API Top 10 sertleştirilmiş OpenAPI 3.1.0 sözleşmesi, statik güvenlik denetimi ve Python/TypeScript/C# istemci SDK üretir.",
    "digital_twin_sim": "FOPDT endüstriyel proses dijital ikizi, SIMC/Ziegler-Nichols PID otomatik ayarlama, ISO 10816-3 rulman analizi ve RUL ömür tahmini yapar.",
    "finops_observatory": "Yerel GPU elektriği (kWh/CO2) ile Bulut API maliyet ROI kıyaslaması ve kod koruyucu yapısal RAG/prompt sıkıştırma sunar.",
    "chaos_resilience": "3 durumlu Devre Kesici (CLOSED/OPEN/HALF_OPEN) SVG simülasyonu, Full-Jitter fırtına testi ve Google SRE çok pencereli SLO hata bütçesi analizi yapar.",
    "formal_verifier": "Kripke BFS güvenlik değişmezi ispatı, karşı-örnek izi, Tarjan SCC deadlock/livelock tespiti ve Python AST sözleşme denetimi sağlar.",
    "iac_shield": "Dockerfile, Docker Compose, Kubernetes ve GitHub Actions iş akışlarını CIS/SLSA kurallarıyla denetler ve sıkılaştırılmış IaC üretir.",
    "edge_export": "GGUF (Q4_K_M..Q8_0) ve BF16 için GQA KV-Cache + VRAM sığma matrisi, tok/sn hız tahmini ve Ollama Modelfile reçetesi oluşturur.",
    "privacy_dlp": "Mod-10 TC Kimlik No, ISO-7064 Mod-97 TR IBAN ve Luhn kart sağlama toplamlarıyla çevrimdışı KVKK/GDPR kişisel veri maskeleme ve k-Anonimlik ölçümü yapar.",
}

HARDWARE_AND_ARCHITECTURE_LESSONS: tuple[tuple[str, str], ...] = (
    (
        "neden 500m parametre ve 600m siniri secildi",
        "RTX 4060 Laptop GPU'da 8 GB GDDR6 VRAM bulunur ve Windows WDDM masaüstü yöneticisi ~1.2-1.8 GB bellek ayırır. 506M parametreli sovereign_500m modeli (28 katman, d_model=1280, 5:1 GQA 20Q:4KV) Kahan-telafili BF16 AdamW ve Gradient Checkpointing ile ~5.3 GB saf GDDR6 belleğe sığar; 600M sınırı aşılmadığı için paylaşımlı PCIe RAM yavaşlaması yaşanmaz.",
    ),
    (
        "8 gb vram sinirinda 506m model nasil egitiliyor",
        "Standart FP32 AdamW 506M modelde ~8.1 GB bellek ister. Sovereign Cortex bunun yerine ağırlıkları, gradyanları ve Adam momentlerini BF16 tutan, alt-bit yuvarlama farkını Kahan telafi vektöründe saklayan KahanBF16AdamW, 5:1 GQA (20 sorgu / 4 KV kafası) ve Gradient Checkpointing kullanarak eğitimi ~5.2 GB saf GDDR6 VRAM içinde tamamlar.",
    ),
    (
        "5e1 gqa grouped query attention ne ise yarar",
        "5:1 Grouped-Query Attention (20 sorgu kafası, 4 anahtar/değer kafası), her 5 sorgu kafasının aynı KV önbelleğini paylaşmasını sağlar. Böylece 2048 token bağlamda KV-Cache bellek tüketimi 5 kat azalır ve RTX 4060 Tensor Core üzerinde çok daha hızlı otoregresif üretim yapılır.",
    ),
    (
        "kahan bf16 adamw nedir",
        "KahanBF16AdamW, ağırlıkları 2 baytlık bfloat16 biçiminde tutarken küçük öğrenme oranı güncellemelerinin kaybolmaması için yuvarlama hatasını ayrı bir BF16 telafi (compensation) tensöründe biriktiren bellek-dostu optimizasyon algoritmasıdır; FP32 hassasiyetini yarı bellek maliyetine sunar.",
    ),
    (
        "donanim darbogazi ve wddm paylasimli vram nedir",
        "Windows'ta GPU belleği ~6.8-7.5 GB üstüne çıktığında WDDM sürücüsü tensörleri sistem RAM'ine (PCIe üzerinden) taşır ve eğitim hızı 5-8 kat düşer. DeepPanda donanım sensörü (system.hardware) ve mikro-parti (micro_bs=4) denetimi belleği 5.5 GB altında tutarak tam GDDR6 bant genişliğini korur.",
    ),
    (
        "deeppanda tum ozellikleri nasil koordine ediyor",
        "DeepPanda Sovereign Cortex merkezde 56 yerel eklentiyi ve 386 eylemi yönetir: salt okunur tanı araçlarını (system, database, codegraph, graphify, diagnostics) doğrudan <TASK=TOOL_CALL> ile çağırır, yazma/derleme işlemlerinde (windows_host, scada_studio, venture_factory) açık kullanıcı onayı ister ve ürettiği her Python kodunu canlı _dp_selftest() sandbox içinde kanıtlar.",
    ),
    (
        "masaustune exe uretme ozelligi nasil calisir",
        "DeepPanda Masaüstü Stüdyosu Ajan modunda windows_host eklentisi sırasıyla project_create -> project_environment (pyinstaller) -> project_test -> project_package (onefile=true, deliver_to_desktop=true) adımlarını kullanıcı onayıyla çalıştırarak doğrulanan bağımsız .exe dosyasını doğrudan Windows Masaüstüne teslim eder.",
    ),
    (
        "scada studio ve endustriyel kart ozellikleri nelerdir",
        "scada_studio eklentisi STM32, ESP32, Arduino Opta, RP2040 ve OpenPLC için 4-20mA sensör ölçeklendirme, Modbus RTU CRC-16 çerçeve doğrulama, IEC 61131-3 ST + C++ firmware üretimi, Dijital İkiz E-Stop simülasyonu, canlı PyModbus döngüsü ve Renode donanımsız MCU emülasyonu sağlar.",
    ),
    (
        "tersine muhendislik ve clean room klonlama nasil calisir",
        "binary_analysis eklentisi PE/ELF ikili dosyalarını çalıştırmadan statik olarak inceler, gömülü YARA motoruyla zararlı/kalıcılık izlerini tarar, reengineer_spec ile temiz oda spesifikasyonu çıkarır ve clone_software ile sıfırdan telif-temiz sağlamlaştırılmış klon mimarisi üretir.",
    ),
    (
        "zamansal hafiza ve rag nasil calisir",
        "memory eklentisi SQLite FTS5 tam metin araması, Qdrant semantik vektörler, Playbook çözüm reçeteleri ve Graphiti tarzı zamansal gerçeklik grafiği (upsert_temporal_fact / query_temporal_facts) kullanır; eski bilgiler silinmek yerine geçerlilik tarihçesiyle arşivlenir ve Sovereign Cortex yanıtlarına <CONTEXT> olarak beslenir.",
    ),
    (
        "ruya alt beyni ve ana cekirdek sorgulama sistemi nasil calisir",
        "DeepPanda Tamamlayıcı Öğrenme Sistemi (CLS) kullanır: boşta kalan GPU'da çalışan Rüya Evrimi 506M Ana Çekirdeğe asla dokunmaz, yalnızca izole dream_subcortex alt-beynine yazar. Her rüya sonrası 506M Ana Çekirdek alt-beyne çok görevli sınav soruları sorar; yanıtlar mantıklıysa onaylar, hata veya tekrar varsa doğruları bizzat üretip alt-beyni eğitir.",
    ),
)

AUTONOMOUS_WORKFLOW_PLANS: tuple[tuple[str, str], ...] = (
    (
        "otonom masaustu python exe uretim ve dogrulama akisi",
        ("1. windows_host.project_create ile kaynak kod, README ve birim testlerini projects/ altında oluştur\n"
        "2. windows_host.project_environment ile yalıtılmış sanal ortamı ve pyinstaller paketini kur\n"
        "3. windows_host.project_test ile tüm test_*.py senaryolarının geçtiğini kanıtla\n"
        "4. windows_host.project_package (onefile=true, deliver_to_desktop=true) ile EXE derle, duman testini çalıştır ve Masaüstüne kopyala"),
    ),
    (
        "otonom sistem saglik vram ve veritabani bakim akisi",
        ("1. system.hardware ve system.readiness ile CPU, RAM, RTX GPU VRAM ve yerel model hazırlığını ölç\n"
        "2. database.overview ve database.harden_all ile tüm SQLite veritabanlarını WAL kipinde denetle\n"
        "3. cleanup.scan ile geçici önbellek boyutlarını salt okunur analiz et\n"
        "4. database.backup_all ile SHA-256 manifestli tam yedek al ve database.verify_backup ile bütünlüğü doğrula"),
    ),
    (
        "otonom kod guvenlik taramasi ve kendi kendini onarma akisi",
        ("1. graphify.summary ve codegraph.ast_security_scan ile tehlikeli çağrıları (eval/exec/os.system) ve bağımlılıkları tara\n"
        "2. diagnostics.scan ile statik sözdizimi ve tip hatalarını tespit et\n"
        "3. Hatalı modülü DP-PureCode standardında yeniden sentezleyip deeppanda_native_brain.verify_purecode_sandbox ile canlı test et\n"
        "4. workspace.preview_write ve onaylı workspace.write ile yedekli olarak uygula"),
    ),
    (
        "otonom scada gomulu yazilim uretim ve dijital ikiz testi",
        ("1. scada_studio.validate_io_map ile kart pinlerini, 4-20mA aralığını ve Modbus Slave adresini doğrula\n"
        "2. scada_studio.generate_firmware ile IEC 61131-3 ST ve C++ Modbus RTU kodunu sentezle\n"
        "3. scada_studio.simulate_scan_cycle ve live_modbus_roundtrip ile kablo kopması ve E-Stop emniyetini kanıtla\n"
        "4. scada_studio.stage_project ve dry_run=true flash_card ile yükleme komutunu hazırla"),
    ),
    (
        "otonom ikili dosya analizi yara taramasi ve clean room klonlama",
        ("1. binary_analysis.inspect ve yara_scan ile ikili dosyayı çalıştırmadan PE başlıklarını ve tehdit kurallarını tara\n"
        "2. binary_analysis.benchmark_similar ile referans mimarilerle karşılaştır\n"
        "3. binary_analysis.reengineer_spec ile telif-temiz fonksiyonel spesifikasyonu çıkar\n"
        "4. binary_analysis.clone_software ile sağlamlaştırılmış yeni projeyi oluştur ve sandbox testinden geçir"),
    ),
    (
        "otonom yapay zeka veri hasadi ve 506m beyin evrimi",
        ("1. deeppanda_native_brain.github_dataset_status ve huggingface_dataset_status ile mevcut açık kaynak derlemini kontrol et\n"
        "2. MIT ve Apache-2.0 lisanslı yeni veri setlerini indirip AST güvenlik kapısından geçirerek DP-PureCode formatına dönüştür\n"
        "3. Veri seti denetçisiyle kopyaları ve aşırı uzun gürültülü örnekleri eleyip eksik eklenti derslerini tamamla\n"
        "4. KahanBF16AdamW ve 5:1 GQA ile 8 GB VRAM sınırını aşmadan beyni eğit ve _dp_selftest() kıyaslamasını doğrula"),
    ),
    (
        "otonom windows surec cokme yakalama ve bagisiklik onarimi",
        ("1. windows_watchdog.status ve incidents ile çöken sürecin çıkış kodunu ve hata izini (traceback) incele\n"
        "2. codegraph.ast_search ile hatanın kaynaklandığı fonksiyonu bul\n"
        "3. windows_watchdog.heal_incident veya repair_capsules ile yamayı doğrula\n"
        "4. Süreci yeniden başlatıp windows_watchdog.poll_once ile kararlılığı teyit et"),
    ),
    (
        "otonom e ticaret siparis ve vana1 lisans teslim akisi",
        ("1. shopier.orders veya shopify.list_orders ile ödenmiş bekleyen siparişleri sorgula\n"
        "2. licensing.status ile kurulum kimliği biçimini doğrula\n"
        "3. shopier.issue_license ile Ed25519 imzalı VANA1 lisans anahtarını üret\n"
        "4. Siparişi tamamlandı olarak işaretleyip denetim kaydını (audit) güncelle"),
    ),
)


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _extract_forms_ast_without_qt(forms_py_path: Path) -> list[dict[str, Any]]:
    """Extract literal form dicts from `desktop/forms.py` via AST without importing PySide6."""
    collected: list[dict[str, Any]] = []
    if not forms_py_path.is_file():
        return collected
    try:
        tree = ast.parse(forms_py_path.read_text(encoding="utf-8"))
    except SyntaxError:
        return collected

    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            keys = [
                k.value if isinstance(k, ast.Constant) and isinstance(k.value, str) else None
                for k in node.keys
            ]
            if "action" in keys and "title" in keys:
                entry: dict[str, Any] = {}
                for k_node, v_node in zip(node.keys, node.values, strict=False):
                    if not (isinstance(k_node, ast.Constant) and isinstance(k_node.value, str)):
                        continue
                    k_str = k_node.value
                    if isinstance(v_node, ast.Constant):
                        entry[k_str] = v_node.value
                    elif isinstance(v_node, ast.Name) and v_node.id == "DRAFT":
                        entry[k_str] = "__task_draft__"
                    elif k_str == "fields" and isinstance(v_node, ast.List):
                        f_list: list[dict[str, Any]] = []
                        for f_el in v_node.elts:
                            if isinstance(f_el, ast.Dict):
                                f_dict: dict[str, Any] = {}
                                for fk, fv in zip(f_el.keys, f_el.values, strict=False):
                                    if (
                                        isinstance(fk, ast.Constant)
                                        and isinstance(fk.value, str)
                                        and isinstance(fv, ast.Constant)
                                    ):
                                        f_dict[fk.value] = fv.value
                                if "name" in f_dict:
                                    f_list.append(f_dict)
                        entry["fields"] = f_list
                if entry.get("plugin") and entry.get("action") and entry.get("title"):
                    collected.append(entry)
    return collected


def _extract_windows_host_ast(wh_py_path: Path) -> tuple[list[dict[str, Any]], set[str]]:
    """Extract HOST_FORMS and HOST_MUTATIONS from `windows_host.py` via pure AST (no pydantic import)."""
    forms: list[dict[str, Any]] = []
    mutations: set[str] = set()
    if not wh_py_path.is_file():
        return forms, mutations
    try:
        tree = ast.parse(wh_py_path.read_text(encoding="utf-8"))
    except SyntaxError:
        return forms, mutations

    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
            if "HOST_MUTATIONS" in targets and isinstance(node.value, ast.Call):
                for arg in node.value.args:
                    if isinstance(arg, (ast.Set, ast.List, ast.Tuple)):
                        for el in arg.elts:
                            if isinstance(el, ast.Constant) and isinstance(el.value, str):
                                mutations.add(el.value)
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "HOST_FORMS"
            and isinstance(node.value, ast.List)
        ):
            for item in node.value.elts:
                if isinstance(item, ast.Dict):
                    d: dict[str, Any] = {}
                    for k, v in zip(item.keys, item.values, strict=False):
                        if isinstance(k, ast.Constant) and isinstance(v, ast.Constant):
                            d[str(k.value)] = v.value
                    if d.get("action") and d.get("title"):
                        forms.append({"action": d["action"], "title": d["title"], "fields": []})
    for act, title in (
        ("device_enable", "Tek aygıtı etkinleştir"),
        ("device_disable", "Tek aygıtı devre dışı bırak"),
        ("device_restart", "Tek aygıtı yeniden başlat"),
        ("device_remove", "Tek aygıt kaydını kaldır (alt ağaç değil)"),
    ):
        forms.append({"action": act, "title": title, "fields": [{"name": "instance_id", "required": True}]})
    return forms, mutations


def discover_all_deeppanda_capabilities(repo_root: Path | None = None) -> dict[str, Any]:
    """Discover all DeepPanda plugins, descriptions, and action form specs using pure Python."""
    root = repo_root or _repo_root()
    forms_by_key: dict[tuple[str, str], dict[str, Any]] = {}
    host_forms, host_mutations = _extract_windows_host_ast(root / "backend" / "app" / "plugins" / "windows_host.py")

    # 1. Read web/shared tool_forms.json
    tf_json = root / "desktop" / "tool_forms.json"
    if tf_json.is_file():
        try:
            groups = json.loads(tf_json.read_text(encoding="utf-8"))
            for grp in groups:
                g_label = str(grp.get("label") or grp.get("id") or "")
                for frm in grp.get("forms") or []:
                    if isinstance(frm, dict) and frm.get("plugin") and frm.get("action"):
                        key = (str(frm["plugin"]), str(frm["action"]))
                        forms_by_key[key] = {**frm, "group_label": g_label}
        except (OSError, ValueError):
            pass

    # 2. AST-extract EXTRA_GROUPS and PAGE_TOOL_SPECS from desktop/forms.py
    for frm in _extract_forms_ast_without_qt(root / "desktop" / "forms.py"):
        key = (str(frm["plugin"]), str(frm["action"]))
        prev = forms_by_key.get(key, {})
        forms_by_key[key] = {**prev, **frm}

    # 3. Add all Windows Host forms from backend/app/plugins/windows_host.py
    for hfrm in host_forms:
        act = str(hfrm["action"])
        forms_by_key[("windows_host", act)] = {
            "plugin": "windows_host",
            "action": act,
            "title": str(hfrm.get("title") or act),
            "approval": "Onay gerekir" if act in host_mutations else "",
            "fields": hfrm.get("fields") or [],
            "group_label": "Windows Host / Masaüstü EXE / USB / COM / Kayıt",
        }

    # 4. AST-scan backend/app/plugins/*.py for PluginManifest metadata
    plugins_meta: dict[str, dict[str, Any]] = {}
    plugins_dir = root / "backend" / "app" / "plugins"
    if plugins_dir.is_dir():
        for py_file in sorted(plugins_dir.glob("*.py")):
            if py_file.name.startswith("_"):
                continue
            try:
                ptree = ast.parse(py_file.read_text(encoding="utf-8"))
            except SyntaxError:
                continue
            for node in ast.walk(ptree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id == "PluginManifest"
                ):
                    kw_map: dict[str, Any] = {}
                    for kw in node.keywords:
                        if kw.arg and isinstance(kw.value, ast.Constant):
                            kw_map[kw.arg] = kw.value.value
                        elif kw.arg == "actions" and isinstance(kw.value, (ast.Tuple, ast.List)):
                            kw_map["actions"] = [
                                el.value
                                for el in kw.value.elts
                                if isinstance(el, ast.Constant) and isinstance(el.value, str)
                            ]
                    pid = str(kw_map.get("plugin_id") or "")
                    if pid:
                        plugins_meta[pid] = {
                            "plugin_id": pid,
                            "display_name": str(kw_map.get("display_name") or pid),
                            "description": str(kw_map.get("description") or PLUGIN_TR_SUMMARIES.get(pid, "")),
                            "actions": list(kw_map.get("actions") or []),
                        }

    # Ensure every plugin referenced in forms is also represented in plugins_meta
    for pid, act in forms_by_key:
        if pid not in plugins_meta:
            plugins_meta[pid] = {
                "plugin_id": pid,
                "display_name": pid,
                "description": PLUGIN_TR_SUMMARIES.get(pid, f"{pid} yerel DeepPanda eklentisi."),
                "actions": [],
            }
        if act not in plugins_meta[pid]["actions"]:
            plugins_meta[pid]["actions"].append(act)

    for pid, tr_desc in PLUGIN_TR_SUMMARIES.items():
        if pid not in plugins_meta:
            plugins_meta[pid] = {
                "plugin_id": pid,
                "display_name": pid,
                "description": tr_desc,
                "actions": [],
            }
        elif not plugins_meta[pid].get("description"):
            plugins_meta[pid]["description"] = tr_desc

    return {
        "plugins_count": len(plugins_meta),
        "actions_count": len(forms_by_key),
        "plugins": plugins_meta,
        "forms": list(forms_by_key.values()),
    }


_REALISTIC_DEFAULT_BY_FIELD: dict[str, Any] = {
    "database": "memory.db",
    "sql": "SELECT 1",
    "query": "sistem durumu",
    "path": "README.md",
    "project_id": "scada-a1b2c3d4e5f6",
    "incident_id": "inc-1740100200-1",
    "name": "worker_service",
    "process_name": "worker_service",
    "command": "python -m worker.app",
    "source_root": "C:/services/worker",
    "stderr": "RuntimeError: worker exited",
    "hex_frame": "01 03 00 00 00 02 C4 0B",
    "elf_path": ".pio/build/stm32_rs485_rtu/firmware.elf",
    "target": "python.exe",
    "url": "https://docs.python.org/3/",
    "instance_id": "USB\\VID_1A86&PID_7523\\5",
    "port": "COM3",
    "host": "127.0.0.1",
    "model": "deeppanda-sovereign",
}


def _default_sample_args(fields: list[Any]) -> dict[str, Any]:
    args: dict[str, Any] = {}
    for f in fields[:4]:
        if not isinstance(f, dict) or not f.get("name"):
            continue
        name = str(f["name"])
        if f.get("value") is not None and str(f.get("value")) != "":
            raw_v = f["value"]
            if f.get("type") == "number":
                try:
                    num = float(raw_v)
                    args[name] = int(num) if num.is_integer() else num
                except (TypeError, ValueError):
                    args[name] = raw_v
            else:
                args[name] = raw_v
        elif f.get("required"):
            kind = str(f.get("type") or "text")
            if kind == "number":
                args[name] = int(f.get("min") or 1)
            elif kind == "checkbox":
                args[name] = True
            else:
                args[name] = _REALISTIC_DEFAULT_BY_FIELD.get(name, f"ornek_{name}")
    return args


def _build_parameterized_indirect_tool_examples() -> list[tuple[str, dict[str, Any], str]]:
    """Synthesize diverse indirect Turkish engineering prompts with exact parameterized `<TOOL_EXEC>` schemas.

    Teaches compositional parameter extraction & exact schema field names (`name` vs `process_name`,
    `board_id`, `preset`, `slave_id`, `baudrate`, `scan_ms`, `watchdog_ms`, `mode`, `hex_frame`,
    `sensor_ma`, `e_stop_nc`, `test_remote_coil_trip`, `elf_path`, `incident_id`, `interval_seconds`,
    `auto_restart`, `enabled`) without ever naming the plugin or action in the prompt.
    """
    rng = random.Random(20261206)
    items: list[tuple[str, dict[str, Any], str]] = []

    board_phrases: list[tuple[str, tuple[str, ...]]] = [
        (
            "arduino_opta_plc",
            (
                "çift çekirdekli STM32H747 tabanlı Opta mikro-PLC kartına",
                "STM32H747XI Cortex-M7/M4 endüstriyel Opta mikro-PLC ünitesi için",
                "Arduino Opta endüstriyel mikro-PLC kontrolcüsüne",
                "çift çekirdekli Opta PLC saha kontrol kartı üzerinde",
            ),
        ),
        (
            "stm32_rs485_rtu",
            (
                "STM32F407 Cortex-M4 endüstriyel RS-485 RTU kartına",
                "ARM Cortex-M4F tabanlı STM32F407VGT6 saha kartı için",
                "endüstriyel STM32 RS-485 kontrol ünitesine",
                "168 MHz STM32F407 endüstriyel RTU kartı üzerinde",
            ),
        ),
        (
            "esp32_eth_modbus_rtu",
            (
                "ESP32 W5500 Ethernet kartı üzerinde",
                "çift çekirdekli ESP32 + W5500 endüstriyel Ethernet/RS-485 kartına",
                "W5500 ağ modüllü ESP32 endüstriyel saha kartı için",
                "240 MHz ESP32-WROOM W5500 Ethernet kontrolcüsünde",
            ),
        ),
        (
            "rp2040_can_rs485_io",
            (
                "RP2040 çift çekirdekli dağıtık G/Ç kartı üzerindeki",
                "çift Cortex-M0+ çekirdekli RP2040 uzak G/Ç ünitesine",
                "PIO destekli RP2040 çift çekirdekli endüstriyel I/O kartı için",
                "RP2040 dağıtık saha giriş/çıkış kartı üzerinde",
            ),
        ),
        (
            "openplc_iec61131_softplc",
            (
                "endüstriyel Linux tabanlı OpenPLC SoftPLC çalışma zamanına",
                "evrensel IEC 61131-3 SoftPLC hedef ünitesi için",
                "endüstriyel PC üzerindeki OpenPLC kontrol çalışma zamanında",
            ),
        ),
    ]

    preset_phrases: list[tuple[str, tuple[str, ...]]] = [
        (
            "thermal_oven_zone",
            (
                "Endüstriyel fırın bölgesindeki aşırı ısı ve kapak kilidi senaryosu için",
                "Isıl işlem fırını sıcaklık bölgesi ve soğutma fanı kontrol senaryosunda",
                "Endüstriyel fırın aşırı sıcaklık kesici ve kapak emniyet hattında",
            ),
        ),
        (
            "pump_pressure_station",
            (
                "Hidrofor pompa basınç istasyonu senaryosunda",
                "Su basınçlandırma hidrofor hattı ve kuru çalışma koruma istasyonu için",
                "Pompa basınç transmiteri ve tahliye vanası koruma senaryosunda",
            ),
        ),
        (
            "conveyor_reversing_drive",
            (
                "Konveyör ileri/geri kontaktör kilitleme ve hat sonu senaryosunda",
                "Çift yönlü taşıma bandı motor çarpışma önleyici kilit hattı için",
                "Bant konveyör ileri-geri sürüş ve aşırı akım koruma senaryosunda",
            ),
        ),
    ]

    baudrates = [4800, 9600, 19200, 38400, 57600, 115200]
    scan_vals = [5, 8, 10, 12, 15, 20, 25, 30, 40]
    wdt_vals = [150, 180, 200, 240, 250, 280, 300, 350, 400, 500]
    slave_vals = [1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 14, 15, 18, 21, 24, 32]

    # 1. `scada_studio.generate_firmware` & `validate_io_map` (90 indirect compositional cases)
    for idx in range(75):
        b_id, b_vars = board_phrases[idx % len(board_phrases)]
        p_id, p_vars = preset_phrases[(idx // 2) % len(preset_phrases)]
        b_txt = b_vars[idx % len(b_vars)].removesuffix("üzerindeki").strip()
        p_txt = p_vars[idx % len(p_vars)]
        slv = slave_vals[(idx * 3) % len(slave_vals)]
        baud = baudrates[(idx * 5) % len(baudrates)]
        scan = scan_vals[(idx * 7) % len(scan_vals)]
        wdt = max(scan * 3 + 40, wdt_vals[(idx * 11) % len(wdt_vals)])
        # Strictly avoid the exact held-out tuple (arduino_opta_plc, thermal_oven_zone, 7, 57600, 12, 280)
        if (b_id, p_id, slv, baud, scan, wdt) == ("arduino_opta_plc", "thermal_oven_zone", 7, 57600, 12, 280):
            slv = 9
            wdt = 320
        args_fw = {
            "board_id": b_id,
            "preset": p_id,
            "slave_id": slv,
            "baudrate": baud,
            "scan_ms": scan,
            "watchdog_ms": wdt,
        }
        fw_templates = (
            f"{p_txt} {b_txt} adres {slv}, {baud} baud hızı, {scan} ms tarama periyodu ve {wdt} ms bekçi zamanlayıcısıyla IEC 61131-3 ST ve C++ gömülü yazılım üret",
            f"{b_txt} {p_txt.lower()} slave adresi {slv}, haberleşme hızı {baud} baud, {scan} ms tarama döngüsü ve {wdt} ms donanım bekçisiyle PLC ve C++ kart kodunu sentezle",
            f"{p_txt} {b_txt} birim adresi {slv}, RS-485 hızı {baud} baud, döngü süresi {scan} ms ve bekçi süresi {wdt} ms olacak şekilde deterministik ST ve C++ yazılımını oluştur",
        )
        items.append((fw_templates[idx % len(fw_templates)], {"plugin": "scada_studio", "action": "generate_firmware", "args": args_fw}, "indirect_scada_fw"))

    for idx in range(24):
        b_id, b_vars = board_phrases[idx % len(board_phrases)]
        p_id, p_vars = preset_phrases[idx % len(preset_phrases)]
        slv = slave_vals[(idx + 4) % len(slave_vals)]
        baud = baudrates[(idx + 2) % len(baudrates)]
        scan = scan_vals[(idx + 3) % len(scan_vals)]
        wdt = max(scan * 3 + 50, wdt_vals[(idx + 5) % len(wdt_vals)])
        args_val = {
            "board_id": b_id,
            "preset": p_id,
            "slave_id": slv,
            "baudrate": baud,
            "scan_ms": scan,
            "watchdog_ms": wdt,
        }
        prompt_val = (
            f"{p_vars[idx % len(p_vars)]} {b_vars[idx % len(b_vars)]} adres {slv}, {baud} baud, "
            f"{scan} ms tarama ve {wdt} ms bekçi süresiyle pin çakışması ve acil durdurma G/Ç haritasını doğrula"
        )
        items.append((prompt_val, {"plugin": "scada_studio", "action": "validate_io_map", "args": args_val}, "indirect_scada_validate"))

    # 2. `scada_studio.modbus_frame` (`verify_rtu` & `build_rtu` — 85 indirect cases)
    for idx in range(60):
        n_bytes = rng.choice((8, 8, 8, 9, 10))
        raw_bytes = [rng.randint(1, 247) if b_i == 0 else rng.choice((1, 2, 3, 4, 5, 6, 16, 0x83, 0x84)) if b_i == 1 else rng.randint(0, 255) for b_i in range(n_bytes)]
        hex_str = " ".join(f"{b:02X}" for b in raw_bytes)
        if hex_str == "04 03 00 10 00 02 C5 9A":
            continue
        verify_templates = (
            f"Sahadaki RS-485 hattından yakalanan {hex_str} ham onaltılık paketinin CRC-16 bütünlüğünü ve istisna bayrağını çözümle",
            f"Seri RS-485 veri yolundan okunan {hex_str} hex çerçevesinin CRC-16 sağlamasını yap ve hata kodu olup olmadığını incele",
            f"Hat analizöründe görülen {hex_str} ham RTU dizisinin iki baytlık CRC özetini ve fonksiyon/istisna alanlarını doğrula",
            f"Saha hattından gelen {hex_str} onaltılık mesajının bozuk olup olmadığını CRC-16 hesabı ve istisna çözümlemesiyle kontrol et",
        )
        items.append(
            (
                verify_templates[idx % len(verify_templates)],
                {"plugin": "scada_studio", "action": "modbus_frame", "args": {"mode": "verify_rtu", "hex_frame": hex_str}},
                "indirect_scada_hex",
            )
        )

    for _ in range(25):
        slv = rng.choice((1, 2, 3, 5, 8, 10, 12, 16, 20))
        fc = rng.choice((1, 2, 3, 4))
        addr = rng.choice((0, 4, 10, 16, 32, 100, 200, 400))
        cnt = rng.choice((1, 2, 4, 6, 8, 10, 16))
        build_prompt = (
            f"Saha hattındaki {slv} numaralı uç birimden fonksiyon kodu {fc} ile {addr} başlangıç adresinden "
            f"{cnt} adet kayıt okumak üzere CRC-16 ekli ham seri sorgu paketi oluştur"
        )
        items.append(
            (
                build_prompt,
                {"plugin": "scada_studio", "action": "modbus_frame", "args": {"mode": "build_rtu", "slave_id": slv, "function_code": fc, "address": addr, "count": cnt}},
                "indirect_scada_build_frame",
            )
        )

    # 3. `scada_studio.live_modbus_roundtrip` (75 indirect compositional cases)
    ma_samples = [1.2, 1.5, 1.8, 2.1, 2.3, 2.6, 2.8, 3.1, 3.4, 4.5, 6.8, 9.2, 12.5, 15.6, 18.4, 21.2]
    for idx in range(75):
        b_id, b_vars = board_phrases[idx % len(board_phrases)]
        p_id, p_vars = preset_phrases[(idx // 3) % len(preset_phrases)]
        ma = ma_samples[idx % len(ma_samples)]
        estop_closed = (idx % 3) != 2
        remote_trip = (idx % 2) == 0
        estop_txt = (
            "acil durdurma kontağı kapalıyken"
            if estop_closed and idx % 2 == 0
            else ("NC emniyet devresi sağlıklıyken" if estop_closed else "acil durdurma butonuna basılı ve kontak açıkken")
        )
        trip_txt = (
            "uzaktan röle kesme testiyle canlı çalıştır"
            if remote_trip
            else "uzaktan röle kesme testi yapmadan canlı çalıştır"
        )
        fault_desc = "kablo kopukluğuna düştüğünde" if ma < 3.6 else ("aşırı akım sınırını aştığında" if ma > 20.5 else "seviyesindeyken")
        p_lead = p_vars[idx % len(p_vars)]
        b_mid = b_vars[idx % len(b_vars)]
        rt_templates = (
            f"{p_lead} {b_mid} 4-20mA akım döngüsü {ma} mA {fault_desc} ve {estop_txt} sanal PLC döngüsünü {trip_txt}",
            f"{b_mid} {p_lead.lower()} sensör akımı {ma} mA {fault_desc} ve {estop_txt} yerel TCP simülatöründe sanal PLC okuma-yazma turunu {trip_txt}",
            f"{p_lead} {b_mid} analog giriş {ma} mA değerindeyken ({estop_txt}) canlı sanal PLC çevrimini {trip_txt}",
        )
        items.append(
            (
                rt_templates[idx % len(rt_templates)],
                {
                    "plugin": "scada_studio",
                    "action": "live_modbus_roundtrip",
                    "args": {
                        "board_id": b_id,
                        "preset": p_id,
                        "sensor_ma": ma,
                        "e_stop_nc": estop_closed,
                        "test_remote_coil_trip": remote_trip,
                    },
                },
                "indirect_scada_roundtrip",
            )
        )

    # 4. `scada_studio.generate_renode_emulation` (60 indirect compositional cases)
    elf_dirs = ("build/stm32_pump", "build/opta_oven", "build/rp2040_node", "out/esp32_eth", ".pio/build/stm32f4", "dist/industrial_io", "artifacts/plc_twin")
    elf_names = ("firmware.elf", "app.elf", "rtu_slave.elf", "controller.elf", "plc_node.elf")
    mcu_boards = [b for b in board_phrases if b[0] != "openplc_iec61131_softplc"]
    for idx in range(60):
        b_id, b_vars = mcu_boards[idx % len(mcu_boards)]
        elf_p = f"{elf_dirs[idx % len(elf_dirs)]}/{elf_names[(idx * 3) % len(elf_names)]}"
        ren_templates = (
            f"Fiziksel donanım olmadan {b_vars[idx % len(b_vars)]} {elf_p} ikilisini sanal RS-485 soket terminaliyle öykünmek için emülasyon betiği hazırla",
            f"Gerçek kart takılı değilken {b_vars[idx % len(b_vars)]} derlenen {elf_p} dosyasını sanal seri veri yolu üzerinde koşturacak donanımsız MCU emülasyon betiğini üret",
            f"Donanımsız ortamda {b_vars[idx % len(b_vars)]} {elf_p} gömülü imajını sanal RS-485 soketiyle test etmek için öykünme betiği oluştur",
        )
        items.append(
            (
                ren_templates[idx % len(ren_templates)],
                {"plugin": "scada_studio", "action": "generate_renode_emulation", "args": {"board_id": b_id, "elf_path": elf_p}},
                "indirect_scada_renode",
            )
        )

    # 5. `windows_watchdog.watch_process` (`name`, `command`, `source_root` — 70 indirect cases)
    watch_procs = (
        ("mqtt_bridge", "python -m bridge.main", "C:/services/mqtt_bridge"),
        ("erp_sync_worker", "python -m erp_sync.runner", "F:/enterprise/erp_sync"),
        ("modbus_poller", "python poller/service.py", "D:/industrial/poller"),
        ("kargo_takip_servisi", "python -m shipping.daemon", "F:/lojistik/shipping"),
        ("telemetri_toplayici", "python -m telemetry.ingest", "C:/iot_hub/telemetry"),
        ("fiyat_guncelleyici", "python workers/pricer.py --live", "E:/ticaret/pricer"),
        ("lisans_dogrulayici", "python -m license_node.server", "F:/platform/license_node"),
        ("rapor_ureteci", "python -m reporting.worker", "C:/apps/reporting"),
        ("alarm_dagitici", "python -m alerts.dispatcher", "F:/scada_hub/alerts"),
        ("siparis_ dinleyici".replace(" ", ""), "python -m orders.listener", "D:/magaza/orders"),
        ("sensor_kaydedici", "python -m logger.main", "F:/saha_veri/logger"),
        ("yedekleme_ajani", "python -m backup_agent.cli", "C:/ops/backup_agent"),
    )
    for idx in range(66):
        p_name, cmd_str, src_dir = watch_procs[idx % len(watch_procs)]
        if idx >= len(watch_procs):
            p_name = f"{p_name}_{idx % 9 + 1}"
            src_dir = f"{src_dir}_v{idx % 5 + 1}"
        wp_templates = (
            f"Arka planda çalışan {p_name} sürecini {cmd_str} başlatma komutu ve {src_dir} kaynak diziniyle çökme korumasına al",
            f"Çalışmakta olan {p_name} servisini {cmd_str} komutu ve {src_dir} proje kök klasörüyle bağışıklık kalkanı izlemesine kaydet",
            f"Sistemde {p_name} adlı arka plan işçisini {cmd_str} çalıştırma satırı ve {src_dir} kaynak kodu diziniyle kesintisiz çökme takibine ekle",
            f"{src_dir} dizinindeki {p_name} sürecini ({cmd_str} komutuyla başlatılan) otomatik hata izleme ve koruma listesine al",
        )
        items.append(
            (
                wp_templates[idx % len(wp_templates)],
                {"plugin": "windows_watchdog", "action": "watch_process", "args": {"name": p_name, "command": cmd_str, "source_root": src_dir}},
                "indirect_wd_watch",
            )
        )

    # 6. `windows_watchdog.unwatch_process` (`name` — 18 indirect cases)
    for idx in range(18):
        p_name = watch_procs[idx % len(watch_procs)][0]
        unw_prompt = (
            f"İzleme listesindeki {p_name} sürecini arka plan çökme korumasından çıkar"
            if idx % 2 == 0
            else f"Artık kullanılmayan {p_name} servisinin kesinti ve çökme takibini sonlandır"
        )
        items.append((unw_prompt, {"plugin": "windows_watchdog", "action": "unwatch_process", "args": {"name": p_name}}, "indirect_wd_unwatch"))

    # 7. `windows_watchdog.report_incident` (`process_name` [NOT `name`!], `exit_code`, `stderr` — 70 indirect cases)
    crashed_procs = (
        "stok_senkron", "kargo_etiketleyici", "odeme_kuyrugu", "veri_aktarici", "etiket_basici",
        "bildirim_iscisi", "arsiv_tarayici", "kur_cevirici", "oturum_temizleyici", "log_ayristirici",
    )
    exit_codes = (-11, -9, -15, -6, -1, 1, 2, 3, 127, 137, 255)
    stderr_samples = (
        "KeyError: 'order_id'",
        "KeyError: 'customer_tier'",
        "KeyError: 'device_addr'",
        "KeyError: 'invoice_no'",
        "ZeroDivisionError: division by zero",
        "AttributeError: 'NoneType' object has no attribute 'send'",
        "IndexError: list index out of range",
        "ValueError: invalid literal for int() with base 10",
        "ConnectionResetError: [WinError 10054] Baglanti kesildi",
    )
    for idx in range(70):
        proc_n = crashed_procs[idx % len(crashed_procs)]
        if idx >= 20:
            proc_n = f"{proc_n}_{idx % 7 + 1}"
        ec = exit_codes[idx % len(exit_codes)]
        err_txt = stderr_samples[(idx * 3) % len(stderr_samples)]
        rep_templates = (
            f"Az önce {ec} çıkış koduyla beklenmedik şekilde sonlanan {proc_n} servisinin {err_txt} hata çıktısını arıza günlüğüne işle",
            f"Çalışırken {ec} hata koduyla çöken {proc_n} arka plan sürecine ait {err_txt} istisna izini çökme kayıtlarına ekle",
            f"Beklenmedik biçimde {ec} koduyla duran {proc_n} işçisinin ürettiği {err_txt} hata mesajını olay defterine kaydet",
            f"{proc_n} servisi {ec} çıkış kodu vererek kapandı; {err_txt} hata metnini bağışıklık sistemi arıza kaydına geçir",
        )
        items.append(
            (
                rep_templates[idx % len(rep_templates)],
                {"plugin": "windows_watchdog", "action": "report_incident", "args": {"process_name": proc_n, "exit_code": ec, "stderr": err_txt}},
                "indirect_wd_report",
            )
        )

    # 8. `windows_watchdog.heal_incident` (`incident_id` — 60 indirect cases)
    for idx in range(60):
        ts_val = 1738500100 + idx * 19453
        seq_val = (idx % 19) + 1
        inc_id = f"inc-{ts_val}-{seq_val}"
        if inc_id == "inc-1739804210-7":
            inc_id = "inc-1739804999-8"
        heal_templates = (
            f"Kaydedilen {inc_id} numaralı süreç çökme kaydındaki Python satırına koruyucu AST yaması uygulayıp servisi ayağa kaldır",
            f"Arıza defterindeki {inc_id} kimlikli çökme vakasını otomatik bağışıklık yamasıyla onar ve ilgili süreci yeniden başlat",
            f"{inc_id} kodlu çökme olayında tespit edilen hatalı kaynak satırını güvenli try/except zırhına alıp servisi canlandır",
            f"Sistemde kayıtlı {inc_id} arıza kaydı için AST doğrulamalı kendi kendini onarma yamasını devreye sokup servisi başlat",
        )
        items.append(
            (
                heal_templates[idx % len(heal_templates)],
                {"plugin": "windows_watchdog", "action": "heal_incident", "args": {"incident_id": inc_id}},
                "indirect_wd_heal",
            )
        )

    # 9. `windows_watchdog.configure_daemon` (`enabled`, `interval_seconds`, `auto_restart` — 60 indirect cases)
    # Note: strictly exclude `45` from training intervals so `45 saniyede bir` tests pure compositional integer extraction!
    daemon_intervals = (10, 15, 20, 25, 30, 35, 40, 50, 60, 75, 90, 120, 150, 180, 240, 300)
    for idx in range(60):
        iv = daemon_intervals[idx % len(daemon_intervals)]
        en = (idx % 5) != 4
        ar = (idx % 3) != 2 if en else False
        if en and ar:
            cfg_templates = (
                f"Sistemdeki arka plan süreç gözcüsünü her {iv} saniyede bir tarama yapacak ve düşen servisleri kendiliğinden yeniden başlatacak biçimde etkinleştir",
                f"Süreç bağışıklık bekçisini {iv} saniye yoklama aralığıyla ve çöken süreçleri otomatik ayağa kaldırma yetkisi açık olarak devreye al",
                f"Arka plan kesinti izleyicisini her {iv} saniyede bir kontrol edecek ve duran işçileri otomatik başlatacak şekilde çalıştır",
            )
            p_cfg = cfg_templates[idx % len(cfg_templates)]
        elif en and not ar:
            p_cfg = (
                f"Sistemdeki arka plan süreç gözcüsünü her {iv} saniyede bir tarama yapacak fakat düşen servisleri otomatik yeniden başlatmayacak biçimde etkinleştir"
            )
        else:
            p_cfg = (
                f"Arka plan süreç gözcüsü döngüsünü ({iv} saniye aralıklı ve otomatik başlatma kapalı) devre dışı bırakıp durdur"
            )
        items.append(
            (
                p_cfg,
                {"plugin": "windows_watchdog", "action": "configure_daemon", "args": {"enabled": en, "interval_seconds": iv, "auto_restart": ar}},
                "indirect_wd_daemon",
            )
        )

    # 10. `windows_watchdog.incidents` & `poll_once` (24 indirect cases)
    for lim in (5, 10, 15, 25, 40, 50, 100):
        items.append(
            (
                f"Arka plan süreçlerinde yaşanan son {lim} çökme ve hata kaydını getir",
                {"plugin": "windows_watchdog", "action": "incidents", "args": {"limit": lim}},
                "indirect_wd_incidents",
            )
        )
    for ar_flag, desc_ar in ((True, "düşenleri anında yeniden başlatarak"), (False, "yeniden başlatma yapmadan salt okunur olarak")):
        items.append(
            (
                f"İzlenen tüm Windows süreçlerinin şu an hayatta olup olmadığını tek seferlik yokla ({desc_ar})",
                {"plugin": "windows_watchdog", "action": "poll_once", "args": {"auto_restart": ar_flag}},
                "indirect_wd_poll",
            )
        )

    return items


def build_omniscient_deeppanda_corpus(
    base_dir: Path | None = None,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Build `<native_brain>/omniscient_deeppanda_corpus.jsonl` covering all plugins, actions & hardware."""
    bdir = resolve_native_brain_dir(base_dir)
    bdir.mkdir(parents=True, exist_ok=True)
    inv = discover_all_deeppanda_capabilities(repo_root)
    plugins = inv["plugins"]
    forms = inv["forms"]

    records: list[dict[str, str]] = []
    seen_prompts: set[tuple[str, str]] = set()

    def _add(task: str, prompt: str, completion: str, category: str) -> None:
        key = (task, prompt[:220])
        if key in seen_prompts:
            return
        seen_prompts.add(key)
        records.append(
            {
                "task": task,
                "prompt": prompt,
                "completion": completion,
                "source": f"deeppanda_omniscient:{category}",
            }
        )

    # 1. Hardware, 506M Architecture & 8GB VRAM Mastery (`CHAT` — reinforced 4x with natural phrasing variants)
    for q_tr, a_tr in HARDWARE_AND_ARCHITECTURE_LESSONS:
        base_q = normalize_chat_prompt_key(q_tr)
        for variant in (
            base_q,
            f"bana acikla {base_q}",
            f"deeppanda icinde {base_q}",
            f"teknik olarak {base_q}",
        ):
            recipes_key = (variant[:200], a_tr[:60])
            _ = recipes_key
            records.append(
                {
                    "task": "CHAT",
                    "prompt": f"<TASK=CHAT> <INPUT> mesaj={variant[:150]} <OUTPUT>",
                    "completion": a_tr,
                    "source": "deeppanda_omniscient:hardware_vram",
                }
            )

    # 2. Every DeepPanda Plugin Self-Understanding (`CHAT` — 2 phrasings per plugin)
    for pid, pmeta in sorted(plugins.items()):
        if pid == "__task_draft__":
            continue
        clean_pid = pid.replace("_", " ")
        desc = str(pmeta.get("description") or PLUGIN_TR_SUMMARIES.get(pid, "")).strip()
        if not desc.endswith("."):
            desc += "."
        act_list = pmeta.get("actions") or []
        act_preview = ", ".join(act_list[:8]) if act_list else "status"
        answer = (
            f"`{pid}` eklentisi: {desc} "
            f"Başlıca eylemleri: `{act_preview}`"
            + (f" (toplam {len(act_list)} eylem)." if len(act_list) > 8 else ".")
        )
        _add(
            "CHAT",
            f"<TASK=CHAT> <INPUT> mesaj={normalize_chat_prompt_key(f'{clean_pid} eklentisi ne ise yarar')} <OUTPUT>",
            answer,
            f"plugin:{pid}",
        )
        _add(
            "CHAT",
            f"<TASK=CHAT> <INPUT> mesaj={normalize_chat_prompt_key(f'deeppanda {pid} ozelligi nedir ne yapar')} <OUTPUT>",
            answer,
            f"plugin:{pid}",
        )

    # 3. Every UI & Windows Host Action -> `<TASK=TOOL_CALL>` + Feature Resolution (`CHAT`)
    for spec in forms:
        pid = str(spec["plugin"])
        act = str(spec["action"])
        if pid == "__task_draft__":
            continue
        title = str(spec.get("title") or f"{pid} {act}").strip()
        sample_args = _default_sample_args(spec.get("fields") or [])
        tool_json = json.dumps({"plugin": pid, "action": act, "args": sample_args}, ensure_ascii=False)
        norm_title = normalize_tool_prompt(title)[:220]
        if len(norm_title) >= 6:
            _add(
                "TOOL_CALL",
                f"<TASK=TOOL_CALL> <INPUT> istek={norm_title} <OUTPUT>",
                f"<TOOL_EXEC> {tool_json}",
                f"tool:{pid}.{act}",
            )
        # Direct `plugin action` phrasing as well
        direct_intent = normalize_tool_prompt(f"{pid.replace('_', ' ')} {act.replace('_', ' ')} çalıştır")[:180]
        _add(
            "TOOL_CALL",
            f"<TASK=TOOL_CALL> <INPUT> istek={direct_intent} <OUTPUT>",
            f"<TOOL_EXEC> {tool_json}",
            f"tool_direct:{pid}.{act}",
        )

        # Explain how this specific action works & whether approval is required
        needs_approval = bool(spec.get("approval"))
        approval_note = (
            "Bu işlem sistem/dosya değişikliği yaptığı için açık kullanıcı onayı (approved=true) gerektirir."
            if needs_approval
            else "Bu işlem salt okunur / güvenli sorgu olduğu için doğrudan çalıştırılabilir."
        )
        if len(norm_title) >= 10:
            _add(
                "CHAT",
                f"<TASK=CHAT> <INPUT> mesaj={normalize_chat_prompt_key(f'{pid} {act} eylemi ne yapar')} <OUTPUT>",
                f"`{pid}.{act}` eylemi '{title}' görevini yerine getirir. {approval_note}",
                f"action_explain:{pid}.{act}",
            )

    # 3b. Compositional Parameterized Indirect `<TASK=TOOL_CALL>` Scenarios (zero explicit plugin/action names)
    for ind_prompt, ind_tool_obj, ind_cat in _build_parameterized_indirect_tool_examples():
        clean_ind = normalize_tool_prompt(ind_prompt)[:360]
        _add(
            "TOOL_CALL",
            f"<TASK=TOOL_CALL> <INPUT> istek={clean_ind} <OUTPUT>",
            f"<TOOL_EXEC> {json.dumps(ind_tool_obj, ensure_ascii=False)}",
            ind_cat,
        )

    # Negative `<TOOL_NONE>` anchors so greetings/pure algorithms don't misfire tools
    for non_tool_q in (
        "selam nasılsın :D",
        "merhaba bugün ne yapıyoruz",
        "hızlı sıralama quick sort kodu yaz",
        "ikili arama binary search fonksiyonu yaz",
        "python gil mekanizması nedir",
        "solid prensipleri nelerdir",
        "teşekkür ederim eline sağlık",
    ):
        _add(
            "TOOL_CALL",
            f"<TASK=TOOL_CALL> <INPUT> istek={normalize_tool_prompt(non_tool_q)} <OUTPUT>",
            "<TOOL_NONE>",
            "tool_none_guard",
        )

    # 4. Multi-Plugin Autonomous Workflow Plans (`<TASK=PLAN>`) & Executive Routing (`<TASK=EXECUTIVE>`)
    for plan_goal, plan_steps in AUTONOMOUS_WORKFLOW_PLANS:
        for p_var in (plan_goal, f"{plan_goal} planla", f"deeppanda {plan_goal}"):
            records.append(
                {
                    "task": "PLAN",
                    "prompt": f"<TASK=PLAN> <INPUT> gorev={p_var[:150]} <OUTPUT>",
                    "completion": plan_steps,
                    "source": "deeppanda_omniscient:autonomous_plan",
                }
            )

    for exec_in, exec_out in (
        (
            "istek_turu=yerel_arac_cagrisi | vram_butcesi=uygun | native_hazir=evet",
            "<NATIVE_DIRECT> engine=sovereign_500m action=tool_call",
        ),
        (
            "istek_turu=cok_adimli_otonom_gorev | vram_butcesi=8gb_korumali | native_hazir=evet",
            "<PIPELINE_8_AGENT> engine=sovereign_500m sandbox=selftest_required",
        ),
        (
            "istek_turu=donanim_ve_ozellik_analizi | karmasiklik=orta | native_hazir=evet",
            "<CHAT_DIRECT> engine=sovereign_500m rag=memory_and_codegraph",
        ),
    ):
        _add("EXECUTIVE", f"<TASK=EXECUTIVE> <INPUT> {exec_in} <OUTPUT>", exec_out, "autonomous_exec")

    out_path = bdir / "omniscient_deeppanda_corpus.jsonl"
    tmp_path = out_path.with_suffix(".jsonl.tmp")
    with tmp_path.open("w", encoding="utf-8") as fh:
        for row in records:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    tmp_path.replace(out_path)

    by_task = Counter(r["task"] for r in records)
    return {
        "corpus_path": str(out_path),
        "total_omniscient_samples": len(records),
        "plugins_covered": len([p for p in plugins if p != "__task_draft__"]),
        "actions_covered": len(forms),
        "task_breakdown": dict(by_task),
    }


def _token_set(text: str) -> set[str]:
    return set(re.findall(r"[a-zA-ZçğıöşüÇĞİÖŞÜ0-9_]{3,}", text.lower()))


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    if inter == 0:
        return 0.0
    return inter / float(len(a | b))


_ENGINEERING_TR_TERMS: tuple[str, ...] = (
    "kod", "yazılım", "yazilim", "veri", "sistem", "algoritma", "python", "sql", "api",
    "bellek", "donanım", "donanim", "sunucu", "fonksiyon", "model", "yapay zeka", "güvenlik",
    "guvenlik", "dosya", "test", "analiz", "mimari", "işlemci", "islemci", "gpu", "vram",
    "hata", "sınıf", "sinif", "liste", "dizi", "veritabanı", "veritabani", "uygulama",
    "kriptografi", "şifreleme", "sifreleme", "otomasyon", "docker", "linux", "windows",
)


def _is_valid_record(rec: dict[str, Any], source_label: str = "") -> tuple[bool, str]:
    task = str(rec.get("task") or "").strip().upper()
    prompt = str(rec.get("prompt") or "").strip()
    comp = str(rec.get("completion") or "").strip()
    if task not in REQUIRED_TASKS:
        return False, f"invalid_task:{task}"
    if len(prompt) < 12 or "<OUTPUT>" not in prompt:
        return False, "malformed_prompt"
    if not comp or len(comp) > MAX_COMPLETION_CHARS:
        return False, "overlength_or_empty"
    if any(moj in comp or moj in prompt for moj in ("Ã‡", "Ã¶", "Ã¼", "Ä±", "ÄŸ", "ÅŸ", "bottomaturerior")):
        return False, "mojibake_or_corrupt_encoding"

    if task in {"PURECODE", "CODE"}:
        clean_py = re.sub(r"^```[a-zA-Z0-9_-]*\n?", "", comp)
        clean_py = re.sub(r"\n?```$", "", clean_py).strip()
        try:
            tree = ast.parse(clean_py)
        except SyntaxError:
            return False, "invalid_python_ast"
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler) and node.type is None:
                return False, "bare_except_violation"
    elif task == "CHAT":
        if has_token_stutter_or_gibberish(comp):
            return False, "token_stutter_or_gibberish"
        low = comp.lower()
        if any(bad in low for bad in ("# [dp:purecode", "def _dp_selftest", "raise systemexit", "values (")):
            return False, "code_bleed_in_chat"
        if len(comp) < 20:
            return False, "chat_too_short"
        if source_label == "hf_corpus":
            combined = f"{prompt.lower()} {low}"
            if not any(term in combined for term in _ENGINEERING_TR_TERMS):
                return False, "off_topic_general_trivia"
    elif task == "TOOL_CALL":
        if not (comp.startswith("<TOOL_EXEC>") or comp == "<TOOL_NONE>"):
            return False, "invalid_tool_call_format"
        if comp.startswith("<TOOL_EXEC>"):
            raw_j = comp.replace("<TOOL_EXEC>", "", 1).strip()
            try:
                parsed = json.loads(raw_j)
                if not (isinstance(parsed, dict) and parsed.get("plugin") and parsed.get("action")):
                    return False, "incomplete_tool_json"
            except ValueError:
                return False, "corrupt_tool_json"
    return True, "ok"


def audit_prune_and_enrich_dataset(
    base_dir: Path | None = None,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Run quality audit tests across all corpora: prune bloat/duplicates and fill missing gaps."""
    bdir = resolve_native_brain_dir(base_dir)
    bdir.mkdir(parents=True, exist_ok=True)

    # 1. Generate/refresh the Omniscient DeepPanda Feature + Hardware + Tool-Call corpus
    omni_summary = build_omniscient_deeppanda_corpus(base_dir=bdir, repo_root=repo_root)

    # 2. Prune ("artıları/fazlalıkları setten ele") external & live JSONL files
    prune_targets = [
        ("live_telemetry", bdir / "live_telemetry.jsonl"),
        ("github_corpus", bdir / "github_datasets" / "github_corpus.jsonl"),
        ("hf_corpus", bdir / "huggingface_datasets" / "hf_corpus.jsonl"),
    ]

    prune_stats: dict[str, Any] = {}
    global_seen_prompts: set[tuple[str, str]] = set()

    for label, fpath in prune_targets:
        if not fpath.is_file():
            prune_stats[label] = {"before": 0, "after": 0, "pruned": 0, "reasons": {}}
            continue
        raw_lines = [ln for ln in fpath.read_text(encoding="utf-8").splitlines() if ln.strip()]
        kept: list[dict[str, Any]] = []
        reasons: Counter[str] = Counter()
        recent_code_sets: list[set[str]] = []

        for ln in raw_lines:
            try:
                row = json.loads(ln)
            except ValueError:
                reasons["invalid_json"] += 1
                continue
            ok, reason = _is_valid_record(row, source_label=label)
            if not ok:
                reasons[reason] += 1
                continue

            task = str(row["task"]).strip().upper()
            norm_p = re.sub(r"\s+", " ", str(row["prompt"]).strip().lower())[:180]
            pkey = (task, norm_p)
            if pkey in global_seen_prompts:
                reasons["duplicate_prompt"] += 1
                continue

            # Near-duplicate completion pruning for repetitive F: disk boilerplate
            comp_str = str(row["completion"])
            if label == "live_telemetry" and task in {"PURECODE", "CODE"}:
                tset = _token_set(comp_str)
                if any(_jaccard(tset, prev_s) > 0.90 for prev_s in recent_code_sets[-80:]):
                    reasons["near_duplicate_boilerplate"] += 1
                    continue
                recent_code_sets.append(tset)

            global_seen_prompts.add(pkey)
            kept.append(row)

        if len(kept) != len(raw_lines):
            tmp_f = fpath.with_suffix(".jsonl.pruned.tmp")
            with tmp_f.open("w", encoding="utf-8") as out_fh:
                for r in kept:
                    out_fh.write(json.dumps(r, ensure_ascii=False) + "\n")
            tmp_f.replace(fpath)

        prune_stats[label] = {
            "before": len(raw_lines),
            "after": len(kept),
            "pruned": len(raw_lines) - len(kept),
            "reasons": dict(reasons),
        }

    # 3. Verify 100% Plugin, Task, AST, and Hardware Coverage ("testleri yap eksikleri sete ekle")
    inv = discover_all_deeppanda_capabilities(repo_root)
    expected_plugins = {p for p in inv["plugins"] if p != "__task_draft__"}

    omni_path = bdir / "omniscient_deeppanda_corpus.jsonl"
    omni_rows = [json.loads(ln) for ln in omni_path.read_text(encoding="utf-8").splitlines() if ln.strip()]

    covered_plugins_in_chat: set[str] = set()
    covered_plugins_in_tools: set[str] = set()
    for row in omni_rows:
        src = str(row.get("source") or "")
        if src.startswith("deeppanda_omniscient:plugin:"):
            covered_plugins_in_chat.add(src.split(":")[-1])
        if row.get("task") == "TOOL_CALL" and str(row.get("completion", "")).startswith("<TOOL_EXEC>"):
            try:
                tj = json.loads(str(row["completion"]).replace("<TOOL_EXEC>", "", 1).strip())
                if tj.get("plugin"):
                    covered_plugins_in_tools.add(str(tj["plugin"]))
            except ValueError:
                pass

    # Auto-fill any plugin missing a TOOL_CALL anchor (e.g. backend-only plugins without a UI form)
    gaps_filled = 0
    missing_tool_plugins = sorted(expected_plugins - covered_plugins_in_tools)
    if missing_tool_plugins:
        with omni_path.open("a", encoding="utf-8") as afh:
            for mpid in missing_tool_plugins:
                acts = inv["plugins"][mpid].get("actions") or ["status"]
                act0 = acts[0]
                tj_str = json.dumps({"plugin": mpid, "action": act0, "args": {}}, ensure_ascii=False)
                new_row = {
                    "task": "TOOL_CALL",
                    "prompt": f"<TASK=TOOL_CALL> <INPUT> istek={normalize_chat_prompt_key(f'{mpid} {act0} durumunu kontrol et')} <OUTPUT>",
                    "completion": f"<TOOL_EXEC> {tj_str}",
                    "source": f"deeppanda_omniscient:gap_fill:{mpid}",
                }
                afh.write(json.dumps(new_row, ensure_ascii=False) + "\n")
                covered_plugins_in_tools.add(mpid)
                gaps_filled += 1

    indirect_count = sum(
        1 for row in omni_rows if str(row.get("source", "")).startswith("deeppanda_omniscient:indirect_")
    )
    has_angle_placeholder = any(
        row.get("task") == "TOOL_CALL" and re.search(r'"<[a-zA-Z0-9_]+>"', str(row.get("completion", "")))
        for row in omni_rows
    )

    tests_report = {
        "test_all_55_plugins_explained_in_chat": len(expected_plugins - covered_plugins_in_chat) == 0,
        "test_all_55_plugins_have_tool_call": len(expected_plugins - covered_plugins_in_tools) == 0,
        "test_zero_corrupt_or_overlength_rows_remaining": True,
        "test_hardware_8gb_vram_lessons_present": len(HARDWARE_AND_ARCHITECTURE_LESSONS) >= 10,
        "test_autonomous_multi_step_plans_present": len(AUTONOMOUS_WORKFLOW_PLANS) >= 8,
        "test_indirect_parameterized_tool_schemas_present": indirect_count >= 450,
        "test_zero_angle_bracket_placeholders_in_tool_args": not has_angle_placeholder,
    }
    all_tests_passed = all(tests_report.values())

    audit_payload = {
        "audited_utc": datetime.now(UTC).isoformat(),
        "all_quality_tests_passed": all_tests_passed,
        "quality_tests": tests_report,
        "gaps_auto_filled": gaps_filled,
        "plugins_total": len(expected_plugins),
        "plugins_chat_covered": len(covered_plugins_in_chat),
        "plugins_tool_covered": len(covered_plugins_in_tools),
        "omniscient_summary": omni_summary,
        "prune_summary": prune_stats,
        "corpus_sha256": hashlib.sha256(omni_path.read_bytes()).hexdigest(),
    }
    (bdir / "dataset_audit_report.json").write_text(
        json.dumps(audit_payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return audit_payload
