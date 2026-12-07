"""End-to-end unit & integration tests for DeepPanda AI Next v1.8.0 (All 4 Pillars)."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
import httpx
from PIL import Image, ImageDraw
import pytest

from app.autonomous_engineer import AutonomousSoftwareEngineer
from app.main import create_app
from app.plugins.updater import APP_VERSION, UPDATE_MANIFEST_FORMAT, UpdaterPlugin, UpdaterValidationError
from app.vision_ui_studio import run_vision_to_ui_pipeline


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def test_pillar1_autonomous_engineer_blueprint_and_self_healing(tmp_path: Path) -> None:
    eng = AutonomousSoftwareEngineer(
        base_dir=tmp_path / "nb",
        projects_root=tmp_path / "engineered",
    )

    # 1) Clean blueprint generation passes unittest on first shot
    clean_res = eng.engineer_project(
        {
            "project_name": "scada_outlier_detector",
            "goal": "Sensör telemetri serisinde istatistiksel anomali tespiti",
            "template": "telemetry_analyzer",
            "max_heal_rounds": 2,
        }
    )
    assert clean_res["verified"] is True
    assert clean_res["tests_run"] == 2
    assert clean_res["heal_rounds_used"] == 0

    # 2) Broken multi-file project with missing colon (SyntaxError), missing `import math` (NameError),
    #    and unprotected division (`ZeroDivisionError`) heals itself autonomously to 100% green!
    broken_files = {
        "core.py": (
            "def safe_ratio_and_root(a: float, b: float) -> float\n"
            "    ratio = a / b\n"
            "    return round(ratio + math.sqrt(abs(a)), 4)\n"
        ),
        "test_core.py": (
            "import unittest\n"
            "from core import safe_ratio_and_root\n\n"
            "class BrokenTests(unittest.TestCase):\n"
            "    def test_zero_denom_and_math(self) -> None:\n"
            "        self.assertEqual(safe_ratio_and_root(9.0, 0.0), 3.0)\n"
            "        self.assertEqual(safe_ratio_and_root(16.0, 4.0), 8.0)\n"
        ),
    }
    healed_res = eng.engineer_project(
        {
            "project_name": "broken_math_service",
            "goal": "Sıfıra bölme ve karekök hesaplayıcı",
            "files": broken_files,
            "max_heal_rounds": 3,
        }
    )
    assert healed_res["verified"] is True, healed_res["test_output"]
    assert healed_res["heal_rounds_used"] >= 1
    assert len(healed_res["applied_repairs"]) >= 3
    assert (tmp_path / "nb" / "live_telemetry.jsonl").is_file()

    st = eng.status()
    assert st["verified_runs"] == 2
    assert st["self_healed_runs"] == 1


def test_pillar2_vision_to_ui_and_voice_command_bridge(tmp_path: Path) -> None:
    # Build a realistic dark-themed UI mockup PNG with left sidebar + top bar + blue accent CTA
    img = Image.new("RGB", (640, 380), (15, 19, 26))
    draw = ImageDraw.Draw(img)
    draw.rectangle((0, 0, 130, 380), fill=(11, 14, 20))
    draw.rectangle((130, 0, 640, 48), fill=(21, 26, 36))
    draw.rectangle((520, 10, 620, 38), fill=(37, 99, 235))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    b64_png = base64.b64encode(buf.getvalue()).decode("ascii")

    for fw in ("pyside6_qt", "responsive_html", "tkinter_gui"):
        out = run_vision_to_ui_pipeline(
            {
                "content_base64": b64_png,
                "target_framework": fw,
                "app_title": "SCADA Kontrol Stüdyosu",
                "prompt_hint": "Modbus sensör ve 4-20 mA izleme ekranı",
            }
        )
        assert out["blueprint"]["theme"] == "dark"
        assert out["blueprint"]["detected_zones"]["has_sidebar"] is True
        assert out["generated"]["syntax_verified"] is True

        if fw == "pyside6_qt":
            py_file = tmp_path / out["generated"]["filename"]
            py_file.write_text(out["generated"]["code"], encoding="utf-8")
            env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
            proc = subprocess.run([sys.executable, str(py_file), "--self-test"], env=env, check=False)
            assert proc.returncode == 0

    app = create_app()
    with TestClient(app) as client:
        # Voice command preview (read-only, never executes mutating actions)
        vp = client.post(
            "/api/plugins/speech/actions/voice_command_preview",
            json={"payload": {"command_text": "canlı scada telemetri simülasyonunu çalıştır"}},
        )
        assert vp.status_code == 200
        vp_json = vp.json()
        assert vp_json["matched_plugin"] == "scada_studio"
        assert vp_json["matched_action"] == "simulate_live_telemetry"
        assert vp_json["executed"] is False

        # Offline system TTS requires approved=true
        denied_tts = client.post(
            "/api/plugins/speech/actions/synthesize_system_tts",
            json={"payload": {"text": "DeepPanda sistem kontrolü başarılı."}},
        )
        assert denied_tts.status_code == 403

        ok_tts = client.post(
            "/api/plugins/speech/actions/synthesize_system_tts",
            json={"payload": {"approved": True, "text": "Merhaba DeepPanda hazır."}},
        )
        assert ok_tts.status_code == 200
        assert ok_tts.json()["wav_bytes"] > 44


def test_pillar3_scada_live_namur_telemetry_and_engineering_report() -> None:
    app = create_app()
    with TestClient(app) as client:
        normal = client.post(
            "/api/plugins/scada_studio/actions/simulate_live_telemetry",
            json={"payload": {"board_id": "stm32_rs485_rtu", "preset": "pump_pressure_station", "ticks": 20, "fault_mode": "normal_pid"}},
        )
        assert normal.status_code == 200
        n_json = normal.json()
        assert n_json["healthy"] is True
        assert "<svg" in n_json["svg_chart"]
        assert len(n_json["modbus_rtu_response_hex"]) >= 14

        wire_break = client.post(
            "/api/plugins/scada_studio/actions/simulate_live_telemetry",
            json={"payload": {"board_id": "arduino_opta_plc", "preset": "thermal_oven_zone", "ticks": 16, "fault_mode": "wire_break_fault"}},
        )
        assert wire_break.status_code == 200
        wb_json = wire_break.json()
        assert wb_json["healthy"] is False
        assert any(a["code"] == "WIRE_BREAK_UNDER_3_6MA" for a in wb_json["alarms"])

        rep = client.post(
            "/api/plugins/scada_studio/actions/generate_engineering_report",
            json={"payload": {"board_id": "stm32_rs485_rtu", "preset": "pump_pressure_station"}},
        )
        assert rep.status_code == 200
        rep_json = rep.json()
        assert rep_json["checks_passed"] is True
        assert "NAMUR NE43" in rep_json["report_markdown"]
        assert len(rep_json["report_sha256"]) == 64


def test_pillar4_ed25519_signed_update_stager_and_qt_onboarding_wizard(tmp_path: Path) -> None:
    assert tuple(int(x) for x in APP_VERSION.split(".")) >= (1, 8, 0)
    priv = Ed25519PrivateKey.generate()
    pub_b64 = base64.b64encode(priv.public_key().public_bytes_raw()).decode("ascii")

    fake_installer = b"MZ_DEEPPANDA_SIGNED_INSTALLER_PAYLOAD_V1_9_0"
    good_sha = hashlib.sha256(fake_installer).hexdigest()

    def _sign_manifest(sha256_hex: str, size: int) -> dict[str, str]:
        body = json.dumps(
            {
                "format": UPDATE_MANIFEST_FORMAT,
                "channel": "stable",
                "mandatory": False,
                "desktop": {
                    "version": "1.9.0",
                    "url": "https://releases.example.com/DeepPanda-Setup.exe",
                    "sha256": sha256_hex,
                    "size": size,
                },
            }
        ).encode("utf-8")
        sig = priv.sign(body)
        return {"payload": _b64url(body), "signature": _b64url(sig)}

    def _mock_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/DeepPanda-Setup.exe":
            return httpx.Response(302, headers={"Location": "https://cdn.example.com/assets/DeepPanda-Setup.exe"})
        if request.url.path == "/assets/DeepPanda-Setup.exe":
            return httpx.Response(200, content=fake_installer)
        return httpx.Response(404)

    updater = UpdaterPlugin(
        config_path=tmp_path / "data" / "updater_config.json",
        public_key_b64=pub_b64,
        current_version="1.8.0",
        transport=httpx.MockTransport(_mock_handler),
    )

    onboard = asyncio.run(updater.invoke("onboarding_status", {}))
    assert onboard["current_version"] == "1.8.0"
    assert onboard["total_steps"] == 3

    # 1) Valid Ed25519 manifest + 302 redirect + exact SHA-256 stages cleanly
    good_doc = _sign_manifest(good_sha, len(fake_installer))
    staged = asyncio.run(
        updater.invoke("download_and_stage_update", {"approved": True, "manifest_document": good_doc})
    )
    assert staged["staged"] is True
    assert staged["sha256"] == good_sha
    assert Path(staged["staged_installer_path"]).read_bytes() == fake_installer

    # 2) Tampered bytes (SHA-256 mismatch) must raise and clean up temporary partial files
    bad_doc = _sign_manifest("0" * 64, len(fake_installer))
    with pytest.raises(UpdaterValidationError, match="bütünlük doğrulaması başarısız"):
        asyncio.run(
            updater.invoke("download_and_stage_update", {"approved": True, "manifest_document": bad_doc})
        )
    part_files = list((tmp_path / "data" / "staged-updates").glob("*.part"))
    assert part_files == []

    # 3) Headless Qt OnboardingAndUpdateDialog instantiation check
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from unittest.mock import patch

    from desktop.config import Settings
    from desktop.context import AppContext
    from desktop.wizard_onboarding import OnboardingAndUpdateDialog

    _qapp = QApplication.instance() or QApplication([])
    ctx = AppContext(Settings(include_vscode_mcp=False))
    with patch("desktop.wizard_onboarding.run_background", side_effect=lambda _w, done, _f: done({
        "onboarding": onboard,
        "license": {"status": "trial", "active": True, "remaining_days": 30},
    })):
        dlg = OnboardingAndUpdateDialog(ctx)
        assert "v1.8.0" in dlg.report_box.toPlainText()
        dlg.close()
        dlg.deleteLater()
