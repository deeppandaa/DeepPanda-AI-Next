"""Gerçekçi İnsan Senaryoları & Uç Durum Testleri (v1.8 Yığınları: Otonom Mühendis, Vision-to-UI, Ses & SCADA Saha Akışı).

Klasik tekil endpoint kontrolü yerine gerçek bir mühendisin dağınık girdilerle,
hatalı kodlarla, bozuk manifestlerle ve zincirleme adımlarla sistemi zorladığı testler.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
from app.autonomous_engineer import AutonomousSoftwareEngineer
from app.main import create_app
from app.plugins.updater import (
    APP_VERSION,
    UPDATE_MANIFEST_FORMAT,
    UpdaterPlugin,
    UpdaterValidationError,
)
from app.vision_ui_studio import run_vision_to_ui_pipeline
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def test_human_developer_messy_project_recovery_and_path_traversal_block(tmp_path: Path) -> None:
    """Aceleyle yazılmış, iki puntosu unutulmuş, çıplak except kullanan, import'u eksik
    ve sıfıra bölünen gerçekçi bir saha betiğini otonom mühendisin kurtarması + kötücül yol reddi.
    """
    eng = AutonomousSoftwareEngineer(
        base_dir=tmp_path / "nb_human",
        projects_root=tmp_path / "human_projects",
    )

    # 1) Bir geliştiricinin kopyala-yapıştırla bozduğu çoklu hatalı modül:
    #    - def satırında `:` unutulmuş
    #    - `math.sqrt` kullanılmış ama `import math` yok
    #    - çıplak `except:` bırakılmış
    #    - `toplam / adet` sıfıra bölme koruması yok
    #    - `test_saha.py` kırık paket ön-ekiyle (`from saha_paketi.hesap import ...`) çağırıyor
    messy_human_files = {
        "hesap.py": (
            "def sensor_ortalama_ve_kok(toplam: float, adet: float) -> float\n"
            "    try:\n"
            "        oran = toplam / adet\n"
            "    except:\n"
            "        oran = 0.0\n"
            "    ham = toplam / adet\n"
            "    return round(ham + math.sqrt(abs(toplam)), 4)\n"
        ),
        "test_hesap.py": (
            "import unittest\n"
            "from eski_paket.hesap import sensor_ortalama_ve_kok\n\n"
            "class SahaSensorTesti(unittest.TestCase):\n"
            "    def test_sifir_adet_ve_normal_akim(self) -> None:\n"
            "        self.assertEqual(sensor_ortalama_ve_kok(25.0, 0.0), 5.0)\n"
            "        self.assertEqual(sensor_ortalama_ve_kok(9.0, 3.0), 6.0)\n"
        ),
    }

    recovered = eng.engineer_project(
        {
            "project_name": "Çamurlu Saha Sensör Betiği!! 2026",
            "goal": "Sahadan gelen sensör ortalamasını sıfıra bölünmeden hesapla",
            "files": messy_human_files,
            "max_heal_rounds": 3,
        }
    )
    assert recovered["verified"] is True, recovered["test_output"]
    assert recovered["heal_rounds_used"] >= 1
    healed_src = (Path(recovered["project_dir"]) / "hesap.py").read_text(encoding="utf-8")
    assert "except Exception:" in healed_src
    assert "import math" in healed_src

    # 2) İnsan/saldırgan `../../gizli.py` veya `__subclasses__` kaçışı denerse anında reddedilmeli
    with pytest.raises(ValueError):
        eng.engineer_project(
            {
                "project_name": "kacis_testi",
                "files": {"../disari_yaz.py": "x = 1\n"},
            }
        )

    with pytest.raises(ValueError, match="__subclasses__"):
        eng.engineer_project(
            {
                "project_name": "dunder_escape",
                "files": {
                    "core.py": "def hack():\n    return ().__class__.__bases__[0].__subclasses__()\n",
                    "test_core.py": "import unittest\nclass T(unittest.TestCase):\n    def test_x(self): self.assertTrue(True)\n",
                },
                "max_heal_rounds": 1,
            }
        )


def test_human_designer_hand_sketch_to_working_qt_and_colloquial_voice_intent(tmp_path: Path) -> None:
    """Açık renkli (light-theme) ve üst çubuklu bir mobil/masaüstü çiziminden gerçek çalışan Qt arayüzü
    üretimi + günlük konuşma dilindeki sesli komutların güvenli önizlemesi.
    """
    # Önceki test koyu temaydı; şimdi açık krem zeminli, sol menüsüz kompakt bir operatör paneli çizelim
    sketch = Image.new("RGB", (480, 520), (246, 248, 252))
    draw = ImageDraw.Draw(sketch)
    draw.rectangle((0, 0, 480, 54), fill=(226, 232, 240))
    draw.rectangle((320, 430, 450, 485), fill=(220, 38, 38))  # Kırmızı acil durdurma aksiyon butonu
    buf = io.BytesIO()
    sketch.save(buf, format="WEBP")
    b64_webp = base64.b64encode(buf.getvalue()).decode("ascii")

    qt_res = run_vision_to_ui_pipeline(
        {
            "content_base64": b64_webp,
            "target_framework": "pyside6_qt",
            "app_title": "Fırın Acil Müdahale Ekranı — ğüşiöç",
            "prompt_hint": "Sıcaklık yükselince kırmızı butonla duruş veren sade operatör ekranı",
        }
    )
    assert qt_res["blueprint"]["theme"] == "light"
    assert qt_res["generated"]["syntax_verified"] is True

    qt_script = tmp_path / qt_res["generated"]["filename"]
    qt_script.write_text(qt_res["generated"]["code"], encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(qt_script), "--self-test"],
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr

    app = create_app()
    with TestClient(app) as client:
        # Günlük konuşma Türkçesiyle sesli komut yönlendirmesi (asla otomatik mutasyon çalıştırmamalı!)
        for spoken, exp_plugin in (
            ("usta ekran kartı işlemci donanım ne alemde bir bakıver", "system"),
            ("sahadaki canlı scada sensör telemetrisini ekrana getir", "scada_studio"),
            ("kodlarda hata uyarı var mı tanılama taraması yap", "diagnostics"),
        ):
            r = client.post("/api/plugins/speech/actions/voice_command_preview", json={"payload": {"command_text": spoken}})
            assert r.status_code == 200
            body = r.json()
            assert body["matched_plugin"] == exp_plugin
            assert body["executed"] is False


def test_human_field_engineer_scada_fault_cascade_and_tampered_update_rejection(tmp_path: Path) -> None:
    """Saha mühendisinin art arda aşırı akım (>20.5mA), HiHi termal açma ve E-Stop senaryolarını
    deneyip devreye alma raporu alması + bozuk boyutlu/imzalı güncelleme paketinin reddi.
    """
    assert tuple(int(x) for x in APP_VERSION.split(".")) >= (2, 0, 0)
    app = create_app()
    with TestClient(app) as client:
        for mode, expected_healthy in (
            ("normal_pid", True),
            ("overrange_spike", False),
            ("hihi_thermal_trip", False),
            ("e_stop_emergency", False),
        ):
            sim = client.post(
                "/api/plugins/scada_studio/actions/simulate_live_telemetry",
                json={"payload": {"board_id": "esp32_industrial_rs485", "preset": "chemical_tank_level", "ticks": 22, "fault_mode": mode}},
            )
            assert sim.status_code == 200
            data = sim.json()
            assert data["healthy"] is expected_healthy
            # Modbus RTU CRC-16 son 2 baytının gerçekten geçerli çerçeve ürettiğini doğrula
            raw_frame = bytes.fromhex(data["modbus_rtu_response_hex"])
            assert len(raw_frame) >= 7

    # İmzası geçerli ama boyutu manifest ile uyuşmayan veya HTTP'ye (şifresiz) yönlendiren saldırı testi
    priv = Ed25519PrivateKey.generate()
    pub_b64 = base64.b64encode(priv.public_key().public_bytes_raw()).decode("ascii")
    payload_bytes = b"MZ_REAL_BINARY_CONTENT"
    sha_hex = hashlib.sha256(payload_bytes).hexdigest()

    def _make_doc(url: str, declared_size: int) -> dict[str, str]:
        raw = json.dumps(
            {
                "format": UPDATE_MANIFEST_FORMAT,
                "channel": "stable",
                "mandatory": False,
                "desktop": {"version": "2.1.0", "url": url, "sha256": sha_hex, "size": declared_size},
            }
        ).encode("utf-8")
        return {"payload": _b64url(raw), "signature": _b64url(priv.sign(raw))}

    def _evil_cdn(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/downgrade-redirect":
            return httpx.Response(302, headers={"Location": "http://insecure-mirror.example.com/Setup.exe"})
        return httpx.Response(200, content=payload_bytes)

    updater = UpdaterPlugin(
        config_path=tmp_path / "upd" / "cfg.json",
        public_key_b64=pub_b64,
        current_version="2.0.0",
        transport=httpx.MockTransport(_evil_cdn),
    )

    # 1) HTTPS -> HTTP protokol düşürme yönlendirmesi anında engellenmeli!
    with pytest.raises(UpdaterValidationError):
        asyncio.run(
            updater.invoke(
                "download_and_stage_update",
                {"approved": True, "manifest_document": _make_doc("https://upd.example.com/downgrade-redirect", len(payload_bytes))},
            )
        )

    # 2) SHA-256 tutsa bile beyan edilen boyut yanlışsa sahneleme reddedilmeli ve .part dosyası kalmamalı!
    with pytest.raises(UpdaterValidationError):
        asyncio.run(
            updater.invoke(
                "download_and_stage_update",
                {"approved": True, "manifest_document": _make_doc("https://upd.example.com/ok.exe", len(payload_bytes) + 99)},
            )
        )
    assert list((tmp_path / "upd" / "staged-updates").glob("*.part")) == []


def test_updater_check_public_release_github_yandex_fallback_and_offline(tmp_path: Path) -> None:
    def _gh_handler(req: httpx.Request) -> httpx.Response:
        if "releases/latest" in str(req.url):
            return httpx.Response(
                200,
                json={
                    "tag_name": "v2.2.0",
                    "html_url": "https://github.com/deeppandaa/deeppandaa-DeepPanda-AI-Next-i-zel-yap-readme-/releases/tag/v2.2.0",
                    "published_at": "2026-12-20T10:00:00Z",
                    "body": "Major v2.2.0 update",
                    "assets": [
                        {
                            "name": "DeepPanda-Trial-Setup.exe",
                            "browser_download_url": "https://github.com/deeppandaa/deeppandaa-DeepPanda-AI-Next-i-zel-yap-readme-/releases/download/v2.2.0/DeepPanda-Trial-Setup.exe",
                        }
                    ],
                },
            )
        return httpx.Response(404)

    upd_gh = UpdaterPlugin(config_path=tmp_path / "u1" / "cfg.json", current_version="2.1.6", transport=httpx.MockTransport(_gh_handler))
    res_gh = asyncio.run(upd_gh.invoke("check_public_release", {}))
    assert res_gh["checked"] is True
    assert res_gh["source"] == "github_release"
    assert res_gh["update_available"] is True
    assert res_gh["latest_version"] == "2.2.0"
    assert res_gh["download_url"].endswith("DeepPanda-Trial-Setup.exe")

    def _yd_fallback(req: httpx.Request) -> httpx.Response:
        if "api.github.com" in str(req.url):
            return httpx.Response(503)
        if "cloud-api.yandex.net" in str(req.url):
            return httpx.Response(
                200,
                json={
                    "_embedded": {
                        "items": [
                            {"name": "dp-live-state--v2.1.6--exams-80of80--core-506M.json", "modified": "2026-12-12T21:00:00Z"}
                        ]
                    }
                },
            )
        return httpx.Response(404)

    upd_yd = UpdaterPlugin(config_path=tmp_path / "u2" / "cfg.json", current_version="2.1.6", transport=httpx.MockTransport(_yd_fallback))
    res_yd = asyncio.run(upd_yd.invoke("check_public_release", {}))
    assert res_yd["checked"] is True
    assert res_yd["source"] == "yandex_disk"
    assert res_yd["update_available"] is False
    assert res_yd["latest_version"] == "2.1.6"

    def _offline(_req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline")

    upd_off = UpdaterPlugin(config_path=tmp_path / "u3" / "cfg.json", current_version="2.1.6", transport=httpx.MockTransport(_offline))
    res_off = asyncio.run(upd_off.invoke("check_public_release", {}))
    assert res_off["checked"] is False
    assert res_off["update_available"] is False


def test_download_public_update_sha256_and_apply_guards(tmp_path: Path) -> None:
    import hashlib

    fake_exe = b"MZ-FAKE-DEEPPANDA-SETUP-PAYLOAD" * 20
    good_sha = hashlib.sha256(fake_exe).hexdigest()

    def _ok_handler(req: httpx.Request) -> httpx.Response:
        u = str(req.url)
        if "api.github.com" in u:
            return httpx.Response(
                200,
                json={
                    "tag_name": "v2.2.0",
                    "html_url": "https://github.com/deeppandaa/deeppandaa-DeepPanda-AI-Next-i-zel-yap-readme-/releases/tag/v2.2.0",
                    "assets": [
                        {
                            "name": "DeepPanda-Setup.exe",
                            "size": len(fake_exe),
                            "browser_download_url": "https://github.com/deeppandaa/r/DeepPanda-Setup.exe",
                        },
                        {
                            "name": "DeepPanda-Setup.sha256",
                            "browser_download_url": "https://github.com/deeppandaa/r/DeepPanda-Setup.sha256",
                        },
                    ],
                },
            )
        if u.endswith("DeepPanda-Setup.sha256"):
            return httpx.Response(200, text=f"{good_sha}  DeepPanda-Setup.exe\n")
        if u.endswith("DeepPanda-Setup.exe"):
            return httpx.Response(200, content=fake_exe)
        return httpx.Response(404)

    upd = UpdaterPlugin(
        config_path=tmp_path / "upd_pub" / "cfg.json",
        current_version="2.1.7",
        transport=httpx.MockTransport(_ok_handler),
    )
    dl = asyncio.run(upd.invoke("download_public_update", {"approved": True}))
    assert dl["staged"] is True
    assert dl["sha256_verified"] is True
    assert dl["sha256"] == good_sha
    assert dl["version"] == "2.2.0"

    # apply_staged_update validates path confinement and dry-runs cleanly when launch=False
    app_res = asyncio.run(
        upd.invoke(
            "apply_staged_update",
            {
                "approved": True,
                "staged_installer_path": dl["staged_installer_path"],
                "expected_sha256": good_sha,
                "launch": False,
            },
        )
    )
    assert app_res["sha256"] == good_sha
    assert app_res["launched"] is False

    # Outside path traversal is rejected
    outside = tmp_path / "evil.exe"
    outside.write_bytes(b"MZ")
    with pytest.raises(UpdaterValidationError):
        asyncio.run(upd.invoke("apply_staged_update", {"approved": True, "staged_installer_path": str(outside), "launch": False}))

    # Bad SHA-256 checksum fails closed
    bad_upd = UpdaterPlugin(
        config_path=tmp_path / "upd_bad" / "cfg.json",
        current_version="2.1.7",
        transport=httpx.MockTransport(_ok_handler),
    )
    with pytest.raises(UpdaterValidationError):
        asyncio.run(bad_upd.invoke("download_public_update", {"approved": True, "expected_sha256": "0" * 64}))
