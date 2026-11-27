from __future__ import annotations

import base64
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from app.main import create_app
from app.plugins.saas_platform import SaasPlatformPlugin
from fastapi.testclient import TestClient


class MultiTenantIdorAndRbacSecurityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.data_dir = Path(self.temporary.name) / "data"
        self.data_dir.mkdir(parents=True)

    def test_mass_assignment_rejected_on_public_registration(self) -> None:
        saas = SaasPlatformPlugin(database_path=self.data_dir / "saas.db", jwt_secret="S" * 32)
        for forbidden_field, val in (("role", "admin"), ("plan", "enterprise"), ("monthly_quota", 999999)):
            with self.subTest(field=forbidden_field), self.assertRaisesRegex(ValueError, "mass assignment"):
                saas._register_user(
                    {
                        "email": f"attacker-{forbidden_field}@example.com",
                        "password": "StrongPassword123!",
                        forbidden_field: val,
                    }
                )

    def test_concurrent_quota_consumption_never_overshoots_limit(self) -> None:
        saas = SaasPlatformPlugin(database_path=self.data_dir / "saas.db", jwt_secret="S" * 32)
        reg = saas._register_user({"email": "race@example.com", "password": "StrongPassword123!"})
        token = reg["access_token"]
        # Free plan has 250 quota; fire 10 parallel requests each consuming 50 units -> at most 5 can succeed!
        with ThreadPoolExecutor(max_workers=10) as pool:
            outcomes = list(
                pool.map(
                    lambda _: saas._consume_user_quota({"access_token": token, "units": 50}),
                    range(10),
                )
            )
        allowed_count = sum(1 for item in outcomes if item["allowed"] is True)
        self.assertEqual(allowed_count, 5)
        verified = saas._verify_token({"access_token": token})
        self.assertEqual(verified["used_quota"], 250)
        self.assertEqual(verified["remaining_quota"], 0)

    def test_idor_row_isolation_and_server_side_rbac_across_documents_sessions_tasks_and_admin_plugins(self) -> None:
        env = {
            "AI_DATA_DIR": str(self.data_dir),
            "DEEPPANDA_REQUIRE_JWT": "true",
            "DEEPPANDA_JWT_SECRET": "T" * 36,
        }
        with patch.dict(os.environ, env, clear=False):
            app = create_app()
            client = TestClient(app)

            # Register Alice (member) and Bob (member)
            alice = client.post(
                "/api/plugins/saas_platform/actions/register_user",
                json={"payload": {"email": "alice@example.com", "password": "AlicePassword123!"}},
            ).json()
            bob = client.post(
                "/api/plugins/saas_platform/actions/register_user",
                json={"payload": {"email": "bob@example.com", "password": "BobPassword123!"}},
            ).json()
            alice_h = {"Authorization": f"Bearer {alice['access_token']}"}
            bob_h = {"Authorization": f"Bearer {bob['access_token']}"}

            # 1. IDOR test on Documents: Alice uploads secret.txt; Bob cannot list, search, preview, download, or delete it!
            raw_b64 = base64.b64encode(b"Alice gizli finansal sozlesme verisi").decode("ascii")
            doc_resp = client.post(
                "/api/plugins/documents/actions/ingest",
                headers=alice_h,
                json={"payload": {"approved": True, "filename": "secret.txt", "content_base64": raw_b64}},
            )
            self.assertEqual(doc_resp.status_code, 200)
            doc_id = doc_resp.json()["document_id"]

            bob_list = client.post("/api/plugins/documents/actions/list", headers=bob_h, json={"payload": {}}).json()
            self.assertEqual(bob_list["documents"], [])

            bob_search = client.post(
                "/api/plugins/documents/actions/search",
                headers=bob_h,
                json={"payload": {"query": "sozlesme"}},
            ).json()
            self.assertEqual(bob_search["count"], 0)

            bob_prev = client.post(
                "/api/plugins/documents/actions/preview",
                headers=bob_h,
                json={"payload": {"document_id": doc_id}},
            )
            self.assertEqual(bob_prev.status_code, 404)

            bob_del = client.post(
                "/api/plugins/documents/actions/delete",
                headers=bob_h,
                json={"payload": {"approved": True, "document_id": doc_id}},
            )
            self.assertEqual(bob_del.status_code, 404)

            # Alice can still read her own document!
            alice_prev = client.post(
                "/api/plugins/documents/actions/preview",
                headers=alice_h,
                json={"payload": {"document_id": doc_id}},
            )
            self.assertEqual(alice_prev.status_code, 200)
            self.assertIn("sozlesme", alice_prev.json()["content"])

            # 2. IDOR test on Sessions & Tasks: Alice creates session & task; Bob cannot access or mutate them
            sess = client.post(
                "/api/plugins/sessions/actions/create",
                headers=alice_h,
                json={"payload": {"title": "Alice Ozel Sohbet"}},
            ).json()
            sid = sess["session_id"]
            client.post(
                "/api/plugins/sessions/actions/append_turn",
                headers=alice_h,
                json={"payload": {"session_id": sid, "user_message": "Gizli soru", "assistant_message": "Gizli yanit"}},
            )
            bob_msgs = client.post(
                "/api/plugins/sessions/actions/messages",
                headers=bob_h,
                json={"payload": {"session_id": sid}},
            ).json()
            self.assertEqual(bob_msgs["messages"], [])

            task = client.post(
                "/api/plugins/tasks/actions/create",
                headers=alice_h,
                json={"payload": {"request": "Alice gorevi", "steps": ["Adim 1"]}},
            ).json()
            bob_task = client.post(
                "/api/plugins/tasks/actions/get",
                headers=bob_h,
                json={"payload": {"task_id": task["task_id"]}},
            )
            self.assertEqual(bob_task.status_code, 404)

            # 3. Server-Side RBAC test: Member cannot access database, cleanup, or set_user_role (HTTP 403)
            for restricted_path in (
                "/api/plugins/database/actions/overview",
                "/api/plugins/cleanup/actions/scan",
                "/api/plugins/saas_platform/actions/set_user_role",
                "/api/plugins/workspace/actions/write",
            ):
                r_denied = client.post(restricted_path, headers=bob_h, json={"payload": {}})
                self.assertEqual(r_denied.status_code, 403, restricted_path)

            # Promote Alice to admin server-side via gateway, then verify Alice CAN access database.overview!
            gateway = app.state.plugin_gateway
            import asyncio

            asyncio.run(
                gateway.invoke(
                    "saas_platform",
                    "set_user_role",
                    {"approved": True, "target_user_id": alice["user_id"], "role": "admin"},
                )
            )
            r_admin = client.post("/api/plugins/database/actions/overview", headers=alice_h, json={"payload": {}})
            self.assertEqual(r_admin.status_code, 200)


if __name__ == "__main__":
    unittest.main()
