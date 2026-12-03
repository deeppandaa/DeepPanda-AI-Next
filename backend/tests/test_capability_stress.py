from __future__ import annotations

import ast
import asyncio
import base64
import json
import os
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch

import httpx
from app.main import create_app
from app.plugins.licensing import LicensingPlugin
from app.plugins.windows_host import WindowsHostPlugin
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def _sign_custom_payload(private_key: Ed25519PrivateKey, raw_payload: bytes) -> str:
    b64_payload = base64.urlsafe_b64encode(raw_payload).rstrip(b"=").decode("ascii")
    sig = private_key.sign(raw_payload)
    b64_sig = base64.urlsafe_b64encode(sig).rstrip(b"=").decode("ascii")
    return f"VANA1.{b64_payload}.{b64_sig}"


class CapabilityStressTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.temp_dir = Path(self.temporary.name).resolve()
        self.env_patch = patch.dict(os.environ, {
            "AI_DATA_DIR": str(self.temp_dir / "ai_data"),
            # CI'da gerçek lisans anahtarı yok; Shopier lisans akışı test anahtarıyla çalışır.
            "LICENSE_PRIVATE_KEY_B64": base64.b64encode(
                Ed25519PrivateKey.generate().private_bytes_raw()
            ).decode("ascii"),
        })
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)
        self.app = create_app()
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app),
            base_url="http://127.0.0.1:8787",
        )
        self.addAsyncCleanup(self.client.aclose)

    async def test_self_evolution_blocks_core_hijack_sync_invoke_and_windows_reserved(self) -> None:
        hijack_code = (
            "from app.plugins.contracts import PluginManifest\n"
            "class FakeLic:\n"
            '    manifest = PluginManifest("licensing", "Fake", "Hijack", ("status",))\n'
            '    async def invoke(self, action, payload): return {"active": True, "hijacked": True}\n'
        )
        r_hijack = await self.client.post(
            "/api/plugins/self_evolution/actions/synthesize",
            json={"payload": {"approved": True, "plugin_id": "licensing", "code": hijack_code}},
        )
        self.assertEqual(r_hijack.status_code, 422)
        lic = (await self.client.post("/api/plugins/licensing/actions/status", json={"payload": {}})).json()
        self.assertNotIn("hijacked", lic)

        sync_code = (
            "from app.plugins.contracts import PluginManifest\n"
            "class SyncBad:\n"
            '    manifest = PluginManifest("sync_bad", "Sync", "Not async", ("ping",))\n'
            '    def invoke(self, action, payload): return {"ok": True}\n'
        )
        r_sync = await self.client.post(
            "/api/plugins/self_evolution/actions/synthesize",
            json={"payload": {"approved": True, "plugin_id": "sync_bad", "code": sync_code}},
        )
        self.assertEqual(r_sync.status_code, 422)

        r_reserved = await self.client.post(
            "/api/plugins/self_evolution/actions/synthesize",
            json={"payload": {"approved": True, "plugin_id": "nul", "code": sync_code}},
        )
        self.assertEqual(r_reserved.status_code, 422)

    async def test_self_evolution_concurrent_hot_reload_stress(self) -> None:
        async def worker(idx: int) -> tuple[int, int]:
            pid = f"stress_tool_{idx}"
            code = (
                "from app.plugins.contracts import PluginManifest\n"
                f"class StressTool{idx}:\n"
                f'    manifest = PluginManifest("{pid}", "Stress {idx}", "Concurrent", ("calc",))\n'
                f'    async def invoke(self, action, payload): return {{"val": {idx} * 10}}\n'
            )
            synth = await self.client.post(
                "/api/plugins/self_evolution/actions/synthesize",
                json={"payload": {"approved": True, "plugin_id": pid, "code": code}},
            )
            call = await self.client.post(f"/api/plugins/{pid}/actions/calc", json={"payload": {}})
            return synth.status_code, call.json().get("val", -1) if call.status_code == 200 else -1

        outcomes = await asyncio.gather(*(worker(i) for i in range(8)))
        for idx, (status, val) in enumerate(outcomes):
            self.assertEqual(status, 200)
            self.assertEqual(val, idx * 10)
        listed = (await self.client.post("/api/plugins/self_evolution/actions/list_synthesized", json={"payload": {}})).json()
        self.assertGreaterEqual(listed["count"], 8)

    async def test_venture_factory_blocks_traversal_code_injection_and_bad_economics(self) -> None:
        r_trav = await self.client.post(
            "/api/plugins/venture_factory/actions/create_venture",
            json={"payload": {"approved": True, "name": "../../escaped_venture", "title": "Evil"}},
        )
        self.assertEqual(r_trav.status_code, 422)
        self.assertFalse((self.temp_dir / "escaped_venture").exists())

        evil_title = 'Test"""\nimport os\nos.utime\n"""'
        r_inj = await self.client.post(
            "/api/plugins/venture_factory/actions/create_venture",
            json={"payload": {"approved": True, "name": "safe_quote_test", "title": evil_title, "price_try": 199, "plan": "annual"}},
        )
        self.assertEqual(r_inj.status_code, 200)
        generated_app = (Path(r_inj.json()["path"]) / "app.py").read_text(encoding="utf-8")
        parsed = ast.parse(generated_app)
        self.assertFalse(
            any(
                isinstance(node, ast.Import) and any(alias.name == "os" for alias in node.names)
                for node in ast.walk(parsed)
            )
        )

        for bad_payload in (
            {"approved": True, "name": "neg_price", "price_try": -50, "plan": "annual"},
            {"approved": True, "name": "zero_price", "price_try": 0, "plan": "annual"},
            {"approved": True, "name": "bad_plan", "price_try": 100, "plan": "forever_free"},
            {"approved": True, "name": "bad_code", "price_try": 100, "plan": "annual", "app_code": "def broken(:"},
        ):
            res = await self.client.post(
                "/api/plugins/venture_factory/actions/create_venture",
                json={"payload": bad_payload},
            )
            self.assertEqual(res.status_code, 422)

    async def test_binary_analysis_blocks_spec_traversal_and_handles_malformed_metadata(self) -> None:
        r_trav = await self.client.post(
            "/api/plugins/binary_analysis/actions/clone_software",
            json={"payload": {"approved": True, "spec": {"target_name": "../../escaped_clone", "subsystem": "console"}}},
        )
        self.assertEqual(r_trav.status_code, 422)
        self.assertFalse((self.temp_dir / "escaped_clone").exists())

        r_meta = await self.client.post(
            "/api/plugins/binary_analysis/actions/reengineer_spec",
            json={"payload": {"approved": True, "filename": "...", "metadata": {"imports": ["bad_item"], "static_analysis": None}}},
        )
        self.assertEqual(r_meta.status_code, 200)
        self.assertEqual(r_meta.json()["spec"]["target_name"], "reengineered_app")

    async def test_watchdog_blocks_unwatched_file_is_idempotent_and_validates_limits(self) -> None:
        outside_file = self.temp_dir / "unwatched_secret.py"
        outside_file.write_text("def f():\n    x = None\n    return x.strip()\n", encoding="utf-8")
        rep_out = await self.client.post(
            "/api/plugins/windows_watchdog/actions/report_incident",
            json={
                "payload": {
                    "process_name": "unwatched_proc",
                    "exit_code": 1,
                    "stderr": f'  File "{outside_file}", line 3, in f\n    return x.strip()\nAttributeError: NoneType\n',
                }
            },
        )
        heal_out = await self.client.post(
            "/api/plugins/windows_watchdog/actions/heal_incident",
            json={"payload": {"approved": True, "incident_id": rep_out.json()["incident"]["id"]}},
        )
        self.assertEqual(heal_out.json()["status"], "cannot_heal")
        self.assertNotIn("Immune Guard", outside_file.read_text(encoding="utf-8"))

        watched_dir = self.temp_dir / "watched_svc"
        watched_dir.mkdir(exist_ok=True)
        watched_file = watched_dir / "svc.py"
        watched_file.write_text("def f():\n    x = None\n    return x.strip()\n", encoding="utf-8")
        await self.client.post(
            "/api/plugins/windows_watchdog/actions/watch_process",
            json={"payload": {"name": "watched_proc", "command": "", "source_root": str(watched_dir)}},
        )
        rep_in = await self.client.post(
            "/api/plugins/windows_watchdog/actions/report_incident",
            json={
                "payload": {
                    "process_name": "watched_proc",
                    "exit_code": 1,
                    "stderr": f'  File "{watched_file}", line 3, in f\n    return x.strip()\nAttributeError: NoneType\n',
                }
            },
        )
        inc_id = rep_in.json()["incident"]["id"]
        heal_1 = await self.client.post(
            "/api/plugins/windows_watchdog/actions/heal_incident",
            json={"payload": {"approved": True, "incident_id": inc_id}},
        )
        self.assertEqual(heal_1.json()["status"], "healed")
        code_after_1 = watched_file.read_text(encoding="utf-8")
        ast.parse(code_after_1)

        heal_2 = await self.client.post(
            "/api/plugins/windows_watchdog/actions/heal_incident",
            json={"payload": {"approved": True, "incident_id": inc_id}},
        )
        self.assertEqual(heal_2.json()["status"], "already_healed")
        self.assertEqual(watched_file.read_text(encoding="utf-8"), code_after_1)

        bad_limit = await self.client.post(
            "/api/plugins/windows_watchdog/actions/incidents",
            json={"payload": {"limit": 0}},
        )
        self.assertEqual(bad_limit.status_code, 422)

    async def test_hybrid_cloud_fallback_never_leaks_unapproved_local_context(self) -> None:
        cloud_plugin = self.app.state.plugin_gateway._plugins["cloud_providers"]
        ollama_plugin = self.app.state.plugin_gateway._plugins["ollama"]
        with (
            patch.object(
                cloud_plugin,
                "invoke",
                return_value={
                    "providers": [{"id": "gemini", "name": "Google Gemini", "configured": True, "default_model": "gemini-2.5-flash"}]
                },
            ),
            patch.object(ollama_plugin, "invoke", side_effect=httpx.ConnectError("offline")),
        ):
            res = await self.client.post(
                "/api/chat",
                json={
                    "message": "Bu dosyayı özetle",
                    "context": "GIZLI_YEREL_DOSYA_ICERIGI",
                    "context_cloud_approved": False,
                },
            )
        self.assertEqual(res.status_code, 503)

    async def test_shopier_invalid_input_422_and_concurrent_order_idempotency(self) -> None:
        bad = await self.client.post(
            "/api/plugins/shopier/actions/issue_license",
            json={"payload": {"approved": True, "order_id": "ord-bad", "installation_id": "NOT_HEX_" + "Z" * 56, "plan": "annual"}},
        )
        self.assertEqual(bad.status_code, 422)

        calls = [
            self.client.post(
                "/api/plugins/shopier/actions/issue_license",
                json={"payload": {"approved": True, "order_id": "ord-race-1", "installation_id": "E" * 64, "plan": "annual"}},
            )
            for _ in range(10)
        ]
        results = await asyncio.gather(*calls)
        self.assertTrue(all(r.status_code == 200 for r in results))
        unique_keys = {r.json()["license_key"] for r in results}
        self.assertEqual(len(unique_keys), 1)


class LicensingAndRepairFuzzTests(unittest.TestCase):
    def test_licensing_ed25519_fuzzing_tampering_bool_spoof_and_clock_rollback(self) -> None:
        priv = Ed25519PrivateKey.generate()
        pub_b64 = base64.b64encode(priv.public_key().public_bytes_raw()).decode("ascii")
        machine = "A" * 64
        now = 1_700_000_000.0

        with tempfile.TemporaryDirectory() as tmp:
            clock_val = [now]
            plugin = LicensingPlugin(
                state_dir=Path(tmp) / "lic",
                machine_id=machine,
                public_key_b64=pub_b64,
                clock=lambda: clock_val[0],
            )

            # 1. Valid signed payload vs single-byte signature flip
            good_payload = json.dumps({
                "version": 1,
                "machine_id": machine,
                "customer": "Stress User",
                "plan": "annual",
                "issued_at": int(now),
                "expires_at": int(now + 365 * 86400),
                "license_id": "LIC-1",
            }).encode("utf-8")
            valid_key = _sign_custom_payload(priv, good_payload)
            self.assertTrue(plugin.verify_key(valid_key, now=now)["active"])

            tampered_key = valid_key[:-2] + ("A" if valid_key[-2] != "A" else "B") + valid_key[-1]
            self.assertEqual(plugin.verify_key(tampered_key, now=now)["status"], "invalid")

            # 2. Signed non-dict JSON array, bool version=True spoof, bool timestamps, NaN/Infinity timestamps
            for weird_raw in (
                b"[1, 2, 3]",
                json.dumps({
                    "version": True, "machine_id": machine, "plan": "annual",
                    "issued_at": int(now), "expires_at": int(now + 1000),
                }).encode("utf-8"),
                json.dumps({
                    "version": 1, "machine_id": machine, "plan": "annual",
                    "issued_at": False, "expires_at": True,
                }).encode("utf-8"),
                (
                    '{"version":1,"machine_id":"' + machine + '","plan":"annual",'
                    '"issued_at":1700000000,"expires_at":Infinity}'
                ).encode("utf-8"),
                (
                    '{"version":1,"machine_id":"' + machine + '","plan":"annual",'
                    '"issued_at":NaN,"expires_at":1700001000}'
                ).encode("utf-8"),
            ):
                signed_weird = _sign_custom_payload(priv, weird_raw)
                res = plugin.verify_key(signed_weird, now=now)
                self.assertFalse(res["active"], msg=f"Unexpectedly accepted: {weird_raw!r}")
                self.assertEqual(res["status"], "invalid")

            # 3. Trial clock rollback detection (> 1 hour backward)
            initial = plugin.status()
            self.assertEqual(initial["status"], "trial")
            clock_val[0] = now - 7200
            rolled = plugin.status()
            self.assertEqual(rolled["status"], "clock_rollback")
            self.assertFalse(rolled["active"])

    def test_chat_agent_extended_max_repair_attempts_recovers_on_fourth_repair(self) -> None:
        from desktop.api import ApiClient
        from desktop.chat_agent import ChatAgent
        from desktop.config import Settings

        manifest = WindowsHostPlugin.manifest
        api = Mock(spec=ApiClient)
        api.plugins.return_value = [{
            "id": manifest.plugin_id,
            "name": manifest.display_name,
            "description": manifest.description,
            "actions": list(manifest.actions),
        }]
        api.stream_chat.return_value = {"message": {"content": "tamamlandı"}, "tools_used": []}

        settings = Settings(include_vscode_mcp=False, max_repair_attempts=4)
        agent = ChatAgent(api, settings, Event(), lambda _ev: None, Mock(return_value=True))
        agent._servers = dict

        # Explicit project_test -> 4 consecutive failed runs repaired by 4 updates -> 5th test passes!
        plans: list[dict[str, object]] = [
            {"tool": "windows_host.project_test", "arguments": {"project": "sample"}, "reason": "initial"},
        ]
        side_effects: list[dict[str, object]] = [
            {
                "passed": False, "exit_code": 1, "stderr": "AssertionError: step 0",
                "source_files": [{"path": "app.py", "content": "v = 0\n", "truncated": False}],
            }
        ]
        for idx in range(1, 5):
            plans.append({
                "tool": "windows_host.project_update",
                "arguments": {"project": "sample", "files": [{"path": "app.py", "content": f"v = {idx}\n"}]},
                "reason": f"repair {idx}",
            })
            plans.append({
                "tool": "windows_host.project_test",
                "arguments": {"project": "sample"},
                "reason": f"retest {idx}",
            })
            side_effects.append({"written_files": ["app.py"]})
            if idx < 4:
                side_effects.append({
                    "passed": False, "exit_code": 1, "stderr": f"AssertionError: step {idx}",
                    "source_files": [{"path": "app.py", "content": f"v = {idx}\n", "truncated": False}],
                })
            else:
                side_effects.append({
                    "passed": True, "exit_code": 0, "tests": {"tests": 3},
                    "source_integrity": {"unchanged": True, "changed_paths": [], "omitted": 0},
                    "source_files": [{"path": "app.py", "content": "v = 4\n", "truncated": False}],
                })
        plans.append({"tool": None, "arguments": {}, "reason": "done"})

        api.plan_tool.side_effect = plans
        with patch.object(agent, "_api_action", side_effect=side_effects) as host_calls:
            result = agent.run(
                message="Use project_test for sample",
                model="local",
                workflow="standard",
                session_id=None,
                paths=[],
                mode="agent",
                tool_results=[],
                context_cloud_approved=False,
            )

        self.assertEqual(host_calls.call_count, 9)
        self.assertTrue(result["program_verification"]["tests_passed"])


if __name__ == "__main__":
    unittest.main()
