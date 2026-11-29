from __future__ import annotations

import hashlib
import json
import os
import queue
import re
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from desktop.chat_agent import compact_result
from desktop.chat_context import check_cancelled, validate_attachment_path
from desktop.config import PROJECT_ROOT
from desktop.python_runner import ProcessJob, execution_environment
from desktop.windows_host import WindowsHost

GEMINI_CLI = "__gemini_cli__"


class GeminiCliError(RuntimeError):
    pass


class GeminiCliRpcError(GeminiCliError):
    def __init__(self, method: str, code: Any, message: Any = None) -> None:
        self.method = method
        self.code = code if isinstance(code, int) and not isinstance(code, bool) else None
        self.reason = "unknown"
        hint = "Gemini CLI oturumunu, API anahtarını veya seçili modeli kontrol edin; işlem tamamlanmadı."
        text = message.casefold() if isinstance(message, str) else ""
        if any(v in text for v in ("quota", "billing", "insufficient", "429", "rate limit")):
            self.reason = "quota"
            hint = "Gemini CLI kota veya faturalandırma sınırı bildirdi; otomatik model/hesap değişimi yapılmadı."
        elif any(v in text for v in ("unauthorized", "auth", "api key", "sign in", "login", "401", "403")):
            self.reason = "authentication"
            hint = (
                "Gemini CLI kimlik doğrulama istedi. Ayarlar > Bulut üzerinden Gemini API anahtarı kaydedin "
                "veya 'Gemini CLI giriş' düğmesiyle oturum açın."
            )
        super().__init__(f"Gemini CLI ACP {method} hata kodu {self.code}. {hint}")


def _read_cloud_gemini_key(root: Path) -> str:
    env_val = os.environ.get("GEMINI_API_KEY", "").strip()
    if env_val:
        return env_val
    cloud_file = root / ".ai-next-cloud.env"
    if not cloud_file.is_file():
        return ""
    try:
        for raw in cloud_file.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            if k.strip() in {"GEMINI_API_KEY", "GOOGLE_API_KEY"}:
                cleaned = v.strip().strip("\"'")
                if cleaned:
                    return cleaned
    except OSError:
        return ""
    return ""


def installed_version(root: Path = PROJECT_ROOT) -> str:
    pkg = root / ".tools" / "gemini-cli" / "package.json"
    if not pkg.is_file():
        return ""
    try:
        return str(json.loads(pkg.read_text(encoding="utf-8")).get("version") or "")
    except (OSError, ValueError):
        return ""


def command(root: Path = PROJECT_ROOT) -> list[str]:
    tools_pkg = root / "tools" / "package.json"
    node_ver = "24.22.2"
    expected_sha = ""
    if tools_pkg.is_file():
        try:
            dp_cfg = json.loads(tools_pkg.read_text(encoding="utf-8")).get("deeppanda", {})
            node_ver = str(dp_cfg.get("nodeVersion") or node_ver)
            expected_sha = str(dp_cfg.get("nodeExecutableSha256") or "").strip().lower()
        except (OSError, ValueError):
            pass
    if not re.fullmatch(r"\d+\.\d+\.\d+", node_ver):
        raise GeminiCliError("Yerel Node.js çalışma zamanı sürüm tanımı geçersiz.")
    node_exe = root / ".tools" / "runtime" / f"node-v{node_ver}-win-x64" / "node.exe"
    bundle_js = root / ".tools" / "gemini-cli" / "bundle" / "gemini.js"
    if os.name != "nt" or not node_exe.is_file() or not bundle_js.is_file():
        raise GeminiCliError("Yerel Gemini CLI paketi bulunamadı. Önce setup-gemini-cli.ps1 çalıştırın.")
    if expected_sha and re.fullmatch(r"[0-9a-f]{64}", expected_sha):
        actual_sha = hashlib.sha256(node_exe.read_bytes()).hexdigest().lower()
        if actual_sha != expected_sha:
            raise GeminiCliError("Yerel Node.js çalışma zamanı SHA-256 doğrulamasını geçemedi.")
    if WindowsHost.is_admin():
        raise GeminiCliError("Gemini CLI için Qt normal kullanıcı olarak açılmalıdır; yetki yükseltilmez.")
    return [str(node_exe), str(bundle_js)]


def _isolated_env(root: Path) -> dict[str, str]:
    env = execution_environment(root)
    state = root / ".tools" / "gemini-cli-state"
    tmp_dir = state / "tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    env["GEMINI_CLI_HOME"] = str(state)
    env["HOME"] = str(state)
    env["USERPROFILE"] = str(state)
    env["TEMP"] = str(tmp_dir)
    env["TMP"] = str(tmp_dir)
    env["GEMINI_SANDBOX"] = "false"
    env["NO_COLOR"] = "1"
    api_key = _read_cloud_gemini_key(root)
    if api_key:
        env["GEMINI_API_KEY"] = api_key
    return env


def login(root: Path = PROJECT_ROOT) -> dict[str, Any]:
    args = command(root)
    env = _isolated_env(root)
    process = subprocess.Popen(
        args,
        cwd=root,
        env=env,
        creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
    )
    return {
        "pid": process.pid,
        "message": (
            "Gemini CLI etkileşimli penceresi açıldı; Google / Code Assist oturumunuzu orada bağlayabilir "
            "veya Ayarlar > Bulut altından Gemini API anahtarı kaydedebilirsiniz."
        ),
    }


class GeminiCliClient:
    """ACP stdio JSON-RPC 2.0 client for local bundled Gemini CLI."""

    def __init__(
        self,
        cancelled: threading.Event,
        emit: Callable[[dict[str, Any]], None],
        approve: Callable[[str, dict[str, Any]], bool],
        *,
        timeout: float = 600,
        root: Path = PROJECT_ROOT,
    ) -> None:
        self.cancelled, self.emit, self.approve = cancelled, emit, approve
        self.timeout, self.root = timeout, root
        self.process: subprocess.Popen[bytes] | None = None
        self.incoming: queue.Queue[dict[str, Any] | Exception | None] = queue.Queue(maxsize=256)
        self.stopped = threading.Event()
        self.sequence = 0
        self.session_id: str | None = None
        self.mode = "ask"
        self.answer = ""
        self.tools: dict[str, dict[str, Any]] = {}
        self.workspace = str(root)
        self.deadline = 0.0

    def _enqueue(self, item: dict[str, Any] | Exception | None) -> None:
        while not self.stopped.is_set():
            try:
                self.incoming.put(item, timeout=0.1)
                return
            except queue.Full:
                continue

    def _read(self) -> None:
        assert self.process is not None and self.process.stdout is not None
        try:
            while not self.stopped.is_set():
                line = self.process.stdout.readline(1_000_001)
                if not line:
                    self._enqueue(None)
                    return
                if len(line) > 1_000_000:
                    raise GeminiCliError("Gemini CLI protokol iletisi 1 MB sınırını aştı.")
                stripped = line.strip()
                if not stripped or not stripped.startswith(b"{"):
                    continue
                payload = json.loads(stripped)
                if not isinstance(payload, dict) or payload.get("jsonrpc") != "2.0":
                    raise GeminiCliError("Gemini CLI geçersiz ACP iletisi gönderdi.")
                self._enqueue(payload)
        except (OSError, ValueError, RecursionError, GeminiCliError) as exc:
            self._enqueue(exc)

    def _drain_errors(self) -> None:
        assert self.process is not None and self.process.stderr is not None
        while self.process.stderr.read(4096):
            pass

    def _send(self, payload: dict[str, Any]) -> None:
        assert self.process is not None and self.process.stdin is not None
        encoded = (json.dumps({"jsonrpc": "2.0", **payload}, ensure_ascii=False) + "\n").encode("utf-8")
        self.process.stdin.write(encoded)
        self.process.stdin.flush()

    def _permission(self, params: dict[str, Any]) -> dict[str, Any]:
        tool = params.get("toolCall", {})
        options = params.get("options", [])
        if not isinstance(tool, dict) or not isinstance(options, list) or any(
            not isinstance(option, dict) for option in options
        ):
            raise GeminiCliError("Gemini CLI izin şeması geçersiz.")
        allow = next(
            (opt for opt in options if opt.get("kind") == "allow_once"),
            None,
        )
        permitted_mode = self.mode == "agent" or tool.get("kind") in {"read", "search"}
        approved = False
        if self.session_id is None or params.get("sessionId") != self.session_id:
            raise GeminiCliError("Gemini CLI izin isteği etkin oturumla eşleşmiyor.")
        if len(json.dumps(params, ensure_ascii=False)) > 48_000:
            self.emit({
                "type": "progress",
                "message": "Gemini CLI izin önizlemesi boyut sınırını aştı; işlem reddedildi.",
                "status": "error",
            })
        elif allow is not None and permitted_mode:
            approved = self.approve(
                "Gemini CLI / " + str(tool.get("title", "Araç izni"))[:180],
                {
                    "workspace": self.workspace,
                    "tool": tool,
                    "warning": (
                        "Bu yalnız bu çağrı için izindir; Gemini CLI sandbox değildir. "
                        "İşlem etkileri otomatik geri alınmaz."
                    ),
                },
            )
        check_cancelled(self.cancelled)
        if approved and allow is not None:
            return {"outcome": {"outcome": "selected", "optionId": allow["optionId"]}}
        return {"outcome": {"outcome": "cancelled"}}

    def _notification(self, params: dict[str, Any]) -> None:
        if self.session_id is None:
            return
        if params.get("sessionId") != self.session_id:
            raise GeminiCliError("Gemini CLI bildirimi etkin oturumla eşleşmiyor.")
        update = params.get("update", {})
        if not isinstance(update, dict):
            raise GeminiCliError("Gemini CLI bildirim şeması geçersiz.")
        kind = update.get("sessionUpdate")
        if kind == "agent_message_chunk":
            content = update.get("content", {})
            text = content.get("text") if isinstance(content, dict) and content.get("type") == "text" else None
            if isinstance(text, str):
                if len(self.answer) + len(text) > 64_000:
                    raise GeminiCliError("Gemini CLI yanıtı 64.000 karakter sınırını aştı; işlem durduruldu.")
                self.answer += text
                self.emit({"type": "token", "content": text})
        elif kind in {"tool_call", "tool_call_update"}:
            tool_id = update.get("toolCallId")
            if not isinstance(tool_id, str):
                raise GeminiCliError("Gemini CLI araç kimliği geçersiz.")
            if tool_id not in self.tools and len(self.tools) >= 64:
                raise GeminiCliError("Gemini CLI 64 araç çağrısı sınırına ulaştı; önceki etkiler geri alınmadı.")
            prior = self.tools.get(tool_id, {})
            item = {
                "name": "Gemini CLI / " + str(update.get("title", prior.get("title", tool_id)))[:180],
                "title": update.get("title", prior.get("title", tool_id)),
                "status": update.get("status", prior.get("status", "running")),
                "result": compact_result(update),
            }
            self.tools[tool_id] = item
            self.emit({"type": "progress", "message": item["name"], "status": item["status"], "result": item})

    def _request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        self.sequence += 1
        request_id = self.sequence
        self._send({"id": request_id, "method": method, "params": params})
        while True:
            check_cancelled(self.cancelled)
            if time.monotonic() >= self.deadline:
                raise GeminiCliError("Gemini CLI süre sınırına ulaştı; süreç kapatıldı.")
            try:
                payload = self.incoming.get(timeout=0.1)
            except queue.Empty:
                continue
            if payload is None:
                raise GeminiCliError(
                    "Gemini CLI ACP bağlantısı yanıt tamamlanmadan kapandı; API anahtarını/kurulumu kontrol edin."
                )
            if isinstance(payload, Exception):
                raise GeminiCliError(f"Gemini CLI ACP okunamadı: {payload}") from payload
            if "method" in payload:
                rpc_params = payload.get("params", {})
                if not isinstance(rpc_params, dict):
                    raise GeminiCliError("Gemini CLI ACP parametreleri nesne değil.")
                if "id" in payload:
                    if payload["method"] == "session/request_permission":
                        result = self._permission(rpc_params)
                        self._send({"id": payload["id"], "result": result})
                    else:
                        self._send({
                            "id": payload["id"],
                            "error": {"code": -32601, "message": "Client file/terminal methods are not supported."},
                        })
                elif payload["method"] == "session/update":
                    self._notification(rpc_params)
                continue
            if payload.get("id") != request_id:
                raise GeminiCliError("Gemini CLI beklenmeyen ACP yanıt kimliği gönderdi.")
            if "error" in payload:
                error = payload["error"]
                if not isinstance(error, dict):
                    raise GeminiCliError("Gemini CLI ACP hata şeması geçersiz.")
                raise GeminiCliRpcError(method, error.get("code"), error.get("message"))
            result = payload.get("result")
            if not isinstance(result, dict):
                raise GeminiCliError("Gemini CLI ACP sonucu nesne değil.")
            return result

    def run(
        self,
        workspace: Path,
        prompt: str | None = None,
        mode: str = "ask",
        *,
        check_session: bool = False,
        model: str | None = None,
    ) -> dict[str, Any]:
        if mode not in {"ask", "plan", "agent"}:
            raise ValueError("Geçersiz Gemini CLI modu.")
        workspace = validate_attachment_path(workspace)
        if not workspace.is_dir():
            raise ValueError("Gemini CLI için mevcut bir çalışma klasörü seçin.")
        if prompt is not None and (not prompt.strip() or len(prompt) > 48_000):
            raise ValueError("Gemini CLI istemi boş olamaz ve 48.000 karakteri aşamaz.")
        if model is not None and (
            not isinstance(model, str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}", model)
        ):
            raise ValueError("Gemini CLI model kimliği geçersiz.")
        if check_session and prompt is not None:
            raise ValueError("Gemini CLI oturum kontrolü istem gönderemez.")

        self.workspace, self.mode = str(workspace), mode
        self.deadline = time.monotonic() + self.timeout
        args = command(self.root)
        env = _isolated_env(self.root)
        cli_flags = ["--acp", "--approval-mode", "default" if mode == "agent" else "plan"]
        if model:
            cli_flags.append(f"--model={model}")

        job = ProcessJob()
        readers: list[threading.Thread] = []
        finished = False
        try:
            check_cancelled(self.cancelled)
            self.process = subprocess.Popen(
                [*args, *cli_flags],
                cwd=workspace,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            try:
                job.assign(self.process.pid)
            except OSError:
                self.process.kill()
                self.process.wait(timeout=10)
                raise
            readers = [threading.Thread(target=target, daemon=True) for target in (self._read, self._drain_errors)]
            for reader in readers:
                reader.start()

            initialized = self._request(
                "initialize",
                {
                    "protocolVersion": 1,
                    "clientInfo": {"name": "deeppanda-qt", "version": "1.0.0"},
                    "clientCapabilities": {
                        "fs": {"readTextFile": False, "writeTextFile": False},
                        "terminal": False,
                    },
                },
            )
            ver = installed_version(self.root)
            probe = {
                "installed": True,
                "protocol": initialized.get("protocolVersion", 1),
                "version": ver,
                "authentication_verified": False,
                "session_ready": False,
                "model_response_verified": False,
                "api_key_present": bool(env.get("GEMINI_API_KEY")),
                "agent": (initialized.get("agentInfo") or {}).get("name", "gemini-cli"),
            }
            if prompt is None and not check_session:
                finished = True
                return probe

            try:
                session = self._request("session/new", {"cwd": str(workspace), "mcpServers": []})
            except GeminiCliRpcError as exc:
                if not check_session:
                    raise
                finished = True
                return {
                    **probe,
                    "error": str(exc),
                    "error_code": exc.code,
                    "error_method": exc.method,
                    "error_reason": exc.reason,
                }
            self.session_id = session.get("sessionId")
            if not isinstance(self.session_id, str) or not self.session_id:
                raise GeminiCliError("Gemini CLI oturum kimliği döndürmedi.")
            if check_session:
                finished = True
                return {**probe, "session_ready": True, "session_id": self.session_id}

            result = self._request(
                "session/prompt",
                {"sessionId": self.session_id, "prompt": [{"type": "text", "text": prompt}]},
            )
            stop_reason = result.get("stopReason")
            if stop_reason not in {"end_turn", None} and not self.answer.strip():
                raise GeminiCliError(f"Gemini CLI turu tamamlanmadı: {stop_reason}.")
            if not self.answer.strip():
                raise GeminiCliError("Gemini CLI boş yanıt döndürdü.")
            finished = True
            return {
                "answer": self.answer,
                "gemini_cli_session_id": self.session_id,
                "provider": "gemini_cli",
                "model": model or "gemini-cli-default",
                "authentication_verified": True,
                "model_response_verified": True,
                "tools_used": [{"name": item["name"], "status": item["status"]} for item in self.tools.values()],
            }
        finally:
            self.stopped.set()
            if finished and self.process is not None and self.process.stdin is not None:
                self.process.stdin.close()
                try:
                    self.process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    pass
            job.close()
            if self.process is not None:
                self.process.wait(timeout=10)
            for reader in readers:
                reader.join(timeout=2)
            if self.process is not None:
                for stream in (self.process.stdin, self.process.stdout, self.process.stderr):
                    if stream is not None:
                        stream.close()
