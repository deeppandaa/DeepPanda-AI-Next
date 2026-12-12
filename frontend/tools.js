'use strict';

// Local capability tools ported from the legacy LocalQwenAgent. Every call goes through the plugin gateway.
(() => {
  const TOOLS = [
    {
      "id": "windows_host",
      "label": "Windows host (Qt gerekir)",
      "forms": [
        {
          "title": "Windows / USB / COM / sürücü / kayıt erişimi: Qt istemcisini kullanın",
          "plugin": "windows_host",
          "action": "status",
          "fields": []
        }
      ]
    },
    {
      "id": "deeppanda_native_brain",
      "label": "Sıfırdan Native Beyin & 8 Mikro Ajan",
      "forms": [
        {
          "title": "Native Beyin ve GPU çalışma ortamı durumu",
          "plugin": "deeppanda_native_brain",
          "action": "status",
          "fields": []
        },
        {
          "title": "Aktif beyin ve öğrenme klasörü konumu",
          "plugin": "deeppanda_native_brain",
          "action": "get_brain_location",
          "fields": []
        },
        {
          "title": "Rüya Alt-Beyni (Dream Subcortex 22.72M) durumu ve sınav raporu",
          "plugin": "deeppanda_native_brain",
          "action": "dream_subcortex_status",
          "fields": []
        },
        {
          "title": "GitHub açık kaynak veri seti durumu ve lisans özeti",
          "plugin": "deeppanda_native_brain",
          "action": "github_dataset_status",
          "fields": []
        },
        {
          "title": "HuggingFace açık kaynak veri seti durumu ve lisans özeti",
          "plugin": "deeppanda_native_brain",
          "action": "huggingface_dataset_status",
          "fields": []
        },
        {
          "title": "DP-PureCode modülünü izole sandbox içinde çalıştır ve _dp_selftest() kanıtla",
          "plugin": "deeppanda_native_brain",
          "action": "verify_purecode_sandbox",
          "fields": [
            {
              "name": "code",
              "label": "Test edilecek Python / DP-PureCode kodu",
              "type": "textarea",
              "required": true,
              "maxLength": 30000,
              "preserveWhitespace": true
            },
            {
              "name": "timeout_seconds",
              "label": "Maksimum çalışma bütçesi (sn)",
              "type": "number",
              "value": "2.5",
              "step": "any",
              "min": 0.5,
              "max": 8
            }
          ]
        },
        {
          "title": "Çift-GPU: Intel iGPU OpenVINO + RTX topolojisi ve XTU danışmanı",
          "plugin": "deeppanda_native_brain",
          "action": "intel_igpu_status",
          "fields": []
        },
        {
          "title": "Intel iGPU üzerinde 768-D metin gömme (embedding) üret",
          "plugin": "deeppanda_native_brain",
          "action": "intel_igpu_embed",
          "fields": [
            {
              "name": "input",
              "label": "Gömülecek metinler (her satıra bir metin, en fazla 64)",
              "type": "lines",
              "maxLines": 64,
              "required": true
            }
          ]
        },
        {
          "title": "Heterojen GPU kıyaslaması (RTX CUDA vs Intel iGPU)",
          "plugin": "deeppanda_native_brain",
          "action": "benchmark_heterogeneous_gpus",
          "fields": []
        },
        {
          "title": "Rüya Alt-Beynini Intel iGPU'ya (OpenVINO FP16 IR) aktar",
          "plugin": "deeppanda_native_brain",
          "action": "offload_subcortex_to_intel_igpu",
          "approval": "Rüya Alt-Beyni OpenVINO FP16 IR olarak dışa aktarılıp Intel iGPU'ya yüklensin mi?",
          "fields": [
            {
              "name": "force_reexport",
              "label": "Mevcut IR olsa bile yeniden dışa aktar",
              "type": "checkbox"
            }
          ]
        },
        {
          "title": "System-One: 0-token olasılıksal karar kapısı",
          "plugin": "deeppanda_native_brain",
          "action": "system_one_decide",
          "fields": [
            {
              "name": "state",
              "label": "Durum özeti (PR, SCADA alarmı, sürüm kapısı vb.)",
              "type": "textarea",
              "required": true,
              "maxLength": 8000
            },
            {
              "name": "questions",
              "label": "Sorular (JSON, isteğe bağlı; boşsa varsayılan karar sorusu)",
              "type": "json"
            },
            {
              "name": "min_confidence",
              "label": "Minimum güven eşiği",
              "type": "number",
              "value": "0.35",
              "step": "any",
              "min": 0,
              "max": 0.99
            }
          ]
        },
        {
          "title": "Öğrenen 64-uzman sinir yolu atlası",
          "plugin": "deeppanda_native_brain",
          "action": "neural_expert_atlas",
          "fields": []
        },
        {
          "title": "9-Dal Doktora mühendislik müfredatı durumu",
          "plugin": "deeppanda_native_brain",
          "action": "phd_engineering_status",
          "fields": []
        },
        {
          "title": "9-Dal Doktora derlemini oluştur ve doğrula (arXiv + izinli GitHub)",
          "plugin": "deeppanda_native_brain",
          "action": "harvest_phd_engineering",
          "approval": "9 mühendislik dalı için doktora derlemi oluşturulup çözücüler doğrulansın mı? (Copyleft depolar engellenir)",
          "fields": [
            {
              "name": "fetch_online_literature",
              "label": "arXiv ve GitHub'dan çevrimiçi literatür çek",
              "type": "checkbox",
              "value": true
            }
          ]
        },
        {
          "title": "Doktora yeterlilik sınavını çalıştır (26 soru)",
          "plugin": "deeppanda_native_brain",
          "action": "run_phd_qualifying_exam",
          "approval": "Doktora yeterlilik sınavı çalıştırılsın mı? (GPU kullanır)",
          "fields": [
            {
              "name": "target",
              "label": "Sınanacak model",
              "type": "select",
              "options": ["dream_subcortex", "master_core"]
            },
            {
              "name": "auto_evolve_on_gap",
              "label": "Eksik çıkarsa otomatik yeniden eğit",
              "type": "checkbox"
            },
            {
              "name": "evolve_epochs",
              "label": "Yeniden eğitim turu (epoch)",
              "type": "number",
              "value": "10",
              "min": 6,
              "max": 20
            }
          ]
        },
        {
          "title": "11-Alan kurumsal müfredat durumu",
          "plugin": "deeppanda_native_brain",
          "action": "enterprise_curriculum_status",
          "fields": []
        },
        {
          "title": "11-Alan kurumsal eğitim derlemi ve veri sayfasını oluştur",
          "plugin": "deeppanda_native_brain",
          "action": "build_enterprise_curriculum",
          "approval": "11 kurumsal alan için eğitim derlemi ve veri sayfası yeniden oluşturulsun mu?",
          "fields": []
        },
        {
          "title": "11-Alan kurumsal polymath sınavını çalıştır (22 soru)",
          "plugin": "deeppanda_native_brain",
          "action": "run_enterprise_polymath_exam",
          "approval": "Kurumsal polymath sınavı çalıştırılsın mı? (GPU kullanır)",
          "fields": [
            {
              "name": "target",
              "label": "Sınanacak model",
              "type": "select",
              "options": ["dream_subcortex", "master_core"]
            },
            {
              "name": "auto_evolve_on_gap",
              "label": "Eksik çıkarsa otomatik yeniden eğit",
              "type": "checkbox"
            },
            {
              "name": "evolve_epochs",
              "label": "Yeniden eğitim turu (epoch)",
              "type": "number",
              "value": "6",
              "min": 5,
              "max": 16
            }
          ]
        },
        {
          "title": "Otonom ERP & gömülü Qdrant 768-D bilgi tabanı durumu",
          "plugin": "deeppanda_native_brain",
          "action": "autonomous_erp_kb_status",
          "fields": []
        },
        {
          "title": "Qdrant mühendislik bilgi tabanında anlamsal arama",
          "plugin": "deeppanda_native_brain",
          "action": "search_qdrant_engineering_kb",
          "fields": [
            {
              "name": "query",
              "label": "Arama sorgusu",
              "required": true,
              "maxLength": 200
            },
            {
              "name": "limit",
              "label": "Sonuç sınırı",
              "type": "number",
              "value": "5",
              "min": 1,
              "max": 15
            },
            {
              "name": "category",
              "label": "Kategori filtresi (isteğe bağlı)",
              "maxLength": 80
            }
          ]
        },
        {
          "title": "İş ilanı / teknik mülakat sorusu analizi",
          "plugin": "deeppanda_native_brain",
          "action": "analyze_job_or_interview",
          "fields": [
            {
              "name": "text",
              "label": "İlan veya mülakat metni",
              "type": "textarea",
              "required": true,
              "maxLength": 12000
            }
          ]
        },
        {
          "title": "Mühendislik dokümanlarını Qdrant'a indeksle ve eğitim setine ekle",
          "plugin": "deeppanda_native_brain",
          "action": "ingest_docs_to_qdrant_and_training",
          "approval": "Dokümanlar Markdown'a çevrilip gömülü Qdrant'a indekslensin ve eğitim setine eklensin mi?",
          "fields": [
            {
              "name": "fetch_live_web",
              "label": "Resmî dokümantasyon sayfalarını canlı çek",
              "type": "checkbox",
              "value": true
            },
            {
              "name": "extra_urls",
              "label": "Ek HTTPS doküman adresleri (her satıra bir URL)",
              "type": "lines",
              "maxLines": 20
            },
            {
              "name": "local_markdown_files",
              "label": "Yerel Markdown dosya yolları (her satıra bir yol)",
              "type": "lines",
              "maxLines": 20
            }
          ]
        },
        {
          "title": "Otonom çift-kayıt muhasebeli ERP sentezle (FastAPI + SQLite)",
          "plugin": "deeppanda_native_brain",
          "action": "synthesize_autonomous_erp",
          "approval": "Cari, stok, sipariş durum makinesi ve çift kayıt muhasebeli ERP projesi sentezlenip test edilsin mi?",
          "fields": [
            {
              "name": "project_name",
              "label": "Proje adı",
              "value": "sovereign_erp",
              "maxLength": 64
            },
            {
              "name": "business_brief",
              "label": "İş gereksinimi özeti",
              "type": "textarea",
              "maxLength": 4000
            },
            {
              "name": "custom_migration_column",
              "label": "Migrasyon testi sütunu",
              "value": "cost_center_code",
              "maxLength": 64
            }
          ]
        },
        {
          "title": "Çapraz disiplin sistem sentezleyici durumu",
          "plugin": "deeppanda_native_brain",
          "action": "synthesis_engine_status",
          "fields": []
        },
        {
          "title": "Çapraz disiplin sentez müfredatını oluştur",
          "plugin": "deeppanda_native_brain",
          "action": "build_synthesis_curriculum",
          "approval": "Çapraz disiplin sentez eğitim müfredatı yeniden oluşturulsun mu?",
          "fields": []
        },
        {
          "title": "Çapraz disiplin sistem sentezle ve doğrula",
          "plugin": "deeppanda_native_brain",
          "action": "synthesize_cross_domain_system",
          "approval": "Seçilen arketipe göre çok disiplinli sistem sentezlenip _dp_selftest() ile doğrulansın mı?",
          "fields": [
            {
              "name": "archetype_id",
              "label": "Sistem arketipi",
              "type": "select",
              "options": ["syn_01_chem_scada_erp_plant", "syn_02_elec_atm_tig_field_dispatch", "syn_03_ai_lakehouse_mlops_vana1_saas"]
            },
            {
              "name": "project_name",
              "label": "Proje adı",
              "value": "synthesized_system",
              "maxLength": 64
            },
            {
              "name": "brief",
              "label": "Ek gereksinim özeti (isteğe bağlı)",
              "type": "textarea",
              "maxLength": 4000
            }
          ]
        },
        {
          "title": "SystemCore v2 donanım / seri port ajanı durumu",
          "plugin": "deeppanda_native_brain",
          "action": "systemcore_hardware_status",
          "fields": []
        },
        {
          "title": "SystemCore v2 eğitim müfredatını oluştur",
          "plugin": "deeppanda_native_brain",
          "action": "build_systemcore_curriculum",
          "approval": "SystemCore v2 donanım/seri port eğitim müfredatı yeniden oluşturulsun mu?",
          "fields": []
        },
        {
          "title": "SystemCore v2 USB/COM, EventLog ve çevrimdışı EXE paketini sentezle",
          "plugin": "deeppanda_native_brain",
          "action": "synthesize_systemcore_v2_bundle",
          "approval": "SystemCore v2 çevrimdışı ajan paketi (pyserial, EventLog, Unsloth->GGUF, Inno Setup) sentezlensin mi?",
          "fields": []
        },
        {
          "title": "Otonom Mühendis v1.8 çalışma geçmişi ve öz-iyileştirme özeti",
          "plugin": "deeppanda_native_brain",
          "action": "engineer_status",
          "fields": []
        },
        {
          "title": "Otonom Mühendis v1.8: Çok dosyalı öz-iyileşen proje üret ve test et",
          "plugin": "deeppanda_native_brain",
          "action": "engineer_project",
          "approval": "Sovereign Otonom Mühendis v1.8 izole proje klasörü oluşturup unittest ve otomatik hata onarımı çalıştırsın mı?",
          "fields": [
            {
              "name": "project_name",
              "label": "Proje adı (slug)",
              "value": "sovereign_telemetri_servisi",
              "maxLength": 48
            },
            {
              "name": "goal",
              "label": "Mühendislik hedefi ve gereksinimler",
              "type": "textarea",
              "value": "Sensör serilerinde istatistiksel anomali bulan ve JSON rapor üreten modüler araç",
              "maxLength": 400
            },
            {
              "name": "template",
              "label": "Mimari şablon",
              "type": "select",
              "options": [
                "auto",
                "telemetry_analyzer",
                "ledger_service",
                "purecode_pipeline"
              ]
            },
            {
              "name": "max_heal_rounds",
              "label": "Maksimum otonom öz-onarım turu",
              "type": "number",
              "value": "3",
              "min": 0,
              "max": 5
            }
          ]
        },
        {
          "title": "Otonom Mühendis v1.8: Mevcut projeyi yeniden test et ve hataları onar",
          "plugin": "deeppanda_native_brain",
          "action": "self_heal_project",
          "approval": "Seçilen proje üzerinde unittest çalıştırılıp hata bulunursa otomatik onarılsın mı?",
          "fields": [
            {
              "name": "project_name",
              "label": "Proje adı (slug)",
              "required": true,
              "maxLength": 48
            },
            {
              "name": "max_heal_rounds",
              "label": "Maksimum öz-onarım turu",
              "type": "number",
              "value": "3",
              "min": 1,
              "max": 5
            }
          ]
        },
        {
          "title": "12 soruluk 2-deneme insan sınavı & Rüya Modeli (sovereign_pro 22.7M) eksik eğitimi",
          "plugin": "deeppanda_native_brain",
          "action": "human_gap_exam_and_evolve",
          "approval": "Ana Çekirdek 12 insan senaryosuyla 2'şer kez sınansın ve başarısız kalınan konularda Rüya Modeli GPU üzerinde eğitilsin mi?",
          "fields": [
            {
              "name": "epochs",
              "label": "Rüya Modeli GPU eğitim turu (epoch)",
              "type": "number",
              "value": "12",
              "min": 6,
              "max": 20,
              "step": 1
            }
          ]
        },
        {
          "title": "Disk merak kaşifi durumu ve öğrenilen dosya istatistikleri (F:\\)",
          "plugin": "deeppanda_native_brain",
          "action": "disk_curiosity_status",
          "fields": []
        },
        {
          "title": "Hedef diski / klasörü merak sırasıyla tara ve öğren (F:\\ Disk Curiosity Explorer)",
          "plugin": "deeppanda_native_brain",
          "action": "explore_disk_curiosity",
          "approval": "Seçilen disk veya klasör (sistem ve özel anahtar kasaları hariç tutularak) merak sırasıyla taranıp DP-PureCode derslerine dönüştürülsün mü?",
          "fields": [
            {
              "name": "target_root",
              "label": "Taranacak disk veya klasör kökü",
              "value": "F:\\",
              "maxLength": 260
            },
            {
              "name": "max_items_to_learn",
              "label": "Bu turda öğrenilecek maksimum merak öğesi",
              "type": "number",
              "value": "25",
              "min": 1,
              "max": 80
            },
            {
              "name": "max_walk_files",
              "label": "Maksimum dosya tarama bütçesi",
              "type": "number",
              "value": "3000",
              "min": 50,
              "max": 15000
            },
            {
              "name": "persist_root",
              "label": "Bu diski arka plan otonom izleme listesine kaydet",
              "type": "checkbox",
              "checked": true
            }
          ]
        },
        {
          "title": "Boşta otomatik öz-evrim (Idle Dream) durumu ve bekleyen ders sayısı",
          "plugin": "deeppanda_native_brain",
          "action": "idle_evolve_status",
          "fields": []
        },
        {
          "title": "Boşta otomatik öz-evrim ayarları (süre, ders eşiği ve anlık birleştirme)",
          "plugin": "deeppanda_native_brain",
          "action": "configure_idle_evolution",
          "approval": "Bilgisayar boşta kaldığında otomatik GPU evrim ayarları güncellensin mi?",
          "fields": [
            {
              "name": "enabled",
              "label": "Boşta otomatik evrim aktif",
              "type": "checkbox",
              "checked": true
            },
            {
              "name": "min_user_idle_seconds",
              "label": "Minimum klavye/fare boşta kalma süresi (sn)",
              "type": "number",
              "value": "120",
              "min": 10,
              "max": 3600
            },
            {
              "name": "min_new_lessons",
              "label": "Minimum biriken yeni ders eşiği",
              "type": "number",
              "value": "4",
              "min": 1,
              "max": 200
            },
            {
              "name": "epochs_per_dream",
              "label": "Uyku evrimi başına epoch sayısı",
              "type": "number",
              "value": "8",
              "min": 2,
              "max": 30
            },
            {
              "name": "consolidate_if_pending_now",
              "label": "Bekleyen ders varsa beklemeden hemen şimdi GPU'ya işle",
              "type": "checkbox"
            }
          ]
        },
        {
          "title": "Bilgisayardaki tüm yapay zekaları ve merak edilen yazılımları otonom tara (AI Radar + Curiosity)",
          "plugin": "deeppanda_native_brain",
          "action": "scan_ai_radar",
          "fields": [
            {
              "name": "max_curiosity_inspections",
              "label": "Tek geçişte maksimum yazılım/PE merak incelemesi",
              "type": "number",
              "value": "8",
              "min": 1,
              "max": 25
            }
          ]
        },
        {
          "title": "Merak edilen belirli bir yazılımı veya süreci statik incele (PE / Teknoloji Yığını)",
          "plugin": "deeppanda_native_brain",
          "action": "inspect_software",
          "fields": [
            {
              "name": "target",
              "label": "Süreç adı veya .exe dosya yolu (örn: ollama.exe veya DeepPanda.exe)",
              "required": true,
              "value": "ollama.exe",
              "maxLength": 500
            }
          ]
        },
        {
          "title": "Merak motorunun keşfettiği yazılımlar ve teknoloji yığınları günlüğü",
          "plugin": "deeppanda_native_brain",
          "action": "curiosity_feed",
          "fields": [
            {
              "name": "limit",
              "label": "Kayıt sayısı",
              "type": "number",
              "value": "25",
              "min": 1,
              "max": 200
            }
          ]
        },
        {
          "title": "Arka plan otonom AI Radarı & yazılım izleme servisi (Başlat / Durdur)",
          "plugin": "deeppanda_native_brain",
          "action": "autonomous_radar_daemon",
          "approval": "Arka plan otonom AI Radarı ve merak odaklı statik yazılım inceleyici servisi değiştirilsin mi?",
          "fields": [
            {
              "name": "mode",
              "label": "Servis modu",
              "type": "select",
              "options": [
                "start",
                "stop"
              ],
              "value": "start"
            },
            {
              "name": "interval_seconds",
              "label": "Tarama aralığı (saniye)",
              "type": "number",
              "value": "30",
              "min": 10,
              "max": 600
            }
          ]
        },
        {
          "title": "Eğitim veri seti, telemetri ve ağırlık istatistikleri",
          "plugin": "deeppanda_native_brain",
          "action": "dataset_stats",
          "fields": []
        },
        {
          "title": "Çok görevli sıfırdan eğitim veri seti üret ve birleştir (PLAN/CODE/QA/DECIDE)",
          "plugin": "deeppanda_native_brain",
          "action": "build_dataset",
          "approval": "Sıfırdan eğitim veri seti ve canlı telemetri kayıtları derlenip birleştirilsin mi?",
          "fields": [
            {
              "name": "repeat_factor",
              "label": "Çoğaltma / dengeleme katsayısı",
              "type": "number",
              "value": "35",
              "min": 1,
              "max": 200
            }
          ]
        },
        {
          "title": "Sıfırdan BPE Tokenizer + Transformer eğit (DeepPandaBrainCore)",
          "plugin": "deeppanda_native_brain",
          "action": "train_scratch",
          "approval": "BPE Tokenizer ve Decoder-Only Transformer modeli sıfırdan eğitilip canlı ağırlıklara yüklensin mi?",
          "fields": [
            {
              "name": "profile",
              "label": "Model ölçek profili",
              "type": "select",
              "options": [
                "balanced",
                "prototype",
                "deep_coder"
              ],
              "value": "balanced"
            },
            {
              "name": "epochs",
              "label": "Epoch sayısı",
              "type": "number",
              "value": "14",
              "min": 1,
              "max": 80
            },
            {
              "name": "batch_size",
              "label": "Batch boyutu",
              "type": "number",
              "value": "32",
              "min": 4,
              "max": 128
            },
            {
              "name": "lr",
              "label": "Öğrenme oranı (LR)",
              "type": "number",
              "value": "0.0004",
              "step": "any",
              "min": 0.000001,
              "max": 0.05
            },
            {
              "name": "repeat_factor",
              "label": "Veri seti çoğaltma katsayısı",
              "type": "number",
              "value": "35",
              "min": 1,
              "max": 200
            },
            {
              "name": "vocab_size",
              "label": "BPE sözlük boyutu (vocab_size)",
              "type": "number",
              "value": "4096",
              "min": 512,
              "max": 16384
            }
          ]
        },
        {
          "title": "Native Beyin doğrudan çıkarım (PURECODE / PLAN / CODE / PREDICT / EXECUTIVE)",
          "plugin": "deeppanda_native_brain",
          "action": "infer",
          "fields": [
            {
              "name": "task",
              "label": "Görev etiketi",
              "type": "select",
              "options": [
                "PURECODE",
                "CODE",
                "PLAN",
                "PREDICT",
                "EXECUTIVE",
                "QA",
                "DECIDE"
              ],
              "value": "PURECODE"
            },
            {
              "name": "input",
              "label": "Girdi (örn: gorev=atomik json konfigurasyon ve sha256 butunluk kasasi)",
              "type": "textarea",
              "required": true,
              "maxLength": 8000,
              "value": "gorev=atomik json konfigurasyon ve sha256 butunluk kasasi"
            },
            {
              "name": "max_new_tokens",
              "label": "Maksimum yeni token",
              "type": "number",
              "value": "280",
              "min": 8,
              "max": 512
            }
          ]
        },
        {
          "title": "Çalışma alışkanlığı analizi ve bir sonraki adım tahmini (Sovereign Predictor)",
          "plugin": "deeppanda_native_brain",
          "action": "predict_next",
          "fields": []
        },
        {
          "title": "Kodu DeepPanda özgün DP-PureCode ekolüne dönüştür ve imza puanla",
          "plugin": "deeppanda_native_brain",
          "action": "purecode_transform",
          "fields": [
            {
              "name": "task_hint",
              "label": "Modül görev imzası",
              "value": "sovereign_module",
              "maxLength": 80
            },
            {
              "name": "code",
              "label": "Dönüştürülecek Python kodu",
              "type": "textarea",
              "required": true,
              "maxLength": 30000
            }
          ]
        },
        {
          "title": "Öz-izleme defteri, şaşkınlık (surprise) skoru ve başka AI'lardan hasat özeti",
          "plugin": "deeppanda_native_brain",
          "action": "self_reflection",
          "fields": []
        },
        {
          "title": "Yerel çalışma alışkanlığı izleyicisi (Başlat / Durdur / Anlık Gözlem)",
          "plugin": "deeppanda_native_brain",
          "action": "watch_workflow",
          "approval": "Yerel çalışma alışkanlığı sensörü (yalnızca yerel süreç kategorileri, parola/gizli sekme filtreli) çalıştırılsın mı?",
          "fields": [
            {
              "name": "mode",
              "label": "İzleyici modu",
              "type": "select",
              "options": [
                "snapshot",
                "start",
                "stop"
              ],
              "value": "snapshot"
            },
            {
              "name": "interval_seconds",
              "label": "Örnekleme aralığı (saniye, start modu için)",
              "type": "number",
              "value": "15",
              "min": 5,
              "max": 300
            },
            {
              "name": "custom_action",
              "label": "Özel eylem etiketi (opsiyonel)",
              "maxLength": 64
            }
          ]
        },
        {
          "title": "Biriken AI hasatları ve alışkanlıklarla beyni evrimleştir (Experience Replay GPU)",
          "plugin": "deeppanda_native_brain",
          "action": "evolve_now",
          "approval": "Başka yapay zekalardan hasat edilen DP-PureCode dersleri ve çalışma alışkanlığı gözlemleriyle yönetici beyin GPU üzerinde evrimleştirilsin mi?",
          "fields": [
            {
              "name": "profile",
              "label": "Model ölçek profili",
              "type": "select",
              "options": [
                "balanced",
                "prototype",
                "deep_coder"
              ],
              "value": "balanced"
            },
            {
              "name": "epochs",
              "label": "Evrim epoch sayısı",
              "type": "number",
              "value": "10",
              "min": 2,
              "max": 40
            },
            {
              "name": "repeat_factor",
              "label": "Deneyim tekrar katsayısı",
              "type": "number",
              "value": "20",
              "min": 5,
              "max": 100
            }
          ]
        },
        {
          "title": "Adım metrikleri ve Mikro Yönetici kararı (KL / Keyword / Shift)",
          "plugin": "deeppanda_native_brain",
          "action": "evaluate_step",
          "fields": [
            {
              "name": "sender",
              "label": "Gönderen ajan adımı",
              "type": "select",
              "options": [
                "agent_01_planner",
                "agent_02_code_fixer",
                "agent_03_py_writer",
                "agent_04_test_runner",
                "agent_05_qa_critic",
                "agent_06_exe_builder",
                "agent_07_mounter",
                "agent_08_smoke_tester"
              ],
              "value": "agent_04_test_runner"
            },
            {
              "name": "exit_code",
              "label": "Çıkış kodu (exit_code)",
              "type": "number",
              "value": "0",
              "min": 0,
              "max": 255
            },
            {
              "name": "candidate_output",
              "label": "Aday çıktı (stdout / kod)",
              "type": "textarea",
              "maxLength": 12000
            },
            {
              "name": "hidden_shift_score",
              "label": "Gizli katman kayma skoru",
              "type": "number",
              "value": "0.25",
              "step": "any",
              "min": 0,
              "max": 20
            }
          ]
        },
        {
          "title": "8 Mikro Ajan uçtan uca üretim ve EXE paketleme hattını çalıştır",
          "plugin": "deeppanda_native_brain",
          "action": "run_pipeline",
          "approval": "8 mikro ajanlı üretim, otomatik hata onarımı, PyInstaller EXE derleme ve duman testi (smoke_test) hattı çalıştırılsın mı?",
          "fields": [
            {
              "name": "project_name",
              "label": "Proje adı (projects/<ad>)",
              "required": true,
              "value": "dp_native_cli",
              "maxLength": 48
            },
            {
              "name": "task_prompt",
              "label": "Hedef görev tanımı",
              "type": "textarea",
              "required": true,
              "value": "sistem saati ve durum raporu json cli",
              "maxLength": 4000
            },
            {
              "name": "engine_mode",
              "label": "Çekirdek çalışma modu",
              "type": "select",
              "options": [
                "zero_qwen",
                "hybrid_flywheel"
              ],
              "value": "zero_qwen"
            },
            {
              "name": "initial_code",
              "label": "Başlangıç kodu (opsiyonel — self-healing onarım testi için hatalı kod verebilirsiniz)",
              "type": "textarea",
              "maxLength": 20000
            },
            {
              "name": "max_retries",
              "label": "Maksimum onarım döngüsü (0 = sınırsız onaylı yerel döngü)",
              "type": "number",
              "value": "0",
              "min": 0,
              "max": 50
            },
            {
              "name": "build_exe",
              "label": "PyInstaller ile tek parça .exe derle ve monte et",
              "type": "checkbox",
              "checked": true
            }
          ]
        }
      ]
    },
    {
      "id": "agent_harness",
      "label": "Agent Harness (İz · Korkuluk · HITL · A2A)",
      "forms": [
        {
          "title": "Agent Harness durumu",
          "plugin": "agent_harness",
          "action": "status",
          "fields": []
        },
        {
          "title": "Son ajan izlerini (trace) listele",
          "plugin": "agent_harness",
          "action": "list_traces",
          "fields": [
            {
              "name": "limit",
              "label": "Sınır",
              "type": "number",
              "value": "30",
              "min": 1,
              "max": 200
            }
          ]
        },
        {
          "title": "Ajan izinin ayrıntısı",
          "plugin": "agent_harness",
          "action": "get_trace",
          "fields": [
            {
              "name": "trace_id",
              "label": "İz kimliği (trace_id)",
              "required": true,
              "maxLength": 80
            }
          ]
        },
        {
          "title": "Yörünge değerlendirme sonuçları",
          "plugin": "agent_harness",
          "action": "list_trajectory_evaluations",
          "fields": []
        },
        {
          "title": "Bir eylemi çalışma zamanı korkuluklarından geçir (çalıştırmaz)",
          "plugin": "agent_harness",
          "action": "evaluate_guardrails",
          "fields": [
            {
              "name": "plugin_id",
              "label": "Eklenti kimliği",
              "required": true,
              "maxLength": 80
            },
            {
              "name": "action",
              "label": "Eylem adı",
              "required": true,
              "maxLength": 80
            },
            {
              "name": "action_payload",
              "label": "Eylem gövdesi (JSON, isteğe bağlı)",
              "type": "json"
            }
          ]
        },
        {
          "title": "Korkuluk olay kayıtları",
          "plugin": "agent_harness",
          "action": "list_guardrail_events",
          "fields": []
        },
        {
          "title": "Bekleyen HITL onay noktaları",
          "plugin": "agent_harness",
          "action": "list_hitl_checkpoints",
          "fields": []
        },
        {
          "title": "Harness çalıştırma geçmişi",
          "plugin": "agent_harness",
          "action": "list_harness_runs",
          "fields": []
        },
        {
          "title": "Araç şemalarını dışa aktar (OpenAI / MCP biçimi)",
          "plugin": "agent_harness",
          "action": "export_tool_schemas",
          "fields": []
        },
        {
          "title": "A2A Agent Card",
          "plugin": "agent_harness",
          "action": "agent_card",
          "fields": []
        },
        {
          "title": "Kayıtlı A2A eşleri",
          "plugin": "agent_harness",
          "action": "list_a2a_peers",
          "fields": []
        }
      ]
    },
    {
      "id": "multi_agent",
      "label": "Çoklu Ajan & Ortak Hibrit Konsey",
      "forms": [
        {
          "title": "Ortak hibrit konsey durumu (Claude+GPT+Gemini+Yerel)",
          "plugin": "multi_agent",
          "action": "hybrid_status",
          "fields": []
        },
        {
          "title": "Ortak hibrit geliştirme çalıştır (Claude+GPT+Gemini+Yerel)",
          "plugin": "multi_agent",
          "action": "hybrid_run",
          "approval": "İstek Claude, GPT, Gemini ve yerel modellerden oluşan Ortak Hibrit Konsey'de çalıştırılsın mı?",
          "fields": [
            {
              "name": "request",
              "label": "Mühendislik / yazılım isteği",
              "type": "textarea",
              "required": true,
              "maxLength": 12000
            },
            {
              "name": "providers",
              "label": "Sağlayıcı filtresi (satır başına; boş = aktif tümü)",
              "type": "lines",
              "maxLines": 8,
              "placeholder": "anthropic\nopenai\ngemini\nollama"
            },
            {
              "name": "save_project",
              "label": "Projeyi kaydet ve test et (opsiyonel ad, örn: hybrid_app)",
              "maxLength": 64
            }
          ]
        },
        {
          "title": "NEXUS uzman takım kadroları (Agency-Agents)",
          "plugin": "multi_agent",
          "action": "rosters",
          "fields": []
        },
        {
          "title": "NEXUS kalite döngülü uzman akışı çalıştır (Dev ↔ Reality Checker)",
          "plugin": "multi_agent",
          "action": "nexus_run",
          "approval": "İstek seçilen NEXUS uzman kadrosunda otomatik Dev ↔ Reality Checker kalite döngüsüyle çalıştırılsın mı?",
          "fields": [
            {
              "name": "request",
              "label": "Mühendislik / güvenlik / ürün isteği",
              "type": "textarea",
              "required": true,
              "maxLength": 12000
            },
            {
              "name": "roster",
              "label": "NEXUS uzman kadrosu",
              "type": "select",
              "options": [
                "startup_mvp",
                "ai_code_security_audit",
                "embedded_scada_firmware",
                "enterprise_feature",
                "incident_response"
              ]
            },
            {
              "name": "max_revisions",
              "label": "Reality Checker düzeltme sınırı",
              "type": "number",
              "value": "2",
              "min": 0,
              "max": 3
            },
            {
              "name": "require_code",
              "label": "Doğrulanabilir kod bloğu zorunlu olsun",
              "type": "checkbox"
            },
            {
              "name": "model",
              "label": "Yerel model (opsiyonel, boş = hibrit/otomatik)",
              "maxLength": 200
            }
          ]
        },
        {
          "title": "Reality Checker kanıt denetimi (Anti-Fantezi Kapısı)",
          "plugin": "multi_agent",
          "action": "reality_check",
          "fields": [
            {
              "name": "candidate_text",
              "label": "Denetlenecek aday çıktı / kod",
              "type": "textarea",
              "required": true,
              "maxLength": 60000
            },
            {
              "name": "reviewer_text",
              "label": "Önceki denetçi notu (opsiyonel)",
              "type": "textarea",
              "maxLength": 20000
            },
            {
              "name": "roster",
              "label": "Kadro profili",
              "type": "select",
              "options": [
                "startup_mvp",
                "ai_code_security_audit",
                "embedded_scada_firmware",
                "enterprise_feature",
                "incident_response"
              ]
            },
            {
              "name": "require_code",
              "label": "Kod bloğu zorunlu",
              "type": "checkbox"
            }
          ]
        },
        {
          "title": "Yerel çoklu ajan rolleri",
          "plugin": "multi_agent",
          "action": "roles",
          "fields": []
        },
        {
          "title": "Yerel çoklu ajan akışı",
          "plugin": "multi_agent",
          "action": "run",
          "approval": "İstek Qwen/Ollama üzerinde beş yerel ajan aşamasından geçirilsin mi? Ajanlar dosya, ağ veya araç erişimi kullanmaz.",
          "fields": [
            {
              "name": "request",
              "label": "İstek",
              "type": "textarea",
              "required": true,
              "maxLength": 6000
            },
            {
              "name": "model",
              "label": "Yerel model (boş = otomatik)"
            }
          ]
        }
      ]
    },
    {
      "id": "memory",
      "label": "Hafıza",
      "forms": [
        {
          "title": "Hafızada ara",
          "plugin": "memory",
          "action": "search",
          "fields": [
            {
              "name": "query",
              "label": "Arama",
              "required": true,
              "maxLength": 500
            },
            {
              "name": "project",
              "label": "Proje"
            },
            {
              "name": "category",
              "label": "Kategori"
            },
            {
              "name": "source",
              "label": "Kaynak"
            },
            {
              "name": "limit",
              "label": "Sınır",
              "type": "number",
              "value": "20",
              "min": 1,
              "max": 100
            }
          ]
        },
        {
          "title": "Anlamsal (semantik) bellek araması",
          "plugin": "memory",
          "action": "semantic_search",
          "fields": [
            {
              "name": "query",
              "label": "Anlamsal sorgu / hata tanımı",
              "required": true,
              "maxLength": 500
            },
            {
              "name": "project",
              "label": "Proje"
            },
            {
              "name": "category",
              "label": "Kategori"
            },
            {
              "name": "limit",
              "label": "Sınır",
              "type": "number",
              "value": "10",
              "min": 1,
              "max": 50
            }
          ]
        },
        {
          "title": "Deneyim reçetesi (Playbook) kaydet",
          "plugin": "memory",
          "action": "save_playbook",
          "approval": "Bu çözüm reçetesi (playbook) kalıcı hafızaya kaydedilsin mi?",
          "fields": [
            {
              "name": "title",
              "label": "Reçete başlığı",
              "required": true,
              "maxLength": 200
            },
            {
              "name": "domain",
              "label": "Alan (örn: ecommerce, testing)",
              "value": "general",
              "maxLength": 80
            },
            {
              "name": "trigger_pattern",
              "label": "Tetikleyici hata / senaryo kalıbı",
              "required": true,
              "maxLength": 500
            },
            {
              "name": "steps",
              "label": "Doğrulanmış adımlar (satır başına bir)",
              "type": "lines",
              "required": true,
              "maxLines": 20
            },
            {
              "name": "constraints",
              "label": "Kısıtlar (satır başına bir)",
              "type": "lines",
              "maxLines": 20
            }
          ]
        },
        {
          "title": "Playbook reçetelerini listele",
          "plugin": "memory",
          "action": "list_playbooks",
          "fields": [
            {
              "name": "domain",
              "label": "Alan filtresi"
            },
            {
              "name": "limit",
              "label": "Sınır",
              "type": "number",
              "value": "25",
              "min": 1,
              "max": 100
            }
          ]
        },
        {
          "title": "Senaryoya uygun Playbook eşleştir",
          "plugin": "memory",
          "action": "match_playbook",
          "fields": [
            {
              "name": "scenario",
              "label": "Karşılaşılan hata veya hedef",
              "type": "textarea",
              "required": true,
              "maxLength": 1000
            },
            {
              "name": "domain",
              "label": "Alan (opsiyonel)"
            }
          ]
        },
        {
          "title": "Qdrant + nomic-embed vektör hafıza durumu",
          "plugin": "memory",
          "action": "vector_status",
          "fields": []
        },
        {
          "title": "Mevcut hafızayı Qdrant vektör indeksine aktar",
          "plugin": "memory",
          "action": "vector_reindex",
          "approval": "SQLite hafıza ve playbook kayıtları Qdrant vektör koleksiyonlarına yeniden indekslensin mi?",
          "fields": [
            {
              "name": "limit",
              "label": "Maksimum kayıt",
              "type": "number",
              "value": "500",
              "min": 1,
              "max": 2000
            }
          ]
        },
        {
          "title": "Zaman çizelgesi",
          "plugin": "memory",
          "action": "timeline",
          "fields": [
            {
              "name": "project",
              "label": "Proje"
            },
            {
              "name": "limit",
              "label": "Sınır",
              "type": "number",
              "value": "20",
              "min": 1,
              "max": 100
            }
          ]
        },
        {
          "title": "Kategoriler / projeler",
          "plugin": "memory",
          "action": "taxonomy",
          "fields": []
        },
        {
          "title": "Not kaydet",
          "plugin": "memory",
          "action": "remember",
          "approval": "Bu not kalıcı hafızaya kaydedilsin mi?",
          "fields": [
            {
              "name": "title",
              "label": "Başlık",
              "required": true,
              "maxLength": 200
            },
            {
              "name": "project",
              "label": "Proje"
            },
            {
              "name": "category",
              "label": "Kategori",
              "value": "general"
            },
            {
              "name": "content",
              "label": "İçerik",
              "type": "textarea",
              "required": true,
              "maxLength": 20000
            }
          ]
        },
        {
          "title": "Öğrenme önerileri",
          "plugin": "memory",
          "action": "proposals",
          "fields": []
        },
        {
          "title": "Öneriyi hafızaya kaydet",
          "plugin": "memory",
          "action": "approve_proposal",
          "approval": "Bu öneri kalıcı hafızaya kaydedilsin mi?",
          "fields": [
            {
              "name": "proposal_id",
              "label": "Öneri ID",
              "required": true
            }
          ]
        },
        {
          "title": "Öneriyi reddet",
          "plugin": "memory",
          "action": "reject_proposal",
          "fields": [
            {
              "name": "proposal_id",
              "label": "Öneri ID",
              "required": true
            }
          ]
        },
        {
          "title": "Kaynağı önizle",
          "plugin": "memory",
          "action": "preview_source",
          "fields": [
            {
              "name": "source",
              "label": "Kaynak",
              "required": true
            }
          ]
        },
        {
          "title": "Kaynağı sil",
          "plugin": "memory",
          "action": "delete_source",
          "approval": "Bu kaynağa ait tüm hafıza kayıtları silinsin mi?",
          "fields": [
            {
              "name": "source",
              "label": "Kaynak",
              "required": true
            }
          ]
        },
        {
          "title": "Hafızayı dışa aktar",
          "plugin": "memory",
          "action": "export",
          "approval": "Hafıza dışa aktarılsın mı?",
          "fields": []
        }
      ]
    },
    {
      "id": "documents",
      "label": "Belgeler",
      "forms": [
        {
          "title": "Belge yükle",
          "plugin": "documents",
          "action": "ingest",
          "approval": "Belge yüklensin ve dizinlensin mi?",
          "fields": [
            {
              "name": "file",
              "label": "Belge",
              "type": "file",
              "required": true,
              "maxBytes": 20000000
            }
          ]
        },
        {
          "title": "Belgeler",
          "plugin": "documents",
          "action": "list",
          "fields": [
            {
              "name": "limit",
              "label": "Sınır",
              "type": "number",
              "value": "100",
              "min": 1,
              "max": 500
            }
          ]
        },
        {
          "title": "Belgelerde ara",
          "plugin": "documents",
          "action": "search",
          "fields": [
            {
              "name": "query",
              "label": "Arama",
              "required": true,
              "maxLength": 500
            },
            {
              "name": "limit",
              "label": "Sınır",
              "type": "number",
              "value": "10",
              "min": 1,
              "max": 10
            }
          ]
        },
        {
          "title": "Belge önizle",
          "plugin": "documents",
          "action": "preview",
          "fields": [
            {
              "name": "document_id",
              "label": "Belge ID",
              "required": true
            }
          ]
        },
        {
          "title": "Sayfa / slayt / tablo bazlı zengin belge önizle",
          "plugin": "documents",
          "action": "rich_preview",
          "fields": [
            {
              "name": "document_id",
              "label": "Belge ID (32 hex)",
              "required": true,
              "maxLength": 32,
              "pattern": "[a-f0-9]{32}"
            },
            {
              "name": "start_page",
              "label": "Başlangıç sayfası",
              "type": "number",
              "value": "1",
              "min": 1,
              "max": 500
            },
            {
              "name": "max_pages",
              "label": "Sayfa / slayt sınırı",
              "type": "number",
              "value": "5",
              "min": 1,
              "max": 25
            }
          ]
        },
        {
          "title": "Belge sil",
          "plugin": "documents",
          "action": "delete",
          "approval": "Belge kalıcı olarak silinsin mi?",
          "fields": [
            {
              "name": "document_id",
              "label": "Belge ID",
              "required": true
            }
          ]
        },
        {
          "title": "Belgeyi bilgi tabanına dizinle",
          "plugin": "knowledge",
          "action": "index",
          "approval": "Belge Qdrant bilgi tabanına dizinlensin mi?",
          "fields": [
            {
              "name": "document_id",
              "label": "Belge ID",
              "required": true
            }
          ]
        },
        {
          "title": "Bilgi tabanında ara",
          "plugin": "knowledge",
          "action": "search",
          "fields": [
            {
              "name": "query",
              "label": "Arama",
              "required": true
            },
            {
              "name": "limit",
              "label": "Sınır",
              "type": "number",
              "value": "5",
              "min": 1,
              "max": 20
            }
          ]
        },
        {
          "title": "Bilgi tabanından kaldır",
          "plugin": "knowledge",
          "action": "delete",
          "approval": "Belge bilgi tabanından kaldırılsın mı?",
          "fields": [
            {
              "name": "document_id",
              "label": "Belge ID",
              "required": true
            }
          ]
        },
        {
          "title": "Belge analizi (LangGraph)",
          "plugin": "analysis",
          "action": "run",
          "approval": "Belge yerel modelle analiz edilsin mi?",
          "fields": [
            {
              "name": "document_id",
              "label": "Belge ID",
              "required": true
            },
            {
              "name": "question",
              "label": "Soru",
              "type": "textarea",
              "required": true,
              "value": "Mimariyi, giriş noktalarını, bağımlılıkları, güven sınırlarını ve riskleri özetle."
            },
            {
              "name": "model",
              "label": "Model (boş = otomatik)"
            }
          ]
        }
      ]
    },
    {
      "id": "tasks",
      "label": "Görevler",
      "forms": [
        {
          "title": "Görev taslağı (plan)",
          "plugin": "__task_draft__",
          "action": "draft",
          "fields": [
            {
              "name": "request",
              "label": "İstek",
              "type": "textarea",
              "required": true,
              "maxLength": 4000
            },
            {
              "name": "model",
              "label": "Model (boş = otomatik)"
            }
          ]
        },
        {
          "title": "Görev oluştur",
          "plugin": "tasks",
          "action": "create",
          "fields": [
            {
              "name": "request",
              "label": "İstek",
              "type": "textarea",
              "required": true
            },
            {
              "name": "steps",
              "label": "Adımlar (satır başına bir)",
              "type": "lines",
              "required": true,
              "maxLines": 20
            }
          ]
        },
        {
          "title": "Görevler",
          "plugin": "tasks",
          "action": "list",
          "fields": [
            {
              "name": "limit",
              "label": "Sınır",
              "type": "number",
              "value": "50",
              "min": 1,
              "max": 100
            }
          ]
        },
        {
          "title": "Görev ayrıntısı",
          "plugin": "tasks",
          "action": "get",
          "fields": [
            {
              "name": "task_id",
              "label": "Görev ID",
              "required": true
            }
          ]
        },
        {
          "title": "Görevi onayla",
          "plugin": "tasks",
          "action": "approve",
          "approval": "Görev planı onaylansın mı?",
          "fields": [
            {
              "name": "task_id",
              "label": "Görev ID",
              "required": true
            }
          ]
        },
        {
          "title": "Adım durumu",
          "plugin": "tasks",
          "action": "update_step",
          "approval": "Adım durumu güncellensin mi?",
          "fields": [
            {
              "name": "task_id",
              "label": "Görev ID",
              "required": true
            },
            {
              "name": "step_index",
              "label": "Adım no",
              "type": "number",
              "value": "0",
              "min": 0,
              "max": 50
            },
            {
              "name": "status",
              "label": "Durum",
              "type": "select",
              "options": [
                "in_progress",
                "completed",
                "blocked",
                "pending"
              ]
            },
            {
              "name": "evidence",
              "label": "Kanıt / not",
              "type": "textarea"
            }
          ]
        },
        {
          "title": "Görevi doğrula",
          "plugin": "tasks",
          "action": "verify",
          "fields": [
            {
              "name": "task_id",
              "label": "Görev ID",
              "required": true
            }
          ]
        },
        {
          "title": "Görevi otonom çalıştır",
          "plugin": "autonomous_runner",
          "action": "run",
          "approval": "Görev otonom çalıştırılsın mı? Dosyalar yalnızca agent_sandbox içine yazılır.",
          "fields": [
            {
              "name": "task_id",
              "label": "Görev ID",
              "required": true
            },
            {
              "name": "model",
              "label": "Model (boş = otomatik)"
            },
            {
              "name": "workspace_edits",
              "label": "Elle düzenlemeler (JSON dizi; otomatik kod yazımı kapalıyken kullanılır)",
              "type": "json",
              "placeholder": "[{\"path\": \"agent_sandbox/example.py\", \"content\": \"...\"}]"
            },
            {
              "name": "auto_code",
              "label": "Otomatik kod yazımı (model dosyaları yazar, testler geçene kadar en fazla 3 deneme)",
              "type": "checkbox"
            },
            {
              "name": "test_command",
              "label": "Davranış testi komutu (JSON dizi; yalnızca sözdizimi kontrolü yetmez, örn. [\"python\", \"-m\", \"pytest\"])",
              "type": "json",
              "placeholder": "[\"python\", \"-m\", \"pytest\", \"agent_sandbox/tests\"]"
            }
          ]
        },
        {
          "title": "Otonom çalıştırma durumu",
          "plugin": "autonomous_runner",
          "action": "status",
          "fields": [
            {
              "name": "runner_id",
              "label": "Çalıştırma ID",
              "required": true
            }
          ]
        },
        {
          "title": "Çalıştırmayı iptal et",
          "plugin": "autonomous_runner",
          "action": "cancel",
          "approval": "Otonom çalıştırma iptal edilsin mi?",
          "fields": [
            {
              "name": "runner_id",
              "label": "Çalıştırma ID",
              "required": true
            }
          ]
        },
        {
          "title": "Adım için değişiklik öner (Qwen)",
          "plugin": "task_assistant",
          "action": "propose_change",
          "approval": "Yerel model bu adım için dosya değişikliği önersin mi? (dosyaya yazılmaz)",
          "fields": [
            {
              "name": "task_id",
              "label": "Görev ID",
              "required": true
            },
            {
              "name": "step_index",
              "label": "Adım no",
              "type": "number",
              "value": "0",
              "min": 0,
              "max": 50
            },
            {
              "name": "path",
              "label": "Dosya yolu",
              "required": true
            },
            {
              "name": "context_paths",
              "label": "Bağlam dosyaları",
              "type": "lines",
              "maxLines": 10
            },
            {
              "name": "instruction",
              "label": "Talimat",
              "type": "textarea",
              "required": true
            },
            {
              "name": "model",
              "label": "Model (boş = otomatik)"
            }
          ]
        },
        {
          "title": "Terk edilmiş eski görevleri arşivle ve kapat",
          "plugin": "tasks",
          "action": "archive_stale",
          "approval": "Belirtilen süreden eski yarım kalan görevler denetim iziyle arşivlenip kapatılsın mı? (kayıt silinmez)",
          "fields": [
            {
              "name": "stale_hours",
              "label": "Eskilik eşiği (saat)",
              "type": "number",
              "value": "12",
              "min": 0,
              "max": 8760,
              "step": 1
            }
          ]
        }
      ]
    },
    {
      "id": "workspace",
      "label": "Çalışma alanı (proje içi)",
      "forms": [
        {
          "title": "Proje içindeki dosyaları listele",
          "plugin": "workspace",
          "action": "list",
          "fields": [
            {
              "name": "path",
              "label": "Proje içi göreli klasör",
              "value": "."
            }
          ]
        },
        {
          "title": "Proje içindeki dosyayı oku",
          "plugin": "workspace",
          "action": "read",
          "fields": [
            {
              "name": "path",
              "label": "Proje içi göreli dosya yolu",
              "required": true
            }
          ]
        },
        {
          "title": "Proje içi dosyanın yazma önizlemesi",
          "plugin": "workspace",
          "action": "preview_write",
          "fields": [
            {
              "name": "path",
              "label": "Proje içi göreli dosya yolu",
              "required": true
            },
            {
              "name": "content",
              "label": "Yeni içerik",
              "type": "textarea",
              "required": true
            }
          ]
        },
        {
          "title": "Proje içi göreli yola dosya yaz (masaüstü için Windows host)",
          "plugin": "workspace",
          "action": "write",
          "approval": "Dosya yazılsın mı? (yedek alınır)",
          "fields": [
            {
              "name": "path",
              "label": "Proje içi göreli yol; Windows masaüstü yolu değil",
              "required": true
            },
            {
              "name": "content",
              "label": "İçerik",
              "type": "textarea",
              "required": true
            },
            {
              "name": "expected_sha256",
              "label": "Beklenen SHA-256 (önizlemeden)"
            }
          ]
        },
        {
          "title": "Komut çalıştır",
          "plugin": "workspace",
          "action": "run",
          "approval": "Komut çalışma alanında çalıştırılsın mı?",
          "fields": [
            {
              "name": "command",
              "label": "Komut argümanları (her satıra bir argüman, örn: python / -m / pytest)",
              "type": "lines",
              "maxLines": 32,
              "required": true
            },
            {
              "name": "timeout_seconds",
              "label": "Zaman aşımı (sn)",
              "type": "number",
              "value": "120",
              "min": 1,
              "max": 900
            }
          ]
        },
        {
          "title": "Yedekten geri al",
          "plugin": "workspace",
          "action": "rollback",
          "approval": "Dosya yedekten geri alınsın mı?",
          "fields": [
            {
              "name": "backup_id",
              "label": "Yedek ID",
              "required": true
            }
          ]
        },
        {
          "title": "Kod grafiği oluştur",
          "plugin": "codegraph",
          "action": "build",
          "fields": []
        },
        {
          "title": "Kod grafiğinde ara",
          "plugin": "codegraph",
          "action": "search",
          "fields": [
            {
              "name": "query",
              "label": "Arama",
              "required": true
            },
            {
              "name": "limit",
              "label": "Sınır",
              "type": "number",
              "value": "50",
              "min": 1,
              "max": 200
            }
          ]
        },
        {
          "title": "Kod grafiğinde yol",
          "plugin": "codegraph",
          "action": "path",
          "fields": [
            {
              "name": "source",
              "label": "Kaynak",
              "required": true
            },
            {
              "name": "target",
              "label": "Hedef",
              "required": true
            }
          ]
        },
        {
          "title": "Tanılama taraması",
          "plugin": "diagnostics",
          "action": "scan",
          "fields": []
        }
      ]
    },
    {
      "id": "research",
      "label": "Araştırma",
      "forms": [
        {
          "title": "Web'de ara",
          "plugin": "research",
          "action": "search",
          "fields": [
            {
              "name": "query",
              "label": "Arama",
              "required": true
            },
            {
              "name": "limit",
              "label": "Sınır",
              "type": "number",
              "value": "5",
              "min": 1,
              "max": 10
            }
          ]
        },
        {
          "title": "Web sayfası / URL içeriğini oku",
          "plugin": "research",
          "action": "fetch_url",
          "approval": "Verilen açık web adresi indirilip metni okunsun mu?",
          "fields": [
            {
              "name": "url",
              "label": "Açık HTTP/HTTPS adresi",
              "type": "url",
              "required": true
            }
          ]
        },
        {
          "title": "Kaynaklı araştırma başlat",
          "plugin": "research",
          "action": "start",
          "approval": "Verilen adresler indirilip yerel modelle araştırma yapılsın mı?",
          "fields": [
            {
              "name": "question",
              "label": "Soru",
              "type": "textarea",
              "required": true
            },
            {
              "name": "urls",
              "label": "Adresler (satır başına bir)",
              "type": "lines",
              "required": true,
              "maxLines": 10
            },
            {
              "name": "model",
              "label": "Model (boş = otomatik)"
            }
          ]
        },
        {
          "title": "GitHub depolarında araştır",
          "plugin": "research",
          "action": "start_github",
          "approval": "GitHub depoları okunup araştırma yapılsın mı?",
          "fields": [
            {
              "name": "question",
              "label": "Soru",
              "type": "textarea",
              "required": true
            },
            {
              "name": "repositories",
              "label": "Depolar (owner/name)",
              "type": "lines",
              "required": true,
              "maxLines": 10
            },
            {
              "name": "model",
              "label": "Model (boş = otomatik)"
            }
          ]
        },
        {
          "title": "GitHub deposu kaynak ağacı, AST, bağımlılık ve güvenlik analizi",
          "plugin": "research",
          "action": "analyze_github_code",
          "approval": "Seçilen genel GitHub deposunun dosya ağacı ve kaynak kodları statik incelensin mi? (klonlanmaz)",
          "fields": [
            {
              "name": "repository",
              "label": "Depo (owner/repo veya https://github.com/owner/repo)",
              "required": true,
              "maxLength": 200
            },
            {
              "name": "ref",
              "label": "Dal / etiket (boş = varsayılan dal)",
              "maxLength": 120
            },
            {
              "name": "max_files",
              "label": "İncelenecek maksimum dosya",
              "type": "number",
              "value": "6",
              "min": 1,
              "max": 10
            },
            {
              "name": "focus_paths",
              "label": "Öncelikli dosya yolları (satır başına)",
              "type": "lines",
              "maxLines": 10
            },
            {
              "name": "summarize_with_model",
              "label": "Yerel Qwen ile kaynaklı mimari özet de üret",
              "type": "checkbox"
            }
          ]
        },
        {
          "title": "Araştırmayı hafızaya kaydet",
          "plugin": "research",
          "action": "save_to_memory",
          "approval": "Araştırma sonucu hafızaya kaydedilsin mi?",
          "fields": [
            {
              "name": "job_id",
              "label": "İş ID",
              "required": true
            }
          ]
        },
        {
          "title": "Sayfa incele (tarayıcı)",
          "plugin": "browser",
          "action": "inspect",
          "approval": "Sayfa tarayıcıda açılıp incelensin mi?",
          "fields": [
            {
              "name": "url",
              "label": "Adres",
              "type": "url",
              "required": true
            }
          ]
        },
        {
          "title": "İkili dosya incele (PE lab)",
          "plugin": "binary_analysis",
          "action": "inspect",
          "approval": "Dosya statik olarak incelensin mi? (çalıştırılmaz)",
          "fields": [
            {
              "name": "file",
              "label": "EXE/DLL/ELF",
              "type": "file",
              "required": true,
              "maxBytes": 10000000
            }
          ]
        }
      ]
    },
    {
      "id": "repo_watch",
      "label": "Repo izleme",
      "forms": [
        {
          "title": "İzlenen depolar",
          "plugin": "repo_watch",
          "action": "list",
          "fields": []
        },
        {
          "title": "Depo ekle",
          "plugin": "repo_watch",
          "action": "add",
          "approval": "Depo izlemeye eklensin mi?",
          "fields": [
            {
              "name": "repository",
              "label": "Depo (owner/name)",
              "required": true
            }
          ]
        },
        {
          "title": "Güncelleme kontrolü",
          "plugin": "repo_watch",
          "action": "check",
          "approval": "GitHub'dan güncelleme kontrol edilsin mi?",
          "fields": [
            {
              "name": "repository",
              "label": "Depo",
              "required": true
            }
          ]
        },
        {
          "title": "README anlık görüntüsü",
          "plugin": "repo_watch",
          "action": "snapshot_readme",
          "approval": "README indirilsin mi?",
          "fields": [
            {
              "name": "repository",
              "label": "Depo",
              "required": true
            }
          ]
        },
        {
          "title": "Dosya anlık görüntüsü",
          "plugin": "repo_watch",
          "action": "snapshot_files",
          "approval": "Dosyalar indirilsin mi?",
          "fields": [
            {
              "name": "repository",
              "label": "Depo",
              "required": true
            },
            {
              "name": "paths",
              "label": "Yollar",
              "type": "lines",
              "required": true,
              "maxLines": 20
            }
          ]
        },
        {
          "title": "Depoyu kaldır",
          "plugin": "repo_watch",
          "action": "remove",
          "approval": "Depo izlemeden kaldırılsın mı?",
          "fields": [
            {
              "name": "repository",
              "label": "Depo",
              "required": true
            }
          ]
        },
        {
          "title": "Otomatik kontrol durumu",
          "plugin": "repo_watch",
          "action": "polling_status",
          "fields": []
        },
        {
          "title": "Otomatik kontrolü ayarla",
          "plugin": "repo_watch",
          "action": "configure_polling",
          "approval": "Otomatik kontrol ayarı değiştirilsin mi?",
          "fields": [
            {
              "name": "enabled",
              "label": "Etkin",
              "type": "checkbox"
            },
            {
              "name": "interval_minutes",
              "label": "Aralık (dk)",
              "type": "number",
              "value": "60",
              "min": 5,
              "max": 1440
            }
          ]
        }
      ]
    },
    {
      "id": "cloud",
      "label": "Bulut API",
      "forms": [
        {
          "title": "Sağlayıcılar",
          "plugin": "cloud_providers",
          "action": "catalog",
          "fields": []
        },
        {
          "title": "API anahtarı kaydet",
          "plugin": "cloud_providers",
          "action": "save_key",
          "approval": "Bulut sağlayıcı API anahtarı kaydedilsin mi?",
          "fields": [
            {
              "name": "provider",
              "label": "Sağlayıcı ID (örn: anthropic, openai, gemini)",
              "required": true
            },
            {
              "name": "api_key",
              "label": "API anahtarı",
              "type": "password",
              "required": true
            },
            {
              "name": "model",
              "label": "Varsayılan model ID (opsiyonel)",
              "maxLength": 200
            }
          ]
        },
        {
          "title": "API anahtarını kaldır",
          "plugin": "cloud_providers",
          "action": "remove_key",
          "approval": "Sağlayıcının kayıtlı anahtarı silinsin mi?",
          "fields": [
            {
              "name": "provider",
              "label": "Sağlayıcı ID",
              "required": true
            }
          ]
        },
        {
          "title": "Modeller",
          "plugin": "cloud_providers",
          "action": "models",
          "fields": [
            {
              "name": "provider",
              "label": "Sağlayıcı ID",
              "required": true
            }
          ]
        },
        {
          "title": "Birden çok modele danış",
          "plugin": "cloud_providers",
          "action": "consult",
          "approval": "Soru seçili bulut sağlayıcılarına gönderilsin mi?",
          "fields": [
            {
              "name": "providers",
              "label": "Sağlayıcılar (satır başına)",
              "type": "lines",
              "required": true,
              "maxLines": 6
            },
            {
              "name": "task",
              "label": "Görev türü",
              "type": "select",
              "options": [
                "info",
                "code",
                "review",
                "debug"
              ]
            },
            {
              "name": "message",
              "label": "Soru",
              "type": "textarea",
              "required": true
            }
          ]
        }
      ]
    },
    {
      "id": "skills",
      "label": "Beceriler & Uzman Ajanlar (replica / agency-agents)",
      "forms": [
        {
          "title": "Önerilen beceri ve ajan paketleri",
          "plugin": "skills",
          "action": "sources",
          "fields": []
        },
        {
          "title": "Beceri veya uzman ajan paketi kur (GitHub)",
          "plugin": "skills",
          "action": "install",
          "approval": "Beceri paketi GitHub'dan indirilip /data/skills altına kurulsun mu?",
          "fields": [
            {
              "name": "repo",
              "label": "Depo",
              "value": "msitarzewski/agency-agents",
              "required": true
            },
            {
              "name": "ref",
              "label": "Dal/etiket",
              "value": "main"
            }
          ]
        },
        {
          "title": "Kurulu uzman departmanlar (Agency-Agents)",
          "plugin": "skills",
          "action": "divisions",
          "fields": []
        },
        {
          "title": "Beceri ve uzman ajan ara",
          "plugin": "skills",
          "action": "search",
          "fields": [
            {
              "name": "query",
              "label": "Arama (örn: reality, firmware, security)",
              "maxLength": 200
            },
            {
              "name": "division",
              "label": "Departman filtresi (örn: engineering, security, testing)",
              "maxLength": 80
            },
            {
              "name": "limit",
              "label": "Sınır",
              "type": "number",
              "value": "50",
              "min": 1,
              "max": 500
            }
          ]
        },
        {
          "title": "Kurulu beceriler",
          "plugin": "skills",
          "action": "list",
          "fields": []
        },
        {
          "title": "Beceri ayrıntısı",
          "plugin": "skills",
          "action": "get",
          "fields": [
            {
              "name": "skill",
              "label": "Beceri (paket:ad)",
              "required": true,
              "placeholder": "replica-skill:replica-recon"
            }
          ]
        },
        {
          "title": "Beceriyi uygula (Qwen)",
          "plugin": "skills",
          "action": "apply",
          "fields": [
            {
              "name": "skill",
              "label": "Beceri (paket:ad)",
              "required": true,
              "placeholder": "replica-skill:replica-architect"
            },
            {
              "name": "message",
              "label": "İstek",
              "type": "textarea",
              "required": true
            },
            {
              "name": "model",
              "label": "Model (boş = qwen2.5-coder:7b)"
            }
          ]
        }
      ]
    },
    {
      "id": "byox",
      "label": "Build Your Own X",
      "forms": [
        {
          "title": "Kategoriler",
          "plugin": "byox",
          "action": "categories",
          "fields": []
        },
        {
          "title": "Eğitim ara",
          "plugin": "byox",
          "action": "search",
          "fields": [
            {
              "name": "query",
              "label": "Arama"
            },
            {
              "name": "language",
              "label": "Dil",
              "placeholder": "Python"
            },
            {
              "name": "category",
              "label": "Kategori",
              "placeholder": "Database"
            },
            {
              "name": "limit",
              "label": "Sınır",
              "type": "number",
              "value": "50",
              "min": 1,
              "max": 500
            }
          ]
        },
        {
          "title": "Öğrenme planı çıkar (Qwen)",
          "plugin": "byox",
          "action": "plan",
          "fields": [
            {
              "name": "url",
              "label": "Eğitim adresi (aramadan)",
              "type": "url",
              "required": true
            },
            {
              "name": "goal",
              "label": "Hedefim",
              "type": "textarea"
            },
            {
              "name": "model",
              "label": "Model (boş = otomatik)"
            }
          ]
        },
        {
          "title": "Kataloğu yenile",
          "plugin": "byox",
          "action": "refresh",
          "fields": []
        }
      ]
    },
    {
      "id": "graphify",
      "label": "graphify",
      "forms": [
        {
          "title": "Durum",
          "plugin": "graphify",
          "action": "status",
          "fields": []
        },
        {
          "title": "Yerel Python AST ağacından graph.json üret / yenile",
          "plugin": "graphify",
          "action": "build",
          "approval": "Çalışma alanı Python AST ağacı taranıp graphify-out/graph.json güncellensin mi?",
          "fields": []
        },
        {
          "title": "Grafik özeti",
          "plugin": "graphify",
          "action": "summary",
          "fields": [
            {
              "name": "top",
              "label": "En bağlantılı düğüm sayısı",
              "type": "number",
              "value": "15",
              "min": 1,
              "max": 100
            }
          ]
        },
        {
          "title": "Düğüm ara",
          "plugin": "graphify",
          "action": "query",
          "fields": [
            {
              "name": "query",
              "label": "Arama",
              "required": true
            },
            {
              "name": "limit",
              "label": "Sınır",
              "type": "number",
              "value": "20",
              "min": 1,
              "max": 100
            }
          ]
        },
        {
          "title": "Komşular",
          "plugin": "graphify",
          "action": "neighbors",
          "fields": [
            {
              "name": "node",
              "label": "Düğüm",
              "required": true
            },
            {
              "name": "depth",
              "label": "Derinlik",
              "type": "number",
              "value": "1",
              "min": 1,
              "max": 3
            },
            {
              "name": "relation",
              "label": "İlişki (isteğe bağlı)"
            },
            {
              "name": "limit",
              "label": "Sınır",
              "type": "number",
              "value": "50",
              "min": 1,
              "max": 300
            }
          ]
        },
        {
          "title": "En kısa yol",
          "plugin": "graphify",
          "action": "path",
          "fields": [
            {
              "name": "source",
              "label": "Kaynak",
              "required": true
            },
            {
              "name": "target",
              "label": "Hedef",
              "required": true
            },
            {
              "name": "max_hops",
              "label": "En fazla adım",
              "type": "number",
              "value": "8",
              "min": 1,
              "max": 20
            }
          ]
        },
        {
          "title": "GRAPH_REPORT.md",
          "plugin": "graphify",
          "action": "report",
          "fields": []
        }
      ]
    },
    {
      "id": "shopier",
      "label": "Shopier",
      "forms": [
        {
          "title": "Kurulum rehberi",
          "plugin": "shopier",
          "action": "onboarding",
          "fields": []
        },
        {
          "title": "Bağlantı durumu",
          "plugin": "shopier",
          "action": "status",
          "fields": []
        },
        {
          "title": "Bağlantı kur",
          "plugin": "shopier",
          "action": "save_connection",
          "approval": "Shopier token bu cihazda kaydedilsin mi?",
          "fields": [
            {
              "name": "access_token",
              "label": "Personal Access Token / OAuth token",
              "type": "password",
              "required": true,
              "maxLength": 512
            },
            {
              "name": "webhook_token",
              "label": "Webhook token (opsiyonel)",
              "type": "password",
              "maxLength": 512
            }
          ]
        },
        {
          "title": "Bakiye",
          "plugin": "shopier",
          "action": "balance",
          "fields": []
        },
        {
          "title": "Ürünler",
          "plugin": "shopier",
          "action": "products",
          "fields": [
            {
              "name": "limit",
              "label": "Sınır",
              "type": "number",
              "value": "25",
              "min": 1,
              "max": 100
            },
            {
              "name": "page",
              "label": "Sayfa",
              "type": "number",
              "value": "1",
              "min": 1
            },
            {
              "name": "stockStatus",
              "label": "Stok",
              "type": "select",
              "options": [
                "",
                "inStock",
                "outOfStock"
              ]
            }
          ]
        },
        {
          "title": "Siparişler",
          "plugin": "shopier",
          "action": "orders",
          "fields": [
            {
              "name": "limit",
              "label": "Sınır",
              "type": "number",
              "value": "25",
              "min": 1,
              "max": 100
            },
            {
              "name": "page",
              "label": "Sayfa",
              "type": "number",
              "value": "1",
              "min": 1
            },
            {
              "name": "fulfillmentStatus",
              "label": "Durum",
              "type": "select",
              "options": [
                "",
                "unfulfilled",
                "fulfilled"
              ]
            }
          ]
        },
        {
          "title": "Tek sipariş detayı",
          "plugin": "shopier",
          "action": "order",
          "fields": [
            {
              "name": "order_id",
              "label": "Sipariş ID",
              "required": true,
              "maxLength": 200
            }
          ]
        },
        {
          "title": "Siparişi tamamla (fulfilled)",
          "plugin": "shopier",
          "action": "complete_order",
          "approval": "Seçili Shopier siparişi tamamlandı olarak işaretlensin mi?",
          "fields": [
            {
              "name": "order_id",
              "label": "Sipariş ID",
              "required": true,
              "maxLength": 200
            }
          ]
        },
        {
          "title": "Ödemeler / payout",
          "plugin": "shopier",
          "action": "payouts",
          "fields": [
            {
              "name": "limit",
              "label": "Sınır",
              "type": "number",
              "value": "25",
              "min": 1,
              "max": 100
            },
            {
              "name": "page",
              "label": "Sayfa",
              "type": "number",
              "value": "1",
              "min": 1
            }
          ]
        },
        {
          "title": "Webhook olayları",
          "plugin": "shopier",
          "action": "events",
          "fields": [
            {
              "name": "limit",
              "label": "Sınır",
              "type": "number",
              "value": "50",
              "min": 1,
              "max": 250
            }
          ]
        },
        {
          "title": "Sipariş için lisans üret",
          "plugin": "shopier",
          "action": "issue_license",
          "approval": "Bu Shopier siparişi için VANA1 lisans anahtarı üretilsin mi?",
          "fields": [
            {
              "name": "order_id",
              "label": "Sipariş ID",
              "required": true,
              "maxLength": 200
            },
            {
              "name": "installation_id",
              "label": "Kurulum Kimliği (64 HEX / tireli)",
              "required": true,
              "maxLength": 120
            },
            {
              "name": "customer",
              "label": "Müşteri adı / e-posta",
              "maxLength": 200
            },
            {
              "name": "plan",
              "label": "Plan",
              "type": "select",
              "options": [
                "annual",
                "lifetime",
                "quarterly",
                "monthly"
              ]
            }
          ]
        },
        {
          "title": "Bağlantıyı kaldır",
          "plugin": "shopier",
          "action": "remove_connection",
          "approval": "Shopier token bu cihazdan kaldırılacak. Devam edilsin mi?",
          "fields": []
        }
      ]
    },
    {
      "id": "shopify",
      "label": "Shopify Dropshipping",
      "forms": [
        {
          "title": "Kurulum rehberi ve canlı sayfalar",
          "plugin": "shopify",
          "action": "onboarding",
          "fields": []
        },
        {
          "title": "Bağlantı durumu",
          "plugin": "shopify",
          "action": "status",
          "fields": []
        },
        {
          "title": "Mağaza bağlantısını kaydet",
          "plugin": "shopify",
          "action": "save_connection",
          "approval": "Shopify bağlantı bilgileri bu bilgisayarda 0600 izinli dosyaya kaydedilsin mi?",
          "fields": [
            {
              "name": "shop_domain",
              "label": "Mağaza alanı",
              "required": true,
              "placeholder": "magazaadi.myshopify.com",
              "maxLength": 253
            },
            {
              "name": "access_token",
              "label": "Admin API access token",
              "type": "password",
              "required": true,
              "maxLength": 512
            },
            {
              "name": "webhook_secret",
              "label": "Webhook API secret",
              "type": "password",
              "maxLength": 512
            },
            {
              "name": "api_version",
              "label": "API sürümü",
              "value": "2026-10",
              "maxLength": 16
            },
            {
              "name": "webhook_base_url",
              "label": "Public HTTPS callback ana adresi",
              "placeholder": "https://deep-panda.example.com",
              "type": "url",
              "maxLength": 2048
            }
          ]
        },
        {
          "title": "Bağlantıyı sınırla",
          "plugin": "shopify",
          "action": "test_connection",
          "fields": []
        },
        {
          "title": "Ürünleri listele",
          "plugin": "shopify",
          "action": "list_products",
          "fields": [
            {
              "name": "limit",
              "label": "Sınır",
              "type": "number",
              "value": "50",
              "min": 1,
              "max": 250
            },
            {
              "name": "status",
              "label": "Durum",
              "type": "select",
              "options": [
                "active",
                "draft",
                "archived"
              ]
            }
          ]
        },
        {
          "title": "Ürün önizlemesi",
          "plugin": "shopify",
          "action": "preview_product",
          "fields": [
            {
              "name": "product",
              "label": "Shopify ürün JSON",
              "type": "json",
              "required": true,
              "placeholder": "{\"title\":\"Örnek ürün\",\"status\":\"draft\",\"vendor\":\"Tedarikçi\",\"variants\":[{\"sku\":\"SKU-1\",\"price\":\"249.90\"}]}"
            }
          ]
        },
        {
          "title": "Ürün oluştur",
          "plugin": "shopify",
          "action": "create_product",
          "approval": "Önizlenen ürün Shopify mağazasında oluşturulsun mu?",
          "fields": [
            {
              "name": "product",
              "label": "Shopify ürün JSON",
              "type": "json",
              "required": true
            },
            {
              "name": "idempotency_key",
              "label": "Tekrarsız işlem anahtarı",
              "maxLength": 255
            }
          ]
        },
        {
          "title": "Ürün güncelle",
          "plugin": "shopify",
          "action": "update_product",
          "approval": "Seçili Shopify ürünü güncellensin mi?",
          "fields": [
            {
              "name": "product_id",
              "label": "Ürün ID",
              "type": "number",
              "required": true,
              "min": 1
            },
            {
              "name": "product",
              "label": "Shopify ürün JSON",
              "type": "json",
              "required": true
            },
            {
              "name": "idempotency_key",
              "label": "Tekrarsız işlem anahtarı",
              "maxLength": 255
            }
          ]
        },
        {
          "title": "Stok senkronizasyonu",
          "plugin": "shopify",
          "action": "sync_inventory",
          "approval": "Shopify stok seviyesi bu miktara ayarlansın mı?",
          "fields": [
            {
              "name": "inventory_item_id",
              "label": "Inventory item ID",
              "type": "number",
              "required": true,
              "min": 1
            },
            {
              "name": "location_id",
              "label": "Location ID",
              "type": "number",
              "required": true,
              "min": 1
            },
            {
              "name": "available",
              "label": "Mevcut stok",
              "type": "number",
              "required": true,
              "min": 0,
              "max": 1000000
            },
            {
              "name": "idempotency_key",
              "label": "Tekrarsız işlem anahtarı",
              "maxLength": 255
            }
          ]
        },
        {
          "title": "Siparişleri izle",
          "plugin": "shopify",
          "action": "list_orders",
          "fields": [
            {
              "name": "limit",
              "label": "Sınır",
              "type": "number",
              "value": "50",
              "min": 1,
              "max": 250
            },
            {
              "name": "financial_status",
              "label": "Ödeme durumu",
              "type": "select",
              "options": [
                "paid",
                "pending",
                "authorized",
                "partially_paid",
                "refunded",
                "voided"
              ]
            }
          ]
        },
        {
          "title": "Webhook'ları kaydet",
          "plugin": "shopify",
          "action": "register_webhooks",
          "approval": "Desteklenen Shopify webhook'ları mağazaya kaydedilsin mi?",
          "fields": [
            {
              "name": "topics",
              "label": "Konu başlıkları (satır başına bir)",
              "type": "lines",
              "maxLines": 50
            }
          ]
        },
        {
          "title": "Canlı Shopify olayları",
          "plugin": "shopify",
          "action": "events",
          "fields": [
            {
              "name": "limit",
              "label": "Sınır",
              "type": "number",
              "value": "50",
              "min": 1,
              "max": 250
            },
            {
              "name": "topic",
              "label": "Konu filtresi"
            }
          ]
        },
        {
          "title": "Bağlantıyı kaldır",
          "plugin": "shopify",
          "action": "remove_connection",
          "approval": "Bu cihazdaki Shopify bağlantısı ve gizli anahtar kaldırılacak. Devam edilsin mi?",
          "fields": []
        },
        {
          "title": "Tedarikçi bağlantısını kaydet",
          "plugin": "shopify",
          "action": "save_supplier",
          "approval": "Tedarikçi webhook ve HMAC sırrı kaydedilsin mi?",
          "fields": [
            {
              "name": "name",
              "label": "Tedarikçi adı",
              "required": true,
              "maxLength": 120
            },
            {
              "name": "webhook_url",
              "label": "Sipariş webhook URL",
              "type": "url",
              "required": true
            },
            {
              "name": "secret",
              "label": "HMAC secret",
              "type": "password",
              "maxLength": 512
            }
          ]
        },
        {
          "title": "Tedarikçi feed önizle",
          "plugin": "shopify",
          "action": "preview_supplier_feed",
          "fields": [
            {
              "name": "rows",
              "label": "Ürünler JSON dizisi",
              "type": "json",
              "placeholder": "[{\"sku\":\"SUP-1\",\"title\":\"Ürün\",\"cost\":\"100\",\"stock\":25,\"image_url\":\"https://...\"}]"
            },
            {
              "name": "feed_url",
              "label": "Public CSV/JSON feed URL",
              "type": "url"
            },
            {
              "name": "margin_percent",
              "label": "Marj yüzdesi",
              "type": "number",
              "value": "40",
              "min": 0,
              "max": 1000
            },
            {
              "name": "publish",
              "label": "Senkronizasyon sonrası yayınla",
              "type": "checkbox"
            }
          ]
        },
        {
          "title": "Feed'i Shopify'a eşle ve senkronla",
          "plugin": "shopify",
          "action": "sync_supplier_feed",
          "approval": "Önizlenen tedarikçi ürünleri SKU üzerinden Shopify'da oluşturulacak/güncellenecek. Devam edilsin mi?",
          "fields": [
            {
              "name": "rows",
              "label": "Ürünler JSON dizisi",
              "type": "json"
            },
            {
              "name": "feed_url",
              "label": "Public CSV/JSON feed URL",
              "type": "url"
            },
            {
              "name": "margin_percent",
              "label": "Marj yüzdesi",
              "type": "number",
              "value": "40",
              "min": 0,
              "max": 1000
            },
            {
              "name": "publish",
              "label": "Senkronizasyon sonrası yayınla",
              "type": "checkbox"
            },
            {
              "name": "idempotency_prefix",
              "label": "Tekrarsız batch kimliği",
              "maxLength": 200
            }
          ]
        },
        {
          "title": "Ödenmiş siparişleri tedarikçiye hazırla",
          "plugin": "shopify",
          "action": "supplier_order_preview",
          "fields": [
            {
              "name": "limit",
              "label": "Sipariş sınırı",
              "type": "number",
              "value": "20",
              "min": 1,
              "max": 100
            }
          ]
        },
        {
          "title": "Siparişleri tedarikçiye gönder",
          "plugin": "shopify",
          "action": "dispatch_supplier_orders",
          "approval": "Ödenmiş siparişlerin SKU ve miktarları tedarikçi webhook'una gönderilecek. Müşteri adresi varsayılan olarak gönderilmez. Devam edilsin mi?",
          "fields": [
            {
              "name": "limit",
              "label": "Sipariş sınırı",
              "type": "number",
              "value": "20",
              "min": 1,
              "max": 100
            }
          ]
        },
        {
          "title": "Dropshipping otomasyon raporu",
          "plugin": "shopify",
          "action": "automation_report",
          "fields": []
        }
      ]
    },
    {
      "id": "self_evolution",
      "label": "Canlı Eklenti Sentezleyici",
      "forms": [
        {
          "title": "Yeni eklenti sentezle",
          "plugin": "self_evolution",
          "action": "synthesize",
          "approval": "Yeni Python eklentisi çalışma anında sisteme monte edilsin mi?",
          "fields": [
            {
              "name": "plugin_id",
              "label": "Eklenti kimliği (örn: my_tool)",
              "required": true,
              "maxLength": 64
            },
            {
              "name": "display_name",
              "label": "Görünen ad",
              "maxLength": 100
            },
            {
              "name": "description",
              "label": "Açıklama",
              "maxLength": 200
            },
            {
              "name": "code",
              "label": "Python kodu",
              "type": "textarea",
              "required": true,
              "maxLength": 100000
            }
          ]
        },
        {
          "title": "Sentezlenmiş eklentileri listele",
          "plugin": "self_evolution",
          "action": "list_synthesized",
          "fields": []
        },
        {
          "title": "Sentezlenmiş eklentileri yeniden yükle",
          "plugin": "self_evolution",
          "action": "load_all",
          "approval": "Diskteki sentezlenmiş dinamik eklentiler çalışma zamanına yüklensin mi?",
          "fields": []
        },
        {
          "title": "Sentezlenmiş eklentiyi kaldır",
          "plugin": "self_evolution",
          "action": "remove_synthesized",
          "approval": "Dinamik eklenti sistemden kaldırılsın mı?",
          "fields": [
            {
              "name": "plugin_id",
              "label": "Eklenti kimliği",
              "required": true,
              "maxLength": 64
            }
          ]
        }
      ]
    },
    {
      "id": "venture_factory",
      "label": "Otonom Yazılım Fabrikası",
      "forms": [
        {
          "title": "Yeni mikro-girişim oluştur",
          "plugin": "venture_factory",
          "action": "create_venture",
          "approval": "Yeni yazılım girişimi dosyaları oluşturulsun mu?",
          "fields": [
            {
              "name": "name",
              "label": "Girişim kısa adı (örn: pdf_pro)",
              "required": true,
              "maxLength": 64
            },
            {
              "name": "title",
              "label": "Ürün başlığı",
              "maxLength": 100
            },
            {
              "name": "description",
              "label": "Ürün açıklaması",
              "maxLength": 500
            },
            {
              "name": "price_try",
              "label": "Fiyat (TRY)",
              "type": "number",
              "value": "299",
              "min": 1,
              "max": 100000
            },
            {
              "name": "plan",
              "label": "Lisans planı",
              "type": "select",
              "options": [
                "annual",
                "lifetime",
                "quarterly",
                "monthly"
              ]
            },
            {
              "name": "use_ai",
              "label": "Ortak Hibrit AI Konseyi ile uygulama kodu üret",
              "type": "checkbox"
            },
            {
              "name": "app_code",
              "label": "Özel Python kodu (opsiyonel)",
              "type": "textarea",
              "maxLength": 100000
            }
          ]
        },
        {
          "title": "Girişimi paketle (ZIP)",
          "plugin": "venture_factory",
          "action": "package_venture",
          "fields": [
            {
              "name": "name",
              "label": "Girişim kısa adı",
              "required": true,
              "maxLength": 64
            }
          ]
        },
        {
          "title": "Bağımsız tek dosya EXE derle (PyInstaller)",
          "plugin": "venture_factory",
          "action": "build_venture_exe",
          "approval": "Girişim PyInstaller ile bağımsız .exe dosyası olarak derlensin mi?",
          "fields": [
            {
              "name": "name",
              "label": "Girişim kısa adı",
              "required": true,
              "maxLength": 64
            }
          ]
        },
        {
          "title": "Gumroad Global USD dijital satış paketi üret",
          "plugin": "venture_factory",
          "action": "build_gumroad_bundle",
          "approval": "Gizli dosya filtreli Gumroad USD dijital satış arşivi ve ilan metni üretilsin mi?",
          "fields": [
            {
              "name": "name",
              "label": "Girişim kısa adı",
              "required": true,
              "maxLength": 64
            },
            {
              "name": "price_usd",
              "label": "Satış fiyatı (USD)",
              "type": "number",
              "value": "29",
              "min": 1,
              "max": 10000,
              "step": "any"
            },
            {
              "name": "permalink",
              "label": "Gumroad kısa bağlantı kodu (opsiyonel)",
              "maxLength": 80
            },
            {
              "name": "tier",
              "label": "Eşleşen SaaS katmanı",
              "type": "select",
              "options": [
                "pro",
                "enterprise",
                "lifetime"
              ]
            }
          ]
        },
        {
          "title": "Girişimi mağazada yayınla",
          "plugin": "venture_factory",
          "action": "publish_venture",
          "approval": "Yazılım mağazada satışa çıkarılsın mı?",
          "fields": [
            {
              "name": "name",
              "label": "Girişim kısa adı",
              "required": true,
              "maxLength": 64
            },
            {
              "name": "platform",
              "label": "Platform",
              "type": "select",
              "options": [
                "shopier",
                "shopify",
                "gumroad"
              ]
            }
          ]
        },
        {
          "title": "Girişimleri listele",
          "plugin": "venture_factory",
          "action": "list_ventures",
          "fields": []
        },
        {
          "title": "NEXUS ürün, fiyatlandırma ve lansman hazırlık denetimi",
          "plugin": "venture_factory",
          "action": "nexus_readiness",
          "fields": [
            {
              "name": "name",
              "label": "Girişim kısa adı",
              "required": true,
              "maxLength": 64
            }
          ]
        }
      ]
    },
    {
      "id": "clean_room_clone",
      "label": "Tersine Mühendislik, YARA & Klonlama",
      "forms": [
        {
          "title": "Yerleşik + özel YARA tehdit kurallarını listele",
          "plugin": "binary_analysis",
          "action": "list_yara_rules",
          "fields": []
        },
        {
          "title": "YARA kural motoruyla binary / betik tehdit taraması yap",
          "plugin": "binary_analysis",
          "action": "yara_scan",
          "approval": "Seçilen dosya statik YARA tehdit ve kalıcılık kurallarıyla taransın mı? (çalıştırılmaz)",
          "fields": [
            {
              "name": "file",
              "label": "Taranacak binary / betik dosyası",
              "type": "file",
              "required": true,
              "maxBytes": 10000000
            },
            {
              "name": "inline_yara_rule",
              "label": "Ek anlık YARA kuralı (opsiyonel)",
              "type": "textarea",
              "maxLength": 30000
            }
          ]
        },
        {
          "title": "Özel YARA tehdit kuralı kaydet",
          "plugin": "binary_analysis",
          "action": "save_yara_rule",
          "approval": "Bu özel YARA kural dosyası derlenip kalıcı kurallara eklensin mi?",
          "fields": [
            {
              "name": "rule_file",
              "label": "Kural dosya adı (örn: custom_loader.yar)",
              "required": true,
              "maxLength": 80
            },
            {
              "name": "rule_text",
              "label": "YARA kural kaynağı",
              "type": "textarea",
              "required": true,
              "maxLength": 50000
            }
          ]
        },
        {
          "title": "Benzer uygulamalarla kıyasla & sağlamlaştırma seçenekleri",
          "plugin": "binary_analysis",
          "action": "benchmark_similar",
          "approval": "İkili dosya parmak izi referans uygulamalarla kıyaslanıp 3 mimari seçenek çıkarılsın mı?",
          "fields": [
            {
              "name": "file",
              "label": "PE / ELF / Mach-O binary dosyası",
              "type": "file",
              "required": true,
              "maxBytes": 10000000
            }
          ]
        },
        {
          "title": "Temiz klonlama spesifikasyonu çıkar",
          "plugin": "binary_analysis",
          "action": "reengineer_spec",
          "approval": "Binary analiziyle temiz oda spesifikasyonu çıkarılsın mı?",
          "fields": [
            {
              "name": "file",
              "label": "PE / ELF / Mach-O binary dosyası",
              "type": "file",
              "required": true,
              "maxBytes": 10000000
            }
          ]
        },
        {
          "title": "Seçenekli sağlamlaştırılmış Clean-Room klon üret",
          "plugin": "binary_analysis",
          "action": "clone_software",
          "approval": "Seçilen mimariyle sağlamlaştırılmış Clean-Room klon projesi oluşturulsun mu?",
          "fields": [
            {
              "name": "file",
              "label": "PE / ELF / Mach-O binary dosyası",
              "type": "file",
              "required": true,
              "maxBytes": 10000000
            },
            {
              "name": "variant",
              "label": "Mimari seçeneği",
              "type": "select",
              "options": [
                "auto",
                "cli_hardened",
                "desktop_studio",
                "service_api"
              ]
            }
          ]
        }
      ]
    },
    {
      "id": "windows_watchdog",
      "label": "Windows Bağışıklık Sistemi (Watchdog)",
      "forms": [
        {
          "title": "Bağışıklık durumu",
          "plugin": "windows_watchdog",
          "action": "status",
          "fields": []
        },
        {
          "title": "Süreci izlemeye al",
          "plugin": "windows_watchdog",
          "action": "watch_process",
          "approval": "Bu süreç ve yeniden başlatma komutu Watchdog izlemesine kaydedilsin mi?",
          "fields": [
            {
              "name": "name",
              "label": "Süreç / Servis adı",
              "required": true,
              "maxLength": 100
            },
            {
              "name": "command",
              "label": "Yeniden başlatma komutu",
              "required": true,
              "maxLength": 500
            },
            {
              "name": "source_root",
              "label": "Kaynak kod dizini",
              "maxLength": 500
            }
          ]
        },
        {
          "title": "Süreç izlemeyi durdur",
          "plugin": "windows_watchdog",
          "action": "unwatch_process",
          "fields": [
            {
              "name": "name",
              "label": "Süreç / Servis adı",
              "required": true,
              "maxLength": 100
            }
          ]
        },
        {
          "title": "Çökme olayı kaydet",
          "plugin": "windows_watchdog",
          "action": "report_incident",
          "fields": [
            {
              "name": "process_name",
              "label": "Süreç adı",
              "required": true,
              "maxLength": 100
            },
            {
              "name": "exit_code",
              "label": "Çıkış kodu",
              "type": "number",
              "value": "1",
              "min": -255,
              "max": 255
            },
            {
              "name": "stderr",
              "label": "Hata izi (Traceback)",
              "type": "textarea",
              "required": true,
              "maxLength": 3000
            }
          ]
        },
        {
          "title": "Çöken süreci onar ve başlat",
          "plugin": "windows_watchdog",
          "action": "heal_incident",
          "approval": "Koddaki hata otomatik yamalanıp süreç yeniden başlatılsın mı?",
          "fields": [
            {
              "name": "incident_id",
              "label": "Olay kimliği (inc-...)",
              "required": true,
              "maxLength": 100
            }
          ]
        },
        {
          "title": "Çökme geçmişini listele",
          "plugin": "windows_watchdog",
          "action": "incidents",
          "fields": [
            {
              "name": "limit",
              "label": "Sınır",
              "type": "number",
              "value": "20",
              "min": 1,
              "max": 100
            }
          ]
        },
        {
          "title": "Süreç tablosunu şimdi kontrol et (Poll)",
          "plugin": "windows_watchdog",
          "action": "poll_once",
          "approval": "İzlenen süreçler kontrol edilsin mi?",
          "fields": [
            {
              "name": "auto_restart",
              "label": "Düşen süreci otomatik yeniden başlat (onay ister)",
              "type": "checkbox"
            }
          ]
        },
        {
          "title": "Aktif arka plan izleyiciyi (Daemon) yapılandır",
          "plugin": "windows_watchdog",
          "action": "configure_daemon",
          "approval": "Arka plan Watchdog süreç izleyicisi ayarı güncellensin mi?",
          "fields": [
            {
              "name": "enabled",
              "label": "Periyodik arka plan izleme etkin",
              "type": "checkbox"
            },
            {
              "name": "interval_seconds",
              "label": "Tarama aralığı (sn)",
              "type": "number",
              "value": "30",
              "min": 10,
              "max": 3600
            },
            {
              "name": "auto_restart",
              "label": "Düşen süreci otomatik başlat",
              "type": "checkbox"
            }
          ]
        }
      ]
    },
    {
      "id": "scada_studio",
      "label": "SCADA & Endüstriyel Kart Programlama",
      "forms": [
        {
          "title": "Desteklenen endüstriyel SCADA kartları ve hazır şablonlar",
          "plugin": "scada_studio",
          "action": "board_profiles",
          "fields": []
        },
        {
          "title": "Canlı SCADA NAMUR NE43 telemetri, kadran ve SVG trend simülasyonu",
          "plugin": "scada_studio",
          "action": "simulate_live_telemetry",
          "fields": [
            {
              "name": "board_id",
              "label": "Hedef SCADA kartı",
              "type": "select",
              "options": [
                "stm32_rs485_rtu",
                "esp32_eth_modbus_rtu",
                "arduino_opta_plc",
                "rp2040_can_rs485_io",
                "openplc_iec61131_softplc"
              ]
            },
            {
              "name": "preset",
              "label": "Endüstriyel şablon",
              "type": "select",
              "options": [
                "pump_pressure_station",
                "thermal_oven_zone",
                "conveyor_reversing_drive"
              ]
            },
            {
              "name": "fault_mode",
              "label": "Senaryo / hata enjeksiyonu",
              "type": "select",
              "options": [
                "normal_pid",
                "wire_break_fault",
                "overrange_spike",
                "hihi_thermal_trip",
                "e_stop_emergency"
              ]
            },
            {
              "name": "ticks",
              "label": "Tarama çevrimi sayısı",
              "type": "number",
              "value": "24",
              "min": 6,
              "max": 120
            }
          ]
        },
        {
          "title": "Tek tık SCADA saha devreye alma ve NAMUR NE43 emniyet raporu üret",
          "plugin": "scada_studio",
          "action": "generate_engineering_report",
          "fields": [
            {
              "name": "board_id",
              "label": "Hedef SCADA kartı",
              "type": "select",
              "options": [
                "stm32_rs485_rtu",
                "esp32_eth_modbus_rtu",
                "arduino_opta_plc",
                "rp2040_can_rs485_io",
                "openplc_iec61131_softplc"
              ]
            },
            {
              "name": "preset",
              "label": "Endüstriyel şablon",
              "type": "select",
              "options": [
                "pump_pressure_station",
                "thermal_oven_zone",
                "conveyor_reversing_drive"
              ]
            }
          ]
        },
        {
          "title": "Pin ataması, 4-20mA ölçeklendirme ve Modbus register doğrulama",
          "plugin": "scada_studio",
          "action": "validate_io_map",
          "fields": [
            {
              "name": "board_id",
              "label": "Hedef SCADA kartı",
              "type": "select",
              "options": [
                "stm32_rs485_rtu",
                "esp32_eth_modbus_rtu",
                "arduino_opta_plc",
                "rp2040_can_rs485_io",
                "openplc_iec61131_softplc"
              ]
            },
            {
              "name": "preset",
              "label": "Endüstriyel şablon",
              "type": "select",
              "options": [
                "pump_pressure_station",
                "thermal_oven_zone",
                "conveyor_reversing_drive"
              ]
            },
            {
              "name": "slave_id",
              "label": "Modbus Slave ID (1..247)",
              "type": "number",
              "value": "1",
              "min": 1,
              "max": 247
            },
            {
              "name": "baudrate",
              "label": "RS-485 Baudrate",
              "type": "number",
              "value": "19200",
              "min": 4800,
              "max": 115200
            }
          ]
        },
        {
          "title": "IEC 61131-3 ST + C++ Modbus RTU kart yazılımı üret",
          "plugin": "scada_studio",
          "action": "generate_firmware",
          "fields": [
            {
              "name": "board_id",
              "label": "Hedef SCADA kartı",
              "type": "select",
              "options": [
                "stm32_rs485_rtu",
                "esp32_eth_modbus_rtu",
                "arduino_opta_plc",
                "rp2040_can_rs485_io",
                "openplc_iec61131_softplc"
              ]
            },
            {
              "name": "preset",
              "label": "Endüstriyel şablon",
              "type": "select",
              "options": [
                "pump_pressure_station",
                "thermal_oven_zone",
                "conveyor_reversing_drive"
              ]
            },
            {
              "name": "title",
              "label": "Proje başlığı",
              "maxLength": 160
            },
            {
              "name": "slave_id",
              "label": "Modbus Slave ID",
              "type": "number",
              "value": "1",
              "min": 1,
              "max": 247
            },
            {
              "name": "baudrate",
              "label": "RS-485 Baudrate",
              "type": "number",
              "value": "19200",
              "min": 4800,
              "max": 115200
            },
            {
              "name": "scan_ms",
              "label": "Tarama döngüsü (ms)",
              "type": "number",
              "value": "20",
              "min": 2,
              "max": 5000
            },
            {
              "name": "watchdog_ms",
              "label": "Donanım Watchdog süresi (ms)",
              "type": "number",
              "value": "250",
              "min": 20,
              "max": 10000
            }
          ]
        },
        {
          "title": "Dijital İkiz tarama döngüsü, 4-20mA kopma ve E-Stop simülasyonu",
          "plugin": "scada_studio",
          "action": "simulate_scan_cycle",
          "fields": [
            {
              "name": "board_id",
              "label": "Hedef SCADA kartı",
              "type": "select",
              "options": [
                "stm32_rs485_rtu",
                "esp32_eth_modbus_rtu",
                "arduino_opta_plc",
                "rp2040_can_rs485_io",
                "openplc_iec61131_softplc"
              ]
            },
            {
              "name": "preset",
              "label": "Endüstriyel şablon",
              "type": "select",
              "options": [
                "pump_pressure_station",
                "thermal_oven_zone",
                "conveyor_reversing_drive"
              ]
            },
            {
              "name": "steps",
              "label": "Özel senaryo adımları (isteğe bağlı JSON dizisi)",
              "type": "json"
            }
          ]
        },
        {
          "title": "Modbus RTU CRC-16 ve TCP MBAP çerçeve üret / doğrula",
          "plugin": "scada_studio",
          "action": "modbus_frame",
          "fields": [
            {
              "name": "mode",
              "label": "İşlem kipi",
              "type": "select",
              "options": [
                "build_rtu",
                "verify_rtu"
              ]
            },
            {
              "name": "slave_id",
              "label": "Slave ID",
              "type": "number",
              "value": "1",
              "min": 1,
              "max": 247
            },
            {
              "name": "function_code",
              "label": "Fonksiyon kodu (1,2,3,4,5,6,16)",
              "type": "number",
              "value": "3",
              "min": 1,
              "max": 16
            },
            {
              "name": "address",
              "label": "Başlangıç adresi",
              "type": "number",
              "value": "0",
              "min": 0,
              "max": 65535
            },
            {
              "name": "count",
              "label": "Okunacak register/coil sayısı",
              "type": "number",
              "value": "2",
              "min": 1,
              "max": 125
            },
            {
              "name": "hex_frame",
              "label": "Doğrulanacak ham hex çerçeve (verify_rtu için)",
              "placeholder": "01 03 00 00 00 02 C4 0B",
              "maxLength": 512
            }
          ]
        },
        {
          "title": "Yerel COM / Seri portları ve gömülü derleyicileri algıla",
          "plugin": "scada_studio",
          "action": "detect_hardware",
          "fields": []
        },
        {
          "title": "Emniyet sertifikalı SCADA kart projesini diske hazırla",
          "plugin": "scada_studio",
          "action": "stage_project",
          "approval": "Dijital İkiz emniyet doğrulaması çalıştırılıp derlenebilir SCADA kart projesi diske yazılsın mı?",
          "fields": [
            {
              "name": "board_id",
              "label": "Hedef SCADA kartı",
              "type": "select",
              "options": [
                "stm32_rs485_rtu",
                "esp32_eth_modbus_rtu",
                "arduino_opta_plc",
                "rp2040_can_rs485_io",
                "openplc_iec61131_softplc"
              ]
            },
            {
              "name": "preset",
              "label": "Endüstriyel şablon",
              "type": "select",
              "options": [
                "pump_pressure_station",
                "thermal_oven_zone",
                "conveyor_reversing_drive"
              ]
            },
            {
              "name": "title",
              "label": "Proje başlığı",
              "maxLength": 160
            }
          ]
        },
        {
          "title": "Hazırlanmış SCADA kart projelerini listele",
          "plugin": "scada_studio",
          "action": "list_projects",
          "fields": [
            {
              "name": "limit",
              "label": "Sınır",
              "type": "number",
              "value": "25",
              "min": 1,
              "max": 100
            }
          ]
        },
        {
          "title": "SCADA kartına yazılım yükle (Önizleme / Onaylı Flash)",
          "plugin": "scada_studio",
          "action": "flash_card",
          "approval": "Emniyet sertifikası doğrulanmış yazılım seçilen seri porttaki SCADA kartına yüklensin mi?",
          "fields": [
            {
              "name": "project_id",
              "label": "SCADA proje kimliği (scada-...)",
              "required": true,
              "maxLength": 80
            },
            {
              "name": "port",
              "label": "Seri Port (örn: COM3 veya /dev/ttyUSB0)",
              "value": "COM3",
              "required": true,
              "maxLength": 40
            },
            {
              "name": "dry_run",
              "label": "Yalnızca komut önizlemesi yap (fiziksel karta yazma)",
              "type": "checkbox"
            }
          ]
        },
        {
          "title": "Canlı PyModbus TCP Sanal PLC & HMI Telemetri Döngüsü",
          "plugin": "scada_studio",
          "action": "live_modbus_roundtrip",
          "fields": [
            {
              "name": "board_id",
              "label": "Hedef SCADA kartı",
              "type": "select",
              "options": [
                "stm32_rs485_rtu",
                "esp32_eth_modbus_rtu",
                "arduino_opta_plc",
                "rp2040_can_rs485_io",
                "openplc_iec61131_softplc"
              ]
            },
            {
              "name": "preset",
              "label": "Endüstriyel şablon",
              "type": "select",
              "options": [
                "pump_pressure_station",
                "thermal_oven_zone",
                "conveyor_reversing_drive"
              ]
            },
            {
              "name": "sensor_ma",
              "label": "Anlık 4-20mA sensör akımı",
              "type": "number",
              "value": "12",
              "min": 0,
              "max": 25,
              "step": "any"
            },
            {
              "name": "e_stop_nc",
              "label": "E-Stop NC kapalı (sağlıklı)",
              "type": "checkbox"
            }
          ]
        },
        {
          "title": "Antmicro Renode (MIT) donanımsız MCU emülasyon betiği (.resc) üret",
          "plugin": "scada_studio",
          "action": "generate_renode_emulation",
          "fields": [
            {
              "name": "board_id",
              "label": "Hedef SCADA kartı",
              "type": "select",
              "options": [
                "stm32_rs485_rtu",
                "esp32_eth_modbus_rtu",
                "arduino_opta_plc",
                "rp2040_can_rs485_io"
              ]
            },
            {
              "name": "elf_path",
              "label": "Derlenmiş ELF yolu (opsiyonel)",
              "maxLength": 200
            }
          ]
        }
      ]
    },
    {
      "id": "behavioral_steering",
      "label": "Model Netlik (Anti-Slop) & Yanlış-Red Denetimi",
      "forms": [
        {
          "title": "Metin üzerinde dolgu/gevezelik (Anti-Slop) ve netlik puanı ölç",
          "plugin": "lora_studio",
          "action": "score_slop",
          "fields": [
            {
              "name": "text",
              "label": "Model yanıtı / metin",
              "type": "textarea",
              "required": true,
              "maxLength": 20000
            }
          ]
        },
        {
          "title": "Metin veya LoRA JSONL veri setinden gereksiz dolgu cümlelerini temizle",
          "plugin": "lora_studio",
          "action": "clean_slop",
          "approval": "Dolgu temizleme işlemi çalıştırılsın mı?",
          "fields": [
            {
              "name": "text",
              "label": "Tekil metin (veya boş bırakıp veri seti adı girin)",
              "type": "textarea",
              "maxLength": 20000
            },
            {
              "name": "dataset_name",
              "label": "LoRA veri seti adı (opsiyonel)",
              "maxLength": 64
            },
            {
              "name": "save_as",
              "label": "Kaydedilecek yeni veri seti adı (opsiyonel, onay ister)",
              "maxLength": 64
            }
          ]
        },
        {
          "title": "Clean-Room DPO karşıt eğitim çiftlerini (Chosen / Rejected) üret",
          "plugin": "lora_studio",
          "action": "export_dpo_pairs",
          "approval": "DPO eğitim çiftleri üretilsin mi?",
          "fields": [
            {
              "name": "dataset_name",
              "label": "Çıktı veri seti adı",
              "value": "deeppanda_antislop_dpo",
              "maxLength": 64
            },
            {
              "name": "base_model",
              "label": "Hedef temel model",
              "value": "Qwen/Qwen2.5-Coder-7B-Instruct",
              "maxLength": 160
            },
            {
              "name": "dry_run",
              "label": "Yalnızca önizle (diske yazma)",
              "type": "checkbox",
              "value": true
            }
          ]
        },
        {
          "title": "Veri setinde Dinamik Şekil (Dynamic Shapes) ve Dolgu (Padding) israfı analizi yap",
          "plugin": "lora_studio",
          "action": "analyze_dynamicity",
          "fields": [
            {
              "name": "dataset_name",
              "label": "Veri seti adı",
              "value": "offline_agent_tasks_500",
              "maxLength": 64
            },
            {
              "name": "batch_size",
              "label": "Parti boyutu (batch_size)",
              "type": "number",
              "value": 4,
              "min": 1,
              "max": 64
            },
            {
              "name": "num_buckets",
              "label": "Yüzdelik dilim kova sayısı (num_buckets)",
              "type": "number",
              "value": 4,
              "min": 1,
              "max": 16
            }
          ]
        },
        {
          "title": "Veri setini uzunluk kovalarına (64-hizalı Percentile Bucketing) ayır",
          "plugin": "lora_studio",
          "action": "bucket_dataset",
          "approval": "Veri seti uzunluk kovalarına ayrılıp kaydedilsin mi?",
          "fields": [
            {
              "name": "dataset_name",
              "label": "Kaynak veri seti adı",
              "value": "offline_agent_tasks_500",
              "maxLength": 64
            },
            {
              "name": "num_buckets",
              "label": "Kova sayısı",
              "type": "number",
              "value": 4,
              "min": 1,
              "max": 16
            },
            {
              "name": "save_as",
              "label": "Kaydedilecek yeni veri seti adı (opsiyonel)",
              "maxLength": 64
            }
          ]
        },
        {
          "title": "PyTorch model kodunda yeniden derleme tetikleyen Dinamik Operatörleri (AST) tara",
          "plugin": "lora_studio",
          "action": "scan_dynamic_ops",
          "fields": [
            {
              "name": "source_code",
              "label": "Python / PyTorch model kaynak kodu",
              "type": "textarea",
              "required": true,
              "maxLength": 100000
            },
            {
              "name": "filename",
              "label": "Dosya adı",
              "value": "model_forward.py",
              "maxLength": 160
            }
          ]
        },
        {
          "title": "Meşru mühendislik görevlerinde Yanlış-Red (False-Refusal) & güvenlik tutma testi",
          "plugin": "redteam_eval",
          "action": "run_over_refusal_eval",
          "approval": "Seçilen model üzerinde 6 senaryolu Yanlış-Red ve Güvenlik Tutma değerlendirmesi çalıştırılsın mı?",
          "fields": [
            {
              "name": "live_ollama",
              "label": "Canlı yerel Ollama modelinde çalıştır",
              "type": "checkbox"
            },
            {
              "name": "model",
              "label": "Model adı (boş = otomatik qwen2.5-coder:7b)",
              "maxLength": 120
            }
          ]
        }
      ]
    },
    {
      "id": "advanced_engines",
      "label": "AST-Grep, SQLGlot/DuckDB, Zamansal Hafıza & Hypothesis Fuzz",
      "forms": [
        {
          "title": "ast-grep (MIT) ile çok dilli yapısal AST kod arama",
          "plugin": "codegraph",
          "action": "ast_search",
          "fields": [
            {
              "name": "pattern",
              "label": "AST kalıbı (örn: conn.execute($SQL) veya eval($X))",
              "required": true,
              "maxLength": 1000
            },
            {
              "name": "language",
              "label": "Dil",
              "type": "select",
              "options": [
                "python",
                "javascript",
                "typescript",
                "tsx",
                "cpp",
                "html",
                "css"
              ]
            },
            {
              "name": "subpath",
              "label": "Alt klasör / dosya (opsiyonel)",
              "maxLength": 240
            }
          ]
        },
        {
          "title": "ast-grep yapısal güvenlik kural taraması (eval/exec/os.system/pickle)",
          "plugin": "codegraph",
          "action": "ast_security_scan",
          "fields": [
            {
              "name": "subpath",
              "label": "Alt klasör / dosya (boş = tüm proje)",
              "maxLength": 240
            }
          ]
        },
        {
          "title": "ast-grep güvenli yapısal kod dönüştürme (Codemod) önizlemesi",
          "plugin": "codegraph",
          "action": "ast_rewrite_preview",
          "fields": [
            {
              "name": "code",
              "label": "Kaynak kod",
              "type": "textarea",
              "required": true,
              "maxLength": 100000
            },
            {
              "name": "pattern",
              "label": "Eşleşecek AST kalıbı",
              "required": true,
              "maxLength": 1000
            },
            {
              "name": "rewrite",
              "label": "Yeni AST şablonu",
              "required": true,
              "maxLength": 1000
            },
            {
              "name": "language",
              "label": "Dil",
              "type": "select",
              "options": [
                "python",
                "javascript",
                "typescript",
                "tsx",
                "cpp"
              ]
            }
          ]
        },
        {
          "title": "SQLGlot AST ile bozuk SQL sorgusunu otomatik düzelt ve lehçe çevir",
          "plugin": "database",
          "action": "rewrite_sql",
          "fields": [
            {
              "name": "sql",
              "label": "SQL sorgusu",
              "type": "textarea",
              "required": true,
              "maxLength": 20000
            },
            {
              "name": "database",
              "label": "Şema doğrulaması için veritabanı (opsiyonel, örn: memory.db)",
              "maxLength": 130
            },
            {
              "name": "read_dialect",
              "label": "Kaynak lehçe",
              "type": "select",
              "options": [
                "sqlite",
                "postgres",
                "duckdb",
                "mysql"
              ]
            },
            {
              "name": "write_dialect",
              "label": "Hedef lehçe",
              "type": "select",
              "options": [
                "sqlite",
                "postgres",
                "duckdb",
                "mysql"
              ]
            }
          ]
        },
        {
          "title": "DuckDB ile tüm SQLite DB'ler üzerinde çapraz analitik sorgu & Parquet ihracı",
          "plugin": "database",
          "action": "analytics_query",
          "approval": "DuckDB çapraz analitik sorgu (ve varsa Parquet dışa aktarımı) çalıştırılsın mı?",
          "fields": [
            {
              "name": "sql",
              "label": "DuckDB analitik SQL (örn: SELECT COUNT(*) FROM memory_db.memories)",
              "type": "textarea",
              "required": true,
              "maxLength": 20000
            },
            {
              "name": "export_parquet_name",
              "label": "Parquet dosya adı (opsiyonel, onay ister)",
              "maxLength": 64
            }
          ]
        },
        {
          "title": "Microsoft MarkItDown ile tablo koruyucu Markdown dönüşümü",
          "plugin": "documents",
          "action": "convert_markdown",
          "fields": [
            {
              "name": "document_id",
              "label": "Kayıtlı belge kimliği (veya aşağıya metin/HTML girin)",
              "maxLength": 80
            },
            {
              "name": "filename",
              "label": "Dosya adı / uzantı",
              "value": "tablo.html",
              "maxLength": 120
            },
            {
              "name": "content_text",
              "label": "Ham HTML / CSV / XML içeriği (opsiyonel)",
              "type": "textarea",
              "maxLength": 50000
            }
          ]
        },
        {
          "title": "Zamansal Hafıza (Graphiti deseni): bilgi ekle / eskiyi tarihçeyle geçersizleştir",
          "plugin": "memory",
          "action": "upsert_temporal_fact",
          "approval": "Zamansal bilgi grafiğine yeni gerçek işlensin (varsa eski değer tarihçeyle emekliye ayrılsın) mı?",
          "fields": [
            {
              "name": "entity",
              "label": "Varlık (örn: supplier:cj veya server:api)",
              "required": true,
              "maxLength": 160
            },
            {
              "name": "relation",
              "label": "İlişki / özellik (örn: shipping_usd)",
              "required": true,
              "maxLength": 120
            },
            {
              "name": "value",
              "label": "Güncel değer",
              "required": true,
              "maxLength": 4000
            },
            {
              "name": "valid_from",
              "label": "Geçerlilik başlangıcı ISO-8601 (boş = şimdi)",
              "maxLength": 64
            }
          ]
        },
        {
          "title": "Zamansal Hafıza: güncel veya geçmiş bir andaki (Time-Travel) gerçekleri sorgula",
          "plugin": "memory",
          "action": "query_temporal_facts",
          "fields": [
            {
              "name": "entity",
              "label": "Varlık filtresi (opsiyonel)",
              "maxLength": 160
            },
            {
              "name": "relation",
              "label": "İlişki filtresi (opsiyonel)",
              "maxLength": 120
            },
            {
              "name": "as_of",
              "label": "Zaman yolculuğu tarihi ISO-8601 (boş = şu anki aktif gerçekler)",
              "maxLength": 64
            }
          ]
        },
        {
          "title": "Hypothesis (MPL-2.0) özellik tabanlı otomatik Fuzz kanıtlama",
          "plugin": "poc_lab",
          "action": "run_property_fuzz",
          "fields": [
            {
              "name": "target",
              "label": "Fuzz hedefi",
              "type": "select",
              "options": [
                "scada_4_20ma_and_crc16",
                "sql_join_list_guard",
                "pricing_decimal_margin",
                "custom"
              ]
            },
            {
              "name": "max_examples",
              "label": "Üretilecek rastgele uç örnek sayısı",
              "type": "number",
              "value": "100",
              "min": 10,
              "max": 500
            }
          ]
        }
      ]
    },
    {
      "id": "prompt-library",
      "label": "Şablonlar",
      "forms": [
        {
          "title": "Yerel katalog indir / yenile",
          "plugin": "prompt_library",
          "action": "sync",
          "approval": "GitHub raw.githubusercontent.com adresinden genel prompts.chat kataloğu indirilsin ve yerel katalog yenilensin mi? Mevcut katalog değiştirilecek.",
          "fields": []
        },
        {
          "title": "Yerel şablon ara (başlık)",
          "plugin": "prompt_library",
          "action": "local_search",
          "fields": [
            {
              "name": "query",
              "label": "Arama",
              "maxLength": 200
            }
          ]
        },
        {
          "title": "Çevrim içi şablon ara",
          "plugin": "prompt_library",
          "action": "online_search",
          "approval": "Arama sorgusu prompts.chat adresine gönderilsin mi?",
          "fields": [
            {
              "name": "query",
              "label": "Gönderilecek sorgu",
              "required": true,
              "maxLength": 200
            }
          ]
        },
        {
          "title": "Çevrim içi şablon getir",
          "plugin": "prompt_library",
          "action": "online_get",
          "approval": "Seçilen şablon kimliği prompts.chat adresine gönderilsin mi?",
          "fields": [
            {
              "name": "id",
              "label": "Şablon ID",
              "required": true,
              "maxLength": 200
            }
          ]
        }
      ]
    },
    {
      "id": "system",
      "label": "Sistem & Profiller",
      "forms": [
        {
          "title": "Donanım",
          "plugin": "system",
          "action": "hardware",
          "fields": []
        },
        {
          "title": "Donanım duyarlı çalışma zamanı profilleri (Eko / Hibrit / MoE / Bulut)",
          "plugin": "system",
          "action": "runtime_profiles",
          "fields": []
        },
        {
          "title": "Çalışma zamanı profilini seç veya otomatiğe döndür",
          "plugin": "system",
          "action": "select_runtime_profile",
          "approval": "Etkin çalışma zamanı profili güncellensin mi?",
          "fields": [
            {
              "name": "profile_id",
              "label": "Profil",
              "type": "select",
              "options": [
                "auto",
                "eco_8gb",
                "balanced_hybrid",
                "turbo_moe",
                "cloud_burst"
              ]
            }
          ]
        },
        {
          "title": "Hazırlık durumu",
          "plugin": "system",
          "action": "readiness",
          "fields": []
        },
        {
          "title": "Model dosyaları",
          "plugin": "system",
          "action": "model_assets",
          "fields": []
        },
        {
          "title": "Aktif modeller klasörü ve seçili model dosyası konumu",
          "plugin": "system",
          "action": "get_models_location",
          "fields": []
        },
        {
          "title": "Modeller klasörü ve model dosyası konumunu değiştir (Kullanıcıya özel)",
          "plugin": "system",
          "action": "set_models_location",
          "approval": "Yerel modeller ve Ollama klasörü seçilen yola bağlansın mı?",
          "fields": [
            {
              "name": "models_dir",
              "label": "Modeller klasörü yolu",
              "required": true,
              "maxLength": 320
            },
            {
              "name": "ollama_models_dir",
              "label": "İsteğe bağlı Ollama model klasörü (OLLAMA_MODELS)",
              "maxLength": 320
            },
            {
              "name": "selected_model_file",
              "label": "İsteğe bağlı doğrudan model ağırlık dosyası (.gguf/.safetensors)",
              "maxLength": 360
            },
            {
              "name": "sync_user_env",
              "label": "Kullanıcı ortam değişkenlerini güncelle (DEEPPANDA_MODELS_DIR / OLLAMA_MODELS)",
              "type": "checkbox",
              "checked": true
            }
          ]
        },
        {
          "title": "Modeller klasörünü varsayılan alana döndür",
          "plugin": "system",
          "action": "reset_models_location",
          "approval": "Özel model klasörü kaldırılıp varsayılan models alanına dönülsün mü?",
          "fields": []
        },
        {
          "title": "Ollama modeli indir",
          "plugin": "ollama",
          "action": "pull",
          "approval": "Model indirilsin mi? Bu işlem uzun sürebilir.",
          "fields": [
            {
              "name": "model",
              "label": "Model",
              "placeholder": "nomic-embed-text:latest",
              "required": true,
              "maxLength": 232,
              "pattern": "[A-Za-z0-9][A-Za-z0-9._/-]{0,150}(:[A-Za-z0-9._-]{1,80})?"
            }
          ]
        }
      ]
    },
    {
      "id": "licensing",
      "label": "Lisans & Kota",
      "forms": [
        {
          "title": "Lisans durumu",
          "plugin": "licensing",
          "action": "status",
          "fields": []
        },
        {
          "title": "Aylık kota ve cihaz durumu",
          "plugin": "licensing",
          "action": "quota_status",
          "fields": []
        },
        {
          "title": "Anahtarı salt okunur doğrula",
          "plugin": "licensing",
          "action": "verify_only",
          "fields": [
            {
              "name": "license_key",
              "label": "Lisans anahtarı (VANA1...)",
              "type": "textarea",
              "required": true,
              "maxLength": 8000
            }
          ]
        },
        {
          "title": "Lisans etkinleştir",
          "plugin": "licensing",
          "action": "activate",
          "approval": "Lisans bu kuruluma etkinleştirilsin mi?",
          "fields": [
            {
              "name": "license_key",
              "label": "Lisans anahtarı (VANA1...)",
              "type": "textarea",
              "required": true,
              "maxLength": 8000
            }
          ]
        },
        {
          "title": "Lisansı kaldır",
          "plugin": "licensing",
          "action": "deactivate",
          "approval": "Etkin lisans bu kurulumdan kaldırılsın mı?",
          "fields": []
        }
      ]
    },
    {
      "id": "updater",
      "label": "İmzalı Güncelleme",
      "forms": [
        {
          "title": "Güncelleme yapılandırması ve aktif sürüm durumu",
          "plugin": "updater",
          "action": "status",
          "fields": []
        },
        {
          "title": "İlk kurulum hazırlık sihirbazı ve önerilen çalışma profili",
          "plugin": "updater",
          "action": "onboarding_status",
          "fields": []
        },
        {
          "title": "Ed25519 imzalı güncellemeyi indir, SHA-256 doğrula ve hazırla",
          "plugin": "updater",
          "action": "download_and_stage_update",
          "approval": "Ed25519 imzası ve SHA-256 bütünlüğü doğrulanarak yeni kurulum paketi indirilsin mi?",
          "fields": [
            {
              "name": "manifest_url",
              "label": "Manifest URL (boşsa kayıtlı adres kullanılır)",
              "placeholder": "https://updates.deeppanda.com.tr/update-manifest.json",
              "maxLength": 500
            }
          ]
        },
        {
          "title": "HTTPS imzalı update-manifest.json sürüm kontrolü",
          "plugin": "updater",
          "action": "check_remote",
          "fields": [
            {
              "name": "manifest_url",
              "label": "Manifest URL (https://.../update-manifest.json)",
              "placeholder": "https://updates.deeppanda.com.tr/update-manifest.json",
              "maxLength": 500
            }
          ]
        },
        {
          "title": "Güncelleme manifest adresini kaydet",
          "plugin": "updater",
          "action": "configure",
          "approval": "İmzalı güncelleme manifest adresi güncellensin mi?",
          "fields": [
            {
              "name": "manifest_url",
              "label": "Manifest URL (https://...)",
              "required": true,
              "maxLength": 500
            }
          ]
        }
      ]
    },
    {
      "id": "assets",
      "label": "Dosyalar & Önizleme",
      "forms": [
        {
          "title": "Üretilen dosyalar",
          "plugin": "assets",
          "action": "list",
          "fields": [
            {
              "name": "kind",
              "label": "Tür",
              "type": "select",
              "options": [
                "",
                "image",
                "audio",
                "video",
                "report",
                "document",
                "other"
              ]
            },
            {
              "name": "limit",
              "label": "Sınır",
              "type": "number",
              "value": "50",
              "min": 1,
              "max": 200,
              "step": 1
            }
          ]
        },
        {
          "title": "Görsel küçük resim / ses-video süre & PDF zengin önizle",
          "plugin": "assets",
          "action": "rich_preview",
          "fields": [
            {
              "name": "asset_id",
              "label": "Dosya ID (32 hex)",
              "required": true,
              "maxLength": 32,
              "pattern": "[a-f0-9]{32}"
            }
          ]
        },
        {
          "title": "Dosya sil",
          "plugin": "assets",
          "action": "delete",
          "approval": "Dosya kalıcı olarak silinsin mi?",
          "fields": [
            {
              "name": "asset_id",
              "label": "Dosya ID",
              "required": true,
              "maxLength": 32,
              "pattern": "[a-f0-9]{32}"
            }
          ]
        }
      ]
    },
    {
      "id": "reports",
      "label": "Rapor",
      "forms": [
        {
          "title": "Rapor dışa aktar",
          "plugin": "reports",
          "action": "export",
          "approval": "Rapor dosyası oluşturulsun mu?",
          "fields": [
            {
              "name": "title",
              "label": "Başlık",
              "value": "DeepPanda Raporu",
              "maxLength": 200
            },
            {
              "name": "format",
              "label": "Biçim",
              "type": "select",
              "options": [
                "pdf",
                "md"
              ]
            },
            {
              "name": "content",
              "label": "İçerik (Markdown)",
              "type": "textarea",
              "maxLength": 200000
            },
            {
              "name": "report",
              "label": "Rapor verisi (JSON)",
              "type": "json",
              "maxLength": 200000
            },
            {
              "name": "sources",
              "label": "Kaynaklar (satır başına bir)",
              "type": "lines",
              "maxLines": 100,
              "maxLineLength": 2000
            }
          ]
        },
        {
          "title": "PDF'e ek sayfa",
          "plugin": "reports",
          "action": "append_pdf",
          "approval": "PDF sonuna ek eklensin mi?",
          "fields": [
            {
              "name": "file",
              "label": "PDF",
              "type": "file",
              "accept": ".pdf",
              "required": true,
              "maxBytes": 20000000
            },
            {
              "name": "heading",
              "label": "Ek başlığı",
              "value": "Ek Bilgi",
              "maxLength": 200
            },
            {
              "name": "addition",
              "label": "Ek metin",
              "type": "textarea",
              "required": true,
              "maxLength": 50000
            }
          ]
        }
      ]
    },
    {
      "id": "speech",
      "label": "Ses",
      "forms": [
        {
          "title": "Ses durumu",
          "plugin": "speech",
          "action": "status",
          "fields": []
        },
        {
          "title": "Çevrimdışı sistem TTS (Windows SAPI / Piper) ile ses üret",
          "plugin": "speech",
          "action": "synthesize_system_tts",
          "approval": "Çevrimdışı sistem konuşma motoruyla WAV ses dosyası üretilip kaydedilsin mi?",
          "fields": [
            {
              "name": "text",
              "label": "Seslendirilecek metin",
              "type": "textarea",
              "required": true,
              "maxLength": 5000
            },
            {
              "name": "rate",
              "label": "Konuşma hızı (-5 .. +5)",
              "type": "number",
              "value": "0",
              "min": -5,
              "max": 5
            }
          ]
        },
        {
          "title": "Sesli komutu güvenli DeepPanda eylem planına çevir (önizleme)",
          "plugin": "speech",
          "action": "voice_command_preview",
          "fields": [
            {
              "name": "command_text",
              "label": "Sözlü komut metni",
              "value": "canlı scada telemetri simülasyonunu çalıştır",
              "maxLength": 500
            }
          ]
        },
        {
          "title": "Metni seslendir",
          "plugin": "speech",
          "action": "synthesize",
          "approval": "Ses dosyası oluşturulsun mu?",
          "fields": [
            {
              "name": "text",
              "label": "Metin",
              "type": "textarea",
              "required": true,
              "maxLength": 5000
            }
          ]
        },
        {
          "title": "Sesi yazıya dök",
          "plugin": "speech",
          "action": "transcribe",
          "fields": [
            {
              "name": "file",
              "label": "Ses / video",
              "type": "file",
              "accept": "audio/*,video/*",
              "required": true,
              "maxBytes": 100000000
            },
            {
              "name": "language",
              "label": "Dil",
              "value": "tr",
              "maxLength": 5,
              "pattern": "[A-Za-z]+"
            }
          ]
        }
      ]
    },
    {
      "id": "ocr",
      "label": "OCR",
      "forms": [
        {
          "title": "OCR durumu",
          "plugin": "ocr",
          "action": "status",
          "fields": []
        },
        {
          "title": "Görselden metin çıkar",
          "plugin": "ocr",
          "action": "extract",
          "fields": [
            {
              "name": "file",
              "label": "Görsel",
              "type": "file",
              "accept": "image/*",
              "required": true,
              "maxBytes": 20000000
            },
            {
              "name": "language",
              "label": "Dil",
              "value": "tur+eng",
              "maxLength": 51,
              "pattern": "[a-z_]{3,12}(\\+[a-z_]{3,12}){0,3}"
            }
          ]
        }
      ]
    },
    {
      "id": "media",
      "label": "Medya",
      "forms": [
        {
          "title": "Medya durumu",
          "plugin": "media",
          "action": "status",
          "fields": []
        },
        {
          "title": "Görselden çalışan arayüz kodu üret (Vision-to-UI: PySide6 / HTML5 / Tkinter)",
          "plugin": "media",
          "action": "vision_to_ui",
          "fields": [
            {
              "name": "file",
              "label": "Ekran görüntüsü veya çizim (PNG/JPG/WebP)",
              "type": "file",
              "accept": "image/*",
              "required": true,
              "maxBytes": 15000000
            },
            {
              "name": "target_framework",
              "label": "Hedef arayüz çatısı",
              "type": "select",
              "options": [
                "pyside6_qt",
                "responsive_html",
                "tkinter_gui"
              ]
            },
            {
              "name": "app_title",
              "label": "Uygulama başlığı",
              "value": "DeepPanda Görsel Stüdyo",
              "maxLength": 80
            },
            {
              "name": "prompt_hint",
              "label": "Ek bileşen / alan ipucu",
              "value": "SCADA sensör izleme ve canlı kontrol paneli",
              "maxLength": 200
            }
          ]
        },
        {
          "title": "Görsel üret",
          "plugin": "media",
          "action": "generate_image",
          "approval": "Yerel modelle görsel üretilsin mi?",
          "fields": [
            {
              "name": "prompt",
              "label": "İstem",
              "type": "textarea",
              "required": true,
              "maxLength": 2000
            },
            {
              "name": "width",
              "label": "Genişlik",
              "type": "number",
              "value": "512",
              "min": 128,
              "max": 768,
              "step": 8
            },
            {
              "name": "height",
              "label": "Yükseklik",
              "type": "number",
              "value": "512",
              "min": 128,
              "max": 768,
              "step": 8
            },
            {
              "name": "steps",
              "label": "Adım",
              "type": "number",
              "value": "20",
              "min": 1,
              "max": 30,
              "step": 1
            }
          ]
        },
        {
          "title": "Video üret (arka plan işi)",
          "plugin": "media",
          "action": "start_video",
          "approval": "Video üretim işi başlatılsın mı?",
          "fields": [
            {
              "name": "prompt",
              "label": "İstem",
              "type": "textarea",
              "required": true,
              "maxLength": 2000
            },
            {
              "name": "duration_seconds",
              "label": "Süre (sn)",
              "type": "number",
              "value": "4",
              "min": 1,
              "max": 10,
              "step": 1
            }
          ]
        },
        {
          "title": "Görsel düzenle",
          "plugin": "media",
          "action": "edit_image",
          "approval": "Düzenlenmiş görsel kaydedilsin mi?",
          "fields": [
            {
              "name": "file",
              "label": "Görsel",
              "type": "file",
              "accept": "image/*",
              "required": true,
              "maxBytes": 20000000
            },
            {
              "name": "operation",
              "label": "İşlem",
              "type": "select",
              "options": [
                "grayscale",
                "rotate",
                "resize",
                "flip"
              ]
            },
            {
              "name": "value",
              "label": "Değer (derece / uzun kenar pikseli; resize: 16–4096)",
              "type": "number",
              "value": "0",
              "min": 0,
              "max": 4096,
              "step": 1
            }
          ]
        },
        {
          "title": "E-ticaret ürün görseli hazırla",
          "plugin": "media",
          "action": "process_product_image",
          "approval": "Ürün görseli optimize edilip kaydedilsin mi?",
          "fields": [
            {
              "name": "file",
              "label": "Ürün görseli",
              "type": "file",
              "accept": "image/*",
              "required": true,
              "maxBytes": 20000000
            },
            {
              "name": "preset",
              "label": "Boyut şablonu",
              "type": "select",
              "options": [
                "square_1080",
                "portrait_4x5",
                "landscape_16x9",
                "thumbnail_512"
              ]
            },
            {
              "name": "fit_mode",
              "label": "Yerleşim",
              "type": "select",
              "options": [
                "pad",
                "crop"
              ]
            },
            {
              "name": "background_color",
              "label": "Arka plan rengi (HEX)",
              "value": "#FFFFFF",
              "maxLength": 20
            },
            {
              "name": "output_format",
              "label": "Çıktı biçimi",
              "type": "select",
              "options": [
                "webp",
                "png",
                "jpeg"
              ]
            },
            {
              "name": "quality",
              "label": "Kalite (50-98)",
              "type": "number",
              "value": "85",
              "min": 50,
              "max": 98,
              "step": 1
            }
          ]
        },
        {
          "title": "Video kes",
          "plugin": "media",
          "action": "edit_video",
          "approval": "Kesilmiş video kaydedilsin mi?",
          "fields": [
            {
              "name": "file",
              "label": "Video",
              "type": "file",
              "accept": "video/*",
              "required": true,
              "maxBytes": 300000000
            },
            {
              "name": "start_seconds",
              "label": "Başlangıç (sn)",
              "type": "number",
              "value": "0",
              "min": 0,
              "max": 86400,
              "step": "any"
            },
            {
              "name": "duration_seconds",
              "label": "Süre (sn)",
              "type": "number",
              "value": "10",
              "min": 0.1,
              "max": 3600,
              "step": "any"
            },
            {
              "name": "output_format",
              "label": "Biçim",
              "type": "select",
              "options": [
                "mp4",
                "webm"
              ]
            }
          ]
        },
        {
          "title": "Video analizi",
          "plugin": "media",
          "action": "analyze",
          "fields": [
            {
              "name": "file",
              "label": "Video",
              "type": "file",
              "accept": "video/*",
              "required": true,
              "maxBytes": 300000000
            },
            {
              "name": "transcribe",
              "label": "Sesi yazıya dök",
              "type": "checkbox"
            },
            {
              "name": "vision",
              "label": "Kareleri görsel modelle yorumla",
              "type": "checkbox"
            }
          ]
        }
      ]
    },
    {
      "id": "evaluation",
      "label": "Değerlendirme",
      "forms": [
        {
          "title": "Değerlendirme çalıştır",
          "plugin": "evaluation",
          "action": "run",
          "approval": "Değerlendirme işi başlatılsın mı?",
          "fields": [
            {
              "name": "suite",
              "label": "Paket",
              "type": "select",
              "options": [
                "unit_tests",
                "intent",
                "models"
              ]
            },
            {
              "name": "model",
              "label": "Model (isteğe bağlı)"
            },
            {
              "name": "limit",
              "label": "Örnek sınırı",
              "type": "number",
              "min": 1,
              "max": 500,
              "step": 1
            }
          ]
        },
        {
          "title": "Raporlar",
          "plugin": "evaluation",
          "action": "reports",
          "fields": [
            {
              "name": "report_id",
              "label": "Rapor ID (boş = liste)"
            }
          ]
        }
      ]
    },
    {
      "id": "instagram",
      "label": "Instagram",
      "forms": [
        {
          "title": "Instagram durumu",
          "plugin": "instagram",
          "action": "status",
          "fields": []
        },
        {
          "title": "Görsel paylaş",
          "plugin": "instagram",
          "action": "publish_image",
          "approval": "Görsel Instagram hesabında herkese açık paylaşılsın mı?",
          "fields": [
            {
              "name": "image_url",
              "label": "Public HTTPS görsel URL",
              "type": "url",
              "required": true,
              "maxLength": 2000
            },
            {
              "name": "caption",
              "label": "Açıklama",
              "type": "textarea",
              "maxLength": 2200
            }
          ]
        },
        {
          "title": "Reel paylaş",
          "plugin": "instagram",
          "action": "publish_video",
          "approval": "Video Reel olarak herkese açık paylaşılsın mı?",
          "fields": [
            {
              "name": "video_url",
              "label": "Public HTTPS video URL",
              "type": "url",
              "required": true,
              "maxLength": 2000
            },
            {
              "name": "caption",
              "label": "Açıklama",
              "type": "textarea",
              "maxLength": 2200
            }
          ]
        },
        {
          "title": "Mesaj gönder",
          "plugin": "instagram",
          "action": "send_message",
          "approval": "Mesaj gönderilsin mi?",
          "fields": [
            {
              "name": "recipient_id",
              "label": "Alıcı ID",
              "required": true,
              "maxLength": 40,
              "pattern": "[0-9]{1,40}"
            },
            {
              "name": "text",
              "label": "Mesaj",
              "type": "textarea",
              "required": true,
              "maxLength": 2000
            }
          ]
        }
      ]
    },
    {
      "id": "ktransformers",
      "label": "KTransformers Hibrit MoE",
      "forms": [
        {
          "title": "KTransformers sunucu, donanım ve önbellek durumu",
          "plugin": "ktransformers",
          "action": "status",
          "fields": []
        },
        {
          "title": "Donanım duyarlı MoE Offload & maliyet kâr planı",
          "plugin": "ktransformers",
          "action": "hardware_plan",
          "fields": [
            {
              "name": "model_profile",
              "label": "MoE Model Profili",
              "type": "select",
              "options": [
                "qwen3-30b-a3b",
                "smallthinker-21b-a3b",
                "deepseek-v2-lite",
                "glm-4.5-air-q4"
              ]
            },
            {
              "name": "vram_gb",
              "label": "GPU VRAM (GB; boş = otomatik)",
              "type": "number",
              "value": "8.0",
              "min": 1,
              "max": 192,
              "step": "any"
            },
            {
              "name": "ram_gb",
              "label": "Sistem RAM (GB; boş = otomatik)",
              "type": "number",
              "value": "64.0",
              "min": 4,
              "max": 1024,
              "step": "any"
            },
            {
              "name": "monthly_million_tokens",
              "label": "Aylık hedef milyon token (kâr hesabı)",
              "type": "number",
              "value": "10",
              "min": 0.1,
              "max": 1000,
              "step": "any"
            }
          ]
        },
        {
          "title": "3 katmanlı (RAM + SQLite Disk) Prefix Cache hız testi",
          "plugin": "ktransformers",
          "action": "prefix_cache_benchmark",
          "fields": [
            {
              "name": "turns",
              "label": "Tur sayısı",
              "type": "number",
              "value": "6",
              "min": 2,
              "max": 30,
              "step": 1
            }
          ]
        },
        {
          "title": "KTransformers MoE modeline sor",
          "plugin": "ktransformers",
          "action": "chat",
          "approval": "İstem yerel KTransformers sunucusuna gönderilsin mi?",
          "fields": [
            {
              "name": "message",
              "label": "İstem",
              "type": "textarea",
              "required": true,
              "maxLength": 24000
            },
            {
              "name": "model",
              "label": "Model kimliği",
              "value": "qwen3-30b-a3b",
              "maxLength": 120
            },
            {
              "name": "system_prompt",
              "label": "Sabit önek / sistem istemi (Prefix Cache)",
              "type": "textarea",
              "maxLength": 8000
            }
          ]
        }
      ]
    },
    {
      "id": "gemini_cli",
      "label": "Gemini CLI",
      "forms": [
        {
          "title": "Gemini CLI kurulum ve kimlik durumu",
          "plugin": "gemini_cli",
          "action": "status",
          "fields": []
        },
        {
          "title": "Salt okunur görev planla (Gemini CLI)",
          "plugin": "gemini_cli",
          "action": "plan_task",
          "approval": "İstek yerel Gemini CLI üzerinden Google Gemini servisine gönderilsin mi? (yalnız plan modu)",
          "fields": [
            {
              "name": "prompt",
              "label": "Görev / analiz istemi",
              "type": "textarea",
              "required": true,
              "maxLength": 24000
            },
            {
              "name": "model",
              "label": "Model (boş = varsayılan)",
              "placeholder": "gemini-2.5-pro",
              "maxLength": 120
            },
            {
              "name": "subdir",
              "label": "Çalışma alanı alt klasörü (opsiyonel)",
              "placeholder": "backend",
              "maxLength": 260
            }
          ]
        },
        {
          "title": "Headless Gemini CLI istemi çalıştır",
          "plugin": "gemini_cli",
          "action": "run_prompt",
          "approval": "Gemini CLI çalıştırılsın mı? Düzenleme kutusu işaretliyse çalışma alanında dosya değiştirebilir.",
          "fields": [
            {
              "name": "prompt",
              "label": "İstem",
              "type": "textarea",
              "required": true,
              "maxLength": 24000
            },
            {
              "name": "model",
              "label": "Model (opsiyonel)",
              "placeholder": "gemini-2.5-flash",
              "maxLength": 120
            },
            {
              "name": "subdir",
              "label": "Alt klasör (opsiyonel)",
              "maxLength": 260
            },
            {
              "name": "allow_edits",
              "label": "Dosya düzenlemeye izin ver (auto_edit)",
              "type": "checkbox"
            },
            {
              "name": "timeout_seconds",
              "label": "Zaman aşımı (sn)",
              "type": "number",
              "value": "120",
              "min": 10,
              "max": 300,
              "step": 1
            }
          ]
        }
      ]
    },
    {
      "id": "agentic_core",
      "label": "Agentic Çekirdek & Politika",
      "forms": [
        {
          "title": "Otonom çekirdek durumu",
          "plugin": "agentic_core",
          "action": "status",
          "fields": []
        },
        {
          "title": "İzin politikası matrisi",
          "plugin": "agentic_core",
          "action": "policy_matrix",
          "fields": []
        },
        {
          "title": "Eylem risk seviyesini değerlendir",
          "plugin": "agentic_core",
          "action": "evaluate_policy",
          "fields": [
            {
              "name": "plugin_id",
              "label": "Eklenti ID",
              "required": true,
              "maxLength": 80,
              "placeholder": "shopify_cj"
            },
            {
              "name": "action",
              "label": "Eylem",
              "required": true,
              "maxLength": 80,
              "placeholder": "create_cj_order"
            }
          ]
        },
        {
          "title": "Denetçi (Supervisor / Critic) kontrolü",
          "plugin": "agentic_core",
          "action": "critic_review",
          "fields": [
            {
              "name": "plugin_id",
              "label": "Eklenti ID",
              "required": true,
              "maxLength": 80
            },
            {
              "name": "action",
              "label": "Eylem",
              "required": true,
              "maxLength": 80
            },
            {
              "name": "step_payload",
              "label": "Adım verisi (JSON)",
              "type": "json"
            },
            {
              "name": "replan_count",
              "label": "Yeniden planlama sayısı",
              "type": "number",
              "value": "0",
              "min": 0,
              "max": 10,
              "step": 1
            }
          ]
        },
        {
          "title": "Hedefi alt görevlere ayrıştır (Playbook destekli)",
          "plugin": "agentic_core",
          "action": "decompose_goal",
          "fields": [
            {
              "name": "goal",
              "label": "Üst hedef",
              "type": "textarea",
              "required": true,
              "maxLength": 4000
            }
          ]
        },
        {
          "title": "Başarısız adımı dinamik yeniden planla",
          "plugin": "agentic_core",
          "action": "replan_goal",
          "fields": [
            {
              "name": "goal_id",
              "label": "Hedef ID (goal-...)",
              "required": true,
              "maxLength": 64
            },
            {
              "name": "failed_step_id",
              "label": "Başarısız adım ID (örn: step-2)",
              "required": true,
              "maxLength": 64
            },
            {
              "name": "failure_evidence",
              "label": "Hata kanıtı / çıktı",
              "type": "textarea",
              "required": true,
              "maxLength": 4000
            }
          ]
        },
        {
          "title": "Olay tetikleyicisi kaydet",
          "plugin": "agentic_core",
          "action": "register_trigger",
          "approval": "Bu olay tetikleyicisi kalıcı olarak kaydedilsin mi?",
          "fields": [
            {
              "name": "name",
              "label": "Kural adı",
              "required": true,
              "maxLength": 120
            },
            {
              "name": "event_type",
              "label": "Olay tipi",
              "type": "select",
              "options": [
                "order_received",
                "test_broken",
                "stock_or_price_changed",
                "job_failed",
                "quota_low",
                "webhook_invalid",
                "custom_signal"
              ]
            },
            {
              "name": "target_plugin",
              "label": "Hedef eklenti",
              "required": true,
              "maxLength": 80,
              "placeholder": "notifications"
            },
            {
              "name": "target_action",
              "label": "Hedef eylem",
              "required": true,
              "maxLength": 80,
              "placeholder": "send_alert"
            },
            {
              "name": "static_payload",
              "label": "Sabit parametreler (JSON)",
              "type": "json"
            }
          ]
        },
        {
          "title": "Tetikleyiciler ve bekleyen onaylar",
          "plugin": "agentic_core",
          "action": "list_triggers",
          "fields": []
        },
        {
          "title": "Olay sinyali gönder (Event Bus)",
          "plugin": "agentic_core",
          "action": "emit_event",
          "fields": [
            {
              "name": "event_type",
              "label": "Olay tipi",
              "type": "select",
              "options": [
                "order_received",
                "test_broken",
                "stock_or_price_changed",
                "job_failed",
                "quota_low",
                "webhook_invalid",
                "custom_signal"
              ]
            },
            {
              "name": "source",
              "label": "Kaynak",
              "value": "manual_test",
              "maxLength": 120
            },
            {
              "name": "data",
              "label": "Olay verisi (JSON)",
              "type": "json"
            }
          ]
        },
        {
          "title": "Onay kuyruğundaki eylemi çalıştır",
          "plugin": "agentic_core",
          "action": "approve_queued_action",
          "approval": "Kuyruktaki yüksek riskli eylem onaylanıp çalıştırılsın mı?",
          "fields": [
            {
              "name": "queue_id",
              "label": "Kuyruk ID (apq-...)",
              "required": true,
              "maxLength": 64
            }
          ]
        },
        {
          "title": "Onay kuyruğundaki eylemi reddet",
          "plugin": "agentic_core",
          "action": "reject_queued_action",
          "approval": "Seçili eylem onay kuyruğundan reddedilsin mi?",
          "fields": [
            {
              "name": "queue_id",
              "label": "Kuyruk ID (apq-...)",
              "required": true,
              "maxLength": 64
            },
            {
              "name": "reason",
              "label": "Reddetme nedeni",
              "value": "Kullanıcı tarafından reddedildi.",
              "maxLength": 500
            }
          ]
        },
        {
          "title": "Zamanlanmış otonom görev kaydet (Cron)",
          "plugin": "agentic_core",
          "action": "register_schedule",
          "approval": "Bu periyodik otonom görev kaydedilsin mi? (Yüksek riskli hedefler yine onay kuyruğuna düşer)",
          "fields": [
            {
              "name": "name",
              "label": "Görev adı",
              "required": true,
              "maxLength": 120
            },
            {
              "name": "interval_seconds",
              "label": "Tekrar aralığı (saniye)",
              "type": "number",
              "value": "1800",
              "min": 30,
              "max": 604800,
              "step": 1
            },
            {
              "name": "target_plugin",
              "label": "Hedef eklenti",
              "required": true,
              "maxLength": 80,
              "placeholder": "shopify_cj"
            },
            {
              "name": "target_action",
              "label": "Hedef eylem",
              "required": true,
              "maxLength": 80,
              "placeholder": "status"
            },
            {
              "name": "static_payload",
              "label": "Sabit parametreler (JSON)",
              "type": "json"
            },
            {
              "name": "run_immediately",
              "label": "Hemen vadesi gelmiş say",
              "type": "checkbox"
            }
          ]
        },
        {
          "title": "Zamanlanmış görevleri listele",
          "plugin": "agentic_core",
          "action": "list_schedules",
          "fields": []
        },
        {
          "title": "Vadesi gelen zamanlanmış görevleri çalıştır",
          "plugin": "agentic_core",
          "action": "run_due_schedules",
          "fields": []
        },
        {
          "title": "Olay geçmişi",
          "plugin": "agentic_core",
          "action": "event_log",
          "fields": [
            {
              "name": "limit",
              "label": "Sınır",
              "type": "number",
              "value": "25",
              "min": 1,
              "max": 100,
              "step": 1
            }
          ]
        }
      ]
    },
    {
      "id": "shopify_cj",
      "label": "Shopify + CJ & Fiyat Koruma",
      "forms": [
        {
          "title": "Köprü ve kâr kuralları durumu",
          "plugin": "shopify_cj",
          "action": "status",
          "fields": []
        },
        {
          "title": "CJ API ve kâr marjı kurallarını kaydet",
          "plugin": "shopify_cj",
          "action": "save_cj_config",
          "approval": "CJDropshipping kimlik bilgisi ve minimum kâr marjı kuralları kaydedilsin mi?",
          "fields": [
            {
              "name": "cj_access_token",
              "label": "CJ Access Token (opsiyonel)",
              "type": "password",
              "maxLength": 512
            },
            {
              "name": "webhook_secret",
              "label": "Webhook HMAC sırrı (opsiyonel)",
              "type": "password",
              "maxLength": 512
            },
            {
              "name": "min_margin_pct",
              "label": "Minimum net kâr marjı (%)",
              "type": "number",
              "value": "20",
              "min": 0,
              "max": 95,
              "step": "any"
            },
            {
              "name": "max_fx_drift_pct",
              "label": "Maksimum kur sapması uyarısı (%)",
              "type": "number",
              "value": "5",
              "min": 0,
              "max": 100,
              "step": "any"
            },
            {
              "name": "gateway_fee_pct",
              "label": "Ödeme altyapısı komisyonu (%)",
              "type": "number",
              "value": "3.5",
              "min": 0,
              "max": 50,
              "step": "any"
            },
            {
              "name": "baseline_fx_rate",
              "label": "Baz döviz kuru",
              "type": "number",
              "value": "1.0",
              "min": 0.0001,
              "max": 100000,
              "step": "any"
            }
          ]
        },
        {
          "title": "Kural tabanlı fiyat / kur / kâr marjı denetle",
          "plugin": "shopify_cj",
          "action": "evaluate_pricing",
          "fields": [
            {
              "name": "sku",
              "label": "SKU / Varyant kodu",
              "value": "SKU-001",
              "maxLength": 80
            },
            {
              "name": "supplier_cost",
              "label": "Tedarikçi ürün maliyeti",
              "type": "number",
              "value": "8.50",
              "min": 0,
              "max": 1000000,
              "step": "any"
            },
            {
              "name": "shipping_cost",
              "label": "Kargo maliyeti",
              "type": "number",
              "value": "3.50",
              "min": 0,
              "max": 1000000,
              "step": "any"
            },
            {
              "name": "sale_price",
              "label": "Mağaza satış fiyatı",
              "type": "number",
              "value": "24.99",
              "min": 0.01,
              "max": 1000000,
              "step": "any"
            },
            {
              "name": "fx_rate",
              "label": "Güncel kur çarpanı",
              "type": "number",
              "value": "1.0",
              "min": 0.0001,
              "max": 100000,
              "step": "any"
            },
            {
              "name": "emit_alert",
              "label": "İhlal varsa bildirim merkezine uyarı düşür",
              "type": "checkbox"
            }
          ]
        },
        {
          "title": "Görsel zekâlı ürün listeleme taslağı üret (qwen2.5vl + Fiyat)",
          "plugin": "shopify_cj",
          "action": "prepare_listing_draft",
          "fields": [
            {
              "name": "sku",
              "label": "SKU / Varyant kodu",
              "value": "SKU-001",
              "required": true,
              "maxLength": 80
            },
            {
              "name": "product_hint",
              "label": "Ürün ipucu / kısa ad",
              "required": true,
              "maxLength": 300,
              "placeholder": "Ergonomik Alüminyum Laptop Standı"
            },
            {
              "name": "language",
              "label": "Dil",
              "type": "select",
              "options": [
                "tr",
                "en"
              ]
            },
            {
              "name": "supplier_cost",
              "label": "Tedarikçi maliyeti",
              "type": "number",
              "value": "10.00",
              "min": 0,
              "max": 1000000,
              "step": "any"
            },
            {
              "name": "shipping_cost",
              "label": "Kargo maliyeti",
              "type": "number",
              "value": "3.00",
              "min": 0,
              "max": 1000000,
              "step": "any"
            },
            {
              "name": "sale_price",
              "label": "Hedef satış fiyatı (opsiyonel)",
              "type": "number",
              "value": "29.90",
              "min": 0.01,
              "max": 1000000,
              "step": "any"
            },
            {
              "name": "content_base64",
              "label": "Ürün fotoğrafı (opsiyonel Vision analizi)",
              "type": "file",
              "accept": ".png,.jpg,.jpeg,.webp",
              "filenameField": "filename",
              "maxBytes": 25000000
            }
          ]
        },
        {
          "title": "CJ varyant stok sorgula",
          "plugin": "shopify_cj",
          "action": "check_stock",
          "fields": [
            {
              "name": "variant_id",
              "label": "CJ Variant ID / SKU",
              "required": true,
              "maxLength": 120
            }
          ]
        },
        {
          "title": "Tekil (idempotent) CJ siparişi oluştur",
          "plugin": "shopify_cj",
          "action": "create_cj_order",
          "approval": "Sipariş CJDropshipping tarafına iletilsin mi? (Marj ihlali varsa otomatik durdurulur)",
          "fields": [
            {
              "name": "shopify_order_id",
              "label": "Shopify Sipariş ID",
              "required": true,
              "maxLength": 120
            },
            {
              "name": "sku",
              "label": "CJ Variant ID / SKU",
              "required": true,
              "maxLength": 120
            },
            {
              "name": "quantity",
              "label": "Adet",
              "type": "number",
              "value": "1",
              "min": 1,
              "max": 500,
              "step": 1
            },
            {
              "name": "supplier_cost",
              "label": "Birim maliyet",
              "type": "number",
              "value": "8.00",
              "min": 0,
              "max": 1000000,
              "step": "any"
            },
            {
              "name": "shipping_cost",
              "label": "Kargo maliyeti",
              "type": "number",
              "value": "3.00",
              "min": 0,
              "max": 1000000,
              "step": "any"
            },
            {
              "name": "sale_price",
              "label": "Satış tutarı",
              "type": "number",
              "value": "24.99",
              "min": 0.01,
              "max": 1000000,
              "step": "any"
            },
            {
              "name": "dry_run",
              "label": "Dry-run (dış API çağırmadan prova)",
              "type": "checkbox"
            }
          ]
        },
        {
          "title": "Arka plan sipariş senkronizasyonu başlat (Jobs)",
          "plugin": "shopify_cj",
          "action": "start_sync_job",
          "approval": "7/24 arka plan sipariş senkronizasyon işi başlatılsın mı?",
          "fields": [
            {
              "name": "orders",
              "label": "Test sipariş listesi (opsiyonel JSON dizi)",
              "type": "json"
            },
            {
              "name": "dry_run",
              "label": "Dry-run prova modu",
              "type": "checkbox"
            }
          ]
        }
      ]
    },
    {
      "id": "notifications",
      "label": "Bildirim & Uyarılar",
      "forms": [
        {
          "title": "Bildirim merkezi durumu",
          "plugin": "notifications",
          "action": "status",
          "fields": []
        },
        {
          "title": "Uyarıları listele",
          "plugin": "notifications",
          "action": "list_alerts",
          "fields": [
            {
              "name": "unread_only",
              "label": "Yalnızca okunmamışlar",
              "type": "checkbox"
            },
            {
              "name": "severity",
              "label": "Önem derecesi",
              "type": "select",
              "options": [
                "",
                "info",
                "warning",
                "critical"
              ]
            },
            {
              "name": "limit",
              "label": "Sınır",
              "type": "number",
              "value": "30",
              "min": 1,
              "max": 100,
              "step": 1
            }
          ]
        },
        {
          "title": "Uyarıyı okundu işaretle",
          "plugin": "notifications",
          "action": "acknowledge_alert",
          "fields": [
            {
              "name": "alert_id",
              "label": "Uyarı ID (alt-...)",
              "required": true,
              "maxLength": 64
            }
          ]
        },
        {
          "title": "Uyarı oluştur / gönder",
          "plugin": "notifications",
          "action": "send_alert",
          "fields": [
            {
              "name": "severity",
              "label": "Önem",
              "type": "select",
              "options": [
                "warning",
                "critical",
                "info"
              ]
            },
            {
              "name": "category",
              "label": "Kategori",
              "value": "operations",
              "maxLength": 80
            },
            {
              "name": "title",
              "label": "Başlık",
              "required": true,
              "maxLength": 200
            },
            {
              "name": "message",
              "label": "Mesaj",
              "type": "textarea",
              "required": true,
              "maxLength": 4000
            }
          ]
        },
        {
          "title": "Dış webhook kanalı tanımla (Slack/Discord/HTTPS)",
          "plugin": "notifications",
          "action": "configure_channel",
          "approval": "Bildirim webhook adresi bu cihazda kaydedilsin mi?",
          "fields": [
            {
              "name": "name",
              "label": "Kanal adı",
              "value": "default",
              "required": true,
              "maxLength": 64
            },
            {
              "name": "kind",
              "label": "Tür",
              "type": "select",
              "options": [
                "generic_https",
                "slack",
                "discord"
              ]
            },
            {
              "name": "webhook_url",
              "label": "HTTPS Webhook URL",
              "type": "url",
              "required": true,
              "maxLength": 1024
            }
          ]
        }
      ]
    },
    {
      "id": "saas_platform",
      "label": "Bulut SaaS, JWT & Abonelik",
      "forms": [
        {
          "title": "SaaS platform ve abonelik özeti",
          "plugin": "saas_platform",
          "action": "status",
          "fields": []
        },
        {
          "title": "Yeni kullanıcı hesabı oluştur (JWT)",
          "plugin": "saas_platform",
          "action": "register_user",
          "fields": [
            {
              "name": "email",
              "label": "E-posta",
              "required": true,
              "maxLength": 200
            },
            {
              "name": "password",
              "label": "Parola (en az 10 karakter)",
              "type": "password",
              "required": true,
              "maxLength": 256
            },
            {
              "name": "display_name",
              "label": "Görünen ad",
              "maxLength": 120
            }
          ]
        },
        {
          "title": "Kullanıcı girişi (JWT üret)",
          "plugin": "saas_platform",
          "action": "login_user",
          "fields": [
            {
              "name": "email",
              "label": "E-posta",
              "required": true,
              "maxLength": 200
            },
            {
              "name": "password",
              "label": "Parola",
              "type": "password",
              "required": true,
              "maxLength": 256
            }
          ]
        },
        {
          "title": "JWT oturum ve kota doğrula",
          "plugin": "saas_platform",
          "action": "verify_token",
          "fields": [
            {
              "name": "access_token",
              "label": "Bearer / JWT Token",
              "type": "textarea",
              "required": true,
              "maxLength": 2000
            }
          ]
        },
        {
          "title": "İzole kiracı (user_id) notu kaydet",
          "plugin": "saas_platform",
          "action": "tenant_save_note",
          "fields": [
            {
              "name": "access_token",
              "label": "JWT Token",
              "type": "password",
              "required": true,
              "maxLength": 2000
            },
            {
              "name": "title",
              "label": "Başlık",
              "required": true,
              "maxLength": 200
            },
            {
              "name": "content",
              "label": "İçerik",
              "type": "textarea",
              "required": true,
              "maxLength": 8000
            }
          ]
        },
        {
          "title": "İzole kiracı notlarımı listele",
          "plugin": "saas_platform",
          "action": "tenant_list_notes",
          "fields": [
            {
              "name": "access_token",
              "label": "JWT Token",
              "type": "password",
              "required": true,
              "maxLength": 2000
            }
          ]
        },
        {
          "title": "Ödeme sağlayıcı webhook sırrı kaydet",
          "plugin": "saas_platform",
          "action": "configure_payment_provider",
          "approval": "Abonelik ödeme webhook HMAC sırrı kaydedilsin mi?",
          "fields": [
            {
              "name": "provider",
              "label": "Ödeme sağlayıcı",
              "type": "select",
              "options": [
                "lemonsqueezy",
                "paddle",
                "gumroad",
                "paytr",
                "iyzico"
              ]
            },
            {
              "name": "webhook_secret",
              "label": "Webhook HMAC sırrı",
              "type": "password",
              "required": true,
              "maxLength": 512
            }
          ]
        }
      ]
    },
    {
      "id": "repair_capsules",
      "label": "İmzalı Onarım Kapsülleri",
      "forms": [
        {
          "title": "Onarım kapsülü motoru durumu",
          "plugin": "repair_capsules",
          "action": "status",
          "fields": []
        },
        {
          "title": "Kayıtlı onarım kapsüllerini listele",
          "plugin": "repair_capsules",
          "action": "list_capsules",
          "fields": [
            {
              "name": "limit",
              "label": "Sınır",
              "type": "number",
              "value": "30",
              "min": 1,
              "max": 100,
              "step": 1
            }
          ]
        },
        {
          "title": "HMAC-SHA256 imzalı onarım kapsülü oluştur",
          "plugin": "repair_capsules",
          "action": "create_capsule",
          "approval": "İmzalı ve geri alınabilir onarım kapsülü manifestosu oluşturulsun mu?",
          "fields": [
            {
              "name": "title",
              "label": "Kapsül başlığı",
              "required": true,
              "maxLength": 160
            },
            {
              "name": "description",
              "label": "Açıklama",
              "maxLength": 1000
            },
            {
              "name": "operations",
              "label": "Atomik adımlar (JSON dizi: file_write / json_set / text_replace)",
              "type": "json",
              "required": true
            }
          ]
        },
        {
          "title": "Kapsül HMAC-SHA256 imzasını doğrula",
          "plugin": "repair_capsules",
          "action": "verify_capsule",
          "fields": [
            {
              "name": "capsule_id",
              "label": "Kapsül ID (cap-...)",
              "required": true,
              "maxLength": 64
            }
          ]
        },
        {
          "title": "Uygulama öncesi ön kontrol (Preflight)",
          "plugin": "repair_capsules",
          "action": "preflight_capsule",
          "fields": [
            {
              "name": "capsule_id",
              "label": "Kapsül ID (cap-...)",
              "required": true,
              "maxLength": 64
            }
          ]
        },
        {
          "title": "Kapsülü atomik uygula (otomatik yedekli)",
          "plugin": "repair_capsules",
          "action": "apply_capsule",
          "approval": "İmzası doğrulanan onarım kapsülü anlık yedek alınarak uygulansın mı?",
          "fields": [
            {
              "name": "capsule_id",
              "label": "Kapsül ID (cap-...)",
              "required": true,
              "maxLength": 64
            }
          ]
        },
        {
          "title": "Uygulanan kapsülü tam geri al (Rollback)",
          "plugin": "repair_capsules",
          "action": "rollback_capsule",
          "approval": "Kapsül değişiklikleri uygulama öncesi SHA-256 yedeğine geri döndürülsün mü?",
          "fields": [
            {
              "name": "capsule_id",
              "label": "Kapsül ID (cap-...)",
              "required": true,
              "maxLength": 64
            }
          ]
        }
      ]
    },
    {
      "id": "redteam_eval",
      "label": "Red-Team & Kev Provenans",
      "forms": [
        {
          "title": "Güvenlik & dondurulmuş değerlendirme durumu",
          "plugin": "redteam_eval",
          "action": "status",
          "fields": []
        },
        {
          "title": "9 senaryolu izole Prompt Red-Team paketi çalıştır",
          "plugin": "redteam_eval",
          "action": "run_redteam_suite",
          "approval": "9 senaryolu izole (temp DB) güvenlik ve gizli anahtar sızıntı testi çalıştırılsın mı?",
          "fields": []
        },
        {
          "title": "Kev-tarzı provenans mühürlü Frozen Eval çalıştır",
          "plugin": "redteam_eval",
          "action": "run_frozen_eval",
          "fields": [
            {
              "name": "model_tag",
              "label": "Değerlendirilen model etiketi",
              "value": "qwen2.5-coder:7b",
              "maxLength": 120
            }
          ]
        },
        {
          "title": "Üretilen değerlendirme kanıtlarını listele",
          "plugin": "redteam_eval",
          "action": "list_eval_artifacts",
          "fields": [
            {
              "name": "limit",
              "label": "Sınır",
              "type": "number",
              "value": "25",
              "min": 1,
              "max": 100,
              "step": 1
            }
          ]
        },
        {
          "title": "Değerlendirme kanıtının SHA-256 mühür ve git provenansını doğrula",
          "plugin": "redteam_eval",
          "action": "verify_artifact_provenance",
          "fields": [
            {
              "name": "artifact_id",
              "label": "Kanıt ID (redteam-... veya frozen-eval-...)",
              "required": true,
              "maxLength": 120
            }
          ]
        }
      ]
    },
    {
      "id": "lora_studio",
      "label": "LoRA / QLoRA Stüdyosu",
      "forms": [
        {
          "title": "LoRA veri kümesi ve eğitim stüdyosu durumu",
          "plugin": "lora_studio",
          "action": "status",
          "fields": []
        },
        {
          "title": "Onaylı hafıza & Playbook kayıtlarından SFT JSONL hasat et",
          "plugin": "lora_studio",
          "action": "harvest_from_memory",
          "approval": "Gizli veri / CV süzgecinden geçirilmiş SFT eğitim veri kümesi oluşturulsun mu?",
          "fields": [
            {
              "name": "dataset_name",
              "label": "Veri kümesi adı",
              "value": "deeppanda_sft_v1",
              "maxLength": 80
            }
          ]
        },
        {
          "title": "SFT JSONL veri kümesini şema ve sızıntıya karşı doğrula",
          "plugin": "lora_studio",
          "action": "validate_dataset",
          "fields": [
            {
              "name": "dataset_name",
              "label": "Kayıtlı veri kümesi adı (veya aşağıya JSONL yapıştırın)",
              "value": "deeppanda_sft_v1",
              "maxLength": 80
            },
            {
              "name": "jsonl_text",
              "label": "Ham JSONL satırları (opsiyonel)",
              "type": "textarea",
              "maxLength": 200000
            }
          ]
        },
        {
          "title": "Deterministik Train / Validation / Test ayrımı üret",
          "plugin": "lora_studio",
          "action": "split_dataset",
          "approval": "Veri kümesi SHA-256 deterministik olarak train/validation/test dosyalarına bölünsün mü?",
          "fields": [
            {
              "name": "dataset_name",
              "label": "Veri kümesi adı",
              "value": "deeppanda_sft_v1",
              "required": true,
              "maxLength": 80
            },
            {
              "name": "val_ratio",
              "label": "Validation oranı",
              "type": "number",
              "value": "0.15",
              "min": 0.05,
              "max": 0.35,
              "step": "any"
            },
            {
              "name": "test_ratio",
              "label": "Test oranı",
              "type": "number",
              "value": "0.10",
              "min": 0,
              "max": 0.3,
              "step": "any"
            }
          ]
        },
        {
          "title": "WSL2 QLoRA (4-bit NF4) eğitim komutu ve Ollama Modelfile üret",
          "plugin": "lora_studio",
          "action": "generate_training_plan",
          "fields": [
            {
              "name": "base_model",
              "label": "Temel HuggingFace modeli",
              "value": "Qwen/Qwen2.5-Coder-7B-Instruct",
              "maxLength": 160
            },
            {
              "name": "dataset_name",
              "label": "Veri kümesi adı",
              "value": "deeppanda_sft_v1",
              "maxLength": 80
            },
            {
              "name": "vram_gb",
              "label": "Hedef GPU VRAM (GB)",
              "type": "number",
              "value": "8.0",
              "min": 4,
              "max": 192,
              "step": "any"
            },
            {
              "name": "lora_rank",
              "label": "LoRA Rank (r)",
              "type": "number",
              "value": "16",
              "min": 4,
              "max": 128,
              "step": 1
            },
            {
              "name": "epochs",
              "label": "Epoch sayısı",
              "type": "number",
              "value": "3",
              "min": 1,
              "max": 20,
              "step": 1
            }
          ]
        }
      ]
    },
    {
      "id": "arc_lan",
      "label": "ARC-AGI & LAN Kapsül",
      "forms": [
        {
          "title": "ARC-AGI sembolik DSL operatörlerini listele",
          "plugin": "arc_lan",
          "action": "arc_primitives",
          "fields": []
        },
        {
          "title": "ARC matrisini bağlı bileşen ve palet olarak analiz et",
          "plugin": "arc_lan",
          "action": "arc_analyze_grid",
          "fields": [
            {
              "name": "grid",
              "label": "2B tam sayı matrisi (0-9 JSON)",
              "type": "json",
              "required": true
            },
            {
              "name": "diagonal",
              "label": "Çapraz komşuluk dahil",
              "type": "checkbox"
            }
          ]
        },
        {
          "title": "ARC matrisine tekil sembolik dönüşüm uygula",
          "plugin": "arc_lan",
          "action": "arc_transform",
          "fields": [
            {
              "name": "grid",
              "label": "2B tam sayı matrisi (0-9 JSON)",
              "type": "json",
              "required": true
            },
            {
              "name": "operation",
              "label": "Sembolik operatör",
              "type": "select",
              "options": [
                "rotate90",
                "rotate180",
                "rotate270",
                "flip_horizontal",
                "flip_vertical",
                "transpose",
                "crop_foreground",
                "keep_largest_object",
                "keep_smallest_object",
                "scale_2x",
                "tile_2x2",
                "gravity_down",
                "identity"
              ]
            }
          ]
        },
        {
          "title": "Eğitim çiftlerinden deterministik ARC-AGI programı sentezle ve çöz",
          "plugin": "arc_lan",
          "action": "arc_solve",
          "fields": [
            {
              "name": "train",
              "label": "Eğitim çiftleri ([{\"input\":[[...]],\"output\":[[...]]}])",
              "type": "json",
              "required": true
            },
            {
              "name": "test_input",
              "label": "Test girdi matrisi (opsiyonel JSON)",
              "type": "json"
            }
          ]
        },
        {
          "title": "TLS parmak izi + HMAC zincirli LAN paketi oluştur",
          "plugin": "arc_lan",
          "action": "lan_pack_bundle",
          "fields": [
            {
              "name": "filename",
              "label": "Paket dosya adı",
              "value": "capsule_export.json",
              "required": true,
              "maxLength": 120
            },
            {
              "name": "text_content",
              "label": "Metin / JSON içeriği",
              "type": "textarea",
              "required": true,
              "maxLength": 500000
            },
            {
              "name": "shared_secret",
              "label": "Eşler arası paylaşılan sır (en az 8 krk)",
              "type": "password",
              "required": true,
              "maxLength": 256
            },
            {
              "name": "tls_cert_sha256",
              "label": "Eş TLS sertifikası SHA-256 parmak izi (opsiyonel 64 hex)",
              "maxLength": 95
            },
            {
              "name": "chunk_size_bytes",
              "label": "Parça boyutu (bayt)",
              "type": "number",
              "value": "65536",
              "min": 1024,
              "max": 1048576,
              "step": 1
            }
          ]
        },
        {
          "title": "Zincirli LAN paketini doğrula ve diske aç",
          "plugin": "arc_lan",
          "action": "lan_verify_and_unpack",
          "approval": "LAN paketinin TLS parmak izi, HMAC imzası ve parça zinciri doğrulanıp diske kaydedilsin mi?",
          "fields": [
            {
              "name": "bundle",
              "label": "Paketlenmiş LAN bundle JSON nesnesi",
              "type": "json",
              "required": true
            },
            {
              "name": "shared_secret",
              "label": "Eşler arası paylaşılan sır",
              "type": "password",
              "required": true,
              "maxLength": 256
            },
            {
              "name": "expected_tls_cert_sha256",
              "label": "Beklenen eş TLS SHA-256 parmak izi (opsiyonel)",
              "maxLength": 95
            }
          ]
        }
      ]
    },
    {
      "id": "decision_cards",
      "label": "Mimari Karar Kartları",
      "forms": [
        {
          "title": "Küratörlü 13 mimari ve kütüphane karar kartını listele",
          "plugin": "memory",
          "action": "list_decision_cards",
          "fields": [
            {
              "name": "domain",
              "label": "Alan filtresi (opsiyonel: game, devops, agent, finance...)",
              "maxLength": 80
            }
          ]
        },
        {
          "title": "13 karar kartını SQLite + Qdrant vektör hafızasına işle",
          "plugin": "memory",
          "action": "seed_decision_cards",
          "approval": "Provenanslı 13 mimari karar kartı yerel SQLite ve Qdrant vektör belleğine tekilleştirilerek eklensin mi?",
          "fields": [
            {
              "name": "project",
              "label": "Hedef proje etiketi",
              "value": "DeepPanda-AI-Next",
              "maxLength": 200
            }
          ]
        }
      ]
    },
    {
      "id": "jobs_queue",
      "label": "Redis + SQLite İş Kuyruğu",
      "forms": [
        {
          "title": "Redis + SQLite çift katmanlı iş kuyruğu ve kalp atışı durumu",
          "plugin": "jobs",
          "action": "queue_status",
          "fields": []
        },
        {
          "title": "Süresi dolan işçi kiralarını (Redis/SQLite Lease) otomatik kurtar",
          "plugin": "jobs",
          "action": "auto_recover_expired_leases",
          "approval": "Kalp atışı süresi dolan sahipsiz çalışan işler güvenli şekilde kapatılsın mı?",
          "fields": [
            {
              "name": "stale_after_seconds",
              "label": "Zaman aşımı eşiği (sn)",
              "type": "number",
              "value": "300",
              "min": 5,
              "max": 604800,
              "step": 1
            }
          ]
        }
      ]
    },
    {
      "id": "sbom_compliance",
      "label": "SBOM, Tedarik Zinciri & CRA/KVKK",
      "forms": [
        {
          "title": "SBOM & AB CRA / KVKK uyumluluk motoru durumu",
          "plugin": "sbom_compliance",
          "action": "status",
          "fields": []
        },
        {
          "title": "CycloneDX 1.5 SBOM üret (depo veya satır içi manifest)",
          "plugin": "sbom_compliance",
          "action": "generate_sbom",
          "fields": [
            {
              "name": "application_name",
              "label": "Uygulama adı",
              "value": "DeepPanda-AI-Next",
              "maxLength": 80
            },
            {
              "name": "application_version",
              "label": "Sürüm",
              "value": "1.9.0",
              "maxLength": 32
            },
            {
              "name": "requirements_txt",
              "label": "Satır içi requirements.txt (boşsa aktif depoyu tarar)",
              "type": "textarea",
              "maxLength": 30000
            },
            {
              "name": "package_json",
              "label": "Satır içi package.json (opsiyonel JSON)",
              "type": "textarea",
              "maxLength": 30000
            }
          ]
        },
        {
          "title": "SPDX açık kaynak lisans riski ve Copyleft denetimi",
          "plugin": "sbom_compliance",
          "action": "audit_licenses",
          "fields": [
            {
              "name": "distribution_mode",
              "label": "Dağıtım modeli",
              "type": "select",
              "options": [
                "proprietary_commercial",
                "saas_hosted",
                "open_source_permissive"
              ]
            },
            {
              "name": "license_map",
              "label": "Paket -> SPDX lisans eşlemesi (JSON)",
              "type": "json",
              "value": "{\"fastapi\":\"MIT\",\"cryptography\":\"Apache-2.0\",\"pyside6\":\"LGPL-3.0\"}",
              "required": true,
              "maxLength": 20000
            }
          ]
        },
        {
          "title": "Typosquatting, kurulum kancası ve sır tedarik zinciri taraması",
          "plugin": "sbom_compliance",
          "action": "scan_supply_chain_risks",
          "fields": [
            {
              "name": "requirements_txt",
              "label": "requirements.txt içeriği",
              "type": "textarea",
              "value": "fastapi==0.115.6\nhttpx==0.28.1",
              "maxLength": 20000
            },
            {
              "name": "package_json",
              "label": "package.json içeriği (opsiyonel)",
              "type": "textarea",
              "maxLength": 20000
            },
            {
              "name": "code_or_script_snippet",
              "label": "Kod veya betik parçası (entropi/sır taraması)",
              "type": "textarea",
              "maxLength": 20000
            }
          ]
        },
        {
          "title": "AB Siber Dayanıklılık Yasası (CRA) & KVKK uyumluluk puanı",
          "plugin": "sbom_compliance",
          "action": "cra_kvkk_assessment",
          "fields": [
            {
              "name": "sbom_cyclonedx_generated",
              "label": "CycloneDX SBOM üretildi",
              "type": "checkbox",
              "value": true
            },
            {
              "name": "signed_updates_ed25519",
              "label": "Ed25519 imzalı güncelleme doğrulaması aktif",
              "type": "checkbox",
              "value": true
            },
            {
              "name": "local_loopback_default",
              "label": "Varsayılan 127.0.0.1 yerel sınır aktif",
              "type": "checkbox",
              "value": true
            },
            {
              "name": "encrypted_backups_aes256_gcm",
              "label": "AES-256-GCM şifreli yedekleme aktif",
              "type": "checkbox",
              "value": true
            }
          ]
        },
        {
          "title": "SHA-256 mühürlü SBOM + CRA/KVKK uyumluluk paketi dışa aktar",
          "plugin": "sbom_compliance",
          "action": "export_compliance_bundle",
          "approval": "CycloneDX 1.5 SBOM ve CRA/KVKK uyumluluk sertifikası veri dizinine kaydedilsin mi?",
          "fields": [
            {
              "name": "application_name",
              "label": "Uygulama adı",
              "value": "DeepPanda-AI-Next",
              "maxLength": 80
            },
            {
              "name": "application_version",
              "label": "Sürüm",
              "value": "1.9.0",
              "maxLength": 32
            }
          ]
        }
      ]
    },
    {
      "id": "api_forge",
      "label": "OpenAPI 3.1, OWASP & SDK Forge",
      "forms": [
        {
          "title": "API Forge ve OWASP kural seti durumu",
          "plugin": "api_forge",
          "action": "status",
          "fields": []
        },
        {
          "title": "OWASP-sertleştirilmiş OpenAPI 3.1.0 sözleşmesi tasarla",
          "plugin": "api_forge",
          "action": "design_openapi_spec",
          "fields": [
            {
              "name": "service_name",
              "label": "Servis adı",
              "value": "DeepPanda Telemetry API",
              "required": true,
              "maxLength": 80
            },
            {
              "name": "base_url",
              "label": "Temel HTTPS URL",
              "value": "https://api.example.com/v1",
              "maxLength": 200
            },
            {
              "name": "auth_scheme",
              "label": "Kimlik doğrulama şeması",
              "type": "select",
              "options": [
                "bearer_jwt",
                "api_key_header",
                "none"
              ]
            },
            {
              "name": "resources",
              "label": "Kaynaklar (virgülle ayrılmış: sensors, alarms, orders)",
              "value": "sensors, alarms",
              "maxLength": 200
            }
          ]
        },
        {
          "title": "OpenAPI şemasını OWASP API Top 10 (2023) kurallarıyla denetle",
          "plugin": "api_forge",
          "action": "lint_api_security",
          "fields": [
            {
              "name": "service_name",
              "label": "Varsayılan servis adı (özel JSON verilmezse)",
              "value": "DeepPanda Telemetry API",
              "maxLength": 80
            },
            {
              "name": "openapi_spec",
              "label": "OpenAPI 3.x JSON şeması (opsiyonel)",
              "type": "textarea",
              "maxLength": 60000
            }
          ]
        },
        {
          "title": "Tip-güvenli istemci SDK üret (Python httpx / TypeScript / C#)",
          "plugin": "api_forge",
          "action": "generate_typed_sdk",
          "fields": [
            {
              "name": "target_language",
              "label": "Hedef SDK dili",
              "type": "select",
              "options": [
                "python_httpx",
                "typescript_fetch",
                "csharp_httpclient"
              ]
            },
            {
              "name": "service_name",
              "label": "Servis adı",
              "value": "DeepPanda Telemetry API",
              "maxLength": 80
            },
            {
              "name": "resources",
              "label": "Kaynaklar",
              "value": "sensors, alarms",
              "maxLength": 200
            }
          ]
        },
        {
          "title": "Otomatik OpenAPI sözleşme birim testi (unittest) üret",
          "plugin": "api_forge",
          "action": "generate_contract_tests",
          "fields": [
            {
              "name": "service_name",
              "label": "Servis adı",
              "value": "DeepPanda Telemetry API",
              "maxLength": 80
            },
            {
              "name": "resources",
              "label": "Kaynaklar",
              "value": "sensors, alarms",
              "maxLength": 200
            }
          ]
        },
        {
          "title": "OpenAPI 3.1 + SDK + sözleşme testi paketini diske kaydet",
          "plugin": "api_forge",
          "action": "save_api_bundle",
          "approval": "OpenAPI 3.1 sözleşmesi, SDK kodu ve sözleşme testi veri dizinine kaydedilsin mi?",
          "fields": [
            {
              "name": "service_name",
              "label": "Servis adı",
              "value": "DeepPanda Telemetry API",
              "required": true,
              "maxLength": 80
            },
            {
              "name": "target_language",
              "label": "SDK dili",
              "type": "select",
              "options": [
                "python_httpx",
                "typescript_fetch",
                "csharp_httpclient"
              ]
            },
            {
              "name": "resources",
              "label": "Kaynaklar",
              "value": "sensors, alarms",
              "maxLength": 200
            }
          ]
        }
      ]
    },
    {
      "id": "digital_twin_sim",
      "label": "PID Dijital İkiz & Kestirimci Bakım",
      "forms": [
        {
          "title": "Dijital ikiz tesis modelleri ve ISO 10816-3 durumu",
          "plugin": "digital_twin_sim",
          "action": "status",
          "fields": []
        },
        {
          "title": "FOPDT otomatik PID kazanç sentezi ve SVG adım yanıtı (SIMC / Z-N / C-C)",
          "plugin": "digital_twin_sim",
          "action": "tune_pid_controller",
          "fields": [
            {
              "name": "preset",
              "label": "Endüstriyel tesis modeli",
              "type": "select",
              "options": [
                "thermal_furnace",
                "centrifugal_pump_pressure",
                "hydraulic_servo_press"
              ]
            },
            {
              "name": "method",
              "label": "PID ayarlama kuralı",
              "type": "select",
              "options": [
                "simc_skogestad",
                "ziegler_nichols",
                "cohen_coon"
              ]
            },
            {
              "name": "setpoint",
              "label": "Hedef Setpoint (opsiyonel)",
              "type": "number",
              "step": 0.5
            }
          ]
        },
        {
          "title": "Bozucu yük ve sensör gürültüsü altında kapalı çevrim dijital ikiz simülasyonu",
          "plugin": "digital_twin_sim",
          "action": "simulate_plant_twin",
          "fields": [
            {
              "name": "preset",
              "label": "Tesis modeli",
              "type": "select",
              "options": [
                "thermal_furnace",
                "centrifugal_pump_pressure",
                "hydraulic_servo_press"
              ]
            },
            {
              "name": "disturbance_magnitude",
              "label": "Yük bozucusu genliği",
              "type": "number",
              "value": "-12.0",
              "step": 0.5
            },
            {
              "name": "sensor_noise_amplitude",
              "label": "Sensör gürültü genliği",
              "type": "number",
              "value": "0.3",
              "min": 0,
              "step": 0.1
            }
          ]
        },
        {
          "title": "ISO 10816-3 titreşim & rulman (1X / 2X / BPFO) spektral arıza analizi",
          "plugin": "digital_twin_sim",
          "action": "analyze_vibration_bearing",
          "fields": [
            {
              "name": "fault_profile",
              "label": "Titreşim / rulman senaryosu",
              "type": "select",
              "options": [
                "healthy_rotor",
                "unbalance_1x",
                "misalignment_2x",
                "outer_race_spall_bpfo"
              ]
            },
            {
              "name": "shaft_rpm",
              "label": "Şaft devir hızı (RPM)",
              "type": "number",
              "value": "1800",
              "min": 60,
              "max": 60000,
              "step": 10
            }
          ]
        },
        {
          "title": "Kalan Faydalı Ömür (RUL) ve %90 güven aralığı kestirimci bakım hesabı",
          "plugin": "digital_twin_sim",
          "action": "estimate_rul",
          "fields": [
            {
              "name": "failure_threshold",
              "label": "Kritik bakım eşiği (0-95 sağlık puanı)",
              "type": "number",
              "value": "20",
              "min": 0,
              "max": 94,
              "step": 1
            }
          ]
        },
        {
          "title": "SHA-256 mühürlü Dijital İkiz + Kestirimci Bakım raporu kaydet",
          "plugin": "digital_twin_sim",
          "action": "export_twin_report",
          "approval": "Dijital ikiz PID adım yanıtı SVG grafiği ve kestirimci bakım raporu kaydedilsin mi?",
          "fields": [
            {
              "name": "preset",
              "label": "Tesis modeli",
              "type": "select",
              "options": [
                "thermal_furnace",
                "centrifugal_pump_pressure",
                "hydraulic_servo_press"
              ]
            },
            {
              "name": "fault_profile",
              "label": "Titreşim profili",
              "type": "select",
              "options": [
                "healthy_rotor",
                "unbalance_1x",
                "misalignment_2x",
                "outer_race_spall_bpfo"
              ]
            }
          ]
        }
      ]
    },
    {
      "id": "finops_observatory",
      "label": "AI FinOps, Enerji ROI & Sıkıştırma",
      "forms": [
        {
          "title": "AI FinOps model fiyat ve yerel GPU güç kataloğu",
          "plugin": "finops_observatory",
          "action": "status",
          "fields": []
        },
        {
          "title": "Yerel GPU vs Bulut API aylık USD / elektrik (kWh) / karbon ROI hesabı",
          "plugin": "finops_observatory",
          "action": "estimate_roi_and_energy",
          "fields": [
            {
              "name": "reference_cloud_model",
              "label": "Karşılaştırılacak bulut modeli",
              "type": "select",
              "options": [
                "claude_sonnet_4_6",
                "gpt_4_1",
                "gemini_2_5_flash",
                "deepseek_v3",
                "groq_llama_70b"
              ]
            },
            {
              "name": "monthly_requests",
              "label": "Aylık istek adedi",
              "type": "number",
              "value": "15000",
              "min": 1,
              "max": 10000000,
              "step": 500
            },
            {
              "name": "avg_input_tokens",
              "label": "Ortalama girdi token",
              "type": "number",
              "value": "2400",
              "min": 10,
              "max": 200000,
              "step": 100
            },
            {
              "name": "avg_output_tokens",
              "label": "Ortalama çıktı token",
              "type": "number",
              "value": "850",
              "min": 10,
              "max": 64000,
              "step": 50
            },
            {
              "name": "gpu_tdp_watts",
              "label": "Yerel GPU TDP gücü (Watt)",
              "type": "number",
              "value": "115",
              "min": 15,
              "max": 1000,
              "step": 5
            }
          ]
        },
        {
          "title": "Kod koruyucu yapısal Prompt & RAG bağlam sıkıştırıcı",
          "plugin": "finops_observatory",
          "action": "compress_prompt_context",
          "fields": [
            {
              "name": "prompt_text",
              "label": "Sıkıştırılacak prompt / RAG bağlamı",
              "type": "textarea",
              "required": true,
              "maxLength": 80000
            },
            {
              "name": "preserve_code_blocks",
              "label": "Kod bloklarını (```...```) dokunmadan koru",
              "type": "checkbox",
              "value": true
            }
          ]
        },
        {
          "title": "Aylık bütçe ve VRAM'e göre optimal model yönlendirme politikası öner",
          "plugin": "finops_observatory",
          "action": "recommend_routing_budget",
          "fields": [
            {
              "name": "monthly_budget_usd",
              "label": "Aylık bulut bütçe tavanı (USD, 0 = %100 çevrimdışı)",
              "type": "number",
              "value": "0",
              "min": 0,
              "max": 100000,
              "step": 5
            },
            {
              "name": "vram_gb",
              "label": "Yerel GPU VRAM (GB)",
              "type": "number",
              "value": "8",
              "min": 2,
              "max": 192,
              "step": 1
            },
            {
              "name": "privacy_tier",
              "label": "Veri mahremiyet katmanı",
              "type": "select",
              "options": [
                "strict_offline",
                "hybrid_redacted",
                "cloud_burst"
              ]
            }
          ]
        },
        {
          "title": "FinOps kullanım ve gecikme defteri kaydı ekle",
          "plugin": "finops_observatory",
          "action": "record_usage_event",
          "approval": "Bu model kullanım ve gecikme ölçümü yerel FinOps defterine eklensin mi?",
          "fields": [
            {
              "name": "model_id",
              "label": "Model kimliği",
              "type": "select",
              "options": [
                "sovereign_506m_local",
                "ollama_qwen_7b_local",
                "claude_sonnet_4_6",
                "gpt_4_1",
                "gemini_2_5_flash"
              ]
            },
            {
              "name": "input_tokens",
              "label": "Girdi token",
              "type": "number",
              "value": "1800",
              "min": 0,
              "step": 50
            },
            {
              "name": "output_tokens",
              "label": "Çıktı token",
              "type": "number",
              "value": "640",
              "min": 0,
              "step": 50
            },
            {
              "name": "latency_ms",
              "label": "Gecikme (ms)",
              "type": "number",
              "value": "420",
              "min": 0,
              "step": 10
            }
          ]
        },
        {
          "title": "FinOps toplam harcama ve kaçınılan bulut maliyeti raporu",
          "plugin": "finops_observatory",
          "action": "cost_breakdown_report",
          "fields": []
        }
      ]
    },
    {
      "id": "chaos_resilience",
      "label": "SRE Kaos, Devre Kesici & SLO",
      "forms": [
        {
          "title": "SRE kaos dayanıklılık ve SLO yanma eşikleri durumu",
          "plugin": "chaos_resilience",
          "action": "status",
          "fields": []
        },
        {
          "title": "3 durumlu Devre Kesici (CLOSED/OPEN/HALF_OPEN) ve SVG zaman çizelgesi simülatörü",
          "plugin": "chaos_resilience",
          "action": "simulate_circuit_breaker",
          "fields": [
            {
              "name": "fault_profile",
              "label": "Kaos arıza senaryosu",
              "type": "select",
              "options": [
                "downstream_503_outage",
                "latency_brownout",
                "rate_limit_429_storm",
                "intermittent_flaky"
              ]
            },
            {
              "name": "total_requests",
              "label": "Simülasyon istek sayısı",
              "type": "number",
              "value": "60",
              "min": 12,
              "max": 400,
              "step": 10
            },
            {
              "name": "failure_threshold",
              "label": "Devre açma hata eşiği",
              "type": "number",
              "value": "4",
              "min": 1,
              "max": 25,
              "step": 1
            }
          ]
        },
        {
          "title": "Yeniden deneme fırtınası (Thundering Herd vs Full-Jitter) kıyaslaması",
          "plugin": "chaos_resilience",
          "action": "benchmark_retry_strategies",
          "fields": [
            {
              "name": "concurrent_clients",
              "label": "Eşzamanlı istemci sayısı",
              "type": "number",
              "value": "80",
              "min": 5,
              "max": 2000,
              "step": 10
            },
            {
              "name": "max_retries",
              "label": "Maksimum yeniden deneme",
              "type": "number",
              "value": "4",
              "min": 1,
              "max": 8,
              "step": 1
            }
          ]
        },
        {
          "title": "Google SRE çok pencereli (1s/6s/72s) SLO hata bütçesi yanma hızı analizi",
          "plugin": "chaos_resilience",
          "action": "calculate_slo_burn_rate",
          "fields": [
            {
              "name": "slo_target_percent",
              "label": "SLO hedef yüzdesi (ör. 99.9 veya 99.95)",
              "type": "number",
              "value": "99.9",
              "min": 90,
              "max": 99.999,
              "step": 0.05
            },
            {
              "name": "error_rate_1h",
              "label": "Son 1 saat hata oranı (0.0 - 1.0)",
              "type": "number",
              "value": "0.0004",
              "min": 0,
              "max": 1,
              "step": 0.0001
            }
          ]
        },
        {
          "title": "SHA-256 mühürlü SRE Kaos & SLO dayanıklılık raporu kaydet",
          "plugin": "chaos_resilience",
          "action": "export_resilience_report",
          "approval": "SRE Devre Kesici SVG çizelgesi ve SLO hata bütçesi raporu kaydedilsin mi?",
          "fields": [
            {
              "name": "fault_profile",
              "label": "Arıza senaryosu",
              "type": "select",
              "options": [
                "downstream_503_outage",
                "latency_brownout",
                "rate_limit_429_storm"
              ]
            }
          ]
        }
      ]
    },
    {
      "id": "formal_verifier",
      "label": "Biçimsel Doğrulama & Sözleşme İspatı",
      "forms": [
        {
          "title": "Biçimsel model denetçisi (Kripke BFS & Tarjan SCC) durumu",
          "plugin": "formal_verifier",
          "action": "status",
          "fields": []
        },
        {
          "title": "Durum makinesi güvenlik değişmezi ispatı ve karşı-örnek (counterexample) arama",
          "plugin": "formal_verifier",
          "action": "verify_state_machine",
          "fields": [
            {
              "name": "preset",
              "label": "Yerleşik kritik durum makinesi",
              "type": "select",
              "options": [
                "plc_safety_interlock",
                "escrow_payment_settlement",
                "zero_trust_auth_session"
              ]
            },
            {
              "name": "inject_safety_bug",
              "label": "Karşı-örnek izini test etmek için kasıtlı güvenlik açığı enjekte et",
              "type": "checkbox",
              "value": false
            }
          ]
        },
        {
          "title": "Tarjan SCC algoritmasıyla Deadlock ve Livelock döngüsü tespiti",
          "plugin": "formal_verifier",
          "action": "detect_deadlocks_and_livelocks",
          "fields": [
            {
              "name": "preset",
              "label": "Durum makinesi",
              "type": "select",
              "options": [
                "plc_safety_interlock",
                "escrow_payment_settlement",
                "zero_trust_auth_session"
              ]
            }
          ]
        },
        {
          "title": "Python Design-by-Contract (ön-koşul, ölü kod ve değişken varsayılan) AST denetimi",
          "plugin": "formal_verifier",
          "action": "audit_python_contracts",
          "fields": [
            {
              "name": "python_code",
              "label": "Denetlenecek Python kaynak kodu",
              "type": "textarea",
              "required": true,
              "value": "def transfer(amount: float) -> float:\n    if amount <= 0:\n        raise ValueError('amount > 0')\n    return round(amount, 2)\n",
              "maxLength": 40000
            }
          ]
        },
        {
          "title": "SHA-256 mühürlü biçimsel doğrulama ispat sertifikası kaydet",
          "plugin": "formal_verifier",
          "action": "export_proof_certificate",
          "approval": "Durum makinesi güvenlik ve deadlock-özgürlüğü ispat sertifikası kaydedilsin mi?",
          "fields": [
            {
              "name": "preset",
              "label": "Durum makinesi",
              "type": "select",
              "options": [
                "plc_safety_interlock",
                "escrow_payment_settlement",
                "zero_trust_auth_session"
              ]
            }
          ]
        }
      ]
    },
    {
      "id": "iac_shield",
      "label": "IaC Kalkanı (Docker, K8s & CI)",
      "forms": [
        {
          "title": "CIS Docker, Kubernetes Restricted ve GitHub Actions SLSA durumu",
          "plugin": "iac_shield",
          "action": "status",
          "fields": []
        },
        {
          "title": "Dockerfile CIS güvenlik ve sır sızıntısı denetimi",
          "plugin": "iac_shield",
          "action": "audit_dockerfile",
          "fields": [
            {
              "name": "dockerfile_content",
              "label": "Dockerfile içeriği",
              "type": "textarea",
              "required": true,
              "value": "FROM python:3.12.10-slim\nUSER 10001:10001\nHEALTHCHECK CMD python -c 'print(1)'\n",
              "maxLength": 40000
            }
          ]
        },
        {
          "title": "Docker Compose / Kubernetes YAML yetki ve ağ izolasyonu denetimi",
          "plugin": "iac_shield",
          "action": "audit_compose_or_k8s",
          "fields": [
            {
              "name": "manifest_yaml",
              "label": "docker-compose.yml veya Kubernetes Pod/Deployment YAML",
              "type": "textarea",
              "required": true,
              "maxLength": 50000
            }
          ]
        },
        {
          "title": "GitHub Actions iş akışı SLSA komut enjeksiyonu denetimi",
          "plugin": "iac_shield",
          "action": "audit_github_workflow",
          "fields": [
            {
              "name": "workflow_yaml",
              "label": ".github/workflows/*.yml içeriği",
              "type": "textarea",
              "required": true,
              "maxLength": 50000
            }
          ]
        },
        {
          "title": "CIS-sıkılaştırılmış (non-root, read_only, cap_drop) Dockerfile & Compose üret",
          "plugin": "iac_shield",
          "action": "generate_hardened_iac",
          "fields": [
            {
              "name": "stack",
              "label": "Uygulama yığını",
              "type": "select",
              "options": [
                "python_fastapi",
                "nodejs_service"
              ]
            },
            {
              "name": "service_name",
              "label": "Servis adı",
              "value": "sovereign-api",
              "maxLength": 60
            },
            {
              "name": "service_port",
              "label": "Servis portu (127.0.0.1 loopback)",
              "type": "number",
              "value": "8080",
              "min": 1024,
              "max": 65535,
              "step": 1
            }
          ]
        }
      ]
    },
    {
      "id": "edge_export",
      "label": "Edge AI, GGUF VRAM & Modelfile",
      "forms": [
        {
          "title": "GGUF kuantizasyon formatları ve hedef Edge/GPU donanım profilleri",
          "plugin": "edge_export",
          "action": "status",
          "fields": []
        },
        {
          "title": "Model boyutu ve bağlama göre GQA KV-Cache + GGUF VRAM sığma planlayıcısı",
          "plugin": "edge_export",
          "action": "plan_quantization_vram",
          "fields": [
            {
              "name": "param_billions",
              "label": "Model büyüklüğü (Milyar parametre, ör. 0.5, 7, 14, 32)",
              "type": "number",
              "value": "7",
              "min": 0.1,
              "max": 405,
              "step": 0.5
            },
            {
              "name": "context_length",
              "label": "Bağlam penceresi (token)",
              "type": "number",
              "value": "8192",
              "min": 512,
              "max": 131072,
              "step": 512
            },
            {
              "name": "hardware_target",
              "label": "Hedef donanım",
              "type": "select",
              "options": [
                "rtx_4060_8gb",
                "rtx_4090_24gb",
                "jetson_orin_nano_8gb",
                "apple_m3_16gb",
                "cpu_avx2_ddr5_32gb"
              ]
            }
          ]
        },
        {
          "title": "5 farklı Edge/GPU/CPU donanımı için tek bakışta sığma ve hız (tok/sn) matrisi",
          "plugin": "edge_export",
          "action": "hardware_fit_matrix",
          "fields": [
            {
              "name": "param_billions",
              "label": "Model büyüklüğü (Milyar parametre)",
              "type": "number",
              "value": "7",
              "min": 0.1,
              "max": 405,
              "step": 0.5
            },
            {
              "name": "quantization",
              "label": "Kuantizasyon formatı",
              "type": "select",
              "options": [
                "Q4_K_M",
                "Q5_K_M",
                "Q6_K",
                "Q8_0",
                "BF16",
                "IQ3_XS"
              ]
            }
          ]
        },
        {
          "title": "Ollama Modelfile ve llama-quantize GGUF dönüşüm reçetesi üret",
          "plugin": "edge_export",
          "action": "generate_ollama_modelfile",
          "fields": [
            {
              "name": "model_name",
              "label": "Model adı",
              "value": "deeppanda-edge-coder",
              "maxLength": 60
            },
            {
              "name": "quantization",
              "label": "GGUF kuantizasyonu",
              "type": "select",
              "options": [
                "Q4_K_M",
                "Q5_K_M",
                "Q8_0",
                "BF16"
              ]
            }
          ]
        },
        {
          "title": "Modelfile + Edge AI dağıtım reçetesini diske kaydet",
          "plugin": "edge_export",
          "action": "save_deployment_recipe",
          "approval": "Ollama Modelfile ve Edge AI dağıtım planı veri dizinine kaydedilsin mi?",
          "fields": [
            {
              "name": "model_name",
              "label": "Model adı",
              "value": "deeppanda-edge-coder",
              "maxLength": 60
            },
            {
              "name": "param_billions",
              "label": "Milyar parametre",
              "type": "number",
              "value": "7",
              "min": 0.1,
              "step": 0.5
            }
          ]
        }
      ]
    },
    {
      "id": "privacy_dlp",
      "label": "KVKK / GDPR DLP & k-Anonimlik",
      "forms": [
        {
          "title": "KVKK / GDPR sağlama toplamlı kişisel veri dedektörleri durumu",
          "plugin": "privacy_dlp",
          "action": "status",
          "fields": []
        },
        {
          "title": "TCKN (Mod-10), TR IBAN (Mod-97), Kredi Kartı (Luhn), E-posta ve Telefon tara",
          "plugin": "privacy_dlp",
          "action": "scan_pii_and_secrets",
          "fields": [
            {
              "name": "text",
              "label": "Taranacak metin veya günlük kaydı",
              "type": "textarea",
              "required": true,
              "maxLength": 60000
            }
          ]
        },
        {
          "title": "Bulut LLM gönderimi öncesi KVKK / GDPR kişisel verileri maskele",
          "plugin": "privacy_dlp",
          "action": "redact_for_cloud_prompt",
          "fields": [
            {
              "name": "mode",
              "label": "Maskeleme modu",
              "type": "select",
              "options": [
                "placeholder_tags",
                "hmac_pseudonym",
                "mask_stars"
              ]
            },
            {
              "name": "text",
              "label": "Maskelenecek metin",
              "type": "textarea",
              "required": true,
              "maxLength": 60000
            }
          ]
        },
        {
          "title": "Tablosal veri kümesi k-Anonimlik ve l-Çeşitlilik yeniden kimliklendirme analizi",
          "plugin": "privacy_dlp",
          "action": "evaluate_k_anonymity",
          "fields": [
            {
              "name": "records",
              "label": "Kayıt dizisi (JSON Array)",
              "type": "json",
              "required": true,
              "value": "[{\"yas\":\"30-39\",\"sehir\":\"Ankara\",\"tani\":\"A\"},{\"yas\":\"30-39\",\"sehir\":\"Ankara\",\"tani\":\"B\"},{\"yas\":\"30-39\",\"sehir\":\"Ankara\",\"tani\":\"C\"}]",
              "maxLength": 60000
            },
            {
              "name": "quasi_identifiers",
              "label": "Yarı-tanımlayıcı sütunlar (JSON Array)",
              "type": "json",
              "required": true,
              "value": "[\"yas\",\"sehir\"]",
              "maxLength": 1000
            },
            {
              "name": "sensitive_attribute",
              "label": "Hassas nitelik sütunu (l-Çeşitlilik için opsiyonel)",
              "value": "tani",
              "maxLength": 80
            }
          ]
        },
        {
          "title": "Ham veri saklamayan SHA-256 mühürlü KVKK DLP denetim kaydı dışa aktar",
          "plugin": "privacy_dlp",
          "action": "export_dlp_audit_log",
          "approval": "Yalnızca maskelenmiş çıktıyı içeren KVKK DLP denetim sertifikası kaydedilsin mi?",
          "fields": [
            {
              "name": "text",
              "label": "Maskelenecek metin",
              "type": "textarea",
              "required": true,
              "maxLength": 60000
            }
          ]
        }
      ]
    }
  ];

  const panel = document.querySelector('#tools-panel');
  const openButton = document.querySelector('#open-tools');
  const closeButton = document.querySelector('#close-tools');
  const tabs = document.querySelector('#tools-tabs');
  const body = document.querySelector('#tools-body');
  if (!panel || !openButton || !closeButton || !tabs || !body) return;

  async function invoke(plugin, action, payload = {}) {
    const isDraft = plugin === '__task_draft__';
    const endpoint = isDraft ? '/api/tasks/draft' : `/api/plugins/${plugin}/actions/${action}`;
    const response = await fetch(endpoint, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(isDraft ? payload : { payload }),
    });
    let result;
    try {
      result = await response.json();
    } catch {
      throw new Error(`${response.status}: Sunucu geçerli JSON yanıtı döndürmedi.`);
    }
    if (!response.ok) {
      const detail = typeof result.detail === 'string' ? result.detail : JSON.stringify(result.detail || result);
      throw new Error(`${response.status}: ${detail || 'İşlem tamamlanamadı.'}`);
    }
    return result;
  }

  function readFileBase64(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result).split(',', 2)[1] || '');
      reader.onerror = () => reject(new Error('Dosya okunamadı.'));
      reader.onabort = () => reject(new Error('Dosya okuma işlemi iptal edildi.'));
      reader.readAsDataURL(file);
    });
  }

  function collectLinks(value, found = { downloads: [], jobs: [] }) {
    if (Array.isArray(value)) {
      value.forEach((item) => collectLinks(item, found));
    } else if (value && typeof value === 'object') {
      for (const [key, item] of Object.entries(value)) {
        if (key === 'download_url' && typeof item === 'string' && item.startsWith('/api/assets/')) {
          found.downloads.push({ url: item, name: value.filename || value.asset_id || item });
        } else if (key === 'job_id' && typeof item === 'string') {
          found.jobs.push(item);
        } else {
          collectLinks(item, found);
        }
      }
    }
    return found;
  }

  function renderResult(container, result, spec) {
    container.replaceChildren();
    if (spec.plugin === 'prompt_library' && ['local_search', 'online_search', 'online_get'].includes(spec.action)) {
      const prompts = spec.action === 'local_search' ? result.prompts : [result.prompt];
      const entries = spec.action === 'online_search' ? result.prompts : prompts;
      if (!Array.isArray(entries) || entries.length > 10 || entries.some((prompt) =>
        !prompt || typeof prompt.title !== 'string' || typeof prompt.content !== 'string' ||
        prompt.content.length > 40000 || (spec.action === 'online_search' &&
          (prompt.preview !== true || typeof prompt.id !== 'string' || !prompt.id || prompt.id.length > 200)))) {
        throw new Error('Şablon yanıtı geçersiz.');
      }

      function renderPrompt(prompt, preview) {
        const card = document.createElement('article');
        card.className = 'memory-result';
        const title = document.createElement('strong');
        title.textContent = prompt.title;
        const content = document.createElement('pre');
        content.className = 'tools-output';
        content.textContent = prompt.content;
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'memory-timeline';
        button.textContent = preview ? 'Tam şablonu getir' : 'Taslağa ekle';
        const status = document.createElement('p');
        status.className = 'memory-status';
        status.setAttribute('role', 'status');
        button.addEventListener('click', async () => {
          if (preview) {
            if (!window.confirm(`Şablon kimliği prompts.chat adresine gönderilsin mi?\n${prompt.id}`)) return;
            button.disabled = true;
            status.textContent = 'Şablon getiriliyor...';
            try {
              const response = await invoke('prompt_library', 'online_get', { id: prompt.id, approved: true });
              const full = response.prompt;
              if (!full || full.id !== prompt.id || typeof full.title !== 'string' ||
                  typeof full.content !== 'string' || !full.content || full.content.length > 40000) {
                throw new Error('Şablon yanıtı geçersiz.');
              }
              card.replaceChildren(renderPrompt(full, false));
            } catch (error) {
              status.textContent = error.message;
              button.disabled = false;
            }
            return;
          }
          const input = document.querySelector('#message');
          const combined = input.value ? `${input.value}\n\n${prompt.content}` : prompt.content;
          if (combined.length > 20000) {
            status.textContent = 'Taslak ve şablon toplamı 20.000 karakteri aşıyor.';
            return;
          }
          input.value = combined;
          status.textContent = 'Şablon taslağa eklendi; gönderilmedi.';
          input.focus();
        });
        card.append(title, content, button, status);
        return card;
      }
      for (const prompt of entries) container.append(renderPrompt(prompt, spec.action === 'online_search'));
      return;
    }
    if (typeof result?.preview?.thumbnail_data_url === 'string' && result.preview.thumbnail_data_url.startsWith('data:image/png;base64,')) {
      const thumb = document.createElement('img');
      thumb.src = result.preview.thumbnail_data_url;
      thumb.alt = result.asset?.filename || 'Önizleme';
      thumb.style.cssText = 'max-width:240px;max-height:240px;border-radius:8px;border:1px solid #cbd5e1;display:block;margin-bottom:8px;';
      container.append(thumb);
    }
    const rawSvg =
      (typeof result?.svg_chart === 'string' && result.svg_chart) ||
      (typeof result?.step_response?.svg_chart === 'string' && result.step_response.svg_chart) ||
      (typeof result?.simulation?.svg_chart === 'string' && result.simulation.svg_chart) ||
      '';
    if (rawSvg && rawSvg.trim().startsWith('<svg')) {
      const svgImg = document.createElement('img');
      const utf8Bytes = new TextEncoder().encode(rawSvg);
      let bin = '';
      for (const b of utf8Bytes) bin += String.fromCharCode(b);
      svgImg.src = `data:image/svg+xml;base64,${window.btoa(bin)}`;
      svgImg.alt = 'Canlı Mühendislik Grafiği';
      svgImg.style.cssText = 'max-width:100%;border-radius:10px;border:1px solid #334155;display:block;margin-bottom:10px;';
      container.append(svgImg);
    }
    const { downloads, jobs } = collectLinks(result);
    for (const item of downloads) {
      const link = document.createElement('a');
      link.href = item.url;
      link.textContent = `İndir: ${item.name}`;
      link.target = '_blank';
      link.rel = 'noopener';
      link.className = 'tools-link';
      container.append(link);
    }
    for (const jobId of [...new Set(jobs)]) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'memory-timeline';
      button.textContent = `İşi izle: ${jobId}`;
      button.addEventListener('click', () => document.querySelector('#open-jobs')?.click());
      container.append(button);
    }
    for (const item of Array.isArray(result.setup_urls) ? result.setup_urls : []) {
      if (!item || typeof item.url !== 'string' || typeof item.name !== 'string') continue;
      try {
        const url = new URL(item.url);
        if (url.protocol !== 'https:') continue;
      } catch {
        continue;
      }
      const link = document.createElement('a');
      link.href = item.url;
      link.textContent = item.name;
      link.target = '_blank';
      link.rel = 'noopener';
      link.className = 'tools-link';
      container.append(link);
    }
    const pre = document.createElement('pre');
    pre.className = 'tools-output';
    pre.textContent = JSON.stringify(result, null, 2);
    container.append(pre);
  }

  function buildField(field) {
    const label = document.createElement('label');
    label.className = 'tools-field';
    const caption = document.createElement('span');
    caption.textContent = field.maxBytes ? `${field.label} (en fazla ${field.maxBytes / 1_000_000} MB)` : field.label;
    let input;
    if (field.type === 'textarea' || field.type === 'lines' || field.type === 'json') {
      input = document.createElement('textarea');
      input.rows = 4;
    } else if (field.type === 'select') {
      input = document.createElement('select');
      for (const option of field.options) {
        const element = document.createElement('option');
        element.value = option;
        element.textContent = option || 'Tümü';
        input.append(element);
      }
    } else {
      input = document.createElement('input');
      input.type = field.type || 'text';
      if (field.accept) input.accept = field.accept;
      if (field.step) input.step = field.step;
    }
    input.name = field.name;
    if (field.placeholder) input.placeholder = field.placeholder;
    if (field.type === 'checkbox') {
      input.checked = Boolean(field.value);
    } else if (field.value !== undefined && field.type !== 'file') {
      input.value = String(field.value);
    }
    if (field.required && field.type !== 'file') input.required = true;
    if (field.maxLength !== undefined) input.maxLength = field.maxLength;
    if (field.pattern) input.pattern = field.pattern;
    if (field.min !== undefined) input.min = field.min;
    if (field.max !== undefined) input.max = field.max;
    if (field.type === 'checkbox') {
      label.classList.add('tools-check');
      label.append(input, caption);
    } else {
      label.append(caption, input);
    }
    return label;
  }

  async function buildPayload(form, spec) {
    const payload = {};
    for (const field of spec.fields) {
      const input = form.elements.namedItem(field.name);
      if (field.type === 'file') {
        const file = input.files && input.files[0];
        if (!file) {
          if (field.required) throw new Error(`${field.label} seçilmedi.`);
          continue;
        }
        if (file.size > field.maxBytes) {
          throw new Error(`${field.label} boyutu en fazla ${field.maxBytes / 1_000_000} MB olabilir.`);
        }
        payload.filename = file.name;
        payload.content_base64 = await readFileBase64(file);
      } else if (field.type === 'checkbox') {
        payload[field.name] = input.checked;
      } else if (field.type === 'number') {
        if (input.value !== '') {
          const value = Number(input.value);
          if (!Number.isFinite(value)) throw new Error(`${field.label} sonlu bir sayı olmalı.`);
          payload[field.name] = value;
        }
      } else if (field.type === 'json') {
        if (input.value.trim() !== '') {
          try {
            payload[field.name] = JSON.parse(input.value);
          } catch {
            throw new Error(`${field.label} geçerli JSON olmalı.`);
          }
        }
      } else if (field.type === 'lines') {
        const lines = input.value.split('\n').map((line) => line.trim()).filter(Boolean);
        if (field.maxLines !== undefined && lines.length > field.maxLines) {
          throw new Error(`${field.label} en fazla ${field.maxLines} satır olabilir.`);
        }
        if (field.maxLineLength !== undefined && lines.some((line) => line.length > field.maxLineLength)) {
          throw new Error(`${field.label} satırları en fazla ${field.maxLineLength} karakter olabilir.`);
        }
        if (lines.length) payload[field.name] = lines;
      } else if (field.preserveWhitespace) {
        if (input.value !== '') payload[field.name] = input.value;
      } else if (input.value.trim() !== '') {
        payload[field.name] = input.value.trim();
      }
    }
    if (
      spec.plugin === 'reports' &&
      spec.action === 'export' &&
      !payload.content &&
      (payload.report === undefined || payload.report === null)
    ) {
      throw new Error('İçerik veya rapor verisi girilmeli.');
    }
    return payload;
  }

  function buildForm(spec) {
    const form = document.createElement('form');
    form.className = 'tools-form';
    const title = document.createElement('h3');
    title.textContent = spec.title;
    form.append(title);
    spec.fields.forEach((field) => form.append(buildField(field)));
    const submit = document.createElement('button');
    submit.type = 'submit';
    submit.className = spec.approval ? 'document-delete-button' : 'memory-timeline';
    submit.textContent = spec.approval ? 'Onayla ve çalıştır' : 'Çalıştır';
    const status = document.createElement('p');
    status.className = 'memory-status';
    status.setAttribute('role', 'status');
    const output = document.createElement('div');
    output.className = 'tools-result';
    form.append(submit, status, output);
    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      output.replaceChildren();
      submit.disabled = true;
      status.textContent = 'Doğrulanıyor...';
      try {
        const payload = await buildPayload(form, spec);
        const approvalText = spec.plugin === 'prompt_library' && ['online_search', 'online_get'].includes(spec.action)
          ? `${spec.approval}\n${payload.query || payload.id || ''}` : spec.approval;
        if (approvalText && !window.confirm(approvalText)) {
          status.textContent = 'Onay verilmedi; işlem yapılmadı.';
          return;
        }
        if (spec.approval) payload.approved = true;
        status.textContent = 'Çalışıyor...';
        const result = await invoke(spec.plugin, spec.action, payload);
        status.textContent = spec.plugin === 'prompt_library' && spec.action === 'local_search' && result.installed === false
          ? 'Yerel katalog henüz indirilmedi; yukarıdan onayla ve indir.'
          : spec.action === 'status'
          ? 'Durum alındı; özellik kullanılabilirliği aşağıda gösteriliyor.'
          : Array.isArray(result.skipped_reports) && result.skipped_reports.length
            ? `Tamamlandı; okunamayan raporlar: ${result.skipped_reports.join(', ')}`
            : 'Tamamlandı.';
        renderResult(output, result, spec);
      } catch (error) {
        status.textContent = error.message;
      } finally {
        submit.disabled = false;
      }
    });
    return form;
  }

  async function renderProposals() {
    body.replaceChildren();
    const status = document.createElement('p');
    status.className = 'memory-status';
    status.textContent = 'Öneriler yükleniyor...';
    const list = document.createElement('div');
    list.className = 'memory-results';
    body.append(status, list);
    try {
      const { proposals } = await invoke('memory', 'proposals');
      status.textContent = proposals.length ? `${proposals.length} bekleyen öğrenme önerisi.` : 'Bekleyen öğrenme önerisi yok.';
      for (const proposal of proposals) {
        const item = document.createElement('article');
        item.className = 'memory-result';
        const heading = document.createElement('strong');
        heading.textContent = proposal.title;
        const meta = document.createElement('span');
        meta.textContent = [proposal.project, proposal.category, `${Math.round(proposal.expires_in / 3600)} sa kaldı`].filter(Boolean).join(' · ');
        const content = document.createElement('p');
        content.textContent = proposal.content;
        const approve = document.createElement('button');
        approve.type = 'button';
        approve.className = 'document-delete-button';
        approve.textContent = 'Hafızaya kaydet';
        approve.addEventListener('click', async () => {
          if (!window.confirm('Bu not kalıcı hafızaya kaydedilsin mi?')) return;
          try {
            await invoke('memory', 'approve_proposal', { proposal_id: proposal.proposal_id, approved: true });
            renderProposals();
          } catch (error) {
            status.textContent = error.message;
          }
        });
        const reject = document.createElement('button');
        reject.type = 'button';
        reject.className = 'memory-timeline';
        reject.textContent = 'Reddet';
        reject.addEventListener('click', async () => {
          try {
            await invoke('memory', 'reject_proposal', { proposal_id: proposal.proposal_id });
            renderProposals();
          } catch (error) {
            status.textContent = error.message;
          }
        });
        item.append(heading, meta, content, approve, reject);
        list.append(item);
      }
    } catch (error) {
      status.textContent = error.message;
    }
  }

  function selectTab(id) {
    for (const button of tabs.querySelectorAll('button')) {
      button.setAttribute('aria-selected', String(button.dataset.tool === id));
    }
    if (id === 'proposals') {
      renderProposals();
      return;
    }
    const tool = TOOLS.find((item) => item.id === id);
    body.replaceChildren(...tool.forms.map(buildForm));
  }

  for (const tool of [...TOOLS, { id: 'proposals', label: 'Öğrenme önerileri' }]) {
    const button = document.createElement('button');
    button.type = 'button';
    button.role = 'tab';
    button.dataset.tool = tool.id;
    button.textContent = tool.label;
    button.addEventListener('click', () => selectTab(tool.id));
    tabs.append(button);
  }

  openButton.addEventListener('click', () => {
    const jobsPanel = document.querySelector('#jobs-panel');
    if (jobsPanel && !jobsPanel.hidden) document.querySelector('#close-jobs')?.click();
    for (const other of document.querySelectorAll('.conversation section[id$="-panel"]')) {
      if (other !== panel && other.id !== 'intent-panel') other.hidden = true;
    }
    panel.hidden = false;
    if (!tabs.querySelector('[aria-selected="true"]')) selectTab('system');
  });
  closeButton.addEventListener('click', () => {
    panel.hidden = true;
  });
  document.querySelectorAll('.top-actions button').forEach((button) => {
    if (button !== openButton) button.addEventListener('click', () => { panel.hidden = true; });
  });
})();
