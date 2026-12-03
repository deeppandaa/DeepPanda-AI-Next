# Geliştirici Notları

## 3 Aralık 2026: Canlı Masaüstü Çoklu Dosya Ajan Testi ve Localhost Güvenlik Sıkılaştırması (`v1.2.7`)

### 1. Canlı Çalıştırma Sırasında Yakalanan 5 Gerçek Sorun ve Çözümleri
1. **7B Model Yer Tutucu Kullanıcı Adı Döngüsü (`C:\Users\YourUsername\Desktop\...`):** Yerel 7B model Windows kullanıcı adını bilmediğinde yer tutucu yol önerip `422` şema/üst klasör hatasına düşüyordu. `desktop/windows_host.py` içine `_normalize_user_folder_path()` eklendi ve `desktop/chat_agent.py` planlayıcı bağlamına gerçek `Path.home() / "Desktop"` ortam notu enjekte edildi.
2. **İkinci Adımda `directory_create` Tekrarı ve Erken `tool=null` Çıkışı:** Klasör açıldıktan sonra 7B model ilerleme çetelesi görmediğinde ya `directory_create` eylemini tekrarlıyor ya da 4 dosyadan 3'ünü yazıp erken çıkıyordu. `_tool_steps` içine `created_host_dirs`, `written_host_files` ve `missing_host_files` tamamlanma kapısı eklenerek 4 spesifik dosyanın (`sistem_ozeti.md`, `ayarlar.json`, `envanter.csv`, `dogrula.py`) tek turda eksiksiz oluşturulup çalıştırılması canlı doğrulandı.
3. **`WindowsHost.apply("file_write")` Dönüş Kanıtı Eksikliği:** `file_write` dönüş sözlüğüne kanonik `path` ve `bytes` alanları eklendi; özet aşamasında yazılmamış bir dosyanın yazılmış gibi raporlanması sistem istemiyle yasaklandı.
4. **`action_request` Üzerinde Yanlış `HTTP 502` Hatası:** Masaüstü eylem isteklerinde `intent_router` `requires_local_tools=True` döndürdüğünde sunucudaki salt-okunur 7 araç eşleşmediği için `tools_used == []` ile `502` oluşuyordu; `intent_router.py` ve `main.py` düzeltildi.
5. **Windows `WORKSPACE_ROOT` Varsayılanı:** `workspace.py` içinde Windows'ta tanımsız `WORKSPACE_ROOT` için `"/workspace"` yerine `REPO_ROOT` varsayılanı atandı.

### 2. Araştırılan ve Kapatılan Ek Güvenlik Açıkları
1. **Tarayıcıdan Localhost CSRF ve `/api/a2a` Simple-Request Sızıntısı (`backend/app/main.py`):** Zararlı bir dış web sayfasının kullanıcının tarayıcısından `http://127.0.0.1:8787` adresine çapraz kökenli `POST` göndermesini önlemek için `loopback_csrf_and_api_token_guard` eklendi (`Origin` doğrulaması → `403`, `/api/a2a` `Content-Type: application/json` zorunluluğu → `415`, isteğe bağlı sabit zamanlı `API_BEARER_TOKEN` → `401`).
2. **Windows Host Kalıcılık / Kısayol / IDE Kancası Koruması (`desktop/windows_host.py`):** `.git/hooks`, `.vscode/tasks.json`, `.cursor`, `.claude`, `PUBLIC` dizini ve `.lnk`, `.url`, `.scf`, `.hta`, `.scr`, `.pif`, `.cpl`, `.pth` uzantıları `WindowsHost._target()` içinde engellendi.

---

## 30 Kasım 2026: Sıfır Atlanan Dosya Derin Denetimi ve Güvenlik Sıkılaştırması (`v1.2.2`)

### 1. Kapsam ve Yöntem
- Depodaki **385 izlenen dosyanın tamamı** (`backend/app` 102 modül, `desktop` 35 modül, `frontend` 13 dosya, `tools` / `graphify` / `deploy` / `packaging` / kök betikler) tek bir dosya atlanmadan satır satır incelendi.
- Denetim sonucunda mimari, yetkilendirme, çok kiracılı izolasyon, kum havuzu (sandbox), SSRF, Windows dosya sistemi/kayıt defteri kuralları, bellek/CPU DoS sınırları, ön yüz durum yönetimi ve dağıtım katmanlarında toplam **108 yapılandırılmış bulgu** (`8 CRITICAL`, `43 HIGH`, `42 MEDIUM`, `15 LOW`) kayıt altına alınıp doğrulandı ve kapatıldı.

### 2. Mimari ve Güvenlik Dersleri (Geliştirici Notları)
1. **Ağ Geçidi İçi Yetkilendirme (`In-Gateway RBAC`):** Yetki kontrollerini yalnızca FastAPI HTTP ara katmanında (`main.py`) tutmak, eklentilerin birbirini `PluginGateway.invoke()` üzerinden çağırdığı ajan mimarilerinde (`agentic_core`, `autonomous_runner`, `agent_harness`) dolaylı yetki yükseltmesine (`confused deputy`) yol açar. `ADMIN_ONLY_PLUGINS`, `ADMIN_ONLY_ACTIONS` ve `DEEPPANDA_PUBLIC_WEB_MODE` kuralları doğrudan `PluginGateway.invoke()` içinde zorunlu kılındı.
   - *İnce Ayrıntı:* `MediaPlugin`, `ResearchPlugin` ve `ShopifyCjPlugin` arka plan işçileri kullanıcı `tenant_scope` bağlamında `jobs.claim/progress/complete/fail` çağırır. Bu nedenle bu iç işçi eylemleri HTTP katmanında yöneticiye kapatılırken, ağ geçidi içinde `owner_user_id == current_tenant_user_id()` sahiplik doğrulamasıyla korundu.
2. **Starlette/FastAPI LIFO Ara Katman Sırası:** `@app.middleware("http")` dekoratörleri son ekleneni ilk çalıştırır (`LIFO`). Hız sınırlayıcının (`distributed_rate_limit_middleware`) doğrulanmış `request.state.saas_user_id` kimliğini görebilmesi için `saas_jwt_enforcement` sonrasında değil, kod sırasıyla **öncesinde** tanımlanması gerekir; aksi halde hız sınırı her zaman anonim IP kovasına düşer. Ayrıca `X-Forwarded-For` başlığı yalnızca `DEEPPANDA_TRUSTED_PROXIES` eşleştiğinde ve Nginx tarafında `$remote_addr` ile ezildiğinde güvenilirdir.
3. **Windows Dosya Sistemi ve Kayıt Defteri Kanonikleştirme Tuzakları:**
   - Win32 API'leri yol bileşenlerinin sonundaki boşluk ve noktaları (`".env "`, `"data /shopier.json"`) sessizce kırpar ve 8.3 kısa adlarını (`PROGRA~1`, `ENV~1.PRO`) sembolik bağlantı olmadan çözümler. Bu nedenle tüm yol filtreleri hem ham girdi üzerinde hem de `_linked()` / `is_junction()` kontrolünden hemen sonra `.resolve()` edilmiş kanonik yol üzerinde tekrar çalıştırılmalıdır.
   - 64-bit Windows'ta `HKCU\Software\WOW6432Node\Classes` yolu `parts[1] == "classes"` kontrolünü atlayabilir; yazma denetimlerinde `wow6432node` segmenti açıkça engellendi.
4. **DuckDB ve SQLite Güvenlik Sıralaması:** DuckDB'de `SET enable_external_access = false` ifadesi `COPY (...) TO` veya kullanıcı sorgusundan *sonra* değil, bellek tabloları yüklendikten hemen *sonra* ve hata bastırılmadan çalıştırılmalıdır. SQLite salt-okunur sorgularında `timeout=5` yalnızca kilit bekleme süresidir; sonsuz özyinelemeli CTE (`WITH RECURSIVE`) sorgularına karşı `set_progress_handler` zaman sınırı ve `PRAGMA trusted_schema = OFF` şarttır.
5. **Süreç Ortamı (`os.environ`) Hijyeni:** Masaüstü istemcisinde veya CLI araçlarında `gh auth token` çıktısını global `os.environ["GITHUB_TOKEN"]` içine yazmak, başlatılan tüm üçüncü taraf stdio MCP sunucularına kimlik sızdırır. Kimlik bilgileri yalnızca doğrulanan hedef sunucunun kendi `env`/`headers` sözlüğüne kapsamlandırıldı; arka uç alt süreçlerinde (`mcp_bridge`, `multi_agent`, `windows_watchdog`, `venture_factory`) gizli anahtarlar ortamdan temizlendi.
6. **C# Başlatıcılarda Pipe Kilitlenmesi (`Deadlock`):** `RedirectStandardOutput = true` ve `RedirectStandardError = true` açıkken senkron `ReadToEnd()` çağrısı, alt süreç diğer akışta 4 KB tamponunu doldurduğunda kilitlenir. Tüm C# başlatıcılar (`DeepPandaLauncher`, `DeepPandaWebLauncher`, `DeepPandaKeygenLauncher`) asenkron `BeginOutputReadLine`/`BeginErrorReadLine` ve ters eğik çizgi güvenli `QuoteArg` yapısına geçirildi.
7. **Çevrimdışı Paketleme Sınırı:** `Build-OfflineBundle.ps1` yalnızca model ağırlıklarını (`ollama_data`) arşivlemeli; geliştirici makinesinin canlı `ai_data`, `qdrant_data` ve `redis_data` birimlerini (API anahtarları, lisanslar, oturumlar) asla taşınabilir pakete dahil etmemelidir.

### 3. Doğrulama Özeti (`v1.2.3`)
- **Python + Qt Testleri:** `842 passed, 1 skipped` (`1.209` alt test, 0 hata).
- **Node & MCP Testleri:** `16 passed, 0 failed`; 5 MCP sunucusu canlı protokol doğrulamasından geçti (`rea-agents` `6.10.1`).
- **Statik & Bağımlılık Taramaları:** Ruff (`F,E9,B`) **0 hata**, Bandit **0 HIGH** (`59.055` LOC), `pip-audit` **`.venv` (133 paket): 0 açık** ve **Docker `api` (104 paket): 0 açık**, `npm audit` **0 HIGH/CRITICAL**.
- **Konteyner ve İkili Doğrulama:** `backend/Dockerfile` (`python:3.12.16-slim-trixie`) ve `frontend/Dockerfile` (`nginx:1.30.7-alpine3.24-slim`) tam yama sürümlerine sabitlendi; `deeppanda-ai-next-api:latest` ve `deeppanda-ai-next-web:latest` yeniden derlenip `7/7` başlangıç sağlığı ve Nginx CSP başlıklarıyla doğrulandı; 5 Windows başlatıcısı/kurucusu (`DeepPanda-Setup.exe` dahil) yeniden derlenip imzalandı.
- **Depo Hijyeni:** `.gitignore` içinde olmasına rağmen geçmişte indekse eklenmiş `_arsiv/_kurtarma-arsivi.zip` (18 MB) `git rm --cached` ile Git takibinden çıkarıldı; `desktop/tool_forms.json` (`280` form) ve `graphify-out/graph.json` (`346` kaynak dosya, `5.243` sembol) güncellendi.

---

## 29 Kasım 2026: Tam denetim, güvenlik düzeltmeleri, v1.2.1

### Yapılanlar

- Tam test paketi: 842 geçti, 1 atlandı, 0 hata.
- Güvenlik düzeltmeleri: `windows_watchdog` (`shell=True` kaldırıldı), `yara_engine` (`eval` yerine AST), `research` ve `chat_attachments` (`defusedxml`). Ayrıntı: [SECURITY_SCAN_REPORT.md](../SECURITY_SCAN_REPORT.md).
- Test düzeltmeleri: karar kartı sayısı 13→14, pencere genişliği testi `offscreen` platformunda atlanır.
- Belgeler: `INSTALL.md` eklendi, README güncellendi.

### Olay: toplu otomatik düzeltme betiği

`fix_bandit_issues.py` `ROOT.rglob("*.py")` ile **bütün klasörü** (`.venv`, `.tools`, `runtimes`, `_arsiv` dahil) gezdi. 19.063 dosyanın başına, özyinelemeli (kendini çağıran) bir `safe_extract` yardımcısı ekledi. `from __future__` satırlarını dosya başından uzaklaştırdığı için testlerin tamamı toplanamaz hale geldi. Ayrıca `shell=True` ifadelerini sildi, `hashlib.sha1` yerine `sha256` yazdı.

**Dersler**

1. Regex ile toplu kod değiştirme yapılmaz. Bandit bulguları tek tek, bağlamıyla incelenerek düzeltilir.
2. Otomasyon yalnızca git ile takip edilen proje dizinlerinde çalışmalı (`backend/app`, `desktop`, `tools`, `graphify`). `.venv`, `.tools`, `runtimes` her zaman hariç tutulmalı.
3. Toplu işlemden önce `git status` temiz olmalı, sonra `git diff --stat` ile kapsam kontrol edilmeli.

**Onarım**

- Takipli dosyalar `git checkout HEAD` ile geri alındı.
- Takipsiz dosyalardan eklenen blok birebir silindi (log: `fix_bandit_issues.log`).
- `.venv`: `*.dist-info/RECORD` sha256 özetleriyle doğrulandı, değişen 20 dosyalık 14 paket yeniden kuruldu.
- Python 3.12.10 standart kütüphanesi sağlam bir kurulumla karşılaştırıldı, 4 dosya geri yüklendi.

### Kalan Operatör İşleri

| Konu | Durum / Not |
|---|---|
| Gerçek kod imzalama sertifikası | Yerel geliştirici sertifikası (`8072E0FAD0210A9869E8DE501959A96CD88D16F2`) aktif; SmartScreen güveni için kurumsal OV/EV sertifikası gerekir. |
| Docker imaj yenileme | Tamamlandı (`v1.2.3`): `deeppanda-ai-next-api:latest` (`python:3.12.16-slim-trixie`) ve `deeppanda-ai-next-web:latest` (`nginx:1.30.7-alpine3.24-slim`) yeniden derlenip canlı doğrulandı. |
| `frida -> minimatch` dolaylı uyarısı | `rea-agents@6.10.1` altındaki `frida` bağımlılığında 3 moderate kayıt üst paket güncellemesi beklemektedir (`HIGH`/`CRITICAL`: 0). |
| `offscreen` yerleşim testi | Gerçek Windows Segoe UI yazı tipi ölçümü gerektirdiğinden `offscreen` modda bilerek atlanır (`1 skipped`). |
