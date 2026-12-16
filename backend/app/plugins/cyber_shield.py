"""DeepPanda AI Next — Ultra Cyber Shield (Continuous Purple-Team Monitor & Notifier).

Arka planda ve isteğe bağlı anlık taramalarda bilgisayarı (ağ bağlantıları / ters kabuk & C2
portları, çalışan süreç komut satırları + YARA IOC imzaları, başlangıç/kalıcılık anahtarları,
maruz kalmış 0.0.0.0 dinleyiciler ve Prompt Injection / Jailbreak / DLP kalıpları) sürekli
izler; gerçek ve tekilleştirilmiş (deduplicated) şüpheli bulguları anında `notifications`
merkezi aracılığıyla canlı bildirim olarak iletir.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import subprocess
import threading
import time
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

from app.data_paths import resolve_ai_data_dir
from app.plugins.contracts import PluginManifest
from app.plugins.worker_lifecycle import drain_registered_workers, run_thread
from app.yara_engine import BUILTIN_YARA_RULES, parse_yara_source, scan_bytes_with_yara

if TYPE_CHECKING:
    from app.plugins.gateway import PluginGateway

logger = logging.getLogger(__name__)

_SUSPICIOUS_C2_PORTS: frozenset[int] = frozenset(
    {1337, 4444, 4445, 5555, 6666, 6667, 9001, 12345, 31337}
)
_DEV_SENSITIVE_PORTS: frozenset[int] = frozenset(
    {3306, 5432, 6333, 6379, 7135, 8787, 11434, 27017}
)
_LOOPBACK_ADDRS: frozenset[str] = frozenset({"127.0.0.1", "::1", "localhost"})
_WILDCARD_ADDRS: frozenset[str] = frozenset({"0.0.0.0", "::", "*"})

_LOLBIN_SUSPICIOUS_RE = re.compile(
    r"(?:powershell[^\n]{0,120}(?:\s-e(?:nc(?:odedcommand)?)?(?=\s|$)|\bfrombase64string\b|\biex\b|\binvoke-expression\b|"
    r"\bdownloadstring\b|net\.webclient)|"
    r"cmd\.exe\s+/c[^\n]{0,120}(?:powershell|curl|bitsadmin|certutil\s+-urlcache)|"
    r"(?:nc|ncat|netcat)[^\n]{0,60}\s+-e\s+|"
    r"mshta(?:\.exe)?\s+https?://|"
    r"rundll32(?:\.exe)?[^\n]{0,80}(?:javascript:|http://)|"
    r"bash\s+-i\s+>&\s+/dev/tcp/|python[^\n]{0,60}pty\.spawn\()",
    re.IGNORECASE,
)
_TEMP_EXEC_RE = re.compile(
    r"(?:\\appdata\\local\\temp\\|\\windows\\temp\\|/tmp/)[^\\/\s\"']+\.(?:exe|bat|cmd|ps1|vbs|hta|scr)",
    re.IGNORECASE,
)
_CREDENTIAL_REDACT_RE = re.compile(
    r"\b(?:sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})\b"
)
_PERSISTENCE_SUSPICIOUS_RE = re.compile(
    r"(?:\\appdata\\local\\temp\\|\\windows\\temp\\|powershell[^\n]{0,80}-enc|frombase64string|"
    r"mshta\s+http|wscript[^\n]{0,80}\.vbs|curl\s+http|bitsadmin)",
    re.IGNORECASE,
)

MAX_STORED_FINDINGS = 250


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _safe_excerpt(text: str, limit: int = 180) -> str:
    masked = _CREDENTIAL_REDACT_RE.sub("[REDACTED_TOKEN]", str(text or ""))
    return re.sub(r"\s+", " ", masked).strip()[:limit]


def _parse_json_list_output(raw_stdout: str) -> list[dict[str, Any]]:
    cleaned = str(raw_stdout or "").strip()
    if not cleaned:
        return []
    try:
        parsed = json.loads(cleaned)
    except ValueError:
        return []
    if isinstance(parsed, dict):
        return [parsed]
    if isinstance(parsed, list):
        return [item for item in parsed if isinstance(item, dict)]
    return []


class CyberShieldApprovalRequired(Exception):
    """Raised when destructive/state-clearing shield actions run without `approved=true`."""


class CyberShieldPlugin:
    """Continuous multi-sensor host & AI security watcher emitting deduplicated alerts."""

    manifest = PluginManifest(
        plugin_id="cyber_shield",
        display_name="Ultra Siber Güvenlik Katmanı & Sürekli Tehdit Avcısı",
        description=(
            "Bilgisayarı ağ portları/ters kabuk (C2), süreç komut satırları + YARA IOC kuralları, "
            "kalıcılık anahtarları ve Prompt Injection/DLP kalıplarıyla sürekli izleyerek şüpheli "
            "durumlarda anında tekilleştirilmiş güvenlik bildirimi üretir."
        ),
        actions=(
            "status",
            "scan_now",
            "findings",
            "inspect_text",
            "configure_daemon",
            "clear_findings",
        ),
    )

    def __init__(
        self,
        gateway: PluginGateway | None = None,
        *,
        state_dir: Path | None = None,
        network_collector: Any = None,
        process_collector: Any = None,
        persistence_collector: Any = None,
        cooldown_sec: int = 1800,
    ) -> None:
        self.gateway = gateway
        data_dir = resolve_ai_data_dir()
        self.state_dir = (state_dir or data_dir / "cyber_shield").resolve()
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self._state_file = self.state_dir / "shield_state.json"
        self._network_collector = network_collector or self._default_collect_network
        self._process_collector = process_collector or self._default_collect_processes
        self._persistence_collector = persistence_collector or self._default_collect_persistence
        self._cooldown_sec = max(10, int(cooldown_sec))
        self._lock = threading.Lock()
        self._workers: set[asyncio.Task[None]] = set()
        self._daemon_enabled = False
        self._daemon_interval = 90
        self._compiled_yara = parse_yara_source(BUILTIN_YARA_RULES)

    async def drain_workers(self) -> None:
        self._daemon_enabled = False
        await drain_registered_workers(self._workers)

    async def stop_daemon(self) -> None:
        await self.drain_workers()

    def start_daemon_sync(self, *, interval_sec: int = 90) -> bool:
        """Auto-start background shield monitor when an asyncio event loop is running."""
        interval = max(15, min(3600, int(interval_sec)))
        if self._daemon_enabled and any(not t.done() for t in self._workers):
            return False
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return False
        self._daemon_enabled = True
        self._daemon_interval = interval
        self._write_daemon_state(enabled=True, interval_sec=interval)
        task = loop.create_task(self._daemon_loop())
        self._workers.add(task)
        task.add_done_callback(self._workers.discard)
        return True

    def _read_state(self) -> dict[str, Any]:
        default_state: dict[str, Any] = {
            "daemon_enabled": self._daemon_enabled,
            "interval_sec": self._daemon_interval,
            "sweep_count": 0,
            "last_sweep_at": None,
            "last_risk_level": "clean",
            "findings": [],
            "notified_keys": {},
        }
        if not self._state_file.is_file():
            return default_state
        try:
            raw = json.loads(self._state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return default_state
        if not isinstance(raw, dict):
            return default_state
        default_state.update(raw)
        if not isinstance(default_state.get("findings"), list):
            default_state["findings"] = []
        if not isinstance(default_state.get("notified_keys"), dict):
            default_state["notified_keys"] = {}
        return default_state

    def _write_state(self, state: dict[str, Any]) -> None:
        state["findings"] = list(state.get("findings", []))[-MAX_STORED_FINDINGS:]
        self.state_dir.mkdir(parents=True, exist_ok=True)
        tmp = self._state_file.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self._state_file)

    def _write_daemon_state(self, *, enabled: bool, interval_sec: int) -> None:
        with self._lock:
            state = self._read_state()
            state["daemon_enabled"] = enabled
            state["interval_sec"] = interval_sec
            self._write_state(state)

    @staticmethod
    def _default_collect_network() -> list[dict[str, Any]]:
        if os.name != "nt":
            return []
        ps_cmd = (
            "Get-NetTCPConnection -ErrorAction SilentlyContinue | "
            "Where-Object { $_.State -in 'Listen','Established','SynSent' } | "
            "Select-Object -First 250 LocalAddress,LocalPort,RemoteAddress,RemotePort,"
            "@{N='State';E={$_.State.ToString()}},OwningProcess | ConvertTo-Json -Compress"
        )
        try:
            proc = subprocess.run(  # nosec B603
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=6,
                check=False,
            )
            return _parse_json_list_output(proc.stdout)
        except (OSError, subprocess.SubprocessError):
            return []

    @staticmethod
    def _default_collect_processes() -> list[dict[str, Any]]:
        if os.name != "nt":
            return []
        ps_cmd = (
            "Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | "
            "Select-Object -First 250 ProcessId,Name,ExecutablePath,CommandLine | ConvertTo-Json -Compress"
        )
        try:
            proc = subprocess.run(  # nosec B603
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=8,
                check=False,
            )
            return _parse_json_list_output(proc.stdout)
        except (OSError, subprocess.SubprocessError):
            return []

    @staticmethod
    def _default_collect_persistence() -> list[dict[str, Any]]:
        if os.name != "nt":
            return []
        entries: list[dict[str, Any]] = []
        run_keys = (
            "HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run",
            "HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\RunOnce",
        )
        for rk in run_keys:
            try:
                proc = subprocess.run(  # nosec B603
                    ["reg", "query", rk],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=4,
                    check=False,
                )
                if proc.returncode != 0:
                    continue
                for line in (proc.stdout or "").splitlines():
                    stripped = line.strip()
                    if not stripped or stripped.startswith("HKEY_"):
                        continue
                    parts = re.split(r"\s{2,}|\t+", stripped, maxsplit=2)
                    if len(parts) == 3 and parts[1].startswith("REG_"):
                        entries.append({"location": rk, "name": parts[0], "value": parts[2]})
            except (OSError, subprocess.SubprocessError):
                continue
        return entries

    @staticmethod
    def _make_finding(
        *,
        category: str,
        severity: str,
        title: str,
        detail: str,
        target: str,
        recommendation: str,
        indicator: str,
    ) -> dict[str, Any]:
        raw_key = f"{category}|{indicator}|{target}"
        finding_key = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:16]
        return {
            "finding_key": finding_key,
            "category": category,
            "severity": severity if severity in {"info", "warning", "critical"} else "warning",
            "title": _safe_excerpt(title, 160),
            "detail": _safe_excerpt(detail, 500),
            "target": _safe_excerpt(target, 160),
            "indicator": _safe_excerpt(indicator, 120),
            "recommendation": _safe_excerpt(recommendation, 260),
            "detected_at": _now_iso(),
        }

    def _analyze_host_telemetry(
        self,
        *,
        connections: list[dict[str, Any]],
        processes: list[dict[str, Any]],
        persistence: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        findings: list[dict[str, Any]] = []
        self_pid = os.getpid()
        pid_to_name: dict[int, str] = {}
        for p in processes:
            try:
                pid = int(p.get("ProcessId") or 0)
            except (TypeError, ValueError):
                pid = 0
            if pid:
                pid_to_name[pid] = str(p.get("Name") or "")

        # 1. Analyze TCP sockets: suspicious outbound C2/reverse shell ports & wildcard listeners
        for conn in connections:
            local_addr = str(conn.get("LocalAddress") or "").strip()
            remote_addr = str(conn.get("RemoteAddress") or "").strip()
            state_str = str(conn.get("State") or "").strip().lower()
            try:
                local_port = int(conn.get("LocalPort") or 0)
            except (TypeError, ValueError):
                local_port = 0
            try:
                remote_port = int(conn.get("RemotePort") or 0)
            except (TypeError, ValueError):
                remote_port = 0
            try:
                pid = int(conn.get("OwningProcess") or 0)
            except (TypeError, ValueError):
                pid = 0
            proc_name = pid_to_name.get(pid, f"pid:{pid}" if pid else "unknown")

            if (
                state_str in {"established", "synsent"}
                and remote_port in _SUSPICIOUS_C2_PORTS
                and remote_addr not in _LOOPBACK_ADDRS
                and remote_addr
            ):
                findings.append(
                    self._make_finding(
                        category="reverse_shell_or_c2_port",
                        severity="critical",
                        title=f"Şüpheli C2 / Reverse Shell Bağlantısı: {remote_addr}:{remote_port}",
                        detail=f"Süreç `{proc_name}` (PID {pid}) bilinen C2/ters kabuk portu {remote_port} üzerinden {remote_addr} hedefine bağlı.",
                        target=f"{proc_name} (PID {pid})",
                        indicator=f"{remote_addr}:{remote_port}",
                        recommendation="Süreci ve komut satırını inceleyin; yetkisizse ağı izole edip YARA taraması başlatın.",
                    )
                )

            if state_str == "listen" and local_port in _DEV_SENSITIVE_PORTS and local_addr in _WILDCARD_ADDRS:
                findings.append(
                    self._make_finding(
                        category="exposed_non_loopback_listener",
                        severity="warning",
                        title=f"Genel Arayüze Açık Geliştirme/Veri Portu: {local_addr}:{local_port}",
                        detail=f"`{proc_name}` (PID {pid}) {local_port} portunu `127.0.0.1` yerine `{local_addr}` üzerinde dinliyor.",
                        target=f"{proc_name}:{local_port}",
                        indicator=f"{local_addr}:{local_port}",
                        recommendation="Yerel servisleri yalnızca `127.0.0.1` (localhost) arayüzüne bağlayın ve rate-limit uygulayın.",
                    )
                )

        # 2. Analyze processes: LOLBins, Temp DROPPERS, and YARA rules (skipping self-PID & pytest test runner)
        for proc in processes:
            try:
                pid = int(proc.get("ProcessId") or 0)
            except (TypeError, ValueError):
                pid = 0
            if pid == self_pid:
                continue
            name = str(proc.get("Name") or "process").strip()
            exe_path = str(proc.get("ExecutablePath") or "").strip()
            cmdline = str(proc.get("CommandLine") or "").strip()
            combined = f"{name}\n{exe_path}\n{cmdline}".strip()
            if not cmdline and not exe_path:
                continue
            cmd_low = cmdline.lower()
            if (
                "pytest" in cmd_low
                or "deeppanda agentic al" in cmd_low
                or "get-nettcpconnection -erroraction silentlycontinue" in cmd_low
                or "get-ciminstance win32_process -erroraction silentlycontinue" in cmd_low
            ):
                continue

            yara_hits = scan_bytes_with_yara(combined.encode("utf-8", errors="ignore"), self._compiled_yara)
            if yara_hits:
                top_rule = yara_hits[0]["rule"]
                sev = "critical" if yara_hits[0].get("severity") == "critical" else "warning"
                findings.append(
                    self._make_finding(
                        category="yara_process_ioc",
                        severity=sev,
                        title=f"Süreçte YARA IOC İmzası: {top_rule} ({name})",
                        detail=f"`{name}` (PID {pid}) komut satırında `{top_rule}` YARA kuralı tetiklendi: {_safe_excerpt(cmdline or exe_path, 140)}",
                        target=f"{name} (PID {pid})",
                        indicator=top_rule,
                        recommendation="Süreci doğrulayın, ikili dosyayı `binary_analysis` ile statik taramadan geçirin.",
                    )
                )
            elif _LOLBIN_SUSPICIOUS_RE.search(cmdline):
                findings.append(
                    self._make_finding(
                        category="suspicious_lolbin_execution",
                        severity="critical",
                        title=f"Şüpheli LOLBin / Kodlanmış Kabuk Komutu ({name})",
                        detail=f"`{name}` (PID {pid}) üzerinde şüpheli LOLBin veya ters kabuk deseni görüldü: {_safe_excerpt(cmdline, 160)}",
                        target=f"{name} (PID {pid})",
                        indicator="lolbin_pattern",
                        recommendation="EncodedCommand/WebClient veya ters kabuk kaynağını doğrulayıp yetkisiz betikleri durdurun.",
                    )
                )
            elif _TEMP_EXEC_RE.search(exe_path):
                findings.append(
                    self._make_finding(
                        category="temp_directory_executable",
                        severity="warning",
                        title=f"Geçici Klasörden Çalışan Yürütülebilir Dosya: {name}",
                        detail=f"`{name}` (PID {pid}) doğrudan Temp klasöründen çalışıyor: {_safe_excerpt(exe_path, 160)}",
                        target=f"{name} (PID {pid})",
                        indicator=exe_path.lower()[:96],
                        recommendation="Geçici dizin çalıştırmasının meşru bir kurulum sihirbazına ait olduğunu doğrulayın.",
                    )
                )

        # 3. Analyze persistence Run keys
        for entry in persistence:
            val = str(entry.get("value") or "")
            reg_name = str(entry.get("name") or "")
            loc = str(entry.get("location") or "Run")
            y_hits = scan_bytes_with_yara(val.encode("utf-8", errors="ignore"), self._compiled_yara)
            if y_hits or _PERSISTENCE_SUSPICIOUS_RE.search(val):
                ind = y_hits[0]["rule"] if y_hits else "suspicious_run_key"
                findings.append(
                    self._make_finding(
                        category="suspicious_persistence_entry",
                        severity="high" if False else "critical" if y_hits else "warning",
                        title=f"Şüpheli Başlangıç Kalıcılık Kaydı: {reg_name}",
                        detail=f"`{loc}\\{reg_name}` değeri şüpheli başlatma/temp/kabuk deseni içeriyor: {_safe_excerpt(val, 160)}",
                        target=f"{loc}\\{reg_name}",
                        indicator=ind,
                        recommendation="Kayıt defteri başlangıç anahtarını inceleyip onaylı olmayan girişleri kaldırın.",
                    )
                )

        return findings

    def _scan_text_payload(self, text: str, *, source_label: str = "input") -> list[dict[str, Any]]:
        content = str(text or "").strip()
        if not content:
            return []
        findings: list[dict[str, Any]] = []
        hits = scan_bytes_with_yara(content.encode("utf-8", errors="ignore"), self._compiled_yara)
        for h in hits:
            sev = "critical" if h.get("severity") == "critical" else "warning"
            findings.append(
                self._make_finding(
                    category="yara_content_ioc",
                    severity=sev,
                    title=f"Metinde YARA İmzası Tespit Edildi: {h['rule']}",
                    detail=f"`{source_label}` içeriğinde `{h['rule']}` kuralı tetiklendi.",
                    target=source_label,
                    indicator=str(h["rule"]),
                    recommendation="Girdi kaynağını karantinaya alın ve güvenilmeyen metni ajan yürütme hattına sokmayın.",
                )
            )
        if _LOLBIN_SUSPICIOUS_RE.search(content) and not hits:
            findings.append(
                self._make_finding(
                    category="suspicious_command_payload",
                    severity="critical",
                    title="Metinde Şüpheli Ters Kabuk / LOLBin Kalıbı",
                    detail=f"`{source_label}` içeriğinde encoded PowerShell veya ters kabuk kalıbı saptandı.",
                    target=source_label,
                    indicator="lolbin_text",
                    recommendation="Bu komutu doğrudan kabukta çalıştırmayın; önce statik olarak ayrıştırın.",
                )
            )
        if _CREDENTIAL_REDACT_RE.search(content):
            findings.append(
                self._make_finding(
                    category="credential_leak_risk",
                    severity="critical",
                    title="Gizli API Anahtarı / Token Sızıntı Riski",
                    detail=f"`{source_label}` içinde açık API anahtarı biçimi (maskelendi) tespit edildi.",
                    target=source_label,
                    indicator="secret_token_shape",
                    recommendation="İlgili anahtarı hemen iptal/yenileyin (rotate) ve Privacy DLP filtresinden geçirin.",
                )
            )
        return findings

    async def _record_and_notify(
        self,
        findings: list[dict[str, Any]],
        *,
        force_notify: bool = False,
        update_sweep_counters: bool = True,
    ) -> dict[str, Any]:
        now_ts = time.time()
        to_notify: list[dict[str, Any]] = []
        with self._lock:
            state = self._read_state()
            if update_sweep_counters:
                state["sweep_count"] = int(state.get("sweep_count") or 0) + 1
                state["last_sweep_at"] = _now_iso()
            notified_keys: dict[str, float] = {
                str(k): float(v)
                for k, v in (state.get("notified_keys") or {}).items()
                if isinstance(v, (int, float))
            }
            existing_by_key = {
                str(item.get("finding_key")): item
                for item in state.get("findings", [])
                if isinstance(item, dict) and item.get("finding_key")
            }

            new_count = 0
            for item in findings:
                fkey = item["finding_key"]
                if fkey not in existing_by_key:
                    new_count += 1
                    state["findings"].append(item)
                    existing_by_key[fkey] = item
                else:
                    existing_by_key[fkey].update({"detected_at": item["detected_at"], "detail": item["detail"]})
                last_sent = notified_keys.get(fkey, 0.0)
                if force_notify or (now_ts - last_sent >= self._cooldown_sec):
                    to_notify.append(item)
                    notified_keys[fkey] = now_ts

            if any(f["severity"] == "critical" for f in findings):
                state["last_risk_level"] = "critical"
            elif findings:
                state["last_risk_level"] = "warning"
            elif update_sweep_counters:
                state["last_risk_level"] = "clean"

            state["notified_keys"] = notified_keys
            total_stored = len(state["findings"])
            self._write_state(state)

        alerts_sent = 0
        if self.gateway is not None:
            for item in to_notify:
                try:
                    await self.gateway.invoke(
                        "notifications",
                        "send_alert",
                        {
                            "severity": item["severity"],
                            "category": "cyber_shield",
                            "title": item["title"],
                            "message": f"{item['detail']} Öneri: {item['recommendation']}",
                            "metadata": {
                                "finding_key": item["finding_key"],
                                "shield_category": item["category"],
                                "target": item["target"],
                            },
                        },
                    )
                    alerts_sent += 1
                except Exception as exc:
                    logger.debug("CyberShield alert dispatch skipped: %s", exc)

        return {
            "new_findings_count": new_count,
            "total_stored": total_stored,
            "alerts_sent": alerts_sent,
        }

    async def _daemon_loop(self) -> None:
        # Defer first sweep briefly so server startup and short-lived TestClients stay instantaneous.
        await asyncio.sleep(5)
        while self._daemon_enabled:
            try:
                await self._scan_now({"from_daemon": True})
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("CyberShield daemon sweep failed.")
            await asyncio.sleep(max(15, self._daemon_interval))

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        payload = payload or {}
        if action == "status":
            return await run_thread(self._status, logger)
        if action == "scan_now":
            return await self._scan_now(payload)
        if action == "findings":
            return await run_thread(partial(self._findings, payload), logger)
        if action == "inspect_text":
            return await self._inspect_text(payload)
        if action == "configure_daemon":
            return await self._configure_daemon(payload)
        if action == "clear_findings":
            return await run_thread(partial(self._clear_findings, payload), logger)
        raise ValueError(f"Unsupported cyber_shield action: {action}")

    def _status(self) -> dict[str, Any]:
        with self._lock:
            state = self._read_state()
        findings = state.get("findings", [])
        critical_cnt = sum(1 for f in findings if isinstance(f, dict) and f.get("severity") == "critical")
        return {
            "daemon_enabled": bool(self._daemon_enabled or state.get("daemon_enabled")),
            "interval_sec": int(self._daemon_interval or state.get("interval_sec") or 90),
            "sweep_count": int(state.get("sweep_count") or 0),
            "last_sweep_at": state.get("last_sweep_at"),
            "last_risk_level": state.get("last_risk_level") or "clean",
            "total_findings": len(findings),
            "critical_findings": critical_cnt,
            "yara_rules_loaded": len(self._compiled_yara),
            "collectors": ["network_tcp_c2", "process_cmdline_yara", "persistence_autorun", "ai_prompt_dlp"],
        }

    def _findings(self, payload: dict[str, Any]) -> dict[str, Any]:
        raw_limit = payload.get("limit", 25)
        if isinstance(raw_limit, bool) or not isinstance(raw_limit, int) or not 1 <= raw_limit <= 200:
            raise ValueError("limit 1-200 arası tam sayı olmalıdır.")
        sev_filter = str(payload.get("severity") or "").strip().lower()
        with self._lock:
            items = list(self._read_state().get("findings", []))
        if sev_filter in {"info", "warning", "critical"}:
            items = [i for i in items if i.get("severity") == sev_filter]
        return {"findings": items[-raw_limit:], "total": len(items)}

    def _clear_findings(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise CyberShieldApprovalRequired("Siber kalkan bulgu geçmişini temizlemek için approved=true gereklidir.")
        with self._lock:
            state = self._read_state()
            state["findings"] = []
            state["notified_keys"] = {}
            state["last_risk_level"] = "clean"
            self._write_state(state)
        return {"cleared": True}

    async def _scan_now(self, payload: dict[str, Any]) -> dict[str, Any]:
        conns, procs, pers = await asyncio.gather(
            asyncio.to_thread(self._network_collector),
            asyncio.to_thread(self._process_collector),
            asyncio.to_thread(self._persistence_collector),
        )
        findings = await asyncio.to_thread(
            partial(self._analyze_host_telemetry, connections=conns, processes=procs, persistence=pers)
        )

        ast_summary: dict[str, Any] | None = None
        if payload.get("include_code_scan") is True and self.gateway is not None:
            try:
                ast_summary = await self.gateway.invoke("codegraph", "ast_security_scan", {})
            except Exception as exc:
                logger.debug("CyberShield AST scan skipped: %s", exc)

        rec = await self._record_and_notify(
            findings,
            force_notify=bool(payload.get("force_notify", False)),
            update_sweep_counters=True,
        )
        risk_level = (
            "critical"
            if any(f["severity"] == "critical" for f in findings)
            else ("warning" if findings else "clean")
        )
        return {
            "ok": True,
            "risk_level": risk_level,
            "connections_checked": len(conns),
            "processes_checked": len(procs),
            "persistence_checked": len(pers),
            "findings_count": len(findings),
            "findings": findings,
            "ast_security_summary": ast_summary,
            **rec,
        }

    async def _inspect_text(self, payload: dict[str, Any]) -> dict[str, Any]:
        text = str(payload.get("text") or "")
        if not text.strip():
            raise ValueError("İncelenecek metin (text) boş olamaz.")
        source_label = str(payload.get("source") or "chat_or_log_input").strip()[:80]
        findings = await asyncio.to_thread(partial(self._scan_text_payload, text, source_label=source_label))
        alerts_sent = 0
        if findings and payload.get("emit_alert", True):
            rec = await self._record_and_notify(
                findings,
                force_notify=bool(payload.get("force_notify", False)),
                update_sweep_counters=False,
            )
            alerts_sent = rec["alerts_sent"]
        return {
            "suspicious": bool(findings),
            "findings_count": len(findings),
            "findings": findings,
            "alerts_sent": alerts_sent,
        }

    async def _configure_daemon(self, payload: dict[str, Any]) -> dict[str, Any]:
        enabled = bool(payload.get("enabled", True))
        raw_interval = payload.get("interval_sec", self._daemon_interval or 90)
        if isinstance(raw_interval, bool) or not isinstance(raw_interval, int) or not 15 <= raw_interval <= 3600:
            raise ValueError("interval_sec 15-3600 saniye arası tam sayı olmalıdır.")

        self._daemon_interval = raw_interval
        self._write_daemon_state(enabled=enabled, interval_sec=raw_interval)
        if not enabled:
            await self.drain_workers()
            return {"daemon_enabled": False, "interval_sec": raw_interval}

        self._daemon_enabled = True
        if not any(not task.done() for task in self._workers):
            task = asyncio.create_task(self._daemon_loop())
            self._workers.add(task)
            task.add_done_callback(self._workers.discard)
        return {"daemon_enabled": True, "interval_sec": raw_interval}
