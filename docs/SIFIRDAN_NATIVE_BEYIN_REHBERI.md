# DeepPanda Native Brain — Sıfırdan Eğitilmiş Transformer & 8 Mikro Ajan Rehberi (v1.3.3)

Bu kılavuz; Qwen/Ollama bağımlılığı olmadan sıfırdan eğitilen **ByteLevel BPE Tokenizer + Decoder-Only Transformer (`DeepPandaBrainCore`)** çekirdeğini, **Clean-Room matematiksel karar metriklerini** ve **8 mikro ajanlı kendi kendini onaran `.exe` üretim hattını (`deeppanda_native_brain`)** açıklar.

---

## 1. Mimari Özet

| Katman | Bileşen | Teknik Ayrıntılar |
| :--- | :--- | :--- |
| **İzole GPU Ortamı** | `.\setup-native-brain.ps1` → `.venv-native-brain` | Ana kurulum paketini (`17 MB`) şişirmeden `PyTorch 2.6+cu124` (CUDA), `tokenizers` ve `PyInstaller` kurar. |
| **Tokenizer** | `data/native_brain/tokenizer.json` | Python girinti ve satır sonlarını kayıpsız koruyan **ByteLevel BPE** (`vocab_size=4096`) + 15 özel görev/karar tokenı. |
| **Transformer Çekirdeği** | `DeepPandaBrainCore` (`backend/app/native_brain_core.py`) | `RMSNorm` + `SwiGLU` + `RoPE` + PyTorch 2.x `scaled_dot_product_attention` (FlashAttention) + `BF16` karma hassasiyet + `weights_only=True` güvenli ağırlık yükleme. |
| **Clean-Room Metrikler** | `measure_cleanroom_metrics()` | AGPL üçüncü parti kod kullanmadan saf matematiksel `kl_divergence`, `keyword_rate`, `response_length_ratio` ve `hidden_shift_score` hesaplar. |
| **8 Mikro Ajan Hattı** | `run_pipeline` (`zero_qwen` & `hybrid_flywheel`) | `01 Planner` → `02 Code Fixer` → `03 Py Writer` → `04 Test Runner` → `05 QA Critic` → `06 EXE Builder` → `07 Mounter` → `08 Smoke Tester`. |

---

## 2. Hızlı Kurulum ve RTX GPU Eğitimi

### Adım 1: İzole GPU Ortamını Hazırlama (Tek Seferlik)
```powershell
.\setup-native-brain.ps1
```

### Adım 2: Qt Kontrol Merkezi veya Web Studio Üzerinden Kullanım
1. **DeepPanda Kontrol Merkezi (Qt)** → sol menüden **`⊞ Araçlar`** → **`Sıfırdan Native Beyin & 8 Mikro Ajan`** grubunu seçin.
2. **`Sıfırdan BPE Tokenizer + Transformer eğit (DeepPandaBrainCore)`** formunu açıp `balanced` profiliyle **Onayla ve çalıştır** düğmesine basın *(RTX 4060 GPU üzerinde ~3 dakikada `< 0.0001` kayıp değerine yakınsar ve ağırlıkları canlı yükler)*.
3. **`8 Mikro Ajan uçtan uca üretim ve EXE paketleme hattını çalıştır`** formundan:
   - **`zero_qwen`:** Dış/yerel hiçbir LLM kullanmadan %100 kendi eğittiğiniz `DeepPandaBrainCore` ağırlıklarıyla `.py` üretir, test eder, hatalıysa onarır, `PyInstaller` ile tek parça `.exe` derler, `projects/<ad>/mounted/` altına SHA-256 özetiyle monte eder ve `.exe` duman testini (`smoke_test`) çalıştırır.
   - **`hybrid_flywheel`:** Yeni/görülmemiş açık uçlu görevlerde yerel Ollama öğretmeninden yardım alıp çalışan kodu otomatik olarak `live_telemetry.jsonl` dosyasına yazar; bir sonraki `train_scratch` çalıştırmasında bu yeni yetenek kalıcı olarak `DeepPandaBrainCore` ağırlıklarına öğretilir.
