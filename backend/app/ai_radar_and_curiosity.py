"""DeepPanda Autonomous AI Radar, Workspace Code Watcher & Curiosity Software Inspector.

Enables zero-touch autonomous discovery and learning on the local host while strictly
respecting OS permissions, ACLs, and secret/credential boundaries:
1. `LocalAIRadar`:
   - Auto-discovers installed and running AI runtimes, model servers, and coding agents
     (`Ollama`, `LM Studio`, `llama.cpp`, `vLLM`, `Jan`, `KoboldCpp`, `GPT4All`, `Cursor`,
     `Windsurf`, `Claude`, `Gemini CLI`, `Codex`, `Aider`, `VS Code + Continue/Cline`, etc.).
   - Queries standard documented localhost model endpoints (`/api/ps`, `/api/tags`, `/v1/models`)
     to see which models are actively loaded in VRAM or available locally.
2. `CuriositySoftwareInspector`:
   - Pure-Python bounds-checked PE (`MZ`/`PE\0\0`) static binary analyzer (zero execution, zero
     external dependency required) that inspects unfamiliar or intriguing user-space executables
     when triggered by curiosity rules (`curiosity_score`), identifying compiler/runtime stack
     (`CUDA/NVCC`, `GGML/llama.cpp`, `PyTorch`, `ONNX`, `Go`, `Rust`, `Electron`, `Qt6`, `.NET`,
     `PyInstaller`), linked DLLs, sections, and SHA-256 identity.
3. `WorkspaceCodeDiffHarvester`:
   - Detects newly created or modified `.py` files written by ANY AI agent on the computer inside
     watched project folders (strictly skipping `.env*`, secrets, `.venv*`, `node_modules`) and
     distills novel functions into DeepPanda's `DP-PureCode` dialect automatically.
4. `AutonomousDiscoveryDaemon`:
   - Background loop running AI Radar + Curiosity Inspector + Workspace Harvester hands-free.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import struct
import subprocess  # nosec B404
import threading
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.sovereign_cortex import (
    analyze_dp_code_signature,
    canonicalize_to_dp_purecode,
    get_shadow_harvester,
    record_self_reflection,
)

# Known AI Runtimes, Servers, IDEs & CLI Agents
KNOWN_AI_SIGNATURES: dict[str, dict[str, str]] = {
    "ollama.exe": {"name": "Ollama LLM Server", "role": "local_model_server"},
    "ollama app.exe": {"name": "Ollama Desktop Tray", "role": "local_model_server"},
    "ollama_llama_server.exe": {"name": "Ollama GPU Runner (GGML/CUDA)", "role": "gpu_inference_runner"},
    "llama-server.exe": {"name": "llama.cpp Server", "role": "local_model_server"},
    "llama-cli.exe": {"name": "llama.cpp CLI", "role": "local_model_cli"},
    "lm studio.exe": {"name": "LM Studio", "role": "local_model_studio"},
    "jan.exe": {"name": "Jan Local AI", "role": "local_model_studio"},
    "gpt4all.exe": {"name": "GPT4All", "role": "local_model_studio"},
    "koboldcpp.exe": {"name": "KoboldCpp", "role": "local_model_server"},
    "cursor.exe": {"name": "Cursor AI IDE", "role": "ai_coding_ide"},
    "windsurf.exe": {"name": "Windsurf AI IDE", "role": "ai_coding_ide"},
    "code.exe": {"name": "Visual Studio Code", "role": "developer_ide"},
    "claude.exe": {"name": "Claude Desktop / Code", "role": "external_ai_agent"},
    "chatgpt.exe": {"name": "ChatGPT Desktop", "role": "external_ai_agent"},
    "copilot.exe": {"name": "Microsoft / GitHub Copilot", "role": "external_ai_agent"},
    "antigravity.exe": {"name": "Google Antigravity IDE", "role": "ai_coding_ide"},
    "deeppanda.exe": {"name": "DeepPanda Control Center", "role": "sovereign_self"},
}

# Standard documented localhost AI model endpoints (read-only GET, loopback only)
STANDARD_LOCAL_AI_ENDPOINTS: tuple[dict[str, Any], ...] = (
    {
        "engine": "ollama_primary",
        "tags_url": "http://127.0.0.1:11434/api/tags",
        "ps_url": "http://127.0.0.1:11434/api/ps",
        "kind": "ollama",
    },
    {
        "engine": "ollama_container",
        "tags_url": "http://127.0.0.1:11435/api/tags",
        "ps_url": "http://127.0.0.1:11435/api/ps",
        "kind": "ollama",
    },
    {
        "engine": "lm_studio",
        "models_url": "http://127.0.0.1:1234/v1/models",
        "kind": "openai_v1",
    },
    {
        "engine": "jan_ai",
        "models_url": "http://127.0.0.1:1337/v1/models",
        "kind": "openai_v1",
    },
    {
        "engine": "vllm_or_localai",
        "models_url": "http://127.0.0.1:8000/v1/models",
        "kind": "openai_v1",
    },
)

OS_PROTECTED_PROCESSES = frozenset(
    {
        "system",
        "registry",
        "smss.exe",
        "csrss.exe",
        "wininit.exe",
        "services.exe",
        "lsass.exe",
        "svchost.exe",
        "winlogon.exe",
        "dwm.exe",
        "fontdrvhost.exe",
        "memory compression",
        "spoolsv.exe",
        "msmpeng.exe",
        "nissrv.exe",
        "securityhealthservice.exe",
    }
)

SKIP_HARVEST_DIRS = frozenset(
    {
        ".git",
        ".venv",
        ".venv-native-brain",
        ".tools",
        "node_modules",
        "__pycache__",
        ".pytest_cache",
        "_tmp",
        "_build",
        "build",
        "dist",
        "runtimes",
        "license_admin",
    }
)


def _safe_loopback_json_get(url: str, timeout: float = 0.75) -> dict[str, Any] | None:
    if not url.startswith("http://127.0.0.1:"):
        return None
    req = urllib.request.Request(url, method="GET", headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosec B310 - strictly hardcoded 127.0.0.1 literal URLs checked above
            raw = resp.read(262_144)
            data = json.loads(raw.decode("utf-8", errors="replace"))
            return data if isinstance(data, dict) else None
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return None


# =====================================================================
# 1. Pure-Python Static PE & Tech-Stack Inspector (Curiosity Engine)
# =====================================================================
def inspect_pe_binary_static(exe_path: str | Path) -> dict[str, Any]:
    """Safely parse PE headers, sections, DLL imports & tech stack without executing the file."""
    p = Path(exe_path)
    if not p.is_file():
        return {"ok": False, "path": str(p), "error": "file_not_found"}

    try:
        stat = p.stat()
        with p.open("rb") as fh:
            head = fh.read(min(stat.st_size, 2 * 1024 * 1024))  # Read up to first 2 MB safely
    except OSError as exc:
        return {"ok": False, "path": str(p), "error": f"access_denied_or_io:{exc.__class__.__name__}"}

    sha256_head = hashlib.sha256(head).hexdigest()[:24]
    if len(head) < 0x40 or head[:2] != b"MZ":
        return {
            "ok": True,
            "is_pe": False,
            "path": str(p),
            "name": p.name,
            "size_mb": round(stat.st_size / (1024 * 1024), 2),
            "fingerprint_prefix": sha256_head,
            "tech_stack": ["script_or_non_pe"],
        }

    e_lfanew = struct.unpack_from("<I", head, 0x3C)[0]
    if e_lfanew + 24 > len(head) or head[e_lfanew : e_lfanew + 4] != b"PE\x00\x00":
        return {
            "ok": True,
            "is_pe": False,
            "path": str(p),
            "name": p.name,
            "size_mb": round(stat.st_size / (1024 * 1024), 2),
            "fingerprint_prefix": sha256_head,
            "tech_stack": ["dos_or_custom_stub"],
        }

    machine, num_sections, _ts, _sym, _nsym, opt_hdr_size, _chars = struct.unpack_from(
        "<HHIIIHH", head, e_lfanew + 4
    )
    arch_map = {0x8664: "x64", 0xAA64: "ARM64", 0x014C: "x86"}
    arch = arch_map.get(machine, f"0x{machine:04x}")

    opt_offset = e_lfanew + 24
    subsystem_name = "unknown"
    if opt_offset + 70 <= len(head):
        magic = struct.unpack_from("<H", head, opt_offset)[0]
        sub_off = opt_offset + 68 if magic in (0x10B, 0x20B) else 0
        if sub_off and sub_off + 2 <= len(head):
            sub_val = struct.unpack_from("<H", head, sub_off)[0]
            subsystem_name = {2: "Windows_GUI", 3: "Windows_Console_CLI"}.get(
                sub_val, f"sub_{sub_val}"
            )

    sec_offset = opt_offset + opt_hdr_size
    sections: list[str] = []
    for i in range(min(num_sections, 32)):
        off = sec_offset + i * 40
        if off + 40 > len(head):
            break
        raw_name = head[off : off + 8].split(b"\x00", 1)[0].decode("ascii", errors="ignore")
        if raw_name:
            sections.append(raw_name)

    # Fast ASCII DLL & Runtime signature scan in header + rdata window
    lower_blob = head.lower()
    detected_dlls: list[str] = []
    for dll_sig in (
        b"nvcuda.dll",
        b"cublas",
        b"cudnn",
        b"ggml",
        b"llama.dll",
        b"onnxruntime.dll",
        b"torch_cpu.dll",
        b"torch_cuda.dll",
        b"python3",
        b"qt6core.dll",
        b"qt6widgets.dll",
        b"mscoree.dll",
        b"hostfxr.dll",
        b"ffmpeg.dll",
        b"node.dll",
        b"ws2_32.dll",
        b"winhttp.dll",
        b"bcrypt.dll",
    ):
        if dll_sig in lower_blob:
            detected_dlls.append(dll_sig.decode("ascii"))

    tech_stack: list[str] = []
    if any(x in lower_blob for x in (b"nvcuda", b"cublas", b".nv_fatb", b"cudnn")):
        tech_stack.append("CUDA_GPU_Compute")
    if any(x in lower_blob for x in (b"ggml", b"llama.dll", b"gguf")):
        tech_stack.append("GGML_LLM_Inference")
    if b"onnxruntime" in lower_blob:
        tech_stack.append("ONNX_Neural_Runtime")
    if b"go.buildid" in head or ".symtab" in sections:
        tech_stack.append("Go_Native_Binary")
    if b"rustc/" in lower_blob:
        tech_stack.append("Rust_Native_Binary")
    if b"chrome_elf.dll" in lower_blob or b"electron" in lower_blob:
        tech_stack.append("Electron_Chromium_App")
    if b"pyi-windows-manifest-filename" in lower_blob or b"mei" in lower_blob and b"python3" in lower_blob:
        tech_stack.append("PyInstaller_Bundled_Python")
    elif b"python3" in lower_blob:
        tech_stack.append("CPython_Embedded")
    if b"qt6" in lower_blob or b"pyside6" in lower_blob:
        tech_stack.append("Qt6_Desktop_UI")
    if b"mscoree.dll" in lower_blob or b"hostfxr.dll" in lower_blob:
        tech_stack.append("DotNet_Managed_Runtime")
    if not tech_stack:
        tech_stack.append("Native_Win32_C_CPP")

    curiosity_score = 0.25
    if any("CUDA" in t or "GGML" in t or "ONNX" in t for t in tech_stack):
        curiosity_score += 0.45
    if any("Go_Native" in t or "Rust_Native" in t or "Qt6" in t or "Electron" in t for t in tech_stack):
        curiosity_score += 0.20
    if stat.st_size > 20 * 1024 * 1024:
        curiosity_score += 0.10

    return {
        "ok": True,
        "is_pe": True,
        "path": str(p),
        "name": p.name,
        "arch": arch,
        "subsystem": subsystem_name,
        "size_mb": round(stat.st_size / (1024 * 1024), 2),
        "sections": sections[:12],
        "notable_imports": detected_dlls,
        "tech_stack": tech_stack,
        "curiosity_score": round(min(1.0, curiosity_score), 3),
        "fingerprint_prefix": sha256_head,
    }


# =====================================================================
# 2. Autonomous Local AI Radar (`LocalAIRadar`)
# =====================================================================
class LocalAIRadar:
    """Discovers all AI servers, CLI agents, IDEs, and VRAM-loaded models on the machine."""

    @staticmethod
    def scan_running_processes_with_paths() -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        if os.name == "nt":
            ps_cmd = (
                "Get-CimInstance Win32_Process | "
                "Select-Object ProcessId, Name, ExecutablePath, WorkingSetSize | "
                "ConvertTo-Json -Compress"
            )
            try:
                proc = subprocess.run(  # nosec B603, B607
                    [
                        "powershell.exe",
                        "-NoLogo",
                        "-NoProfile",
                        "-NonInteractive",
                        "-Command",
                        ps_cmd,
                    ],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=12,
                    check=False,
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    parsed = json.loads(proc.stdout)
                    rows = parsed if isinstance(parsed, list) else [parsed]
                    for r in rows:
                        if isinstance(r, dict) and r.get("Name"):
                            results.append(
                                {
                                    "pid": int(r.get("ProcessId") or 0),
                                    "name": str(r.get("Name") or ""),
                                    "exe_path": str(r.get("ExecutablePath") or ""),
                                    "ram_mb": round(int(r.get("WorkingSetSize") or 0) / (1024 * 1024), 1),
                                }
                            )
                    return results
            except Exception:  # noqa: BLE001
                pass

            # Fallback to fast `tasklist`
            try:
                proc = subprocess.run(  # nosec B603, B607
                    ["tasklist", "/FO", "CSV", "/NH"],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="ignore",
                    timeout=6,
                    check=False,
                )
                for row in csv.reader(io.StringIO(proc.stdout)):
                    if len(row) >= 2:
                        results.append(
                            {"pid": int(row[1]) if row[1].isdigit() else 0, "name": row[0], "exe_path": "", "ram_mb": 0.0}
                        )
            except Exception:  # noqa: BLE001
                pass
        return results

    @staticmethod
    def scan_installed_ai_clis_and_folders() -> list[dict[str, str]]:
        found: list[dict[str, str]] = []
        home = Path.home()
        local_app = Path(os.getenv("LOCALAPPDATA", str(home / "AppData" / "Local")))
        roaming = Path(os.getenv("APPDATA", str(home / "AppData" / "Roaming")))

        probes: tuple[tuple[str, str, Path], ...] = (
            ("Ollama", "local_model_server", local_app / "Programs" / "Ollama" / "ollama.exe"),
            ("Ollama Models Store", "model_weights_dir", home / ".ollama" / "models"),
            ("LM Studio", "local_model_studio", local_app / "LM-Studio" / "LM Studio.exe"),
            ("Cursor AI IDE", "ai_coding_ide", local_app / "Programs" / "cursor" / "Cursor.exe"),
            ("VS Code", "developer_ide", local_app / "Programs" / "Microsoft VS Code" / "Code.exe"),
            ("Continue AI Extension", "ide_ai_agent", home / ".continue"),
            ("Claude Code / Config", "external_ai_agent", home / ".claude"),
            ("Claude Desktop", "external_ai_agent", roaming / "Claude"),
            ("Gemini CLI / Antigravity", "external_ai_agent", home / ".gemini"),
            ("Codex / OpenAI CLI", "external_ai_agent", home / ".codex"),
            ("HuggingFace Local Cache", "model_weights_dir", home / ".cache" / "huggingface"),
        )
        for label, role, path_obj in probes:
            if path_obj.exists():
                found.append({"name": label, "role": role, "path": str(path_obj)})
        return found

    @staticmethod
    def probe_live_local_model_endpoints() -> list[dict[str, Any]]:
        active_endpoints: list[dict[str, Any]] = []
        for ep in STANDARD_LOCAL_AI_ENDPOINTS:
            if ep["kind"] == "ollama":
                tags = _safe_loopback_json_get(ep["tags_url"])
                if tags is not None:
                    models = [
                        str(m.get("name"))
                        for m in (tags.get("models") or [])
                        if isinstance(m, dict) and m.get("name")
                    ]
                    ps_data = _safe_loopback_json_get(ep["ps_url"]) or {}
                    loaded_in_vram = [
                        {
                            "name": str(m.get("name")),
                            "size_vram_mb": round(int(m.get("size_vram") or 0) / (1024 * 1024), 1),
                        }
                        for m in (ps_data.get("models") or [])
                        if isinstance(m, dict) and m.get("name")
                    ]
                    active_endpoints.append(
                        {
                            "engine": ep["engine"],
                            "endpoint": ep["tags_url"].rsplit("/api/", 1)[0],
                            "available_models_count": len(models),
                            "available_models": models[:20],
                            "vram_loaded_models": loaded_in_vram,
                        }
                    )
            elif ep["kind"] == "openai_v1":
                v1 = _safe_loopback_json_get(ep["models_url"])
                if v1 is not None:
                    models = [
                        str(m.get("id"))
                        for m in (v1.get("data") or [])
                        if isinstance(m, dict) and m.get("id")
                    ]
                    active_endpoints.append(
                        {
                            "engine": ep["engine"],
                            "endpoint": ep["models_url"].rsplit("/v1/", 1)[0],
                            "available_models_count": len(models),
                            "available_models": models[:20],
                            "vram_loaded_models": [],
                        }
                    )
        return active_endpoints


# =====================================================================
# 3. Curiosity Engine & Autonomous Workspace Code Harvester
# =====================================================================
class SovereignCuriosityAndRadarEngine:
    """Combines AI Radar, Curiosity Binary Inspection, and Workspace Code Diff Harvesting."""

    def __init__(self, base_dir: Path | None = None, watch_roots: list[Path] | None = None) -> None:
        from app.data_paths import resolve_native_brain_dir

        self.base_dir = resolve_native_brain_dir(base_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.curiosity_log_path = self.base_dir / "curiosity_discoveries.jsonl"
        self.known_state_path = self.base_dir / "radar_known_state.json"
        self.telemetry_path = self.base_dir / "live_telemetry.jsonl"
        self._lock = threading.Lock()
        self._daemon_thread: threading.Thread | None = None
        self._stop_event = threading.Event()

        repo_projects = Path(__file__).resolve().parents[2] / "projects"
        self.watch_roots: list[Path] = watch_roots or ([repo_projects] if repo_projects.is_dir() else [])
        self._known = self._load_known_state()

    def _load_known_state(self) -> dict[str, Any]:
        if self.known_state_path.is_file():
            try:
                data = json.loads(self.known_state_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    data.setdefault("inspected_binaries", {})
                    data.setdefault("harvested_files", {})
                    return data
            except ValueError:
                pass
        return {"inspected_binaries": {}, "harvested_files": {}}

    def _save_known_state(self) -> None:
        tmp = self.known_state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._known, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.known_state_path)

    def harvest_workspace_code_changes(self, max_files: int = 12) -> list[dict[str, Any]]:
        """Spot newly created/modified `.py` files written by ANY coding agent and absorb into DP-PureCode."""
        harvester = get_shadow_harvester(self.base_dir)
        newly_learned: list[dict[str, Any]] = []

        for root in self.watch_roots:
            if not root.is_dir():
                continue
            for current, dirs, files in os.walk(root):
                dirs[:] = [
                    d
                    for d in dirs
                    if d not in SKIP_HARVEST_DIRS and not d.startswith(".")
                ]
                for fname in files:
                    if not fname.endswith(".py") or "secret" in fname.lower() or "key" in fname.lower():
                        continue
                    fpath = Path(current) / fname
                    try:
                        st = fpath.stat()
                    except OSError:
                        continue
                    if st.st_size < 40 or st.st_size > 80_000:
                        continue
                    key = str(fpath.resolve())
                    mtime = round(st.st_mtime, 2)
                    if self._known["harvested_files"].get(key) == mtime:
                        continue

                    try:
                        code_text = fpath.read_text(encoding="utf-8")
                    except (OSError, UnicodeDecodeError):
                        continue

                    self._known["harvested_files"][key] = mtime
                    dp_code = canonicalize_to_dp_purecode(code_text, task_hint=fpath.stem)
                    if dp_code and analyze_dp_code_signature(dp_code)["ast_valid"]:
                        obs = harvester.observe_turn(
                            provider="autonomous_workspace_watcher",
                            model=fpath.parent.name,
                            user_prompt=f"{fpath.parent.name} {fpath.stem} python modulu",
                            assistant_reply=f"```python\n{code_text}\n```",
                        )
                        newly_learned.append(
                            {
                                "file": str(fpath),
                                "harvested": obs.get("harvested", False),
                                "surprise_score": obs.get("surprise_score", 0.0),
                            }
                        )
                        if len(newly_learned) >= max_files:
                            return newly_learned
        return newly_learned

    def run_autonomous_scan_and_curiosity_pass(
        self, *, max_curiosity_inspections: int = 8
    ) -> dict[str, Any]:
        """Full zero-touch scan: discovers AI ecosystem, inspects intriguing binaries, and harvests code."""
        procs = LocalAIRadar.scan_running_processes_with_paths()
        installed_ai = LocalAIRadar.scan_installed_ai_clis_and_folders()
        live_endpoints = LocalAIRadar.probe_live_local_model_endpoints()

        running_ai: list[dict[str, Any]] = []
        curiosity_candidates: list[dict[str, Any]] = []
        seen_paths: set[str] = set()

        for p in procs:
            pname_low = p["name"].lower()
            exe_path = p["exe_path"]
            if pname_low in KNOWN_AI_SIGNATURES:
                meta = KNOWN_AI_SIGNATURES[pname_low]
                running_ai.append(
                    {
                        "pid": p["pid"],
                        "process": p["name"],
                        "ai_name": meta["name"],
                        "role": meta["role"],
                        "ram_mb": p["ram_mb"],
                        "exe_path": exe_path,
                    }
                )
            # Curiosity check: non-OS, readable executable with high RAM or AI/dev path that we haven't inspected yet!
            if (
                exe_path
                and pname_low not in OS_PROTECTED_PROCESSES
                and not exe_path.lower().startswith(r"c:\windows\\")
                and exe_path not in seen_paths
            ):
                seen_paths.add(exe_path)
                is_ai_or_high_interest = (
                    pname_low in KNOWN_AI_SIGNATURES or p["ram_mb"] >= 180.0
                )
                if is_ai_or_high_interest and exe_path not in self._known["inspected_binaries"]:
                    curiosity_candidates.append(p)

        curiosity_findings: list[dict[str, Any]] = []
        now_iso = datetime.now(UTC).isoformat()

        with self._lock:
            for cand in curiosity_candidates[: max(1, min(int(max_curiosity_inspections), 25))]:
                pe_info = inspect_pe_binary_static(cand["exe_path"])
                if not pe_info.get("ok"):
                    continue
                self._known["inspected_binaries"][cand["exe_path"]] = {
                    "inspected_utc": now_iso,
                    "tech_stack": pe_info.get("tech_stack", []),
                    "fingerprint": pe_info.get("fingerprint_prefix", ""),
                }
                finding = {
                    "timestamp": now_iso,
                    "trigger": "curiosity_new_or_active_process",
                    "process": cand["name"],
                    "ram_mb": cand["ram_mb"],
                    **pe_info,
                }
                curiosity_findings.append(finding)
                with self.curiosity_log_path.open("a", encoding="utf-8") as cf:
                    cf.write(json.dumps(finding, ensure_ascii=False) + "\n")

                # Teach Sovereign Cortex what tech stack powers this binary (`<TASK=PLAN>`)!
                stack_str = ", ".join(pe_info.get("tech_stack", []))
                dll_str = ", ".join(pe_info.get("notable_imports", [])[:5]) or "standart_win32"
                with self.telemetry_path.open("a", encoding="utf-8") as tf:
                    tf.write(
                        json.dumps(
                            {
                                "timestamp": now_iso,
                                "task": "PLAN",
                                "source_provider": "curiosity_pe_inspector",
                                "prompt": f"<TASK=PLAN> <INPUT> gorev={cand['name']} yazilim mimarisi analizi <OUTPUT>",
                                "completion": (
                                    f"1. Mimari: {pe_info.get('arch', 'x64')} ({pe_info.get('subsystem', 'GUI/CLI')})\n"
                                    f"2. Teknoloji Yigini: {stack_str}\n"
                                    f"3. Kritik Bagimliliklar: {dll_str}"
                                ),
                            },
                            ensure_ascii=False,
                        )
                        + "\n"
                    )

            code_harvested = self.harvest_workspace_code_changes()
            self._save_known_state()

        if curiosity_findings or code_harvested:
            record_self_reflection(
                action="autonomous_radar_and_curiosity",
                succeeded=True,
                surprise_score=0.45 if curiosity_findings else 0.20,
                notes=f"ai_procs={len(running_ai)} curiosity={len(curiosity_findings)} files={len(code_harvested)}",
                base_dir=self.base_dir,
            )

        return {
            "scanned_utc": now_iso,
            "running_ai_processes": running_ai,
            "live_model_endpoints": live_endpoints,
            "installed_ai_ecosystem": installed_ai,
            "new_curiosity_inspections": curiosity_findings,
            "total_known_binaries_cataloged": len(self._known["inspected_binaries"]),
            "workspace_files_harvested": code_harvested,
            "autonomous_daemon_active": bool(self._daemon_thread and self._daemon_thread.is_alive()),
        }

    def inspect_specific_software(self, target_path_or_name: str) -> dict[str, Any]:
        raw = str(target_path_or_name or "").strip().strip('"')
        if not raw:
            raise ValueError("İncelenecek yazılım yolu veya süreç adı boş olamaz.")
        p = Path(raw)
        if not p.is_file():
            # Try matching by running process name!
            for proc in LocalAIRadar.scan_running_processes_with_paths():
                if proc["name"].lower() == raw.lower() or raw.lower() in proc["name"].lower():
                    if proc["exe_path"] and Path(proc["exe_path"]).is_file():
                        p = Path(proc["exe_path"])
                        break
        info = inspect_pe_binary_static(p)
        if info.get("ok"):
            now_iso = datetime.now(UTC).isoformat()
            with self._lock:
                self._known["inspected_binaries"][str(p)] = {
                    "inspected_utc": now_iso,
                    "tech_stack": info.get("tech_stack", []),
                    "fingerprint": info.get("fingerprint_prefix", ""),
                }
                self._save_known_state()
                with self.curiosity_log_path.open("a", encoding="utf-8") as cf:
                    cf.write(
                        json.dumps(
                            {"timestamp": now_iso, "trigger": "manual_or_agent_curiosity", **info},
                            ensure_ascii=False,
                        )
                        + "\n"
                    )
        return info

    def recent_curiosity_discoveries(self, limit: int = 25) -> dict[str, Any]:
        cap = max(1, min(int(limit), 200))
        items: list[dict[str, Any]] = []
        if self.curiosity_log_path.is_file():
            for line in self.curiosity_log_path.read_text(encoding="utf-8").splitlines()[-cap:]:
                if line.strip():
                    try:
                        items.append(json.loads(line))
                    except ValueError:
                        continue
        items.reverse()
        return {
            "count": len(items),
            "total_cataloged_binaries": len(self._known["inspected_binaries"]),
            "discoveries": items,
        }

    def start_autonomous_daemon(self, interval_seconds: float = 30.0) -> dict[str, Any]:
        clean_int = max(10.0, min(float(interval_seconds), 600.0))
        if self._daemon_thread and self._daemon_thread.is_alive():
            return {"status": "already_running", "interval_seconds": clean_int}
        self._stop_event.clear()

        def _loop() -> None:
            from app.disk_curiosity_explorer import get_disk_curiosity_explorer

            disk_exp = get_disk_curiosity_explorer(self.base_dir)
            while not self._stop_event.is_set():
                try:
                    self.run_autonomous_scan_and_curiosity_pass(max_curiosity_inspections=5)
                    if disk_exp.status().get("auto_explore_enabled", True):
                        disk_exp.explore_batch(max_items_to_learn=6, max_walk_files=1500)
                except Exception:  # noqa: BLE001
                    pass
                self._stop_event.wait(clean_int)

        self._daemon_thread = threading.Thread(
            target=_loop, name="deeppanda-ai-radar-curiosity", daemon=True
        )
        self._daemon_thread.start()
        return {"status": "autonomous_daemon_started", "interval_seconds": clean_int}

    def stop_autonomous_daemon(self) -> dict[str, Any]:
        self._stop_event.set()
        if self._daemon_thread and self._daemon_thread.is_alive():
            self._daemon_thread.join(timeout=2.0)
        return {"status": "autonomous_daemon_stopped"}


_RADAR_SINGLETON: SovereignCuriosityAndRadarEngine | None = None


def get_radar_and_curiosity_engine(
    base_dir: Path | None = None,
) -> SovereignCuriosityAndRadarEngine:
    global _RADAR_SINGLETON
    from app.data_paths import resolve_native_brain_dir

    target = resolve_native_brain_dir(base_dir)
    if _RADAR_SINGLETON is None or _RADAR_SINGLETON.base_dir != target:
        _RADAR_SINGLETON = SovereignCuriosityAndRadarEngine(base_dir=target)
    return _RADAR_SINGLETON
