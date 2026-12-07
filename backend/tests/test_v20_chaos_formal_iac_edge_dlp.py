"""Gerçekçi İnsan & Çapraz İş Akışı Testleri (v2.0 Yığınları + 2-Deneme Rüya Modeli Evrimi).

İnsanların gerçek hayatta yazdığı parantezli telefon numaraları `0 (532) 123 45 67`, tireli küçük harf IBAN'lar,
gündelik samimi Türkçe mesajlar ve uçtan uca DevSecOps + KVKK + Biçimsel Doğrulama zinciri.
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.dream_subcortex import DreamSubcortexManager
from app.main import create_app
from app.plugins.chaos_resilience import ChaosResiliencePlugin
from app.plugins.edge_export import EdgeExportPlugin
from app.plugins.formal_verifier import FormalVerifierPlugin
from app.plugins.iac_shield import IacShieldPlugin
from app.plugins.privacy_dlp import PrivacyDlpPlugin
from app.sovereign_cortex import (
    build_sovereign_offline_chat_fallback,
    detect_sovereign_readonly_tool,
    verify_native_chat_relevance,
)


def test_human_messy_turkish_pii_formats_before_cloud_escalation(tmp_path: Path) -> None:
    """Müşteri destek biletinden kopyalanmış gerçekçi, parantezli telefon, küçük harfli/tireli IBAN
    ve gerçek TCKN içeren metnin buluta gitmeden önce sıfır sızıntıyla maskelenmesi.
    """
    app = create_app()
    app.state.plugin_gateway._plugins["privacy_dlp"] = PrivacyDlpPlugin(data_dir=tmp_path)

    real_world_ticket = (
        "Merhaba destek ekibi, müşterimiz Mehmet Yılmaz (TC: 10000000146) ödemesini "
        "tr33-0006-1005-1978-6457-8413-26 hesabından yaptı ama fatura no 10000000149 sistemde görünmüyor. "
        "Kendisine +90 (532) 444 55 66 veya 0(505) 777-88-99 numarasından ve mehmet.yilmaz@ornek.com.tr adresinden ulaşabilirsiniz."
    )

    with TestClient(app) as client:
        red = client.post(
            "/api/plugins/privacy_dlp/actions/redact_for_cloud_prompt",
            json={"payload": {"text": real_world_ticket, "mode": "placeholder_tags"}},
        )
        assert red.status_code == 200
        clean = red.json()["redacted_text"]
        assert "10000000146" not in clean
        assert "8413-26" not in clean
        assert "444 55 66" not in clean
        assert "777-88-99" not in clean
        assert "mehmet.yilmaz@ornek.com.tr" not in clean
        # Sağlama toplamı tutmayan 11 haneli fatura numarası korunmalı!
        assert "10000000149" in clean


def test_human_end_to_end_plc_rollout_formal_chaos_iac_and_edge_pipeline(tmp_path: Path) -> None:
    """Bir sistem mimarının yeni bir saha servisini canlıya almadan önce sırasıyla:
    1) Durum makinesinde beklenmeyen Deadlock var mı kontrol etmesi,
    2) Devre kesici ve SLO bütçesini doğrulaması,
    3) K8s Deployment manifestindeki güvenlik açığını yakalaması,
    4) Jetson Orin Nano 8GB saha cihazına hangi GGUF modelin sığacağını hesaplaması.
    """
    app = create_app()
    app.state.plugin_gateway._plugins["formal_verifier"] = FormalVerifierPlugin(data_dir=tmp_path)
    app.state.plugin_gateway._plugins["chaos_resilience"] = ChaosResiliencePlugin(data_dir=tmp_path)
    app.state.plugin_gateway._plugins["iac_shield"] = IacShieldPlugin(data_dir=tmp_path)
    app.state.plugin_gateway._plugins["edge_export"] = EdgeExportPlugin(data_dir=tmp_path)

    with TestClient(app) as client:
        # 1) Mimar yanlışlıkla `EMERGENCY_HALT` durumundan çıkış koymayı ve terminal listesine eklemeyi unutmuş!
        dl = client.post(
            "/api/plugins/formal_verifier/actions/detect_deadlocks_and_livelocks",
            json={
                "payload": {
                    "initial_state": "BOOT",
                    "terminal_states": ["CLEAN_EXIT"],
                    "transitions": [
                        {"from": "BOOT", "event": "start", "to": "ACTIVE"},
                        {"from": "ACTIVE", "event": "stop", "to": "CLEAN_EXIT"},
                        {"from": "ACTIVE", "event": "sensor_fault", "to": "STUCK_HALT"},
                    ],
                }
            },
        )
        assert dl.status_code == 200
        assert "STUCK_HALT" in dl.json()["unexpected_deadlocks"]

        # 2) Kubernetes Deployment'ta `runAsNonRoot` unutulmuş
        k8s_yaml = (
            "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: edge-plc-gateway\n"
            "spec:\n  template:\n    spec:\n      containers:\n        - name: api\n          image: edge-api:1.2.0\n"
        )
        k8s_audit = client.post(
            "/api/plugins/iac_shield/actions/audit_compose_or_k8s",
            json={"payload": {"manifest_yaml": k8s_yaml}},
        )
        assert k8s_audit.status_code == 200
        assert k8s_audit.json()["passed"] is False

        # 3) Jetson Orin Nano (6.4 GB kullanılabilir bellek) üzerinde 7B model BF16 sığmaz ama IQ3_XS / Q4_K_M kontrol edilir
        jetson = client.post(
            "/api/plugins/edge_export/actions/plan_quantization_vram",
            json={"payload": {"param_billions": 3.0, "context_length": 4096, "hardware_target": "jetson_orin_nano_8gb"}},
        )
        assert jetson.status_code == 200
        assert jetson.json()["recommended_quantization"] in {"BF16", "Q8_0", "Q6_K", "Q5_K_M", "Q4_K_M"}

        # 4) Bozuk sayısal parametre girildiğinde 500 yerine 422 dönmeli
        bad_slo = client.post(
            "/api/plugins/chaos_resilience/actions/calculate_slo_burn_rate",
            json={"payload": {"slo_target_percent": "doksandokuz"}},
        )
        assert bad_slo.status_code == 422


def test_human_natural_tone_anti_gibberish_and_2strike_dream_gap_escalation(tmp_path: Path) -> None:
    """1) Yapay/bozuk cümlelerin ('Sokak kedisi köpek tarafından...', kod sızıntısı) sohbet filtresinde yakalanması,
    2) Samimi insan Türkçesine doğal yanıt ve araç yönlendirmesi,
    3) 2 deneme başarısız olduğunda DreamSubcortex'in eksik müfredatını otomatik çıkarıp eğitime hazırlaması.
    """
    # Görev sızıntısı ve anlamsız gürültü cümleleri kesinlikle reddedilmeli!
    assert verify_native_chat_relevance("kvkk kapsamında iban maskeleme nasıl çalışır", "Sokak kedisi köpek tarafından havlandı.") is False
    assert verify_native_chat_relevance("ya usta selam nasılsın", "1.74auth 2)clean,([ Document\n2. Mounter ve 0 koduyla cik") is False
    assert verify_native_chat_relevance("sbom nasıl üretilir", "import subprocess\nraise ValueError('Target snapshot exceeded')") is False

    # Doğal, samimi insan yanıtı ve yeni eklenti yönlendirmeleri çalışmalı
    human_reply = build_sovereign_offline_chat_fallback("ya usta selam nasılsın keyifler nasıl")
    assert len(human_reply) > 30
    assert "yapay zeka dil modeli olarak" not in human_reply.lower()

    assert detect_sovereign_readonly_tool("abi şu projenin sbom envanterini bi çıkarıver")[0] == "sbom_compliance"
    assert detect_sovereign_readonly_tool("usta servis çökerse devre kesici ne yapar simüle et")[0] == "chaos_resilience"
    assert detect_sovereign_readonly_tool("plc valfinde kilitlenme deadlock var mı kontrol et")[0] == "formal_verifier"

    # 2-Deneme Başarısızlık -> Rüya Modeli (DreamSubcortex) Eksik Müfredatı Eskalasyon Motoru testi
    mgr = DreamSubcortexManager(master_base_dir=tmp_path / "brain_2strike")
    attempts_called = 0

    def _failing_twice_runner(_attempt: int, _task: str, _inp: str) -> str:
        nonlocal attempts_called
        attempts_called += 1
        return "Sokak kedisi anlamsız bozuk çıktı"

    escalation = mgr.execute_with_two_strike_dream_escalation(
        task="CHAT",
        raw_question="elimde tedarik zinciri paketleri var sbom ve cra uyumlulugunu nasil kontrol ederiz",
        gold_fallback=(
            "Tedarik zinciri için sbom_compliance eklentisiyle doğrudan CycloneDX 1.5 SBOM üretebilir, "
            "typosquatting ve Copyleft lisans taraması yapıp AB CRA uyumluluk sertifikası alabiliriz."
        ),
        attempt_runner=_failing_twice_runner,
        auto_train_gpu=False,
    )
    assert attempts_called == 2
    assert escalation["attempts_tried"] == 2
    assert escalation["escalated_to_dream_subcortex"] is True
    assert escalation["gap_lessons_queued"] >= 4
    assert (mgr.sub_dir / "live_telemetry.jsonl").is_file()
