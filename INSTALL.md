# DeepPanda AI Next — Kurulum ve Doğrulama Kılavuzu (v1.2.4)

Bu belge Windows 11 + Docker Desktop (veya Docker'sız Standalone) kurulumunu, yapılandırmayı, güvenlik doğrulamalarını ve sorun giderme adımlarını özetler. Mimari ayrıntılar için [README.md](README.md), güvenlik denetimi için [SECURITY_SCAN_REPORT.md](SECURITY_SCAN_REPORT.md), tüm değişiklik günlüğü için [PROJECT_AUDIT_LOG.md](PROJECT_AUDIT_LOG.md) ve mühendislik notları için [docs/DEVELOPER_NOTES.md](docs/DEVELOPER_NOTES.md) dosyalarına bakın.

## Gereksinimler

- **İşletim Sistemi:** Windows 11 (x64), PowerShell 5.1+
- **Konteyner Çalışma Zamanı (önerilen):** Docker Desktop (Linux containers + Compose v2). Yerel GPU hızlandırması için güncel NVIDIA sürücüsü ve WSL2 desteği gerekir.
- **Dizin Bütünlüğü:** Tüm kaynak klasörleri (`backend`, `desktop`, `frontend`, `tools`, `graphify`, `packaging`, `runtimes`) aynı proje kök dizininde bulunmalıdır.

---

## 1. Hızlı Kurulum (`DeepPanda-Setup.exe`)

Kurulum paketini çalıştırmadan önce SHA-256 özetini doğrulayın:

```powershell
(Get-FileHash .\dist\DeepPanda-Setup.exe -Algorithm SHA256).Hash.ToLower()
Get-Content .\dist\DeepPanda-Setup.sha256
```

İki özet eşleşmelidir. Kurucu yönetici yetkisi (`UAC`) istemeden `%LOCALAPPDATA%\Programs\DeepPanda` altına kurulur, masaüstü/Başlat menüsü kısayollarını oluşturur ve Windows **Yüklü Uygulamalar** listesine kaldırma kaydı ekler.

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
  - Web Studio: `http://127.0.0.1:8788/`
  - Lisans & SaaS Portalı: `http://127.0.0.1:8788/portal.html`
  - PE / Binary Lab: `http://127.0.0.1:8788/pe-lab.html`

### 2.3 Docker'sız (Standalone) Çalıştırma

Docker Desktop kurulu veya açık değilse hem masaüstü hem web başlatıcıları otomatik olarak yerel `.venv` üzerinden `127.0.0.1:8787` adresinde Standalone FastAPI + gömülü Web Studio sürecini başlatır:

```powershell
.\run-desktop.ps1   # Qt Kontrol Merkezi
.\run-web.ps1       # Tarayıcıda Web Studio
```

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

# Ruff hata/bug denetimi, Bandit SAST ve pip-audit
.\.venv\Scripts\python.exe -m ruff check backend/app desktop tools graphify --exclude tools/node_modules --select F,E9,B
bandit.exe -r backend/app desktop tools graphify -x "backend/tests,desktop/tests,tools/node_modules" -f json -o security_reports/bandit_full.json
pip-audit.exe --path .\.venv\Lib\site-packages -f json -o security_reports/pip_audit_venv.json
pip-audit.exe -r backend\requirements.txt --format json -o security_reports/pip_audit_requirements.json
```

> [!WARNING]
> Depo genelinde çalışan hiçbir bakım veya kod düzenleme betiği **`.venv`, `.tools` ve `runtimes` klasörlerine dokunmamalıdır**.

---

## 5. Kurulum Paketi Derleme ve Authenticode İmzalama (`Sign-Installer.ps1`)

Kaynak kod değişikliklerinden sonra başlatıcıları ve `DeepPanda-Setup.exe` paketini yeniden derleyip imzalamak için:

```powershell
.\build-desktop-launcher.ps1
.\build-web-launcher.ps1
.\build-cli-launcher.ps1
.\build-keygen-launcher.ps1

# Geliştirici sertifikasıyla Setup.exe derleme + iç/dış ikilileri imzalama:
.\packaging\windows\Build-DeepPandaSetup.ps1 -SignWithDevCert
.\Sign-Installer.ps1 -CreateSelfSignedDevCert

# Mevcut EXE imza durumlarını sorgulama:
.\Sign-Installer.ps1 -StatusOnly

# Kurumsal sertifikayla imzalama:
.\Sign-Installer.ps1 -CertificateThumbprint <PARMAK_IZI> -TimestampServer http://timestamp.digicert.com
```

---

## 6. Sorun Giderme

| Belirti | Çözüm |
|---|---|
| `No module named 'tools'` veya `'app'` | Komutları depo kök dizininden ve `$env:PYTHONPATH = "backend;."` ile çalıştırın. |
| `No module named 'ast_grep_py'` | Sistemdeki global Python yerine `.\.venv\Scripts\python.exe` yorumlayıcısını kullanın. |
| `db-manager` konteyneri kapanıyor | `.env` dosyasına güçlü bir `SQLITE_WEB_PASSWORD` ekleyin (`v1.2.2` parolasız çalışmayı reddeder). |
| Docker imajında yeni kod görünmüyor | `docker compose build --no-cache api web && docker compose --profile web up -d api web` çalıştırın. |
| Kurulum denetimi çalıştırma | `.\.venv\Scripts\python.exe .\tools\deeppanda_doctor.py` komutuyla tüm yerel port ve bileşenleri salt-okunur kontrol edin. |
