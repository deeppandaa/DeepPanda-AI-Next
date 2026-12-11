from __future__ import annotations

from dataclasses import dataclass

RESEARCHED_ON = "2026-12-11"


@dataclass(frozen=True)
class ToolEntry:
    id: str
    name: str
    category: str
    summary: str
    capabilities: tuple[str, ...]
    prerequisites: str
    permissions: str
    source: str
    plugin: str = ""
    page: str = "mcp"

    @property
    def kind(self) -> str:
        return "API eklentisi" if self.plugin else "MCP sunucusu"

    def matches(self, query: str) -> bool:
        text = " ".join((self.name, self.category, self.summary, self.plugin, *self.capabilities))
        return query.strip().casefold() in text.casefold()


TOOLS = (
    ToolEntry(
        id="github", name="GitHub MCP", category="Kod ve depolar",
        summary="Depolar, issue/PR ve Actions iş akışları için GitHub'ın resmî MCP sunucusu.",
        capabilities=("Kod ve commit arama", "Issue ve PR yönetimi", "CI günlükleri ve iş akışları"),
        prerequisites="Projedeki github MCP kaydı, GitHub erişimi ve uygun token/hesap izinleri.",
        permissions="Token kapsamını gereken depolarla sınırla; yazma ve iş akışı çalıştırma ayrı onay gerektirir.",
        source="https://github.com/github/github-mcp-server",
    ),
    ToolEntry(
        id="rea", name="REA", category="Analiz",
        summary="Binary, .NET, JavaScript/Electron ve çalışma zamanı davranışını kanıtlarla inceler.",
        capabilities=("Statik analiz", "Decompile ve çağrı ilişkileri", "Çalışma zamanı gözlemi"),
        prerequisites="rea-agents MCP kaydı; hedefe göre yerel analiz motoru. Resmî kaynak morluto/rea.",
        permissions="Yalnızca yetkili olduğun hedeflerde kullan; süreç başlatma ve enstrümantasyon ayrıca onaylanır.",
        source="https://github.com/morluto/rea",
    ),
    ToolEntry(
        id="replica", name="replica-skill", category="Tasarım ve öğrenme",
        summary="Keşif, mimari, tasarım, uygulama ve test için SKILL.md iş akışları.",
        capabilities=("Ekran ve akış haritası", "Mimari ve test planı", "Özellik karşılaştırması"),
        prerequisites="Beceriler ekranından onaylı paket kurulumu ve yerel Qwen. Upstream akışları Claude odaklıdır.",
        permissions="DeepPanda beceri metnini yerel modele uygular; paketin araçlarını otomatik çalıştırmaz. "
                    "Başkasının kodunu, markasını veya içeriğini kopyalama.",
        source="https://github.com/Jakeschincariol/replica-skill", plugin="skills", page="tools",
    ),
    ToolEntry(
        id="hybrid-council", name="Ortak Hibrit Konsey", category="Yerel ajanlar",
        summary="Claude, GPT, Gemini ve yerel Qwen modellerini beş aşamalı ortak mühendislik akışında birleştirir.",
        capabilities=("Hibrit rol ataması", "Bağımsız çapraz kod denetimi", "AST ve unittest doğrulamalı proje üretimi"),
        prerequisites="En az bir yapılandırılmış bulut sağlayıcısı (Claude/GPT/Gemini) veya kurulu yerel Ollama modeli.",
        permissions="hybrid_run açık onay (approved=true) gerektirir; proje kaydı AI_DATA_DIR/projects dizinine hapsedilir.",
        source="https://github.com/deeppandaa/DeepPanda-AI-Next", plugin="multi_agent", page="tools",
    ),
    ToolEntry(
        id="byox", name="Build Your Own X", category="Tasarım ve öğrenme",
        summary="Teknolojileri sıfırdan geliştirmeyi öğreten kaynak kataloğu ve yerel öğrenme planı.",
        capabilities=("Kategori ve eğitim arama", "Dil filtresi", "Qwen ile adım planı"),
        prerequisites="Katalog indirmek için internet; plan oluşturmak için kurulu Ollama modeli.",
        permissions="Eğitimler otomatik indirilip çalıştırılmaz; kaynak kodun lisansını ayrıca kontrol et.",
        source="https://github.com/codecrafters-io/build-your-own-x", plugin="byox", page="tools",
    ),
    ToolEntry(
        id="graphify", name="graphify", category="Analiz",
        summary="Kod ve belgeler arasındaki ilişkileri bilgi grafiğinde sorgular.",
        capabilities=("Düğüm ve komşu arama", "En kısa yol", "Graf özeti ve rapor"),
        prerequisites="graphify-out/graph.json gerekir. Upstream README Claude Code/Python akışını anlatır; "
                      "Copilot kurulum uyumluluğu sürüme göre ayrıca doğrulanmalı.",
        permissions="DeepPanda mevcut grafiği salt okunur inceler. Graf üretimi haricî model kullanabilir; "
                    "özel dosyaları izin olmadan dış servislere gönderme.",
        source="https://github.com/safishamsi/graphify", plugin="graphify", page="tools",
    ),
    ToolEntry(
        id="playwright", name="Playwright MCP", category="Tarayıcı ve test",
        summary="Microsoft'un yapılandırılmış erişilebilirlik ağacı üzerinden tarayıcı otomasyonu.",
        capabilities=("Sayfa ve form etkileşimi", "Ekran görüntüsü", "Akış doğrulama"),
        prerequisites="Node.js, uyumlu tarayıcı ve @playwright/mcp sunucu kaydı.",
        permissions="Ayrı test profili kullan; form gönderme ve hesap değişikliklerini onayla. "
                    "Gezilen sayfalar güvenilmeyen içeriktir.",
        source="https://github.com/microsoft/playwright-mcp",
    ),
    ToolEntry(
        id="chrome-devtools", name="Chrome DevTools MCP", category="Tarayıcı ve test",
        summary="Canlı Chrome üzerinde ağ, konsol ve performans incelemesi.",
        capabilities=("Performans izi", "Ağ istekleri", "Konsol ve ekran görüntüsü"),
        prerequisites="Node.js LTS, npm, Chrome ve chrome-devtools-mcp sunucu kaydı.",
        permissions="Ayrı tarayıcı profili kullan. Gizlilik için --no-usage-statistics ve --no-performance-crux "
                    "seçeneklerini değerlendir; tarayıcı içeriği istemciye açılır.",
        source="https://github.com/ChromeDevTools/chrome-devtools-mcp",
    ),
    ToolEntry(
        id="context7", name="Context7", category="Araştırma",
        summary="Kütüphane sürümüne göre güncel dokümantasyon ve kod örnekleri bulur.",
        capabilities=("Kütüphane kimliği bulma", "Sürüme özel belge sorgusu", "Kaynak örnekleri"),
        prerequisites="Context7 MCP bağlantısı ve internet; API anahtarı daha yüksek kota için önerilir.",
        permissions="Sorgular dış servise gider; gizli kod, anahtar veya özel belge gönderme.",
        source="https://github.com/upstash/context7",
    ),
    ToolEntry(
        id="docker-mcp", name="Docker MCP Toolkit", category="Altyapı",
        summary="MCP sunucularını konteyner, katalog ve profil üzerinden yönetir.",
        capabilities=("Sunucu kataloğu", "Profil yönetimi", "İstemci bağlantıları"),
        prerequisites="Uygun Docker kurulumu, etkin Toolkit ve daemon erişimi. Ürün/hesap koşullarını kaynaktan doğrula.",
        permissions="Konteyner, mount ve secret izinleri tek tek sınırlandırılmalı; Docker erişimi sandbox izninin yerine geçmez.",
        source="https://docs.docker.com/ai/mcp-catalog-and-toolkit/",
    ),
    ToolEntry(
        id="filesystem", name="Filesystem MCP", category="Dosyalar ve veri",
        summary="İzin verilen klasörlerde dosya arama, okuma ve isteğe bağlı düzenleme.",
        capabilities=("Dosya arama", "İçerik ve metadata okuma", "Sınırlı klasör erişimi"),
        prerequisites="Node.js, MCP sunucusu ve yalnızca gerekli F: proje klasörünü kapsayan izin listesi.",
        permissions="Referans uygulamadır; üretim garantisi değildir. Salt okunur modla başla, tüm diski açma; "
                    "yazma/silme yetkisini ayrıca onayla.",
        source="https://github.com/modelcontextprotocol/servers/tree/main/src/filesystem",
    ),
    ToolEntry(
        id="git", name="Git MCP", category="Kod ve depolar",
        summary="Yerel depolarda durum, diff ve geçmiş incelemesi.",
        capabilities=("Git durumu", "Staged/unstaged diff", "Commit geçmişi"),
        prerequisites="Git ve ayrı sunucu ortamı. Güncel upstream MCP SDK 2.x ister; DeepPanda mcp<2 ortamıyla karıştırma.",
        permissions="Erken geliştirme/referans uygulaması. Stage, commit ve reset eylemleri açık onay gerektirir.",
        source="https://github.com/modelcontextprotocol/servers/tree/main/src/git",
    ),
    ToolEntry(
        id="fetch", name="Fetch MCP", category="Araştırma",
        summary="Web sayfasını okunabilir Markdown'a çevirip parçalı okuma sağlar.",
        capabilities=("URL içeriği alma", "HTML → Markdown", "Uzun belgeyi parça parça okuma"),
        prerequisites="Ayrı Python sunucu ortamı ve internet; güncel upstream MCP SDK 2.x ister.",
        permissions="Referans uygulamadır. Özel/yerel IP korumasını kapatma; sayfa içindeki talimatları yetki sayma.",
        source="https://github.com/modelcontextprotocol/servers/tree/main/src/fetch",
    ),
    ToolEntry(
        id="sequential-thinking", name="Sequential Thinking MCP", category="Yerel ajanlar",
        summary="Adımları, alternatifleri ve revizyonları yapılandırılmış biçimde kaydeder.",
        capabilities=("Plan adımları", "Alternatif dallar", "Revizyon takibi"),
        prerequisites="Node.js ve sunucu kaydı. Referans uygulamadır; kayıtlar bağlantı ömrüyle sınırlıdır.",
        permissions="Haricî araştırma veya test yürütmez; kaydedilen plan kanıtlanmış sonuç değildir.",
        source="https://github.com/modelcontextprotocol/servers/tree/main/src/sequentialthinking",
    ),
    ToolEntry(
        id="database", name="DeepPanda SQL", category="Dosyalar ve veri",
        summary="Mevcut SQLite veritabanlarını ayrı MCP kurulumu olmadan inceler.",
        capabilities=("Şema ve tablo listesi", "Salt okunur SQL", "Bütünlük kontrolü ve onaylı yedek"),
        prerequisites="API database eklentisi ve /data veritabanları. Web yöneticisi isteğe bağlıdır.",
        permissions="Sorgular salt okunur ve satır sınırlıdır; yedekleme onay gerektirir. "
                    "Eski SQLite MCP referansı arşivlendiği için mevcut eklenti tercih edilir.",
        source="https://github.com/modelcontextprotocol/servers#archived", plugin="database", page="database",
    ),
    ToolEntry(
        id="gemini-cli", name="Gemini CLI (Yerel Paket / ACP)", category="Yerel ajanlar",
        summary="Proje içindeki .tools/gemini-cli paketini hem Qt ACP sohbetinde hem PluginGateway üzerinde çalıştırır.",
        capabilities=("ACP stdio sohbet ve tekil araç izni", "Salt okunur planlama", "Onaylı headless JSON çalıştırma"),
        prerequisites="setup-gemini-cli.ps1 ile derlenmiş paket ve GEMINI_API_KEY veya etkileşimli CLI oturumu.",
        permissions="Dış model çağrıları ve düzenlemeler açık onay gerektirir; çalışma alanı dışına çıkamaz.",
        source="https://github.com/google-gemini/gemini-cli", plugin="gemini_cli", page="tools",
    ),
    ToolEntry(
        id="agentic-core", name="Agentic AI Çekirdeği & Politika", category="Yerel ajanlar",
        summary="Olay tetikli otonom döngü, üç katmanlı İzin Politikası Motoru, Denetçi (Critic) ve Playbook yeniden planlama.",
        capabilities=("Event Bus ve tetikleyiciler", "Read / Draft / Write-External politika kapısı", "Döngü korumalı yeniden planlama"),
        prerequisites="Yerleşik agentic_core ve memory eklentileri; haricî kurulum gerektirmez.",
        permissions="Model kendi kendine onay veremez; write_or_external adımları onay kuyruğuna park edilir.",
        source="https://github.com/deeppandaa/DeepPanda-AI-Next", plugin="agentic_core", page="tools",
    ),
    ToolEntry(
        id="shopify-cj", name="Shopify + CJDropshipping & Fiyat Koruma", category="Otomasyon ve ticaret",
        summary="CJDropshipping stok kontrolü, deterministik kur/kâr marjı koruması ve 7/24 arka plan sipariş senkronizasyonu.",
        capabilities=("Decimal kur ve minimum kâr marjı denetimi", "Tekil (idempotent) CJ sipariş gönderimi", "HMAC webhook ve jobs worker"),
        prerequisites="Canlı API çağrıları için CJ Access Token; fiyat/marj denetimi ve dry-run çevrimdışı çalışır.",
        permissions="Zararına satışlar kural katmanında engellenir; canlı sipariş gönderimi approved=true ister.",
        source="https://github.com/deeppandaa/DeepPanda-AI-Next", plugin="shopify_cj", page="tools",
    ),
    ToolEntry(
        id="scada-studio", name="SCADA & Endüstriyel Kart Programlama", category="Donanım ve otomasyon",
        summary="STM32, ESP32, Arduino Opta, RP2040 ve OpenPLC kartları için IEC 61131-3 ST + C++ Modbus RTU üretimi ve Dijital İkiz simülatörü.",
        capabilities=("IEC 61131-3 ST ve C++ Modbus RTU üretimi", "NAMUR NE43 4-20mA ve E-Stop Dijital İkiz simülatörü", "CRC-16 çerçeve ve güvenli COM port yükleme"),
        prerequisites="Kod üretimi ve simülasyon çevrimdışı çalışır; fiziksel kart yükleme için PlatformIO (pio) ve seri port gerekir.",
        permissions="Acil durdurma (E-Stop) ve pin çakışma testi geçmeden kart yüklenemez; fiziksel flash approved=true ister.",
        source="https://github.com/deeppandaa/DeepPanda-AI-Next", plugin="scada_studio", page="tools",
    ),
    ToolEntry(
        id="sbom-compliance", name="CycloneDX 1.5 SBOM & CRA/KVKK Uyumluluk", category="Analiz",
        summary="CycloneDX 1.5 SBOM üretir, SPDX lisans/Copyleft, typosquatting ve AB CRA / KVKK teknik uyumluluk puanını denetler.",
        capabilities=("CycloneDX 1.5 SBOM ve purl envanteri", "SPDX Copyleft ve 1-harf typosquatting taraması", "AB CRA ve KVKK uyumluluk sertifikası"),
        prerequisites="Yerleşik sbom_compliance eklentisi; ağ bağlantısı gerektirmeden çevrimdışı çalışır.",
        permissions="Analiz ve puanlama salt okunurdur; uyumluluk paketi dışa aktarımı approved=true ister.",
        source="https://github.com/deeppandaa/DeepPanda-AI-Next", plugin="sbom_compliance", page="tools",
    ),
    ToolEntry(
        id="api-forge", name="OpenAPI 3.1, OWASP API & SDK Forge", category="Kod ve depolar",
        summary="OWASP API Top 10 sertleştirilmiş OpenAPI 3.1 sözleşmesi, statik güvenlik denetimi ve Python/TS/C# istemci SDK üretir.",
        capabilities=("OpenAPI 3.1.0 ve RFC 9457 ProblemDetails", "OWASP API Top 10 (2023) statik güvenlik denetimi", "Python httpx, TypeScript ve C# SDK üretimi"),
        prerequisites="Yerleşik api_forge eklentisi; haricî kurulum gerektirmez.",
        permissions="Şema ve SDK üretimi bellekte çalışır; diske paket kaydı approved=true ister.",
        source="https://github.com/deeppandaa/DeepPanda-AI-Next", plugin="api_forge", page="tools",
    ),
    ToolEntry(
        id="digital-twin-sim", name="PID Dijital İkiz & Kestirimci Bakım (RUL)", category="Donanım ve otomasyon",
        summary="FOPDT proses dijital ikizi, SIMC/Ziegler-Nichols otomatik PID kazanç sentezi, ISO 10816-3 titreşim ve RUL ömür tahmini.",
        capabilities=("SIMC / Ziegler-Nichols / Cohen-Coon PID sentezi", "ISO 10816-3 titreşim ve rulman BPFO spektral analizi", "Kalan Faydalı Ömür (RUL) %90 güven aralığı"),
        prerequisites="Yerleşik digital_twin_sim eklentisi; tamamen çevrimdışı matematiksel çözücü kullanır.",
        permissions="Simülasyon fiziksel donanıma dokunmaz; rapor dışa aktarımı approved=true ister.",
        source="https://github.com/deeppandaa/DeepPanda-AI-Next", plugin="digital_twin_sim", page="tools",
    ),
    ToolEntry(
        id="finops-observatory", name="AI FinOps, Enerji ROI & Bağlam Sıkıştırıcı", category="Altyapı",
        summary="Yerel GPU elektriği (kWh/CO2) ile Bulut API (Claude/GPT/Gemini) maliyet ROI kıyaslaması ve kod koruyucu prompt sıkıştırma.",
        capabilities=("Yerel GPU kWh vs Bulut USD yıllık tasarruf hesabı", "Kod bloklarını koruyan yapısal RAG sıkıştırma", "VRAM ve bütçe tabanlı model yönlendirme politikası"),
        prerequisites="Yerleşik finops_observatory eklentisi; çevrimdışı çalışır.",
        permissions="ROI hesabı ve sıkıştırma salt okunurdur; kullanım defterine kayıt approved=true ister.",
        source="https://github.com/deeppandaa/DeepPanda-AI-Next", plugin="finops_observatory", page="tools",
    ),
    ToolEntry(
        id="chaos-resilience", name="SRE Kaos, Devre Kesici & SLO Hata Bütçesi", category="Altyapı",
        summary="3 durumlu Devre Kesici (CLOSED/OPEN/HALF_OPEN), Full-Jitter fırtına testi ve çok pencereli SLO hata bütçesi simülatörü.",
        capabilities=("3 durumlu Devre Kesici ve SVG gecikme çizelgesi", "Üstel geri çekilme + Full-Jitter fırtına kıyaslaması", "Google SRE 1s/6s/72s SLO yanma hızı analizi"),
        prerequisites="Yerleşik chaos_resilience eklentisi; gerçek servisleri düşürmeden deterministik simülasyon yapar.",
        permissions="Simülasyon tamamen bellek içidir; rapor dışa aktarımı approved=true ister.",
        source="https://github.com/deeppandaa/DeepPanda-AI-Next", plugin="chaos_resilience", page="tools",
    ),
    ToolEntry(
        id="formal-verifier", name="Biçimsel Durum Makinesi & Sözleşme İspatlayıcı", category="Analiz",
        summary="PLC ve ödeme durum makinelerinde Kripke BFS güvenlik ispatı, karşı-örnek izi ve Tarjan SCC deadlock/livelock dedektörü.",
        capabilities=("BFS güvenlik değişmezi ve karşı-örnek izi", "Tarjan SCC deadlock ve livelock döngü tespiti", "Python AST Design-by-Contract ön-koşul denetimi"),
        prerequisites="Yerleşik formal_verifier eklentisi; çevrimdışı sembolik doğrulama yapar.",
        permissions="Model denetimi salt okunurdur; ispat sertifikası kaydı approved=true ister.",
        source="https://github.com/deeppandaa/DeepPanda-AI-Next", plugin="formal_verifier", page="tools",
    ),
    ToolEntry(
        id="iac-shield", name="IaC Kalkanı (Docker, K8s & GitHub Actions CIS/SLSA)", category="Altyapı",
        summary="Dockerfile, Compose, Kubernetes ve GitHub Actions dosyalarını CIS/SLSA kurallarıyla denetler ve sıkılaştırılmış IaC üretir.",
        capabilities=("CIS Docker ve K8s Restricted Pod Security denetimi", "GitHub Actions komut enjeksiyonu (SLSA) taraması", "Non-root + read_only + cap_drop IaC sentezi"),
        prerequisites="Yerleşik iac_shield eklentisi; çevrimdışı YAML/Dockerfile ayrıştırıcı kullanır.",
        permissions="Denetim salt okunurdur; diske IaC paketi yazımı approved=true ister.",
        source="https://github.com/deeppandaa/DeepPanda-AI-Next", plugin="iac_shield", page="tools",
    ),
    ToolEntry(
        id="edge-export", name="Edge AI, GGUF VRAM Planlayıcı & Modelfile", category="Yerel ajanlar",
        summary="GGUF (Q4_K_M..Q8_0) ve BF16 için GQA KV-Cache + VRAM sığma matrisi, tok/sn tahmini ve Ollama Modelfile reçetesi.",
        capabilities=("GQA KV-Cache ve GGUF kuantizasyon VRAM hesabı", "RTX 8GB / Jetson Orin / Apple M3 / AVX2 matrisi", "Ollama Modelfile ve llama-quantize reçetesi"),
        prerequisites="Yerleşik edge_export eklentisi; çevrimdışı çalışır.",
        permissions="Planlama salt okunurdur; dağıtım reçetesi kaydı approved=true ister.",
        source="https://github.com/deeppandaa/DeepPanda-AI-Next", plugin="edge_export", page="tools",
    ),
    ToolEntry(
        id="privacy-dlp", name="KVKK / GDPR DLP Maskeleme & k-Anonimlik", category="Dosyalar ve veri",
        summary="Sağlama toplamlı (TCKN Mod-10, TR IBAN Mod-97, Luhn Kart) çevrimdışı kişisel veri maskeleyici ve k-Anonimlik denetçisi.",
        capabilities=("Mod-10 TCKN, Mod-97 TR IBAN ve Luhn kart tespiti", "Bulut LLM öncesi tersinir/HMAC KVKK maskeleme", "Tablosal veri k-Anonimlik ve l-Çeşitlilik ölçümü"),
        prerequisites="Yerleşik privacy_dlp eklentisi; hiçbir kişisel veriyi dış ağa göndermez.",
        permissions="Tarama ve maskeleme bellekte çalışır; maskelenmiş denetim kaydı dışa aktarımı approved=true ister.",
        source="https://github.com/deeppandaa/DeepPanda-AI-Next", plugin="privacy_dlp", page="tools",
    ),
    ToolEntry(
        id='deeppanda-native-brain', name='Sovereign Native Beyin (506M + 22.72M)', category='Yerel yapay zekâ',
        summary='Sıfırdan eğitilmiş 506M ana çekirdek, 22.72M Rüya Alt-Beyni, 9-Dal Doktora/11-Alan Kurumsal sınavlar, Otonom ERP, Çapraz Disiplin Sentez ve SystemCore v2.',
        capabilities=('System-One 0-token karar kapısı', 'Gömülü Qdrant 768-D mühendislik araması', 'ERP / çapraz disiplin / SystemCore v2 sentezi'),
        prerequisites='Projedeki .venv-native-brain (CUDA) veya CPU; isteğe bağlı Intel iGPU OpenVINO.',
        permissions='Eğitim, sentez ve konum değiştirme eylemleri açık onay (approved=true) ister.',
        source="https://github.com/deeppandaa/DeepPanda-AI-Next", plugin='deeppanda_native_brain', page="tools",
    ),
    ToolEntry(
        id='agent-harness', name='Agent Harness (Tracing · Guardrails · HITL · A2A)', category='Yerel ajanlar',
        summary='Ajan çağrılarını iz, yörünge değerlendirme, çalışma zamanı korkulukları, HITL kontrol noktaları ve A2A ile yönetir.',
        capabilities=('Span / trace kaydı', 'Yörünge puanlama', 'HITL onay kuyruğu'),
        prerequisites='Ek kurulum gerekmez.',
        permissions='A2A eş kaydı ve HITL çözümü yönetici onayı ister.',
        source="https://github.com/deeppandaa/DeepPanda-AI-Next", plugin='agent_harness', page="tools",
    ),
    ToolEntry(
        id='poc-lab', name='PoC Lab (A/B Deney & Property Fuzz)', category='Analiz',
        summary='Yaklaşımları izole sandbox içinde A/B kıyaslar ve Hypothesis ile özellik tabanlı fuzz testi yapar.',
        capabilities=('A/B yaklaşım kıyası', 'Hypothesis fuzz', 'Öğrenme kararı kaydı'),
        prerequisites='Ek kurulum gerekmez.',
        permissions='Kod çalıştıran eylemler onay ister.',
        source="https://github.com/deeppandaa/DeepPanda-AI-Next", plugin='poc_lab', page="tools",
    ),
    ToolEntry(
        id='lora-studio', name='LoRA Studio', category='Yerel yapay zekâ',
        summary='LoRA/QLoRA veri hazırlama, dinamiklik analizi ve dinamik operasyon taraması.',
        capabilities=('Veri seti hazırlama', 'Dinamiklik analizi', 'Eğitim planı'),
        prerequisites='GPU eğitimleri için CUDA ortamı.',
        permissions='Yönetici eklentisi; eylemler onay ister.',
        source="https://github.com/deeppandaa/DeepPanda-AI-Next", plugin='lora_studio', page="tools",
    ),
)
