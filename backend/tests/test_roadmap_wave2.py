"""Unit tests for Roadmap Wave 2 capabilities (GitHub Code/AST, Runtime Profiles, Redis Jobs, Rich Preview & Graphify)."""

from __future__ import annotations

import asyncio
import base64
import json
import socket
import unittest
from typing import Any, Self

from app.plugins.gateway import PluginGateway
from app.plugins.jobs import JobApprovalRequired
from app.plugins.research import ResearchPlugin


def _b64(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


class RoadmapWave2Tests(unittest.TestCase):
    def test_step2_github_code_ast_dependency_and_security_analysis(self) -> None:
        routes: dict[str, dict[str, Any]] = {
            "https://api.github.com/repos/deeppandaa/sample-engine": {
                "default_branch": "main",
                "language": "Python",
                "stargazers_count": 42,
                "archived": False,
                "license": {"spdx_id": "MIT"},
            },
            "https://api.github.com/repos/deeppandaa/sample-engine/git/trees/main?recursive=1": {
                "tree": [
                    {"path": ".env.production", "type": "blob", "size": 120},
                    {"path": "certs/private.key", "type": "blob", "size": 900},
                    {"path": ".github/workflows/ci.yml", "type": "blob", "size": 400},
                    {"path": "Dockerfile", "type": "blob", "size": 300},
                    {"path": "tests/test_core.py", "type": "blob", "size": 500},
                    {"path": "pyproject.toml", "type": "blob", "size": 250},
                    {"path": "src/main.py", "type": "blob", "size": 650},
                ]
            },
            "https://api.github.com/repos/deeppandaa/sample-engine/contents/pyproject.toml?ref=main": {
                "encoding": "base64",
                "content": _b64(
                    '[project]\nname = "sample-engine"\ndependencies = ["fastapi>=0.115", "httpx[http2]>=0.28", "pydantic>=2.9"]\n'
                ),
            },
            "https://api.github.com/repos/deeppandaa/sample-engine/contents/Dockerfile?ref=main": {
                "encoding": "base64",
                "content": _b64("FROM python:3.12-slim\nCMD [\"uvicorn\", \"src.main:app\"]\n"),
            },
            "https://api.github.com/repos/deeppandaa/sample-engine/contents/src/main.py?ref=main": {
                "encoding": "base64",
                "content": _b64(
                    "import subprocess\nimport httpx\n\n"
                    "class EngineService:\n"
                    "    async def start(self) -> str:\n"
                    "        return 'ok'\n\n"
                    "def unsafe_helper(cmd: str) -> None:\n"
                    "    subprocess.run(cmd, shell=True)\n"
                ),
            },
            "https://api.github.com/repos/deeppandaa/sample-engine/contents/.github/workflows/ci.yml?ref=main": {
                "encoding": "base64",
                "content": _b64("name: CI\non: [push]\n"),
            },
            "https://api.github.com/repos/deeppandaa/sample-engine/contents/tests/test_core.py?ref=main": {
                "encoding": "base64",
                "content": _b64("def test_smoke() -> None:\n    assert True\n"),
            },
        }

        class FakeStreamResp:
            def __init__(self, payload: dict[str, Any]) -> None:
                self.status_code = 200
                self.headers = {"content-type": "application/json"}
                self._raw = json.dumps(payload).encode("utf-8")

            async def __aenter__(self) -> Self:
                return self

            async def __aexit__(self, *_: object) -> None:
                return None

            def raise_for_status(self) -> None:
                return None

            async def aiter_bytes(self):
                yield self._raw

        class FakeGithubClient:
            def __init__(self, **_: object) -> None:
                pass

            async def __aenter__(self) -> Self:
                return self

            async def __aexit__(self, *_: object) -> None:
                return None

            def stream(self, _method: str, url: str, **_: object) -> FakeStreamResp:
                if url not in routes:
                    raise AssertionError(f"Unexpected GitHub URL fetched: {url}")
                return FakeStreamResp(routes[url])

        def fake_resolver(_host: str, port: int, **_kw: object) -> list[tuple[Any, ...]]:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("140.82.121.6", port))]

        plugin = ResearchPlugin(
            PluginGateway(),
            resolver=fake_resolver,
            client_factory=FakeGithubClient,
        )

        with self.assertRaises(JobApprovalRequired):
            asyncio.run(plugin.invoke("analyze_github_code", {"repository": "deeppandaa/sample-engine"}))

        res = asyncio.run(
            plugin.invoke(
                "analyze_github_code",
                {"approved": True, "repository": "deeppandaa/sample-engine", "max_files": 4},
            )
        )
        self.assertEqual(res["status"], "analyzed")
        self.assertEqual(res["repository"], "deeppandaa/sample-engine")
        self.assertEqual(res["license"], "MIT")
        self.assertEqual(res["dependencies"], ["fastapi", "httpx", "pydantic"])
        self.assertEqual(
            set(res["architecture_signals"]),
            {"automated_tests", "containerized", "github_actions_ci"},
        )
        analyzed_paths = {f["path"] for f in res["files_analyzed"]}
        self.assertNotIn(".env.production", analyzed_paths)
        self.assertNotIn("certs/private.key", analyzed_paths)
        py_info = next(f for f in res["files_analyzed"] if f["path"] == "src/main.py")
        self.assertEqual(py_info["classes"], ["EngineService"])
        self.assertIn("start", py_info["functions"])
        self.assertTrue(any("shell=True" in item for item in res["security_findings"]))

    def test_step3_hardware_aware_runtime_profiles_and_selection(self) -> None:
        import tempfile
        from pathlib import Path

        from app.plugins.contracts import PluginManifest
        from app.plugins.system import SystemApprovalRequired, SystemPlugin

        class FakeRuntimeDeps:
            def __init__(self, kt_online: bool = False) -> None:
                self.kt_online = kt_online

            def make_plugins(self) -> list[Any]:
                outer = self

                class FakeOllama:
                    manifest = PluginManifest("ollama", "Ollama", "Fake", ("models",))

                    async def invoke(self, _act: str, _p: dict[str, Any]) -> dict[str, Any]:
                        return {
                            "models": [
                                {"name": "qwen2.5-coder:7b"},
                                {"name": "qwen3.6:latest"},
                                {"name": "qwen3.8:latest"},
                            ]
                        }

                class FakeKT:
                    manifest = PluginManifest("ktransformers", "KT", "Fake", ("status",))

                    async def invoke(self, _act: str, _p: dict[str, Any]) -> dict[str, Any]:
                        return {"server_reachable": outer.kt_online}

                return [FakeOllama(), FakeKT()]

        with tempfile.TemporaryDirectory() as tmp:
            gw = PluginGateway()
            deps = FakeRuntimeDeps(kt_online=False)
            for p in deps.make_plugins():
                gw.register(p)
            sys_plugin = SystemPlugin(gw, data_dir=Path(tmp))
            gw.register(sys_plugin)

            low_hw = asyncio.run(
                sys_plugin.invoke("runtime_profiles", {"override_ram_gb": 16, "override_vram_gb": 4})
            )
            self.assertEqual(low_hw["recommended_profile"], "eco_8gb")
            self.assertEqual(low_hw["selection_mode"], "auto_recommended")

            high_hw = asyncio.run(
                sys_plugin.invoke("runtime_profiles", {"override_ram_gb": 64, "override_vram_gb": 8})
            )
            self.assertEqual(high_hw["recommended_profile"], "balanced_hybrid")

            deps.kt_online = True
            moe_hw = asyncio.run(
                sys_plugin.invoke("runtime_profiles", {"override_ram_gb": 64, "override_vram_gb": 8})
            )
            self.assertEqual(moe_hw["recommended_profile"], "turbo_moe")

            with self.assertRaises(SystemApprovalRequired):
                asyncio.run(sys_plugin.invoke("select_runtime_profile", {"profile_id": "eco_8gb"}))

            pinned = asyncio.run(
                sys_plugin.invoke("select_runtime_profile", {"approved": True, "profile_id": "eco_8gb"})
            )
            self.assertEqual(pinned["active_profile"], "eco_8gb")
            self.assertEqual(pinned["selection_mode"], "manual_pinned")

            restored = asyncio.run(
                sys_plugin.invoke("select_runtime_profile", {"approved": True, "profile_id": "auto"})
            )
            self.assertEqual(restored["selection_mode"], "auto_recommended")

    def test_step4_redis_sqlite_dual_queue_heartbeat_and_lease_recovery(self) -> None:
        import socketserver
        import tempfile
        import threading
        import time
        from collections import deque
        from pathlib import Path

        from app.plugins.jobs import JobsPlugin

        lists: dict[str, deque[str]] = {}
        leases: dict[str, tuple[str, float]] = {}
        lock = threading.Lock()

        class MiniRespHandler(socketserver.StreamRequestHandler):
            def handle(self) -> None:
                while True:
                    hdr = self.rfile.readline()
                    if not hdr or not hdr.startswith(b"*"):
                        return
                    argc = int(hdr[1:].strip())
                    parts: list[str] = []
                    for _ in range(argc):
                        blen = int(self.rfile.readline()[1:].strip())
                        parts.append(self.rfile.read(blen + 2)[:-2].decode("utf-8"))
                    cmd = parts[0].upper()
                    with lock:
                        now = time.monotonic()
                        for k in [k for k, (_, exp) in leases.items() if exp <= now]:
                            leases.pop(k, None)
                        if cmd == "PING":
                            self.wfile.write(b"+PONG\r\n")
                        elif cmd == "LPUSH":
                            q = lists.setdefault(parts[1], deque())
                            q.appendleft(parts[2])
                            self.wfile.write(f":{len(q)}\r\n".encode())
                        elif cmd == "RPOP":
                            q = lists.get(parts[1])
                            if not q:
                                self.wfile.write(b"$-1\r\n")
                            else:
                                val = q.pop().encode("utf-8")
                                self.wfile.write(f"${len(val)}\r\n".encode() + val + b"\r\n")
                        elif cmd == "LLEN":
                            q = lists.get(parts[1])
                            self.wfile.write(f":{len(q) if q else 0}\r\n".encode())
                        elif cmd == "SET":
                            px_ms = int(parts[4]) if len(parts) >= 5 and parts[3].upper() == "PX" else 300_000
                            leases[parts[1]] = (parts[2], now + px_ms / 1000.0)
                            self.wfile.write(b"+OK\r\n")
                        elif cmd == "PTTL":
                            entry = leases.get(parts[1])
                            if entry is None:
                                self.wfile.write(b":-2\r\n")
                            else:
                                rem = max(1, int((entry[1] - now) * 1000))
                                self.wfile.write(f":{rem}\r\n".encode())
                        elif cmd == "DEL":
                            existed = 1 if leases.pop(parts[1], None) is not None else 0
                            self.wfile.write(f":{existed}\r\n".encode())
                        else:
                            self.wfile.write(b"+OK\r\n")
                    self.wfile.flush()

        server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), MiniRespHandler)
        server.daemon_threads = True
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                jobs = JobsPlugin(
                    Path(tmp) / "jobs.db",
                    redis_url=f"redis://127.0.0.1:{port}/0",
                    lease_ttl_seconds=5,
                )
                j1 = asyncio.run(jobs.invoke("create", {"approved": True, "kind": "research", "input": {"n": 1}}))
                j2 = asyncio.run(jobs.invoke("create", {"approved": True, "kind": "research", "input": {"n": 2}}))

                st = asyncio.run(jobs.invoke("queue_status", {}))
                self.assertTrue(st["redis_online"])
                self.assertEqual(st["redis_queue_depth"], 2)

                pop1 = asyncio.run(jobs.invoke("dequeue_next", {"worker_id": "w-1", "kind": "research"}))
                self.assertTrue(pop1["claimed"])
                self.assertEqual(pop1["job"]["job_id"], j1["job_id"])
                self.assertEqual(pop1["job"]["broker_source"], "redis_queue")

                hb = asyncio.run(jobs.invoke("heartbeat", {"job_id": j1["job_id"], "worker_id": "w-1"}))
                self.assertTrue(hb["redis_lease_renewed"])

                # Simulate sudden worker crash by expiring its Redis lease key
                with lock:
                    leases.clear()
                rec = asyncio.run(
                    jobs.invoke("auto_recover_expired_leases", {"approved": True, "stale_after_seconds": 3600})
                )
                self.assertEqual(rec["recovered_count"], 1)
                self.assertEqual(rec["jobs"][0]["job_id"], j1["job_id"])

                # Even if Redis queue is flushed, dequeue_next seamlessly falls back to SQLite for j2!
                with lock:
                    lists.clear()
                pop2 = asyncio.run(jobs.invoke("dequeue_next", {"worker_id": "w-2", "kind": "research"}))
                self.assertTrue(pop2["claimed"])
                self.assertEqual(pop2["job"]["job_id"], j2["job_id"])
                self.assertEqual(pop2["job"]["broker_source"], "sqlite_fallback")
        finally:
            server.shutdown()
            server.server_close()

    def test_step5_rich_pdf_image_audio_preview_and_graphify_build(self) -> None:
        import io
        import tempfile
        import wave
        from pathlib import Path

        from app.plugins.assets import AssetsPlugin
        from app.plugins.documents import DocumentsPlugin
        from app.plugins.graphify import GraphifyPlugin
        from app.plugins.integration_errors import IntegrationApprovalRequired
        from PIL import Image
        from reportlab.pdfgen import canvas

        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            docs = DocumentsPlugin(data_dir=tmp_p / "docs_data")
            assets = AssetsPlugin(data_dir=tmp_p / "assets_data")

            # 1) Build a 2-page PDF and verify paginated rich_preview
            pdf_buf = io.BytesIO()
            c = canvas.Canvas(pdf_buf)
            c.setTitle("DeepPanda Architecture Spec")
            c.drawString(72, 720, "Sayfa 1: Giris ve Guvenlik Sinirlari")
            c.showPage()
            c.drawString(72, 720, "Sayfa 2: Qdrant Vektor ve Redis Kuyruk")
            c.showPage()
            c.save()

            ing = asyncio.run(
                docs.invoke(
                    "ingest",
                    {
                        "approved": True,
                        "filename": "architecture.pdf",
                        "content_base64": base64.b64encode(pdf_buf.getvalue()).decode("ascii"),
                    },
                )
            )
            rp_pdf = asyncio.run(
                docs.invoke(
                    "rich_preview",
                    {"document_id": ing["document_id"], "start_page": 2, "max_pages": 1},
                )
            )
            self.assertEqual(rp_pdf["kind"], "pdf")
            self.assertEqual(rp_pdf["total_pages"], 2)
            self.assertEqual(len(rp_pdf["pages"]), 1)
            self.assertEqual(rp_pdf["pages"][0]["page_number"], 2)
            self.assertIn("Sayfa 2", rp_pdf["pages"][0]["text"])

            # 2) Store an image asset (800x600) & WAV audio asset and verify thumbnail + duration rich_preview
            img_buf = io.BytesIO()
            Image.new("RGB", (800, 600), color=(24, 96, 180)).save(img_buf, format="PNG")
            stored_img = asyncio.run(
                assets.invoke(
                    "store",
                    {
                        "approved": True,
                        "kind": "image",
                        "filename": "banner.png",
                        "content_base64": base64.b64encode(img_buf.getvalue()).decode("ascii"),
                    },
                )
            )
            rp_img = asyncio.run(assets.invoke("rich_preview", {"asset_id": stored_img["asset_id"]}))
            self.assertEqual(rp_img["preview"]["width"], 800)
            self.assertEqual(rp_img["preview"]["height"], 600)
            self.assertTrue(rp_img["preview"]["thumbnail_data_url"].startswith("data:image/png;base64,"))

            wav_buf = io.BytesIO()
            with wave.open(wav_buf, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(8000)
                wf.writeframes(b"\x00\x00" * 4000)
            stored_wav = asyncio.run(
                assets.invoke(
                    "store",
                    {
                        "approved": True,
                        "kind": "audio",
                        "filename": "clip.wav",
                        "content_base64": base64.b64encode(wav_buf.getvalue()).decode("ascii"),
                    },
                )
            )
            rp_wav = asyncio.run(assets.invoke("rich_preview", {"asset_id": stored_wav["asset_id"]}))
            self.assertAlmostEqual(rp_wav["preview"]["duration_seconds"], 0.5, places=2)
            self.assertEqual(rp_wav["preview"]["sample_rate_hz"], 8000)

            # 3) Local AST Graphify build + summary/query/shortest_path
            ws = tmp_p / "mini_repo"
            (ws / "pkg").mkdir(parents=True)
            (ws / "pkg" / "core.py").write_text("class CoreEngine:\n    pass\n", encoding="utf-8")
            (ws / "pkg" / "service.py").write_text(
                "from pkg.core import CoreEngine\n\ndef run_service() -> CoreEngine:\n    return CoreEngine()\n",
                encoding="utf-8",
            )
            gp = GraphifyPlugin(graph_path=ws / "graphify-out" / "graph.json", workspace_root=ws)
            with self.assertRaises(IntegrationApprovalRequired):
                asyncio.run(gp.invoke("build", {}))

            built = asyncio.run(gp.invoke("build", {"approved": True}))
            self.assertEqual(built["status"], "built")
            self.assertEqual(built["source_files"], 2)
            self.assertGreaterEqual(built["edges"], 3)

            summary = asyncio.run(gp.invoke("summary", {"top": 5}))
            self.assertEqual(summary["nodes"], built["nodes"])
            path_res = asyncio.run(
                gp.invoke("path", {"source": "run_service", "target": "CoreEngine"})
            )
            self.assertTrue(path_res["found"])


if __name__ == "__main__":
    unittest.main()
