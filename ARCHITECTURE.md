# DeepPanda AI Next — mimari ve tamamlanma ağacı

Son gözden geçirme: 16 Aralık 2026 (`v2.1.9`, MSIX `2.1.9.0`). Bu belge mevcut kaynak ağacını, doğrulanmış
çalıştırma sınırlarını ve tek kuruculu temiz başlangıç hedefini birlikte tanımlar.
Plan; GitHub'a yayın, commit veya mevcut kullanıcı verilerini temizleme izni vermez.

## Mevcut mimari ağacı

```text
DeepPanda AI Next (v2.1.9)
├─ Windows kurulum, mağaza ve başlatma
│  ├─ packaging/windows/Build-DeepPandaSetup.ps1 → DeepPanda-Setup.exe (kullanıcı kapsamlı Win32 kurucu + 20/20 Release Canary Gate)
│  │  └─ -CompileSourceless → kaynaksız (.pyc) DeepPanda-Trial-Setup.exe (30 günlük deneme)
│  ├─ packaging/microsoft-store/Build-MicrosoftStorePackage.ps1 (.msix 2.1.9.0, Invoke-Expression'sız; Store ID 9ND83RZ2W84R)
│  ├─ WinGet manifesti (paket 2.1.9, şema 1.6.0)
│  ├─ packaging/ollama/Ensure-LocalModels.ps1  Sıfır-UAC kullanıcı modu Ollama + başlangıç modeli kurulumu
│  ├─ desktop/model_installer_dialog.py  İlk kurulum 506M → 500B+ model seçimi/otomatik kurulum sihirbazı
│  │  └─ SHA-256 doğrulamalı DeepPanda-Sovereign-500M-BrainPack.zip; 480B/671B = Ollama Cloud Bridge (~0 MB disk)
│  ├─ Kullanıcı kapsamlı kurulum: %LOCALAPPDATA%\Programs\DeepPanda
│  ├─ Sabit SHA-256 ile doğrulanan Python 3.12.10 runtime (.venv + izole GPU .venv-native-brain)
│  ├─ Qt launcher → run-desktop.ps1 (hızlı soğuk açılış) → desktop.app (veya Standalone FastAPI :8787)
│  ├─ run-web.ps1 --profile web  Yalnız Web Studio profili
│  ├─ cli/*.cmd (14 sarmalayıcı) → python -m tools.dp_mcp_cli (kaynaksız .pyc kurulumlarda da çalışır)
│  ├─ tools/deeppanda_doctor.py  Salt-okunur kurulum/servis denetimi (gömülü Qdrant, native beyin, 70 eklenti/v2.1.9 yetenekleri)
│  ├─ tools/release_canary.py    Derleme öncesi 20 maddelik deterministik Release Canary doğrulama kapısı
│  ├─ switch-compose-profile.ps1  Onaylı, volume-silmeden profil geçişi
│  ├─ tools/run-isolated-python.ps1  Salt-okunur kaynaklı, ağsız CLI konteyneri
│  ├─ tools/build_local_graph.py  Kaynak göndermeyen AST grafiği üretimi
│  └─ Windows kaldırma kaydı ve Başlat menüsü kısayolu
├─ İstemciler
│  ├─ desktop/       PySide6 kontrol merkezi; API, 256-grup sayfalı ChatAgent ve Windows host araçları
│  │  ├─ forms.py + tool_forms.json  447 Qt formu (409 web formu / 55 grup + masaüstüne özel + 33 Windows host; (plugin, action) birleştirme)
│  │  ├─ tool_catalog.py / page_catalog.py  32 kartlık araç kataloğu
│  │  ├─ page_command_center.py  Otonom Komuta Merkezi (v2.1.9 hızlı eylemleri)
│  │  ├─ i18n.py        Canlı EN / TR arayüz (ağaç öğeleri, placeholder'lar, tembel formlar dahil)
│  │  └─ wizard_onboarding.py + model_installer_dialog.py  İlk kurulum ve model sihirbazları
│  ├─ frontend/      Nginx veya Standalone API ile sunulan Web Studio
│  │  ├─ / (tools.js: 55 grup / 405 form), /pe-lab.html, /portal.html, i18n.js (EN / TR)
│  │  └─ /engineering-hub.html + engineering-hub.js  14 stüdyo: SCADA NAMUR NE43, PID Dijital İkiz & RUL,
│  │     CycloneDX SBOM & CRA, OpenAPI 3.1 & SDK Forge, AI FinOps ROI, SRE Kaos & Devre Kesici,
│  │     Biçimsel Model Denetçisi, IaC Kalkanı & Edge GGUF, Çift-GPU & Intel XTU, System-One & 64-Uzman Haritası,
│  │     9-Dal Doktora & 11-Alan Kurumsal Sınav, Otonom ERP & Qdrant 768-D Hafıza,
│  │     Çapraz Disiplin Sistem Sentezleyici, SystemCore v2 Seri Port & Çevrimdışı EXE
│  └─ Sunucusuz kıyaslama portalı (GitHub Pages + Yandex Disk eşitlemesi; dist/yandex_disk_serverless_portal/)
├─ Sıfırdan Sovereign Cortex & Native Beyin Katmanı
│  ├─ backend/app/native_brain_core.py  511.25M (506M+ DP-CMG 12.288 sözlük) ByteLevel BPE + 28L GQA/RoPE/SwiGLU + <THINK>/<TOOL_EXEC>/<ANSWER>
│  ├─ backend/app/dream_subcortex.py    İzole 24.55M (22.72M+ DP-CMG 8.192 sözlük) sovereign_pro Rüya Alt-Beyni (8L, max_seq_len 3072)
│  │                                     + 2-deneme hata eskalasyonu + Ana Çekirdek sorgu/eğitim kilidi
│  ├─ backend/app/device_pipeline.py    5 Aşamalı Cihaz Keşfi -> Protokol -> Guard -> Arayüz -> Kendi Kendini Onaran .EXE Hattı (3D Yazıcı + 3-DOF Robot Kol TCP)
│  ├─ backend/app/intel_igpu_coprocessor.py  Intel iGPU OpenVINO GPU.0 FP16 IR alt-beyin, 768-D embedding, QuickSync, XTU danışmanı
│  ├─ backend/app/sovereign_system_one.py    System-One 0-token karar kapısı + 64 hücreli uzman ateşleme atlası (/v1/systemone)
│  ├─ backend/app/autonomous_engineer.py     Unittest Traceback tabanlı öz-iyileşen çok dosyalı mühendis
│  ├─ backend/app/vision_ui_studio.py        Çevrimdışı görselden-arayüze stüdyosu
│  ├─ backend/app/phd_engineering_curriculum.py  9 doktora dalı (PHD 26/26): Matematik; Kimya; Elektronik/RF;
│  │     Makine/Termo-Akışkan; Kontrol/Robotik (DARE LQR + Lyapunov); İnşaat/Sismik (Newmark-Beta);
│  │     Malzeme (Arrhenius-Fick karbürizasyon + Griffith-Irwin K_IC); Güç Şebekesi (Newton-Raphson AC güç akışı);
│  │     Bilgisayar/Sistem (Erlang-C kuyruk + EDF/RMS zamanlama + Kripke model denetimi)
│  ├─ backend/app/enterprise_polymath_curriculum.py  11 kurumsal/saha alanı (ENT 22/22)
│  ├─ backend/app/autonomous_erp_and_doc_harvester.py  Otonom çift-kayıt ERP + Doc → Markdown → gömülü Qdrant
│  │                                     (768-D, 22 doküman / 161 vektör) → eğitim verisi (ERP 6/6)
│  ├─ backend/app/cross_domain_synthesizer.py  Çapraz disiplin sistem sentezleyici (SYN 6/6)
│  ├─ backend/app/systemcore_hardware_agent_curriculum.py  SystemCore v2 donanım telemetrisi, USB/COM seri port,
│  │                                     EventLog, QLoRA → GGUF, çevrimdışı .exe paketi (SC2 8/8)
│  ├─ backend/app/sovereign_cortex.py   DP-PureCode v1, _dp_selftest(), <TOOL_CALL_DIRECT>, Gölge Hasatçı,
│  │                                     güvenli salt-okunur otomatik araç listesi ve onay kapılı doğal dil sentez önerileri
│  ├─ Mezuniyet: 80/80 = PHD 26/26 + ENT 22/22 + ERP 6/6 + SYN 6/6 + SC2 8/8 + HUMAN 12/12
│  │     (DeepPandaBrainCore 506.01M, val_loss 0.022945, CUDA)
│  └─ setup-native-brain.ps1            Ana .venv'i şişirmeden izole CUDA PyTorch (.venv-native-brain) kurulumu
├─ API ve yetenekler (70 kilitli çekirdek eklenti / 559 eylem)
│  ├─ backend/app/   FastAPI uygulaması (/api/*, /api/agent/stream SSE + search_docs, /v1/chat/completions, /v1/models, /v1/systemone)
│  ├─ backend/app/plugins/intent_router.py + sıfır-LLM deterministik sezgisel niyet yönlendirme yedeği
│  ├─ backend/app/chat_tools.py         Salt-okunur sohbet araçları (gömülü Qdrant KB araması dahil)
│  └─ backend/app/plugins/
│     ├─ contracts.py + gateway.py  Sabit eklenti manifesti, RBAC (ADMIN_ONLY_ACTIONS) ve tek dispatch kapısı
│     ├─ self_evolution.py          SelfEvolutionPlugin._protected_ids (70 kilitli çekirdek kimlik)
│     ├─ deeppanda_native_brain.py  59 eylem: Sovereign 506M çıkarım, 8 mikro ajan (run_pipeline), rüya evrimi,
│     │                             Dual-GPU/System-One, 9-Dal Doktora, 11-Alan, Otonom ERP/Qdrant, Sentez, SystemCore v2
│     ├─ scada_studio.py            14 eylem: IEC 61131-3 PLC kodu, Modbus RTU/TCP, NAMUR NE43 telemetri ve rapor
│     ├─ sbom_compliance, api_forge, digital_twin_sim, finops_observatory (v1.9.0)
│     ├─ chaos_resilience, formal_verifier, iac_shield, edge_export, privacy_dlp (v2.0.0)
│     ├─ licensing.py               VANA1 Ed25519: monthly, quarterly, annual, biennial/2year, triennial/3year, lifetime
│     ├─ *.py                       Yerel model, veri, iş, analiz, güvenlik, SaaS, VANA1 lisans ve e-ticaret eklentileri
│     ├─ workspace.py               Sınırlı workspace dosya/komut aracı
│     └─ mcp_bridge.py              Yapılandırılmış harici MCP istemci köprüsü
├─ Yerel araç yürütme
│  ├─ Desktop tarafında onaylı Windows host araçları (deliver_path .exe paketleme dahil) ve MCP oturumları
│  ├─ Python runner: Windows Job Object ile alt süreç ağacı ömrü sınırı
│  └─ Docker Compose: API, web (isteğe bağlı), Ollama, FreeLLMAPI,
│                     Redis, Qdrant ve SQLite yöneticisi (isteğe bağlı)
├─ Makineye / kullanıcıya ait durum
│  ├─ .env, .ai-next-cloud.env, .freellmapi.env ve MCP kimlik bilgileri
│  ├─ desktop/settings.ini ve proje araç ayarları
│  ├─ data/ içindeki SQLite, görevler, işler, yedekler ve data/native_brain/ ağırlıkları
│  ├─ .tools/, .venv/ ve .venv-native-brain/ içindeki indirilen araçlar ve Python/CUDA paketleri
│  ├─ Docker named volume'larındaki veritabanları ve Ollama modelleri
│  └─ models/, runtimes/ ve kullanıcı projects/ içerikleri
└─ Test ve doğrulama
   ├─ backend/tests/ + desktop/tests/  (pytest: 942 geçti, 2 atlandı, 1.631 alt test)
   ├─ projects/<örnek>/test_*.py  Her örnek kendi çalışma dizininde çalıştırılır
   ├─ Docker Compose profil/sağlık kontrolleri (7/7 startup health)
   └─ packaging/windows/ + packaging/microsoft-store/ kurulum, MSIX, hash ve payload kontrolleri
```

### Şu an kanıtlanmış paket sınırı

- Setup EXE, kaynak kodu (Trial kurucuda yalnız `.pyc`), sabitlenmiş Python runtime'ını, `cli/` ve launcher'ı taşır;
  payload'a gizli `.env`, MCP ayarı, kullanıcı projeleri veya `data/` dosyaları
  konulmaz.
- Qt/Python bağımlılıkları kurulumda PyPI'den alınır. Docker Desktop/Engine,
  Docker image'ları, model ağırlıkları, hesaplar ve sağlayıcı anahtarları Setup
  EXE içinde değildir. Dolayısıyla mevcut EXE tek kurulum dosyasıdır, fakat tek
  başına çevrimdışı çalışan eksiksiz AI yığını değildir. İlk açılışta model sihirbazı
  (`desktop/model_installer_dialog.py`) kullanıcı onayıyla SHA-256 doğrulamalı
  `DeepPanda-Sovereign-500M-BrainPack.zip` dosyasını, `Ensure-LocalModels.ps1` ile
  sıfır-UAC kullanıcı modu Ollama'yı ve seçilen modelleri indirir; `480B` / `671B`
  modeller Ollama Cloud Bridge üzerinden çalışır (~`0 MB` yerel disk).
- Gömülü Qdrant mühendislik bilgi tabanı (`22` doküman / `161` vektör, `768-D`) yerel
  `data/` altında tutulur; dış Qdrant sunucusu gerektirmez.
- `docker compose up` sabit `deeppanda-ai-next` projesini ve ona ait named
  volume'ları kullanır. Bu davranış mevcut verileri korumak içindir; temiz
  başlangıç bu volume'ları silerek yapılmamalıdır.
- Sistem sayfasındaki temiz profil geçişi `deeppanda-ai-clean` adlı ayrı Compose
  projesi/volume namespace'i kullanır. Aynı loopback portlarını paylaştığından
  geçişte diğer profil durdurulur; Compose `down` volume silme bayrağı olmadan
  çalışır. İlk kullanımda boş veri alanı açılır, sonraki geçişlerde bu alan
  korunur. Kaynak klasörü ve sağlayıcı ayarları profiller arasında ortaktır.
- Python runner'daki Job Object süreç ağacının yaşam döngüsünü sınırlar; tek
  başına dosya sistemi, ağ veya işletim sistemi izolasyonu sağlamaz. Bu nedenle
  onaysız veya güvenilmeyen kod için genel amaçlı sandbox olarak tanıtılmamalıdır.
- `tools/run-isolated-python.ps1`, hazır API imajında CLI projelerini ağsız,
  salt-okunur kaynak ağacı, salt-okunur root, düşürülmüş Linux yetkileri ve
  kaynak limitleriyle çalıştırır. Docker daemon/VM güven sınırıdır; bu da
  Windows Sandbox veya güçlü hypervisor ayrımının eşdeğeri değildir. Windows
  Sandbox bu makinede BIOS sanallaştırması kapalı olduğu için kullanılamıyor.
- `tools/build_local_graph.py`, kaynak metnini grafiğe kopyalamadan Python AST
  tanım ve import kenarlarını üretir. Bu yerel sorgu indeksi Graphify semantik
  topluluk analizi değildir ve Claude Code'a kaynak göndermez.
- "Güvenli/açığı yok" mutlak bir doğrulama sonucu değildir. Hedef; en az yetki,
  gizli bilgi sınırları, açık onay, doğrulanabilir paket ve test edilmiş geri
  dönüş davranışıdır.

## Hedef kurulum ve temiz başlangıç ağacı

```text
DeepPanda-Setup.exe
├─ Paket manifesti + SHA-256 doğrulama
├─ Kullanıcı kapsamlı uygulama dosyaları
│  ├─ Qt kontrol merkezi + backend/frontend kaynakları
│  ├─ Sabit Python runtime + lisans bildirimleri + doğrulanmış bağımlılıklar
│  └─ Doctor / tanılama / servis yönetimi aracı
├─ Ayrı kullanıcı profili
│  ├─ config/    sırlar ve yerel ayarlar; kurulum dosyalarından ayrı
│  ├─ data/      oturum, veritabanı ve kullanıcı projeleri
│  ├─ cache/     Python, MCP ve geçici indirmeler
│  └─ logs/      sır içermeyen, boyutu sınırlı tanılama
├─ İlk çalıştırma denetimi
│  ├─ Windows/Python/Qt/Docker/Compose/port/disk ön koşulları
│  ├─ Compose dosyası doğrulama ve ayarların gizli değerleri göstermeden kontrolü
│  ├─ Kullanıcı tarafından seçilen GPU veya açık CPU modu
│  └─ Model ve büyük container indirmeleri için ayrı onay
├─ Servis katmanı
│  ├─ Ayrı ve görünür Compose proje/veri namespace'i
│  ├─ Image'lar sabit sürüm/digest ile ve indirildikten sonra doğrulanır
│  └─ API, web ve isteğe bağlı yönetici için readiness/health kontrolleri
└─ Kaldırma / yeni profil
   ├─ Uygulama kaldırma, kullanıcı verisi ve Docker volume'larından ayrıdır
   ├─ "Temiz başlangıç" yeni boş profil/volume oluşturur; eskisini silmez
   └─ Yedekleme, reset ve eski veriyi silme ayrı, açıkça adlandırılmış işlemlerdir
```

### Güven sınırları

1. **Kurulum dosyaları:** imzalı veya hash'i doğrulanmış, değişmez uygulama
   içeriği; çalıştırma sırasında ayar/veri yazılmaz.
2. **Kullanıcı verisi:** uygulama ikilisinden ayrı; kaldırma ve yükseltme sırasında
   korunur. Hiçbir `clean` işlemi Docker volume'larını örtük olarak silmez.
3. **Sırlar:** pakete, log'a, tanılama raporuna veya model istemine alınmaz;
   yalnız gerekli alt sürece aktarılır ve görüntülemede maskelenir.
4. **Araçlar:** manifest/şema ile listelenir; eylem başına izin ve etki görünür.
   Dosya yazma, komut yürütme, ağ iletimi ve kalıcı sistem değişikliği onaylıdır.
5. **Servisler:** varsayılan olarak loopback adreslerine bağlanır. Docker daemon
   erişimi yüksek yetkili kabul edilir; basit bir uygulama sandbox'ı değildir.
6. **Harici MCP/bulut:** açıkça yapılandırılır; sağlayıcı hesabı ve kullanıcı
   anahtarı kurulumdan bağımsızdır. İsteğe bağlı entegrasyonlar kapalı/eksikse
   durum açıkça raporlanır.

## Geliştirme ve kabul ağacı

| Aşama | Çıktı | Kabul ölçütü |
|---|---|---|
| 0. Mimari envanter | Bu ağaç ve açık sınırlar | Kaynak, Compose, paket ve veri sınırları birbiriyle tutarlı; yayın yapılmaz |
| 1. Durum ayrımı | Kurulum, kullanıcı ayarı, veri ve önbellek için belirlenmiş yollar | Eski ayarlar kaybolmadan taşınabilir; sır içermeyen migration testi |
| 2. Doctor / ilk çalıştırma | Qt ve komut satırında ortak, salt-okunur ön kontrol | Eksik bağımlılığı doğru teşhis eder; sırları yazdırmaz; testlerde sahte Docker/HTTP |
| 3. Araç kataloğu ve izinler | Makinece okunabilir yetenek/izin kataloğu | UI/API aynı kaynaktan; her yazma/komut/ağ eylemi açık etki ve onay taşır |
| 4. Tek kuruculu paket | Tek Setup EXE ve sürümlü paket manifesti | Payload gizli veri içermez; doğrulanabilir; bağımlılık ve lisans bildirimi tam |
| 5. Temiz başlangıç | Mevcut kurulumdan ayrı, boş ve tekrar kurulabilir profil | Eski volume/veri korunur; servisler hazır; API/UI smoke testleri geçer |
| 6. Yayın hazırlığı | İmzalı/hash'li yerel artefakt ve kurulum belgeleri | Kullanıcı ayrıca isterse yayınlanır; bu çalışma sırasında otomatik push yok |

### Sıradaki iş sırası

1. Aşamaları bu belgeye göre uygularken mevcut test/örnek ve Docker çalışma
   durumunu koru; hiçbir gizli ayarı veya modeli inceleme çıktısına kopyalama.
2. Önce kurulumun yüklediği dosya yolu ile `desktop/settings.ini`, proje `.venv`,
   `data/` ve MCP önbelleği arasındaki sahiplik/taşıma kurallarını test et.
3. Doctor aracını mevcut Qt Sistem/diagnostics akışıyla birleştir; aynı iş için
   ikinci bir komut yüzeyi üretme.
4. Paketleme, servis imajlarını veya modelleri zorla gömmek yerine, kurulum
   manifestinde neyin dahil/harici olduğunu ve ilk çalıştırma indirmelerini
   açıkça belirtir. Tam çevrimdışı paket ayrı boyut/lisans kabulü gerektirir.
5. İzole kabul profilinde yükle → denetle → başlat → API/Qt doğrula → kaldır
   akışını çalıştır. Mevcut canlı profili reset testinde hedef olarak kullanma.
