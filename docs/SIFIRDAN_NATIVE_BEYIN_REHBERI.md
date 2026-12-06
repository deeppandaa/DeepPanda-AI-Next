# DeepPanda Sovereign Cortex — `506.01M` Sıfırdan Yönetici Beyin, İzole Rüya Alt-Beyni ve `DP-PureCode` Rehberi (v1.7.4)

Bu kılavuz; DeepPanda'nın dış modellere bağımlı kalmadan yönetime geçen **506,01 milyon parametreli sıfırdan eğitilmiş Transformer çekirdeğini (`DeepPandaBrainCore` — `sovereign_500m`)**, karantinada evrimleşen **13,77M Hipokampus Rüya Alt-Beynini (`DreamSubcortex`)**, kendine özgü **`DP-PureCode v1`** kod yazma ekolünü, başka yapay zekaları izleyip öğrenen **Gölge Hasatçısını (`MultiAIShadowHarvester`)** ve 61 eklentili **`<TOOL_CALL_DIRECT>`** yürütücüsünü açıklar.

---

## 1. Herkesten Farklı 6 Temel Yetenek

| Katman | Kod / Eylem | Nasıl Çalışır? |
| :--- | :--- | :--- |
| **1. `506.01M` Sovereign 500M Ana Çekirdek** | `native_brain_core.py` (`sovereign_500m`) | ByteLevel BPE (`vocab_size=8192`), 28 katman, `d_model=1280`, `20Q:4KV` 5:1 Grouped-Query Attention (`GQA`), `RoPE`, `SwiGLU` ve `KahanBF16AdamW` ile `BF16` altında ~`985 MB` VRAM harcayarak 8 GB dizüstü GPU'larda %100 yerleşik çalışır. Çift aşamalı **Anti-Downgrade** ve **Anti-Regression** kilitleri ana ağırlıkları korur. |
| **2. İzole Rüya Alt-Beyni (`13.77M` Hipokampus)** | `dream_subcortex.py` & `IdleDreamEvolver` | Gece/boşta biriken deneyimler doğrudan ana çekirdeğe yazılmaz; izole `13.77M` alt modele işlenir. `506.01M` Ana Çekirdek alt modeli 5 farklı görevde (`CHAT`, `PURECODE`, `TOOL_CALL`, `PLAN`, `EXECUTIVE`) sorguya çeker; skor `< %80` ise kendi doğruladığı eğitim kümesiyle alt modeli eğitir (`mentor_subcortex`). |
| **3. Kendine Özgü Kod Yazma Ekolü (`DP-PureCode v1`)** | `purecode_transform` / `_dp_selftest()` | Üretilen ve dış AI'lardan toplanan Python modüllerini `# [DP:CONTRACT]` (`@dataclass(slots=True, frozen=True)`), `# [DP:CORE]` (`stdlib-first`, sıfır çıplak `except:`) ve `# [DP:SELFTEST]` (`_dp_selftest()` ile izole kum havuzunda kendi kendini doğrulama) mimarisine dönüştürür. |
| **4. 61 Eklentili Zorunlu Araç Kapısı (`<TOOL_CALL_DIRECT>`)** | `deeppanda_omniscient_dataset.py` & `ChatAgent` | 61 çekirdek eklentinin (`474` eylem) tamamına hakimdir (`scada_studio`, `windows_watchdog`, `diagnostics`, `database` vb.). Dosya kaydetme, `"sen yap"` açık onayı veya `.exe` paketleme isteklerinde sohbet moduna kaçmadan gerçek araçları (`project_create` → `project_test` → `project_package` + özel `deliver_path`) tetikler. |
| **5. Başka Yapay Zekaları İzleyip Öğrenen Gölge Hasatçı** | `observe_ai` & `/api/chat` arka plan kancası | DeepPanda'da çalışan Ollama, Claude, GPT, Gemini ve Hibrit Konsey yanıtlarını sessizce izler; doğrulanan kodları `DP-PureCode` ekolüne çevirip şaşkınlık (*surprise*) skoruyla `live_telemetry.jsonl` hafızasına katar. |
| **6. Çalışma Alışkanlığı İzleyici ve Yerel AI Radarı** | `watch_workflow`, `predict_next` & `LocalAIRadar` | Açtığınız geliştirici araçlarını (`VS Code`, `PowerShell`, `DeepPanda`, `Git` — özel başlıklar maskelenerek yalnızca yerel olarak) ve makinedeki AI çalışma zamanlarını (`Ollama`, `LM Studio`, `Cursor`, `Claude` vb.) algılar; bir sonraki adımınızı önceden tahmin eder. |

---

## 2. Hızlı Kullanım

1. **İzole GPU Ortamını Hazırlama:** Proje kökünde `.\setup-native-brain.ps1` çalıştırarak `.venv-native-brain` CUDA ortamını doğrulayın.
2. **Qt Kontrol Merkezi (`DeepPanda.exe`) › `⊞ Araçlar` › `Sıfırdan Native Beyin & 8 Mikro Ajan`:**
   - **Çalışma Alışkanlığı Tahmini:** `predict_next` veya `watch_workflow` (`start` / `snapshot`) formunu çalıştırın.
   - **Özgün `DP-PureCode` Dönüşümü & Üretimi:** `purecode_transform` ile herhangi bir kodu DeepPanda ekolüne çevirin veya `infer` (`task=PURECODE`) ile doğrudan üretin.
   - **Rüya Alt-Beyni Denetimi & Evrimi:** `subcortex_interrogate` ile `13.77M` alt modelin 5 görevlik sınav puanını görün; gerekirse `subcortex_mentor` ile `506.01M` Ana Çekirdeğin öğretmenliğinde eğitin.
3. **Sohbet / API Üzerinden Yönetici Modu:**
   - `/api/chat` veya `/v1/chat/completions` çağrılarında `model: "deeppanda-sovereign"` seçerek doğrudan `506.01M` yönetici beyni devreye alabilirsiniz.
