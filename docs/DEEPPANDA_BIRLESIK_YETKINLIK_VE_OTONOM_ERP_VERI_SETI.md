# 🐼 DeepPanda AI Next (`v2.1.3`) — Birleşik Yetkinlik Haritası & Otonom ERP Sentezleyici Veri Seti

> **Amaç:** Bu belge, hem mevcut mühendislik/ürün yetkinliklerini hem de kurumsal iş ilanlarından çıkarılan piyasa gereksinimlerini tek bir yapılandırılmış veri setinde toplar; ayrıca ajanın doğal dil ve belge taramasıyla sıfırdan ERP üretebilmesi için çekirdek ERP kurallarını ve 4 katmanlı sentez boru hattını tanımlar.

---

## 1. Birleşik Teknik & Sektörel Yetkinlik Haritası

### 1.1. Python ve Backend Geliştirme
- **Çekirdek Yetkinlikler:** Python, FastAPI, REST API tasarımı, API entegrasyonları, JSON/TOML/YAML, asenkron veri akışları, hata yönetimi ve CI/CD (`GitHub Actions`).

### 1.2. .NET ve Kurumsal Veritabanı Ekosistemi *(Piyasa / İlan Gereksinimi)*
- **Hedef & Entegrasyon Alanları:** `.NET / ASP.NET Core Web API`, Entity Framework veya NHibernate, `MS SQL Server / T-SQL` ve yüksek trafikli kurumsal üretim servisleri.

### 1.3. Veritabanı ve Vektör / Bellek Mimarileri
- **Mevcut & Piyasa Alanları:** PostgreSQL, SQLite, Qdrant (vektör arama), Redis, ilişkisel ve NoSQL veritabanları, veri modelleme, veri eşleştirme (*Data Mapping*) ve veri doğrulama.

### 1.4. Veri Ambarı, Veri Kalitesi ve İş Zekâsı (BI) *(Piyasa / İlan Gereksinimi)*
- **Kurumsal Veri Yönetimi:** Data Warehouse, Data Lake, Data Lakehouse mimarileri, ETL/ELT veri entegrasyon hatları, kurumsal veri kalitesi yönetimi, Power BI, Qlik ve ileri düzey MS Excel raporlaması.

### 1.5. Yapay Zekâ, LLM, RAG ve Çoklu Ajan Sistemleri
- **Yerel & Hibrit Çekirdek:** Yerel LLM'ler (`506.01M Sovereign Cortex`, `22.72M izole Alt-Beyin / DreamSubcortex`), Ollama, `llama.cpp`, OpenVINO, KTransformers (hibrit GPU/CPU MoE), LoRA/QLoRA veri hazırlama, MCP, Cline/ACP.
- **Bulut & Orkestrasyon:** OpenAI/GPT, Gemini, Claude, DeepSeek, NVIDIA NIM API entegrasyonları; prompt engineering, embeddings, vektör veritabanları, RAG, çoklu model orkestrasyonu, çoklu ajan/otonom iş akışları.
- **Kontrol & Karar Kapıları:** Halüsinasyon kontrolü, guardrails, gecikme/maliyet optimizasyonu ve `System-One` 0-token olasılıksal karar kapısı (64-uzman bellek haritası) ile heterojen çift-GPU (`NVIDIA RTX + Intel iGPU 47.7 GB` havuz) yürütmesi.

### 1.6. MLOps ve Kurumsal Model Yönetişimi *(Piyasa / İlan Gereksinimi)*
- **Yaşam Döngüsü & Denetim:** Üretim MLOps boru hatları, model versiyonlama/dağıtımı, canlı model performans ve drift izleme, model onay/yönetişim süreçleri, LLM evaluation ve observability.

### 1.7. Masaüstü ve Web Arayüz Geliştirme
- **Arayüz Katmanı:** `PySide6 / Qt` (canlı `TR / EN` çift dilli masaüstü kontrol merkezi), Custom Tkinter, PowerShell, Next.js, React, TypeScript.

### 1.8. Güvenlik, Lisanslama ve Regülasyon Uyumluluğu
- **Kriptografi & Koruma:** `Ed25519` (`VANA1` çevrimdışı kriptografik lisanslama), TLS, RBAC, JWT (`HS256`), `PBKDF2-SHA256`, `bcrypt`, `HMAC-SHA256`, `TOCTOU SHA-256` hash doğrulama, denetim kayıtları (*audit logs*).
- **Uyumluluk & Tehdit Analizi:** Sağlama toplamlı KVKK/GDPR DLP, CycloneDX 1.5 SBOM, AB CRA, CIS/SLSA IaC kalkanı ve siber güvenlik/kimlik avı analizi.

### 1.9. Paketleme, Dağıtım ve Bulut / DevOps
- **Dağıtım Kanalları:** Microsoft Store paketleme/yayınlama (`9ND83RZ2W84R`), Gumroad ticari lisans yönetimi, WinGet, PyInstaller, Inno Setup, `SHA-256` doğrulamalı kurulum/geri yükleme otomasyonu.
- **Altyapı & Bulut:** Git, Docker, Docker Compose, Nginx, Microsoft Azure, AWS, DevOps ve CI/CD.

### 1.10. Kod Analizi, Endüstriyel Otomasyon ve Saha Operasyonları
- **Statik Analiz & Güvenlik:** Python AST, Ruff, YARA statik tehdit taraması, PE/ELF/Mach-O analizi, kod grafı ve biçimsel model denetimi (Kripke BFS / Tarjan SCC).
- **Endüstriyel & Saha Sistemleri:** SCADA/PLC (`NAMUR NE43`), OPC UA, MQTT, Data Historian (`PI System` vb.), Dispatch saha/filo yönetim sistemleri, MES, SIMC PID dijital ikiz ve RUL tahmini, medikal cihaz kontrolü/kalibrasyonu, elektronik arıza analizi, bilgisayar/BIOS/WSL2/CUDA, argon kaynakçılığı, üretim/kalite kontrol ve ATM ikmal/bakımı.

### 1.11. ERP, İş Analizi, Süreç ve Ürün / Pazarlama
- **Kurumsal ERP & Süreç Analizi:** SAP (`PM`, `MM`), Oracle, Microsoft Dynamics 365, IFS, Infor, SDLC, BPMN, UML, MS Visio, User Story, Use Case, Acceptance Criteria, CBAP, PMI-PBA, Agile/Scrum, Jira, Confluence.
- **Ürünleştirme & Büyüme:** Bulut/çözüm mimarisi simülasyonları, dijital ürün/lisans vitrini yönetimi, UTM trafik analizi ve çift dilli (`TR / EN`) teknik dokümantasyon/iletişim.

---

## 2. Otonom ERP Sentezleyici — Çekirdek Mimari Kuralları

> Ajan, kullanıcının tarifini, belgelerini ve mevcut çalışma ortamını tarayarak özel bir ERP kurarken aşağıdaki **5 çekirdek ilkeyi** zorunlu tasarım standardı olarak uygular:

1. **Temel Varlık ve İlişki Modeli:**
   - Müşteri/tedarikçi (*Cari Kart*), ürün/stok kartı, sipariş/teklif, fatura/tahsilat ve depo hareketleri gibi ana tabloları ve aralarındaki birincil/yabancı anahtar (`PK / FK`) ilişkilerini net, normalize şemalarla tanımlamak.
2. **Durum Makinesi ve İş Kuralları:**
   - Siparişin `taslak → onaylandı → sevk edildi → faturalandı` (veya iptal/iade) gibi durum geçişlerini, stok rezervasyon/düşüm kurallarını ve rol bazlı yetki/onay sınırlarını belirgin, atlanamaz kurallara bağlamak.
3. **Çift Kayıt / Defter-i Kebir Mantığı (*Double-Entry Ledger*):**
   - Finansal bakiye ve stok miktarı hareketlerinde tek satır doğrudan güncelleme (`UPDATE balance`) yerine; borç/alacak veya giriş/çıkış yönlü, değiştirilemez (*append-only*), izlenebilir kayıtlar ve otomatik mutabakat kontrolleri kurmak.
4. **Raporlama ve Anomali Tespiti:**
   - Kritik stok tükenme riski, vadesi geciken tahsilat, negatif stok veya mutabakat/kayıt tutarsızlığı gibi durumları ajanın periyodik veya olay tetiklemeli olarak otomatik tarayıp özetlemesini sağlamak.
5. **Eklenti / API Köprüsü:**
   - Üretilen ERP çekirdeğini mevcut **PostgreSQL / SQLite** veritabanları ve **FastAPI / modüler eklenti mimarisi** (`70 eklenti / 542 eylem`) ile doğrudan konuşacak şekilde izole, genişletilebilir bir **"ERP Stüdyo / Eklenti"** katmanı olarak kurgulamak.

---

## 3. "Tarayıp Kur" Otonom ERP Üretim Boru Hattı (4 Katman)

| Aşama | Modül / Katman | Görev ve Çıktı |
| :--- | :--- | :--- |
| **1** | **Keşif & Bağlam Tarama** | Kullanıcının doğal dildeki tarifini, yüklediği Excel/CSV/PDF belgelerini ve çalışma dizinindeki mevcut DB/API şemalarını tarayarak sektörü, rolleri ve temel varlıkları çıkarır. |
| **2** | **Blueprint Sentezi** | Çıkarılan varlıklardan **SQLite/PostgreSQL** tablolarını, durum makinesi kurallarını, defter-i kebir kayıt şemasını ve `RBAC` yetkilerini içeren tek bir **ERP Blueprint (`JSON/YAML`)** üretir. |
| **3** | **Otomatik Kod, API & UI İnşası** | Blueprint üzerinden **FastAPI** uç noktalarını, denetim kayıtlarını (*audit log*) ve **Web Studio / PySide6 Qt** üzerinde kullanılabilir formları/tabloları izole çalışma alanında ayağa kaldırır. |
| **4** | **Self-Healing & Migrasyon** | Kurulan ERP'yi sentetik test verisiyle doğrular (`AST/Ruff`, API sağlık testi, stok/bakiye mutabakatı); kullanıcının yeni ekleme taleplerinde mevcut veriyi bozmadan şema migrasyonu uygular. |