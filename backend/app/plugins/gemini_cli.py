from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
from pathlib import Path
from typing import Any, ClassVar

from app.plugins.contracts import PluginManifest

logger = logging.getLogger(__name__)


class GeminiCliApprovalRequired(Exception):
    pass


class GeminiCliUnavailableError(Exception):
    pass


class GeminiCliExecutionError(Exception):
    pass


def _project_root() -> Path:
    env_root = os.getenv("WORKSPACE_ROOT", "").strip()
    if env_root:
        return Path(env_root).expanduser().resolve()
    return Path(__file__).resolve().parents[3]


def _read_cloud_env_gemini_key(root: Path) -> str:
    env_key = os.getenv("GEMINI_API_KEY", "").strip()
    if env_key:
        return env_key
    cloud_env = root / ".ai-next-cloud.env"
    if not cloud_env.is_file():
        return ""
    try:
        for raw_line in cloud_env.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            if key.strip() in {"GEMINI_API_KEY", "GOOGLE_API_KEY"}:
                cleaned = val.strip().strip("\"'")
                if cleaned:
                    return cleaned
    except OSError:
        pass
    try:
        from app.data_paths import (
            cloud_providers_shared_config_path,
            resolve_ai_data_dir,
        )

        for cp_file in (resolve_ai_data_dir() / "cloud-providers.json", cloud_providers_shared_config_path()):
            if cp_file.is_file():
                data = json.loads(cp_file.read_text(encoding="utf-8"))
                gem = data.get("gemini") if isinstance(data, dict) else None
                if isinstance(gem, dict) and isinstance(gem.get("api_key"), str) and gem["api_key"].strip():
                    return gem["api_key"].strip()
    except (OSError, ValueError):
        return ""
    return ""


def _resolve_node_and_bundle(root: Path) -> tuple[Path | None, Path | None, str]:
    custom_node = os.getenv("GEMINI_CLI_NODE", "").strip()
    custom_bundle = os.getenv("GEMINI_CLI_BUNDLE", "").strip()
    node_path: Path | None = Path(custom_node).expanduser() if custom_node else None
    if node_path is None:
        tools_pkg = root / "tools" / "package.json"
        node_ver = "24.22.2"
        if tools_pkg.is_file():
            try:
                pkg_data = json.loads(tools_pkg.read_text(encoding="utf-8"))
                node_ver = str(pkg_data.get("deeppanda", {}).get("nodeVersion") or node_ver)
            except (OSError, ValueError):
                pass
        cand = root / ".tools" / "runtime" / f"node-v{node_ver}-win-x64" / "node.exe"
        if cand.is_file():
            node_path = cand
        else:
            import shutil

            which_node = shutil.which("node")
            if which_node:
                node_path = Path(which_node)

    bundle_path: Path | None = (
        Path(custom_bundle).expanduser()
        if custom_bundle
        else (root / ".tools" / "gemini-cli" / "bundle" / "gemini.js")
    )
    version = ""
    pkg_json = root / ".tools" / "gemini-cli" / "package.json"
    if pkg_json.is_file():
        try:
            version = str(json.loads(pkg_json.read_text(encoding="utf-8")).get("version") or "")
        except (OSError, ValueError):
            version = ""
    return (
        node_path if node_path and node_path.is_file() else None,
        bundle_path if bundle_path and bundle_path.is_file() else None,
        version,
    )


class GeminiCliPlugin:
    """Local Gemini CLI bridge (headless JSON & ACP status) confined to workspace boundaries."""

    manifest = PluginManifest(
        plugin_id="gemini_cli",
        display_name="Gemini CLI",
        description=(
            "Yerel .tools/gemini-cli paketini durum, salt-okunur planlama ve onaylı headless JSON "
            "çalıştırma modlarıyla PluginGateway üzerinden sunar."
        ),
        actions=("status", "plan_task", "run_prompt"),
    )

    max_prompt_chars: ClassVar[int] = 24_000
    max_output_bytes: ClassVar[int] = 512_000

    def __init__(
        self,
        workspace_root: Path | None = None,
        runner: Any = None,
    ) -> None:
        self._workspace_root = workspace_root
        self._runner = runner

    def _root(self) -> Path:
        return (self._workspace_root or _project_root()).resolve()

    def _resolve_cwd(self, relative_dir: Any) -> Path:
        root = self._root()
        if relative_dir is None or relative_dir == "" or relative_dir == ".":
            return root
        if not isinstance(relative_dir, str) or len(relative_dir) > 260:
            raise ValueError("subdir geçerli bir göreli dizin yolu olmalıdır.")
        if relative_dir.startswith(("/", "\\")) or ":" in relative_dir or "\\" in relative_dir:
            raise ValueError("subdir yalnızca çalışma alanı içindeki ileri eğik çizgili göreli yol olabilir.")
        resolved = (root / relative_dir).resolve()
        try:
            resolved.relative_to(root)
        except ValueError as exc:
            raise ValueError("subdir çalışma alanı kökünün dışına çıkamaz.") from exc
        if not resolved.is_dir():
            raise ValueError("Belirtilen subdir dizini mevcut değil.")
        return resolved

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action == "status":
            return self._status()
        if action == "plan_task":
            return await self._execute(payload, force_plan=True)
        if action == "run_prompt":
            return await self._execute(payload, force_plan=False)
        raise ValueError(f"Unsupported gemini_cli action: {action}")

    def _status(self) -> dict[str, Any]:
        root = self._root()
        node_path, bundle_path, version = _resolve_node_and_bundle(root)
        state_dir = root / ".tools" / "gemini-cli-state"
        has_api_key = bool(_read_cloud_env_gemini_key(root))
        oauth_creds = (state_dir / ".gemini" / "oauth_creds.json").is_file() or (
            state_dir / "oauth_creds.json"
        ).is_file()
        installed = node_path is not None and bundle_path is not None
        return {
            "installed": installed,
            "version": version or ("bundled" if installed else ""),
            "node_ready": node_path is not None,
            "bundle_ready": bundle_path is not None,
            "bundle_relpath": ".tools/gemini-cli/bundle/gemini.js",
            "state_relpath": ".tools/gemini-cli-state",
            "api_key_configured": has_api_key,
            "oauth_session_present": oauth_creds,
            "ready": installed and (has_api_key or oauth_creds),
            "acp_supported": True,
            "setup_script": "setup-gemini-cli.ps1",
        }

    async def _execute(self, payload: dict[str, Any], *, force_plan: bool) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise GeminiCliApprovalRequired(
                "Gemini CLI dış model çağrısı ve çalışma alanı analizi için approved=true gereklidir."
            )
        prompt = payload.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > self.max_prompt_chars:
            raise ValueError(f"prompt 1 ile {self.max_prompt_chars} karakter arasında dolu bir metin olmalıdır.")
        model = payload.get("model")
        if model is not None and model != "":
            if not isinstance(model, str) or len(model) > 120 or any(ch.isspace() for ch in model):
                raise ValueError("model geçersiz biçimde verildi.")
        else:
            model = None

        allow_edits = False if force_plan else bool(payload.get("allow_edits", False))
        approval_mode = "auto_edit" if allow_edits else "plan"
        timeout_sec = payload.get("timeout_seconds", 120)
        if isinstance(timeout_sec, bool) or not isinstance(timeout_sec, int) or not 10 <= timeout_sec <= 300:
            raise ValueError("timeout_seconds 10 ile 300 arasında tam sayı olmalıdır.")

        cwd = self._resolve_cwd(payload.get("subdir"))
        root = self._root()
        node_path, bundle_path, version = _resolve_node_and_bundle(root)
        if node_path is None or bundle_path is None:
            raise GeminiCliUnavailableError(
                "Yerel Gemini CLI paketi kurulu değil. Önce .\\setup-gemini-cli.ps1 çalıştırın."
            )

        api_key = _read_cloud_env_gemini_key(root)
        state_dir = root / ".tools" / "gemini-cli-state"
        state_dir.mkdir(parents=True, exist_ok=True)
        oauth_creds = (state_dir / ".gemini" / "oauth_creds.json").is_file() or (
            state_dir / "oauth_creds.json"
        ).is_file()
        if not api_key and not oauth_creds:
            raise GeminiCliUnavailableError(
                "Gemini CLI için kimlik doğrulaması yok. Bulut Ayarları'ndan Gemini API anahtarı kaydedin "
                "veya Qt Sohbet > Gemini CLI girişi ile oturum açın."
            )

        cmd = [
            str(node_path),
            str(bundle_path),
            "--prompt",
            prompt.strip(),
            "--output-format",
            "json",
            "--approval-mode",
            approval_mode,
        ]
        if model:
            cmd.extend(["--model", model])

        env = {
            "SystemRoot": os.environ.get("SystemRoot", r"C:\Windows"),
            "TEMP": str(state_dir / "tmp"),
            "TMP": str(state_dir / "tmp"),
            "HOME": str(state_dir),
            "USERPROFILE": str(state_dir),
            "GEMINI_CLI_HOME": str(state_dir),
            "GEMINI_SANDBOX": "false",
            "NO_COLOR": "1",
            "CI": "1",
            "PATH": f"{node_path.parent}{os.pathsep}{os.environ.get('SystemRoot', r'C:\Windows')}\\System32",
        }
        (state_dir / "tmp").mkdir(parents=True, exist_ok=True)
        if api_key:
            env["GEMINI_API_KEY"] = api_key

        if self._runner is not None:
            completed = await asyncio.to_thread(self._runner, cmd, cwd, env, timeout_sec)
        else:
            completed = await asyncio.to_thread(
                self._run_subprocess, cmd, cwd, env, timeout_sec
            )

        returncode, stdout_text, stderr_text = completed
        parsed: dict[str, Any] | None = None
        stripped = stdout_text.strip()
        if stripped:
            try:
                candidate = json.loads(stripped)
                if isinstance(candidate, dict):
                    parsed = candidate
            except ValueError:
                # Extract trailing JSON object if CLI emitted startup lines before JSON
                brace_idx = stripped.find("{")
                if brace_idx >= 0:
                    try:
                        candidate = json.loads(stripped[brace_idx:])
                        if isinstance(candidate, dict):
                            parsed = candidate
                    except ValueError:
                        parsed = None

        if returncode != 0:
            err_detail = ""
            if parsed and isinstance(parsed.get("error"), dict):
                err_detail = str(parsed["error"].get("message") or "")
            if not err_detail:
                err_detail = (stderr_text.strip() or stripped)[:600]
            raise GeminiCliExecutionError(
                f"Gemini CLI hata kodu {returncode} ile sonlandı: {err_detail or 'ayrıntı yok'}"
            )

        response_text = str(parsed.get("response") if parsed and "response" in parsed else stripped)
        return {
            "status": "ok",
            "provider": "gemini_cli",
            "version": version,
            "approval_mode": approval_mode,
            "model": model or "default",
            "cwd": "." if cwd == root else cwd.relative_to(root).as_posix(),
            "response": response_text[:64_000],
            "stats": parsed.get("stats", {}) if parsed else {},
        }

    def _run_subprocess(
        self, cmd: list[str], cwd: Path, env: dict[str, str], timeout_sec: int
    ) -> tuple[int, str, str]:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = subprocess.run(
                cmd,
                cwd=cwd,
                env=env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=timeout_sec,
                check=False,
                creationflags=creationflags,
            )
        except subprocess.TimeoutExpired as exc:
            raise GeminiCliExecutionError(f"Gemini CLI {timeout_sec} sn süre sınırını aştı.") from exc
        except OSError as exc:
            raise GeminiCliUnavailableError(f"Gemini CLI başlatılamadı: {exc}") from exc

        out = proc.stdout[: self.max_output_bytes].decode("utf-8", errors="replace")
        err = proc.stderr[: self.max_output_bytes].decode("utf-8", errors="replace")
        return proc.returncode, out, err
