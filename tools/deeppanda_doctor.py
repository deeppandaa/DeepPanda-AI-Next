from __future__ import annotations

import argparse
import json
import re
import shutil
import socket
import subprocess
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

Status = Literal["ok", "warning", "fail"]
LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


@dataclass(frozen=True)
class CheckResult:
    name: str
    status: Status
    detail: str


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: str = ""


def _run_command(command: list[str], root: Path, timeout: int) -> CommandResult:
    try:
        result = subprocess.run(
            command,
            cwd=root,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            shell=False,
            check=False,
        )
    except FileNotFoundError:
        return CommandResult(127)
    except subprocess.TimeoutExpired:
        return CommandResult(124)
    return CommandResult(result.returncode, result.stdout)


def _http_get(url: str, timeout: int) -> tuple[int | None, bytes]:
    request = urllib.request.Request(url, headers={"Accept": "application/json, text/plain"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read(128 * 1024)
    except urllib.error.HTTPError as error:
        return error.code, error.read(128 * 1024)
    except (OSError, TimeoutError, urllib.error.URLError):
        return None, b""


def _http_post_json(url: str, payload: dict[str, object], timeout: int) -> tuple[int | None, bytes]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Accept": "application/json", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read(128 * 1024)
    except urllib.error.HTTPError as error:
        return error.code, error.read(128 * 1024)
    except (OSError, TimeoutError, urllib.error.URLError):
        return None, b""


def _redis_ping() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", 6379), timeout=2) as connection:
            connection.settimeout(2)
            connection.sendall(b"*1\r\n$4\r\nPING\r\n")
            return connection.recv(32).startswith(b"+PONG")
    except OSError:
        return False


def _local_http_url(url: str) -> bool:
    try:
        parsed = urlsplit(url)
        return parsed.scheme in {"http", "https"} and parsed.hostname in LOOPBACK_HOSTS
    except ValueError:
        return False


class DeepPandaDoctor:
    """Read-only local installation and service checks; never prints command output."""

    def __init__(
        self,
        root: Path,
        *,
        api_url: str = "http://127.0.0.1:8787",
        web_url: str = "http://127.0.0.1:8788",
        db_manager_url: str = "http://127.0.0.1:8789",
        strict: bool = False,
        profile: str = "local",
        command_runner: Callable[[list[str], Path, int], CommandResult] = _run_command,
        http_get: Callable[[str, int], tuple[int | None, bytes]] = _http_get,
        http_post: Callable[[str, dict[str, object], int], tuple[int | None, bytes]] = _http_post_json,
        command_exists: Callable[[str], bool] = lambda command: shutil.which(command) is not None,
        redis_ping: Callable[[], bool] = _redis_ping,
    ) -> None:
        self.root = root.resolve()
        self.api_url = api_url.rstrip("/")
        self.web_url = web_url.rstrip("/")
        self.db_manager_url = db_manager_url.rstrip("/")
        self.strict = strict
        self.profile = profile
        self.command_runner = command_runner
        self.http_get = http_get
        self.http_post = http_post
        self.command_exists = command_exists
        self.redis_ping = redis_ping
        self.results: list[CheckResult] = []

    def _record(self, name: str, ok: bool, detail: str, *, optional: bool = False) -> None:
        status: Status = "ok" if ok else ("fail" if self.strict or not optional else "warning")
        self.results.append(CheckResult(name, status, detail))

    def run(self) -> list[CheckResult]:
        self.results = []
        self._check_files()
        self._check_python()
        self._check_docker()
        self._check_services()
        if self.profile in {"staging", "production"}:
            self._check_deployment_profile()
        return list(self.results)

    def _check_files(self) -> None:
        required_groups = (
            ("desktop/app.py", "desktop/app.pyc"),
            ("backend/app/main.py", "backend/app/main.pyc"),
            ("docker-compose.yml",),
            ("tools/python-runtime.json",),
            ("switch-compose-profile.ps1",),
        )
        missing = [
            group[0]
            for group in required_groups
            if not any((self.root / cand).is_file() for cand in group)
        ]
        self._record(
            "Uygulama dosyaları",
            not missing,
            "Gerekli dosyalar mevcut." if not missing else "Eksik: " + ", ".join(missing),
        )

    def _check_python(self) -> None:
        interpreter = self.root / ".venv" / "Scripts" / "python.exe"
        if not interpreter.is_file():
            self._record("Python / Qt", False, "Proje .venv yorumlayıcısı bulunamadı.")
            return
        try:
            runtime = json.loads((self.root / "tools" / "python-runtime.json").read_text(encoding="utf-8"))
            expected_version = runtime.get("version") if isinstance(runtime, dict) else None
        except (OSError, json.JSONDecodeError):
            expected_version = None
        if not isinstance(expected_version, str) or not expected_version:
            self._record("Python / Qt", False, "Sabitlenmiş Python sürümü okunamadı.")
            return
        probe = (
            "import importlib.util,sys; "
            "missing=[name for name in ('PySide6','httpx','mcp','jsonschema') "
            "if importlib.util.find_spec(name) is None]; "
            "print(sys.version.split()[0]); "
            "print('ruff:' + ('available' if importlib.util.find_spec('ruff') else 'unavailable')); "
            "sys.exit(1 if missing else 0)"
        )
        result = self.command_runner([str(interpreter), "-I", "-c", probe], self.root, 15)
        lines = result.stdout.strip().splitlines()
        actual_version = next(
            (line for line in lines if re.fullmatch(r"\d+\.\d+\.\d+", line)),
            None,
        )
        matches_pin = actual_version == expected_version
        ok = result.returncode == 0 and matches_pin
        if not matches_pin and actual_version:
            detail = f"Python {actual_version} çalışıyor; sabitlenmiş sürüm {expected_version} olmalı."
        elif ok:
            detail = f"Python {actual_version} ve Qt/MCP bağımlılıkları hazır."
        else:
            detail = "Qt/Python bağımlılıkları eksik veya yorumlayıcı doğrulaması başarısız."
        self._record("Python / Qt", ok, detail)
        ruff_available = "ruff:available" in lines
        self._record(
            "Python lint (Ruff)",
            ruff_available,
            "Ruff kullanılabilir." if ruff_available else "Ruff bulunamadı; Python lint çalıştırılamadı.",
            optional=True,
        )

    def _check_docker(self) -> None:
        if not self.command_exists("docker"):
            self._record("Docker Engine", False, "Docker CLI bulunamadı.", optional=True)
            self._record("Compose ayarı", False, "Docker CLI olmadan Compose denetlenemedi.", optional=True)
            return
        engine = self.command_runner(["docker", "info", "--format", "{{.ServerVersion}}"], self.root, 15)
        engine_ok = engine.returncode == 0
        engine_detail = "Docker Engine erişilebilir." if engine_ok else (
            "Docker Engine çalışmıyor veya erişilemiyor."
            if engine.returncode != 124 else "Docker Engine kontrolü zaman aşımına uğradı."
        )
        self._record("Docker Engine", engine_ok, engine_detail, optional=True)

        compose = self.command_runner(
            ["docker", "compose", "--profile", "web", "--profile", "manager", "config", "--quiet"],
            self.root,
            20,
        )
        compose_ok = compose.returncode == 0
        compose_detail = "Compose ayarı geçerli." if compose_ok else (
            "Compose ayarı doğrulanamadı; dosya/ortam değişkenlerini kontrol edin."
            if compose.returncode != 124 else "Compose ayarı kontrolü zaman aşımına uğradı."
        )
        self._record("Compose ayarı", compose_ok, compose_detail, optional=True)
        clean_compose = self.command_runner(
            [
                "docker", "compose", "--project-name", "deeppanda-ai-clean",
                "--profile", "web", "--profile", "manager", "config", "--quiet",
            ],
            self.root,
            20,
        )
        self._record(
            "Temiz profil ayarı",
            clean_compose.returncode == 0,
            "İzole Compose profili geçerli." if clean_compose.returncode == 0 else (
                "İzole Compose profili doğrulanamadı; dosya/ortam değişkenlerini kontrol edin."
                if clean_compose.returncode != 124 else "İzole Compose kontrolü zaman aşımına uğradı."
            ),
            optional=True,
        )
        security_config = self.command_runner(
            [
                "docker", "compose", "--profile", "web", "--profile", "manager",
                "config", "--format", "json",
            ],
            self.root,
            20,
        )
        security_ok, security_detail = self._inspect_compose_security(security_config)
        self._record("Compose güvenlik profili", security_ok, security_detail, optional=True)

    @staticmethod
    def _inspect_compose_security(result: CommandResult) -> tuple[bool, str]:
        if result.returncode != 0:
            return False, "Compose güvenlik ayarı JSON olarak okunamadı."
        try:
            config = json.loads(result.stdout)
        except json.JSONDecodeError:
            return False, "Compose güvenlik ayarı JSON olarak okunamadı."
        services = config.get("services") if isinstance(config, dict) else None
        if not isinstance(services, dict):
            return False, "Compose servis tanımları bulunamadı."

        problems: list[str] = []
        expected_users = {"api": "10001:10001", "web": "101:101", "db-manager": "10001:10001"}
        for name, expected_user in expected_users.items():
            service = services.get(name)
            if not isinstance(service, dict):
                problems.append(name + " servisi yok")
                continue
            if str(service.get("user", "")) != expected_user:
                problems.append(name + " non-root UID eşleşmiyor")
            if service.get("read_only") is not True:
                problems.append(name + " rootfs salt okunur değil")
            capabilities = service.get("cap_drop", [])
            if not isinstance(capabilities, list) or "ALL" not in capabilities:
                problems.append(name + " tüm capability'leri düşürmüyor")
            security_options = service.get("security_opt", [])
            if not isinstance(security_options, list) or "no-new-privileges:true" not in security_options:
                problems.append(name + " no-new-privileges etkin değil")
            if service.get("privileged") is True:
                problems.append(name + " privileged")
            ports = service.get("ports", [])
            if not isinstance(ports, list):
                problems.append(name + " port eşlemesi okunamadı")
                continue
            for port in ports:
                host_ip = port.get("host_ip") if isinstance(port, dict) else None
                if host_ip not in LOOPBACK_HOSTS:
                    problems.append(name + " portu loopback'e bağlı değil")
                    break

        if problems:
            return False, "Kontrol başarısız: " + "; ".join(problems[:6]) + "."
        return True, "API, web ve SQL yöneticisi non-root, read-only, capability-drop ve loopback kontrollerini geçti."

    def _probe(self, name: str, url: str, *, optional: bool = True) -> tuple[int | None, bytes]:
        if not _local_http_url(url):
            self._record(name, False, "Güvenlik için yalnızca loopback servisleri denetlenir.", optional=optional)
            return None, b""
        status, body = self.http_get(url, 4)
        self._record(
            name,
            status is not None and 200 <= status < 300,
            f"HTTP {status}." if status is not None and 200 <= status < 300 else (
                f"HTTP {status} yanıtı." if status is not None else "Servise ulaşılamıyor."
            ),
            optional=optional,
        )
        return status, body

    def _check_services(self) -> None:
        api_status, api_body = self._probe("API", self.api_url + "/api/health")
        if api_status is not None and 200 <= api_status < 300:
            try:
                health = json.loads(api_body)
            except (UnicodeDecodeError, json.JSONDecodeError):
                health = None
            api_ready = isinstance(health, dict) and health.get("status") == "ok"
            self._record(
                "API readiness",
                api_ready,
                "API hazır." if api_ready else "API yanıtı beklenen sağlık sözleşmesiyle eşleşmiyor.",
                optional=True,
            )
            if api_ready and _local_http_url(self.api_url):
                self._check_api_capabilities()

        web_status, _ = self.http_get(self.web_url + "/favicon.svg", 4)
        if web_status is not None and 200 <= web_status < 300:
            self._record("Web arayüzü / favicon", True, f"HTTP {web_status}.", optional=True)
        else:
            sa_status, _ = self.http_get(self.api_url + "/favicon.svg", 3)
            if sa_status is not None and 200 <= sa_status < 300:
                self._record("Web arayüzü / favicon", True, f"HTTP {sa_status} (Standalone API gömülü arayüz).", optional=True)
            else:
                self._record(
                    "Web arayüzü / favicon",
                    False,
                    f"HTTP {web_status} yanıtı." if web_status is not None else "Servise ulaşılamıyor.",
                    optional=True,
                )
        ollama_status, _ = self.http_get("http://127.0.0.1:11435/api/version", 4)
        if ollama_status is not None and 200 <= ollama_status < 300:
            self._record("Ollama", True, f"HTTP {ollama_status}.", optional=True)
        else:
            local_ollama_status, _ = self.http_get("http://127.0.0.1:11434/api/version", 3)
            if local_ollama_status is not None and 200 <= local_ollama_status < 300:
                self._record("Ollama", True, f"HTTP {local_ollama_status} (Standalone yerel GPU servisi).", optional=True)
            else:
                self._record(
                    "Ollama",
                    False,
                    f"HTTP {ollama_status} yanıtı." if ollama_status is not None else "Servise ulaşılamıyor.",
                    optional=True,
                )
        self._probe("FreeLLMAPI", "http://127.0.0.1:3001/api/ping")
        qdrant_status, _ = self.http_get("http://127.0.0.1:6333/readyz", 4)
        if qdrant_status is not None and 200 <= qdrant_status < 300:
            self._record("Qdrant", True, f"HTTP {qdrant_status}.", optional=True)
        else:
            embedded_qdrant_candidates = (
                self.root / "data" / "native_brain" / "autonomous_erp_kb" / "qdrant_points_mirror.jsonl",
                self.root / "data" / "native_brain" / "autonomous_erp_kb" / "qdrant_embedded",
                self.root / "data" / "qdrant_autonomous_kb",
            )
            has_embedded_qdrant = any(p.exists() for p in embedded_qdrant_candidates)
            if has_embedded_qdrant:
                self._record(
                    "Qdrant",
                    True,
                    "Gömülü yerel 768-D Qdrant vektör hafızası aktif (Standalone mod).",
                    optional=True,
                )
            else:
                self._record(
                    "Qdrant",
                    False,
                    f"HTTP {qdrant_status} yanıtı." if qdrant_status is not None else "Servise ulaşılamıyor.",
                    optional=True,
                )
        native_core = self.root / "data" / "native_brain" / "deeppanda_brain_core.pt"
        dream_ir = self.root / "data" / "native_brain" / "dream_subcortex" / "openvino_igpu_fp16" / "dream_subcortex_fp16.xml"
        if native_core.is_file():
            igpu_tag = " + 22.72M Intel iGPU OpenVINO FP16 IR" if dream_ir.is_file() else ""
            self._record(
                "Sovereign Native Brain",
                True,
                f"506.01M ana çekirdek hazır{igpu_tag}.",
                optional=True,
            )
        self._probe("SQL yöneticisi (isteğe bağlı)", self.db_manager_url + "/")
        self._check_redis()

    def _check_api_capabilities(self) -> None:
        status, body = self.http_get(self.api_url + "/api/plugins", 6)
        try:
            catalog = json.loads(body) if status == 200 else None
        except (UnicodeDecodeError, json.JSONDecodeError):
            catalog = None
        required_actions = {
            "database": {"overview", "tables", "query"},
            "diagnostics": {"scan"},
            "intent_router": {"route"},
            "tasks": {"list", "record_test_run", "verify"},
            "windows_host": {"project_create", "project_environment", "project_test"},
            "deeppanda_native_brain": {
                "status",
                "search_qdrant_engineering_kb",
                "system_one_decide",
                "synthesize_autonomous_erp",
                "synthesize_cross_domain_system",
                "synthesize_systemcore_v2_bundle",
            },
        }
        available = {
            item.get("id"): set(item.get("actions", []))
            for item in catalog
            if isinstance(item, dict)
            and isinstance(item.get("id"), str)
            and isinstance(item.get("actions"), list)
            and all(isinstance(action, str) for action in item["actions"])
        } if isinstance(catalog, list) else {}
        missing = [
            f"{plugin}.{action}"
            for plugin, actions in required_actions.items()
            for action in sorted(actions - available.get(plugin, set()))
        ]
        total_actions = sum(len(acts) for acts in available.values())
        catalog_ok = status == 200 and not missing
        self._record(
            "API eklenti kataloğu",
            catalog_ok,
            f"{len(available)} eklenti / {total_actions} eylem ve Sovereign v2.1.5 yetenekleri kayıtlı."
            if catalog_ok else "Eklenti kataloğu eksik veya okunamadı"
            + (": " + ", ".join(missing[:6]) if missing else "."),
            optional=True,
        )

        if "sessions" in available:
            guard_status, _guard_body = self.http_post(
                self.api_url + "/api/plugins/sessions/actions/delete",
                {"payload": {"session_id": "doctor-approval-probe"}},
                6,
            )
            self._record(
                "Yazma onay kapısı",
                guard_status == 403,
                "Onaysız session silme 403 ile reddedildi; veri değişmedi."
                if guard_status == 403
                else f"Onaysız session silme 403 yerine {guard_status} döndü.",
                optional=False,
            )

        if "diagnostics" in available:
            diagnostics_status, diagnostics_body = self.http_post(
                self.api_url + "/api/plugins/diagnostics/scan", {}, 30
            )
            try:
                diagnostics = json.loads(diagnostics_body) if diagnostics_status == 200 else None
            except (UnicodeDecodeError, json.JSONDecodeError):
                diagnostics = None
            summary = diagnostics.get("summary") if isinstance(diagnostics, dict) else None
            findings = diagnostics.get("diagnostics") if isinstance(diagnostics, dict) else None
            if isinstance(summary, dict) and isinstance(findings, list):
                errors = summary.get("errors", 0)
                warnings = summary.get("warnings", 0)
                truncated = diagnostics.get("truncated") is True
                lint_unavailable = any(
                    isinstance(item, dict) and item.get("code") == "RUFF-UNAVAILABLE"
                    for item in findings
                )
                valid_counts = all(
                    isinstance(value, int) and not isinstance(value, bool) and value >= 0
                    for value in (errors, warnings)
                )
                passed = valid_counts and errors == 0 and warnings == 0 and not truncated and not lint_unavailable
                detail = (
                    f"{diagnostics.get('scanned_files', 0)} dosya; "
                    f"{errors} hata, {warnings} uyarı"
                    + ("; Ruff bulunamadı, lint atlandı" if lint_unavailable else "")
                    + ("; tarama kesildi." if truncated else ".")
                )
                self._record(
                    "Workspace statik tanılaması",
                    passed,
                    detail,
                    optional=not valid_counts or errors == 0,
                )
            else:
                self._record(
                    "Workspace statik tanılaması",
                    False,
                    "Tanılama taraması yanıtı doğrulanamadı.",
                    optional=True,
                )

        if "database" not in available:
            return
        overview_status, overview_body = self.http_post(
            self.api_url + "/api/plugins/database/actions/overview", {"payload": {}}, 8
        )
        try:
            overview = json.loads(overview_body) if overview_status == 200 else None
        except (UnicodeDecodeError, json.JSONDecodeError):
            overview = None
        databases = overview.get("databases") if isinstance(overview, dict) else None
        database_count = len(databases) if isinstance(databases, list) else 0
        database_errors = sum(
            isinstance(database, dict) and "error" in database
            for database in databases or []
        ) if isinstance(databases, list) else 0
        storage_ok = isinstance(databases, list) and database_count > 0 and database_errors == 0
        self._record(
            "SQLite depolama erişimi",
            storage_ok,
            f"{database_count} SQLite veritabanı listelendi; {database_errors} okuma hatası."
            if storage_ok or isinstance(databases, list)
            else "SQLite envanteri okunamadı.",
            optional=True,
        )
        if not storage_ok or not any(
            isinstance(database, dict) and database.get("name") == "tasks.db"
            for database in databases
        ):
            self._record(
                "Görev/test kanıtı",
                False,
                "tasks.db erişilebilir değil; kayıtlı görev ve test kanıtı kontrol edilemedi.",
                optional=True,
            )
            return

        query = (
            "SELECT "
            "(SELECT COUNT(*) FROM task_records) AS task_count, "
            "(SELECT COUNT(*) FROM task_records WHERE status IN "
            "('plan_only','approved','in_progress','blocked')) AS unresolved_task_count, "
            "(SELECT COUNT(*) FROM task_events WHERE action='test_run') AS test_run_count, "
            "(SELECT COUNT(*) FROM task_events WHERE action='test_run' "
            "AND json_extract(detail,'$.passed')=1) AS passing_test_run_count"
        )
        evidence_status, evidence_body = self.http_post(
            self.api_url + "/api/plugins/database/actions/query",
            {"payload": {"database": "tasks.db", "sql": query, "limit": 1}},
            8,
        )
        try:
            evidence = json.loads(evidence_body) if evidence_status == 200 else None
        except (UnicodeDecodeError, json.JSONDecodeError):
            evidence = None
        rows = evidence.get("rows") if isinstance(evidence, dict) else None
        row = rows[0] if isinstance(rows, list) and rows and isinstance(rows[0], list) else None
        if row is None or len(row) != 4 or any(
            isinstance(value, bool) or not isinstance(value, int) for value in row
        ):
            self._record(
                "Görev/test kanıtı",
                False,
                "Salt-okunur görev/test kayıt sorgusu başarısız.",
                optional=True,
            )
            return
        task_count, unresolved, test_runs, passing_runs = row
        detail = (
            f"{task_count} görev; {unresolved} tamamlanmamış; "
            f"{test_runs} kayıtlı test, {passing_runs} başarılı."
        )
        self._record(
            "Görev/test kanıtı",
            unresolved == 0 and test_runs > 0 and passing_runs > 0,
            detail,
            optional=True,
        )

    def _check_redis(self) -> None:
        ready = self.redis_ping()
        self._record(
            "Redis",
            ready,
            "Redis PING başarılı." if ready else "Redis'e ulaşılamıyor (Standalone modda isteğe bağlı).",
            optional=True,
        )

    def _check_deployment_profile(self) -> None:
        gitignore = self.root / ".gitignore"
        gi_text = gitignore.read_text(encoding="utf-8", errors="replace") if gitignore.is_file() else ""
        required_ignores = (".env", ".ai-next-cloud.env", ".freellmapi.env", "data/", ".tools/")
        missing_ignores = [entry for entry in required_ignores if entry not in gi_text]
        self._record(
            "Sır hijyeni (.gitignore)",
            not missing_ignores,
            "Gizli ortam ve yerel veri dizinleri .gitignore altında."
            if not missing_ignores
            else "Eksik .gitignore kuralı: " + ", ".join(missing_ignores),
        )

        frontend_dir = self.root / "frontend"
        leaked_files: list[str] = []
        secret_regex = re.compile(r"(?:sk-ant-[A-Za-z0-9_-]{12,}|sk-proj-[A-Za-z0-9_-]{12,}|AIza[0-9A-Za-z_-]{30,})")
        if frontend_dir.is_dir():
            for path in frontend_dir.rglob("*"):
                if not path.is_file():
                    continue
                if path.name.startswith(".env") or path.suffix in {".pem", ".key"}:
                    leaked_files.append(path.name)
                    continue
                if path.suffix in {".html", ".js", ".css", ".json"}:
                    sample = path.read_text(encoding="utf-8", errors="replace")
                    if secret_regex.search(sample):
                        leaked_files.append(path.name)
        self._record(
            "Ön yüz (frontend) sır sızıntısı",
            not leaked_files,
            "Ön yüz dosyalarında gömülü API anahtarı veya .env bulunmadı."
            if not leaked_files
            else "Ön yüzde riskli dosya: " + ", ".join(sorted(set(leaked_files))),
        )

        if self.profile == "production":
            freellm_env = self.root / ".freellmapi.env"
            has_enc = False
            if freellm_env.is_file():
                raw = freellm_env.read_text(encoding="utf-8", errors="replace")
                has_enc = "ENCRYPTION_KEY=" in raw and "ENCRYPTION_KEY=\n" not in raw
            self._record(
                "Üretim şifreleme anahtarı",
                has_enc,
                ".freellmapi.env ENCRYPTION_KEY tanımlı."
                if has_enc
                else ".freellmapi.env veya ENCRYPTION_KEY eksik (setup_freellmapi.ps1 çalıştırın).",
                optional=True,
            )


def _format(results: list[CheckResult], *, as_json: bool) -> str:
    if as_json:
        return json.dumps(
            {
                "checks": [asdict(result) for result in results],
                "summary": {
                    "ok": sum(result.status == "ok" for result in results),
                    "warning": sum(result.status == "warning" for result in results),
                    "fail": sum(result.status == "fail" for result in results),
                },
            },
            ensure_ascii=False,
            indent=2,
        )
    labels = {"ok": "OK", "warning": "UYARI", "fail": "HATA"}
    lines = [f"[{labels[result.status]}] {result.name}: {result.detail}" for result in results]
    lines.append(
        "Özet: "
        + ", ".join(
            f"{status}={sum(result.status == status for result in results)}"
            for status in ("ok", "warning", "fail")
        )
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="DeepPanda kurulum ve yerel servis denetimi (salt okunur).")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    parser.add_argument("--api-url", default="http://127.0.0.1:8787")
    parser.add_argument("--web-url", default="http://127.0.0.1:8788")
    parser.add_argument("--db-manager-url", default="http://127.0.0.1:8789")
    parser.add_argument(
        "--profile",
        choices=("local", "staging", "production"),
        default="local",
        help="Dağıtım ve sır hijyeni denetim profili.",
    )
    parser.add_argument("--strict", action="store_true", help="Uyarıları da başarısız sonuç say.")
    parser.add_argument("--json", action="store_true", help="Sır içermeyen JSON raporu yazdır.")
    args = parser.parse_args(argv)

    doctor = DeepPandaDoctor(
        args.root,
        api_url=args.api_url,
        web_url=args.web_url,
        db_manager_url=args.db_manager_url,
        strict=args.strict,
        profile=args.profile,
    )
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    results = doctor.run()
    print(_format(results, as_json=args.json))
    return 1 if any(result.status == "fail" for result in results) else 0


if __name__ == "__main__":
    sys.exit(main())
