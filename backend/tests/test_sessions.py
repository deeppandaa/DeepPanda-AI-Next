import asyncio
import os
import tempfile
import unittest
from pathlib import Path

import httpx
from app.chat_context import MAX_CHAT_TEXT_CHARS
from app.main import create_app
from app.plugins.contracts import PluginManifest
from app.plugins.gateway import PluginGateway
from app.plugins.sessions import SessionDeleteApprovalRequired, SessionsPlugin
from app.plugins.workflows import WorkflowsPlugin


class FakeOllama:
    manifest = PluginManifest("ollama", "Ollama", "Fake model", ("models", "chat"))

    async def invoke(self, action: str, payload: dict[str, object]) -> dict[str, object]:
        if action == "models":
            return {"default_model": "fake", "models": [{"name": "fake"}]}
        return {"model": "fake", "message": {"content": "stored answer"}}


class FakeCloudJudge:
    manifest = PluginManifest(
        "cloud_providers", "Cloud", "Fake judge", ("models", "chat")
    )

    async def invoke(self, action: str, payload: dict[str, object]) -> dict[str, object]:
        if action == "models":
            return {"provider": "gemini", "models": ["gemini-test"]}
        return {
            "provider": "gemini",
            "model": "gemini:gemini-test",
            "message": {
                "content": '{"approved":true,"summary":"validated","risks":[],"alternative":"","confidence":91}'
            },
        }


class SessionsPluginTests(unittest.TestCase):
    def test_chat_attaches_validated_judge_review_without_replacing_primary_answer(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            gateway = PluginGateway()
            gateway.register(FakeOllama())
            gateway.register(FakeCloudJudge())
            gateway.register(WorkflowsPlugin())
            gateway.register(SessionsPlugin(Path(directory) / "chat.db"))
            app = create_app(gateway)
            previous = os.environ.get("ENABLE_JUDGE_MODE")
            os.environ["ENABLE_JUDGE_MODE"] = "true"

            async def chat() -> tuple[httpx.Response, httpx.Response]:
                transport = httpx.ASGITransport(app=app)
                async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                    result = await client.post("/api/chat", json={"message": "question"})
                    history = await client.get(
                        f"/api/chat/sessions/{result.json()['session_id']}/messages"
                    )
                    return result, history

            try:
                response, history = asyncio.run(chat())
            finally:
                if previous is None:
                    os.environ.pop("ENABLE_JUDGE_MODE", None)
                else:
                    os.environ["ENABLE_JUDGE_MODE"] = previous

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["message"]["content"], "stored answer")
        self.assertTrue(response.json()["judge_review"]["accepted"])
        self.assertEqual(response.json()["judge_review"]["summary"], "validated")
        audit = history.json()["messages"][-1]["metadata"]["judge_audit"]
        self.assertEqual(audit, {
            "status": "ok",
            "provider": "gemini",
            "model": "gemini:gemini-test",
            "accepted": True,
            "risk_count": 0,
            "confidence": 91,
            "repair_suggested": False,
            "error_type": None,
        })
        self.assertNotIn("validated", repr(audit))

    def test_judge_report_csv_export_contains_aggregate_only(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            gateway = PluginGateway()
            gateway.register(FakeOllama())
            gateway.register(WorkflowsPlugin())
            gateway.register(SessionsPlugin(Path(directory) / "chat.db"))
            app = create_app(gateway)

            async def export() -> httpx.Response:
                transport = httpx.ASGITransport(app=app)
                async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                    return await client.get("/api/chat/judge-report.csv?limit=10")

            response = asyncio.run(export())

        self.assertEqual(response.status_code, 200)
        self.assertIn("text/csv", response.headers["content-type"])
        self.assertIn("sample_size", response.text)
        self.assertNotIn("message_id", response.text)

    def test_startup_health_checks_models_storage_workflows_and_plugins(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            gateway = PluginGateway()
            gateway.register(FakeOllama())
            gateway.register(WorkflowsPlugin())
            gateway.register(SessionsPlugin(Path(directory) / "chat.db"))
            app = create_app(gateway)

            async def check_health() -> httpx.Response:
                transport = httpx.ASGITransport(app=app)
                async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                    return await client.get("/api/health/startup")

            response = asyncio.run(check_health())

        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["healthy"], result["total"])
        self.assertEqual(
            set(result["checks"]),
            {"api", "plugins", "models", "storage", "workflows", "llm_config"},
        )

    def test_judge_report_aggregates_only_audit_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            plugin = SessionsPlugin(Path(directory) / "chat.db")
            asyncio.run(plugin.invoke("append_turn", {
                "session_id": "approved",
                "user_message": "secret user content",
                "assistant_message": "private assistant content",
                "assistant_metadata": {"judge_audit": {
                    "status": "ok", "provider": "gemini", "accepted": True,
                    "risk_count": 0, "confidence": 92, "repair_suggested": False,
                }},
            }))
            asyncio.run(plugin.invoke("append_turn", {
                "session_id": "rejected",
                "user_message": "another private question",
                "assistant_message": "another private answer",
                "assistant_metadata": {"judge_audit": {
                    "status": "ok", "provider": "gemini", "accepted": False,
                    "risk_count": 2, "confidence": 35, "repair_suggested": True,
                }},
            }))

            report = asyncio.run(plugin.invoke("judge_report", {"limit": 10}))
            filtered = asyncio.run(plugin.invoke(
                "judge_report",
                {"limit": 10, "since_hours": 1, "provider": "GEMINI"},
            ))

        self.assertEqual(report, {
            "sample_size": 2,
            "completed": 2,
            "approved": 1,
            "rejected": 1,
            "repair_suggestions": 1,
            "unavailable": 0,
            "average_confidence": 63.5,
            "approval_rate": 0.5,
            "filters": {"since_hours": None, "provider": None},
        })
        self.assertNotIn("private", repr(report))

        self.assertEqual(filtered["sample_size"], 2)
        self.assertEqual(filtered["filters"], {"since_hours": 1, "provider": "gemini"})

    def test_assistant_message_limit_matches_chat_text_contract(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            plugin = SessionsPlugin(Path(directory) / "chat.db")
            content = "x" * MAX_CHAT_TEXT_CHARS
            result = asyncio.run(plugin.invoke("append_turn", {
                "session_id": "large-answer",
                "user_message": "question",
                "assistant_message": content,
            }))
            messages = asyncio.run(plugin.invoke("messages", {"session_id": result["session_id"]}))

            with self.assertRaisesRegex(ValueError, "48000 characters"):
                asyncio.run(plugin.invoke("append_turn", {
                    "session_id": "too-large-answer",
                    "user_message": "question",
                    "assistant_message": content + "x",
                }))

        self.assertEqual(len(messages["messages"][-1]["content"]), MAX_CHAT_TEXT_CHARS)

    def test_chat_api_persists_session_and_requires_delete_approval(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            gateway = PluginGateway()
            gateway.register(FakeOllama())
            gateway.register(WorkflowsPlugin())
            gateway.register(SessionsPlugin(Path(directory) / "chat.db"))
            app = create_app(gateway)

            async def exercise_api() -> tuple[httpx.Response, httpx.Response, httpx.Response, httpx.Response]:
                transport = httpx.ASGITransport(app=app)
                async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                    chat = await client.post("/api/chat", json={"message": "question"})
                    session_id = chat.json()["session_id"]
                    messages = await client.get(f"/api/chat/sessions/{session_id}/messages")
                    denied = await client.request(
                        "DELETE",
                        f"/api/chat/sessions/{session_id}",
                        json={"approved": False},
                    )
                    deleted = await client.request(
                        "DELETE",
                        f"/api/chat/sessions/{session_id}",
                        json={"approved": True},
                    )
                    return chat, messages, denied, deleted

            chat, messages, denied, deleted = asyncio.run(exercise_api())

        self.assertEqual(chat.status_code, 200)
        self.assertEqual([item["role"] for item in messages.json()["messages"]], ["user", "assistant"])
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(deleted.status_code, 200)

    def test_sessions_keep_histories_isolated(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            plugin = SessionsPlugin(Path(directory) / "chat.db")
            first = asyncio.run(plugin.invoke("append_turn", {
                "session_id": "session-a",
                "user_message": "question A",
                "assistant_message": "answer A",
            }))
            asyncio.run(plugin.invoke("append_turn", {
                "session_id": "session-b",
                "user_message": "question B",
                "assistant_message": "answer B",
            }))
            history = asyncio.run(plugin.invoke("messages", {"session_id": first["session_id"]}))
            context = asyncio.run(plugin.invoke("context", {"session_id": first["session_id"], "limit": 1}))

        self.assertEqual([item["content"] for item in history["messages"]], ["question A", "answer A"])
        self.assertEqual([item["content"] for item in context["messages"]], ["answer A"])

    def test_session_delete_requires_explicit_approval(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            plugin = SessionsPlugin(Path(directory) / "chat.db")
            result = asyncio.run(plugin.invoke("append_turn", {
                "session_id": "session-a",
                "user_message": "question",
                "assistant_message": "answer",
            }))

            with self.assertRaises(SessionDeleteApprovalRequired):
                asyncio.run(plugin.invoke("delete", {"session_id": result["session_id"]}))

            sessions = asyncio.run(plugin.invoke("list", {}))

        self.assertEqual(len(sessions["sessions"]), 1)

    def test_approved_delete_removes_session_and_messages(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            plugin = SessionsPlugin(Path(directory) / "chat.db")
            result = asyncio.run(plugin.invoke("append_turn", {
                "session_id": "session-a",
                "user_message": "question",
                "assistant_message": "answer",
            }))

            deleted = asyncio.run(plugin.invoke("delete", {
                "session_id": result["session_id"],
                "approved": True,
            }))
            messages = asyncio.run(plugin.invoke("messages", {"session_id": result["session_id"]}))

        self.assertTrue(deleted["deleted"])
        self.assertEqual(messages["messages"], [])


if __name__ == "__main__":
    unittest.main()
