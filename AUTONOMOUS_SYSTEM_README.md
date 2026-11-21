# DeepPanda Otonom Görev Yürütme Sistemi

## 🎯 Genel Bakış

**Tamamen Otonom AI Sistemi** - Kullanıcı bir görev başlatır, sistem tamamıyla kendi başına adım adım çalıştırır.

### Sistem Özellikleri

✅ **Otonom Yürütme**: Onaylanmış görev planlarını hiç insan müdahalesi olmadan tamamla
✅ **Web + Qt Arayüzü**: Her iki interface'de de gerçek zamanlı ilerleme izlemesi
✅ **Docker Entegrasyonu**: Konteyner'lar arasında state paylaşımı ve persistence
✅ **Multi-Agent Support**: Qwen/Ollama modeli ile paralel işlemler
✅ **İnsan Onayı Gate'i**: Kritik işlemler (git commit, dosya silme) için approval mekanizması
✅ **Hata Yönetimi**: İşlem başarısızlığında otomatik rollback ve raporlama

---

## 🏗️ Mimari

```
┌─────────────────────────────────────┐
│   Frontend (Web + Qt Desktop)       │
│  - Task Management UI               │
│  - "Otonom Çalıştır" Butonu         │
│  - Real-time Progress Monitor       │
└──────────────┬──────────────────────┘
               │
┌──────────────▼──────────────────────┐
│   Backend REST API                  │
│  - POST /api/plugins/autonomous_runner/actions/run     │
│  - POST /api/plugins/autonomous_runner/actions/status  │
│  - POST /api/plugins/autonomous_runner/actions/cancel  │
└──────────────┬──────────────────────┘
               │
┌──────────────▼──────────────────────┐
│   Autonomous Runner Plugin          │
│  ├─ _validate_and_start_run()       │
│  ├─ _execute_task()                 │
│  ├─ _execute_step()                 │
│  ├─ _status()                       │
│  └─ _cancel()                       │
└──────────────┬──────────────────────┘
               │
┌──────────────▼──────────────────────┐
│   Multi-Agent Orchestrator          │
│  ├─ MultiAgent (5-stage pipeline)   │
│  ├─ Atomic JSON runner persistence  │
│  └─ Task Persistence Layer          │
└──────────────┬──────────────────────┘
               │
┌──────────────▼──────────────────────┐
│   Execution & State Persistence     │
│  ├─ /data/autonomous_runners/*      │
│  ├─ /data/shared/tasks/*            │
│  └─ ai_data named volume            │
└─────────────────────────────────────┘
```

---

## 📁 Dosya Yapısı

### Backend

```
backend/app/plugins/
├── autonomous_runner.py       # Ana plugin (async invoke wrapper)
├── docker_volume_manager.py   # Güvenli shared-volume yardımcıları / test kapsamı
├── tasks.py                   # Task management & approval
├── multi_agent.py             # Multi-agent orchestrator
└── gateway.py                 # Plugin gateway

backend/tests/
├── test_autonomous_runner.py  # Unit tests (3+ senkron test)
└── conftest.py                # Test configuration
```

### Frontend

```
frontend/
├── app.js                     # Web task manager UI
└── tools.js                   # Tool renderer (form specs)

desktop/
├── autonomous_runner_widget.py  # Qt progress panel
├── app.py                       # Qt main app
└── forms.py                     # Unified form spec (web+Qt)
```

### Docker

```
docker-compose.yml
├── api service
│   ├── volumes: /data (container), F:/DeepPanda-Docker-Data/main (host)
│   ├── AI_DATA_DIR=/data
│   └── depends_on: ollama, redis, qdrant, freellmapi
└── db-manager, web (optional profiles)
```

---

## 🚀 Hızlı Başlangıç

### 1. Backend Setup

```bash
cd backend
python -m pytest tests/test_autonomous_runner.py -v
# Expected: 3 passed
```

### 2. Docker Setup

```bash
cd F:\DeepPanda Agentic Al

# .env'de kontrol edin:
# AI_DATA_DIR=/data

# Başlat
docker compose up -d api ollama redis qdrant freellmapi

# Health check
docker compose ps
```

### 3. Web UI Test

```bash
# API'ye connect et
curl -s http://localhost:8787/api/health | jq .

# Task create et (gövde {"payload": {...}} biçiminde olmalı)
curl -X POST http://localhost:8787/api/plugins/tasks/actions/create \
  -H "Content-Type: application/json" \
  -d '{"payload":{"request":"Test","intent":"testing","steps":["Adım 1"]}}'

# Görevi onayla, sonra otonom çalıştır
curl -X POST http://localhost:8787/api/plugins/tasks/actions/approve \
  -H "Content-Type: application/json" \
  -d '{"payload":{"task_id":"<task_id>","approved":true}}'
curl -X POST http://localhost:8787/api/plugins/autonomous_runner/actions/run \
  -H "Content-Type: application/json" \
  -d '{"payload":{"task_id":"<task_id>","approved":true}}'

# Status izle
curl -s -X POST http://localhost:8787/api/plugins/autonomous_runner/actions/status \
  -H "Content-Type: application/json" \
  -d '{"payload":{"runner_id":"<runner_id>"}}' | jq .
```

### 4. Qt Desktop Test

```bash
# Python ortamını activate et
.venv\Scripts\activate  # Windows

# Desktop uygulamasını başlat
python desktop/app.py

# Not: Görev formunda "run" başarılı olunca AutonomousRunnerWidget otomatik açılır
# ve status'u izler. Qt formunda dosya yazma (workspace_edits) ve test_command
# alanı YOKTUR; bu alanlar yalnızca web panelinden (Görev detayı > Otonom çalıştırma)
# veya doğrudan API çağrısıyla gönderilebilir.
```

---

## 💾 State Persistence (Docker Integration)

### Directory Structure

```
/data (container) ←→ Docker Desktop `ai_data` named volume
├── autonomous_runners/
│   ├── <runner_id>.json    # Runner state snapshot
│   ├── <runner_id>.json    # ...
│   └── ...
├── shared/
│   ├── tasks/              # Task state
│   ├── results/            # Step results
│   └── approvals/          # Approval logs
└── skills/
    └── (user-defined skills)
```

### Features

- **Crash Recovery**: Container yeniden başlatılsa, `autonomous_runners/*.json`'den state restore edilir
- **Multi-Container**: Web ve API container'ları aynı `/data`'yı görebilir
- **Host Entegrasyonu**: Docker Desktop veri kökü `F:\DeepPanda-Docker-Data` olarak yapılandırıldığında volume'ler bu disk alanında kalır. Doğrudan dosya erişimi için Docker volume, yedek veya `db-manager` kullanılır.

---

## 🔄 Workflow: Görev Başlat → Otonom Çalıştır → İzle

### Step 1: Görev Oluştur

```
User: "Python test coverage arttır"
    ↓
Task Form: Request + Intent + Steps
    ↓
Task Created: task_id = "abc123"
Status: "pending" (approval required)
```

### Step 2: Görev Planını Onayla

```
User: Form'da her adım detaylarını görüp "Onay"
    ↓
Task Status: "approved"
Now ready for autonomous execution
```

### Step 3: Otonom Çalıştır

```
User: "Otonom Çalıştır" butonu
    ↓
invoke("autonomous_runner", "run", {
  "task_id": "abc123",
  "approved": true,
  "model": "qwen2.5-coder:7b"
})
    ↓
Response: {
  "runner_id": "xyz789",
  "status": "queued",
  "progress": 0
}
```

### Step 4: Real-time İzle

**Web UI**: 1 saniyelik durum polling'i ile canlı güncellemeler
```
runner_id: xyz789
status: running → progress: 25% → current_step: 1/4
status: running → progress: 50% → current_step: 2/4
status: running → progress: 75% → current_step: 3/4
status: completed → progress: 100% → results: [...]
```

**Qt Desktop**: AutonomousRunnerWidget polling
```
┌─────────────────────────────────────┐
│ Otonom Çalıştırma: xyz789...        │
├─────────────────────────────────────┤
│ ████████████░░░░░░░░░░░░░░░░ 75%    │
│ ▶️ Çalışıyor | Adım: 3/4            │
├─────────────────────────────────────┤
│ [Adım 1] File oluştur               │
│   Model: qwen2.5-coder:7b           │
│   Sonuç: Created test_utils.py      │
│                                      │
│ [Adım 2] Test yaz                   │
│   Model: qwen2.5-coder:7b           │
│   Sonuç: Added 15 test cases        │
│                                      │
│ [Adım 3] Coverage raporu (ÇALIŞIYOR)│
├─────────────────────────────────────┤
│ [İptal Et] [Yenile] [Kapat]         │
└─────────────────────────────────────┘
```

### Step 5: Tamamlanma & Doğrulama

```
Task Status: "completed"
Verification: "passed"
Results:
  - Step 1: ✅ File created
  - Step 2: ✅ Tests written
  - Step 3: ✅ Coverage 87% → 92%
  - Step 4: ✅ Commit prepared (pending approval)
```

---

## ⚙️ Configuration

### Environment Variables

```bash
# .env dosyasında

# Docker
AI_DATA_DIR=/data

# Model
OLLAMA_MODEL=qwen2.5-coder:7b
DEEPPANDA_BRAIN_MODEL=  # Optional custom model

# API
API_HOST_PORT=8787      # http://localhost:8787
OLLAMA_HOST_PORT=11435  # Container'ın Ollama port'u
FREELLMAPI_HOST_PORT=3001
```

### Plugin Registration (backend/app/main.py)

```python
# Line ~280
plugin.register(
    AutonomousRunnerPlugin(
        gateway=gateway,
        tasks_plugin=tasks_plugin
    )
)

# Exception handlers (Line ~660)
except AutonomousRunnerApprovalRequired:
    return {"error": "Approval required"}, 403
except AutonomousRunnerProviderError:
    return {"error": "Execution failed"}, 500
```

---

## 📊 API Reference

### POST /api/plugins/autonomous_runner/actions/run

**Request:**
```json
{
  "task_id": "abc123",
  "approved": true,
  "model": "qwen2.5-coder:7b",
  "workspace_edits": [
    {"path": "agent_sandbox/hello.py", "content": "print('merhaba')\n"}
  ],
  "test_command": ["python", "-m", "py_compile", "agent_sandbox/hello.py"]
}
```

- `model`: isteğe bağlı.
- `workspace_edits`: isteğe bağlı, en fazla 10 dosya, dosya başına en fazla 20.000 karakter. Yol göreli olmalı ve `agent_sandbox/` ile başlamalıdır; `..` veya mutlak yol 422 hatası döner.
- `test_command`: argv listesi. `workspace_edits` verildiyse zorunludur. Yalnızca izinli komutlar çalışır (python, pytest, ruff, git, node, npm vb.), zaman sınırı 120 sn.

**Doğrulama kapısı**: `workspace_edits` içeren bir çalıştırmada son adım `test_command`'ı çalıştırır. Test geçmezse (veya hiç çalıştırılmazsa) runner `failed` olur ve `error` alanında "Doğrulama kapısı geçilemedi" yazar.

**Otomatik kod yazımı (`auto_code`)**: `"auto_code": true` ve `test_command` ile çalıştırıldığında yerel model (varsayılan `qwen2.5-coder:7b`, `ollama.chat` ile doğrudan, JSON modunda, en fazla 4096 çıktı tokenı) her adım için `{"files": [{"path": "agent_sandbox/...", "content": "..."}]}` JSON'u üretir. Çıktı token sınırında kesilirse yanıt geçersiz sayılır ve tekrar denenir. Dosyalar aynı sandbox kurallarıyla yazılır, ardından `test_command` çalışır. Test geçmezse test çıktısı modele geri verilir ve en fazla 3 deneme yapılır. Üç denemede de geçmezse runner `failed` olur. `auto_code` ile `workspace_edits` birlikte kullanılamaz. Model çıktısı JSON değilse o deneme tekrarlanır. Yerel 7B modeller JSON biçimini her zaman tutturamayabilir; bu yüzden doğrulama kapısı zorunludur.

**Güvenlik sınırı ve kalan risk**: Dosya yazımı yalnızca `agent_sandbox/` altında yapılır (mutlak yol, `..`, sembolik bağlantı ve `.env` reddedilir). `test_command` ise onaylı bir komuttur ve model yazımı kodu API konteynerinde çalıştırır. Bu komutların ortamı API anahtarlarını içermez (yalnızca PATH/TEMP gibi temel değişkenler aktarılır), ancak ağ ve dosya sistemi yalnızca çalışma alanıyla sınırlandırılmaz. Bu nedenle `test_command` için yalnızca güvendiğiniz komutları onaylayın.

**Manuel mod sınırı**: `workspace_edits` ile içerik istekte açıkça verilir; model yalnızca adım özetlerini üretir. Qt formunda şu an yalnızca çalıştırma ve izleme var; dosya düzenleme ve otomatik kod yazımı web arayüzünden yapılır.

**Response:**
```json
{
  "runner_id": "xyz789",
  "task_id": "abc123",
  "status": "queued",
  "progress": 0,
  "message": "Otonom çalıştırma kuyruğa alındı. Status sorgusuyla ilerlemeyi izle."
}
```

### POST /api/plugins/autonomous_runner/actions/status

**Request:**
```json
{
  "runner_id": "xyz789"
}
```

**Response:**
```json
{
  "runner_id": "xyz789",
  "task_id": "abc123",
  "status": "running",
  "progress": 75,
  "current_step": 3,
  "total_steps": 4,
  "results_count": 3,
  "results": [
    {"title": "...", "summary": "...", "model": "..."}
  ],
  "error": null
}
```

**Statuses**: `queued`, `running`, `completed`, `cancelled`, `failed`

### POST /api/plugins/autonomous_runner/actions/cancel

**Request:**
```json
{
  "runner_id": "xyz789"
}
```

**Response:**
```json
{
  "runner_id": "xyz789",
  "task_id": "abc123",
  "status": "cancelled"
}
```

---

## 🧪 Testing

### Unit Tests

```bash
cd "F:\DeepPanda Agentic Al"
$env:PYTHONPATH="F:\DeepPanda Agentic Al\backend;F:\DeepPanda Agentic Al"
python -m pytest backend/tests/test_autonomous_runner.py backend/tests/test_gateway.py -q
# Beklenen: 23 passed
```

### Integration Test (Manual)

1. Docker'ı başlat
2. Web UI'da görev oluştur
3. Otonom çalıştır
4. Web görev panelindeki canlı polling güncellemelerini izle
5. Qt Desktop'ta parallel progress panel'i açık tut
6. Tamamlanmayı doğrula

---

## 🛍️ Shopify Dropshipping Bridge

The Web tools panel and Qt `Gelişmiş araçlar > Shopify Dropshipping` group provide:

- Guided account/admin links, without attempting CAPTCHA, password, payment, or legal acceptance flows
- Private Admin API token storage in the API data volume
- Read-only shop, product, and order inspection
- Approval-gated product create/update and inventory synchronization
- Idempotent write requests through `X-Shopify-Idempotency-Key`
- Approval-gated webhook registration
- HMAC-validated, deduplicated webhook events for products, inventory, and orders
- Live 30-second Shopify status in Web and Qt

Required initial configuration:

```env
SHOPIFY_SHOP_DOMAIN=your-store.myshopify.com
SHOPIFY_ACCESS_TOKEN=shpat_...
SHOPIFY_WEBHOOK_SECRET=...
SHOPIFY_API_VERSION=2026-10
SHOPIFY_WEBHOOK_BASE_URL=https://public.example.com
```

The same values can be entered from the Web/Qt form instead. Tokens are never returned by status or onboarding actions. Product/inventory writes, webhook registration, and connection removal require explicit user approval. Account creation, payment setup, CAPTCHA, tax, shipping, policy, and legal acceptance stay human-controlled.

For a public webhook endpoint, proxy `POST /api/shopify/webhooks` over HTTPS to port `8787`. Shopify must send `X-Shopify-Hmac-Sha256`, `X-Shopify-Topic`, `X-Shopify-Webhook-Id`, and `X-Shopify-Shop-Domain`.

---

## 🐛 Troubleshooting

### "Görev bulunamadı" Hatası

**Sebep**: Task ID yanlış veya görev silinmiş

**Çözüm**:
```bash
# Mevcut görevleri listele
curl http://localhost:8787/api/tasks/list

# Görev oluştur ve ID'sini al
curl -X POST http://localhost:8787/api/tasks/create \
  -H "Content-Type: application/json" \
  -d '{"request":"Test","intent":"testing"}'
```

### "Onay Gerekli" Hatası

**Sebep**: Görev planı onaylanmamış

**Çözüm**:
```bash
# Görev planını onayla
curl -X POST http://localhost:8787/api/plugins/tasks/actions/approve \
  -H "Content-Type: application/json" \
  -d '{"payload":{"task_id":"abc123","approved":true}}'
```

### Docker Container Hata Veriyor

**Sebep**: Volume mount başarısız

**Çözüm**:
```bash
# Compose config'ini kontrol et
docker compose config | grep -A5 "volumes:"

# Volume'ü manual mount et (test)
docker run -v F:/DeepPanda-Docker-Data/main:/data -it ubuntu ls /data

# Yanlışsa mount path'ini .env'de düzelt
```

### Runner Durumu `failed` veya Takılı Kalıyor

**Sebep**: Bir adımda MultiAgent hatası oluştuysa runner `failed` olur ve `error` alanında nedeni yazılır. Süreç yeniden başlarsa devam eden runner'lar `failed` olarak işaretlenir (arka plan görevi süreç ölümünden sonra devam edemez).

**Çözüm**: `status` çağrısındaki `error` alanını oku; ardından görevi yeniden çalıştır.

```bash
curl -s -X POST http://localhost:8787/api/plugins/autonomous_runner/actions/status \
  -H "Content-Type: application/json" -d '{"payload":{"runner_id":"<runner_id>"}}'
```

---

## 📈 Performance Metrics

- **Görev Başlatma**: < 100ms (validation + runner spawning)
- **Status Polling**: 1s interval (configurable)
- **State Persistence**: < 50ms (JSON file write)
- **Multi-Agent Step**: 5-30s (LLM latency + plugin calls)
- **Full Task Execution**: 1-5 minutes (task complexity dependent)

---

## 🔐 Security Considerations

1. **Approval Gate**: Yalnızca onaylanmış görevler çalışabilir
2. **User Validation**: Request'ler user session'ından doğrulanır
3. **Output Sanitization**: Adım sonuçları sensitive data için filtrelenir
4. **Error Messages**: Stack trace'ler production'da maskelenmiş
5. **Docker Isolation**: Container'lar `read_only` root + capability drop ile çalışır

---

## 🚀 Deployment

### Production Checklist

- [x] `.env` dosyası setup'landı (`AI_DATA_DIR`, `OLLAMA_MODEL`)
- [x] Docker Compose health checks geçiyor
- [x] Backend/Desktop tests geçiyor
- [x] Qt Desktop + Web UI'da runner widget çalışıyor
- [x] `/data` volume'ü persistent `ai_data` named volume'a mount'lanmış
- [x] Approval flow kullanıcı arayüzleriyle bağlı
- [x] Monitoring & logging setup'landı
- [x] Windows EXE launcher ve checksum'lı setup installer'ı üretiliyor
- [ ] Üretimde Judge aktif edilecekse `GEMINI_API_KEY` ve `ENABLE_JUDGE_MODE=true` yapılandırılır

---

## 📝 License & Attribution

**DeepPanda Agentic AI** - Autonomous Task Runner
Co-authored by Copilot

---

## 📞 Support

**Issues & Questions:**
1. Backend logs: `docker logs deeppanda-ai-next-api`
2. State files: `deeppanda-ai-next_ai_data` Docker volume'ünün `/autonomous_runners/` dizini
3. Tests: `pytest tests/test_autonomous_runner.py -v -s`
4. Code: `backend/app/plugins/autonomous_runner.py`
