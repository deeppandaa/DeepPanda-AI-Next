"""Unit tests for v1.3.2 Microsoft Store MSIX pipeline & VANA1 Licensing completion."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys

from defusedxml import ElementTree as SafeET
from PIL import Image
import pytest

from app.plugins.licensing import LicensingPlugin, detect_msix_package_identity
from app.plugins.updater import APP_VERSION
from tools.deeppanda_keygen import generate_keypair, issue_license, transfer_license

REPO_ROOT = Path(__file__).resolve().parents[2]
MS_STORE_DIR = REPO_ROOT / "packaging" / "microsoft-store"


def _load_asset_generator():
    mod_path = MS_STORE_DIR / "generate_store_assets.py"
    spec = importlib.util.spec_from_file_location("dp_generate_store_assets", mod_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["dp_generate_store_assets"] = module
    spec.loader.exec_module(module)
    return module


def test_updater_app_version_bumped_to_1_3_2() -> None:
    from app.plugins.updater import parse_semver_tuple

    assert parse_semver_tuple(APP_VERSION) >= (1, 3, 2)


def test_detect_msix_package_identity_and_distribution_channel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DEEPPANDA_MSIX_PACKAGE_FULL_NAME", raising=False)
    monkeypatch.delenv("DEEPPANDA_DISTRIBUTION_CHANNEL", raising=False)

    plugin = LicensingPlugin(state_dir=tmp_path / "lic_win32", machine_id="A" * 64)
    st_default = plugin.status()
    assert st_default["distribution_channel"] in {"direct_win32", "microsoft_store_msix"}
    if st_default["msix_package_full_name"] is None:
        assert st_default["distribution_channel"] == "direct_win32"

    fake_pkg = "DeepPanda.DeepPandaAI_1.3.2.0_x64__8wekyb3d8bbwe"
    monkeypatch.setenv("DEEPPANDA_MSIX_PACKAGE_FULL_NAME", fake_pkg)
    assert detect_msix_package_identity() == fake_pkg
    st_msix = plugin.status()
    assert st_msix["distribution_channel"] == "microsoft_store_msix"
    assert st_msix["msix_package_full_name"] == fake_pkg

    monkeypatch.delenv("DEEPPANDA_MSIX_PACKAGE_FULL_NAME", raising=False)
    monkeypatch.setenv("DEEPPANDA_DISTRIBUTION_CHANNEL", "microsoft_store_msix")
    st_bootstrap = plugin.status()
    assert st_bootstrap["distribution_channel"] == "microsoft_store_msix"


def test_vana1_lifetime_activation_and_device_transfer_roundtrip(tmp_path: Path) -> None:
    import time

    keys_dir = tmp_path / "keys"
    _priv_b64, pub_b64, priv_pem, _pub_pem = generate_keypair(keys_dir)

    old_mid = "11223344" * 8
    new_mid = "AABBCCDD" * 8
    now_ts = time.time() - (86_400 * 10)

    issued_key = issue_license(
        machine_id=old_mid,
        customer="Store Customer",
        plan="annual",
        private_key_path=priv_pem,
        issued_at=now_ts,
        license_id="dp-orig-test01",
    )
    old_plugin = LicensingPlugin(
        state_dir=tmp_path / "old_host",
        machine_id=old_mid,
        public_key_b64=pub_b64,
        clock=lambda: now_ts + 86_400 * 10,
    )
    act_old = old_plugin.activate({"license_key": issued_key, "approved": True})
    assert act_old["active"] is True
    assert act_old["status"] == "valid"

    # Transfer after 10 days to new machine without extending original expiry
    replacement_key, new_payload, original_payload = transfer_license(
        issued_key,
        new_mid,
        private_key_path=priv_pem,
        audit_csv_path=tmp_path / "transfers.csv",
        now=now_ts + 86_400 * 10,
    )
    assert new_payload["transferred_from_license_id"] == "dp-orig-test01"
    assert original_payload["license_id"] == "dp-orig-test01"
    assert (tmp_path / "transfers.csv").is_file()

    # New key must be rejected on old machine and valid on new machine with ~355 remaining days
    assert old_plugin.verify_key(replacement_key)["status"] == "wrong_machine"
    new_plugin = LicensingPlugin(
        state_dir=tmp_path / "new_host",
        machine_id=new_mid,
        public_key_b64=pub_b64,
        clock=lambda: now_ts + 86_400 * 10,
    )
    act_new = new_plugin.activate({"license_key": replacement_key, "approved": True})
    assert act_new["active"] is True
    assert act_new["status"] == "valid"
    assert 354 <= act_new["remaining_days"] <= 356


def test_store_visual_assets_generator_exact_dimensions(tmp_path: Path) -> None:
    gen = _load_asset_generator()
    out_dir = tmp_path / "Assets"
    written = gen.generate_all_assets(out_dir)
    expected = {
        "StoreLogo.png": (50, 50),
        "Square44x44Logo.png": (44, 44),
        "Square150x150Logo.png": (150, 150),
        "Wide310x150Logo.png": (310, 150),
        "LargeTile.png": (310, 310),
    }
    assert len(written) == len(expected)
    for name, dims in expected.items():
        img_path = out_dir / name
        assert img_path.is_file(), f"Missing Store asset {name}"
        with Image.open(img_path) as im:
            assert im.format == "PNG"
            assert im.size == dims


def test_appx_manifest_template_schema_and_substitution() -> None:
    tpl_path = MS_STORE_DIR / "AppxManifest.template.xml"
    assert tpl_path.is_file()
    raw = tpl_path.read_text(encoding="utf-8")
    rendered = (
        raw.replace("{{IDENTITY_NAME}}", "DeepPanda.DeepPandaAI")
        .replace("{{PUBLISHER}}", "CN=DeepPanda Local Code Signing")
        .replace("{{FOUR_PART_VERSION}}", "1.3.2.0")
        .replace("{{DISPLAY_NAME}}", "DeepPanda AI")
        .replace("{{PUBLISHER_DISPLAY_NAME}}", "DeepPanda")
    )
    assert "{{" not in rendered
    root = SafeET.fromstring(rendered)
    ns = {
        "f": "http://schemas.microsoft.com/appx/manifest/foundation/windows10",
        "uap": "http://schemas.microsoft.com/appx/manifest/uap/windows10",
        "rescap": "http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities",
    }
    ident = root.find("f:Identity", ns)
    assert ident is not None
    assert ident.attrib["Name"] == "DeepPanda.DeepPandaAI"
    assert ident.attrib["Version"] == "1.3.2.0"
    assert ident.attrib["ProcessorArchitecture"] == "x64"

    tdf = root.find("f:Dependencies/f:TargetDeviceFamily", ns)
    assert tdf is not None
    assert tdf.attrib["Name"] == "Windows.Desktop"

    app_el = root.find("f:Applications/f:Application", ns)
    assert app_el is not None
    assert app_el.attrib["EntryPoint"] == "Windows.FullTrustApplication"
    assert app_el.attrib["Executable"] == "DeepPanda-StoreLauncher.exe"

    full_trust = root.find("f:Capabilities/rescap:Capability", ns)
    assert full_trust is not None
    assert full_trust.attrib["Name"] == "runFullTrust"


def test_keygen_gui_six_tabs_including_device_transfer(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    import tools.deeppanda_keygen_gui as kg_gui

    keys_dir = tmp_path / "gui_keys"
    _priv_b64, _pub_b64, priv_pem, _pub_pem = generate_keypair(keys_dir)
    monkeypatch.setattr(kg_gui, "DEFAULT_KEYS_DIR", keys_dir)
    monkeypatch.setattr(kg_gui, "LEDGER_PATH", keys_dir / "issued_licenses.json")
    monkeypatch.setattr(kg_gui.KeygenWindow, "fetch_local_installation_id", lambda self, silent=False: None)
    monkeypatch.setattr(
        kg_gui,
        "transfer_license",
        lambda old_k, new_m, reason="": transfer_license(
            old_k,
            new_m,
            private_key_path=priv_pem,
            audit_csv_path=keys_dir / "transfers.csv",
        ),
    )

    old_key = issue_license(
        machine_id="33445566" * 8,
        customer="GUI Transfer Test",
        plan="monthly",
        private_key_path=priv_pem,
    )

    app = QApplication.instance() or QApplication([])
    assert app is not None
    win = kg_gui.KeygenWindow()
    try:
        assert win.tabs.count() == 6
        tab_titles = [win.tabs.tabText(i) for i in range(win.tabs.count())]
        assert any("Cihaz Transferi" in title for title in tab_titles)

        win.transfer_old_key.setPlainText(old_key)
        win.transfer_new_mid.setText("778899AA" * 8)
        win.transfer_reason.setText("Pytest GUI transfer check")
        win._execute_gui_transfer()

        assert win._last_transferred_key.startswith("VANA1.")
        assert "YENİ VANA1 ANAHTARI:" in win.transfer_output.toPlainText()
        assert (keys_dir / "issued_licenses.json").is_file()
    finally:
        win.close()


def test_ms_store_addon_spoof_guard_and_tier_resolution(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import time

    # Even if MSIX env vars are spoofed outside native MSIX, Store licensing stays inert without a native Store probe
    monkeypatch.setenv("DEEPPANDA_MSIX_PACKAGE_FULL_NAME", "Fake.Pkg_1.0.0.0_x64__8wekyb3d8bbwe")
    monkeypatch.setenv("DEEPPANDA_DISTRIBUTION_CHANNEL", "microsoft_store_msix")
    spoof_plugin = LicensingPlugin(state_dir=tmp_path / "spoof", machine_id="B" * 64)
    st_spoof = spoof_plugin.status()
    assert st_spoof["plan"] == "trial"
    assert st_spoof.get("mode") != "ms_store_addon"

    # With an injected native StoreContext probe containing active + expired add-ons, highest valid tier wins
    future_iso = "2035-01-01T00:00:00Z"
    past_iso = "2020-01-01T00:00:00Z"
    probe_payload = {
        "ok": True,
        "sku_store_id": "9ND83RZ2W84R/0010",
        "is_active": True,
        "is_trial": False,
        "expiration_utc": "9999-12-31T00:00:00+00:00",
        "add_ons": [
            {"key": "9NKDG7J8CDQ7/0010", "in_app_offer_token": "dp_monthly", "is_active": True, "expiration_utc": past_iso},
            {"key": "9NBJQ56CPMLR/0010", "in_app_offer_token": "dp_1year", "is_active": True, "expiration_utc": future_iso},
            {"key": "9NV13L6HX31X/0010", "in_app_offer_token": "dp_3year_pro", "is_active": True, "expiration_utc": "9999-12-31T00:00:00+00:00"},
        ],
    }
    now_ts = time.time()
    addon_plugin = LicensingPlugin(
        state_dir=tmp_path / "addon",
        machine_id="C" * 64,
        clock=lambda: now_ts,
        store_license_probe=lambda: probe_payload,
    )
    st_addon = addon_plugin.status()
    assert st_addon["active"] is True
    assert st_addon["status"] == "valid"
    assert st_addon["mode"] == "ms_store_addon"
    assert st_addon["plan"] == "lifetime"
    assert st_addon["store_addon_id"] == "9NV13L6HX31X"

    # Free base MSIX without active Add-ons stays on 30-day trial (Option A: Free base + paid Add-ons)
    free_plugin = LicensingPlugin(
        state_dir=tmp_path / "free_base",
        machine_id="D" * 64,
        clock=lambda: now_ts,
        store_license_probe=lambda: {"ok": True, "is_active": True, "is_trial": False, "add_ons": []},
    )
    st_free = free_plugin.status()
    assert st_free["plan"] == "trial"
    assert st_free["status"] == "trial"
