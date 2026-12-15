# DeepPanda AI Next (`v2.1.9`) — Görev ve Detaylı Kontrol Planı

Bu doküman; **çeviri / RAG / çoklu görev akışının** düzeltilmesi, **`config.json` ve `runtime_state.json` ayrımının** netleştirilmesi, **dokümantasyon/sürüm tutarlılığının** sağlanması ve **Microsoft Partner Center + düşük maliyetli gelir adımlarının** DeepPanda AI Next (`v2.1.9`) gerçek dosya, port ve model yapısına göre takip edilmesi için hazırlanmıştır.

---

## 1. Yedekleme ve Kaynak Envanteri

### Gerçek Depo ve Dizin Yapısı
| Bileşen | Konum / URL | Not |
| :--- | :--- | :--- |
| **Özel Ana Kaynak Kod & Lisans (`VANA1`)** | `F:\DeepPanda Agentic Al` (`github.com/deeppandaa/DeepPanda-AI-Next`) | Backend, Qt Masaüstü, Web Studio, Kurulum & Store paketleme |
| **Vitrin, Dokümantasyon & Release Portalı** | `C:\Users\emre\.gemini\antigravity\scratch\deeppanda-pages-portal` (`github.com/deeppandaa/deeppandaa-DeepPanda-AI-Next-i-zel-yap-readme-`) | `README.md`, `README.tr.md`, `docs/benchmarks.json`, `v2.1.9` kurulum/SHA-256 varlıkları |
| **Yerel Beyin, QdrantKB & Telemetri** | `F:\DeepPanda Agentic Al\data\native_brain` (Master `506M` + `dream_subcortex` `22.72M` + `autonomous_erp_kb\qdrant_embedded`) | `.bak_pre_scrub` telemetri yedekleri alındı |
| **Yerel Kurulum (`C:\`) & Kalıcı Ayarlar** | `C:\Users\emre\AppData\Local\Programs\DeepPanda` · Kalıcı kullanıcı ayarları: `%LOCALAPPDATA%\DeepPanda` | Güncellemelerde `%LOCALAPPDATA%\DeepPanda` ayarları korunur |
| **PXE Saha Servis İstasyonu** | `F:\DeepPanda-PXE-Station` | `tools/hw_probe_export.py` + `.gitattributes` (LF/CRLF kuralı) |

### Yerel Servisler, Portlar ve Model Yönlendirme Sırası
| Servis / Sağlayıcı | Adres / Port | Rol & Öncelik |
| :--- | :--- | :--- |
| **DeepPanda Standalone Web Studio / API** | `127.0.0.1:8787` (çakışmada dinamik `8787–8837`) | Ana FastAPI + Sovereign Cortex (`deeppanda-sovereign`) |
| **DeepPanda Docker Web** | `127.0.0.1:8788` | Konteyner profili |
| **Ollama Yerel Model Sunucusu** | `127.0.0.1:11434` (`F:\DeepPanda Agentic Al\models\ollama`) | `qwen2.5-coder:7b` ve `13` yerel model |
| **Qdrant Vektör Veritabanı (Harici / Gömülü)** | `127.0.0.1:6333` (`autonomous_erp_kb\qdrant_embedded`) | `QdrantKB` (`768-D`) mühendislik bilgi tabanı |
| **FreeLLMAPI Yerel Köprüsü** | `127.0.0.1:3001/v1` | Opsiyonel yerel OpenAI uyumlu uç nokta |
| **Model Öncelik Sırası** | `deeppanda-sovereign` (`506M` + `22.72M`) → `gemini` (Öncelikli Danışman) → `qwen2.5-coder:7b` (Yedek) | `own_models_first` politikası (`ai_routing_policy.json`) |

### Görevler & Detaylı Kontrol Listesi
- [x] Çalışma dizinleri, kalıcı ayarlar (`%LOCALAPPDATA%\DeepPanda`), yerel vektör/telemetri yedekleri (`.bak_pre_scrub`) ve dokümantasyon depoları (`DeepPanda-AI-Next` vs `deeppanda-pages-portal`) ayrıştırıldı.
- [x] Yerel servislerin portları (`8787` / `8788` / `11434` / `6333` / `3001`), model öncelik sırası ve çakışma önleyici dinamik port araması (`8787–8837`) doğrulandı.
- [ ] Geri dönüş (`rollback`) için harici `.dpbak` / USB arşivi periyodik olarak yenilenmeye devam etmeli.

---

## 2. Çeviri, RAG ve Çoklu Görev Akışının Düzenlenmesi

### Görevler & Detaylı Kontrol Listesi
- [x] **Dil Kilidi:** `resolve_turn_language()` ve `build_turn_language_guard()` (`backend/app/persona.py`) ile açık dil yönergeleri (`İngilizce ver`, `Türkçe anlat`, vb.) ve üst bar dil rozeti (`#dp-lang-toggle` → `ui_language`) stil/geçmiş kurallarının önüne alındı.
- [x] **Çeviri İzolasyonu (`<ISOLATED_TRANSLATION>`):** `extract_translation_target_lang()` tespit edildiğinde `RAG` aramaları (`QdrantKB`, `memory`, `codegraph`), `DreamSubcortex`, araç zincirleri ve alt bilgi tamamen devre dışı bırakılıyor (`disable_rag_on_translation: true`).
- [x] **RAG Temizliği ve Sınırı:** `main.py` `_clean_rag_chunk()` ile `max_chunks=2`, `min_score=0.044`, kontrol karakteri/kırpılmış önek (`astAPI**`) ve `is_incoherent_text()` filtresi uygulandı.
- [x] **Çoklu Görev & İş Yükü Yöneticisi (`cpu_light` vs `gpu_token` vs `ram_offload`):** `detect_sovereign_autonomous_tool_plan()` sohbetten `watch`/`dos`/`rag` araçlarını otonom doldurup paralel çalıştırarak tek dosya (`workspace_out/<trace_id>/<slug>.md`) üretiyor; CPU işleri `cpu_light` şeridinde kalıyor ve `DreamSubcortex` `14/14` (`pass_rate: 1.0`) prob sınavını geçiyor.

---

## 3. `config.json` ve `runtime_state.json` Yapılandırması

### Görevler & Detaylı Kontrol Listesi
- [x] Kalıcı ayarlar (`server`, `localization`, `models`, `rag`) `%LOCALAPPDATA%\DeepPanda\config.json` (`load_persistent_config()` / `config_file_path()`) içinde ayrıştırıldı (`ai_routing_policy.json`, `models_location.json`, `native_brain_location.json`, `cloud-providers.json` ile uyumlu).
- [x] Anlık çalışma durumu (`session_id`, `service_status`, `active_model`, `active_language`, `multi_task`, `last_error`, `updated_at`) `%LOCALAPPDATA%\DeepPanda\runtime_state.json` (`update_runtime_state()` / `runtime_state_file_path()`) içinde tutuldu.
- [x] Uygulama başlangıcında (`FastAPI lifespan`) `reset_runtime_state()` çağrılarak önceki takılı görev veya hata durumları otomatik `idle` / `null` durumuna çekiliyor.

### Gerçek Uygulama `config.json` (`%LOCALAPPDATA%\DeepPanda\config.json`)
```json
{
  "version": "2.1.9",
  "server": {
    "host": "127.0.0.1",
    "port": 8787,
    "request_timeout_sec": 120,
    "advisor_timeout_sec": 14.0
  },
  "localization": {
    "default_language": "tr",
    "enforce_requested_language": true,
    "disable_rag_on_translation": true
  },
  "models": {
    "primary": "deeppanda-sovereign",
    "priority_advisor": "gemini",
    "fallback_order": ["gemini", "qwen2.5-coder:7b"],
    "routing_mode": "own_models_first"
  },
  "rag": {
    "enabled": true,
    "collection": "QdrantKB",
    "max_chunks": 2,
    "min_score": 0.044,
    "sanitize_noisy_chunks": true
  }
}
```

### Gerçek Uygulama `runtime_state.json` (`%LOCALAPPDATA%\DeepPanda\runtime_state.json`)
```json
{
  "session_id": null,
  "service_status": "idle",
  "active_model": null,
  "active_language": "tr",
  "multi_task": {
    "total_steps": 0,
    "completed_steps": 0,
    "current_step": null
  },
  "last_error": null,
  "updated_at": null
}
```

---

## 4. Dokümantasyon ve Sürüm Senkronizasyonu

### Görevler & Detaylı Kontrol Listesi
- [x] Backend FastAPI sürüm etiketi (`main.py` → `version=APP_VERSION`, `"2.1.9"`) ile `persona.py` (`APP_VERSION = "2.1.9"`) ve tüm masaüstü/paketleyici dosyaları eşitlendi.
- [x] Portal `README.md` ve `README.tr.md` üst başlık, indirme çağrısı, benchmark ve mimari diyagramları `v2.1.9` ile hizalandı; kurulum SHA-256 özeti (`docs/benchmarks.json` + README) eşitlendi.
- [x] Yaygın sorunlar (port çakışması `8787–8837`, harici diskte Ollama yeniden bağlama, `8 GB` VRAM / RAM-offload sınırı, yükseltmelerde `%LOCALAPPDATA%\DeepPanda` ayarlarının korunması) için **Troubleshooting / Sorun Giderme** bölümü eklendi.

---

## 5. Microsoft Partner Center ve Düşük Maliyetli İlerleme Kontrolü

### Görevler & Detaylı Kontrol Listesi
- [x] Ödeme profili (`Yeni Profil 1`, **Türkiye İş Bankası A.Ş.** sonu `4778` USD hesabı, Elektronik Banka Transferi) tanımlı durumdadır.
- [x] **Microsoft Partner Center** vergi ve ödeme profili (`Türkiye` · Satıcı ID: **`97805980`** · Mağaza ID: **`9ND83RZ2W84R`**) onaylandı (`Complete` / `Authorized`; `DeepPanda AI` `In Microsoft Store`); ileride TIN oluşursa anlaşma (Treaty) durumu yeniden değerlendirilecek.
- [ ] Gelir düşük veya düzensizken erken şirket / yüksek sabit maliyet açılmayacak; mevcut `4a` sigortalılık durumu ve gelir sürekliliği izlenecek.
- [ ] Hesaba ödeme düştüğünde tarih, tutar, kur/kesinti ve banka dekontları düzenli arşivlenecek; gelir süreklilik kazanırsa faaliyet kapsamı (yazılım/uygulama satışı vs. sosyal içerik) ile istisna/mükellefiyet yapısı bir mali müşavirle netleştirilecek.
