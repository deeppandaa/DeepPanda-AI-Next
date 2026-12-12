# DeepPanda AI Next — Proje Denetim Günlüğü (`PROJECT_AUDIT_LOG.md`)

**Son Güncelleme:** 6 Aralık 2026 · **Sürüm:** `v1.7.4` · **Depo:** `https://github.com/deeppandaa/DeepPanda-AI-Next.git` (`main`)

İlgili belgeler: [CHANGELOG.md](CHANGELOG.md) · [SECURITY_SCAN_REPORT.md](SECURITY_SCAN_REPORT.md) · [INSTALL.md](INSTALL.md) · [docs/DEVELOPER_NOTES.md](docs/DEVELOPER_NOTES.md) · [README.md](README.md)

---

## 1. Yönetici Özeti

Bu denetim günlüğü; önceki otomatik betik olayının (`fix_bandit_issues.py`) tamamen temizlenmesini, depodaki **385 izlenen dosyanın tamamının (%100 kapsam, sıfır atlanan dosya)** satır satır incelenmesini, tespit edilen **108 güvenlik/güvenilirlik bulgusunun** kapatılmasını, bağımlılık ve Docker çalışma zamanı yenilemelerini, Windows Authenticode imzalama altyapısını ve tam test doğrulamalarını özetler.

| Denetim Kalemi | Sonuç | Kanıt / Rapor |
| :--- | :--- | :--- |
| **Python AST / `__future__` / `safe_extract` Hijyeni** | **0 sözdizimi hatası**, **0 yanlış konumlu `__future__`**, **0 özyinelemeli `safe_extract`** | AST doğrulayıcısı (`backend`, `desktop`, `tools`, `graphify`) |
| **Tam Kod Tabanı Denetimi** | **385/385 dosya incelendi**, **108 bulgu kapatıldı** (`8 CRITICAL`, `43 HIGH`, `42 MEDIUM`, `15 LOW`) | [docs/DEVELOPER_NOTES.md](docs/DEVELOPER_NOTES.md) |
| **Tam Test Süiti (`pytest` + Playwright E2E)** | **859 geçti, 1 atlandı (`offscreen`), 0 hata** (`1.212` alt test) | `backend/tests` + `desktop/tests` + `test_live_agent_and_csrf_guards.py` |
| **Node.js & Yerel MCP Kapısı** | **16/16 test geçti**, 5 MCP sunucusu canlı doğrulandı (`331` araç) | `tools/test-*.mjs`, `tools/verify-mcp.mjs` |
| **Git Guard & Ruff (`F,E9,B`)** | **0 bulgu** (yerel `pre-commit` kancası + CI kapısı aktif) | [`tools/git_guard.py`](tools/git_guard.py), [`security_reports/ruff_app.json`](security_reports/ruff_app.json) |
| **Bandit SAST (`60.632` LOC)** | **0 HIGH**, 45 MEDIUM (incelendi/kabul edildi), 101 LOW | [`security_reports/bandit_full.json`](security_reports/bandit_full.json) |
| **`pip-audit` (`.venv`, Docker `api`, `requirements.txt`)** | **`.venv` (`133` paket): 0 açık** · **Docker `api` (`104` paket): 0 açık** · **`backend/requirements.txt` & `desktop/requirements.txt`: 0 açık** | [`security_reports/pip_audit_venv.json`](security_reports/pip_audit_venv.json), [`security_reports/pip_audit_docker_api.json`](security_reports/pip_audit_docker_api.json), [`security_reports/pip_audit_requirements.json`](security_reports/pip_audit_requirements.json), [`security_reports/pip_audit_desktop_requirements.json`](security_reports/pip_audit_desktop_requirements.json) |
| **`npm audit` (`tools/`)** | **0 CRITICAL, 0 HIGH** (`rea-agents` `6.8.0` → `6.10.1`) | [`security_reports/npm_audit_tools.json`](security_reports/npm_audit_tools.json) |
| **Dockerfile Sabitleme & `hadolint`** | `python:3.12.16-slim-trixie` ve `nginx:1.30.7-alpine3.24-slim` sabitlendi; **0 hata** | [`security_reports/hadolint_backend.txt`](security_reports/hadolint_backend.txt), [`security_reports/hadolint_frontend.txt`](security_reports/hadolint_frontend.txt) |
| **Canlı Docker İmaj Yenileme** | `deeppanda-ai-next-api:latest` ve `deeppanda-ai-next-web:latest` yeniden derlendi ve canlı test edildi (`7/7` başlangıç kontrolü, CSP başlıkları aktif) | `http://127.0.0.1:8787/api/health/startup`, `http://127.0.0.1:8788/` |
| **Windows EXE Derleme & Authenticode İmzalama** | Tüm başlatıcılar ve `DeepPanda-Setup.exe` yeniden derlenip `.\Sign-Installer.ps1` ile SHA-256 imzalandı (**0 imzasız EXE**) | [`Sign-Installer.ps1`](Sign-Installer.ps1), [`security_reports/signing_result.json`](security_reports/signing_result.json) |

---

## 2. Yapılan Tüm Değişikliklerin Katman Bazlı Kaydı

### 2.1 Otomatik Betik Hasarının Giderilmesi ve Kod Hijyeni
- Geçmişte tüm ağacı gezen toplu regex betiğinin yol açtığı bozulmalar (`.venv` `RECORD` özetleriyle doğrulama, `from __future__ import annotations` konumları, özyinelemeli `safe_extract` enjeksiyonları) tamamen temizlendi.
- Arşiv ayıklama işlemleri her eklentide (`repair_capsules.py`, `documents.py`, `local_models.py`, `Install-DeepPanda.ps1`) bağlama özgü kanonik yol, sembolik bağlantı, NTFS junction ve sıkıştırma oranı/boyut tavanı kontrolleriyle güvenceye alındı.
- `backend/app/plugins/__init__.py` yalnızca `PluginGateway` dışa aktarımını tutacak şekilde sade korundu; yan etkili alt eklenti içe aktarımları engellendi.

### 2.2 Arka Uç (`backend/app/*` — 45 Modül)
- **Ağ Geçidi İçi RBAC ve Genel Web Modu (`gateway.py`, `action_contracts.py`, `main.py`):** `ADMIN_ONLY_PLUGINS`, `ADMIN_ONLY_ACTIONS` ve `DEEPPANDA_PUBLIC_WEB_MODE` denetimleri doğrudan `PluginGateway.invoke()` içine taşındı; iç ajan orkestratörlerinin (`agentic_core`, `autonomous_runner`, `agent_harness`, `multi_agent`) yetki sınırlarını atlaması kapatıldı.
- **Çok Kiracılı (`owner_user_id`) İzolasyon:** `memory.py` (`memories`, `memory_proposals`, `memory_playbooks`, Qdrant filtreleri), `assets.py`, `jobs.py`, `knowledge.py`, `agentic_core.py` (5 tablo), `autonomous_runner.py`, `agent_harness.py` (`a2a_tasks`), `multi_agent.py` ve `notifications.py` modüllerinde kiracı bazlı veri izolasyonu zorunlu hale getirildi.
- **HTTP Ara Katman Sırası ve Güvenilir Vekil (`main.py`, `rate_limiter.py`):** FastAPI LIFO sırası düzeltilerek hız sınırlayıcının (`distributed_rate_limit_middleware`) JWT doğrulamasından sonra çalışması sağlandı; `/api/plugins/licensing/` muafiyeti yalnızca okuma uçlarıyla daraltıldı; `X-Forwarded-For` başlığı `DEEPPANDA_TRUSTED_PROXIES` kontrolüne bağlandı.
- **Kod Çalıştırma Kum Havuzları (`agency_nexus.py`, `poc_lab.py`, `shopify_cj.py`, `self_evolution.py`, `multi_agent.py`, `mcp_bridge.py`, `windows_watchdog.py`, `venture_factory.py`):** Python AST dunder/yansıma engelleri, `-I` izole Python çalışma modu, temizlenmiş alt süreç ortam değişkenleri ve dinamik eklentilerin çekirdek 55 eklenti kimliğini ezmesini önleyen yükleme sırası uygulandı.
- **SSRF, Dosya Sistemi, SQL/Bellek DoS ve Ödeme Bütünlüğü:** DNS/IP küresel adres kontrolleri (`agent_harness.py`, `browser_inspection.py`, `notifications.py`, `shopify.py`, `shopify_cj.py`, `research.py`, `scada_studio.py`), Windows trailing dot/space/ADS/junction kontrolleri (`workspace.py`, `cleanup_engine.py`, `chat_attachments.py`), DuckDB `enable_external_access = false` ve SQLite `PRAGMA trusted_schema = OFF` + `set_progress_handler` sınırları (`sql_ast_analytics.py`, `database.py`), ödeme durumu ve tutar doğrulaması (`saas_platform.py`, `shopier.py`) tamamlandı.

### 2.3 Ön Yüz (`frontend/*` — 7 Dosya)
- `app.js` çok turlu sohbet oturum sıfırlanması (`preserveActive: true`), `pe-lab.js` ELF/Mach-O şema uyumu, `portal.js` `sessionStorage` JWT kalıcılığı ve `/api/health/startup` doğrulaması, harici bağlantı şema doğrulaması, `nginx.conf` `Content-Security-Policy` başlıkları ve `$remote_addr` hız sınırı anahtarı uygulandı; `tools.js` ile `desktop/tool_forms.json` (`43` grup, `280` form) senkronize edildi.

### 2.4 Masaüstü İstemcisi (`desktop/*` — 18 Dosya)
- Global `os.environ["GITHUB_TOKEN"]` mutasyonu kaldırılıp yalnızca resmi GitHub MCP sunucusuna kapsamlandırıldı (`page_mcp.py`, `chat_agent.py`); harici MCP araç yükleme ve çalıştırma onay kapıları eklendi.
- `gemini_cli.py` içinde `--model=` bayrak enjeksiyonu engeli ve Node.js SHA-256 bütünlük doğrulaması eklendi; `page_chat.py` ve `context.py` bağlantı şemaları `http/https` ile sınırlandırıldı; `windows_host.py` ve `windows_registry.py` içinde Windows 8.3 kısa ad ve `WOW6432Node` kontrolleri eklendi; `python_runner.py` WSL yol serileştirmesi düzeltildi.

### 2.5 Altyapı, Paketleme, İmzalama ve Bağımlılıklar (`deploy/*`, `packaging/*`, `tools/*`, Kök Betikler)
- `backend/Dockerfile` (`FROM python:3.12.16-slim-trixie`) ve `frontend/Dockerfile` (`FROM nginx:1.30.7-alpine3.24-slim`) sabit sürümlere çekildi; `backend/requirements.txt` ve `desktop/requirements.txt` güvenli sürüm alt sınırlarıyla güncellendi; Docker `api` ve `web` imajları yeniden derlenip doğrulandı.
- `deploy/docker-compose.prod.yml`, `deploy/Caddyfile`, `docker-compose.yml` (`db-manager` parola zorunluluğu, `freellmapi` sıkılaştırması) ve `packaging/offline/Build-OfflineBundle.ps1` (canlı `ai_data`/`qdrant_data`/`redis_data` sırlarının dışa aktarılmasının engellenmesi) güncellendi.
- Kök dizine [`Sign-Installer.ps1`](Sign-Installer.ps1) eklendi; [`Manage-SigningAndStartup.ps1`](packaging/windows/Manage-SigningAndStartup.ps1) hedef ikili keşfi düzeltildi; C# başlatıcılarda (`DeepPandaWebLauncher.cs`, `DeepPandaKeygenLauncher.cs`, `DeepPandaSetup.cs`) kilitlenme ve günlük dosyası yarış durumu giderildi; tüm `.exe` ikilileri yeniden derlenip imzalandı.
- Git indeksine geçmişte girmiş olan `_arsiv/_kurtarma-arsivi.zip` yerel dosya silinmeden `git rm --cached` ile takipten çıkarıldı.

---

## 3. Açık Konular ve Bilinen Sınırlamalar

1. **Ticari Kod İmzalama Sertifikası (Dış Gereksinim):** Tüm `.exe` dosyaları şu anda yerel geliştirici sertifikasıyla (`CN=DeepPanda Local Code Signing`, `8072E0FAD0210A9869E8DE501959A96CD88D16F2`) SHA-256 imzalıdır. Kamuya açık Windows dağıtımlarında SmartScreen güveni ve tam kök zincir geçerliliği (`Valid`) için kurumsal OV/EV sertifikası ve zaman damgası sunucusu ile `.\Sign-Installer.ps1 -CertificateThumbprint <THUMBPRINT> -TimestampServer http://timestamp.digicert.com` çalıştırılmalıdır.
2. **Dolaylı `frida -> minimatch` Kaydı (`tools/package.json`):** `rea-agents` `6.10.1` sürümüne yükseltilerek `HIGH`/`CRITICAL` açıklar sıfırlanmıştır; kalan 3 `moderate` kayıt `frida` derleme zincirindeki üst paket güncellemesini beklemektedir.
3. **Qt `offscreen` Yazı Tipi Ölçüm Testi (`1 skipped`):** `desktop/tests/test_settings_license_and_layout.py` içindeki gerçek piksel genişliği testi, başsız (`QT_QPA_PLATFORM=offscreen`) ortamda bilerek atlanır; etkileşimli Windows masaüstünde çalıştırılabilir.

---

## 4. v1.2.5 ile Tamamlanan Yol Haritası Maddeleri ve Gelecek Öneriler

### Tamamlanan `v1.2.5` Mühendislik Teslimatları
1. **GitHub Actions CI/CD, Dependabot ve Otomatik Release Hattı:** [`.github/workflows/ci.yml`](.github/workflows/ci.yml) (tam depo `ruff`, `bandit -lll`, `pip-audit`, `hadolint`, `git_guard.py --check-repo`, Playwright Chromium + Qt testleri), [`.github/dependabot.yml`](.github/dependabot.yml) ve Windows kurucu üreten [`.github/workflows/release.yml`](.github/workflows/release.yml) devreye alındı.
2. **Yerel `pre-commit` Koruma Kancası (`tools/git_guard.py`):** Gizli anahtar sızıntısı, `.env*` / özel anahtar dosyaları, `> 10 MiB` arşivler, Python AST / `__future__` / `plugins/__init__.py` hijyeni ve `ruff` denetimleri `.git/hooks/pre-commit` üzerine kuruldu.
3. **Şifreli `ai_data` Yedekleme & `CHANGELOG.md`:** SQLite çevrimiçi WAL kopyası + PBKDF2-HMAC-SHA256 + AES-256-GCM tabanlı [`tools/backup_ai_data.py`](tools/backup_ai_data.py), zamanlanmış görev betiği [`Register-EncryptedBackupTask.ps1`](packaging/windows/Register-EncryptedBackupTask.ps1) ve [`CHANGELOG.md`](CHANGELOG.md) eklendi.
4. **Playwright Canlı & Hermetik Tarayıcı E2E Paketi:** [`backend/tests/test_live_web_e2e.py`](backend/tests/test_live_web_e2e.py) ile Web Studio çok turlu sohbet, PE Lab statik ikili analiz ve SaaS/Lisans Portalı akışları uçtan uca doğrulandı.
5. **Kurulu Masaüstü Kopyası Yükseltmesi:** `%LOCALAPPDATA%\Programs\DeepPanda` kurulumu imzalı `DeepPanda-Setup.exe /quiet` ile `v1.2.5` sürümüne yükseltildi.

### Gelecek Öneriler
1. **Bulut HSM / Azure Trusted Signing Entegrasyonu:** GitHub Secrets içine kurumsal PFX (`WINDOWS_SIGN_PFX_BASE64`, `WINDOWS_SIGN_PFX_PASSWORD`) veya Azure Trusted Signing tanımlanarak `release.yml` çıktılarının doğrudan ticari EV sertifikasıyla imzalanması.
2. **SHA-256 Özetli Kilit Dosyaları (`pip-compile --generate-hashes`):** Üretim Docker derlemelerinde deterministik alt paket özet doğrulaması.

---

## 5. `v1.3.0` – `v1.7.4` Sovereign Cortex, Endüstriyel SCADA, Microsoft Store ve Çok Turlu `.exe` Teslimat Denetimi

| Sürüm / Alan | Doğrulanmış Mühendislik Çıktısı | Kanıt / Durum |
| :--- | :--- | :--- |
| **`v1.7.0` — `506.01M` Sovereign 500M Native Beyin** | `DeepPandaBrainCore` (`28L`, `d_model=1280`, `20Q:4KV` GQA, `RoPE`, `SwiGLU`, `KahanBF16AdamW`, `985.2 MB` `BF16`) ve **61 kilitli eklenti (`474` eylem)** için `1.898` örnekli `deeppanda_omniscient_dataset.py` tamamlandı | `8/8` (`%100`) dolaylı `scada_studio` & `windows_watchdog` `<TOOL_EXEC>` doğrulaması |
| **`v1.7.1` — İzole Rüya Alt-Beyni (`13.77M`) & Kilitler** | Boşta rüya evrimi (`IdleDreamEvolver`) `DreamSubcortexManager` (`13.77M` Hipokampus) karantinasına alındı; `506.01M` Ana Çekirdek 5 görevlik sınav (`>= %80`) ve otomatik öğretmenlik (`mentor_subcortex`) uygular; `save_brain_bundle()` içine **Anti-Downgrade** + **Anti-Regression** kilitleri eklendi | `5/5` (`%100`) alt-beyin sorgu geçeri; `/api/health/startup` `7/7` (`ok`) |
| **`v1.7.2`–`v1.7.4` — 256-Grup Ajan & İlk Tekte `.exe` Teslimatı** | `ChatAgent` grup sınırı sayfalama ile `64` → `256` gruba çıkarıldı; `"sen yap"` açık onay taşıması, zorunlu `<TOOL_CALL_DIRECT>` / `<TOOL_EXEC_VERIFIED>` kapısı, özel `deliver_path` klasör/dosya `.exe` teslimatı ve `project_create` AST ön-korumaları eklendi | Canlı uçtan uca tek geçişte `project_create` → `project_environment` (`pygame==2.6.1`) → `project_test` → `project_package` (`--self-test` çıkış `0`, SHA-256 doğrulandı) |
| **Microsoft Store (`.msix`) & WinGet Hattı** | `packaging/microsoft-store/Build-MicrosoftStorePackage.ps1` ile özel anahtar sızıntı denetimli `DeepPanda-Store-PartnerCenter.msix` ve `winget-pkgs` `1.6.0` manifestleri üretildi | Microsoft Partner Center (`Store ID: 9ND83RZ2W84R`) sertifikasyon sürecinde |

---

## 6. 12 Aralık 2026 — `F:` Model Envanteri, Performans/RAG Optimizasyonu ve Tam Denetim Kaydı

### 6.1 `F:` Diskindeki Model İncelemesi, Kullanılabilirlik ve Temizlik
- **Ollama Deposu (`50.27 GB`, `13` manifest, `48` blob, `0` yetim blob):** Tüm `13` model (`nomic-embed-text:latest` `768-D`, `qwen2.5-coder:1.5b/3b/7b/14b/32b`, `qwen2.5-fast:7b`, `qwen2.5-rag-coder:7b`, `qwen2.5-tool-agent:7b`, `deepseek-coder:6.7b`, `gemma:7b`, `deepseek-r1:8b`, `qwen2.5vl:3b`) canlı `/api/generate` ve `/api/embeddings` ile test edildi ve `HTTP 200` döndü.
- **Yerel GGUF & Özel Modeller (`F:\DeepPanda Agentic Al\models\`):**
  - `Qwen3.5-35B-A3B-Q4_K_M.gguf` (`20.5 GB`): `llama-cli` ile `10.9 t/s` üretim hızıyla çalışır durumda doğrulandı; eksik olduğu `ktransformers_bridge.py` (`MOE_CATALOG`) içine `"qwen3.5-35b-a3b"` profili olarak eklendi.
  - `piper-voices` (`0.06 GB`), `tiny-sd` (`0.99 GB`), `text-to-video-ms-1.7b` (`3.42 GB`): `local_models.py` varlıkları korundu (`media.status` şu an `.venv` içinde `diffusers_installed=false` bildirmektedir).
- **Kaldırılan Eski/Gereksiz Artıklar ve Liste Eşitlemesi:**
  - `data/native_brain/backups/pre_autonomous_erp_qdrant` (`1.08 GB` eski eğitim yedeği) ve `_tmp/temp` eski geçici klasörleri silindi.
  - `model-area-priorities.json` hem kök dizinde hem `data/model-area-priorities.json` yolunda eşitlendi; diskte olmayan hayalet `qwen3.8:latest` / `qwen3.6:latest` kayıtları çıkarılıp kurulu çalışan tüm modeller (`14b`, `32b`, `deepseek-r1:8b`, `1.5b`, `3b`, `qwen2.5vl:3b` dahil) eklendi.
- **Sovereign Cortex + Qdrant Eğitim ve İndeks Güncellemesi:**
  - Masaüstündeki 3 PDF (`Elevate_Learning_Architecture_Summary_EN.pdf`, `Store_Locator_Project_Email_EN.pdf`, `Phishing_Awareness_Quick_Training_EN.pdf`) Markdown'a dönüştürülüp Intel iGPU ONNX uzayında Qdrant'a (`170` vektör / `25` doküman), Sovereign korpusuna (`41` kayıt) ve LoRA SFT'ye (`20` kayıt) işlendi; `506M` (`val_loss=0.009279`) ve `DreamSubcortex` (`val_loss=0.001482`, `12/12` sınav geçeri) GPU'da eğitilip masaüstündeki kopyalar silindi.

### 6.2 Yapay Zekâ Karar, RAG, Watchdog ve Sohbet Akışı İyileştirmeleri
1. **Kalıcı GPU İşçi Daemon (`native_brain_core.py` + `deeppanda_native_brain.py`):** `.venv` içinden her `infer` çağrısında `1.03 GB` checkpoint'i yeniden CUDA'ya yükleyen soğuk alt süreç (`15.21s`/çağrı) yerine kalıcı `--worker-action daemon` köprüsü eklendi. İkinci ve sonraki çağrılar **`0.43s`** seviyesine indi (`35x` hızlanma); tam `pytest` süresi `302.82s` → **`224.98s`**'e düştü.
2. **Sovereign RAG + Qdrant Bağlantısı ve Hatalı Araç Gaspı Düzeltmesi (`main.py`):**
   - `/api/chat` Sovereign RAG katmanına `search_qdrant_engineering_kb` bağlandı (`170` vektörlük KB canlı sohbete açıldı) ve `data/code_graph.json` (`codegraph.build`) derlendi.
   - Bilgi/mimari sorularının spekülatif `TOOL_CALL` (`iac_shield.status`) tarafından gasp edilmesi engellendi.
3. **Ollama Akış & Düşünme İlerlemesi (`ollama.py`):** `deepseek-r1:8b` gibi düşünme zincirli modellerde yanıt öncesi uzun sessiz beklemeyi gidermek için 1.5s hız sınırlı `progress("thinking", ...)` olayı eklendi.
4. **Doğrulama Sonucu (`2026-12-12`):** `ruff check` **0 hata** · `git_guard.py --check-repo` **`504` dosya OK** · `pytest backend\tests desktop\tests` **`944 passed, 2 skipped, 1640 subtests passed` (`224.98s`)** · Canlı `/api/chat`, `/api/chat/stream` (`2.14s`), `windows_watchdog`, `workspace`, `memory`, `documents` ve `qdrant_kb` doğrulandı.

### 6.3 Sonraki Yapılacaklar Listesi (TODO)
- [ ] **Git Commit / Push ve Dağıtım:** Yapılan performans, RAG ve model katalog iyileştirmelerini (`backend/app/native_brain_core.py`, `backend/app/plugins/deeppanda_native_brain.py`, `backend/app/main.py`, `backend/app/plugins/ollama.py`, `backend/app/plugins/ktransformers_bridge.py`, `model-area-priorities.json`, `PROJECT_AUDIT_LOG.md`) gözden geçirip GitHub `main` dalına push'lamak ve istenirse yeni sürüm `.exe`/Store paketini derlemek.
- [ ] **Yerel Görsel/Video/STT Bağımlılıkları (İsteğe Bağlı):** `tiny-sd` (`0.99 GB`), `text-to-video-ms-1.7b` (`3.42 GB`) ve `piper-voices` modellerini aktif kullanmak için `requirements-local-ai.txt` (`diffusers`, `piper-tts`, `faster-whisper`) kurulumunu yapmak (kullanılmayacaksa ~`4.4 GB` disk alanı için `tiny-sd` + `text-to-video-ms-1.7b` kaldırılabilir).
- [ ] **Canlı Model Puanlaması (`live_model_arena` / `model_eval`):** `qwen2.5-coder:14b`, `32b` ve `deepseek-r1:8b` modelleri için `data/model-live-scores.json` kıyaslamasını yenilemek.
- [ ] **`Ollama` & `llama.cpp` Çakışma Uyarısını Kaldırmak (İsteğe Bağlı):** Ollama günlüğünde görülen WinGet `ggml.llamacpp\ggml-base.dll` PATH uyarısını temizlemek için ortam sırası veya izole yol düzenlemek; istenirse `Qwen3.5-35B-A3B` için KTransformers/llama-server hızlı başlatma profili bağlamak.
- [ ] **`rag_badge` Önizleme Biçimi & `memory.db` Tohumlama:** `main.py` içinde `rag_badge` kısa başlık kırpmasını düzeltmek ve temel karar kartlarını yerel `memory.db` içine indekslemek.
- [ ] **`/compact` Hatırlatması:** Konuşma geçmişini küçültmek için sohbet girişine `/compact` komutunu uygulamak.
