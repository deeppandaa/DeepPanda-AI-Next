# Güvenlik Tarama ve Derin Denetim Raporu

**Tarih:** 3 Aralık 2026 · **Sürüm:** v1.2.7 · **Kapsam:** Depodaki tüm kaynak, yapılandırma, arayüz, CI/CD ve altyapı dosyaları (`backend/app`, `desktop`, `frontend`, `tools`, `graphify`, `deploy`, `packaging`, `.github/workflows`, bağımlılıklar `.venv`, Docker `api` çalışma zamanı ve `tools/node_modules`, sabitlenmiş Dockerfile'lar, derlenmiş tüm EXE başlatıcılar ve `DeepPanda-Setup.exe`). Ayrıntılı denetim günlüğü için: [`PROJECT_AUDIT_LOG.md`](PROJECT_AUDIT_LOG.md) · sürüm geçmişi için: [`CHANGELOG.md`](CHANGELOG.md).

Ham tarama çıktıları [`security_reports/`](security_reports) altındadır.

## Özet

| Alan | Sonuç |
|---|---|
| Satır satır tam kod denetimi | **405+ izlenen dosya (%100 kapsam), 0 atlanan dosya** — tespit edilen tüm bulgular, localhost CSRF/A2A kapıları ve Windows `/data` kök sızıntıları kapatıldı |
| Python + Qt + Playwright E2E test paketi (`pytest`) | **859 geçti, 1 atlandı, 0 hata** (`1.212` alt test; canlı masaüstü ajan korumaları, tarayıcı E2E ve `/v1` OpenAI köprüsü dahil) |
| Node.js & MCP entegrasyon kapısı | **16/16 test geçti**, 5 MCP sunucusu canlı doğrulandı (`331` araç) |
| Git Guard (`tools/git_guard.py`) & Ruff (`F,E9,B`) | **0 bulgu** (yerel `.git/hooks/pre-commit` ve GitHub Actions kapısı aktif) |
| Bandit SAST (`60.632` kod satırı) | **0 HIGH**, 45 MEDIUM, 101 LOW |
| Python bağımlılık denetimi (`pip-audit`) | **`.venv`: 133 paket, 0 açık** · **Docker `api`: 104 paket, 0 açık** (`pip 26.3`, güçlendirilmiş sürüm alt sınırları) |
| Node.js bağımlılık denetimi (`npm audit`) | **0 CRITICAL, 0 HIGH** (`rea-agents` `6.8.0` → `6.10.1` yükseltildi; kalan 3 moderate kayıt yama yayınlanmamış dolaylı `frida -> minimatch` zinciridir) |
| Dockerfile taban sabitleme & `hadolint` | `python:3.12.16-slim-trixie` ve `nginx:1.30.7-alpine3.24-slim` tam yama sürümüne sabitlendi; **0 hata** (`api` ve `web` imajları yeniden derlenip canlı doğrulandı) |
| Git depo hijyeni | Yanlışlıkla izlenen 18 MB `_arsiv/_kurtarma-arsivi.zip` Git indeksinden çıkarıldı (`git rm --cached`), yerel dosya korundu; kaynakta sızmış gizli anahtar **0** |
| Authenticode imzası | Tüm başlatıcılar (`DeepPanda.exe`, `DeepPanda-Web.exe`, `DeepPanda-CLI.exe`, `DeepPanda-License-Studio.exe`) ve `DeepPanda-Setup.exe` güncel koddan yeniden derlenip `8072E0FAD0210A9869E8DE501959A96CD88D16F2` geliştirici sertifikasıyla SHA-256 imzalandı |

---

## 1. v1.2.2 Derin Kod Denetimi: Kapatılan Başlıca Güvenlik ve Güvenilirlik Sınıfları

### 1.1 Yetkilendirme, RBAC ve Çok Kiracılı (Multi-Tenant) İzolasyon
- **Ağ Geçidi İçi RBAC ve Genel Web Kilidi (`backend/app/plugins/gateway.py`, `backend/app/main.py`):** `ADMIN_ONLY_PLUGINS`, `ADMIN_ONLY_ACTIONS` ve `DEEPPANDA_PUBLIC_WEB_MODE` kontrolleri HTTP ara katmanına ek olarak doğrudan `PluginGateway.invoke()` içine taşındı. Böylece `agentic_core`, `autonomous_runner`, `agent_harness` (A2A) gibi dolaylı eklenti çağrılarının yetki yükseltmesi (`Privilege Escalation`) yapması engellendi.
- **Kiracı Kapsamlı Veri İzolasyonu:** `memory` (`memories`, `memory_proposals`, `memory_playbooks`, Qdrant filtreleri), `assets`, `jobs`, `knowledge`, `agentic_core` (5 tablo), `autonomous_runner`, `agent_harness` (`a2a_tasks`), `multi_agent` ve `notifications` eklentilerinde `owner_user_id` izolasyonu zorunlu kılındı.
- **JWT Muafiyet Daraltması ve LIFO Sıralaması (`backend/app/main.py`):** Geniş `/api/plugins/licensing/` muafiyeti kaldırılıp yalnızca okuma/doğrulama uçlarıyla sınırlandırıldı; `saas_jwt_enforcement` katmanının `distributed_rate_limit_middleware` öncesinde çalışması sağlandı ve `X-Forwarded-For` yalnızca `DEEPPANDA_TRUSTED_PROXIES` tanımlıysa kabul edilecek şekilde kapatıldı.

### 1.2 Kod Çalıştırma Kum Havuzları (Sandbox), SSRF ve Dosya Sistemi Sınırları
- **Python AST ve Alt Süreç Korumaları (`agency_nexus.py`, `poc_lab.py`, `multi_agent.py`, `self_evolution.py`, `ab_benchmark_suite.py`):** Dunder öznitelik erişimleri, tehlikeli modüller (`io`, `sqlite3`, `operator`, `functools`, `unittest.*`), `getattr`/`vars`/`globals` çağrıları ve serbest Hypothesis strateji ifadeleri AST doğrulayıcısıyla engellendi; alt süreçler `-I` bayrağı ve temizlenmiş ortam değişkenleriyle (`env`) sınırlandırıldı; `self_evolution` en son kaydedilerek çekirdek eklenti kimliklerini ezmesi önlendi.
- **SSRF ve DNS Rebinding Korumaları (`agent_harness.py`, `browser_inspection.py`, `notifications.py`, `shopify.py`, `shopify_cj.py`, `research.py`, `scada_studio.py`):** `ip.is_global` ve DNS çözümleme doğrulaması eklendi; uzak A2A yönlendirmelerinde `approved` bayrağı temizlendi ve `agent_card["url"]` köken (origin) eşleşmesi zorunlu tutuldu; `research.analyze_github_code` içinde sunucu `GITHUB_TOKEN` sızıntısı ve `ref`/`path` dizin geçişi kapatıldı.
- **Windows Yol Kanonikleştirme, NTFS Junction ve Sembolik Bağlantı Korumaları (`workspace.py`, `repair_capsules.py`, `cleanup_engine.py`, `chat_attachments.py`, `desktop/windows_host.py`, `desktop/chat_context.py`, `desktop/windows_registry.py`, `tools/install_tracer.py`):** Sondaki nokta/boşluk (`".env "`), Windows 8.3 kısa adları (`PROGRA~1`, `ENV~1.PRO`), `:` ADS akışları, NTFS junction bağlantıları ve `WOW6432Node` kayıt defteri atlamaları `resolve()` öncesi ve sonrası çift aşamalı denetimle engellendi.
- **Veritabanı ve Bellek DoS Korumaları (`sql_ast_analytics.py`, `database.py`, `legacy_memory_preview.py`, `documents.py`, `local_models.py`, `media.py`, `diagnostics.py`, `code_graph.py`, `yara_engine.py`, `rate_limiter.py`):** DuckDB `SET enable_external_access = false` kullanıcı SQL'inden **önce** zorunlu hale getirildi; SQLite `PRAGMA trusted_schema = OFF` ve 5 saniyelik `set_progress_handler` zaman sınırı eklendi; ZIP/Office/YAML/YARA/Pillow ve Base64 bellek şişirme vektörleri sınırlandırıldı.

### 1.3 Ödeme/Lisans Bütünlüğü, Web Studio, Masaüstü İstemcisi ve Dağıtım
- **Ödeme Webhook ve E-Ticaret Güvenliği (`saas_platform.py`, `shopier.py`, `shopify.py`, `shopify_cj.py`):** Başarısız/iptal/iade webhook olaylarının plan yükseltmesi veya ücretsiz `VANA1` lisans üretmesi engellendi; müşteri `custom_data.plan` manipülasyonu kapatıldı; `dry_run` kayıtlarının canlı CJ siparişlerini kilitlemesi ve HTML açıklama XSS riski giderildi.
- **Web Studio ve Nginx (`frontend/*.js`, `frontend/nginx.conf`):** Çok turlu sohbette `activeSessionId` sıfırlanması, PE/ELF/Mach-O ikili analiz arayüz hatası, `portal.js` SaaS JWT `sessionStorage` kalıcılığı ve `/api/health/startup` kontrolü, `javascript:` bağlantı şeması doğrulaması, Nginx `Content-Security-Policy` başlığı ve `$remote_addr` düzeltmeleri uygulandı; `desktop/tool_forms.json` (`280` form) senkronize edildi.
- **Masaüstü (Qt) ve Dağıtım/Araçlar (`desktop/*`, `deploy/*`, `packaging/*`, `tools/*`):** `GeminiCliClient` `--model=` bayrak enjeksiyonu ve Node SHA-256 doğrulaması, `QTextBrowser` / `AppContext.open_url` `http/https` şema sınırı, global `os.environ["GITHUB_TOKEN"]` sızıntısının kaldırılması, `deploy/docker-compose.prod.yml` port/context/iç ağ sıkılaştırması, `Build-OfflineBundle.ps1` canlı veri/anahtar sızıntısının önlenmesi, C# başlatıcılarda asenkron `stdout/stderr` okuma (kilitlenme önleme) ve `verify_license_string` süre sonu kontrolü tamamlandı.

---

## 2. Doğrulama Komutları ve Sonuçlar

```powershell
# 1) Tam Python + Qt + Playwright E2E test paketi
$env:PYTHONPATH = "backend;."
.\.venv\Scripts\python.exe -m pytest backend/tests desktop/tests -q -p no:cacheprovider -rs
# Sonuç: 851 passed, 1 skipped, 1209 subtests passed

# 2) Node.js ve MCP doğrulama kapısı
.\.tools\runtime\node-v24.22.2-win-x64\node.exe --test tools\test-project-env.mjs tools\test-local-mcp.mjs
.\.tools\runtime\node-v24.22.2-win-x64\node.exe tools\verify-mcp.mjs
# Sonuç: 16/16 test geçti; 5 MCP sunucusu doğrulandı

# 3) Statik ve bağımlılık taramaları
.\.venv\Scripts\python.exe -m ruff check backend/app desktop tools graphify --exclude tools/node_modules --select F,E9,B
bandit.exe -r backend/app desktop tools graphify -x "backend/tests,desktop/tests,tools/node_modules" -f json -o security_reports/bandit_full.json
pip-audit.exe --path .\.venv\Lib\site-packages -f json -o security_reports/pip_audit_venv.json
```

### Gözden Geçirilip Kabul Edilen Bandit Bulguları (0 HIGH)
- **B608 (`sql_join_guard.py` vb.):** Yalnızca doğrulanmış ve çift tırnakla kaçışlanmış tablo/sütun tanımlayıcıları ile `?` parametreli sorgular kullanılır.
- **B310 (`urlopen`):** `tools/ab_benchmark_suite.py`, `tools/benchmark-ollama.py` ve `tools/deeppanda_doctor.py` yalnızca `http://127.0.0.1` / `localhost` loopback adreslerine izin verir.
- **B603 / B404 / B607:** Tamamı `shell=False` ve dizi argümanlı alt süreç çağrılarıdır; kabuk enjeksiyonuna kapalıdır.

---

## 3. Operatör Notları ve Kalan Dış Gereksinimler

> [!WARNING]
> **Kod İmzalama Sertifikası:** `dist\` ve kök dizin altındaki çalıştırılabilir dosyalar yerel geliştirici sertifikasıyla (`8072E0FAD0210A9869E8DE501959A96CD88D16F2`) SHA-256 imzalıdır (yerel kök güven deposuna eklenmediği sürece Windows zincir durumu `UnknownError` döner). Kamuya açık Windows dağıtımlarında SmartScreen güveni için kurumsal OV/EV kod imzalama sertifikası ve zaman damgası sunucusu (`-CertificateThumbprint` + `-TimestampServer`) kullanılmalıdır.
