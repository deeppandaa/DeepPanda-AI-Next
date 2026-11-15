# Strict Action Contracts (Pydantic) ve Self-Correction Döngüsü

Bu doküman, plugin action'larının ve ajan mesajlarının neden katı (strict) Pydantic
sözleşmeleriyle doğrulandığını, hataların modele nasıl geri beslendiğini ve üçüncü
denemede danışma modelinin neden devreye girdiğini açıklar. Genel mimari için
[ARCHITECTURE.md](../../ARCHITECTURE.md) dosyasına bakın.

## Amaç

- Model yanlış tipte argüman, fazladan alan veya bozuk JSON gönderdiğinde işlemin
  yan etkisi çalışmadan önce yakalanmalı.
- Hata, modele anlaşılır bir geri bildirim olarak dönmeli; model düzeltip yeniden denemeli.
- Üç denemede çözülemeyen işler farklı bir modele (danışma modeli) yönlendirilmeli.

## Katman yapısı

| Bileşen | Dosya | Rol |
| --- | --- | --- |
| Sözleşme modelleri | `backend/app/plugins/action_contracts.py` | `ACTION_CONTRACTS` sözlüğü ve `validate_action_payload` |
| Gateway kancası | `backend/app/plugins/gateway.py` (`PluginGateway.invoke`) | Action varlığı kontrolünden sonra, dispatch'ten önce doğrulama |
| HTTP eşlemesi | `backend/app/main.py` | `PluginPayloadError` → HTTP 422, gövdede `exc.feedback()` |
| Otonom koşucu | `backend/app/plugins/autonomous_runner.py` | Kod dosyası çıktısı için strict model, geri besleme, danışma modeli |

Gateway'e giren her çağrı (HTTP ve plugin içi iç çağrılar) aynı doğrulamadan geçer.

## Strict kurallar

- `ConfigDict(strict=True, extra="forbid")`: tip dönüşümü yok (`"5"` → `5` kabul edilmez),
  bilinmeyen alan reddedilir.
- Union alanlarında Pydantic hata konumları iç içe gelir; testler yol önekine bakar.
- Desktop formlarının ürettiği şekil (`desktop/forms.py` `build_payload`) sözleşmelerle
  birebir eşleşir: tamsayılar `int`, `lines` `list[str]`, onay kutuları `bool`, boş
  isteğe bağlı alanlar hiç gönderilmez.

## Kapsam

Sözleşmeli action'lar (`ACTION_CONTRACTS`):

- Beş ilk dalga action'ı (commit `5189b8e`)
- `multi_agent run`, `task_assistant propose_change`, `ollama pull`, `ollama embed` (commit `53bb488`)

Kapsam dışı (bilinçli karar):

- `ollama chat`: çok sayıda isteğe bağlı anahtar var ve tüm kombinasyonlar sabitlenirse
  sözleşme gerçek kullanımdan uzaklaşır. Bu action şimdilik serbest bırakıldı.
- Yeni bir action eklendiğinde kural: ya bir sözleşme eklenir ya da kapsam dışı olarak
  bu listeye yazılır.

## Self-correction döngüsü

1. Model bir çıktı üretir (ör. kod dosyaları JSON'u).
2. Strict model doğrular. Hata varsa alan bazlı mesaj üretilir (`"<alan>: <neden>"`).
3. Hata, modele "şu argüman hatalı, şöyle olmalıydı, düzelterek tekrar dene" biçiminde
   geri gönderilir.
4. Ajan yeniden dener. Her deneme sonucu koşu kaydında tutulur.

Bu döngü hem halüsinasyonlu alanları hem tip uyumsuzluklarını azaltır. Doğrulama
geçtikten sonra yazma ve test adımları çalışır; yazma işlemleri sandbox sınırları içinde
kalır (bkz. ARCHITECTURE.md).

## Danışma modeli (consult routing)

- Üçüncü denemede (ve sonrasında) koşucu `AUTONOMOUS_CONSULT_MODELS` ortam değişkenine
  yönlendirilir. Varsayılan: `deepseek-coder:6.7b,gemma:7b`.
- Sonuç kaydında `consulted_model` alanı yer alır, böylece hangi modelin çözdüğü izlenir.

## Benchmark bağlamı

`agent_sandbox/bench_tests/` altındaki davranış testleri, varsayılan modelin seçiminde
kullanıldı (5 görev):

| Model | Sonuç |
| --- | --- |
| qwen2.5-coder:7b | 5/5 |
| deepseek-coder:6.7b | 5/5 |
| gemma:7b | 3/5 (bir Ollama HTTP 500 hatası dahil) |

Örneklem küçük olduğundan varsayılan model değiştirilmedi. Gemma'nın HTTP 500 hatası
sağlayıcı hatası olarak sayıldı, model hatası değil.

## Test kapsamı

- `backend/tests/test_action_contracts.py`: kabul/red durumları, fazladan alan, tip
  dönüşümü reddi, hata yol önekleri.
- `backend/tests/test_autonomous_runner.py`: strict kod dosyası modeli, geri besleme,
  üçüncü denemede danışma modeli.
- Desktop formlarının ürettiği payload'lar `desktop/tests/` altındaki testlerle korunur.

## Açık konular

- `projects/qt_expense_panel/test_app.py` içindeki test kaldırma ve dark-theme
  assertion değişikliği bu dokümanın kapsamında değildir; karar bekliyor.
- Backend konteynerinde testler çalıştırılmaz (çalışma alanı kökü test dışı kalıyor);
  testler ana makinedeki pytest ile koşulur.
