# DeepPanda AI Next — Kurulum ve Doğrulama Kılavuzu (v2.1.9)

Bu belge Windows 11 + Docker Desktop (veya Docker'sız Standalone) kurulumunu, yapılandırmayı, şifreli yedeklemeyi, güvenlik doğrulamalarını ve sorun giderme adımlarını özetler. Mimari ayrıntılar için [README.md](README.md), sürüm geçmişi için [CHANGELOG.md](CHANGELOG.md), lisans yönetimi ve Microsoft Store (`.msix` / WinGet) yayınlama adımları için [docs/MICROSOFT_STORE_VE_LISANS_REHBERI.md](docs/MICROSOFT_STORE_VE_LISANS_REHBERI.md), güvenlik denetimi için [SECURITY_SCAN_REPORT.md](SECURITY_SCAN_REPORT.md), tüm değişiklik günlüğü için [PROJECT_AUDIT_LOG.md](PROJECT_AUDIT_LOG.md) ve mühendislik notları için [docs/DEVELOPER_NOTES.md](docs/DEVELOPER_NOTES.md) dosyalarına bakın.

## Gereksinimler

- **İşletim Sistemi:** Windows 11 (x64), PowerShell 5.1+
- **Konteyner Çalışma Zamanı (önerilen):** Docker Desktop (Linux containers + Compose v2). Yerel GPU hızlandırması için güncel NVIDIA sürücüsü ve WSL2 desteği gerekir.
- **Dizin Bütünlüğü:** Tüm kaynak klasörleri (`backend`, `desktop`, `frontend`, `tools`, `cli`, `deploy`, `graphify`, `packaging`, `runtimes`) aynı proje kök dizininde bulunmalıdır.
- **İsteğe bağlı donanım:** NVIDIA RTX (CUDA, `511.25M` DP-CMG `DeepPandaBrainCore`) + Intel iGPU (OpenVINO `GPU.0` FP16 IR, `24.55M` `DreamSubcortex`, `768-D` embedding). Yalnız CPU ile de çalışır.

---

## 1. Hızlı Kurulum (`DeepPanda-Setup.exe`, `DeepPanda-Trial-Setup.exe`, Microsoft Store, WinGet)

Dağıtım kanalları (`v2.1.9`):

| Kanal | Ayrıntı |
|---|---|
| Microsoft Store | Store ID `9ND83RZ2W84R` (MSIX `2.1.9.0`): https://apps.microsoft.com/detail/9ND83RZ2W84R |
| WinGet | `winget install DeepPanda.DeepPandaAI` (paket sürümü `2.1.9`) |
| `DeepPanda-Setup.exe` | Kullanıcı kapsamlı tam kurucu (`dist\DeepPanda-Setup.exe` + `.sha256`) |
| `DeepPanda-Trial-Setup.exe` | Kaynaksız (`.pyc`) 30 günlük deneme kurucusu (`dist\DeepPanda-Trial-Setup.exe` + `.sha256`) |
| `DeepPanda-Sovereign-500M-BrainPack.zip` | SHA-256 doğrulamalı `506M` + `22.72M` Sovereign beyin paketi; ilk kurulum sihirbazı otomatik indirip çıkarır |
| Sunucusuz portal | https://deeppandaa.github.io/deeppandaa-DeepPanda-AI-Next-i-zel-yap-readme-/ (Yandex Disk ile eşitlenir) |

Kurulum paketini çalıştırmadan önce SHA-256 özetini doğrulayın:

```powershell
(Get-FileHash .\dist\DeepPanda-Setup.exe -Algorithm SHA256).Hash.ToLower()
Get-Content .\dist\DeepPanda-Setup.sha256
# Deneme kurucusu için:
(Get-FileHash .\dist\DeepPanda-Trial-Setup.exe -Algorithm SHA256).Hash.ToLower()
Get-Content .\dist\DeepPanda-Trial-Setup.sha256
```

İki özet eşleşmelidir. Kurucu yönetici yetkisi (`UAC`) istemeden `%LOCALAPPDATA%\Programs\DeepPanda` altına kurulur, masaüstü/Başlat menüsü kısayollarını oluşturur ve Windows **Yüklü Uygulamalar** listesine kaldırma kaydı ekler.

### 1.1 İlk Kurulum `506M → 500B+` Model Seçimi ve Otomatik Kurulum Sihirbazı

Temiz bir bilgisayarda ilk açılışta **📥 Modeller / Models** sihirbazı (`desktop/model_installer_dialog.py`) RAM, boş disk, GPU ve yerel çalışma zamanlarını algılar ve kullanıcı onayıyla şunları kurar:

- `DeepPanda-Sovereign-500M-BrainPack.zip` (`506.01M` + `22.72M`; SHA-256 doğrulanıp `data/native_brain` altına çıkarılır),
- `packaging\ollama\Ensure-LocalModels.ps1` ile sıfır-UAC kullanıcı modu Ollama,
- `qwen2.5-coder` `1.5B` / `3B` / `7B` / `14B` / `32B`, `deepseek-r1:8b`, `llama3.3:70b` yerel modelleri,
- `qwen3-coder:480b-cloud` (`480B`) ve `deepseek-v3.1:671b-cloud` (`671B`) — bu ikisi **Ollama Cloud Bridge** üzerinden çalışır (~`0 MB` yerel disk, Ollama hesabı oturumu gerekir).

Arayüz dili Qt ve Web Studio'da `🌐 EN | TR` düğmesiyle canlı değiştirilebilir.

> [!NOTE]
> Kurulum paketi yerel geliştirici sertifikasıyla imzalanmıştır; kamuya açık dağıtımlarda kurumsal kod imzalama sertifikası kullanılması önerilir.

---

## 2. Kaynaktan Kurulum ve Servisleri Başlatma

### 2.1 Masaüstü Ortamını ve Sabitlenmiş Araçları Hazırlama

```powershell
# Yalnızca ortamı ve SHA-256 bütünlüğünü doğrular (servis başlatmaz):
.\install-desktop.ps1 -VerifyOnly

# Python 3.12.10 (.venv), Qt istemcisi ve yerel MCP araçlarını kurup servisleri başlatır:
.\install-desktop.ps1 -StartServices
```

Yerel Node.js (`v24.22.2`) ve 5 MCP sunucusunu (`filesystem`, `sequential-thinking`, `playwright`, `chrome-devtools`, `rea`) ayrıca kurmak/doğrulamak için:

```powershell
.\setup-tools.ps1
.\.tools\runtime\node-v24.22.2-win-x64\node.exe .\tools\verify-mcp.mjs
```

### 2.2 Docker Compose ile Tam Yığın Kurulumu

```powershell
# 1. Ortam dosyası yoksa şablondan oluşturun (mevcut .env dosyasının üzerine yazmayın!)
if (-not (Test-Path .\.env)) { Copy-Item .\.env.example .\.env }

# 2. FreeLLMAPI şifreleme anahtarını ilk kez hazırlayın
.\setup_freellmapi.ps1

# 3. API, Web Studio, Ollama, Qdrant ve Redis servislerini temiz imajlarla derleyip başlatın
docker compose build --no-cache api web
docker compose --profile web up -d

# 4. Varsayılan yerel kodlama modelini indirin
docker compose exec ollama ollama pull qwen2.5-coder:7b

# 5. 8 GB VRAM optimize Modelfile profillerini (qwen2.5-fast:7b, qwen2.5-rag-coder:7b, qwen2.5-tool-agent:7b) derleyin
.\packaging\ollama\Register-OllamaProfiles.ps1
```

> [!IMPORTANT]
> `.freellmapi.env` içindeki `ENCRYPTION_KEY` değerini mevcut verilerle birlikte koruyun; yeniden üretmek kayıtlı sağlayıcı anahtarlarını okunamaz hale getirir.

- **GPU olmadan (CPU modunda) çalıştırmak için:**
  ```powershell
  docker compose -f docker-compose.yml -f docker-compose.cpu.yml --profile web up -d
  ```
- **SQL Yöneticisini (`db-manager`, port `8789`) açmak için:** `.env` içinde `SQLITE_WEB_PASSWORD` değerini belirleyin (`v1.2.2` itibarıyla parolasız başlatma güvenlik nedeniyle engellenmiştir) ve ardından çalıştırın:
  ```powershell
  docker compose --profile manager up -d db-manager
  ```
- **Kontrol adresleri:**
  - API Sağlık: `http://127.0.0.1:8787/api/health` ve `http://127.0.0.1:8787/api/health/startup`
  - Çok Adımlı SSE Tool-Calling Akışı (`text/event-stream`): `POST http://127.0.0.1:8787/api/agent/stream` (veya `http://127.0.0.1:8788/api/agent/stream`)
  - OpenAI Uyumlu Yerel IDE Köprüsü (Continue / Cline / Cursor): `http://127.0.0.1:8787/v1` (veya `http://127.0.0.1:8788/v1`, model: `deeppanda-auto`)
  - Sovereign 0-token Karar Kapısı: `POST http://127.0.0.1:8787/v1/systemone`
  - Web Studio: `http://127.0.0.1:8788/` (Standalone modda `http://127.0.0.1:8787/`)
  - Mühendislik Üssü (14 stüdyo): `http://127.0.0.1:8788/engineering-hub.html` (Standalone: `http://127.0.0.1:8787/engineering-hub.html`)
  - Lisans & SaaS Portalı: `http://127.0.0.1:8788/portal.html`
  - PE / Binary Lab: `http://127.0.0.1:8788/pe-lab.html`

### 2.3 Docker'sız (Standalone) Çalıştırma

Docker Desktop kurulu veya açık değilse hem masaüstü hem web başlatıcıları otomatik olarak yerel `.venv` üzerinden `127.0.0.1:8787` adresinde Standalone FastAPI + gömülü Web Studio sürecini başlatır:

```powershell
.\run-desktop.ps1   # Qt Kontrol Merkezi
.\run-web.ps1       # Tarayıcıda Web Studio (Docker yolunda --profile web kullanır)
```

`run-desktop.ps1` soğuk açılışta tek hızlı modül kontrolü ve kısa TCP yoklamasıyla API'nin hazır olup olmadığını denetler. Kaynaksız (`.pyc`) Trial kurulumlarında `cli\*.cmd` sarmalayıcıları `python -m tools.dp_mcp_cli` ile çalışır.

### 2.4 Sıfırdan Native Beyin (`506.01M` GPU `.venv-native-brain`) Kurulumu

Ana `.venv` ve hafif kurulum paketini şişirmeden `DeepPandaBrainCore` (`sovereign_500m`, `506.01M` parametre, `BF16` ~`985 MB` VRAM) ve izole Rüya Alt-Beyni (`DreamSubcortex`, `sovereign_pro`, `22.72M`, `8` katman, `max_seq_len 3072`) için CUDA destekli PyTorch ortamını hazırlamak üzere:

```powershell
# İzole .venv-native-brain ortamını kurar ve GPU görünürlüğünü doğrular:
.\setup-native-brain.ps1
```

Kurulum tamamlandığında Qt **Sohbet** veya Web Studio model seçicisinden `deeppanda-sovereign` seçilerek ya da `/v1/chat/completions` (`model: "deeppanda-sovereign"`) üzerinden doğrudan yerel GPU çıkarımı, `DP-PureCode` üretimi ve 70 eklentili (`559` eylem) `<TOOL_CALL_DIRECT>` araç yönetimi çalıştırılabilir.

Kaynaktan kurulumda ağırlıkları eğitmek yerine hazır `DeepPanda-Sovereign-500M-BrainPack.zip` paketini Qt **📥 Modeller** sihirbazıyla (SHA-256 doğrulamalı) kurabilirsiniz.

### 2.5 Intel iGPU (OpenVINO) Yardımcı İşlemci ve Gömülü Qdrant

- `DreamSubcortex` Intel iGPU üzerinde OpenVINO `GPU.0` FP16 IR olarak çalışır (`0 MB` RTX VRAM); durum için `deeppanda_native_brain.intel_igpu_status`, kıyas için `benchmark_heterogeneous_gpus` eylemlerini kullanın. `system.xtu_tuning_advisor` ve `tools\Apply-DeepPanda-XTU-Tuning.ps1` yalnız açık kullanıcı kararıyla kullanılmalıdır.
- Gömülü Qdrant mühendislik bilgi tabanı (`22` doküman / `161` vektör, `768-D`) dış sunucu gerektirmez; `deeppanda_native_brain.autonomous_erp_kb_status` ile durumu, `search_qdrant_engineering_kb` ile aramayı doğrulayın. `tools\deeppanda_doctor.py` gömülü Qdrant ve native beyni ayrıca denetler.

---

## 3. Üretim (VPS / Bulut) Dağıtımı

Çok kiracılı bulut dağıtımı için [`deploy/docker-compose.prod.yml`](deploy/docker-compose.prod.yml) ve [`deploy/Caddyfile`](deploy/Caddyfile) kullanılır:

1. Kök dizinde `.env.prod` oluşturup `DEEPPANDA_JWT_SECRET`, `REDIS_PASSWORD`, `QDRANT_API_KEY` ve `DEEPPANDA_API_DOMAIN` değişkenlerini tanımlayın.
2. Servisleri başlatın:
   ```powershell
   docker compose -f deploy/docker-compose.prod.yml --env-file .env.prod up -d --build
   ```
   Üretim profili `DEEPPANDA_PUBLIC_WEB_MODE=1` ve `DEEPPANDA_REQUIRE_JWT=1` ile çalışır; `redis` ve `qdrant` yalnızca iç ağa (`backend_internal`) bağlıdır, Caddy otomatik TLS sonlandırmasını `api:8000` hedefine yönlendirir.

---

## 4. Testler ve Güvenlik Doğrulaması

```powershell
# Tam Python arka uç + Masaüstü Qt test paketi (hızlı / ayrıntılı):
$env:PYTHONPATH = "backend;."
.\.venv\Scripts\python.exe -m pytest backend/tests desktop/tests -q -p no:cacheprovider -rs
.\.venv\Scripts\python.exe -m pytest backend/tests desktop/tests -xvv

# Zaman aşımı korumalı test koşucusu
.\.venv\Scripts\python.exe .\backend\run_tests.py -- -q

# Node.js ve MCP entegrasyon testleri
.\.tools\runtime\node-v24.22.2-win-x64\node.exe --test tools\test-project-env.mjs tools\test-local-mcp.mjs

# Ruff hata/bug denetimi, Git Guard, Bandit SAST ve pip-audit
.\.venv\Scripts\python.exe .\tools\git_guard.py --install-hook
.\.venv\Scripts\python.exe .\tools\git_guard.py --check-repo
.\.venv\Scripts\python.exe -m ruff check backend/app desktop tools graphify --exclude tools/node_modules --select F,E9,B
bandit.exe -r backend/app desktop tools graphify -x "backend/tests,desktop/tests,tools/node_modules" -f json -o security_reports/bandit_full.json
pip-audit.exe --path .\.venv\Lib\site-packages -f json -o security_reports/pip_audit_venv.json
pip-audit.exe -r backend\requirements.txt --format json -o security_reports/pip_audit_requirements.json

# Beklenen v2.1.9 sonucu: 1000 passed, 3 skipped (1.652 alt test)

# Canlı Playwright tarayıcı E2E regresyon paketi (Web Studio + Engineering Hub + PE Lab + SaaS Portal):
$env:DEEPPANDA_REQUIRE_LIVE_E2E = "1"
.\.venv\Scripts\python.exe -m pytest backend/tests/test_live_web_e2e.py -vv
```

> [!WARNING]
> Depo genelinde çalışan hiçbir bakım veya kod düzenleme betiği **`.venv`, `.venv-native-brain`, `.tools` ve `runtimes` klasörlerine dokunmamalıdır**.

---

## 5. Şifreli `ai_data` Yedekleme ve Geri Yükleme (`tools/backup_ai_data.py`)

Yerel SQLite veritabanlarını (WAL güvenli çevrimiçi kopya) ve oturum/hafıza durumunu PBKDF2-HMAC-SHA256 (`600.000` iterasyon) + AES-256-GCM ile şifreleyip `.dpbak` + `.sha256` olarak yedeklemek için:

```powershell
$env:DEEPPANDA_BACKUP_PASSPHRASE = "<EN_AZ_8_KARAKTERLI_GUCLU_PAROLA>"

# Şifreli yedek oluşturma (son 7 yedeği korur):
.\.venv\Scripts\python.exe .\tools\backup_ai_data.py backup --source .\data --output-dir .\backups --keep 7

# Disk yazmadan dış SHA-256 + AES-GCM + dosya manifesti doğrulama:
.\.venv\Scripts\python.exe .\tools\backup_ai_data.py verify --archive .\backups\<YEDEK_ADI>.dpbak

# Hedef klasöre güvenli geri yükleme:
.\.venv\Scripts\python.exe .\tools\backup_ai_data.py restore --archive .\backups\<YEDEK_ADI>.dpbak --target .\restored_data

# Günlük otomatik Windows Görev Zamanlayıcı kaydı (03:30):
.\packaging\windows\Register-EncryptedBackupTask.ps1 -Action Register -DailyAt "03:30" -Keep 14
```

---

## 6. Kurulum Paketi Derleme ve Authenticode İmzalama (`Sign-Installer.ps1`)

Kaynak kod değişikliklerinden sonra başlatıcıları ve `DeepPanda-Setup.exe` paketini yeniden derleyip imzalamak için:

```powershell
.\build-desktop-launcher.ps1
.\build-web-launcher.ps1
.\build-cli-launcher.ps1
.\build-keygen-launcher.ps1

# Geliştirici sertifikasıyla Setup.exe derleme + iç/dış ikilileri imzalama:
.\packaging\windows\Build-DeepPandaSetup.ps1 -SignWithDevCert

# Kaynaksız (.pyc) 30 günlük deneme kurucusu:
.\packaging\windows\Build-DeepPandaSetup.ps1 -CompileSourceless -OutputName DeepPanda-Trial-Setup.exe
.\Sign-Installer.ps1 -CreateSelfSignedDevCert

# Mevcut EXE imza durumlarını sorgulama:
.\Sign-Installer.ps1 -StatusOnly

# Kurumsal sertifikayla imzalama:
.\Sign-Installer.ps1 -CertificateThumbprint <PARMAK_IZI> -TimestampServer http://timestamp.digicert.com

# Ed25519 imzalı update-manifest.json üretme ve doğrulama (Vendor):
.\.venv\Scripts\python.exe .\tools\deeppanda_update_publisher.py init-keys
.\.venv\Scripts\python.exe .\tools\deeppanda_update_publisher.py sign-manifest --version 2.1.9 --download-url https://updates.deeppanda.com.tr/DeepPanda-Setup.exe

# Kontrollü lisans cihaz transferi (orijinal bitiş süresini korur, license_transfers.csv denetim izi tutar):
.\.venv\Scripts\python.exe .\tools\deeppanda_keygen.py transfer --old-key ".\eski_lisans.txt" --new-machine-id "<YENI_64_HEX_KIMLIK>" --reason "Onaylanan cihaz değişikliği"
```

### 6.1 Microsoft Store (`.msix`) ve WinGet Paketi Üretimi

Windows 10/11 SDK (`MakeAppx.exe`) ile şema doğrulamalı ve özel anahtar sızıntı denetimli mağaza paketi (`dist\DeepPanda-Store-PartnerCenter.msix`) ile WinGet manifestlerini (paket `2.1.9`, şema `1.6.0`) üretmek için. Betik `Invoke-Expression` kullanmaz:

```powershell
.\packaging\microsoft-store\Build-MicrosoftStorePackage.ps1 `
  -IdentityName "DeepPanda.DeepPandaAI" `
  -Publisher "CN=A61A0E3A-3B0F-4875-87D5-B946F640BAAD" `
  -PublisherDisplayName "DeepPanda" `
  -DisplayName "DeepPanda AI" `
  -Version "2.1.9.0" `
  -OutputName "DeepPanda-Store-PartnerCenter.msix"
```

---

## 7. Sorun Giderme

| Belirti | Çözüm |
|---|---|
| `No module named 'tools'` veya `'app'` | Komutları depo kök dizininden ve `$env:PYTHONPATH = "backend;."` ile çalıştırın. |
| `No module named 'ast_grep_py'` | Sistemdeki global Python yerine `.\.venv\Scripts\python.exe` yorumlayıcısını kullanın. |
| `db-manager` konteyneri kapanıyor | `.env` dosyasına güçlü bir `SQLITE_WEB_PASSWORD` ekleyin (`v1.2.2` parolasız çalışmayı reddeder). |
| Docker imajında yeni kod görünmüyor | `docker compose build --no-cache api web && docker compose --profile web up -d api web` çalıştırın. |
| Kurulum denetimi çalıştırma | `.\.venv\Scripts\python.exe .\tools\deeppanda_doctor.py` komutuyla tüm yerel port ve bileşenleri (gömülü Qdrant, native beyin, 70 eklenti / v2.1.5 yetenekleri dahil) salt-okunur kontrol edin. |
| `480B` / `671B` model yanıt vermiyor | Bu modeller `-cloud` etiketli Ollama Cloud Bridge modelleridir; Ollama hesabıyla oturum açın veya yerel bir model (`1.5B`–`70B`) seçin. |
| Sohbette niyet yönlendirici uyarısı | `v2.1.5` itibarıyla `intent_router` erişilemezse sıfır-LLM deterministik sezgisel yönlendirme yedeği devreye girer; uyarı basılmaz. |
