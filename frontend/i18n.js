(() => {
  const STORAGE_KEY = 'dp_ui_lang';

  const TR_TO_EN = {
    // Shared Navigation & Headers
    'Mühendislik Hub': 'Engineering Hub',
    'Portal & Lisans': 'Portal & License',
    '← Ana Stüdyo': '← Main Studio',
    'Studio Sohbet': 'Studio Chat',
    'PE & Clean-Room Lab': 'PE & Clean-Room Lab',
    'Müşteri & Lisans Portalı': 'Customer & License Portal',
    'YEREL · ÇEVRİM DIŞI ANALİZ & KLONLAMA': 'LOCAL · OFFLINE ANALYSIS & CLONING',

    // Main Web Studio (index.html)
    'Uyarılar': 'Alerts',
    'Araçlar': 'Tools',
    'Araştırma': 'Research',
    'İşler': 'Jobs',
    'Görevler': 'Tasks',
    'Belgeler': 'Documents',
    'Kod grafı': 'Code Graph',
    'Hafıza': 'Memory',
    'Hata tara': 'Diagnostics',
    'Bağlantı denetleniyor': 'Checking connection',
    'Bağlı': 'Connected',
    'Çevrimdışı': 'Offline',
    'Sohbet geçmişi': 'Chat History',
    'HİBRİT AKIL · OTONOM GELİŞTİRME STÜDYOSU': 'HYBRID INTELLIGENCE · AUTONOMOUS DEV STUDIO',
    'Bugün ne': 'What are we',
    'geliştiriyoruz?': 'building today?',
    'Kod yazma, otonom araç sentezi veya sistem analizi için isteğinizi aşağıya yazın.':
      'Type your request below for coding, autonomous tool synthesis, or system engineering.',
    'SOHBET': 'CHAT',
    'Yeni sohbet': 'New chat',
    'Yeni': 'New',
    'Sil': 'Delete',
    'Seçili sohbeti sil': 'Delete selected chat',
    'Mesajını yaz...': 'Type your message...',
    'Mesajı gönder': 'Send message',
    'Yerel model · Veri cihazında kalır': 'Local-first model · Data stays on your device',
    'Model durumu yükleniyor': 'Loading model status',
    'Model · Varsayılan model': 'Model · Default model',
    'Varsayılan model': 'Default model',
    'ARA': 'SEARCH',
    'Model filtrele': 'Filter models',
    'Model listesini yenile': 'Refresh model list',
    'AKTİF MODEL': 'ACTIVE MODEL',
    'VARSAYILAN': 'DEFAULT',
    'AİLE': 'FAMILY',
    'PARAMETRE': 'PARAMETERS',
    'BOYUT': 'SIZE',
    'ÇALIŞMA MODU': 'WORKFLOW MODE',
    'Standart': 'Standard',
    'Judge raporu · yükleniyor': 'Judge report · loading',
    'Son Judge kararları hesaplanıyor.': 'Calculating latest Judge decisions.',
    'Shopify canlı durumu · yükleniyor': 'Shopify live status · loading',
    'Mağaza bağlantısı ve son webhook olayları kontrol ediliyor.':
      'Checking store connection and recent webhook events.',
    'Ortak Hibrit Bulut Sağlayıcıları (Claude, GPT, Gemini...)':
      'Shared Hybrid Cloud Providers (Claude, GPT, Gemini...)',
    'Anahtarlar yalnızca bu cihazdaki API veri klasöründe saklanır ve arayüze geri gönderilmez.':
      'Keys are stored strictly inside your local API data directory and are never sent back to the browser.',
    'YEREL METİN ÖNİZLEMESİ': 'LOCAL TEXT PREVIEW',
    'Belge': 'Document',
    'Önizlemeyi kapat': 'Close preview',
    'Canlı Uyarılar & Onay Kuyruğu': 'Live Alerts & Approval Queue',
    'Kapat': 'Close',
    'YEREL WORKSPACE · SALT OKUNUR': 'LOCAL WORKSPACE · READ-ONLY',
    'Hata analizi': 'Diagnostics Analysis',
    'Tarama başlatılmadı.': 'Scan not started.',
    'Workspace salt okunur olarak taranıyor...': 'Scanning workspace in read-only mode...',
    'YEREL MODEL · ÖNERİ': 'LOCAL MODEL · SUGGESTION',
    'İstek yönlendirme': 'Intent Routing',
    'Öğrenme önerisi': 'Learning Proposal',
    'Başka yapay zekâya sor': 'Ask another AI',
    'Başlangıç sağlığı uyarılı': 'Startup health warning',

    // Engineering Hub (10 Studios — engineering-hub.html)
    '🐼 DeepPanda Mühendislik Hub': '🐼 DeepPanda Engineering Hub',
    '· v2.1.5 (70 Kilitli Eklenti · 10 Mühendislik Stüdyosu · System-One + Çift-GPU · 80/80 Sentez)':
      '· v2.1.5 (70 Locked Plugins · 10 Engineering Studios · System-One + Dual-GPU · 80/80 Synthesis)',
    '· v2.1.3 (70 Kilitli Eklenti · 10 Mühendislik Stüdyosu · System-One + Çift-GPU)':
      '· v2.1.3 (70 Locked Plugins · 10 Engineering Studios · System-One + Dual-GPU)',
    '· v2.1.1 (70 Kilitli Eklenti · 10 Mühendislik Stüdyosu · System-One + Çift-GPU)':
      '· v2.1.1 (70 Locked Plugins · 10 Engineering Studios · System-One + Dual-GPU)',
    '· v2.1.0 (70 Kilitli Eklenti · 10 Mühendislik Stüdyosu · System-One + Çift-GPU)':
      '· v2.1.0 (70 Locked Plugins · 10 Engineering Studios · System-One + Dual-GPU)',
    '⚡ Canlı SCADA NAMUR NE43': '⚡ Live SCADA NAMUR NE43',
    '4–20 mA akım döngüsü, Modbus RTU CRC-16 ve arıza modlarını SVG trendle simüle eder.':
      'Simulates 4–20 mA current loops, Modbus RTU CRC-16 frames, and fault modes with SVG trends.',
    'Normal PID Kararlı Döngü': 'Normal PID Steady Loop',
    'Kablo Kopması (< 3.6 mA)': 'Wire Break Fault (< 3.6 mA)',
    'Aşırı Akım (> 20.5 mA)': 'Overrange Spike (> 20.5 mA)',
    'HiHi Termal Trip': 'HiHi Thermal Trip',
    'Acil Durdurma (E-Stop)': 'Emergency Stop (E-Stop)',
    'SCADA Telemetri Çalıştır': 'Run SCADA Telemetry',

    '🎛️ PID Dijital İkiz & RUL': '🎛️ PID Digital Twin & RUL',
    'FOPDT prosesi için otomatik PID (SIMC) adım yanıtı, ISO 10816-3 ve RUL ömrü hesaplar.':
      'Computes automatic SIMC PID step response, ISO 10816-3 vibration FFT, and Remaining Useful Life.',
    'Endüstriyel Termal Fırın (°C)': 'Industrial Thermal Furnace (°C)',
    'Santrifüj Pompa Basınç (bar)': 'Centrifugal Pump Pressure (bar)',
    'Hidrolik Servo Pres (kN)': 'Hydraulic Servo Press (kN)',
    'PID & Kestirimci Bakım': 'Run PID & Predictive RUL',

    '🛡️ CycloneDX SBOM & CRA': '🛡️ CycloneDX SBOM & EU CRA',
    'Bağımlılıklardan CycloneDX 1.5 SBOM üretir, AB CRA ve KVKK uyumluluk puanını ölçer.':
      'Generates CycloneDX 1.5 SBOM from dependencies and scores EU Cyber Resilience Act & GDPR/KVKK compliance.',
    'SBOM & CRA/KVKK Denetle': 'Audit SBOM & EU CRA/GDPR',

    '🔌 OpenAPI 3.1 & SDK Forge': '🔌 OpenAPI 3.1 & SDK Forge',
    'OWASP API Top 10 sertleştirilmiş OpenAPI 3.1 şeması ve tip-güvenli istemci SDK üretir.':
      'Synthesizes OWASP API Top 10 hardened OpenAPI 3.1 specs and type-safe client SDKs.',
    'Python (httpx Tip-Güvenli SDK)': 'Python (httpx Type-Safe SDK)',
    'TypeScript (fetch SDK)': 'TypeScript (fetch SDK)',
    'C# (.NET HttpClient SDK)': 'C# (.NET HttpClient SDK)',
    'OpenAPI + SDK Sentezle': 'Synthesize OpenAPI + SDK',

    '📊 AI FinOps & Enerji ROI': '📊 AI FinOps & Energy ROI',
    'Yerel GPU elektriği (kWh) ile Bulut API aylık USD tasarrufunu SVG grafikle kıyaslar.':
      'Compares local GPU electricity (kWh) against Cloud API monthly USD savings via SVG charts.',
    'FinOps ROI Hesapla': 'Calculate FinOps ROI',

    '🌩️ SRE Kaos & Devre Kesici': '🌩️ SRE Chaos & Circuit Breaker',
    '3 durumlu Devre Kesici (CLOSED/OPEN/HALF_OPEN) SVG çizelgesi ve SLO bütçesini simüle eder.':
      'Simulates 3-state Circuit Breaker (CLOSED/OPEN/HALF_OPEN) SVG timelines and multi-window SLO burn.',
    '503 Servis Çökmesi': '503 Downstream Outage',
    'Yüksek Gecikme (Brownout)': 'High Latency (Brownout)',
    '429 Hız Sınırı Fırtınası': '429 Rate-Limit Storm',
    'Kaos & SLO Simüle Et': 'Simulate Chaos & SLO',

    '📐 Biçimsel Model Denetçisi': '📐 Formal Model Verifier',
    'PLC ve ödeme durum makinelerinde Kripke BFS güvenlik ve Tarjan SCC deadlock ispatı yapar.':
      'Proves Kripke BFS safety invariants and Tarjan SCC deadlock freedom on PLC & payment state machines.',
    'PLC Valf & E-Stop Kilidi': 'PLC Valve & E-Stop Interlock',
    'Emanet Ödeme Mutabakatı': 'Escrow Payment Settlement',
    'Zero-Trust MFA Oturumu': 'Zero-Trust MFA Session',
    'Biçimsel İspat Çalıştır': 'Run Formal Proof',

    '🧱 IaC Kalkanı & Edge GGUF': '🧱 IaC Shield & Edge GGUF',
    'CIS sıkılaştırılmış Dockerfile/Compose ile 5 donanımlı GGUF VRAM matrisini birlikte üretir.':
      'Generates CIS-hardened Dockerfile/Compose manifests alongside a 5-device GGUF VRAM fit matrix.',
    'GGUF Q4_K_M (7B Model)': 'GGUF Q4_K_M (7B Model)',
    'GGUF Q8_0 (7B Model)': 'GGUF Q8_0 (7B Model)',
    'BF16 Tam Hassasiyet': 'BF16 Full Precision',
    'Edge VRAM & CIS IaC Üret': 'Generate Edge VRAM & CIS IaC',

    '🧠 Çift-GPU, 47.7 GB & Intel XTU': '🧠 Dual-GPU, 47.7 GB & Intel XTU',
    'RTX 4060 + Intel iGPU (47.7 GB) KV-Cache, 768-D vektör arama ve Intel XTU -HX silikon danışmanı.':
      'RTX + Intel iGPU (47.7 GB) KV-Cache co-processor, 768-D vector search, and Intel XTU -HX silicon advisor.',
    '32B Q4_K_M Hibrit Bölme (16K)': '32B Q4_K_M Hybrid Split (16K)',
    '46B GLM-Air MoE Bölme (32K)': '46B GLM-Air MoE Split (32K)',
    '70B Llama-3.3 Bölme (8K)': '70B Llama-3.3 Split (8K)',
    'Çift-GPU & XTU Analiz Et': 'Analyze Dual-GPU & XTU',

    '⚡ System-One Karar & 64-Uzman Haritası': '⚡ System-One Gate & 64-Expert Map',
    '0-token tek ileri geçişle kesin olasılık dağılımı (entropi/güven) ve öğrenen 64-uzman ateşleme matrisi.':
      '0-token single-forward-pass posterior probabilities (entropy/confidence) & learned 64-expert firing matrix.',
    'Testsiz SQLi PR İncelemesi': 'Untested SQLi PR Review',
    'SCADA 2.1 mA Kablo Kopması': 'SCADA 2.1 mA Wire Break',
    'Temiz İmzalı Sürüm Kapısı': 'Clean Signed Release Gate',
    'System-One Kararı Çalıştır': 'Run System-One Decision',
    'Hazır — yukarıdaki 14 mühendislik stüdyosundan birini çalıştırın.':
      'Ready — run any of the 14 engineering studios above.',
    'DeepPanda Mühendislik Hub v2.1.5': 'DeepPanda Engineering Hub v2.1.5',
    'DeepPanda Mühendislik Hub v2.1.9': 'DeepPanda Engineering Hub v2.1.9',
    '· v2.1.5 (70 Kilitli Eklenti · 14 Mühendislik Stüdyosu · System-One + Çift-GPU · 80/80 Sentez)':
      '· v2.1.5 (70 Locked Plugins · 14 Engineering Studios · System-One + Dual-GPU · 80/80 Synthesis)',
    '· v2.1.9 (70 Kilitli Eklenti · 14 Mühendislik Stüdyosu · System-One + Çift-GPU · 80/80 Sentez)':
      '· v2.1.9 (70 Locked Plugins · 14 Engineering Studios · System-One + Dual-GPU · 80/80 Synthesis)',
    '🎓 9-Dal Doktora & 11-Alan Kurumsal Sınav': '🎓 9-Discipline PhD & 11-Domain Enterprise Exams',
    'DARE LQR, Newmark-Beta, Newton-Raphson AC akış, Erlang-C çözücüleri ve 80/80 mezuniyet sınav raporları.':
      'DARE LQR, Newmark-Beta, Newton-Raphson AC power flow, Erlang-C solvers & 80/80 graduation exam reports.',
    '9-Dal Doktora Müfredatı (26/26)': '9-Discipline PhD Curriculum (26/26)',
    '11-Alan Kurumsal Polymath (22/22)': '11-Domain Enterprise Polymath (22/22)',
    'Müfredat Durumunu Göster': 'Show Curriculum Status',
    '🏢 Otonom ERP & Qdrant 768-D Hafıza': '🏢 Autonomous ERP & Qdrant 768-D Memory',
    'Çift-kayıt muhasebe, stok/cari ve gömülü Qdrant mühendislik bilgi tabanında anlamsal arama.':
      'Double-entry accounting, inventory/accounts & semantic search over the embedded Qdrant engineering KB.',
    "Qdrant'ta Ara & ERP Durumu": 'Search Qdrant & ERP Status',
    'Qdrant arama sorgusu': 'Qdrant search query',
    '🧬 Çapraz Disiplin Sistem Sentezleyici': '🧬 Cross-Domain System Synthesizer',
    'Kimya + SCADA + ERP, Elektronik + ATM + TIG veya AI Lakehouse + VANA1 sistemlerini sentezleyip doğrular.':
      'Synthesizes & verifies Chemistry + SCADA + ERP, Electronics + ATM + TIG, or AI Lakehouse + VANA1 systems.',
    'Kimya Reaktörü + SCADA + ERP': 'Chemical Reactor + SCADA + ERP',
    'Elektronik + ATM + TIG Saha': 'Electronics + ATM + TIG Field Ops',
    'AI Lakehouse + MLOps + VANA1': 'AI Lakehouse + MLOps + VANA1',
    'Sentez Durumu / Sentezle': 'Synthesis Status / Synthesize',
    '⚙️ SystemCore v2 Seri Port & Çevrimdışı EXE': '⚙️ SystemCore v2 Serial Port & Offline EXE',
    'USB/COM seri port, Windows EventLog, Unsloth QLoRA→GGUF ve Inno Setup çevrimdışı ajan paketi.':
      'USB/COM serial port, Windows EventLog, Unsloth QLoRA→GGUF & Inno Setup offline agent bundle.',
    'Yalnızca durum ve 22 maddelik kontrol listesi': 'Status & 22-item checklist only',
    'Paketi sentezle (onay gerekir)': 'Synthesize bundle (approval required)',
    'SystemCore v2 Çalıştır': 'Run SystemCore v2',
    'Portal & Lisans': 'Portal & License',
    'Hızlı bağlantılar': 'Quick links',
    'Gönder': 'Send',
    'Sıraya Al': 'Queue',
    'Durdur': 'Stop',
    'Onayla ve çalıştır': 'Approve & Run',
    'Çalıştır': 'Run',
    'Aktif modeller klasörü ve seçili model dosyası konumu':
      'Active models folder & selected model file location',
    'Modeller klasörü ve model dosyası konumunu değiştir (Kullanıcıya özel)':
      'Change models folder & model file location (Per-user)',
    'Modeller klasörünü varsayılan alana döndür':
      'Reset models folder to default',

    // Portal & License (portal.html)
    'Canlı API & Altyapı Sağlığı': 'Live API & Infrastructure Health',
    'Hassas ortam değişkenleri veya API anahtarları tarayıcıya aktarılmaz.':
      'Sensitive environment variables and API keys are never exposed to the browser.',
    'Kontrol ediliyor…': 'Checking…',
    'Yükleniyor…': 'Loading…',
    'Aktif Lisans, Cihaz & Kota Özeti': 'Active License, Device & Quota Summary',
    'VANA1 Ed25519 çevrimdışı/hibrit imza ve aylık istek kotası.':
      'VANA1 Ed25519 offline cryptographic signature and monthly request quota.',
    'Okunuyor…': 'Reading…',
    'Lisans Anahtarı (LICENSE_KEY) Doğrula veya Etkinleştir':
      'Verify or Activate License Key (VANA1)',
    'Anahtarınızı mevcut kurulumu değiştirmeden salt okunur test edebilir veya onaylayarak etkinleştirebilirsiniz.':
      'Test your VANA1 key read-only without modifying your installation, or confirm to activate.',
    'Salt Okunur Doğrula': 'Verify Read-Only',
    'Onayla ve Etkinleştir': 'Confirm & Activate',
    'Durumu Yenile': 'Refresh Status',
    'Bulut SaaS Hesabı (JWT Giriş / Kayıt & Abonelik Kotası)':
      'Cloud SaaS Account (JWT Sign-In / Register & Subscription Quota)',
    'ornek@alanadi.com': 'you@example.com',
    'En az 10 karakterli parola': 'Password (at least 10 characters)',
    'Giriş Yap': 'Sign In',
    'Yeni Hesap Oluştur': 'Create Account',
    'Oturum & Kotamı Göster': 'Show Session & Quota',

    // PE Lab (pe-lab.html)
    'Statik PE / ELF / Mach-O incelemesi ve temiz oda yazılım klonlama':
      'Static PE / ELF / Mach-O binary inspection and clean-room software re-engineering',
    'Dosya seçilmedi': 'No file selected',
    'PE / ELF / Mach-O · en fazla 10 MB': 'PE / ELF / Mach-O · max 10 MB',
    'Binary dosyası seç': 'Choose binary file',
    'Seçtiğim dosyanın yerel statik incelemesini onaylıyorum. Dosya çalıştırılmaz ve harici servislere gönderilmez.':
      'I approve local static inspection of the selected file. The binary is never executed or uploaded externally.',
    'Statik incele': 'Inspect Statically',
    'Başlamak için PE dosyası seç.': 'Select a binary file to begin.',
    'İNCELENEN ÖRNEK': 'INSPECTED SAMPLE',
    'YARA Tehdit Tara': 'Scan YARA Threats',
    'Benzer Uygulamalar & Sağlamlaştırma': 'Similar Apps & Hardening',
    'Clean-Room Spesifikasyon': 'Clean-Room Specification',
    'Mimari: Önerilen (Otomatik)': 'Architecture: Recommended (Auto)',
    'Seçenek A: Sağlamlaştırılmış CLI': 'Option A: Hardened CLI',
    'Seçenek B: PySide6 Masaüstü Stüdyosu': 'Option B: PySide6 Desktop Studio',
    'Seçenek C: HTTP Mikroservis API': 'Option C: HTTP Microservice API',
    'Clean-Room Klon Üret': 'Generate Clean-Room Clone',
    'JSON dışa aktar': 'Export JSON',
    'Genel': 'Overview',
    'Stringler': 'Strings',
    'Fonksiyonlar / Exports': 'Functions / Exports',
    'DOSYA YAPISI': 'FILE STRUCTURE',
    'Bölümler': 'Sections',
    'Ad': 'Name',
    'Sanal boyut': 'Virtual Size',
    'Dosya boyutu': 'File Size',
    'Çalıştırılabilir': 'Executable',
    'Alt sistem': 'Subsystem',
    'DLL özellikleri': 'DLL Characteristics',
    'ENTRYPOINT ÖNCELİKLİ': 'ENTRYPOINT FIRST',
    'Talimatlar': 'Instructions',
    'Adres': 'Address',
    'Baytlar': 'Bytes',
    'Komut': 'Mnemonic',
    'Operandlar': 'Operands',
    'Önceki': 'Previous',
    'Sonraki': 'Next',
    'Metin dizileri': 'String Literals',
    'Değer veya offset': 'Value or offset',
    'Kodlama': 'Encoding',
    'Değer': 'Value',
    'BAĞLI KÜTÜPHANELER': 'LINKED LIBRARIES',
    'LIEF SEMBOLLERİ': 'LIEF SYMBOLS',
    'Fonksiyonlar': 'Functions',
    'Boyut': 'Size',
  };

  const SKIP_TAGS = new Set(['SCRIPT', 'STYLE', 'PRE', 'CODE', 'NOSCRIPT', 'SVG']);
  const PACKS = { en: TR_TO_EN, ar: {} };
  let arLoadingPromise = null;

  async function ensureLocalePack(lang) {
    if (lang !== 'ar') return PACKS[lang] || {};
    if (Object.keys(PACKS.ar).length > 0) return PACKS.ar;
    if (!arLoadingPromise && typeof fetch === 'function') {
      arLoadingPromise = fetch('/locales/ar.json', { cache: 'no-store' })
        .then((res) => (res.ok ? res.json() : {}))
        .then((data) => {
          if (data && typeof data === 'object') {
            PACKS.ar = data;
          }
          return PACKS.ar;
        })
        .catch(() => PACKS.ar);
    }
    return arLoadingPromise || PACKS.ar;
  }

  function getLang() {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (saved === 'en' || saved === 'tr' || saved === 'ar') return saved;
    const nav = (navigator.language || 'tr').toLowerCase();
    if (nav.startsWith('ar')) return 'ar';
    return nav.startsWith('tr') ? 'tr' : 'en';
  }

  function lookupTranslation(origTr, lang) {
    if (lang === 'tr') return origTr;
    const pack = PACKS[lang] || {};
    return pack[origTr] || origTr;
  }

  function isKnownSourceOrTranslation(txt) {
    return Boolean(TR_TO_EN[txt] || (PACKS.ar && PACKS.ar[txt]));
  }

  function translateNode(node, lang) {
    if (node.nodeType === Node.TEXT_NODE) {
      const parent = node.parentElement;
      if (!parent || SKIP_TAGS.has(parent.tagName)) return;
      const raw = node.nodeValue || '';
      const trimmed = raw.trim();
      if (!trimmed) return;
      if (node.__dpTr === undefined) {
        if (isKnownSourceOrTranslation(trimmed)) {
          node.__dpTr = trimmed;
        } else {
          return;
        }
      }
      const origTr = node.__dpTr;
      const target = lookupTranslation(origTr, lang);
      const lead = raw.match(/^\s*/)?.[0] || '';
      const trail = raw.match(/\s*$/)?.[0] || '';
      const nextVal = `${lead}${target}${trail}`;
      if (node.nodeValue !== nextVal) {
        node.nodeValue = nextVal;
      }
      return;
    }

    if (node.nodeType === Node.ELEMENT_NODE) {
      const el = node;
      if (SKIP_TAGS.has(el.tagName)) return;
      for (const attr of ['placeholder', 'title', 'aria-label']) {
        const val = el.getAttribute(attr);
        if (!val) continue;
        const dataKey = `dpTr_${attr.replace(/-/g, '_')}`;
        if (el.dataset[dataKey] === undefined) {
          if (isKnownSourceOrTranslation(val.trim())) {
            el.dataset[dataKey] = val.trim();
          } else {
            continue;
          }
        }
        const origAttr = el.dataset[dataKey];
        const nextAttr = lookupTranslation(origAttr, lang);
        if (el.getAttribute(attr) !== nextAttr) {
          el.setAttribute(attr, nextAttr);
        }
      }
      for (const child of el.childNodes) {
        translateNode(child, lang);
      }
    }
  }

  function updateToggleButton(lang) {
    const btn = document.querySelector('#dp-lang-toggle');
    if (!btn) return;
    const labels = { tr: '🌐 TR', en: '🌐 EN', ar: '🌐 AR' };
    const titles = {
      tr: 'Switch language (TR → EN → AR)',
      en: 'Switch language (EN → AR → TR)',
      ar: 'تبديل اللغة (AR → TR → EN)',
    };
    btn.textContent = labels[lang] || '🌐 TR';
    btn.title = titles[lang] || titles.tr;
  }

  function nextLanguage(cur) {
    const order = ['tr', 'en', 'ar'];
    const idx = order.indexOf(cur);
    return order[(idx + 1) % order.length];
  }

  function ensureToggleButton() {
    if (document.querySelector('#dp-lang-toggle')) return;
    const host =
      document.querySelector('.top-actions') ||
      document.querySelector('.portal-nav') ||
      document.querySelector('.lab-topbar') ||
      document.querySelector('header > div:last-child') ||
      document.querySelector('header');
    if (!host) return;
    const btn = document.createElement('button');
    btn.id = 'dp-lang-toggle';
    btn.type = 'button';
    btn.style.cssText =
      'cursor:pointer;padding:5px 11px;border-radius:999px;border:1px solid rgba(56,189,248,0.45);' +
      'background:rgba(15,23,42,0.88);color:#f8fafc;font-size:0.79rem;font-weight:700;width:auto;white-space:nowrap;';
    btn.addEventListener('click', () => {
      setLang(nextLanguage(getLang()));
    });
    host.prepend(btn);
  }

  function apply(lang = getLang()) {
    const clean = lang === 'en' || lang === 'ar' ? lang : 'tr';
    document.documentElement.lang = clean;
    document.documentElement.dir = clean === 'ar' ? 'rtl' : 'ltr';
    ensureToggleButton();
    updateToggleButton(clean);
    if (document.__dpTitleTr === undefined && isKnownSourceOrTranslation((document.title || '').trim())) {
      document.__dpTitleTr = document.title.trim();
    }
    if (document.__dpTitleTr) {
      const nextTitle = lookupTranslation(document.__dpTitleTr, clean);
      if (nextTitle && document.title !== nextTitle) document.title = nextTitle;
    }
    if (clean === 'ar' && Object.keys(PACKS.ar).length === 0) {
      ensureLocalePack('ar').then(() => {
        if (getLang() === 'ar' && document.body) translateNode(document.body, 'ar');
      });
    }
    if (document.body) {
      translateNode(document.body, clean);
    }
  }

  function setLang(lang) {
    const clean = lang === 'en' || lang === 'ar' ? lang : 'tr';
    localStorage.setItem(STORAGE_KEY, clean);
    apply(clean);
  }

  window.DeepPandaI18n = {
    getLang,
    setLang,
    toggleLang: () => setLang(nextLanguage(getLang())),
    apply,
    ensureLocalePack,
  };

  const boot = () => {
    apply();
    const obs = new MutationObserver((mutations) => {
      const lang = getLang();
      if (lang === 'tr') return;
      for (const m of mutations) {
        if (m.type === 'characterData') {
          const tgt = m.target;
          const cur = (tgt && tgt.nodeValue ? tgt.nodeValue : '').trim();
          const pack = PACKS[lang] || {};
          if (tgt && tgt.__dpTr !== undefined && cur !== tgt.__dpTr && cur !== pack[tgt.__dpTr]) {
            delete tgt.__dpTr;
          }
          translateNode(tgt, lang);
          continue;
        }
        for (const n of m.addedNodes) {
          translateNode(n, lang);
        }
      }
    });
    if (document.body) {
      obs.observe(document.body, { childList: true, subtree: true, characterData: true });
    }
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
