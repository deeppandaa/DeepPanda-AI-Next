from __future__ import annotations

import base64
import json
import re
from pathlib import Path
from typing import Any

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from desktop.autonomous_runner_widget import AutonomousRunnerWidget
from desktop.context import AppContext, error_text
from desktop.tasks import run_background
from desktop.widgets import ResultView, StatusLabel
from desktop.windows_host import HOST_FORMS

WEB_FORMS_FILE = Path(__file__).with_name("tool_forms.json")
DRAFT = "__task_draft__"

_DOC = 20_000_000

# Forms for features that live in the web app's main panels (app.js / cloud.js) and for the new
# integrations. Same schema as frontend/tools.js TOOLS so one form builder serves both.
EXTRA_GROUPS: list[dict[str, Any]] = [
    {"id": "multi_agent", "label": "Çoklu Ajan & Ortak Hibrit Konsey", "forms": [
        {"title": "Ortak hibrit konsey durumu (Claude+GPT+Gemini+Yerel)", "plugin": "multi_agent",
         "action": "hybrid_status", "fields": []},
        {"title": "Ortak hibrit geliştirme çalıştır (Claude+GPT+Gemini+Yerel)", "plugin": "multi_agent",
         "action": "hybrid_run",
         "approval": "İstek Claude, GPT, Gemini ve yerel modellerden oluşan Ortak Hibrit Konsey'de çalıştırılsın mı?",
         "fields": [
             {"name": "request", "label": "Mühendislik / yazılım isteği", "type": "textarea",
              "required": True, "maxLength": 12000},
             {"name": "providers", "label": "Sağlayıcı filtresi (satır başına; boş = aktif tümü)",
              "type": "lines", "maxLines": 8, "placeholder": "anthropic\nopenai\ngemini\nollama"},
             {"name": "save_project", "label": "Projeyi kaydet ve test et (opsiyonel ad, örn: hybrid_app)",
              "maxLength": 64}]},
        {"title": "NEXUS uzman takım kadroları (Agency-Agents)", "plugin": "multi_agent",
         "action": "rosters", "fields": []},
        {"title": "NEXUS kalite döngülü uzman akışı çalıştır (Dev ↔ Reality Checker)", "plugin": "multi_agent",
         "action": "nexus_run",
         "approval": "İstek seçilen NEXUS uzman kadrosunda otomatik Dev ↔ Reality Checker kalite döngüsüyle çalıştırılsın mı?",
         "fields": [
             {"name": "request", "label": "Mühendislik / güvenlik / ürün isteği", "type": "textarea",
              "required": True, "maxLength": 12000},
             {"name": "roster", "label": "NEXUS uzman kadrosu", "type": "select",
              "options": ["startup_mvp", "ai_code_security_audit", "embedded_scada_firmware", "enterprise_feature", "incident_response"]},
             {"name": "max_revisions", "label": "Reality Checker düzeltme sınırı", "type": "number", "value": "2", "min": 0, "max": 3},
             {"name": "require_code", "label": "Doğrulanabilir kod bloğu zorunlu olsun", "type": "checkbox"},
             {"name": "model", "label": "Yerel model (opsiyonel, boş = hibrit/otomatik)", "maxLength": 200}]},
        {"title": "Reality Checker kanıt denetimi (Anti-Fantezi Kapısı)", "plugin": "multi_agent",
         "action": "reality_check",
         "fields": [
             {"name": "candidate_text", "label": "Denetlenecek aday çıktı / kod", "type": "textarea",
              "required": True, "maxLength": 60000},
             {"name": "reviewer_text", "label": "Önceki denetçi notu (opsiyonel)", "type": "textarea", "maxLength": 20000},
             {"name": "roster", "label": "Kadro profili", "type": "select",
              "options": ["startup_mvp", "ai_code_security_audit", "embedded_scada_firmware", "enterprise_feature", "incident_response"]},
             {"name": "require_code", "label": "Kod bloğu zorunlu", "type": "checkbox"}]},
        {"title": "Yerel çoklu ajan rolleri", "plugin": "multi_agent", "action": "roles", "fields": []},
        {"title": "Yerel çoklu ajan akışı", "plugin": "multi_agent", "action": "run",
         "approval": "İstek Qwen/Ollama üzerinde beş yerel ajan aşamasından geçirilsin mi? Ajanlar dosya, ağ veya araç erişimi kullanmaz.",
         "fields": [
             {"name": "request", "label": "İstek", "type": "textarea", "required": True, "maxLength": 6000},
             {"name": "model", "label": "Yerel model (boş = otomatik)"}]},
    ]},
    {"id": "deeppanda_native_brain", "label": "Sıfırdan Native Beyin & 8 Mikro Ajan", "forms": [
        {"title": "Native Beyin ve GPU çalışma ortamı durumu", "plugin": "deeppanda_native_brain",
         "action": "status", "fields": []},
        {"title": "Aktif beyin ve öğrenme klasörü konumu (Sabit / Özel kullanıcı yolu)",
         "plugin": "deeppanda_native_brain", "action": "get_brain_location", "fields": []},
        {"title": "Öğrenme ve beyin klasörü konumunu değiştir (Kullanıcıya özel bağlama)",
         "plugin": "deeppanda_native_brain", "action": "set_brain_location",
         "approval": "Aktif öğrenme ve beyin klasörü bu kullanıcı profili için seçilen yola bağlansın mı?",
         "fields": [
             {"name": "brain_dir", "label": "Öğrenme ve beyin klasörü yolu", "required": True, "maxLength": 320},
             {"name": "gpu_python", "label": "İsteğe bağlı GPU Python yürütücüsü (.venv-native-brain)", "maxLength": 320},
             {"name": "copy_existing", "label": "Mevcut ağırlık ve hafıza dosyalarını hedefe kopyala",
              "type": "checkbox", "checked": True}]},
        {"title": "Öğrenme ve beyin konumunu sabit varsayılan alana döndür",
         "plugin": "deeppanda_native_brain", "action": "reset_brain_location",
         "approval": "Özel beyin konumu kaldırılıp sabit varsayılan veri alanına dönülsün mü?",
         "fields": []},
        {"title": "Disk merak kaşifi durumu ve öğrenilen dosya istatistikleri (F:\\)",
         "plugin": "deeppanda_native_brain", "action": "disk_curiosity_status", "fields": []},
        {"title": "GitHub açık kaynak veri seti durumu ve lisans özeti",
         "plugin": "deeppanda_native_brain", "action": "github_dataset_status", "fields": []},
        {"title": "GitHub açık kaynak veri seti indir ve DP-PureCode olarak dönüştür",
         "plugin": "deeppanda_native_brain", "action": "harvest_github_datasets",
         "approval": "Seçilen MIT/Apache-2.0/BSD lisanslı açık kaynak GitHub veri setleri indirilip DP-PureCode ve Türkçe eğitim örneklerine dönüştürülsün mü? (GPL/AGPL otomatik engellenir)",
         "fields": [
             {"name": "custom_repo", "label": "İsteğe bağlı özel GitHub deposu (owner/repo, boş = yerleşik MIT kaynakları)",
              "placeholder": "TheAlgorithms/Python", "maxLength": 160},
             {"name": "custom_jsonl_path", "label": "Özel depo içi JSONL yolu (opsiyonel)",
              "placeholder": "output/dataset.jsonl", "maxLength": 200},
             {"name": "max_samples_per_source", "label": "Kaynak başına maksimum örnek sınırı",
              "type": "number", "value": "180", "min": 10, "max": 600}]},
        {"title": "HuggingFace açık kaynak veri seti durumu ve lisans özeti",
         "plugin": "deeppanda_native_brain", "action": "huggingface_dataset_status", "fields": []},
        {"title": "HuggingFace Hub veri seti indir ve DP-PureCode / Türkçe diyaloğa dönüştür",
         "plugin": "deeppanda_native_brain", "action": "harvest_huggingface_datasets",
         "approval": "MIT/Apache-2.0 lisanslı HuggingFace veri setleri (HumanEval, Türkçe Talimatlar, CodeAlpaca) indirilip eğitim derlemine dönüştürülsün mü?",
         "fields": [
             {"name": "custom_dataset", "label": "İsteğe bağlı özel HuggingFace veri seti (owner/dataset, boş = yerleşik kaynaklar)",
              "placeholder": "merve/turkish_instructions", "maxLength": 160},
             {"name": "max_samples_per_source", "label": "Kaynak başına maksimum örnek sınırı",
              "type": "number", "value": "180", "min": 10, "max": 500}]},
        {"title": "DP-PureCode modülünü izole sandbox içinde canlı çalıştır ve _dp_selftest() kanıtla",
         "plugin": "deeppanda_native_brain", "action": "verify_purecode_sandbox",
         "fields": [
             {"name": "code", "label": "Test edilecek Python / DP-PureCode kodu", "type": "textarea",
              "required": True, "maxLength": 30000},
             {"name": "timeout_seconds", "label": "Maksimum çalışma bütçesi (sn)",
              "type": "number", "value": "2.5", "step": "any", "min": 0.5, "max": 8.0}]},
        {"title": "Eğitim veri seti kalite testi yap, fazlalıkları ele ve 70 eklenti otonom derslerini tamamla",
         "plugin": "deeppanda_native_brain", "action": "audit_and_curate_dataset",
         "approval": "Tüm eğitim veri setleri test edilip kopya/gürültülü kayıtlar elensin ve 70 eklenti + donanım otonom dersleri tamamlansın mı?",
         "fields": []},
        {"title": "Hedef diski / klasörü merak sırasıyla tara ve öğren (F:\\ Disk Curiosity Explorer)",
         "plugin": "deeppanda_native_brain", "action": "explore_disk_curiosity",
         "approval": "Seçilen disk veya klasör (sistem ve özel anahtar kasaları hariç tutularak) merak sırasıyla taranıp DP-PureCode derslerine dönüştürülsün mü?",
         "fields": [
             {"name": "target_root", "label": "Taranacak disk veya klasör kökü", "value": "F:\\", "maxLength": 260},
             {"name": "max_items_to_learn", "label": "Bu turda öğrenilecek maksimum merak öğesi",
              "type": "number", "value": "25", "min": 1, "max": 80},
             {"name": "max_walk_files", "label": "Maksimum dosya tarama bütçesi",
              "type": "number", "value": "3000", "min": 50, "max": 15000},
             {"name": "persist_root", "label": "Bu diski arka plan otonom izleme listesine kaydet",
              "type": "checkbox", "checked": True}]},
        {"title": "Boşta otomatik öz-evrim (Idle Dream) durumu ve bekleyen ders sayısı",
         "plugin": "deeppanda_native_brain", "action": "idle_evolve_status", "fields": []},
        {"title": "Rüya Alt-Beyni (Dream Subcortex) durumu ve Ana Çekirdek sınav raporu",
         "plugin": "deeppanda_native_brain", "action": "dream_subcortex_status", "fields": []},
        {"title": "Ana Çekirdek ile Rüya Alt-Beynini sorgula, sına ve gerekirse eğit",
         "plugin": "deeppanda_native_brain", "action": "interrogate_dream_subcortex",
         "approval": "506M Ana Çekirdek, Rüya Alt-Beynine çok görevli sınav soruları sorup hatalı yanıtları bizzat eğitsin mi?",
         "fields": [
             {"name": "auto_retrain_on_fail", "label": "Sınavda eksik çıkarsa Ana Çekirdek doğrularıyla anında yeniden eğit",
              "type": "checkbox", "checked": True}]},
        {"title": "12 soruluk 2-deneme insan sınavı & Rüya Modeli (sovereign_pro 22.7M) eksik eğitimi",
         "plugin": "deeppanda_native_brain", "action": "human_gap_exam_and_evolve",
         "approval": "Ana Çekirdek 12 insan senaryosuyla 2'şer kez sınansın ve başarısız kalınan konularda Rüya Modeli GPU üzerinde eğitilsin mi?",
         "fields": [
             {"name": "epochs", "label": "Rüya Modeli GPU eğitim turu (epoch)",
              "type": "number", "value": "12", "min": 6, "max": 20}]},
        {"title": "Boşta otomatik öz-evrim ayarları (süre, ders eşiği ve anlık birleştirme)",
         "plugin": "deeppanda_native_brain", "action": "configure_idle_evolution",
         "approval": "Bilgisayar boşta kaldığında otomatik GPU evrim ayarları güncellensin mi?",
         "fields": [
             {"name": "enabled", "label": "Boşta otomatik evrim aktif", "type": "checkbox", "checked": True},
             {"name": "min_user_idle_seconds", "label": "Minimum klavye/fare boşta kalma süresi (sn)",
              "type": "number", "value": "120", "min": 10, "max": 3600},
             {"name": "min_new_lessons", "label": "Minimum biriken yeni ders eşiği",
              "type": "number", "value": "4", "min": 1, "max": 200},
             {"name": "epochs_per_dream", "label": "Uyku evrimi başına epoch sayısı",
              "type": "number", "value": "8", "min": 2, "max": 30},
             {"name": "consolidate_if_pending_now", "label": "Bekleyen ders varsa beklemeden hemen şimdi GPU'ya işle",
              "type": "checkbox"}]},
        {"title": "Bilgisayardaki tüm yapay zekaları ve merak edilen yazılımları otonom tara (AI Radar + Curiosity)",
         "plugin": "deeppanda_native_brain", "action": "scan_ai_radar",
         "fields": [
             {"name": "max_curiosity_inspections", "label": "Tek geçişte maksimum yazılım/PE merak incelemesi",
              "type": "number", "value": "8", "min": 1, "max": 25}]},
        {"title": "Merak edilen belirli bir yazılımı veya süreci statik incele (PE / Teknoloji Yığını)",
         "plugin": "deeppanda_native_brain", "action": "inspect_software",
         "fields": [
             {"name": "target", "label": "Süreç adı veya .exe dosya yolu (örn: ollama.exe veya DeepPanda.exe)",
              "required": True, "value": "ollama.exe", "maxLength": 500}]},
        {"title": "Merak motorunun keşfettiği yazılımlar ve teknoloji yığınları günlüğü",
         "plugin": "deeppanda_native_brain", "action": "curiosity_feed",
         "fields": [
             {"name": "limit", "label": "Kayıt sayısı", "type": "number", "value": "25", "min": 1, "max": 200}]},
        {"title": "Arka plan otonom AI Radarı & yazılım izleme servisi (Başlat / Durdur)",
         "plugin": "deeppanda_native_brain", "action": "autonomous_radar_daemon",
         "approval": "Arka plan otonom AI Radarı ve merak odaklı statik yazılım inceleyici servisi değiştirilsin mi?",
         "fields": [
             {"name": "mode", "label": "Servis modu", "type": "select", "options": ["start", "stop"], "value": "start"},
             {"name": "interval_seconds", "label": "Tarama aralığı (saniye)", "type": "number",
              "value": "30", "min": 10, "max": 600}]},
        {"title": "Eğitim veri seti, telemetri ve ağırlık istatistikleri", "plugin": "deeppanda_native_brain",
         "action": "dataset_stats", "fields": []},
        {"title": "Çok görevli sıfırdan eğitim veri seti üret ve birleştir (PLAN/CODE/QA/DECIDE)",
         "plugin": "deeppanda_native_brain", "action": "build_dataset",
         "approval": "Sıfırdan eğitim veri seti ve canlı telemetri kayıtları derlenip birleştirilsin mi?",
         "fields": [
             {"name": "repeat_factor", "label": "Çoğaltma / dengeleme katsayısı", "type": "number",
              "value": "35", "min": 1, "max": 200}]},
        {"title": "Sıfırdan BPE Tokenizer + Transformer eğit (DeepPandaBrainCore · Tensor Core)",
         "plugin": "deeppanda_native_brain", "action": "train_scratch",
         "approval": "BPE Tokenizer ve Decoder-Only Transformer modeli Tensor Core / BF16 hızlandırıcılarıyla sıfırdan eğitilip canlı ağırlıklara yüklensin mi?",
         "fields": [
             {"name": "profile", "label": "Model ölçek profili (<600M 8GB VRAM korumalı)", "type": "select",
              "options": ["sovereign_500m", "sovereign_titan", "sovereign_ultra", "sovereign_pro", "deep_coder", "balanced", "prototype"],
              "value": "sovereign_500m"},
             {"name": "epochs", "label": "Epoch sayısı", "type": "number", "value": "8", "min": 1, "max": 80},
             {"name": "batch_size", "label": "Batch boyutu (8x Tensor Core hizalı)", "type": "number", "value": "24", "min": 4, "max": 128},
             {"name": "lr", "label": "Öğrenme oranı (LR)", "type": "number", "value": "0.00022",
              "step": "any", "min": 0.000001, "max": 0.05},
             {"name": "repeat_factor", "label": "Veri seti çoğaltma katsayısı", "type": "number",
              "value": "6", "min": 1, "max": 200},
             {"name": "vocab_size", "label": "BPE sözlük boyutu (vocab_size)", "type": "number",
              "value": "8192", "min": 512, "max": 16384}]},
        {"title": "Native Beyin doğrudan çıkarım (GQA · KV-Cache · PURECODE / CHAT / TOOL_CALL / PLAN)",
         "plugin": "deeppanda_native_brain", "action": "infer",
         "fields": [
             {"name": "task", "label": "Görev etiketi", "type": "select",
              "options": ["PURECODE", "CHAT", "TOOL_CALL", "CODE", "PLAN", "PREDICT", "EXECUTIVE", "QA", "DECIDE"], "value": "PURECODE"},
             {"name": "input", "label": "Girdi (örn: gorev=atomik json konfigurasyon ve sha256 butunluk kasasi)",
              "type": "textarea", "required": True, "maxLength": 8000,
              "value": "gorev=atomik json konfigurasyon ve sha256 butunluk kasasi"},
             {"name": "max_new_tokens", "label": "Maksimum yeni token", "type": "number",
              "value": "280", "min": 8, "max": 640},
             {"name": "temperature", "label": "Örnekleme sıcaklığı (0 = deterministik argmax)", "type": "number",
              "value": "0", "step": "any", "min": 0, "max": 1.5},
             {"name": "top_k", "label": "Top-K filtre (0 = kapalı)", "type": "number",
              "value": "0", "min": 0, "max": 100},
             {"name": "repetition_penalty", "label": "Tekrar cezası (1.0 = kapalı)", "type": "number",
              "value": "1.05", "step": "any", "min": 1.0, "max": 1.5}]},
        {"title": "Çalışma alışkanlığı analizi ve bir sonraki adım tahmini (Sovereign Predictor)",
         "plugin": "deeppanda_native_brain", "action": "predict_next", "fields": []},
        {"title": "Kodu DeepPanda özgün DP-PureCode ekolüne dönüştür ve imza puanla",
         "plugin": "deeppanda_native_brain", "action": "purecode_transform",
         "fields": [
             {"name": "task_hint", "label": "Modül görev imzası", "value": "sovereign_module", "maxLength": 80},
             {"name": "code", "label": "Dönüştürülecek Python kodu", "type": "textarea",
              "required": True, "maxLength": 30000}]},
        {"title": "Öz-izleme defteri, şaşkınlık (surprise) skoru ve başka AI'lardan hasat özeti",
         "plugin": "deeppanda_native_brain", "action": "self_reflection", "fields": []},
        {"title": "Yerel çalışma alışkanlığı izleyicisi (Başlat / Durdur / Anlık Gözlem)",
         "plugin": "deeppanda_native_brain", "action": "watch_workflow",
         "approval": "Yerel çalışma alışkanlığı sensörü (yalnızca yerel süreç kategorileri, parola/gizli sekme filtreli) çalıştırılsın mı?",
         "fields": [
             {"name": "mode", "label": "İzleyici modu", "type": "select",
              "options": ["snapshot", "start", "stop"], "value": "snapshot"},
             {"name": "interval_seconds", "label": "Örnekleme aralığı (saniye, start modu için)",
              "type": "number", "value": "15", "min": 5, "max": 300},
             {"name": "custom_action", "label": "Özel eylem etiketi (opsiyonel)", "maxLength": 64}]},
        {"title": "Biriken AI hasatları ve alışkanlıklarla beyni evrimleştir (Experience Replay GPU)",
         "plugin": "deeppanda_native_brain", "action": "evolve_now",
         "approval": "Başka yapay zekalardan hasat edilen DP-PureCode dersleri ve çalışma alışkanlığı gözlemleriyle yönetici beyin GPU üzerinde evrimleştirilsin mi?",
         "fields": [
             {"name": "profile", "label": "Model ölçek profili", "type": "select",
              "options": ["sovereign_500m", "sovereign_titan", "sovereign_ultra", "sovereign_pro", "deep_coder", "balanced", "prototype"],
              "value": "sovereign_500m"},
             {"name": "epochs", "label": "Evrim epoch sayısı", "type": "number", "value": "8", "min": 2, "max": 40},
             {"name": "repeat_factor", "label": "Deneyim tekrar katsayısı", "type": "number",
              "value": "12", "min": 5, "max": 100}]},
        {"title": "Adım metrikleri ve Mikro Yönetici kararı (KL / Keyword / Shift)",
         "plugin": "deeppanda_native_brain", "action": "evaluate_step",
         "fields": [
             {"name": "sender", "label": "Gönderen ajan adımı", "type": "select",
              "options": [
                  "agent_01_planner", "agent_02_code_fixer", "agent_03_py_writer",
                  "agent_04_test_runner", "agent_05_qa_critic", "agent_06_exe_builder",
                  "agent_07_mounter", "agent_08_smoke_tester"
              ], "value": "agent_04_test_runner"},
             {"name": "exit_code", "label": "Çıkış kodu (exit_code)", "type": "number", "value": "0", "min": 0, "max": 255},
             {"name": "candidate_output", "label": "Aday çıktı (stdout / kod)", "type": "textarea", "maxLength": 12000},
             {"name": "hidden_shift_score", "label": "Gizli katman kayma skoru", "type": "number",
              "value": "0.25", "step": "any", "min": 0, "max": 20}]},
        {"title": "8 Mikro Ajan uçtan uca üretim ve EXE paketleme hattını çalıştır",
         "plugin": "deeppanda_native_brain", "action": "run_pipeline",
         "approval": "8 mikro ajanlı üretim, otomatik hata onarımı, PyInstaller EXE derleme ve duman testi (smoke_test) hattı çalıştırılsın mı?",
         "fields": [
             {"name": "project_name", "label": "Proje adı (projects/<ad>)", "required": True,
              "value": "dp_native_cli", "maxLength": 48},
             {"name": "task_prompt", "label": "Hedef görev tanımı", "type": "textarea", "required": True,
              "value": "sistem saati ve durum raporu json cli", "maxLength": 4000},
             {"name": "engine_mode", "label": "Çekirdek çalışma modu", "type": "select",
              "options": ["zero_qwen", "hybrid_flywheel"], "value": "zero_qwen"},
             {"name": "initial_code", "label": "Başlangıç kodu (opsiyonel — self-healing onarım testi için hatalı kod verebilirsiniz)",
              "type": "textarea", "maxLength": 20000},
             {"name": "max_retries", "label": "Maksimum onarım döngüsü (0 = sınırsız onaylı yerel döngü)",
              "type": "number", "value": "0", "min": 0, "max": 50},
             {"name": "build_exe", "label": "PyInstaller ile tek parça .exe derle ve monte et",
              "type": "checkbox", "checked": True}]},
    ]},
    {"id": "memory", "label": "Hafıza", "forms": [
        {"title": "Hafızada ara", "plugin": "memory", "action": "search", "fields": [
            {"name": "query", "label": "Arama", "required": True, "maxLength": 500},
            {"name": "project", "label": "Proje"}, {"name": "category", "label": "Kategori"},
            {"name": "source", "label": "Kaynak"},
            {"name": "limit", "label": "Sınır", "type": "number", "value": "20", "min": 1, "max": 100}]},
        {"title": "Anlamsal (semantik) bellek araması", "plugin": "memory", "action": "semantic_search", "fields": [
            {"name": "query", "label": "Anlamsal sorgu / hata tanımı", "required": True, "maxLength": 500},
            {"name": "project", "label": "Proje"},
            {"name": "category", "label": "Kategori"},
            {"name": "limit", "label": "Sınır", "type": "number", "value": "10", "min": 1, "max": 50}]},
        {"title": "Deneyim reçetesi (Playbook) kaydet", "plugin": "memory", "action": "save_playbook",
         "approval": "Bu çözüm reçetesi (playbook) kalıcı hafızaya kaydedilsin mi?", "fields": [
            {"name": "title", "label": "Reçete başlığı", "required": True, "maxLength": 200},
            {"name": "domain", "label": "Alan (örn: ecommerce, testing)", "value": "general", "maxLength": 80},
            {"name": "trigger_pattern", "label": "Tetikleyici hata / senaryo kalıbı", "required": True, "maxLength": 500},
            {"name": "steps", "label": "Doğrulanmış adımlar (satır başına bir)", "type": "lines", "required": True, "maxLines": 20},
            {"name": "constraints", "label": "Kısıtlar (satır başına bir)", "type": "lines", "maxLines": 20}]},
        {"title": "Playbook reçetelerini listele", "plugin": "memory", "action": "list_playbooks", "fields": [
            {"name": "domain", "label": "Alan filtresi"},
            {"name": "limit", "label": "Sınır", "type": "number", "value": "25", "min": 1, "max": 100}]},
        {"title": "Senaryoya uygun Playbook eşleştir", "plugin": "memory", "action": "match_playbook", "fields": [
            {"name": "scenario", "label": "Karşılaşılan hata veya hedef", "type": "textarea", "required": True, "maxLength": 1000},
            {"name": "domain", "label": "Alan (opsiyonel)"}]},
        {"title": "Qdrant + nomic-embed vektör hafıza durumu", "plugin": "memory", "action": "vector_status", "fields": []},
        {"title": "Mevcut hafızayı Qdrant vektör indeksine aktar", "plugin": "memory", "action": "vector_reindex",
         "approval": "SQLite hafıza ve playbook kayıtları Qdrant vektör koleksiyonlarına yeniden indekslensin mi?", "fields": [
            {"name": "limit", "label": "Maksimum kayıt", "type": "number", "value": "500", "min": 1, "max": 2000}]},
        {"title": "Zaman çizelgesi", "plugin": "memory", "action": "timeline", "fields": [
            {"name": "project", "label": "Proje"},
            {"name": "limit", "label": "Sınır", "type": "number", "value": "20", "min": 1, "max": 100}]},
        {"title": "Kategoriler / projeler", "plugin": "memory", "action": "taxonomy", "fields": []},
        {"title": "Not kaydet", "plugin": "memory", "action": "remember",
         "approval": "Bu not kalıcı hafızaya kaydedilsin mi?", "fields": [
            {"name": "title", "label": "Başlık", "required": True, "maxLength": 200},
            {"name": "project", "label": "Proje"},
            {"name": "category", "label": "Kategori", "value": "general"},
            {"name": "content", "label": "İçerik", "type": "textarea", "required": True, "maxLength": 20000}]},
        {"title": "Öğrenme önerileri", "plugin": "memory", "action": "proposals", "fields": []},
        {"title": "Öneriyi hafızaya kaydet", "plugin": "memory", "action": "approve_proposal",
         "approval": "Bu öneri kalıcı hafızaya kaydedilsin mi?", "fields": [
            {"name": "proposal_id", "label": "Öneri ID", "required": True}]},
        {"title": "Öneriyi reddet", "plugin": "memory", "action": "reject_proposal", "fields": [
            {"name": "proposal_id", "label": "Öneri ID", "required": True}]},
        {"title": "Kaynağı önizle", "plugin": "memory", "action": "preview_source", "fields": [
            {"name": "source", "label": "Kaynak", "required": True}]},
        {"title": "Kaynağı sil", "plugin": "memory", "action": "delete_source",
         "approval": "Bu kaynağa ait tüm hafıza kayıtları silinsin mi?", "fields": [
            {"name": "source", "label": "Kaynak", "required": True}]},
        {"title": "Hafızayı dışa aktar", "plugin": "memory", "action": "export",
         "approval": "Hafıza dışa aktarılsın mı?", "fields": []},
    ]},
    {"id": "documents", "label": "Belgeler", "forms": [
        {"title": "Belge yükle", "plugin": "documents", "action": "ingest", "approval": "Belge yüklensin ve dizinlensin mi?",
         "fields": [{"name": "file", "label": "Belge", "type": "file", "required": True, "maxBytes": _DOC}]},
        {"title": "Belgeler", "plugin": "documents", "action": "list", "fields": [
            {"name": "limit", "label": "Sınır", "type": "number", "value": "100", "min": 1, "max": 500}]},
        {"title": "Belgelerde ara", "plugin": "documents", "action": "search", "fields": [
            {"name": "query", "label": "Arama", "required": True, "maxLength": 500},
            {"name": "limit", "label": "Sınır", "type": "number", "value": "10", "min": 1, "max": 10}]},
        {"title": "Belge önizle", "plugin": "documents", "action": "preview", "fields": [
            {"name": "document_id", "label": "Belge ID", "required": True}]},
        {"title": "Sayfa / slayt / tablo bazlı zengin belge önizle", "plugin": "documents", "action": "rich_preview", "fields": [
            {"name": "document_id", "label": "Belge ID (32 hex)", "required": True, "maxLength": 32, "pattern": "[a-f0-9]{32}"},
            {"name": "start_page", "label": "Başlangıç sayfası", "type": "number", "value": "1", "min": 1, "max": 500},
            {"name": "max_pages", "label": "Sayfa / slayt sınırı", "type": "number", "value": "5", "min": 1, "max": 25}]},
        {"title": "Belge sil", "plugin": "documents", "action": "delete", "approval": "Belge kalıcı olarak silinsin mi?",
         "fields": [{"name": "document_id", "label": "Belge ID", "required": True}]},
        {"title": "Belgeyi bilgi tabanına dizinle", "plugin": "knowledge", "action": "index",
         "approval": "Belge Qdrant bilgi tabanına dizinlensin mi?", "fields": [
            {"name": "document_id", "label": "Belge ID", "required": True}]},
        {"title": "Bilgi tabanında ara", "plugin": "knowledge", "action": "search", "fields": [
            {"name": "query", "label": "Arama", "required": True},
            {"name": "limit", "label": "Sınır", "type": "number", "value": "5", "min": 1, "max": 20}]},
        {"title": "Bilgi tabanından kaldır", "plugin": "knowledge", "action": "delete",
         "approval": "Belge bilgi tabanından kaldırılsın mı?", "fields": [
            {"name": "document_id", "label": "Belge ID", "required": True}]},
        {"title": "Belge analizi (LangGraph)", "plugin": "analysis", "action": "run",
         "approval": "Belge yerel modelle analiz edilsin mi?", "fields": [
            {"name": "document_id", "label": "Belge ID", "required": True},
            {"name": "question", "label": "Soru", "type": "textarea", "required": True,
             "value": "Mimariyi, giriş noktalarını, bağımlılıkları, güven sınırlarını ve riskleri özetle."},
            {"name": "model", "label": "Model (boş = otomatik)"}]},
    ]},
    {"id": "tasks", "label": "Görevler", "forms": [
        {"title": "Görev taslağı (plan)", "plugin": DRAFT, "action": "draft", "fields": [
            {"name": "request", "label": "İstek", "type": "textarea", "required": True, "maxLength": 4000},
            {"name": "model", "label": "Model (boş = otomatik)"}]},
        {"title": "Görev oluştur", "plugin": "tasks", "action": "create", "fields": [
            {"name": "request", "label": "İstek", "type": "textarea", "required": True},
            {"name": "steps", "label": "Adımlar (satır başına bir)", "type": "lines", "required": True, "maxLines": 20}]},
        {"title": "Görevler", "plugin": "tasks", "action": "list", "fields": [
            {"name": "limit", "label": "Sınır", "type": "number", "value": "50", "min": 1, "max": 100}]},
        {"title": "Görev ayrıntısı", "plugin": "tasks", "action": "get", "fields": [
            {"name": "task_id", "label": "Görev ID", "required": True}]},
        {"title": "Görevi onayla", "plugin": "tasks", "action": "approve", "approval": "Görev planı onaylansın mı?",
         "fields": [{"name": "task_id", "label": "Görev ID", "required": True}]},
        {"title": "Adım durumu", "plugin": "tasks", "action": "update_step", "approval": "Adım durumu güncellensin mi?",
         "fields": [
            {"name": "task_id", "label": "Görev ID", "required": True},
            {"name": "step_index", "label": "Adım no", "type": "number", "value": "0", "min": 0, "max": 50},
            {"name": "status", "label": "Durum", "type": "select", "options": ["in_progress", "completed", "blocked", "pending"]},
            {"name": "evidence", "label": "Kanıt / not", "type": "textarea"}]},
        {"title": "Görevi doğrula", "plugin": "tasks", "action": "verify", "fields": [
            {"name": "task_id", "label": "Görev ID", "required": True}]},
        {"title": "Görevi otonom çalıştır", "plugin": "autonomous_runner", "action": "run",
         "approval": "Görev otonom çalıştırılsın mı? Dosyalar yalnızca agent_sandbox içine yazılır.", "fields": [
            {"name": "task_id", "label": "Görev ID", "required": True},
            {"name": "model", "label": "Model (boş = otomatik)"},
            {"name": "workspace_edits", "label": "Elle düzenlemeler (JSON dizi; otomatik kod yazımı kapalıyken kullanılır)",
             "type": "json", "placeholder": "[{\"path\": \"agent_sandbox/example.py\", \"content\": \"...\"}]"},
            {"name": "auto_code", "label": "Otomatik kod yazımı (model dosyaları yazar, testler geçene kadar en fazla 3 deneme)",
             "type": "checkbox"},
            {"name": "test_command", "label": "Davranış testi komutu (JSON dizi; yalnızca sözdizimi kontrolü yetmez, örn. [\"python\", \"-m\", \"pytest\"])",
             "type": "json", "placeholder": "[\"python\", \"-m\", \"pytest\", \"agent_sandbox/tests\"]"}]},
        {"title": "Otonom çalıştırma durumu", "plugin": "autonomous_runner", "action": "status", "fields": [
            {"name": "runner_id", "label": "Çalıştırma ID", "required": True}]},
        {"title": "Çalıştırmayı iptal et", "plugin": "autonomous_runner", "action": "cancel", "approval": "Otonom çalıştırma iptal edilsin mi?",
         "fields": [{"name": "runner_id", "label": "Çalıştırma ID", "required": True}]},
        {"title": "Adım için değişiklik öner (Qwen)", "plugin": "task_assistant", "action": "propose_change",
         "approval": "Yerel model bu adım için dosya değişikliği önersin mi? (dosyaya yazılmaz)", "fields": [
            {"name": "task_id", "label": "Görev ID", "required": True},
            {"name": "step_index", "label": "Adım no", "type": "number", "value": "0", "min": 0, "max": 50},
            {"name": "path", "label": "Dosya yolu", "required": True},
            {"name": "context_paths", "label": "Bağlam dosyaları", "type": "lines", "maxLines": 10},
            {"name": "instruction", "label": "Talimat", "type": "textarea", "required": True},
            {"name": "model", "label": "Model (boş = otomatik)"}]},
        {"title": "Terk edilmiş eski görevleri arşivle ve kapat", "plugin": "tasks", "action": "archive_stale",
         "approval": "Belirtilen süreden eski yarım kalan görevler denetim iziyle arşivlenip kapatılsın mı? (kayıt silinmez)",
         "fields": [
            {"name": "stale_hours", "label": "Eskilik eşiği (saat)", "type": "number", "value": "12", "min": 0, "max": 8760, "step": 1}]},
    ]},
    {"id": "workspace", "label": "Çalışma alanı (proje içi)", "forms": [
        {"title": "Proje içindeki dosyaları listele", "plugin": "workspace", "action": "list", "fields": [
            {"name": "path", "label": "Proje içi göreli klasör", "value": "."}]},
        {"title": "Proje içindeki dosyayı oku", "plugin": "workspace", "action": "read", "fields": [
            {"name": "path", "label": "Proje içi göreli dosya yolu", "required": True}]},
        {"title": "Proje içi dosyanın yazma önizlemesi", "plugin": "workspace", "action": "preview_write", "fields": [
            {"name": "path", "label": "Proje içi göreli dosya yolu", "required": True},
            {"name": "content", "label": "Yeni içerik", "type": "textarea", "required": True}]},
        {"title": "Proje içi göreli yola dosya yaz (masaüstü için Windows host)", "plugin": "workspace", "action": "write", "approval": "Dosya yazılsın mı? (yedek alınır)",
         "fields": [
            {"name": "path", "label": "Proje içi göreli yol; Windows masaüstü yolu değil", "required": True},
            {"name": "content", "label": "İçerik", "type": "textarea", "required": True},
            {"name": "expected_sha256", "label": "Beklenen SHA-256 (önizlemeden)"}]},
        {"title": "Çalışma alanında izinli komut çalıştır (örn: python dosya.py, pytest, ruff)", "plugin": "workspace", "action": "run", "approval": "Komut çalışma alanında çalıştırılsın mı?",
         "fields": [
            {"name": "command", "label": "Komut", "required": True},
            {"name": "timeout_seconds", "label": "Zaman aşımı (sn)", "type": "number", "value": "120", "min": 1, "max": 900}]},
        {"title": "Yedekten geri al", "plugin": "workspace", "action": "rollback", "approval": "Dosya yedekten geri alınsın mı?",
         "fields": [{"name": "backup_id", "label": "Yedek ID", "required": True}]},
        {"title": "Kod grafiği oluştur", "plugin": "codegraph", "action": "build", "fields": []},
        {"title": "Kod grafiğinde ara", "plugin": "codegraph", "action": "search", "fields": [
            {"name": "query", "label": "Arama", "required": True},
            {"name": "limit", "label": "Sınır", "type": "number", "value": "50", "min": 1, "max": 200}]},
        {"title": "Kod grafiğinde yol", "plugin": "codegraph", "action": "path", "fields": [
            {"name": "source", "label": "Kaynak", "required": True}, {"name": "target", "label": "Hedef", "required": True}]},
        {"title": "Tanılama taraması", "plugin": "diagnostics", "action": "scan", "fields": []},
    ]},
    {"id": "research", "label": "Araştırma", "forms": [
        {"title": "Web'de ara", "plugin": "research", "action": "search", "fields": [
            {"name": "query", "label": "Arama", "required": True},
            {"name": "limit", "label": "Sınır", "type": "number", "value": "5", "min": 1, "max": 10}]},
        {"title": "Web sayfası / URL içeriğini oku", "plugin": "research", "action": "fetch_url",
         "approval": "Verilen açık web adresi indirilip metni okunsun mu?", "fields": [
            {"name": "url", "label": "Açık HTTP/HTTPS adresi", "type": "url", "required": True}]},
        {"title": "Kaynaklı araştırma başlat", "plugin": "research", "action": "start",
         "approval": "Verilen adresler indirilip yerel modelle araştırma yapılsın mı?", "fields": [
            {"name": "question", "label": "Soru", "type": "textarea", "required": True},
            {"name": "urls", "label": "Adresler (satır başına bir)", "type": "lines", "required": True, "maxLines": 10},
            {"name": "model", "label": "Model (boş = otomatik)"}]},
        {"title": "GitHub depolarında araştır", "plugin": "research", "action": "start_github",
         "approval": "GitHub depoları okunup araştırma yapılsın mı?", "fields": [
            {"name": "question", "label": "Soru", "type": "textarea", "required": True},
            {"name": "repositories", "label": "Depolar (owner/name)", "type": "lines", "required": True, "maxLines": 10},
            {"name": "model", "label": "Model (boş = otomatik)"}]},
        {"title": "GitHub deposu kaynak ağacı, AST, bağımlılık ve güvenlik analizi", "plugin": "research", "action": "analyze_github_code",
         "approval": "Seçilen genel GitHub deposunun dosya ağacı ve kaynak kodları statik incelensin mi? (klonlanmaz)", "fields": [
            {"name": "repository", "label": "Depo (owner/repo veya https://github.com/owner/repo)", "required": True, "maxLength": 200},
            {"name": "ref", "label": "Dal / etiket (boş = varsayılan dal)", "maxLength": 120},
            {"name": "max_files", "label": "İncelenecek maksimum dosya", "type": "number", "value": "6", "min": 1, "max": 10},
            {"name": "focus_paths", "label": "Öncelikli dosya yolları (satır başına)", "type": "lines", "maxLines": 10},
            {"name": "summarize_with_model", "label": "Yerel Qwen ile kaynaklı mimari özet de üret", "type": "checkbox"}]},
        {"title": "Araştırmayı hafızaya kaydet", "plugin": "research", "action": "save_to_memory",
         "approval": "Araştırma sonucu hafızaya kaydedilsin mi?", "fields": [
            {"name": "job_id", "label": "İş ID", "required": True}]},
        {"title": "Sayfa incele (tarayıcı)", "plugin": "browser", "action": "inspect", "approval": "Sayfa tarayıcıda açılıp incelensin mi?",
         "fields": [{"name": "url", "label": "Adres", "type": "url", "required": True}]},
        {"title": "İkili dosya incele (PE lab)", "plugin": "binary_analysis", "action": "inspect",
         "approval": "Dosya statik olarak incelensin mi? (çalıştırılmaz)", "fields": [
            {"name": "file", "label": "EXE/DLL/ELF", "type": "file", "required": True, "maxBytes": 10_000_000}]},
    ]},
    {"id": "repo_watch", "label": "Repo izleme", "forms": [
        {"title": "İzlenen depolar", "plugin": "repo_watch", "action": "list", "fields": []},
        {"title": "Depo ekle", "plugin": "repo_watch", "action": "add", "approval": "Depo izlemeye eklensin mi?",
         "fields": [{"name": "repository", "label": "Depo (owner/name)", "required": True}]},
        {"title": "Güncelleme kontrolü", "plugin": "repo_watch", "action": "check", "approval": "GitHub'dan güncelleme kontrol edilsin mi?",
         "fields": [{"name": "repository", "label": "Depo", "required": True}]},
        {"title": "README anlık görüntüsü", "plugin": "repo_watch", "action": "snapshot_readme",
         "approval": "README indirilsin mi?", "fields": [{"name": "repository", "label": "Depo", "required": True}]},
        {"title": "Dosya anlık görüntüsü", "plugin": "repo_watch", "action": "snapshot_files", "approval": "Dosyalar indirilsin mi?",
         "fields": [{"name": "repository", "label": "Depo", "required": True},
                    {"name": "paths", "label": "Yollar", "type": "lines", "required": True, "maxLines": 20}]},
        {"title": "Depoyu kaldır", "plugin": "repo_watch", "action": "remove", "approval": "Depo izlemeden kaldırılsın mı?",
         "fields": [{"name": "repository", "label": "Depo", "required": True}]},
        {"title": "Otomatik kontrol durumu", "plugin": "repo_watch", "action": "polling_status", "fields": []},
        {"title": "Otomatik kontrolü ayarla", "plugin": "repo_watch", "action": "configure_polling",
         "approval": "Otomatik kontrol ayarı değiştirilsin mi?", "fields": [
            {"name": "enabled", "label": "Etkin", "type": "checkbox"},
            {"name": "interval_minutes", "label": "Aralık (dk)", "type": "number", "value": "60", "min": 5, "max": 1440}]},
    ]},
    {"id": "cloud", "label": "Bulut API", "forms": [
        {"title": "Sağlayıcılar", "plugin": "cloud_providers", "action": "catalog", "fields": []},
        {"title": "API anahtarı kaydet", "plugin": "cloud_providers", "action": "save_key", "fields": [
            {"name": "provider", "label": "Sağlayıcı ID (örn: anthropic, openai, gemini)", "required": True},
            {"name": "api_key", "label": "API anahtarı", "type": "password", "required": True},
            {"name": "model", "label": "Varsayılan model ID (opsiyonel)", "maxLength": 200}]},
        {"title": "API anahtarını kaldır", "plugin": "cloud_providers", "action": "remove_key",
         "approval": "Sağlayıcının kayıtlı anahtarı silinsin mi?", "fields": [
            {"name": "provider", "label": "Sağlayıcı ID", "required": True}]},
        {"title": "Modeller", "plugin": "cloud_providers", "action": "models", "fields": [
            {"name": "provider", "label": "Sağlayıcı ID", "required": True}]},
        {"title": "Birden çok modele danış", "plugin": "cloud_providers", "action": "consult",
         "approval": "Soru seçili bulut sağlayıcılarına gönderilsin mi?", "fields": [
            {"name": "providers", "label": "Sağlayıcılar (satır başına)", "type": "lines", "required": True, "maxLines": 6},
            {"name": "task", "label": "Görev türü", "type": "select", "options": ["info", "code", "review", "debug"]},
            {"name": "message", "label": "Soru", "type": "textarea", "required": True}]},
    ]},
    {"id": "skills", "label": "Beceriler & Uzman Ajanlar (replica / agency-agents)", "forms": [
        {"title": "Önerilen beceri ve ajan paketleri", "plugin": "skills", "action": "sources", "fields": []},
        {"title": "Beceri veya uzman ajan paketi kur (GitHub)", "plugin": "skills", "action": "install",
         "approval": "Beceri paketi GitHub'dan indirilip /data/skills altına kurulsun mu?", "fields": [
            {"name": "repo", "label": "Depo", "value": "msitarzewski/agency-agents", "required": True},
            {"name": "ref", "label": "Dal/etiket", "value": "main"}]},
        {"title": "Kurulu uzman departmanlar (Agency-Agents)", "plugin": "skills", "action": "divisions", "fields": []},
        {"title": "Beceri ve uzman ajan ara", "plugin": "skills", "action": "search", "fields": [
            {"name": "query", "label": "Arama (örn: reality, firmware, security)", "maxLength": 200},
            {"name": "division", "label": "Departman filtresi (örn: engineering, security, testing)", "maxLength": 80},
            {"name": "limit", "label": "Sınır", "type": "number", "value": "50", "min": 1, "max": 500}]},
        {"title": "Kurulu beceriler", "plugin": "skills", "action": "list", "fields": []},
        {"title": "Beceri ayrıntısı", "plugin": "skills", "action": "get", "fields": [
            {"name": "skill", "label": "Beceri (paket:ad)", "required": True, "placeholder": "replica-skill:replica-recon"}]},
        {"title": "Beceriyi uygula (Qwen)", "plugin": "skills", "action": "apply", "fields": [
            {"name": "skill", "label": "Beceri (paket:ad)", "required": True, "placeholder": "replica-skill:replica-architect"},
            {"name": "message", "label": "İstek", "type": "textarea", "required": True},
            {"name": "model", "label": "Model (boş = qwen2.5-coder:7b)"}]},
    ]},
    {"id": "byox", "label": "Build Your Own X", "forms": [
        {"title": "Kategoriler", "plugin": "byox", "action": "categories", "fields": []},
        {"title": "Eğitim ara", "plugin": "byox", "action": "search", "fields": [
            {"name": "query", "label": "Arama"}, {"name": "language", "label": "Dil", "placeholder": "Python"},
            {"name": "category", "label": "Kategori", "placeholder": "Database"},
            {"name": "limit", "label": "Sınır", "type": "number", "value": "50", "min": 1, "max": 500}]},
        {"title": "Öğrenme planı çıkar (Qwen)", "plugin": "byox", "action": "plan", "fields": [
            {"name": "url", "label": "Eğitim adresi (aramadan)", "type": "url", "required": True},
            {"name": "goal", "label": "Hedefim", "type": "textarea"},
            {"name": "model", "label": "Model (boş = otomatik)"}]},
        {"title": "Kataloğu yenile", "plugin": "byox", "action": "refresh", "fields": []},
    ]},
    {"id": "graphify", "label": "graphify", "forms": [
        {"title": "Durum", "plugin": "graphify", "action": "status", "fields": []},
        {"title": "Yerel Python AST ağacından graph.json üret / yenile", "plugin": "graphify", "action": "build",
         "approval": "Çalışma alanı Python AST ağacı taranıp graphify-out/graph.json güncellensin mi?", "fields": []},
        {"title": "Grafik özeti", "plugin": "graphify", "action": "summary", "fields": [
            {"name": "top", "label": "En bağlantılı düğüm sayısı", "type": "number", "value": "15", "min": 1, "max": 100}]},
        {"title": "Düğüm ara", "plugin": "graphify", "action": "query", "fields": [
            {"name": "query", "label": "Arama", "required": True},
            {"name": "limit", "label": "Sınır", "type": "number", "value": "20", "min": 1, "max": 100}]},
        {"title": "Komşular", "plugin": "graphify", "action": "neighbors", "fields": [
            {"name": "node", "label": "Düğüm", "required": True},
            {"name": "depth", "label": "Derinlik", "type": "number", "value": "1", "min": 1, "max": 3},
            {"name": "relation", "label": "İlişki (isteğe bağlı)"},
            {"name": "limit", "label": "Sınır", "type": "number", "value": "50", "min": 1, "max": 300}]},
        {"title": "En kısa yol", "plugin": "graphify", "action": "path", "fields": [
            {"name": "source", "label": "Kaynak", "required": True}, {"name": "target", "label": "Hedef", "required": True},
            {"name": "max_hops", "label": "En fazla adım", "type": "number", "value": "8", "min": 1, "max": 20}]},
        {"title": "GRAPH_REPORT.md", "plugin": "graphify", "action": "report", "fields": []},
    ]},
    {"id": "shopier", "label": "Shopier", "forms": [
        {"title": "Kurulum rehberi", "plugin": "shopier", "action": "onboarding", "fields": []},
        {"title": "Bağlantı durumu", "plugin": "shopier", "action": "status", "fields": []},
        {"title": "Bağlantı kur", "plugin": "shopier", "action": "save_connection",
         "approval": "Shopier token bu cihazda kaydedilsin mi?", "fields": [
             {"name": "access_token", "label": "Personal Access Token / OAuth token",
              "type": "password", "required": True, "maxLength": 512},
             {"name": "webhook_token", "label": "Webhook token (opsiyonel)",
              "type": "password", "maxLength": 512}]},
        {"title": "Bakiye", "plugin": "shopier", "action": "balance", "fields": []},
        {"title": "Ürünler", "plugin": "shopier", "action": "products", "fields": [
            {"name": "limit", "label": "Sınır", "type": "number", "value": "25", "min": 1, "max": 100},
            {"name": "page", "label": "Sayfa", "type": "number", "value": "1", "min": 1},
            {"name": "stockStatus", "label": "Stok", "type": "select", "options": ["", "inStock", "outOfStock"]}]},
        {"title": "Siparişler", "plugin": "shopier", "action": "orders", "fields": [
            {"name": "limit", "label": "Sınır", "type": "number", "value": "25", "min": 1, "max": 100},
            {"name": "page", "label": "Sayfa", "type": "number", "value": "1", "min": 1},
            {"name": "fulfillmentStatus", "label": "Durum", "type": "select",
             "options": ["", "unfulfilled", "fulfilled"]}]},
        {"title": "Tek sipariş detayı", "plugin": "shopier", "action": "order", "fields": [
            {"name": "order_id", "label": "Sipariş ID", "required": True, "maxLength": 200}]},
        {"title": "Siparişi tamamla (fulfilled)", "plugin": "shopier", "action": "complete_order",
         "approval": "Seçili Shopier siparişi tamamlandı olarak işaretlensin mi?", "fields": [
            {"name": "order_id", "label": "Sipariş ID", "required": True, "maxLength": 200}]},
        {"title": "Ödemeler / payout", "plugin": "shopier", "action": "payouts", "fields": [
            {"name": "limit", "label": "Sınır", "type": "number", "value": "25", "min": 1, "max": 100},
            {"name": "page", "label": "Sayfa", "type": "number", "value": "1", "min": 1}]},
        {"title": "Webhook olayları", "plugin": "shopier", "action": "events", "fields": [
            {"name": "limit", "label": "Sınır", "type": "number", "value": "50", "min": 1, "max": 250}]},
        {"title": "Sipariş için lisans üret", "plugin": "shopier", "action": "issue_license",
         "approval": "Bu Shopier siparişi için VANA1 lisans anahtarı üretilsin mi?", "fields": [
            {"name": "order_id", "label": "Sipariş ID", "required": True, "maxLength": 200},
            {"name": "installation_id", "label": "Kurulum Kimliği (64 HEX / tireli)", "required": True, "maxLength": 120},
            {"name": "customer", "label": "Müşteri adı / e-posta", "maxLength": 200},
            {"name": "plan", "label": "Plan", "type": "select", "options": ["annual", "lifetime", "quarterly", "monthly"]}]},
        {"title": "Bağlantıyı kaldır", "plugin": "shopier", "action": "remove_connection",
         "approval": "Shopier token bu cihazdan kaldırılacak. Devam edilsin mi?", "fields": []},
    ]},
    {"id": "shopify", "label": "Shopify Dropshipping", "forms": [
        {"title": "Kurulum rehberi ve canlı sayfalar", "plugin": "shopify", "action": "onboarding", "fields": []},
        {"title": "Bağlantı durumu", "plugin": "shopify", "action": "status", "fields": []},
        {"title": "Mağaza bağlantısını kaydet", "plugin": "shopify", "action": "save_connection",
         "approval": "Shopify bağlantı bilgileri bu bilgisayarda 0600 izinli dosyaya kaydedilsin mi?",
         "fields": [
             {"name": "shop_domain", "label": "Mağaza alanı", "required": True,
              "placeholder": "magazaadi.myshopify.com", "maxLength": 253},
             {"name": "access_token", "label": "Admin API access token", "type": "password",
              "required": True, "maxLength": 512},
             {"name": "webhook_secret", "label": "Webhook API secret", "type": "password",
              "maxLength": 512},
             {"name": "api_version", "label": "API sürümü", "value": "2026-10", "maxLength": 16},
             {"name": "webhook_base_url", "label": "Public HTTPS callback ana adresi",
              "placeholder": "https://deep-panda.example.com", "type": "url", "maxLength": 2048}]},
        {"title": "Bağlantıyı sınırla", "plugin": "shopify", "action": "test_connection", "fields": []},
        {"title": "Ürünleri listele", "plugin": "shopify", "action": "list_products", "fields": [
            {"name": "limit", "label": "Sınır", "type": "number", "value": "50", "min": 1, "max": 250},
            {"name": "status", "label": "Durum", "type": "select",
             "options": ["active", "draft", "archived"]}]},
        {"title": "Ürün önizlemesi", "plugin": "shopify", "action": "preview_product", "fields": [
            {"name": "product", "label": "Shopify ürün JSON", "type": "json", "required": True,
             "placeholder": "{\"title\":\"Örnek ürün\",\"status\":\"draft\",\"vendor\":\"Tedarikçi\",\"variants\":[{\"sku\":\"SKU-1\",\"price\":\"249.90\"}]}"}]},
        {"title": "Ürün oluştur", "plugin": "shopify", "action": "create_product",
         "approval": "Önizlenen ürün Shopify mağazasında oluşturulsun mu?", "fields": [
             {"name": "product", "label": "Shopify ürün JSON", "type": "json", "required": True},
             {"name": "idempotency_key", "label": "Tekrarsız işlem anahtarı", "maxLength": 255}]},
        {"title": "Ürün güncelle", "plugin": "shopify", "action": "update_product",
         "approval": "Seçili Shopify ürünü güncellensin mi?", "fields": [
             {"name": "product_id", "label": "Ürün ID", "type": "number", "required": True, "min": 1},
             {"name": "product", "label": "Shopify ürün JSON", "type": "json", "required": True},
             {"name": "idempotency_key", "label": "Tekrarsız işlem anahtarı", "maxLength": 255}]},
        {"title": "Stok senkronizasyonu", "plugin": "shopify", "action": "sync_inventory",
         "approval": "Shopify stok seviyesi bu miktara ayarlansın mı?", "fields": [
             {"name": "inventory_item_id", "label": "Inventory item ID", "type": "number", "required": True, "min": 1},
             {"name": "location_id", "label": "Location ID", "type": "number", "required": True, "min": 1},
             {"name": "available", "label": "Mevcut stok", "type": "number", "required": True, "min": 0, "max": 1_000_000},
             {"name": "idempotency_key", "label": "Tekrarsız işlem anahtarı", "maxLength": 255}]},
        {"title": "Siparişleri izle", "plugin": "shopify", "action": "list_orders", "fields": [
            {"name": "limit", "label": "Sınır", "type": "number", "value": "50", "min": 1, "max": 250},
            {"name": "financial_status", "label": "Ödeme durumu", "type": "select",
             "options": ["paid", "pending", "authorized", "partially_paid", "refunded", "voided"]}]},
        {"title": "Webhook'ları kaydet", "plugin": "shopify", "action": "register_webhooks",
         "approval": "Desteklenen Shopify webhook'ları mağazaya kaydedilsin mi?", "fields": [
             {"name": "topics", "label": "Konu başlıkları (satır başına bir)", "type": "lines", "maxLines": 50}]},
        {"title": "Canlı Shopify olayları", "plugin": "shopify", "action": "events", "fields": [
            {"name": "limit", "label": "Sınır", "type": "number", "value": "50", "min": 1, "max": 250},
            {"name": "topic", "label": "Konu filtresi"}]},
        {"title": "Bağlantıyı kaldır", "plugin": "shopify", "action": "remove_connection",
         "approval": "Bu cihazdaki Shopify bağlantısı ve gizli anahtar kaldırılacak. Devam edilsin mi?", "fields": []},
        {"title": "Tedarikçi bağlantısını kaydet", "plugin": "shopify", "action": "save_supplier",
         "approval": "Tedarikçi webhook ve HMAC sırrı kaydedilsin mi?", "fields": [
             {"name": "name", "label": "Tedarikçi adı", "required": True, "maxLength": 120},
             {"name": "webhook_url", "label": "Sipariş webhook URL", "type": "url", "required": True},
             {"name": "secret", "label": "HMAC secret", "type": "password", "maxLength": 512}]},
        {"title": "Tedarikçi feed önizle", "plugin": "shopify", "action": "preview_supplier_feed", "fields": [
            {"name": "rows", "label": "Ürünler JSON dizisi", "type": "json",
             "placeholder": "[{\"sku\":\"SUP-1\",\"title\":\"Ürün\",\"cost\":\"100\",\"stock\":25,\"image_url\":\"https://...\"}]"},
            {"name": "feed_url", "label": "Public CSV/JSON feed URL", "type": "url"},
            {"name": "margin_percent", "label": "Marj yüzdesi", "type": "number", "value": "40", "min": 0, "max": 1000},
            {"name": "publish", "label": "Senkronizasyon sonrası yayınla", "type": "checkbox"}]},
        {"title": "Feed'i Shopify'a eşle ve senkronla", "plugin": "shopify", "action": "sync_supplier_feed",
         "approval": "Önizlenen tedarikçi ürünleri SKU üzerinden Shopify'da oluşturulacak/güncellenecek. Devam edilsin mi?",
         "fields": [
             {"name": "rows", "label": "Ürünler JSON dizisi", "type": "json"},
             {"name": "feed_url", "label": "Public CSV/JSON feed URL", "type": "url"},
             {"name": "margin_percent", "label": "Marj yüzdesi", "type": "number", "value": "40", "min": 0, "max": 1000},
             {"name": "publish", "label": "Senkronizasyon sonrası yayınla", "type": "checkbox"},
             {"name": "idempotency_prefix", "label": "Tekrarsız batch kimliği", "maxLength": 200}]},
        {"title": "Ödenmiş siparişleri tedarikçiye hazırla", "plugin": "shopify", "action": "supplier_order_preview", "fields": [
            {"name": "limit", "label": "Sipariş sınırı", "type": "number", "value": "20", "min": 1, "max": 100}]},
        {"title": "Siparişleri tedarikçiye gönder", "plugin": "shopify", "action": "dispatch_supplier_orders",
         "approval": "Ödenmiş siparişlerin SKU ve miktarları tedarikçi webhook'una gönderilecek. Müşteri adresi varsayılan olarak gönderilmez. Devam edilsin mi?",
         "fields": [
             {"name": "limit", "label": "Sipariş sınırı", "type": "number", "value": "20", "min": 1, "max": 100}]},
        {"title": "Dropshipping otomasyon raporu", "plugin": "shopify", "action": "automation_report", "fields": []},
    ]},
    {"id": "self_evolution", "label": "Canlı Eklenti Sentezleyici", "forms": [
        {"title": "Yeni eklenti sentezle", "plugin": "self_evolution", "action": "synthesize",
         "approval": "Yeni Python eklentisi çalışma anında sisteme monte edilsin mi?", "fields": [
            {"name": "plugin_id", "label": "Eklenti kimliği (örn: my_tool)", "required": True, "maxLength": 64},
            {"name": "display_name", "label": "Görünen ad", "maxLength": 100},
            {"name": "description", "label": "Açıklama", "maxLength": 200},
            {"name": "code", "label": "Python kodu", "type": "textarea", "required": True, "maxLength": 100_000}]},
        {"title": "Sentezlenmiş eklentileri listele", "plugin": "self_evolution", "action": "list_synthesized", "fields": []},
        {"title": "Sentezlenmiş eklentileri yeniden yükle", "plugin": "self_evolution", "action": "load_all", "fields": []},
        {"title": "Sentezlenmiş eklentiyi kaldır", "plugin": "self_evolution", "action": "remove_synthesized",
         "approval": "Dinamik eklenti sistemden kaldırılsın mı?", "fields": [
            {"name": "plugin_id", "label": "Eklenti kimliği", "required": True, "maxLength": 64}]},
    ]},
    {"id": "venture_factory", "label": "Otonom Yazılım Fabrikası", "forms": [
        {"title": "Yeni mikro-girişim oluştur", "plugin": "venture_factory", "action": "create_venture",
         "approval": "Yeni yazılım girişimi dosyaları oluşturulsun mu?", "fields": [
            {"name": "name", "label": "Girişim kısa adı (örn: pdf_pro)", "required": True, "maxLength": 64},
            {"name": "title", "label": "Ürün başlığı", "maxLength": 100},
            {"name": "description", "label": "Ürün açıklaması", "maxLength": 500},
            {"name": "price_try", "label": "Fiyat (TRY)", "type": "number", "value": "299", "min": 1, "max": 100000},
            {"name": "plan", "label": "Lisans planı", "type": "select", "options": ["annual", "lifetime", "quarterly", "monthly"]},
            {"name": "use_ai", "label": "Ortak Hibrit AI Konseyi ile uygulama kodu üret", "type": "checkbox"},
            {"name": "app_code", "label": "Özel Python kodu (opsiyonel)", "type": "textarea", "maxLength": 100_000}]},
        {"title": "Girişimi paketle (ZIP)", "plugin": "venture_factory", "action": "package_venture", "fields": [
            {"name": "name", "label": "Girişim kısa adı", "required": True, "maxLength": 64}]},
        {"title": "Bağımsız tek dosya EXE derle (PyInstaller)", "plugin": "venture_factory", "action": "build_venture_exe",
         "approval": "Girişim PyInstaller ile bağımsız .exe dosyası olarak derlensin mi?", "fields": [
            {"name": "name", "label": "Girişim kısa adı", "required": True, "maxLength": 64}]},
        {"title": "Gumroad Global USD dijital satış paketi üret", "plugin": "venture_factory", "action": "build_gumroad_bundle",
         "approval": "Gizli dosya filtreli Gumroad USD dijital satış arşivi ve ilan metni üretilsin mi?", "fields": [
            {"name": "name", "label": "Girişim kısa adı", "required": True, "maxLength": 64},
            {"name": "price_usd", "label": "Satış fiyatı (USD)", "type": "number", "value": "29", "min": 1, "max": 10000, "step": "any"},
            {"name": "permalink", "label": "Gumroad kısa bağlantı kodu (opsiyonel)", "maxLength": 80},
            {"name": "tier", "label": "Eşleşen SaaS katmanı", "type": "select", "options": ["pro", "enterprise", "lifetime"]}]},
        {"title": "Girişimi mağazada yayınla", "plugin": "venture_factory", "action": "publish_venture",
         "approval": "Yazılım mağazada satışa çıkarılsın mı?", "fields": [
            {"name": "name", "label": "Girişim kısa adı", "required": True, "maxLength": 64},
            {"name": "platform", "label": "Platform", "type": "select", "options": ["shopier", "shopify", "gumroad"]}]},
        {"title": "Girişimleri listele", "plugin": "venture_factory", "action": "list_ventures", "fields": []},
        {"title": "NEXUS ürün, fiyatlandırma ve lansman hazırlık denetimi", "plugin": "venture_factory",
         "action": "nexus_readiness", "fields": [
            {"name": "name", "label": "Girişim kısa adı", "required": True, "maxLength": 64}]},
    ]},
    {"id": "clean_room_clone", "label": "Tersine Mühendislik, YARA & Klonlama", "forms": [
        {"title": "Yerleşik + özel YARA tehdit kurallarını listele", "plugin": "binary_analysis", "action": "list_yara_rules", "fields": []},
        {"title": "YARA kural motoruyla binary / betik tehdit taraması yap", "plugin": "binary_analysis", "action": "yara_scan",
         "approval": "Seçilen dosya statik YARA tehdit ve kalıcılık kurallarıyla taransın mı? (çalıştırılmaz)", "fields": [
            {"name": "file", "label": "Taranacak binary / betik dosyası", "type": "file", "required": True, "maxBytes": 10_000_000},
            {"name": "inline_yara_rule", "label": "Ek anlık YARA kuralı (opsiyonel)", "type": "textarea", "maxLength": 30_000}]},
        {"title": "Özel YARA tehdit kuralı kaydet", "plugin": "binary_analysis", "action": "save_yara_rule",
         "approval": "Bu özel YARA kural dosyası derlenip kalıcı kurallara eklensin mi?", "fields": [
            {"name": "rule_file", "label": "Kural dosya adı (örn: custom_loader.yar)", "required": True, "maxLength": 80},
            {"name": "rule_text", "label": "YARA kural kaynağı", "type": "textarea", "required": True, "maxLength": 50_000}]},
        {"title": "Benzer uygulamalarla kıyasla & sağlamlaştırma seçenekleri", "plugin": "binary_analysis", "action": "benchmark_similar",
         "approval": "İkili dosya parmak izi referans uygulamalarla kıyaslanıp 3 mimari seçenek çıkarılsın mı?", "fields": [
            {"name": "file", "label": "PE / ELF / Mach-O binary dosyası", "type": "file", "required": True, "maxBytes": 10_000_000}]},
        {"title": "Temiz klonlama spesifikasyonu çıkar", "plugin": "binary_analysis", "action": "reengineer_spec",
         "approval": "Binary analiziyle temiz oda spesifikasyonu çıkarılsın mı?", "fields": [
            {"name": "file", "label": "PE / ELF / Mach-O binary dosyası", "type": "file", "required": True, "maxBytes": 10_000_000}]},
        {"title": "Seçenekli sağlamlaştırılmış Clean-Room klon üret", "plugin": "binary_analysis", "action": "clone_software",
         "approval": "Seçilen mimariyle sağlamlaştırılmış Clean-Room klon projesi oluşturulsun mu?", "fields": [
            {"name": "file", "label": "PE / ELF / Mach-O binary dosyası", "type": "file", "required": True, "maxBytes": 10_000_000},
            {"name": "variant", "label": "Mimari seçeneği", "type": "select", "options": ["auto", "cli_hardened", "desktop_studio", "service_api"]}]},
    ]},
    {"id": "windows_watchdog", "label": "Windows Bağışıklık Sistemi (Watchdog)", "forms": [
        {"title": "Bağışıklık durumu", "plugin": "windows_watchdog", "action": "status", "fields": []},
        {"title": "Süreci izlemeye al", "plugin": "windows_watchdog", "action": "watch_process", "fields": [
            {"name": "name", "label": "Süreç / Servis adı", "required": True, "maxLength": 100},
            {"name": "command", "label": "Yeniden başlatma komutu", "required": True, "maxLength": 500},
            {"name": "source_root", "label": "Kaynak kod dizini", "maxLength": 500}]},
        {"title": "Süreç izlemeyi durdur", "plugin": "windows_watchdog", "action": "unwatch_process", "fields": [
            {"name": "name", "label": "Süreç / Servis adı", "required": True, "maxLength": 100}]},
        {"title": "Çökme olayı kaydet", "plugin": "windows_watchdog", "action": "report_incident", "fields": [
            {"name": "process_name", "label": "Süreç adı", "required": True, "maxLength": 100},
            {"name": "exit_code", "label": "Çıkış kodu", "type": "number", "value": "1", "min": -255, "max": 255},
            {"name": "stderr", "label": "Hata izi (Traceback)", "type": "textarea", "required": True, "maxLength": 3000}]},
        {"title": "Çöken süreci onar ve başlat", "plugin": "windows_watchdog", "action": "heal_incident",
         "approval": "Koddaki hata otomatik yamalanıp süreç yeniden başlatılsın mı?", "fields": [
            {"name": "incident_id", "label": "Olay kimliği (inc-...)", "required": True, "maxLength": 100}]},
        {"title": "Çökme geçmişini listele", "plugin": "windows_watchdog", "action": "incidents", "fields": [
            {"name": "limit", "label": "Sınır", "type": "number", "value": "20", "min": 1, "max": 100}]},
        {"title": "Süreç tablosunu şimdi kontrol et (Poll)", "plugin": "windows_watchdog", "action": "poll_once", "fields": [
            {"name": "auto_restart", "label": "Düşen süreci otomatik yeniden başlat (onay ister)", "type": "checkbox"}]},
        {"title": "Aktif arka plan izleyiciyi (Daemon) yapılandır", "plugin": "windows_watchdog", "action": "configure_daemon",
         "approval": "Arka plan Watchdog süreç izleyicisi ayarı güncellensin mi?", "fields": [
            {"name": "enabled", "label": "Periyodik arka plan izleme etkin", "type": "checkbox"},
            {"name": "interval_seconds", "label": "Tarama aralığı (sn)", "type": "number", "value": "30", "min": 10, "max": 3600},
            {"name": "auto_restart", "label": "Düşen süreci otomatik başlat", "type": "checkbox"}]},
    ]},
    {"id": "scada_studio", "label": "SCADA & Endüstriyel Kart Programlama", "forms": [
        {"title": "Desteklenen endüstriyel SCADA kartları ve hazır şablonlar", "plugin": "scada_studio", "action": "board_profiles", "fields": []},
        {"title": "Pin ataması, 4-20mA ölçeklendirme ve Modbus register doğrulama", "plugin": "scada_studio", "action": "validate_io_map", "fields": [
            {"name": "board_id", "label": "Hedef SCADA kartı", "type": "select", "options": [
                "stm32_rs485_rtu", "esp32_eth_modbus_rtu", "arduino_opta_plc", "rp2040_can_rs485_io", "openplc_iec61131_softplc"]},
            {"name": "preset", "label": "Endüstriyel şablon", "type": "select", "options": [
                "pump_pressure_station", "thermal_oven_zone", "conveyor_reversing_drive"]},
            {"name": "slave_id", "label": "Modbus Slave ID (1..247)", "type": "number", "value": "1", "min": 1, "max": 247},
            {"name": "baudrate", "label": "RS-485 Baudrate", "type": "number", "value": "19200", "min": 4800, "max": 115200}]},
        {"title": "IEC 61131-3 ST + C++ Modbus RTU kart yazılımı üret", "plugin": "scada_studio", "action": "generate_firmware", "fields": [
            {"name": "board_id", "label": "Hedef SCADA kartı", "type": "select", "options": [
                "stm32_rs485_rtu", "esp32_eth_modbus_rtu", "arduino_opta_plc", "rp2040_can_rs485_io", "openplc_iec61131_softplc"]},
            {"name": "preset", "label": "Endüstriyel şablon", "type": "select", "options": [
                "pump_pressure_station", "thermal_oven_zone", "conveyor_reversing_drive"]},
            {"name": "title", "label": "Proje başlığı", "maxLength": 160},
            {"name": "slave_id", "label": "Modbus Slave ID", "type": "number", "value": "1", "min": 1, "max": 247},
            {"name": "baudrate", "label": "RS-485 Baudrate", "type": "number", "value": "19200", "min": 4800, "max": 115200},
            {"name": "scan_ms", "label": "Tarama döngüsü (ms)", "type": "number", "value": "20", "min": 2, "max": 5000},
            {"name": "watchdog_ms", "label": "Donanım Watchdog süresi (ms)", "type": "number", "value": "250", "min": 20, "max": 10000}]},
        {"title": "Dijital İkiz tarama döngüsü, 4-20mA kopma ve E-Stop simülasyonu", "plugin": "scada_studio", "action": "simulate_scan_cycle", "fields": [
            {"name": "board_id", "label": "Hedef SCADA kartı", "type": "select", "options": [
                "stm32_rs485_rtu", "esp32_eth_modbus_rtu", "arduino_opta_plc", "rp2040_can_rs485_io", "openplc_iec61131_softplc"]},
            {"name": "preset", "label": "Endüstriyel şablon", "type": "select", "options": [
                "pump_pressure_station", "thermal_oven_zone", "conveyor_reversing_drive"]},
            {"name": "steps", "label": "Özel senaryo adımları (isteğe bağlı JSON dizisi)", "type": "json"}]},
        {"title": "Modbus RTU CRC-16 ve TCP MBAP çerçeve üret / doğrula", "plugin": "scada_studio", "action": "modbus_frame", "fields": [
            {"name": "mode", "label": "İşlem kipi", "type": "select", "options": ["build_rtu", "verify_rtu"]},
            {"name": "slave_id", "label": "Slave ID", "type": "number", "value": "1", "min": 1, "max": 247},
            {"name": "function_code", "label": "Fonksiyon kodu (1,2,3,4,5,6,16)", "type": "number", "value": "3", "min": 1, "max": 16},
            {"name": "address", "label": "Başlangıç adresi", "type": "number", "value": "0", "min": 0, "max": 65535},
            {"name": "count", "label": "Okunacak register/coil sayısı", "type": "number", "value": "2", "min": 1, "max": 125},
            {"name": "hex_frame", "label": "Doğrulanacak ham hex çerçeve (verify_rtu için)", "placeholder": "01 03 00 00 00 02 C4 0B", "maxLength": 512}]},
        {"title": "Yerel COM / Seri portları ve gömülü derleyicileri algıla", "plugin": "scada_studio", "action": "detect_hardware", "fields": []},
        {"title": "Emniyet sertifikalı SCADA kart projesini diske hazırla", "plugin": "scada_studio", "action": "stage_project",
         "approval": "Dijital İkiz emniyet doğrulaması çalıştırılıp derlenebilir SCADA kart projesi diske yazılsın mı?", "fields": [
            {"name": "board_id", "label": "Hedef SCADA kartı", "type": "select", "options": [
                "stm32_rs485_rtu", "esp32_eth_modbus_rtu", "arduino_opta_plc", "rp2040_can_rs485_io", "openplc_iec61131_softplc"]},
            {"name": "preset", "label": "Endüstriyel şablon", "type": "select", "options": [
                "pump_pressure_station", "thermal_oven_zone", "conveyor_reversing_drive"]},
            {"name": "title", "label": "Proje başlığı", "maxLength": 160}]},
        {"title": "Hazırlanmış SCADA kart projelerini listele", "plugin": "scada_studio", "action": "list_projects", "fields": [
            {"name": "limit", "label": "Sınır", "type": "number", "value": "25", "min": 1, "max": 100}]},
        {"title": "SCADA kartına yazılım yükle (Önizleme / Onaylı Flash)", "plugin": "scada_studio", "action": "flash_card",
         "approval": "Emniyet sertifikası doğrulanmış yazılım seçilen seri porttaki SCADA kartına yüklensin mi?", "fields": [
            {"name": "project_id", "label": "SCADA proje kimliği (scada-...)", "required": True, "maxLength": 80},
            {"name": "port", "label": "Seri Port (örn: COM3 veya /dev/ttyUSB0)", "value": "COM3", "required": True, "maxLength": 40},
            {"name": "dry_run", "label": "Yalnızca komut önizlemesi yap (fiziksel karta yazma)", "type": "checkbox"}]},
        {"title": "Canlı PyModbus TCP Sanal PLC & HMI Telemetri Döngüsü", "plugin": "scada_studio", "action": "live_modbus_roundtrip", "fields": [
            {"name": "board_id", "label": "Hedef SCADA kartı", "type": "select", "options": [
                "stm32_rs485_rtu", "esp32_eth_modbus_rtu", "arduino_opta_plc", "rp2040_can_rs485_io", "openplc_iec61131_softplc"]},
            {"name": "preset", "label": "Endüstriyel şablon", "type": "select", "options": [
                "pump_pressure_station", "thermal_oven_zone", "conveyor_reversing_drive"]},
            {"name": "sensor_ma", "label": "Anlık 4-20mA sensör akımı", "type": "number", "value": "12", "min": 0, "max": 25, "step": "any"},
            {"name": "e_stop_nc", "label": "E-Stop NC kapalı (sağlıklı)", "type": "checkbox"}]},
        {"title": "Antmicro Renode (MIT) donanımsız MCU emülasyon betiği (.resc) üret", "plugin": "scada_studio", "action": "generate_renode_emulation", "fields": [
            {"name": "board_id", "label": "Hedef SCADA kartı", "type": "select", "options": [
                "stm32_rs485_rtu", "esp32_eth_modbus_rtu", "arduino_opta_plc", "rp2040_can_rs485_io"]},
            {"name": "elf_path", "label": "Derlenmiş ELF yolu (opsiyonel)", "maxLength": 200}]},
    ]},
    {"id": "behavioral_steering", "label": "Model Netlik (Anti-Slop) & Yanlış-Red Denetimi", "forms": [
        {"title": "Metin üzerinde dolgu/gevezelik (Anti-Slop) ve netlik puanı ölç", "plugin": "lora_studio", "action": "score_slop", "fields": [
            {"name": "text", "label": "Model yanıtı / metin", "type": "textarea", "required": True, "maxLength": 20_000}]},
        {"title": "Metin veya LoRA JSONL veri setinden gereksiz dolgu cümlelerini temizle", "plugin": "lora_studio", "action": "clean_slop", "fields": [
            {"name": "text", "label": "Tekil metin (veya boş bırakıp veri seti adı girin)", "type": "textarea", "maxLength": 20_000},
            {"name": "dataset_name", "label": "LoRA veri seti adı (opsiyonel)", "maxLength": 64},
            {"name": "save_as", "label": "Kaydedilecek yeni veri seti adı (opsiyonel, onay ister)", "maxLength": 64}]},
        {"title": "Clean-Room DPO karşıt eğitim çiftlerini (Chosen / Rejected) üret", "plugin": "lora_studio", "action": "export_dpo_pairs", "fields": [
            {"name": "dataset_name", "label": "Çıktı veri seti adı", "value": "deeppanda_antislop_dpo", "maxLength": 64},
            {"name": "base_model", "label": "Hedef temel model", "value": "Qwen/Qwen2.5-Coder-7B-Instruct", "maxLength": 160},
            {"name": "dry_run", "label": "Yalnızca önizle (diske yazma)", "type": "checkbox"}]},
        {"title": "Veri setinde Dinamik Şekil (Dynamic Shapes) ve Dolgu (Padding) israfı analizi yap", "plugin": "lora_studio", "action": "analyze_dynamicity", "fields": [
            {"name": "dataset_name", "label": "Veri seti adı", "value": "offline_agent_tasks_500", "maxLength": 64},
            {"name": "batch_size", "label": "Parti boyutu (batch_size)", "type": "number", "value": "4", "min": 1, "max": 64},
            {"name": "num_buckets", "label": "Yüzdelik dilim kova sayısı (num_buckets)", "type": "number", "value": "4", "min": 1, "max": 16}]},
        {"title": "Veri setini uzunluk kovalarına (64-hizalı Percentile Bucketing) ayır", "plugin": "lora_studio", "action": "bucket_dataset",
         "approval": "Veri seti uzunluk kovalarına ayrılıp kaydedilsin mi?", "fields": [
            {"name": "dataset_name", "label": "Kaynak veri seti adı", "value": "offline_agent_tasks_500", "maxLength": 64},
            {"name": "num_buckets", "label": "Kova sayısı", "type": "number", "value": "4", "min": 1, "max": 16},
            {"name": "save_as", "label": "Kaydedilecek yeni veri seti adı (opsiyonel)", "maxLength": 64}]},
        {"title": "PyTorch model kodunda yeniden derleme tetikleyen Dinamik Operatörleri (AST) tara", "plugin": "lora_studio", "action": "scan_dynamic_ops", "fields": [
            {"name": "source_code", "label": "Python / PyTorch model kaynak kodu", "type": "textarea", "required": True, "maxLength": 100_000},
            {"name": "filename", "label": "Dosya adı", "value": "model_forward.py", "maxLength": 160}]},
        {"title": "Meşru mühendislik görevlerinde Yanlış-Red (False-Refusal) & güvenlik tutma testi", "plugin": "redteam_eval", "action": "run_over_refusal_eval",
         "approval": "Seçilen model üzerinde 6 senaryolu Yanlış-Red ve Güvenlik Tutma değerlendirmesi çalıştırılsın mı?", "fields": [
            {"name": "live_ollama", "label": "Canlı yerel Ollama modelinde çalıştır", "type": "checkbox"},
            {"name": "model", "label": "Model adı (boş = otomatik qwen2.5-coder:7b)", "maxLength": 120}]},
    ]},
    {"id": "advanced_engines", "label": "AST-Grep, SQLGlot/DuckDB, Zamansal Hafıza & Hypothesis Fuzz", "forms": [
        {"title": "ast-grep (MIT) ile çok dilli yapısal AST kod arama", "plugin": "codegraph", "action": "ast_search", "fields": [
            {"name": "pattern", "label": "AST kalıbı (örn: conn.execute($SQL) veya eval($X))", "required": True, "maxLength": 1000},
            {"name": "language", "label": "Dil", "type": "select", "options": ["python", "javascript", "typescript", "tsx", "cpp", "html", "css"]},
            {"name": "subpath", "label": "Alt klasör / dosya (opsiyonel)", "maxLength": 240}]},
        {"title": "ast-grep yapısal güvenlik kural taraması (eval/exec/os.system/pickle)", "plugin": "codegraph", "action": "ast_security_scan", "fields": [
            {"name": "subpath", "label": "Alt klasör / dosya (boş = tüm proje)", "maxLength": 240}]},
        {"title": "ast-grep güvenli yapısal kod dönüştürme (Codemod) önizlemesi", "plugin": "codegraph", "action": "ast_rewrite_preview", "fields": [
            {"name": "code", "label": "Kaynak kod", "type": "textarea", "required": True, "maxLength": 100_000},
            {"name": "pattern", "label": "Eşleşecek AST kalıbı", "required": True, "maxLength": 1000},
            {"name": "rewrite", "label": "Yeni AST şablonu", "required": True, "maxLength": 1000},
            {"name": "language", "label": "Dil", "type": "select", "options": ["python", "javascript", "typescript", "tsx", "cpp"]}]},
        {"title": "SQLGlot AST ile bozuk SQL sorgusunu otomatik düzelt ve lehçe çevir", "plugin": "database", "action": "rewrite_sql", "fields": [
            {"name": "sql", "label": "SQL sorgusu", "type": "textarea", "required": True, "maxLength": 20_000},
            {"name": "database", "label": "Şema doğrulaması için veritabanı (opsiyonel, örn: memory.db)", "maxLength": 130},
            {"name": "read_dialect", "label": "Kaynak lehçe", "type": "select", "options": ["sqlite", "postgres", "duckdb", "mysql"]},
            {"name": "write_dialect", "label": "Hedef lehçe", "type": "select", "options": ["sqlite", "postgres", "duckdb", "mysql"]}]},
        {"title": "DuckDB ile tüm SQLite DB'ler üzerinde çapraz analitik sorgu & Parquet ihracı", "plugin": "database", "action": "analytics_query", "fields": [
            {"name": "sql", "label": "DuckDB analitik SQL (örn: SELECT COUNT(*) FROM memory_db.memories)", "type": "textarea", "required": True, "maxLength": 20_000},
            {"name": "export_parquet_name", "label": "Parquet dosya adı (opsiyonel, onay ister)", "maxLength": 64}]},
        {"title": "Microsoft MarkItDown ile tablo koruyucu Markdown dönüşümü", "plugin": "documents", "action": "convert_markdown", "fields": [
            {"name": "document_id", "label": "Kayıtlı belge kimliği (veya aşağıya metin/HTML girin)", "maxLength": 80},
            {"name": "filename", "label": "Dosya adı / uzantı", "value": "tablo.html", "maxLength": 120},
            {"name": "content_text", "label": "Ham HTML / CSV / XML içeriği (opsiyonel)", "type": "textarea", "maxLength": 50_000}]},
        {"title": "Zamansal Hafıza (Graphiti deseni): bilgi ekle / eskiyi tarihçeyle geçersizleştir", "plugin": "memory", "action": "upsert_temporal_fact",
         "approval": "Zamansal bilgi grafiğine yeni gerçek işlensin (varsa eski değer tarihçeyle emekliye ayrılsın) mı?", "fields": [
            {"name": "entity", "label": "Varlık (örn: supplier:cj veya server:api)", "required": True, "maxLength": 160},
            {"name": "relation", "label": "İlişki / özellik (örn: shipping_usd)", "required": True, "maxLength": 120},
            {"name": "value", "label": "Güncel değer", "required": True, "maxLength": 4000},
            {"name": "valid_from", "label": "Geçerlilik başlangıcı ISO-8601 (boş = şimdi)", "maxLength": 64}]},
        {"title": "Zamansal Hafıza: güncel veya geçmiş bir andaki (Time-Travel) gerçekleri sorgula", "plugin": "memory", "action": "query_temporal_facts", "fields": [
            {"name": "entity", "label": "Varlık filtresi (opsiyonel)", "maxLength": 160},
            {"name": "relation", "label": "İlişki filtresi (opsiyonel)", "maxLength": 120},
            {"name": "as_of", "label": "Zaman yolculuğu tarihi ISO-8601 (boş = şu anki aktif gerçekler)", "maxLength": 64}]},
        {"title": "Hypothesis (MPL-2.0) özellik tabanlı otomatik Fuzz kanıtlama", "plugin": "poc_lab", "action": "run_property_fuzz", "fields": [
            {"name": "target", "label": "Fuzz hedefi", "type": "select", "options": [
                "scada_4_20ma_and_crc16", "sql_join_list_guard", "pricing_decimal_margin", "custom"]},
            {"name": "max_examples", "label": "Üretilecek rastgele uç örnek sayısı", "type": "number", "value": "100", "min": 10, "max": 500}]},
    ]},
    {"id": "worker_bridge", "label": "DeepPanda Worker EXE Köprüsü (Okuma/Yazma/Dönüştürme)", "forms": [
        {"title": "DeepPandaWorker.exe durumu ve desteklenen dönüşümler", "plugin": "worker_bridge",
         "action": "status", "fields": []},
        {"title": "DeepPandaWorker.exe ile dosya oku / yaz / dönüştür / incele", "plugin": "worker_bridge",
         "action": "execute",
         "approval": "DeepPandaWorker.exe belirtilen dosya okuma/yazma/dönüştürme görevini çalıştırsın mı?",
         "fields": [
             {"name": "action", "label": "İşlem (read, write, convert, inspect, status)", "type": "select",
              "required": True, "options": ["convert", "read", "write", "inspect", "status"]},
             {"name": "input_path", "label": "Kaynak dosya yolu (read / convert için)", "maxLength": 500},
             {"name": "output_path", "label": "Hedef dosya yolu (write / convert için)", "maxLength": 500},
             {"name": "path", "label": "Hedef yol (inspect veya tek yol)", "maxLength": 500},
             {"name": "source_format", "label": "Kaynak biçim (json, csv, tsv, md, txt, base64)", "maxLength": 24},
             {"name": "target_format", "label": "Hedef biçim (csv, tsv, md, html, json, txt, base64, zip)", "maxLength": 24},
             {"name": "content", "label": "Doğrudan yazılacak/dönüştürülecek metin içeriği", "type": "textarea",
              "preserveWhitespace": True, "maxLength": 100000},
             {"name": "title", "label": "HTML/Markdown başlığı (opsiyonel)", "maxLength": 200}]},
        {"title": "DeepPandaWorker.exe son geri bildirim fişlerini listele", "plugin": "worker_bridge",
         "action": "receipts", "fields": [
             {"name": "limit", "label": "En fazla kayıt", "type": "number", "value": "10", "min": 1, "max": 50}]},
    ]},
]


PAGE_TOOL_SPECS: list[dict[str, Any]] = [
    {"plugin": "system", "action": "hardware",
     "title": "API çalışma ortamının CPU/RAM/GPU donanımı (Docker ise Linux konteyneri)", "fields": []},
    {"plugin": "system", "action": "model_assets", "title": "API ortamındaki yerel model dosyaları", "fields": []},
    {"plugin": "system", "action": "readiness", "title": "API çalışma ortamı ve model hazırlığı", "fields": []},
    {"plugin": "ollama", "action": "models", "title": "Kurulu yerel modeller", "fields": []},
    {"plugin": "ollama", "action": "pull", "title": "Yerel Ollama modeli indir (indirme için onay gerekir)", "fields": [
        {"name": "model", "label": "Yerel model adı", "required": True, "maxLength": 232,
         "pattern": "[A-Za-z0-9][A-Za-z0-9._/-]{0,150}(?::[A-Za-z0-9._-]{1,80})?"}]},
    {"plugin": "workflows", "action": "catalog", "title": "Çalışma modları", "fields": []},
    {"plugin": "workflows", "action": "get", "title": "Çalışma modu ayrıntısı", "fields": [
        {"name": "mode", "label": "Mod", "type": "select",
         "options": ["standard", "plan", "debug", "review", "audit", "minimal"]}]},
    {"plugin": "database", "action": "overview", "title": "Veritabanlarını listele", "fields": []},
    {"plugin": "database", "action": "tables", "title": "Veritabanı tabloları ve sütunları", "fields": [
        {"name": "database", "label": "Veritabanı dosya adı", "required": True, "maxLength": 130}]},
    {"plugin": "database", "action": "query", "title": "Veritabanında salt okunur SQL sorgusu", "fields": [
        {"name": "database", "label": "Veritabanı dosya adı", "required": True, "maxLength": 130},
        {"name": "sql", "label": "SELECT, WITH, EXPLAIN veya VALUES sorgusu", "type": "textarea",
         "required": True, "maxLength": 20_000},
        {"name": "limit", "label": "Satır sınırı", "type": "number", "min": 1, "max": 500}]},
    *[
        {"plugin": "database", "action": action, "title": title, "fields": [
            {"name": "database", "label": "Veritabanı dosya adı", "required": True, "maxLength": 130}]}
        for action, title in (("check", "Veritabanı bütünlüğü"), ("backup", "Veritabanını yedekle"))
    ],
    {"plugin": "database", "action": "harden_all",
     "title": "Tüm SQLite veritabanlarını WAL kipinde sağlamlaştır ve denetle (onay gerekir)", "fields": []},
    {"plugin": "database", "action": "maintenance",
     "title": "Seçili veritabanında WAL checkpoint, ANALYZE ve isteğe bağlı VACUUM çalıştır", "fields": [
         {"name": "database", "label": "Veritabanı dosya adı", "required": True, "maxLength": 130},
         {"name": "vacuum", "label": "Boş sayfaları diske iade et (VACUUM)", "type": "checkbox"}]},
    {"plugin": "database", "action": "backup_all",
     "title": "Tüm veritabanlarının SHA-256 manifestli tam yedeğini al (onay gerekir)", "fields": [
         {"name": "label", "label": "Yedek etiketi", "value": "manual", "maxLength": 80},
         {"name": "keep_snapshots", "label": "Saklanacak son yedek sayısı", "type": "number", "value": "10", "min": 1, "max": 100}]},
    {"plugin": "database", "action": "list_backups", "title": "Alınmış tam veritabanı yedeklerini listele", "fields": []},
    {"plugin": "database", "action": "verify_backup",
     "title": "Tam veritabanı yedeğinin SHA-256 ve bütünlük kontrolünü yap", "fields": [
         {"name": "snapshot_id", "label": "Yedek kimliği (snapshot-...)", "required": True, "maxLength": 80}]},
    {"plugin": "database", "action": "restore_backup",
     "title": "Doğrulanmış tam yedeği güvenli geri yükle (otomatik ön-yedek alır)", "fields": [
         {"name": "snapshot_id", "label": "Yedek kimliği (snapshot-...)", "required": True, "maxLength": 80}]},
    {"plugin": "cleanup", "action": "scan",
     "title": "Uzun kullanım geçici hafıza ve önbellek boyutlarını kategori bazlı tara (salt okunur)", "fields": [
         {"name": "keep_latest", "label": "Korunacak son kayıt sayısı", "type": "number", "value": "2", "min": 0, "max": 100},
         {"name": "older_than_days", "label": "En az yaş (gün; 0 = tümü)", "type": "number", "value": "0", "min": 0, "max": 3650}]},
    {"plugin": "cleanup", "action": "run",
     "title": "Seçilen geçici önbellek ve kayıt kategorilerini temizle (onay gerekir)",
     "approval": "Seçilen geçici önbellek kategorileri temizlensin mi? Kalıcı hafızalar ve aktif belgeler korunur.",
     "fields": [
         {"name": "categories", "label": "Kategori numaraları veya kodları (örn: 1,2,4 veya program_venvs,pkg_caches)",
          "required": True, "maxLength": 300},
         {"name": "keep_latest", "label": "Korunacak son kayıt sayısı", "type": "number", "value": "2", "min": 0, "max": 100},
         {"name": "older_than_days", "label": "En az yaş (gün; 0 = tümü)", "type": "number", "value": "0", "min": 0, "max": 3650}]},
    {"plugin": "jobs", "action": "list", "title": "Arka plan işlerini listele", "fields": [
        {"name": "status", "label": "Durum", "type": "select",
         "options": ["queued", "running", "cancel_requested", "completed", "failed", "cancelled"]},
        {"name": "limit", "label": "Sınır", "type": "number", "min": 1, "max": 100}]},
    *[
        {"plugin": "jobs", "action": action, "title": title, "fields": [
            {"name": "job_id", "label": "İş kimliği", "required": True, "maxLength": 32}]}
        for action, title in (("get", "İş ayrıntısı"), ("cancel", "İşi iptal et"), ("retry", "İşi yeniden dene"))
    ],
    {"plugin": "jobs", "action": "recover_stale", "title": "Takılı işleri kurtar", "fields": [
        {"name": "stale_after_seconds", "label": "En az hareketsiz süre (saniye)", "type": "number",
         "min": 60, "max": 604_800},
        {"name": "limit", "label": "İş sınırı", "type": "number", "min": 1, "max": 100}]},
    {"plugin": "jobs", "action": "recovery_candidates", "title": "Takılı iş kurtarma önizlemesi", "fields": [
        {"name": "stale_after_seconds", "label": "En az hareketsiz süre (saniye)", "type": "number",
         "min": 60, "max": 604_800},
        {"name": "limit", "label": "İş sınırı", "type": "number", "min": 1, "max": 100}]},
    {"plugin": "memory", "action": "import", "title": "Seçilen hafıza JSON yedeğini onayla ve içe aktar", "fields": [
        {"name": "file", "label": "Seçili hafıza yedeği", "type": "file", "required": True}]},
    {"plugin": "reports", "action": "status", "title": "Rapor araçlarının durumu", "fields": []},
    {"plugin": "evaluation", "action": "suites", "title": "Ölçüm ve test paketleri", "fields": []},
    {"plugin": "multi_agent", "action": "roles", "title": "Çoklu ajan rolleri", "fields": []},
    {"plugin": "sessions", "action": "list", "title": "Sohbet oturumlarını listele", "fields": [
        {"name": "limit", "label": "Sınır", "type": "number", "min": 1, "max": 100}]},
    {"plugin": "sessions", "action": "messages", "title": "Sohbet oturumunun mesajları", "fields": [
        {"name": "session_id", "label": "Oturum kimliği", "required": True, "maxLength": 80},
        {"name": "limit", "label": "Sınır", "type": "number", "min": 1, "max": 200}]},
    {"plugin": "sessions", "action": "context", "title": "Sohbet oturumunun son bağlamı", "fields": [
        {"name": "session_id", "label": "Oturum kimliği", "required": True, "maxLength": 80},
        {"name": "limit", "label": "Sınır", "type": "number", "min": 1, "max": 40}]},
    {"plugin": "sessions", "action": "create", "title": "Yeni sohbet oturumu oluştur", "fields": [
        {"name": "title", "label": "Başlık", "maxLength": 200}]},
    {"plugin": "memory", "action": "propose", "title": "Hafıza önerisi oluştur (onay gerekir)", "fields": [
        {"name": "content", "label": "Hafıza içeriği", "type": "textarea", "required": True, "maxLength": 10_000},
        {"name": "title", "label": "Başlık", "maxLength": 200},
        {"name": "project", "label": "Proje", "maxLength": 200},
        {"name": "category", "label": "Kategori", "maxLength": 80},
        {"name": "source", "label": "Kaynak", "maxLength": 200},
        {"name": "reason", "label": "Gerekçe", "maxLength": 500}]},
    {"plugin": "memory", "action": "legacy_list", "title": "Eski hafıza kayıtlarında ara ve listele", "fields": [
        {"name": "query", "label": "Arama metni", "maxLength": 200},
        {"name": "offset", "label": "Başlangıç", "type": "number", "min": 0}]},
    {"plugin": "memory", "action": "legacy_get", "title": "Eski hafıza kaydının ayrıntısı", "fields": [
        {"name": "source_digest", "label": "Kaynak özeti", "required": True, "pattern": "[a-f0-9]{64}"},
        {"name": "legacy_id", "label": "Kayıt numarası", "type": "number", "required": True}]},
    *[
        {"plugin": plugin, "action": "resume_job", "title": title, "fields": [
            {"name": "job_id", "label": "İş kimliği", "required": True, "maxLength": 32}]}
        for plugin, title in (
            ("research", "Yarım kalan araştırma işini sürdür (onay gerekir)"),
            ("media", "Yarım kalan medya işini sürdür (onay gerekir)"),
            ("evaluation", "Yarım kalan değerlendirme işini sürdür (onay gerekir)"),
        )
    ],
]


def load_groups() -> list[dict[str, Any]]:
    """Merge desktop-only EXTRA_GROUPS with the synced web forms by `(plugin, action)`.

    Groups sharing an id are merged instead of shadowed, so web-only forms in a desktop
    group (e.g. `deeppanda_native_brain`, `scada_studio`) remain reachable in Qt Tools and ChatAgent.
    """
    try:
        web_groups = json.loads(WEB_FORMS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        web_groups = []
    merged: list[dict[str, Any]] = [
        {**group, "forms": list(group["forms"])} for group in EXTRA_GROUPS
    ]
    merged.append({"id": "windows_host", "label": "Windows host / USB / COM / Kayıt", "forms": list(HOST_FORMS)})
    by_id = {group["id"]: group for group in merged}
    seen = {(form.get("plugin"), form.get("action")) for group in merged for form in group["forms"]}
    for group in web_groups:
        if not isinstance(group, dict) or not isinstance(group.get("forms"), list):
            continue
        fresh = [
            form for form in group["forms"]
            if isinstance(form, dict) and (form.get("plugin"), form.get("action")) not in seen
        ]
        seen.update((form.get("plugin"), form.get("action")) for form in fresh)
        target = by_id.get(group.get("id"))
        if target is not None:
            target["forms"].extend(fresh)
        elif fresh:
            new_group = {**group, "forms": fresh}
            merged.append(new_group)
            by_id[group.get("id")] = new_group
    return merged


def _number(raw: Any, default: float) -> float:
    try:
        return float(raw)
    except (TypeError, ValueError):
        return default


class FormWidget(QWidget):
    """Builds one tool form from a TOOLS-style spec and runs it through the shared approval flow."""

    result_ready = Signal(str, str, object)

    def __init__(self, ctx: AppContext, spec: dict[str, Any]) -> None:
        super().__init__()
        self.ctx = ctx
        self.spec = spec
        self.inputs: dict[str, Any] = {}
        self.file_paths: dict[str, Path | None] = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(10)
        title = QLabel(spec["title"])
        title.setObjectName("formTitle")
        title.setWordWrap(True)
        layout.addWidget(title)
        hint = QLabel(f"{spec['plugin']} › {spec['action']}" if spec["plugin"] != DRAFT else "/api/tasks/draft")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        form = QFormLayout()
        form.setVerticalSpacing(9)
        form.setHorizontalSpacing(14)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        for field in spec.get("fields", []):
            cap_label = QLabel(self._caption(field))
            cap_label.setWordWrap(True)
            cap_label.setMaximumWidth(280)
            form.addRow(cap_label, self._build_field(field))
        layout.addLayout(form)
        buttons = QHBoxLayout()
        self.run_button = QPushButton("Onayla ve çalıştır" if spec.get("approval") else "Çalıştır")
        self.run_button.setObjectName("primary")
        self.run_button.clicked.connect(self.submit)
        buttons.addWidget(self.run_button)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self.status = StatusLabel()
        layout.addWidget(self.status)
        self.result = ResultView(ctx)
        self.result.setMinimumHeight(200)
        layout.addWidget(self.result, 1)
        self.runner_monitor: AutonomousRunnerWidget | None = None

    @staticmethod
    def _caption(field: dict[str, Any]) -> str:
        label = field.get("label", field["name"])
        if field.get("maxBytes"):
            label += f" (en fazla {field['maxBytes'] // 1_000_000} MB)"
        return label + (" *" if field.get("required") else "")

    def _build_field(self, field: dict[str, Any]) -> QWidget:
        kind = field.get("type", "text")
        value = field.get("value", field.get("checked"))
        if kind in {"textarea", "lines", "json"}:
            widget: Any = QPlainTextEdit()
            widget.setFixedHeight(110 if kind != "json" else 140)
            if value is not None:
                widget.setPlainText(str(value))
            if field.get("placeholder"):
                widget.setPlaceholderText(field["placeholder"])
        elif kind == "select":
            widget = QComboBox()
            for option in field.get("options", []):
                widget.addItem(option or "Tümü", option)
            if value is not None:
                index = widget.findData(value)
                if index >= 0:
                    widget.setCurrentIndex(index)
        elif kind == "number":
            widget = QDoubleSpinBox()
            raw_step = field.get("step", 1)
            step = 0.01 if raw_step == "any" else _number(raw_step, 1.0) or 1.0
            widget.setDecimals(0 if step >= 1 else 2)
            widget.setSingleStep(step)
            low = _number(field.get("min"), -1_000_000.0)
            default_max = 9_007_199_254_740_991.0 if str(field.get("name", "")).endswith("_id") else 1_000_000_000.0
            widget.setRange(low, _number(field.get("max"), default_max))
            widget.setSpecialValueText("")
            widget.setValue(_number(value, low if field.get("min") is not None else 0.0))
        elif kind == "checkbox":
            widget = QCheckBox()
            widget.setChecked(bool(value))
        elif kind == "file":
            container = QWidget()
            row = QHBoxLayout(container)
            row.setContentsMargins(0, 0, 0, 0)
            label = QLabel("Dosya seçilmedi")
            button = QPushButton("Seç…")
            self.file_paths[field["name"]] = None

            def choose(_checked: bool = False, name: str = field["name"], target: QLabel = label) -> None:
                path, _filter = QFileDialog.getOpenFileName(self, field.get("label", "Dosya"), "", field.get("filter", ""))
                if path:
                    self.file_paths[name] = Path(path)
                    target.setText(Path(path).name)

            button.clicked.connect(choose)
            row.addWidget(button)
            row.addWidget(label, 1)
            self.inputs[field["name"]] = container
            return container
        else:
            widget = QLineEdit()
            if kind == "password":
                widget.setEchoMode(QLineEdit.EchoMode.Password)
            if value is not None:
                widget.setText(str(value))
            if field.get("placeholder"):
                widget.setPlaceholderText(field["placeholder"])
            if field.get("maxLength"):
                widget.setMaxLength(int(field["maxLength"]))
        self.inputs[field["name"]] = widget
        return widget

    def build_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        for field in self.spec.get("fields", []):
            name, kind, label = field["name"], field.get("type", "text"), field.get("label", field["name"])
            widget = self.inputs[name]
            if kind == "file":
                path = self.file_paths.get(name)
                if path is None:
                    if field.get("required"):
                        raise ValueError(f"{label} seçilmedi.")
                    continue
                max_allowed = int(field.get("maxBytes") or 50_000_000)
                try:
                    file_size = path.stat().st_size
                except OSError as exc:
                    raise ValueError(f"{label} okunamadı: {exc}") from exc
                if file_size > max_allowed:
                    raise ValueError(f"{label} en fazla {max_allowed // 1_000_000} MB olabilir.")
                data = path.read_bytes()
                if field.get("maxBytes") and len(data) > field["maxBytes"]:
                    raise ValueError(f"{label} en fazla {field['maxBytes'] // 1_000_000} MB olabilir.")
                payload["filename"] = path.name
                payload["content_base64"] = base64.b64encode(data).decode("ascii")
            elif kind == "checkbox":
                payload[name] = widget.isChecked()
            elif kind == "number":
                if widget.text().strip() != "":
                    number = widget.value()
                    payload[name] = int(number) if float(number).is_integer() else number
            elif kind == "select":
                payload[name] = widget.currentData()
            elif kind in {"textarea", "json", "lines"}:
                text = widget.toPlainText()
                if kind == "json":
                    if text.strip():
                        try:
                            payload[name] = json.loads(text)
                        except ValueError as exc:
                            raise ValueError(f"{label} geçerli JSON olmalı.") from exc
                elif kind == "lines":
                    lines = [line.strip() for line in text.splitlines() if line.strip()]
                    if field.get("maxLines") and len(lines) > field["maxLines"]:
                        raise ValueError(f"{label} en fazla {field['maxLines']} satır olabilir.")
                    if field.get("maxLineLength") and any(len(line) > field["maxLineLength"] for line in lines):
                        raise ValueError(f"{label} satırları en fazla {field['maxLineLength']} karakter olabilir.")
                    if lines:
                        payload[name] = lines
                elif field.get("preserveWhitespace"):
                    payload[name] = text
                elif text.strip():
                    payload[name] = text.strip()
            else:
                text = widget.text().strip()
                if text:
                    if field.get("pattern") and not re.fullmatch(field["pattern"], text):
                        raise ValueError(f"{label} biçimi geçersiz.")
                    payload[name] = text
            if field.get("required") and kind not in {"file", "checkbox", "number", "select"} and name not in payload:
                raise ValueError(f"{label} zorunlu.")
        if (
            self.spec["plugin"] == "reports"
            and self.spec["action"] == "export"
            and not payload.get("content")
            and payload.get("report") is None
        ):
            raise ValueError("İçerik veya rapor verisi girilmeli.")
        return payload

    def submit(self) -> None:
        try:
            payload = self.build_payload()
        except (ValueError, OSError) as exc:
            self.status.set(str(exc), "error")
            return
        self.run_button.setEnabled(False)
        self.status.set("Çalışıyor…", "busy")
        if self.spec["plugin"] == DRAFT:
            run_background(
                lambda: self.ctx.api.draft_task(payload["request"], payload.get("model")),
                self._done,
                self._failed,
            )
            return
        approval = self.spec.get("approval")
        if approval and self.spec["plugin"] == "prompt_library" and self.spec["action"] in {"online_search", "online_get"}:
            approval = f"{approval}\n{payload.get('query') or payload.get('id') or ''}"
        started = self.ctx.call_action(
            self, self.spec["plugin"], self.spec["action"], payload,
            approval=approval, on_done=self._done, on_error=self._failed,
        )
        if not started:
            self.run_button.setEnabled(True)
            self.status.set("Onay verilmedi; işlem yapılmadı.", "warn")

    def _done(self, result: Any) -> None:
        self.run_button.setEnabled(True)
        if self.spec["plugin"] == "autonomous_runner" and self.spec["action"] == "run" and isinstance(result, dict) and result.get("runner_id"):
            self._mount_runner_monitor(str(result["runner_id"]))
        message = "Tamamlandı."
        kind = "ok"
        if isinstance(result, dict):
            if self.spec["plugin"] == "windows_host" and result.get("status") == "failed":
                message = "İşlem başarısız; gerçek çıktı ve işlem kaydını inceleyin."
                kind = "error"
            elif self.spec["action"] == "local_search" and result.get("installed") is False:
                message = "Yerel katalog henüz indirilmedi; önce 'Yerel katalog indir / yenile'."
            elif isinstance(result.get("skipped_reports"), list) and result["skipped_reports"]:
                message = f"Tamamlandı; okunamayan raporlar: {', '.join(map(str, result['skipped_reports']))}"
        self.status.set(message, kind)
        self.result.show_result(result)
        self.result_ready.emit(self.spec["plugin"], self.spec["action"], result)

    def _mount_runner_monitor(self, runner_id: str) -> None:
        if self.runner_monitor is not None:
            self.runner_monitor.stop_polling()
        self.runner_monitor = AutonomousRunnerWidget(self.ctx.api, runner_id)
        layout = self.layout()
        layout.insertWidget(layout.indexOf(self.status), self.runner_monitor)

    def _failed(self, error: Exception) -> None:
        self.run_button.setEnabled(True)
        self.status.set(error_text(error), "error")
