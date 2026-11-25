from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from app.main import create_app
from app.plugins.cloud_providers import CloudProvidersPlugin
from app.plugins.gateway import PluginGateway
from app.plugins.notifications import NotificationsPlugin
from app.plugins.saas_platform import SaasPlatformPlugin
from app.plugins.sessions import SessionsPlugin
from app.plugins.windows_watchdog import WindowsWatchdogPlugin
from app.plugins.workflows import WorkflowsPlugin
from fastapi.testclient import TestClient

from tools.install_tracer import (
    _check_registry_key_safety,
    cmd_clean,
    cmd_preview_clean,
)


class _SseByteStream(httpx.AsyncByteStream):
    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = chunks

    async def __aiter__(self):
        for chunk in self._chunks:
            yield chunk


class CloudSseSaasRegistryWatchdogTests(unittest.TestCase):
    def test_cloud_sse_token_streaming_openai_and_anthropic(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)

            def handler(request: httpx.Request) -> httpx.Response:
                url = str(request.url)
                if "anthropic" in url:
                    sse = [
                        b'data: {"type":"message_start","message":{"model":"claude-sonnet-4-6"}}\n\n',
                        b'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"Merhaba "}}\n\n',
                        b'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"Claude SSE!"}}\n\n',
                        b'data: {"type":"message_delta","delta":{"stop_reason":"end_turn"}}\n\n',
                    ]
                    return httpx.Response(
                        200,
                        headers={"content-type": "text/event-stream"},
                        stream=_SseByteStream(sse),
                    )
                sse_oai = [
                    b'data: {"model":"gemini-2.5-flash","choices":[{"delta":{"content":"Canl\\u0131 "}}]}\n\n',
                    b'data: {"model":"gemini-2.5-flash","choices":[{"delta":{"content":"Gemini ak\\u0131\\u015f\\u0131!"}}]}\n\n',
                    b"data: [DONE]\n\n",
                ]
                return httpx.Response(
                    200,
                    headers={"content-type": "text/event-stream"},
                    stream=_SseByteStream(sse_oai),
                )

            gw = PluginGateway()
            cloud = CloudProvidersPlugin(
                store_path=tmp_path / "cloud.json",
                transport=httpx.MockTransport(handler),
            )
            asyncio.run(cloud.invoke("save_key", {"provider": "gemini", "api_key": "AIzaSyTestKey1234567890"}))
            asyncio.run(cloud.invoke("save_key", {"provider": "anthropic", "api_key": "sk-ant-testkey123456789"}))
            gw.register(cloud)
            gw.register(WorkflowsPlugin())
            gw.register(SessionsPlugin(database_path=tmp_path / "sessions.db"))

            app = create_app(gw)
            client = TestClient(app)

            # Stream Gemini SSE -> NDJSON token frames
            with client.stream(
                "POST", "/api/chat/stream", json={"message": "Selam", "model": "cloud:gemini"}
            ) as resp:
                self.assertEqual(resp.status_code, 200)
                events = [json.loads(line) for line in resp.iter_lines() if line]
            tokens = [e["content"] for e in events if e["type"] == "token"]
            self.assertEqual(tokens, ["Canlı ", "Gemini akışı!"])
            final = next(e["result"] for e in events if e["type"] == "result")
            self.assertEqual(final["message"]["content"], "Canlı Gemini akışı!")

            # Stream Anthropic SSE -> NDJSON token frames
            with client.stream(
                "POST", "/api/chat/stream", json={"message": "Selam", "model": "cloud:anthropic"}
            ) as resp2:
                self.assertEqual(resp2.status_code, 200)
                events2 = [json.loads(line) for line in resp2.iter_lines() if line]
            tokens2 = [e["content"] for e in events2 if e["type"] == "token"]
            self.assertEqual(tokens2, ["Merhaba ", "Claude SSE!"])

    def test_cloud_tool_planning_and_task_draft_without_ollama(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            call_index = 0

            def handler(_request: httpx.Request) -> httpx.Response:
                nonlocal call_index
                call_index += 1
                if call_index == 1:
                    payload = {
                        "model": "gemini-2.5-flash",
                        "choices": [
                            {
                                "message": {
                                    "content": '```json\n{"tool":"system.status","arguments":{},"reason":"Check API readiness."}\n```'
                                },
                                "finish_reason": "stop",
                            }
                        ],
                    }
                else:
                    payload = {
                        "model": "gemini-2.5-flash",
                        "choices": [
                            {
                                "message": {
                                    "content": '{"steps":["Mevcut stok şemasını doğrula","Birim testlerini çalıştır"]}'
                                },
                                "finish_reason": "stop",
                            }
                        ],
                    }
                return httpx.Response(200, json=payload)

            gw = PluginGateway()
            cloud = CloudProvidersPlugin(
                store_path=tmp_path / "cloud.json",
                transport=httpx.MockTransport(handler),
            )
            asyncio.run(cloud.invoke("save_key", {"provider": "gemini", "api_key": "AIzaSyTestKey1234567890"}))
            gw.register(cloud)
            gw.register(WorkflowsPlugin())
            gw.register(SessionsPlugin(database_path=tmp_path / "sessions.db"))
            # Intentionally NO OllamaPlugin registered -> proves 100% Ollama-less planning & drafting!
            client = TestClient(create_app(gw))

            # Without cloud_planning_approved=True, cloud model is still rejected with 422
            rejected = client.post(
                "/api/chat/tool-plan",
                json={"message": "check status", "model": "cloud:gemini", "tools": []},
            )
            self.assertEqual(rejected.status_code, 422)

            # With cloud_planning_approved=True, plans cleanly via Gemini even with Ollama absent!
            planned = client.post(
                "/api/chat/tool-plan",
                json={
                    "message": "check status",
                    "model": "cloud:gemini",
                    "cloud_planning_approved": True,
                    "tools": [
                        {
                            "name": "system.status",
                            "description": "Read status",
                            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
                        }
                    ],
                },
            )
            self.assertEqual(planned.status_code, 200)
            self.assertEqual(planned.json()["tool"], "system.status")

            # Auto-fallback to configured cloud in /api/tasks/draft when Ollama is absent and cloud_planning_approved=True
            drafted = client.post(
                "/api/tasks/draft",
                json={"request": "Stok modülünü doğrula", "cloud_planning_approved": True},
            )
            self.assertEqual(drafted.status_code, 200)
            self.assertEqual(len(drafted.json()["steps"]), 2)

    def test_saas_jwt_tenant_isolation_middleware_and_payment_webhooks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            with patch.dict(
                os.environ,
                {
                    "AI_DATA_DIR": str(tmp_path),
                    "DEEPPANDA_REQUIRE_JWT": "1",
                    "DEEPPANDA_JWT_SECRET": "super-secret-jwt-test-key-minimum-32-chars!!",
                },
            ):
                app = create_app()
                client = TestClient(app)

                # Unauthenticated call to protected endpoint returns 401
                unauth = client.post("/api/plugins/memory/actions/taxonomy", json={"payload": {}})
                self.assertEqual(unauth.status_code, 401)

                # Exempt registration endpoint works without JWT
                u1 = client.post(
                    "/api/plugins/saas_platform/actions/register_user",
                    json={"payload": {"email": "alice@example.com", "password": "AliceStrongPassword123!"}},
                ).json()
                u2 = client.post(
                    "/api/plugins/saas_platform/actions/register_user",
                    json={"payload": {"email": "bob@example.com", "password": "BobStrongPassword123!"}},
                ).json()
                t1, t2 = u1["access_token"], u2["access_token"]

                # Authenticated request succeeds with Bearer JWT
                ok_tax = client.post(
                    "/api/plugins/memory/actions/taxonomy",
                    headers={"Authorization": f"Bearer {t1}"},
                    json={"payload": {}},
                )
                self.assertEqual(ok_tax.status_code, 200)

                # Strict user_id tenant isolation
                saas: SaasPlatformPlugin = app.state.plugin_gateway._plugins["saas_platform"]
                asyncio.run(
                    saas.invoke(
                        "tenant_save_note",
                        {"access_token": t1, "title": "Alice Secret", "content": "Only Alice sees this"},
                    )
                )
                bob_notes = asyncio.run(saas.invoke("tenant_list_notes", {"access_token": t2}))
                self.assertEqual(bob_notes["notes"], [])
                alice_notes = asyncio.run(saas.invoke("tenant_list_notes", {"access_token": t1}))
                self.assertEqual(len(alice_notes["notes"]), 1)

                # Configure Paddle & Lemon Squeezy webhook secrets and upgrade Alice to Pro
                asyncio.run(
                    saas.invoke(
                        "configure_payment_provider",
                        {"approved": True, "provider": "paddle", "webhook_secret": "paddle-wh-secret-999"},
                    )
                )
                paddle_body = json.dumps(
                    {"event_id": "evt_paddle_101", "customer_email": "alice@example.com", "plan": "pro"}
                )
                ts = "1700000000"
                h1 = hmac.new(
                    b"paddle-wh-secret-999", f"{ts}:{paddle_body}".encode(), hashlib.sha256
                ).hexdigest()
                wh_resp = client.post(
                    "/api/webhooks/payment/paddle",
                    content=paddle_body.encode("utf-8"),
                    headers={"paddle-signature": f"ts={ts};h1={h1}"},
                )
                self.assertEqual(wh_resp.status_code, 200)
                self.assertEqual(wh_resp.json()["activated_plan"], "pro")
                self.assertEqual(wh_resp.json()["monthly_quota"], 20_000)

                # Duplicate webhook event is idempotent
                wh_dup = client.post(
                    "/api/webhooks/payment/paddle",
                    content=paddle_body.encode("utf-8"),
                    headers={"paddle-signature": f"ts={ts};h1={h1}"},
                )
                self.assertTrue(wh_dup.json()["duplicate"])

    def test_install_tracer_registry_safety_and_backup_rollback(self) -> None:
        self.assertFalse(_check_registry_key_safety(r"HKLM\Software\Vendor\App").allowed)
        self.assertFalse(_check_registry_key_safety(r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run").allowed)
        self.assertFalse(_check_registry_key_safety(r"HKCU\Software").allowed)
        self.assertTrue(_check_registry_key_safety(r"HKCU\Software\DeepPandaTracerUnitTest\Sub").allowed)

        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / "state"
            work_root = Path(tmp) / "work"
            work_root.mkdir(parents=True)
            diffs_dir = state_dir / "diffs"
            diffs_dir.mkdir(parents=True)

            test_subkey = r"Software\DeepPandaTracerUnitTest_9981"
            full_reg_key = f"HKCU\\{test_subkey}"
            if os.name == "nt":
                import winreg

                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, test_subkey) as k:
                    winreg.SetValueEx(k, "Marker", 0, winreg.REG_SZ, "temp-val")

            try:
                fake_diff = {
                    "diff_id": "diff-reg-test",
                    "roots": [str(work_root)],
                    "added_files": [],
                    "added_dirs": [],
                    "registry": {
                        "added": {
                            full_reg_key: {"Marker": "1:'temp-val'"},
                            r"HKLM\Software\BlockedKey": {"Evil": "1:'no'"},
                        }
                    },
                }
                (diffs_dir / "diff-reg-test.json").write_text(json.dumps(fake_diff), encoding="utf-8")

                preview = cmd_preview_clean(
                    diff_ref="diff-reg-test",
                    include_registry=True,
                    state_dir=state_dir,
                )
                self.assertFalse(preview["mutated"])
                self.assertEqual(preview["summary"]["eligible_registry_keys"], 1)
                self.assertEqual(preview["summary"]["blocked_targets"], 1)

                cleaned = cmd_clean(plan_id=preview["plan_id"], approved=True, state_dir=state_dir)
                self.assertIsNotNone(cleaned["registry_backup_path"])
                self.assertTrue(Path(cleaned["registry_backup_path"]).is_file())
                if os.name == "nt":
                    self.assertEqual(cleaned["summary"]["removed_registry_values"], 1)
                    self.assertEqual(cleaned["summary"]["removed_registry_keys"], 1)
            finally:
                if os.name == "nt":
                    import winreg

                    try:
                        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, test_subkey)
                    except OSError:
                        pass

    def test_windows_watchdog_active_poller_and_daemon_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            gw = PluginGateway()
            notif = NotificationsPlugin(database_path=tmp_path / "notif.db", config_path=tmp_path / "ch.json")
            gw.register(notif)

            spawned: list[str] = []
            wd = WindowsWatchdogPlugin(
                gateway=gw,
                state_dir=tmp_path / "wd",
                spawner=lambda cmd, _cwd: spawned.append(cmd),
                process_lister=lambda: {"explorer", "python"},
            )
            gw.register(wd)

            asyncio.run(wd.invoke("watch_process", {"name": "python", "command": "python.exe"}))
            asyncio.run(wd.invoke("watch_process", {"name": "worker_bot", "command": "worker_bot.exe --serve"}))

            poll = asyncio.run(wd.invoke("poll_once", {"approved": True, "auto_restart": True}))
            self.assertEqual(poll["alive"], ["python"])
            self.assertEqual(len(poll["missing"]), 1)
            self.assertEqual(poll["missing"][0]["name"], "worker_bot")
            self.assertTrue(poll["missing"][0]["restarted"])
            self.assertEqual(spawned, ["worker_bot.exe --serve"])

            # Start & cleanly drain background daemon
            async def run_daemon_cycle() -> dict[str, object]:
                st_on = await wd.invoke(
                    "configure_daemon",
                    {"approved": True, "enabled": True, "interval_seconds": 10, "auto_restart": False},
                )
                self.assertTrue(st_on["daemon_enabled"])
                await wd.drain_workers()
                return await wd.invoke("status", {})

            st_off = asyncio.run(run_daemon_cycle())
            self.assertFalse(st_off["daemon_enabled"])

    def test_full_tenant_isolation_across_sessions_tasks_and_jobs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            with patch.dict(
                os.environ,
                {
                    "AI_DATA_DIR": str(tmp_path),
                    "DEEPPANDA_REQUIRE_JWT": "1",
                    "DEEPPANDA_JWT_SECRET": "tenant-isolation-secret-key-at-least-32-chars!!",
                },
            ):
                client = TestClient(create_app())
                t_alice = client.post(
                    "/api/plugins/saas_platform/actions/register_user",
                    json={"payload": {"email": "alice2@example.com", "password": "AliceStrongPassword123!"}},
                ).json()["access_token"]
                t_bob = client.post(
                    "/api/plugins/saas_platform/actions/register_user",
                    json={"payload": {"email": "bob2@example.com", "password": "BobStrongPassword123!"}},
                ).json()["access_token"]
                h_alice = {"Authorization": f"Bearer {t_alice}"}
                h_bob = {"Authorization": f"Bearer {t_bob}"}

                # Alice creates a chat session, a task, and a job
                sess_a = client.post("/api/chat/sessions", headers=h_alice, json={"title": "Alice Private Chat"}).json()
                task_a = client.post(
                    "/api/plugins/tasks/actions/create",
                    headers=h_alice,
                    json={"payload": {"request": "Alice task", "steps": ["Step 1"]}},
                ).json()
                job_a = client.post(
                    "/api/plugins/jobs/actions/create",
                    headers=h_alice,
                    json={"payload": {"approved": True, "kind": "eval_test", "input": {"k": "v"}}},
                ).json()

                # Bob sees 0 sessions, 0 tasks, 0 jobs and gets 404 trying to inspect Alice's task or job
                bob_sessions = client.get("/api/chat/sessions", headers=h_bob).json()["sessions"]
                bob_tasks = client.post("/api/plugins/tasks/actions/list", headers=h_bob, json={"payload": {}}).json()["tasks"]
                bob_jobs = client.post("/api/plugins/jobs/actions/list", headers=h_bob, json={"payload": {}}).json()["jobs"]
                self.assertEqual(bob_sessions, [])
                self.assertEqual(bob_tasks, [])
                self.assertEqual(bob_jobs, [])

                bob_steal_task = client.post(
                    "/api/plugins/tasks/actions/get",
                    headers=h_bob,
                    json={"payload": {"task_id": task_a["task_id"]}},
                )
                bob_steal_job = client.post(
                    "/api/plugins/jobs/actions/get",
                    headers=h_bob,
                    json={"payload": {"job_id": job_a["job_id"]}},
                )
                bob_del_sess = client.request(
                    "DELETE",
                    f"/api/chat/sessions/{sess_a['session_id']}",
                    headers=h_bob,
                    json={"approved": True},
                )
                self.assertEqual(bob_steal_task.status_code, 404)
                self.assertEqual(bob_steal_job.status_code, 404)
                self.assertFalse(bob_del_sess.json()["deleted"])

                # Alice sees her own session, task, and job
                self.assertEqual(len(client.get("/api/chat/sessions", headers=h_alice).json()["sessions"]), 1)
                self.assertEqual(
                    len(client.post("/api/plugins/tasks/actions/list", headers=h_alice, json={"payload": {}}).json()["tasks"]),
                    1,
                )
                self.assertEqual(
                    len(client.post("/api/plugins/jobs/actions/list", headers=h_alice, json={"payload": {}}).json()["jobs"]),
                    1,
                )

    def test_venture_factory_exe_builder_and_qt_alerts_badge(self) -> None:
        from app.plugins.venture_factory import (
            VentureApprovalRequired,
            VentureFactoryPlugin,
        )

        with tempfile.TemporaryDirectory() as tmp:
            vf = VentureFactoryPlugin(
                ventures_dir=Path(tmp) / "ventures",
                exe_builder=lambda _src, out_exe: out_exe.write_bytes(b"MZ_FAKE_PE_BINARY"),
            )
            asyncio.run(vf.invoke("create_venture", {"approved": True, "name": "invoice_pro", "price_try": 499}))
            with self.assertRaises(VentureApprovalRequired):
                asyncio.run(vf.invoke("build_venture_exe", {"name": "invoice_pro"}))
            built = asyncio.run(vf.invoke("build_venture_exe", {"approved": True, "name": "invoice_pro"}))
            self.assertEqual(built["status"], "exe_built")
            self.assertTrue(Path(built["exe_file"]).is_file())
            self.assertTrue(Path(built["sha256_file"]).is_file())
            self.assertEqual(built["size_bytes"], len(b"MZ_FAKE_PE_BINARY"))


if __name__ == "__main__":
    unittest.main()
