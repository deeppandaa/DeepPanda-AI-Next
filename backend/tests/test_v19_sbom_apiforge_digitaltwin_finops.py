"""Gerçekçi İnsan & Uç Durum Testleri (v1.9 Yığınları: SBOM/CRA, API Forge, PID Dijital İkiz & FinOps).

PowerShell BOM'lu dosyalar, boş bırakılmış opsiyonel form alanları (`""`), bozuk girdiler (`"abc"` -> 422),
zincirleme tedarik zinciri + API + endüstriyel kontrol senaryoları.
"""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys

from fastapi.testclient import TestClient

from app.main import create_app
from app.plugins.api_forge import ApiForgePlugin
from app.plugins.digital_twin_sim import DigitalTwinSimPlugin
from app.plugins.finops_observatory import FinOpsObservatoryPlugin
from app.plugins.sbom_compliance import SbomCompliancePlugin


def test_human_windows_bom_requirements_extras_and_saas_gpl_nuance(tmp_path: Path) -> None:
    """Windows kullanıcısının PowerShell `Out-File` ile ürettiği UTF-8 BOM'lu (`\\ufeff`),
    ortam işaretçili (`; sys_platform == 'win32'`) ve `--hash` satır devamlı `requirements.txt` dosyası.
    """
    app = create_app()
    app.state.plugin_gateway._plugins["sbom_compliance"] = SbomCompliancePlugin(data_dir=tmp_path)

    messy_req = (
        "\ufeff# Windows PowerShell ciktisi\n"
        "uvicorn[standard]==0.32.1 ; python_version >= '3.11' \\\n"
        "    --hash=sha256:deadbeef\n"
        "  PySide6 == 6.8.1  # Masaustu arayuzu\n"
        "crytpography==44.0.0\n"  # `cryptography` içinde `t` ve `p` yer değiştirmiş gerçekçi yazım hatası!
    )

    with TestClient(app) as client:
        sbom = client.post(
            "/api/plugins/sbom_compliance/actions/generate_sbom",
            json={"payload": {"application_name": "Saha-Kontrol", "requirements_txt": messy_req}},
        )
        assert sbom.status_code == 200
        names = [c["name"].lower() for c in sbom.json()["cyclonedx_sbom"]["components"]]
        assert "uvicorn" in names, f"BOM'lu ilk satır yutuldu! Bulunanlar: {names}"
        assert "pyside6" in names

        risk = client.post(
            "/api/plugins/sbom_compliance/actions/scan_supply_chain_risks",
            json={"payload": {"requirements_txt": messy_req}},
        )
        assert risk.status_code == 200
        suspects = [r for r in risk.json()["risks"] if r["category"] == "typosquatting_suspect"]
        assert any(s["similar_to"] == "cryptography" for s in suspects)

        # GPL-3.0 SaaS sunucuda review_required iken AGPL-3.0 SaaS sunucuda bile high_risk_copyleft olmalı!
        saas_lic = client.post(
            "/api/plugins/sbom_compliance/actions/audit_licenses",
            json={
                "payload": {
                    "distribution_mode": "saas_hosted",
                    "license_map": {"gpl_tool": "GPL-3.0-only", "agpl_db": "AGPL-3.0-only"},
                }
            },
        )
        assert saas_lic.status_code == 200
        verdicts = {f["package"]: f["verdict"] for f in saas_lic.json()["findings"]}
        assert verdicts["gpl_tool"] == "review_required"
        assert verdicts["agpl_db"] == "high_risk_copyleft"


def test_human_turkish_natural_brief_to_openapi_and_working_python_client(tmp_path: Path) -> None:
    """Kullanıcı teknik `resources` dizisi girmek yerine sadece Türkçe cümleyle
    'Müşteri fatura ve sensör siparişlerini yöneten servis' yazdığında uçtan uca SDK & sözleşme testi.
    """
    app = create_app()
    app.state.plugin_gateway._plugins["api_forge"] = ApiForgePlugin(data_dir=tmp_path)

    with TestClient(app) as client:
        designed = client.post(
            "/api/plugins/api_forge/actions/design_openapi_spec",
            json={
                "payload": {
                    "service_name": "Fabrika Sipariş & Sensör Kapısı",
                    "brief": "Müşteri fatura, sipariş ve plc cihaz telemetri kayıtlarını tutan mikroservis",
                    "resources": "",  # İnsan kullanıcı bu alanı boş bıraktı!
                    "auth_scheme": "api_key_header",
                }
            },
        )
        assert designed.status_code == 200
        spec = designed.json()["openapi_spec"]
        assert "/orders" in spec["paths"]
        assert "/invoices" in spec["paths"]
        assert "/devices" in spec["paths"]

        # Üretilen Python SDK'yı gerçekten import edip httpx.MockTransport ile canlı çağrı testinden geçir!
        py_sdk = client.post(
            "/api/plugins/api_forge/actions/generate_typed_sdk",
            json={"payload": {"target_language": "python_httpx", "openapi_spec": spec}},
        )
        assert py_sdk.status_code == 200
        sdk_file = tmp_path / py_sdk.json()["filename"]
        sdk_file.write_text(py_sdk.json()["code"], encoding="utf-8")

        runner = tmp_path / "run_live_sdk_check.py"
        cls_name = py_sdk.json()["client_class"]
        runner.write_text(
            f"import httpx\nfrom {sdk_file.stem} import {cls_name}\n"
            "c = " + cls_name + "(base_url='https://mock.local/v1', bearer_token='tok')\n"
            "c._client = httpx.Client(base_url='https://mock.local/v1', transport=httpx.MockTransport("
            "lambda req: httpx.Response(200, json={'items': [], 'total': 0, 'next_cursor': None})))\n"
            "res = c.list_orders()\n"
            "assert res['total'] == 0\n"
            "c.close()\n",
            encoding="utf-8",
        )
        proc = subprocess.run([sys.executable, str(runner)], cwd=str(tmp_path), capture_output=True, text=True, check=False)
        assert proc.returncode == 0, proc.stderr


def test_human_empty_optional_form_strings_and_invalid_number_graceful_422(tmp_path: Path) -> None:
    """Web/Qt formunda opsiyonel sayı kutusunu silip boş string (`""`) bırakan veya yanlışlıkla harf yazan
    gerçek bir kullanıcının 500 çökmesi yerine temiz sonuç / 422 doğrulama mesajı alması.
    """
    app = create_app()
    app.state.plugin_gateway._plugins["digital_twin_sim"] = DigitalTwinSimPlugin(data_dir=tmp_path)
    app.state.plugin_gateway._plugins["finops_observatory"] = FinOpsObservatoryPlugin(data_dir=tmp_path)

    with TestClient(app) as client:
        # 1) Opsiyonel `setpoint: ""` boş bırakıldığında varsayılan setpoint devreye girmeli (çökmemeli!)
        pid_blank_sp = client.post(
            "/api/plugins/digital_twin_sim/actions/tune_pid_controller",
            json={"payload": {"preset": "centrifugal_pump_pressure", "method": "ziegler_nichols", "setpoint": ""}},
        )
        assert pid_blank_sp.status_code == 200, pid_blank_sp.text
        assert pid_blank_sp.json()["step_response"]["final_pv"] > 5.0

        # 2) FinOps formunda sayı yerine `"onbesbin"` yazılırsa 500/502 değil temiz `422` dönmeli!
        bad_finops = client.post(
            "/api/plugins/finops_observatory/actions/estimate_roi_and_energy",
            json={"payload": {"monthly_requests": "onbesbin"}},
        )
        assert bad_finops.status_code == 422

        # 3) Kod bloğu içinde kasıtlı `====` ayırıcıları olan bir prompt sıkıştırılırken kodun tek baytı bile bozulmamalı!
        code_heavy = (
            "Aşağıdaki kural çok önemlidir ve iki kez yapıştırılmıştır.\n\n"
            "Aşağıdaki kural çok önemlidir ve iki kez yapıştırılmıştır.\n\n"
            "```python\n"
            "BANNER = '===================='\n"
            "def hesapla(x: int) -> int:\n"
            "\n\n"
            "    return x * 2\n"
            "```\n"
        )
        comp = client.post(
            "/api/plugins/finops_observatory/actions/compress_prompt_context",
            json={"payload": {"prompt_text": code_heavy, "preserve_code_blocks": True}},
        )
        assert comp.status_code == 200
        assert "BANNER = '===================='" in comp.json()["compressed_text"]
        assert "\n\n\n    return x * 2" in comp.json()["compressed_text"]
