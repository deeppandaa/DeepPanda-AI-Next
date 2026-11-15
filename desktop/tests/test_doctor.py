from __future__ import annotations

import json
import tempfile
from pathlib import Path
from unittest import TestCase

from tools.deeppanda_doctor import (
    CheckResult,
    CommandResult,
    DeepPandaDoctor,
    _format,
)


class TestDeepPandaDoctor(TestCase):
    def make_root(self, root: Path) -> Path:
        for relative in (
            "desktop/app.py",
            "backend/app/main.py",
            "docker-compose.yml",
            "tools/python-runtime.json",
            "switch-compose-profile.ps1",
            ".venv/Scripts/python.exe",
        ):
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            if relative == "tools/python-runtime.json":
                target.write_text(json.dumps({"version": "3.12.10"}), encoding="utf-8")
            else:
                target.touch()
        return root

    def test_command_failures_do_not_expose_raw_output(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = self.make_root(Path(directory))
            doctor = DeepPandaDoctor(
                root,
                command_runner=lambda _command, _cwd, _timeout: CommandResult(1, "SECRET_VALUE"),
                http_get=lambda _url, _timeout: (None, b""),
                command_exists=lambda _command: True,
                redis_ping=lambda: False,
            )
            report = _format(doctor.run(), as_json=True)
            self.assertNotIn("SECRET_VALUE", report)
            self.assertIn("Compose ayarı", report)
            self.assertIn('"status": "warning"', report)

    def test_remote_urls_are_not_probed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = self.make_root(Path(directory))
            requested: list[str] = []
            doctor = DeepPandaDoctor(
                root,
                api_url="https://example.invalid",
                command_runner=lambda _command, _cwd, _timeout: CommandResult(0, "3.12.10"),
                http_get=lambda url, _timeout: (requested.append(url) or 200, b"{}"),
                command_exists=lambda _command: False,
                redis_ping=lambda: False,
            )
            results = doctor.run()
            self.assertEqual(requested, [
                "http://127.0.0.1:8788/favicon.svg",
                "http://127.0.0.1:11435/api/version",
                "http://127.0.0.1:3001/api/ping",
                "http://127.0.0.1:6333/readyz",
                "http://127.0.0.1:8789/",
            ])
            api_check = next(result for result in results if result.name == "API")
            self.assertEqual(api_check.status, "warning")
            self.assertIn("loopback", api_check.detail)

    def test_health_requires_expected_api_contract(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = self.make_root(Path(directory))
            doctor = DeepPandaDoctor(
                root,
                command_runner=lambda _command, _cwd, _timeout: CommandResult(0, "3.12.10"),
                http_get=lambda _url, _timeout: (200, json.dumps({"status": "unknown"}).encode()),
                command_exists=lambda _command: False,
                redis_ping=lambda: False,
            )
            results = doctor.run()
            readiness = next(result for result in results if result.name == "API readiness")
            self.assertEqual(readiness.status, "warning")
            self.assertIn("eşleşmiyor", readiness.detail)

    def test_python_version_must_match_runtime_pin(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = self.make_root(Path(directory))
            doctor = DeepPandaDoctor(
                root,
                command_runner=lambda _command, _cwd, _timeout: CommandResult(0, "3.12.11"),
                command_exists=lambda _command: False,
                redis_ping=lambda: False,
            )
            result = next(item for item in doctor.run() if item.name == "Python / Qt")
            self.assertEqual(result.status, "fail")
            self.assertIn("sabitlenmiş sürüm 3.12.10", result.detail)

    def test_missing_ruff_is_reported_as_lint_not_run(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = self.make_root(Path(directory))
            doctor = DeepPandaDoctor(
                root,
                command_runner=lambda _command, _cwd, _timeout: CommandResult(
                    0, "3.12.10\nruff:unavailable"
                ),
                http_get=lambda _url, _timeout: (None, b""),
                command_exists=lambda _command: False,
                redis_ping=lambda: False,
            )
            result = next(item for item in doctor.run() if item.name == "Python lint (Ruff)")
            self.assertEqual(result.status, "warning")
            self.assertIn("lint çalıştırılamadı", result.detail)

    def test_strict_mode_promotes_optional_failures(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = self.make_root(Path(directory))
            doctor = DeepPandaDoctor(
                root,
                strict=True,
                command_runner=lambda _command, _cwd, _timeout: CommandResult(1),
                http_get=lambda _url, _timeout: (None, b""),
                command_exists=lambda _command: False,
                redis_ping=lambda: False,
            )
            results = doctor.run()
            self.assertTrue(any(result.status == "fail" for result in results))
            self.assertFalse(any(result.status == "warning" for result in results))

    def test_missing_required_application_file_fails(self) -> None:
        with tempfile.TemporaryDirectory() as directory, self.subTest("missing files"):
            doctor = DeepPandaDoctor(Path(directory))
            result = doctor.run()[0]
            self.assertEqual(result, CheckResult(
                "Uygulama dosyaları", "fail",
                "Eksik: desktop/app.py, backend/app/main.py, docker-compose.yml, "
                "tools/python-runtime.json, switch-compose-profile.ps1",
            ))

    def test_compose_security_check_requires_loopback_and_non_root_read_only_services(self) -> None:
        services = {
            name: {
                "user": user,
                "read_only": True,
                "cap_drop": ["ALL"],
                "security_opt": ["no-new-privileges:true"],
                "ports": [{"host_ip": "127.0.0.1"}],
            }
            for name, user in {
                "api": "10001:10001",
                "web": "101:101",
                "db-manager": "10001:10001",
            }.items()
        }

        valid, detail = DeepPandaDoctor._inspect_compose_security(
            CommandResult(0, json.dumps({"services": services}))
        )
        self.assertTrue(valid)
        self.assertIn("loopback", detail)

        services["web"]["ports"][0]["host_ip"] = "0.0.0.0"
        insecure, detail = DeepPandaDoctor._inspect_compose_security(
            CommandResult(0, json.dumps({"services": services}))
        )
        self.assertFalse(insecure)
        self.assertIn("loopback'e bağlı değil", detail)

    def test_auditor_reports_read_only_task_test_ledger_counts(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = self.make_root(Path(directory))
            plugins = [
                {"id": plugin, "actions": actions}
                for plugin, actions in {
                    "database": ["overview", "tables", "query"],
                    "diagnostics": ["scan"],
                    "tasks": ["list", "record_test_run", "verify"],
                    "windows_host": ["project_create", "project_environment", "project_test"],
                }.items()
            ]
            posts: list[tuple[str, dict[str, object]]] = []

            def post(url: str, payload: dict[str, object], _timeout: int) -> tuple[int, bytes]:
                posts.append((url, payload))
                if url.endswith("/overview"):
                    response = {"databases": [{"name": "tasks.db"}]}
                elif url.endswith("/diagnostics/scan"):
                    response = {
                        "scanned_files": 4,
                        "truncated": False,
                        "summary": {"errors": 1, "warnings": 0, "total": 1},
                        "diagnostics": [{"code": "YAML-SYNTAX"}],
                    }
                else:
                    response = {"rows": [[2, 0, 3, 2]]}
                return 200, json.dumps(response).encode()

            doctor = DeepPandaDoctor(
                root,
                http_get=lambda _url, _timeout: (200, json.dumps(plugins).encode()),
                http_post=post,
            )
            doctor._check_api_capabilities()

        evidence = next(item for item in doctor.results if item.name == "Görev/test kanıtı")
        self.assertEqual(evidence.status, "ok")
        self.assertIn("3 kayıtlı test, 2 başarılı", evidence.detail)
        diagnostics = next(
            item for item in doctor.results if item.name == "Workspace statik tanılaması"
        )
        self.assertEqual(diagnostics.status, "fail")
        self.assertEqual(len(posts), 3)
        self.assertIn("SELECT", str(posts[2][1]["payload"]["sql"]))

    def test_auditor_fails_when_session_delete_skips_approval(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = self.make_root(Path(directory))
            plugins = [{"id": "sessions", "actions": ["delete"]}]

            def post(url: str, payload: dict[str, object], _timeout: int) -> tuple[int, bytes]:
                self.assertTrue(url.endswith("/sessions/actions/delete"))
                self.assertNotIn("approved", payload["payload"])
                return 200, b"{}"

            doctor = DeepPandaDoctor(
                root,
                http_get=lambda _url, _timeout: (200, json.dumps(plugins).encode()),
                http_post=post,
            )
            doctor._check_api_capabilities()

        guard = next(item for item in doctor.results if item.name == "Yazma onay kapısı")
        self.assertEqual(guard.status, "fail")
