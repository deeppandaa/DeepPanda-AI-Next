from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx
import pytest
from app.data_paths import (
    REPO_ROOT,
    resolve_ai_data_dir,
    resolve_models_dir,
    resolve_runtimes_dir,
)
from app.main import create_app
from app.plugins.contracts import PluginManifest
from app.plugins.gateway import PluginGateway
from app.plugins.updater import UpdaterPlugin

from tools.deeppanda_keygen import (
    generate_keypair,
    issue_license,
    transfer_license,
    verify_license_string,
)
from tools.deeppanda_update_publisher import (
    build_signed_update_manifest,
    generate_update_keypair,
)


class _StubOllama:
    manifest = PluginManifest("ollama", "Stub Ollama", "test", ("models", "chat"))

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action == "models":
            return {"default_model": "qwen2.5-coder:7b", "models": [{"name": "qwen2.5-coder:7b"}]}
        self.calls.append(payload)
        return {
            "model": payload.get("model") or "qwen2.5-coder:7b",
            "message": {"role": "assistant", "content": f"BRIDGE_OK:{payload.get('message')}"},
        }


def test_data_paths_never_leak_to_windows_drive_root(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AI_DATA_DIR", raising=False)
    monkeypatch.delenv("DEEPPANDA_MODELS_DIR", raising=False)
    monkeypatch.delenv("MODELS_DIR", raising=False)
    monkeypatch.delenv("DEEPPANDA_RUNTIMES_DIR", raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.delenv("USERPROFILE", raising=False)

    with patch("app.data_paths.os.name", "nt"), patch("pathlib.Path.home", side_effect=RuntimeError("no home")):
        data_dir = resolve_ai_data_dir()
        models_dir = resolve_models_dir()
        runtimes_dir = resolve_runtimes_dir()

    assert data_dir == (REPO_ROOT / "data").resolve()
    assert models_dir == (REPO_ROOT / "models").resolve()
    assert runtimes_dir == (REPO_ROOT / "runtimes").resolve()
    assert data_dir.parent != Path(data_dir.anchor)


def test_openai_v1_models_and_chat_completions_json_and_sse() -> None:
    gw = PluginGateway()
    stub = _StubOllama()
    gw.register(stub)
    app = create_app(gw)

    async def _exercise() -> None:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            m_resp = await client.get("/v1/models")
            assert m_resp.status_code == 200
            ids = [item["id"] for item in m_resp.json()["data"]]
            assert "deeppanda-auto" in ids
            assert "qwen2.5-coder:7b" in ids

            c_resp = await client.post(
                "/v1/chat/completions",
                json={
                    "model": "qwen2.5-coder:7b",
                    "messages": [
                        {"role": "system", "content": "Kısa yanıt ver."},
                        {"role": "user", "content": "Merhaba IDE"},
                    ],
                },
            )
            assert c_resp.status_code == 200
            body = c_resp.json()
            assert body["object"] == "chat.completion"
            assert body["choices"][0]["message"]["content"] == "BRIDGE_OK:Merhaba IDE"

            s_resp = await client.post(
                "/v1/chat/completions",
                json={
                    "model": "deeppanda-auto",
                    "stream": True,
                    "messages": [{"role": "user", "content": "def add(a, b): return a + b"}],
                },
            )
            assert s_resp.status_code == 200
            assert "text/event-stream" in s_resp.headers["content-type"]
            assert "BRIDGE_OK:def add(a, b): return a + b" in s_resp.text
            assert "data: [DONE]" in s_resp.text

    asyncio.run(_exercise())


def test_ed25519_signed_updater_manifest_remote_and_file_check(tmp_path: Path) -> None:
    pub_b64, priv_path, _ = generate_update_keypair(tmp_path / "keys")
    fake_exe = tmp_path / "DeepPanda-Setup.exe"
    fake_exe.write_bytes(b"MZ-signed-installer-payload-v1.3.0")

    signed_doc = build_signed_update_manifest(
        private_key_path=priv_path,
        installer_path=fake_exe,
        version="1.3.0",
        download_url="https://updates.deeppanda.com.tr/DeepPanda-Setup.exe",
        release_notes="Security & hybrid MoE improvements",
    )

    def _mock_https(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=signed_doc)

    plugin = UpdaterPlugin(
        config_path=tmp_path / "updater.json",
        public_key_b64=pub_b64,
        current_version="1.2.6",
        transport=httpx.MockTransport(_mock_https),
    )

    verified = asyncio.run(plugin.invoke("verify_manifest", {"manifest_document": signed_doc}))
    assert verified["valid"] is True
    assert verified["update_available"] is True
    assert verified["latest_version"] == "1.3.0"

    # Approval required to persist configuration
    gw = PluginGateway()
    gw.register(plugin)
    app = create_app(gw)

    async def _check_http() -> None:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            r_unapproved = await client.post(
                "/api/plugins/updater/actions/configure",
                json={"payload": {"manifest_url": "https://updates.deeppanda.com.tr/update-manifest.json"}},
            )
            assert r_unapproved.status_code == 403

            r_ok = await client.post(
                "/api/plugins/updater/actions/configure",
                json={"payload": {"approved": True, "manifest_url": "https://updates.deeppanda.com.tr/update-manifest.json"}},
            )
            assert r_ok.status_code == 200

            r_remote = await client.post("/api/plugins/updater/actions/check_remote", json={"payload": {}})
            assert r_remote.status_code == 200
            assert r_remote.json()["update_available"] is True

    asyncio.run(_check_http())

    desktop_meta = verified["manifest"]["desktop"]
    file_res = asyncio.run(
        plugin.invoke(
            "verify_installer_file",
            {
                "file_path": str(fake_exe),
                "expected_sha256": desktop_meta["sha256"],
                "expected_size": desktop_meta["size"],
            },
        )
    )
    assert file_res["verified"] is True

    # Tampering signature must invalidate manifest
    tampered = {**signed_doc, "signature": "A" * len(signed_doc["signature"])}
    bad = asyncio.run(plugin.invoke("verify_manifest", {"manifest_document": tampered}))
    assert bad["valid"] is False


def test_controlled_license_device_transfer_preserves_expiry_and_logs_audit(tmp_path: Path) -> None:
    _, pub_b64, priv_path, _ = generate_keypair(tmp_path / "vendor_keys")
    old_mid = "A" * 64
    new_mid = "B" * 64
    audit_csv = tmp_path / "records" / "license_transfers.csv"

    orig_key = issue_license(
        machine_id=old_mid,
        customer="Acme Sanayi A.S.",
        plan="annual",
        private_key_path=priv_path,
    )
    orig_verified = verify_license_string(orig_key, pub_b64)
    assert orig_verified["valid"] is True
    orig_expires = orig_verified["payload"]["expires_at"]

    # Wait / advance simulated time: replacement key MUST NOT extend expires_at
    future_now = time.time() + 10 * 86400
    new_key, new_payload, _ = transfer_license(
        orig_key,
        new_mid,
        private_key_path=priv_path,
        expected_old_machine_id=old_mid,
        reason="Anakart degisimi",
        audit_csv_path=audit_csv,
        now=future_now,
    )
    assert new_payload["machine_id"] == new_mid
    assert new_payload["expires_at"] == orig_expires
    assert verify_license_string(new_key, pub_b64)["valid"] is True
    assert audit_csv.is_file()
    assert "Anakart degisimi" in audit_csv.read_text(encoding="utf-8")

    # Cannot transfer to identical machine_id or universal wildcard
    with pytest.raises(ValueError, match="farklı"):
        transfer_license(orig_key, old_mid, private_key_path=priv_path, audit_csv_path=audit_csv)
    with pytest.raises(ValueError, match="evrensel"):
        transfer_license(orig_key, "universal", private_key_path=priv_path, audit_csv_path=audit_csv)

    # Expired licenses cannot be transferred
    with pytest.raises(ValueError, match="Süresi dolmuş"):
        transfer_license(
            orig_key,
            "C" * 64,
            private_key_path=priv_path,
            audit_csv_path=audit_csv,
            now=orig_expires + 60,
        )


def test_unplugged_windows_drive_falls_back_cleanly(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from app.data_paths import describe_native_brain_location

    monkeypatch.setenv("AI_DATA_DIR", r"Q:\UnpluggedExternalSSD\DeepPanda\data")
    monkeypatch.setenv("DEEPPANDA_NATIVE_BRAIN_DIR", r"Q:\UnpluggedExternalSSD\DeepPanda\data\native_brain")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "LocalApp"))

    if not Path("Q:\\").exists():
        data_dir = resolve_ai_data_dir()
        assert data_dir == (REPO_ROOT / "data").resolve()
        info = describe_native_brain_location()
        assert info["source"] != "env_override"
        assert not info["active_brain_dir"].upper().startswith("Q:\\")


def test_models_location_settings_per_user_file_picker_and_reset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.plugins.system import SystemApprovalRequired, SystemPlugin

    cfg_file = tmp_path / "user_profile" / "models_location.json"
    monkeypatch.setenv("DEEPPANDA_MODELS_LOCATION_CONFIG", str(cfg_file))
    monkeypatch.delenv("DEEPPANDA_MODELS_DIR", raising=False)
    monkeypatch.delenv("MODELS_DIR", raising=False)
    monkeypatch.delenv("OLLAMA_MODELS", raising=False)

    plugin = SystemPlugin(PluginGateway(), data_dir=tmp_path / "ai_data")

    async def _run() -> None:
        initial = await plugin.invoke("get_models_location", {})
        assert initial["source"] == "fixed_default"
        assert initial["is_custom"] is False

        custom_models = tmp_path / "F_Models_Hub"
        custom_ollama = custom_models / "ollama_custom"
        custom_ollama.mkdir(parents=True, exist_ok=True)
        gguf_file = custom_models / "sample-model.gguf"
        gguf_file.write_bytes(b"GGUF")

        with pytest.raises(SystemApprovalRequired):
            await plugin.invoke("set_models_location", {"models_dir": str(custom_models)})

        updated = await plugin.invoke(
            "set_models_location",
            {
                "approved": True,
                "models_dir": str(custom_models),
                "ollama_models_dir": str(custom_ollama),
                "selected_model_file": str(gguf_file),
            },
        )
        assert updated["status"] == "models_location_updated"
        assert updated["source"] == "user_settings"
        assert updated["is_custom"] is True
        assert Path(updated["active_models_dir"]) == custom_models.resolve()
        assert Path(updated["active_ollama_models_dir"]) == custom_ollama.resolve()
        assert Path(updated["selected_model_file"]) == gguf_file.resolve()
        assert updated["selected_model_file_exists"] is True
        assert updated["gguf_count"] == 1

        # Reject invalid extension and drive-root/unsafe paths
        bad_file = custom_models / "not_a_model.txt"
        bad_file.write_text("hi", encoding="utf-8")
        with pytest.raises(ValueError):
            await plugin.invoke(
                "set_models_location",
                {
                    "approved": True,
                    "models_dir": str(custom_models),
                    "selected_model_file": str(bad_file),
                },
            )
        with pytest.raises(ValueError):
            await plugin.invoke(
                "set_models_location",
                {"approved": True, "models_dir": str(tmp_path / "DeepPanda-License-Admin")},
            )

        with pytest.raises(SystemApprovalRequired):
            await plugin.invoke("reset_models_location", {})

        reset_res = await plugin.invoke("reset_models_location", {"approved": True})
        assert reset_res["status"] == "models_location_reset_to_default"
        assert reset_res["had_custom_override"] is True

    asyncio.run(_run())


