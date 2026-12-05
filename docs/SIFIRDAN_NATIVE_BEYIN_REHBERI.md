# DeepPanda Sovereign Cortex — Sıfırdan Yönetici Beyin, `DP-PureCode` Ekolü ve Öz-Evrim Rehberi (v1.4.0)

Bu kılavuz; DeepPanda'nın dış modellere bağımlı kalmadan yönetime geçen **sıfırdan eğitilmiş Transformer çekirdeğini (`DeepPandaBrainCore`)**, kendine özgü **`DP-PureCode`** kod yazma ekolünü, başka yapay zekaları izleyip öğrenen **Gölge Hasatçısını (`MultiAIShadowHarvester`)** ve kullanıcının çalışma ritmini anlayıp sonraki adımını tahmin eden **Alışkanlık Sensörünü (`WorkflowActivitySensor`)** açıklar.

---

## 1. Herkesten Farklı 5 Temel Yetenek

| Katman | Kod / Eylem | Nasıl Çalışır? |
| :--- | :--- | :--- |
| **1. Kendine Özgü Kod Yazma Ekolü (`DP-PureCode`)** | `purecode_transform` / `<TASK=PURECODE>` | Üretilen ve dış AI'lardan toplanan tüm Python modüllerini `# [DP:CONTRACT]` (`@dataclass(slots=True, frozen=True)`), `# [DP:CORE]` (`stdlib-first`, sıfır çıplak `except:`) ve `# [DP:SELFTEST]` (`--selftest` ile 50 ms'de kendi kendini doğrulama) mimarisine dönüştürür. |
| **2. Başka Yapay Zekaları İzleyip Öğrenen Gölge Hasatçı** | `observe_ai` & `/api/chat` arka plan kancası | DeepPanda'da çalışan Ollama, Claude, GPT, Gemini ve Hibrit Konsey yanıtlarını sessizce izler; çalışan kodları `DP-PureCode` ekolüne çevirip şaşkınlık (*surprise*) skoruyla `live_telemetry.jsonl` hafızasına katar. |
| **3. Çalışma Alışkanlığı İzleyici ve Tahmin Motoru** | `watch_workflow` & `predict_next` (`<TASK=PREDICT>`) | Açtığınız geliştirici araçlarını (`VS Code`, `PowerShell`, `DeepPanda`, `Git` — parola ve özel sekmeler filtrelenerek yalnızca yerel olarak) takip eder; ne yaptığınızı anlayıp bir sonraki adımınızı ve hazırlığı önceden tahmin eder. |
| **4. Yönetici Beyin Modu (`Executive Command`)** | `model="deeppanda-sovereign"` / `<TASK=EXECUTIVE>` | Sohbet ve `/v1` API katmanında yönetimi devralır: görevi doğrudan kendi çekirdeğiyle çözer, 8 mikro ajana devreder ya da dış modelleri alt-sensör olarak kullanıp öğrendiğini içselleştirir. |
| **5. Sürekli Öz-İzleme ve GPU Evrimi** | `self_reflection` & `evolve_now` | Kendi başarı oranını ve tahmin yanılma payını izler; biriken yeni deneyimlerle RTX GPU üzerinde *Experience Replay* eğitimi yaparak eski bildiklerini unutmadan güçlenir. |

---

## 2. Hızlı Kullanım

1. **Qt Kontrol Merkezi (`DeepPanda.exe`) › `⊞ Araçlar` › `Sıfırdan Native Beyin & 8 Mikro Ajan`:**
   - **Çalışma Alışkanlığı Tahmini:** `predict_next` veya `watch_workflow` (`start` / `snapshot`) formunu çalıştırın.
   - **Özgün `DP-PureCode` Dönüşümü & Üretimi:** `purecode_transform` ile herhangi bir kodu DeepPanda ekolüne çevirin veya `infer` (`task=PURECODE`) ile doğrudan üretin.
   - **Biriken Deneyimlerle Evrimleştirme:** Farklı yapay zekalarla çalıştıktan sonra `self_reflection` ile toplanan dersleri görün ve `evolve_now` ile yeni yetenekleri RTX GPU üzerinde kalıcı ağırlıklara işleyin.
2. **Sohbet / API Üzerinden Yönetici Modu:**
   - `/api/chat` veya `/v1/chat/completions` çağrılarında `model: "deeppanda-sovereign"` seçerek doğrudan sıfırdan yönetici beyni devreye alabilirsiniz.
