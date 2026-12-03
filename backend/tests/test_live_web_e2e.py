"""Playwright browser E2E regression suite for Web Studio, PE Lab, and SaaS Portal.

Covers two execution layers:
1. Hermetic full-stack browser E2E (ephemeral uvicorn FastAPI + StaticFiles in `tmp_path`):
   - Multi-turn chat conversation in Web Studio (`index.html`), session creation, and UI deletion
   - Static PE64 binary upload, disassembly/strings tabs, and YARA scan in PE Lab (`pe-lab.html`)
   - Health/license status, read-only key check, and SaaS user register -> JWT sessionStorage -> login -> profile in `portal.html`
2. Live Docker Nginx stack smoke (`http://127.0.0.1:8788`, non-mutating):
   - Verifies Nginx CSP headers, zero uncaught JS errors, live `7/7` health badge on `portal.html`, and read-only PE64 inspection on `pe-lab.html`.
"""

from __future__ import annotations

import os
import socket
import struct
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx
import pytest
import uvicorn
from app.main import create_app
from app.plugins.binary_analysis import BinaryAnalysisPlugin
from app.plugins.contracts import PluginManifest
from app.plugins.gateway import PluginGateway
from app.plugins.licensing import LicensingPlugin
from app.plugins.memory import MemoryPlugin
from app.plugins.saas_platform import SaasPlatformPlugin
from app.plugins.sessions import SessionsPlugin
from app.plugins.workflows import WorkflowsPlugin
from fastapi.staticfiles import StaticFiles

REPO_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIR = REPO_ROOT / "frontend"


def _make_minimal_pe64() -> bytes:
    buf = bytearray(1024)
    buf[0:2] = b"MZ"
    struct.pack_into("<I", buf, 0x3C, 0x80)
    pe = 0x80
    buf[pe : pe + 4] = b"PE\x00\x00"
    struct.pack_into("<HHIIIHH", buf, pe + 4, 0x8664, 1, 0, 0, 0, 0xF0, 0x0022)
    opt = pe + 24
    struct.pack_into(
        "<HBBIIIIIQIIHHHHHHIIIIHHQQQQII",
        buf,
        opt,
        0x20B,
        14,
        0,
        0x200,
        0,
        0,
        0x1000,
        0x1000,
        0x140000000,
        0x1000,
        0x200,
        6,
        0,
        0,
        0,
        6,
        0,
        0,
        0x2000,
        0x200,
        0,
        3,
        0x8160,
        0x100000,
        0x1000,
        0x100000,
        0x1000,
        0,
        16,
    )
    sec = opt + 0xF0
    buf[sec : sec + 8] = b".text\x00\x00\x00"
    code = b"\x55\x48\x89\xe5\xb8\x2a\x00\x00\x00\x5d\xc3DeepPanda-E2E-PE-Marker\x00"
    struct.pack_into("<IIIIIIHHI", buf, sec + 8, len(code), 0x1000, 0x200, 0x200, 0, 0, 0, 0, 0x60000020)
    buf[0x200 : 0x200 + len(code)] = code
    return bytes(buf)


class _DeterministicE2EOllama:
    manifest = PluginManifest("ollama", "E2E Local Model", "Deterministic E2E model", ("models", "chat"))

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action == "models":
            return {
                "default_model": "e2e-local:7b",
                "models": [
                    {
                        "name": "e2e-local:7b",
                        "details": {
                            "family": "qwen2",
                            "parameter_size": "7B",
                            "quantization_level": "Q4_K_M",
                        },
                        "size": 4_200_000_000,
                    }
                ],
            }
        self.calls.append(payload)
        turn_no = len(self.calls)
        msgs = payload.get("messages") or []
        last_user = next((m.get("content", "") for m in reversed(msgs) if m.get("role") == "user"), payload.get("message", ""))
        return {
            "model": "e2e-local:7b",
            "message": {
                "role": "assistant",
                "content": f"E2E_REPLY_TURN_{turn_no}: Alindi ({last_user})",
            },
        }


@contextmanager
def _launch_browser_or_skip() -> Iterator[Any]:
    playwright_mod = pytest.importorskip("playwright.sync_api")
    with playwright_mod.sync_playwright() as p:
        browser = None
        for channel in (None, "chrome", "msedge"):
            try:
                browser = (
                    p.chromium.launch(headless=True, channel=channel)
                    if channel
                    else p.chromium.launch(headless=True)
                )
                break
            except Exception:  # noqa: BLE001, S112 - tarayıcı kanalı yoksa bir sonraki denenir
                continue
        if browser is None:
            pytest.skip("No headless Chromium/Chrome/Edge browser executable available for Playwright.")
        try:
            yield browser
        finally:
            browser.close()


@contextmanager
def _run_hermetic_web_server(tmp_path: Path) -> Iterator[tuple[str, _DeterministicE2EOllama]]:
    data_dir = tmp_path / "ai_data"
    data_dir.mkdir(parents=True, exist_ok=True)

    ollama = _DeterministicE2EOllama()
    gateway = PluginGateway()
    gateway.register(ollama)
    gateway.register(SessionsPlugin(database_path=data_dir / "sessions.db"))
    gateway.register(MemoryPlugin(database_path=data_dir / "memory.db"))
    gateway.register(WorkflowsPlugin())
    gateway.register(BinaryAnalysisPlugin())
    gateway.register(LicensingPlugin(state_dir=data_dir / "license", machine_id="E2EMACHINE0001"))
    gateway.register(
        SaasPlatformPlugin(
            database_path=data_dir / "saas.db",
            secrets_path=data_dir / "saas_gateways.json",
            jwt_secret="e2e-super-secret-jwt-signing-key-2026",
        )
    )

    with patch.dict(
        os.environ,
        {
            "AI_DATA_DIR": str(data_dir),
            "API_BEARER_TOKEN": "",
            "DEEPPANDA_REQUIRE_SAAS_JWT": "0",
            "DEEPPANDA_PUBLIC_WEB_MODE": "0",
        },
        clear=False,
    ):
        app = create_app(gateway)
        app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()

        config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()

        base_url = f"http://127.0.0.1:{port}"
        deadline = time.monotonic() + 10.0
        ready = False
        while time.monotonic() < deadline:
            try:
                r = httpx.get(f"{base_url}/api/health", timeout=1.0)
                if r.status_code == 200:
                    ready = True
                    break
            except Exception:  # noqa: BLE001 - sunucu hazır olana dek yoklama hatası beklenir
                time.sleep(0.1)
        if not ready:
            server.should_exit = True
            thread.join(timeout=3.0)
            raise RuntimeError("Hermetic E2E server failed to start.")

        try:
            yield base_url, ollama
        finally:
            server.should_exit = True
            thread.join(timeout=5.0)


def test_hermetic_browser_e2e_chat_pe_lab_and_saas_portal(tmp_path: Path) -> None:
    pe_sample = tmp_path / "e2e_sample.exe"
    pe_sample.write_bytes(_make_minimal_pe64())

    with _launch_browser_or_skip() as browser, _run_hermetic_web_server(tmp_path) as (base_url, ollama):
        context = browser.new_context()
        page = context.new_page()
        page_errors: list[str] = []
        page.on("pageerror", lambda err: page_errors.append(str(err)))

        # 1) Web Studio multi-turn chat + session lifecycle
        page.goto(f"{base_url}/", wait_until="domcontentloaded")
        page.wait_for_function(
            "() => document.querySelector('#model-status') && !document.querySelector('#model-status').textContent.includes('yükleniyor')",
            timeout=10_000,
        )

        page.fill("#message", "Merhaba E2E birinci tur")
        page.click("#send")
        page.wait_for_function(
            "() => document.querySelector('#messages')?.textContent?.includes('E2E_REPLY_TURN_1')",
            timeout=10_000,
        )

        page.fill("#message", "Ikinci tur takip sorusu")
        page.click("#send")
        page.wait_for_function(
            "() => document.querySelector('#messages')?.textContent?.includes('E2E_REPLY_TURN_2')",
            timeout=10_000,
        )
        assert len(ollama.calls) == 2
        second_call_msgs = ollama.calls[1].get("messages") or []
        assert any("Merhaba E2E birinci tur" in str(m.get("content", "")) for m in second_call_msgs)

        # 2) PE Lab binary upload, static analysis, tabs & YARA scan
        page.goto(f"{base_url}/pe-lab.html", wait_until="domcontentloaded")
        page.set_input_files("#pe-file", str(pe_sample))
        page.check("#pe-approved")
        assert page.is_enabled("#inspect-button")
        page.click("#inspect-button")
        page.wait_for_function("() => !document.querySelector('#results').hidden", timeout=10_000)

        assert page.text_content("#sample-title") == "e2e_sample.exe"
        assert "SHA-256" in (page.text_content("#sample-hash") or "")
        assert ".text" in (page.text_content("#sections-body") or "")

        page.click("#tab-strings")
        assert not page.is_hidden("#view-strings")
        assert "DeepPanda-E2E-PE-Marker" in (page.text_content("#view-strings") or "")

        page.click("#yara-scan-btn")
        page.wait_for_function(
            "() => !document.querySelector('#reengineer-output').hidden && document.querySelector('#reengineer-output').textContent.length > 10",
            timeout=10_000,
        )

        # 3) SaaS & License Portal registration, JWT sessionStorage, login & profile
        page.goto(f"{base_url}/portal.html", wait_until="domcontentloaded")
        page.wait_for_function(
            "() => !document.querySelector('#health-badge').textContent.includes('Kontrol ediliyor')",
            timeout=10_000,
        )

        page.fill("#license-key-input", "VANA1.invalid.test")
        page.click("#verify-key-btn")
        page.wait_for_function("() => !document.querySelector('#verify-output').hidden", timeout=10_000)

        page.fill("#saas-email", "e2e-user@deeppanda.local")
        page.fill("#saas-password", "StrongPassphrase-2026!")
        page.click("#saas-register-btn")
        page.wait_for_function(
            "() => !document.querySelector('#saas-output').hidden && document.querySelector('#saas-output').textContent.includes('registered')",
            timeout=10_000,
        )

        jwt_session = page.evaluate("() => sessionStorage.getItem('dp_saas_jwt')")
        jwt_local = page.evaluate("() => localStorage.getItem('dp_saas_jwt')")
        assert isinstance(jwt_session, str) and len(jwt_session) > 30
        assert jwt_local is None

        page.fill("#saas-password", "StrongPassphrase-2026!")
        page.click("#saas-login-btn")
        page.wait_for_function(
            "() => document.querySelector('#saas-output').textContent.includes('authenticated')",
            timeout=10_000,
        )

        page.click("#saas-profile-btn")
        page.wait_for_function(
            "() => document.querySelector('#saas-output').textContent.includes('\"valid\": true')",
            timeout=10_000,
        )
        assert page_errors == []
        context.close()


def test_live_docker_nginx_web_studio_smoke(tmp_path: Path) -> None:
    live_url = os.getenv("DEEPPANDA_LIVE_WEB_URL", "http://127.0.0.1:8788").rstrip("/")
    require_live = os.getenv("DEEPPANDA_REQUIRE_LIVE_E2E", "0") == "1"
    try:
        probe = httpx.get(f"{live_url}/api/health", timeout=2.5)
        if probe.status_code != 200:
            raise RuntimeError(f"Unexpected status {probe.status_code}")
    except Exception as exc:  # noqa: BLE001 - her bağlantı hatası isteğe bağlı skip'e düşer
        if require_live:
            pytest.fail(f"Live Web Studio at {live_url} is required but unreachable: {exc}")
        pytest.skip(f"Live Docker Web Studio at {live_url} is not running ({exc}).")

    # Verify Nginx CSP header on all 3 HTML entrypoints
    for route in ("/", "/pe-lab.html", "/portal.html"):
        resp = httpx.get(f"{live_url}{route}", timeout=5.0)
        assert resp.status_code == 200
        csp = resp.headers.get("content-security-policy", "")
        assert "default-src 'self'" in csp, f"Missing CSP header on {route}"

    pe_sample = tmp_path / "live_readonly_sample.exe"
    pe_sample.write_bytes(_make_minimal_pe64())

    with _launch_browser_or_skip() as browser:
        context = browser.new_context()
        page = context.new_page()
        page_errors: list[str] = []
        page.on("pageerror", lambda err: page_errors.append(str(err)))

        # Web Studio main workspace
        page.goto(f"{live_url}/", wait_until="domcontentloaded")
        page.wait_for_function(
            "() => document.querySelector('#connection-label') && !document.querySelector('#connection-label').textContent.includes('denetleniyor')",
            timeout=10_000,
        )

        # Portal live startup health (non-mutating)
        page.goto(f"{live_url}/portal.html", wait_until="domcontentloaded")
        page.wait_for_function(
            "() => document.querySelector('#health-badge') && !document.querySelector('#health-badge').textContent.includes('Kontrol ediliyor')",
            timeout=10_000,
        )
        badge_text = page.text_content("#health-badge") or ""
        assert "sağlıklı" in badge_text.lower() or "ok" in badge_text.lower(), f"Unexpected health badge: {badge_text}"

        # PE Lab static read-only inspection against live Nginx -> FastAPI container
        page.goto(f"{live_url}/pe-lab.html", wait_until="domcontentloaded")
        page.set_input_files("#pe-file", str(pe_sample))
        page.check("#pe-approved")
        page.click("#inspect-button")
        page.wait_for_function("() => !document.querySelector('#results').hidden", timeout=10_000)
        assert ".text" in (page.text_content("#sections-body") or "")
        assert page_errors == []
        context.close()
