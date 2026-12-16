"""5-Stage Device Control, Protocol Analysis, Safe UI Generation & Self-Correcting .EXE Pipeline."""

from __future__ import annotations

import json
import logging
import os
import py_compile
import re
import shutil
import socket
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.data_paths import update_runtime_state
from app.native_brain_core import native_brain_data_dir

logger = logging.getLogger(__name__)

MAX_NOZZLE_TEMP_C = 260
MAX_BED_TEMP_C = 110
ALLOWED_GCODE_PREFIXES = (
    "G0",
    "G1",
    "G28",
    "G90",
    "G91",
    "M104",
    "M105",
    "M106",
    "M107",
    "M109",
    "M112",
    "M114",
    "M115",
    "M140",
    "M190",
)

_S_PARAM_RE = re.compile(r"\bS(-?\d+(?:\.\d+)?)\b", re.IGNORECASE)
_CMD_HEAD_RE = re.compile(r"^\s*([GM]\d+)", re.IGNORECASE)


def find_pyinstaller_executable() -> str | None:
    """Resolve PyInstaller binary from env override, PATH, current venv, or native-brain venv."""
    env_bin = os.getenv("DEEPPANDA_PYINSTALLER_PATH", "").strip()
    if env_bin and Path(env_bin).is_file():
        return str(Path(env_bin).resolve())
    which_bin = shutil.which("pyinstaller")
    if which_bin:
        return which_bin
    exe_dir = Path(sys.executable).resolve().parent
    repo_root = Path(__file__).resolve().parents[2]
    candidates = [
        exe_dir / "pyinstaller.exe",
        exe_dir / "pyinstaller",
        repo_root / ".venv-native-brain" / "Scripts" / "pyinstaller.exe",
        repo_root / ".venv" / "Scripts" / "pyinstaller.exe",
    ]
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    return None


def _scan_serial_ports_windows() -> list[dict[str, Any]]:
    """Scan active serial/USB-UART devices using pyserial when available and Windows CIM fallback."""
    ports: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    try:
        from serial.tools import list_ports  # type: ignore[import-not-found]

        for p in list_ports.comports():
            dev = str(getattr(p, "device", "") or "").strip()
            if not dev or dev in seen_ids:
                continue
            seen_ids.add(dev)
            ports.append(
                {
                    "port": dev,
                    "description": str(getattr(p, "description", "") or ""),
                    "hwid": str(getattr(p, "hwid", "") or ""),
                    "manufacturer": str(getattr(p, "manufacturer", "") or ""),
                    "source": "pyserial",
                }
            )
    except Exception as exc:  # noqa: BLE001
        logger.debug("pyserial port scan skipped: %s", exc)

    if os.name == "nt":
        ps_cmd = (
            "Get-CimInstance Win32_SerialPort | "
            "Select-Object DeviceID,Name,Description,PNPDeviceID | "
            "ConvertTo-Json -Compress"
        )
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_cmd],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=4,
                check=False,
            )
            raw = (proc.stdout or "").strip()
            if raw:
                parsed = json.loads(raw)
                rows = [parsed] if isinstance(parsed, dict) else (parsed if isinstance(parsed, list) else [])
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    dev = str(row.get("DeviceID") or "").strip()
                    if not dev or dev in seen_ids:
                        continue
                    seen_ids.add(dev)
                    ports.append(
                        {
                            "port": dev,
                            "description": str(row.get("Description") or row.get("Name") or ""),
                            "hwid": str(row.get("PNPDeviceID") or ""),
                            "manufacturer": "",
                            "source": "Win32_SerialPort",
                        }
                    )
        except Exception as exc:  # noqa: BLE001
            logger.debug("Win32_SerialPort scan skipped: %s", exc)
    return ports


def _probe_local_printer_ports(ports_to_check: tuple[int, ...] = (7125, 5000, 7135, 8080)) -> list[dict[str, Any]]:
    """Non-blocking probe for local Moonraker/OctoPrint/RobotArm HTTP or TCP listeners without fabricating endpoints."""
    found: list[dict[str, Any]] = []
    service_hints = {
        7125: "moonraker_candidate",
        5000: "octoprint_candidate",
        7135: "robot_arm_crane_candidate",
        8080: "local_bridge_candidate",
    }
    for port in ports_to_check:
        sock = None
        try:
            sock = socket.create_connection(("127.0.0.1", port), timeout=0.25)
            entry: dict[str, Any] = {
                "host": "127.0.0.1",
                "port": port,
                "service_hint": service_hints.get(port, "tcp_listener"),
            }
            if port == 7135:
                try:
                    sock.settimeout(0.25)
                    sock.sendall(b"M115\n")
                    banner = sock.recv(512).decode("utf-8", errors="replace").strip()
                    if banner:
                        entry["banner"] = banner
                except OSError:
                    pass
            found.append(entry)
        except OSError:
            continue
        finally:
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
    return found


def discover_environment(
    target_hint: str = "",
    *,
    probe_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Stage 1: Discover connected serial ports, local printer network listeners, and packager availability."""
    if isinstance(probe_override, dict):
        serial_ports = list(probe_override.get("serial_ports") or [])
        net_services = list(probe_override.get("network_services") or [])
    else:
        serial_ports = _scan_serial_ports_windows()
        net_services = _probe_local_printer_ports()

    pyinstaller_bin = find_pyinstaller_executable()
    printer_keywords = ("ch340", "cp210", "ftdi", "marlin", "prusa", "creality", "ender", "arduino", "stm32", "usb serial")
    likely_printer_ports = [
        p
        for p in serial_ports
        if any(k in f"{p.get('description', '')} {p.get('hwid', '')}".lower() for k in printer_keywords)
    ]
    robot_arm_services = [
        s
        for s in net_services
        if int(s.get("port") or 0) == 7135 or "robot" in str(s.get("service_hint") or "").lower()
    ]

    return {
        "stage": "1_discovery",
        "timestamp": datetime.now(UTC).isoformat(),
        "target_hint": target_hint.strip(),
        "serial_ports": serial_ports,
        "likely_printer_ports": likely_printer_ports or serial_ports,
        "network_services": net_services,
        "robot_arm_services": robot_arm_services,
        "toolchain": {
            "python": sys.executable,
            "pyinstaller": pyinstaller_bin,
            "pyinstaller_available": bool(pyinstaller_bin),
        },
        "verified_live_findings": bool(serial_ports or net_services),
    }


def analyze_protocol_and_app(
    discovery: dict[str, Any],
    *,
    target_hint: str = "",
    log_sample: str = "",
) -> dict[str, Any]:
    """Stage 2: Infer communication protocol strictly from discovered ports/services or user-supplied logs."""
    net_services = discovery.get("network_services") or []
    serial_ports = discovery.get("serial_ports") or []
    combined_evidence = f"{target_hint} {log_sample}".lower()

    moonraker_svc = next((s for s in net_services if int(s.get("port") or 0) == 7125), None)
    octoprint_svc = next((s for s in net_services if int(s.get("port") or 0) == 5000), None)
    robot_svc = next(
        (s for s in net_services if int(s.get("port") or 0) == 7135 or "robot" in str(s.get("service_hint") or "").lower()),
        None,
    )

    if robot_svc or any(
        k in combined_evidence for k in ("robot kol", "robot arm", "mini vinç", "mini vinc", "crane", "servo json", "servo_json", "3dof_arm_winch")
    ):
        host = str((robot_svc or {}).get("host") or "127.0.0.1")
        port = int((robot_svc or {}).get("port") or 7135)
        return {
            "stage": "2_protocol_analysis",
            "protocol": "robot_arm_crane_tcp",
            "transport": "tcp_gcode_and_servo_json",
            "endpoint": f"{host}:{port}",
            "banner": str((robot_svc or {}).get("banner") or ""),
            "baud_rates": [],
            "endpoints_or_commands": [
                "M115 / {\"cmd\":\"status\"} (Telemetry)",
                "M114 (Cartesian XYZ + Joints)",
                "G28 / {\"cmd\":\"home\"} (Home Pose)",
                "G1 YAW.. SHOULDER.. ELBOW.. W.. F.. / {\"cmd\":\"move_joints\"}",
                "M3 / M5 / {\"cmd\":\"magnet\"}",
                "M112 / {\"cmd\":\"estop\"} (Emergency Stop)",
                "M999 / {\"cmd\":\"reset_estop\"}",
            ],
            "safety_bounds": {
                "min_yaw_deg": -180.0,
                "max_yaw_deg": 180.0,
                "min_shoulder_deg": -15.0,
                "max_shoulder_deg": 115.0,
                "min_elbow_deg": -120.0,
                "max_elbow_deg": 120.0,
                "max_winch_mm": 400.0,
                "max_payload_kg": 5.0,
                "max_moment_nm": 25.0,
                "max_feedrate": 3000.0,
                "emergency_stop_command": "M112",
                "requires_verified_connection": True,
            },
            "evidence_basis": "discovered_port_7135" if robot_svc else "supplied_log_or_hint",
        }
    elif moonraker_svc or "moonraker" in combined_evidence or "klipper" in combined_evidence:
        host = str((moonraker_svc or {}).get("host") or "127.0.0.1")
        port = int((moonraker_svc or {}).get("port") or 7125)
        protocol = "moonraker_http"
        transport = "http_json"
        endpoints_or_commands = [
            f"GET http://{host}:{port}/printer/info",
            f"GET http://{host}:{port}/printer/objects/query?extruder&heater_bed",
            f"POST http://{host}:{port}/printer/gcode/script",
            f"POST http://{host}:{port}/printer/emergency_stop",
        ]
        basis = "discovered_port_7125" if moonraker_svc else "supplied_log_or_hint"
    elif octoprint_svc or "octoprint" in combined_evidence:
        host = str((octoprint_svc or {}).get("host") or "127.0.0.1")
        port = int((octoprint_svc or {}).get("port") or 5000)
        protocol = "octoprint_http"
        transport = "http_rest"
        endpoints_or_commands = [
            f"GET http://{host}:{port}/api/printer",
            f"POST http://{host}:{port}/api/printer/command",
        ]
        basis = "discovered_port_5000" if octoprint_svc else "supplied_log_or_hint"
    elif serial_ports or any(k in combined_evidence for k in ("3d", "yazıcı", "yazici", "printer", "marlin", "gcode", "com")):
        protocol = "marlin_reprap_gcode"
        transport = "serial_uart"
        endpoints_or_commands = ["M115 (Firmware Info)", "M105 (Temperatures)", "M114 (Position)", "G28 (Home)", "M104", "M140", "M112 (Emergency Stop)"]
        basis = f"serial_ports:{len(serial_ports)}" if serial_ports else "serial_profile_unconnected"
    else:
        protocol = "generic_diagnostic_readonly"
        transport = "unverified_awaiting_device"
        endpoints_or_commands = ["discover_environment()"]
        basis = "no_live_device_detected"

    return {
        "stage": "2_protocol_analysis",
        "protocol": protocol,
        "transport": transport,
        "baud_rates": [115200, 250000] if transport == "serial_uart" else [],
        "endpoints_or_commands": endpoints_or_commands,
        "safety_bounds": {
            "max_nozzle_temp_c": MAX_NOZZLE_TEMP_C,
            "max_bed_temp_c": MAX_BED_TEMP_C,
            "emergency_stop_command": "M112",
            "requires_verified_connection": True,
        },
        "evidence_basis": basis,
    }


def validate_printer_gcode_command(command: str, *, connected: bool) -> tuple[bool, str]:
    """Enforce physical safety limits and connection guard before transmitting any device command."""
    raw = str(command or "").strip()
    if not raw:
        return False, "Empty command rejected."
    clean_cmd = raw.split(";", 1)[0].strip().upper()
    head_m = _CMD_HEAD_RE.match(clean_cmd)
    if not head_m:
        return False, f"Unrecognized command format: {raw[:40]}"
    head = head_m.group(1)
    if head not in ALLOWED_GCODE_PREFIXES:
        return False, f"Command {head} is outside the safe hardware whitelist."
    if not connected:
        return False, f"No verified device connection; blocked command {head}."

    s_match = _S_PARAM_RE.search(clean_cmd)
    if head in {"M104", "M109"} and s_match:
        temp = float(s_match.group(1))
        if temp < 0.0 or temp > MAX_NOZZLE_TEMP_C:
            return False, f"Safety lock: nozzle temp {temp}C exceeds 0..{MAX_NOZZLE_TEMP_C}C."
    if head in {"M140", "M190"} and s_match:
        temp = float(s_match.group(1))
        if temp < 0.0 or temp > MAX_BED_TEMP_C:
            return False, f"Safety lock: bed temp {temp}C exceeds 0..{MAX_BED_TEMP_C}C."
    return True, "ok"


ROBOT_ALLOWED_GCODE = ("G0", "G1", "G28", "M3", "M5", "M112", "M114", "M115", "M999")
ROBOT_ALLOWED_JSON_CMDS = ("status", "move_joints", "set_load", "magnet", "home", "estop", "reset_estop")
ROBOT_AXIS_RE = re.compile(r"\b(J1|YAW|J2|SHOULDER|J3|ELBOW|W|WINCH|F)(-?\d+(?:\.\d+)?)\b", re.IGNORECASE)


def validate_robot_arm_command(command: str | dict[str, Any], *, connected: bool) -> tuple[bool, str]:
    """Enforce 3-DOF Robot Arm / Mini Crane kinematic bounds, payload limits, and connection guard."""
    if not connected:
        return False, "No verified TCP connection; blocked robot arm command."
    if isinstance(command, dict) or (isinstance(command, str) and command.strip().startswith("{")):
        try:
            obj = command if isinstance(command, dict) else json.loads(str(command))
        except json.JSONDecodeError as exc:
            return False, f"Invalid Servo JSON command: {exc}"
        if not isinstance(obj, dict):
            return False, "Servo JSON command must be an object."
        cmd_name = str(obj.get("cmd") or "").strip().lower()
        if cmd_name not in ROBOT_ALLOWED_JSON_CMDS:
            return False, f"Servo JSON cmd '{cmd_name}' outside whitelist."
        if cmd_name == "set_load":
            kg = float(obj.get("kg", 0.0))
            if not (0.0 <= kg <= 5.0):
                return False, f"Safety lock: payload {kg} kg exceeds 0..5.0 kg."
        if cmd_name == "move_joints":
            yaw = float(obj.get("yaw", 0.0))
            sh = float(obj.get("shoulder", 45.0))
            el = float(obj.get("elbow", -30.0))
            win = float(obj.get("winch_mm", 50.0))
            spd = float(obj.get("speed", 600.0))
            if not (-180.0 <= yaw <= 180.0):
                return False, f"Safety lock: yaw={yaw} outside -180..180 deg."
            if not (-15.0 <= sh <= 115.0):
                return False, f"Safety lock: shoulder={sh} outside -15..115 deg."
            if not (-120.0 <= el <= 120.0):
                return False, f"Safety lock: elbow={el} outside -120..120 deg."
            if not (0.0 <= win <= 400.0):
                return False, f"Safety lock: winch_mm={win} outside 0..400 mm."
            if not (0.0 <= spd <= 3000.0):
                return False, f"Safety lock: speed={spd} exceeds 3000."
        return True, "ok"

    raw = str(command or "").strip()
    if not raw:
        return False, "Empty robot command rejected."
    clean = raw.split(";", 1)[0].strip().upper()
    head_m = _CMD_HEAD_RE.match(clean)
    if not head_m:
        return False, f"Unrecognized robot G-Code: {raw[:40]}"
    head = head_m.group(1)
    if head not in ROBOT_ALLOWED_GCODE:
        return False, f"Robot command {head} is outside safe whitelist."
    if head in {"G0", "G1"}:
        for ax, val_s in ROBOT_AXIS_RE.findall(clean):
            ax_u = ax.upper()
            v = float(val_s)
            if ax_u in {"J1", "YAW"} and not (-180.0 <= v <= 180.0):
                return False, f"Safety lock: yaw={v} outside -180..180 deg."
            if ax_u in {"J2", "SHOULDER"} and not (-15.0 <= v <= 115.0):
                return False, f"Safety lock: shoulder={v} outside -15..115 deg."
            if ax_u in {"J3", "ELBOW"} and not (-120.0 <= v <= 120.0):
                return False, f"Safety lock: elbow={v} outside -120..120 deg."
            if ax_u in {"W", "WINCH"} and not (0.0 <= v <= 400.0):
                return False, f"Safety lock: winch={v} outside 0..400 mm."
            if ax_u == "F" and not (0.0 <= v <= 3000.0):
                return False, f"Safety lock: feedrate={v} exceeds 3000."
    return True, "ok"


def _generate_robot_arm_control_app(
    output_dir: Path,
    *,
    safe_app: str,
    analysis: dict[str, Any],
    inject_broken_import_for_test: bool = False,
) -> dict[str, Any]:
    """Generate dedicated TCP G-Code + Servo JSON Robot Arm / Mini Crane controller & tests."""
    endpoint = str(analysis.get("endpoint") or "127.0.0.1:7135")
    backend_py = f'''"""Frozen-safe 3-DOF Robot Arm / Mini Crane TCP controller with hardware guards."""
from __future__ import annotations

import json
import math
import re
import socket
import sys
from pathlib import Path
from typing import Any

DEFAULT_ENDPOINT = {endpoint!r}
DEFAULT_PROTOCOL = "robot_arm_crane_tcp"
LIMITS = {{
    "min_yaw_deg": -180.0,
    "max_yaw_deg": 180.0,
    "min_shoulder_deg": -15.0,
    "max_shoulder_deg": 115.0,
    "min_elbow_deg": -120.0,
    "max_elbow_deg": 120.0,
    "min_winch_mm": 0.0,
    "max_winch_mm": 400.0,
    "max_payload_kg": 5.0,
    "max_moment_nm": 25.0,
    "max_feedrate": 3000.0,
}}
ALLOWED_GCODE = ("G0", "G1", "G28", "M3", "M5", "M112", "M114", "M115", "M999")
ALLOWED_JSON = ("status", "move_joints", "set_load", "magnet", "home", "estop", "reset_estop")
_CMD_RE = re.compile(r"^\\s*([GM]\\d+)", re.IGNORECASE)
_AXIS_RE = re.compile(r"\\b(J1|YAW|J2|SHOULDER|J3|ELBOW|W|WINCH|F)(-?\\d+(?:\\.\\d+)?)\\b", re.IGNORECASE)


def resource_path(relative_path: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return (base / relative_path).resolve()


def validate_robot_command(command: str | dict[str, Any], *, connected: bool) -> tuple[bool, str]:
    if not connected:
        return False, "Blocked: TCP robot endpoint is not connected."
    if isinstance(command, dict) or (isinstance(command, str) and command.strip().startswith("{{")):
        try:
            obj = command if isinstance(command, dict) else json.loads(str(command))
        except json.JSONDecodeError as exc:
            return False, f"Invalid JSON: {{exc}}"
        if not isinstance(obj, dict):
            return False, "JSON command must be an object."
        cmd = str(obj.get("cmd") or "").strip().lower()
        if cmd not in ALLOWED_JSON:
            return False, f"Blocked JSON cmd: {{cmd}}"
        if cmd == "set_load":
            kg = float(obj.get("kg", 0.0))
            if not (0.0 <= kg <= LIMITS["max_payload_kg"]):
                return False, f"Safety lock: load {{kg}}kg exceeds {{LIMITS['max_payload_kg']}}kg"
        if cmd == "move_joints":
            yaw = float(obj.get("yaw", 0.0))
            sh = float(obj.get("shoulder", 45.0))
            el = float(obj.get("elbow", -30.0))
            win = float(obj.get("winch_mm", 50.0))
            spd = float(obj.get("speed", 600.0))
            if not (LIMITS["min_yaw_deg"] <= yaw <= LIMITS["max_yaw_deg"]):
                return False, f"Safety lock: yaw={{yaw}} out of range"
            if not (LIMITS["min_shoulder_deg"] <= sh <= LIMITS["max_shoulder_deg"]):
                return False, f"Safety lock: shoulder={{sh}} out of range"
            if not (LIMITS["min_elbow_deg"] <= el <= LIMITS["max_elbow_deg"]):
                return False, f"Safety lock: elbow={{el}} out of range"
            if not (LIMITS["min_winch_mm"] <= win <= LIMITS["max_winch_mm"]):
                return False, f"Safety lock: winch={{win}} out of range"
            if not (0.0 <= spd <= LIMITS["max_feedrate"]):
                return False, f"Safety lock: speed={{spd}} exceeds limit"
            reach_m = max(0.0, 0.32 * math.cos(math.radians(sh)) + 0.28 * math.cos(math.radians(sh + el)))
            if obj.get("kg") is not None and float(obj["kg"]) * 9.81 * reach_m > LIMITS["max_moment_nm"]:
                return False, "Safety lock: overturn moment ceiling exceeded"
        return True, "ok"

    raw = str(command or "").strip()
    if not raw:
        return False, "Empty command rejected."
    clean = raw.split(";", 1)[0].strip().upper()
    m = _CMD_RE.match(clean)
    if not m:
        return False, f"Invalid G-Code: {{raw[:40]}}"
    head = m.group(1)
    if head not in ALLOWED_GCODE:
        return False, f"Blocked G-Code outside whitelist: {{head}}"
    if head in {{"G0", "G1"}}:
        for ax, val_s in _AXIS_RE.findall(clean):
            ax_u = ax.upper()
            v = float(val_s)
            if ax_u in {{"J1", "YAW"}} and not (LIMITS["min_yaw_deg"] <= v <= LIMITS["max_yaw_deg"]):
                return False, f"Safety lock: yaw={{v}} out of range"
            if ax_u in {{"J2", "SHOULDER"}} and not (LIMITS["min_shoulder_deg"] <= v <= LIMITS["max_shoulder_deg"]):
                return False, f"Safety lock: shoulder={{v}} out of range"
            if ax_u in {{"J3", "ELBOW"}} and not (LIMITS["min_elbow_deg"] <= v <= LIMITS["max_elbow_deg"]):
                return False, f"Safety lock: elbow={{v}} out of range"
            if ax_u in {{"W", "WINCH"}} and not (LIMITS["min_winch_mm"] <= v <= LIMITS["max_winch_mm"]):
                return False, f"Safety lock: winch={{v}} out of range"
            if ax_u == "F" and not (0.0 <= v <= LIMITS["max_feedrate"]):
                return False, f"Safety lock: feedrate={{v}} exceeds limit"
    return True, "ok"


class RobotArmSession:
    def __init__(self) -> None:
        self.endpoint: str | None = None
        self.connected: bool = False
        self._sock: socket.socket | None = None
        self._file: Any = None

    def connect(self, endpoint: str = DEFAULT_ENDPOINT) -> dict[str, Any]:
        host, _, port_s = str(endpoint or DEFAULT_ENDPOINT).partition(":")
        port = int(port_s or 7135)
        try:
            sock = socket.create_connection((host.strip(), port), timeout=2.5)
            self._sock = sock
            self._file = sock.makefile("rw", encoding="utf-8", newline="\\n")
            self.endpoint = f"{{host.strip()}}:{{port}}"
            self.connected = True
            return {{"ok": True, "endpoint": self.endpoint}}
        except OSError as exc:
            self.disconnect()
            return {{"ok": False, "error": f"{{type(exc).__name__}}: {{exc}}"}}

    def send_gcode(self, cmd: str) -> dict[str, Any]:
        ok, reason = validate_robot_command(cmd, connected=self.connected)
        if not ok:
            return {{"ok": False, "blocked": True, "error": reason}}
        assert self._file is not None
        self._file.write(cmd.strip() + "\\n")
        self._file.flush()
        reply = self._file.readline().strip()
        return {{"ok": reply.startswith("ok"), "sent": cmd.strip(), "reply": reply}}

    def send_json(self, obj: dict[str, Any]) -> dict[str, Any]:
        ok, reason = validate_robot_command(obj, connected=self.connected)
        if not ok:
            return {{"ok": False, "blocked": True, "error": reason}}
        assert self._file is not None
        line = json.dumps(obj, ensure_ascii=False)
        self._file.write(line + "\\n")
        self._file.flush()
        raw_reply = self._file.readline().strip()
        try:
            parsed = json.loads(raw_reply)
        except json.JSONDecodeError:
            parsed = {{"raw": raw_reply}}
        return {{"ok": bool(parsed.get("ok")), "sent": obj, "reply": parsed}}

    def emergency_stop(self) -> dict[str, Any]:
        return self.send_gcode("M112")

    def disconnect(self) -> None:
        for obj in (self._file, self._sock):
            if obj is not None:
                try:
                    obj.close()
                except Exception:
                    pass
        self._file = None
        self._sock = None
        self.connected = False
'''

    broken_line = "from __nonexistent_dp_pkg import missing_sym  # INJECTED_FAULT_FOR_SELF_CORRECTION\n" if inject_broken_import_for_test else ""
    main_py = f'''"""Single-entry Tkinter & headless --self-check / --live-demo UI for {safe_app}."""
from __future__ import annotations

import argparse
import json
{broken_line}
from device_backend import (
    DEFAULT_ENDPOINT,
    DEFAULT_PROTOCOL,
    LIMITS,
    RobotArmSession,
    validate_robot_command,
)


def run_self_check() -> int:
    bad_joint, _ = validate_robot_command("G1 SHOULDER175", connected=True)
    bad_load, _ = validate_robot_command({{"cmd": "set_load", "kg": 12.0}}, connected=True)
    bad_unconn, _ = validate_robot_command("M115", connected=False)
    ok_move, _ = validate_robot_command("G1 YAW30 SHOULDER55 ELBOW-20 W100 F800", connected=True)
    if bad_joint or bad_load or bad_unconn or not ok_move:
        print(json.dumps({{"ok": False, "error": "Robot safety lock verification failed"}}, ensure_ascii=False))
        return 2
    print(
        json.dumps(
            {{
                "ok": True,
                "app": {safe_app!r},
                "protocol": DEFAULT_PROTOCOL,
                "default_endpoint": DEFAULT_ENDPOINT,
                "limits": LIMITS,
            }},
            ensure_ascii=False,
        )
    )
    return 0


def run_live_demo(endpoint: str) -> int:
    sess = RobotArmSession()
    conn = sess.connect(endpoint)
    if not conn.get("ok"):
        print(json.dumps({{"ok": False, "connect": conn}}, ensure_ascii=False))
        return 1
    try:
        info = sess.send_gcode("M115")
        st0 = sess.send_json({{"cmd": "status"}})
        homed = sess.send_gcode("G28")
        gcode_mv = sess.send_gcode("G1 YAW25 SHOULDER60 ELBOW-25 W120 F900")
        json_mv = sess.send_json({{"cmd": "move_joints", "yaw": -20.0, "shoulder": 45.0, "elbow": -15.0, "winch_mm": 80.0}})
        blocked_joint = sess.send_gcode("G1 SHOULDER165")
        blocked_load = sess.send_json({{"cmd": "set_load", "kg": 9.5}})
        estop = sess.emergency_stop()
        reset = sess.send_gcode("M999")
        ok_all = bool(
            info.get("ok")
            and st0.get("ok")
            and homed.get("ok")
            and gcode_mv.get("ok")
            and json_mv.get("ok")
            and blocked_joint.get("blocked")
            and blocked_load.get("blocked")
            and estop.get("ok")
            and reset.get("ok")
        )
        print(
            json.dumps(
                {{
                    "ok": ok_all,
                    "endpoint": endpoint,
                    "info": info,
                    "status_initial": st0.get("reply"),
                    "homed": homed,
                    "gcode_move": gcode_mv,
                    "json_move": json_mv,
                    "guard_blocked_joint": blocked_joint,
                    "guard_blocked_load": blocked_load,
                    "estop": estop,
                    "reset": reset,
                }},
                ensure_ascii=False,
            )
        )
        return 0 if ok_all else 2
    finally:
        sess.disconnect()


def launch_ui() -> int:
    import tkinter as tk
    from tkinter import ttk

    root = tk.Tk()
    root.title(f"{safe_app} ({{DEFAULT_PROTOCOL}})")
    root.geometry("680x480")
    sess = RobotArmSession()

    top = ttk.Frame(root, padding=10)
    top.pack(fill="x")
    ep_var = tk.StringVar(value=DEFAULT_ENDPOINT)
    ttk.Label(top, text="TCP Adres:").pack(side="left")
    ttk.Entry(top, textvariable=ep_var, width=22).pack(side="left", padx=6)
    status_var = tk.StringVar(value="Bağlı değil · Güvenlik Kilidi Aktif")
    ttk.Label(top, textvariable=status_var).pack(side="right")

    ctrl = ttk.Frame(root, padding=10)
    ctrl.pack(fill="x")
    yaw_v = tk.DoubleVar(value=0.0)
    sh_v = tk.DoubleVar(value=45.0)
    el_v = tk.DoubleVar(value=-30.0)
    win_v = tk.DoubleVar(value=50.0)
    for row_i, (lbl, var, lo, hi) in enumerate([
        ("Yaw (-180..180°):", yaw_v, -180, 180),
        ("Omuz (-15..115°):", sh_v, -15, 115),
        ("Dirsek (-120..120°):", el_v, -120, 120),
        ("Vinç Halatı (0..400mm):", win_v, 0, 400),
    ]):
        ttk.Label(ctrl, text=lbl).grid(row=row_i, column=0, sticky="w")
        ttk.Scale(ctrl, from_=lo, to=hi, variable=var, length=240).grid(row=row_i, column=1, padx=8, pady=3)

    log_box = tk.Text(root, height=11)
    log_box.pack(fill="both", expand=True, padx=10, pady=8)

    def append(msg: str) -> None:
        log_box.insert("end", msg + "\\n")
        log_box.see("end")

    btns = ttk.Frame(root, padding=10)
    btns.pack(fill="x")
    ttk.Button(btns, text="Bağlan", command=lambda: append(json.dumps(sess.connect(ep_var.get()), ensure_ascii=False))).pack(side="left", padx=4)
    ttk.Button(
        btns,
        text="Konuma Taşı (JSON)",
        command=lambda: append(json.dumps(sess.send_json({{"cmd": "move_joints", "yaw": yaw_v.get(), "shoulder": sh_v.get(), "elbow": el_v.get(), "winch_mm": win_v.get()}}), ensure_ascii=False)),
    ).pack(side="left", padx=4)
    ttk.Button(btns, text="ACİL DURDUR (M112)", command=lambda: append(json.dumps(sess.emergency_stop(), ensure_ascii=False))).pack(side="right", padx=4)
    root.mainloop()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="{safe_app}")
    parser.add_argument("--self-check", action="store_true", help="Verify robot safety guards headlessly")
    parser.add_argument("--live-demo", default="", help="Execute verified TCP demo against HOST:PORT")
    args = parser.parse_args(argv)
    if args.self_check:
        return run_self_check()
    if args.live_demo:
        return run_live_demo(args.live_demo)
    return launch_ui()


if __name__ == "__main__":
    raise SystemExit(main())
'''

    test_py = '''"""Generated Robot Arm / Mini Crane safety & resource verification tests."""
from device_backend import resource_path, validate_robot_command


def test_robot_safety_guards() -> None:
    assert validate_robot_command("G1 YAW20 SHOULDER45 ELBOW-20 W100", connected=True)[0] is True
    assert validate_robot_command("G1 SHOULDER170", connected=True)[0] is False
    assert validate_robot_command({"cmd": "set_load", "kg": 9.0}, connected=True)[0] is False
    assert validate_robot_command("M115", connected=False)[0] is False


def test_resource_path_resolves() -> None:
    assert resource_path("device_backend.py").name == "device_backend.py"
'''

    backend_path = output_dir / "device_backend.py"
    main_path = output_dir / "app_main.py"
    test_path = output_dir / "test_device_app.py"
    req_path = output_dir / "requirements.txt"
    backend_path.write_text(backend_py, encoding="utf-8")
    main_path.write_text(main_py, encoding="utf-8")
    test_path.write_text(test_py, encoding="utf-8")
    req_path.write_text("# Pure Python 3.12 stdlib + tkinter\n", encoding="utf-8")
    return {
        "stage": "3_generation",
        "output_dir": str(output_dir),
        "files": [str(backend_path), str(main_path), str(test_path), str(req_path)],
        "entry_script": str(main_path),
        "injected_fault": inject_broken_import_for_test,
    }


def _slug_name(raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]+", "_", (raw or "DeepPandaDeviceController").strip()).strip("_")
    return cleaned[:48] or "DeepPandaDeviceController"


def generate_device_control_app(
    output_dir: Path,
    *,
    app_name: str,
    discovery: dict[str, Any],
    analysis: dict[str, Any],
    inject_broken_import_for_test: bool = False,
) -> dict[str, Any]:
    """Stage 3: Generate a self-contained, safety-bounded control backend, Tkinter UI, and unit test suite."""
    output_dir.mkdir(parents=True, exist_ok=True)
    safe_app = _slug_name(app_name)
    discovered_ports = json.dumps([p.get("port") for p in (discovery.get("serial_ports") or []) if p.get("port")])
    protocol_name = str(analysis.get("protocol") or "marlin_reprap_gcode")
    if protocol_name == "robot_arm_crane_tcp":
        return _generate_robot_arm_control_app(
            output_dir,
            safe_app=safe_app,
            analysis=analysis,
            inject_broken_import_for_test=inject_broken_import_for_test,
        )

    backend_py = f'''"""Frozen-safe device communication backend with hardware safety locks."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

MAX_NOZZLE_TEMP_C = {MAX_NOZZLE_TEMP_C}
MAX_BED_TEMP_C = {MAX_BED_TEMP_C}
ALLOWED_GCODE_PREFIXES = {tuple(ALLOWED_GCODE_PREFIXES)!r}
INITIAL_DISCOVERED_PORTS = {discovered_ports}
DEFAULT_PROTOCOL = {protocol_name!r}

_S_PARAM_RE = re.compile(r"\\bS(-?\\d+(?:\\.\\d+)?)\\b", re.IGNORECASE)
_CMD_HEAD_RE = re.compile(r"^\\s*([GM]\\d+)", re.IGNORECASE)


def resource_path(relative_path: str) -> Path:
    """Resolve bundled files cleanly under both source execution and PyInstaller sys._MEIPASS."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return (base / relative_path).resolve()


def list_available_ports() -> list[str]:
    """Enumerate real COM/serial ports without fabricating nonexistent hardware."""
    found: list[str] = []
    try:
        import serial.tools.list_ports as lp  # type: ignore[import-not-found]

        for p in lp.comports():
            if getattr(p, "device", None) and p.device not in found:
                found.append(str(p.device))
    except Exception:
        pass
    if os.name == "nt" and not found:
        try:
            proc = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    "Get-CimInstance Win32_SerialPort | Select-Object -ExpandProperty DeviceID",
                ],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            for line in (proc.stdout or "").splitlines():
                val = line.strip()
                if val and val not in found:
                    found.append(val)
        except Exception:
            pass
    return found


def validate_gcode_command(command: str, *, connected: bool) -> tuple[bool, str]:
    """Validate hardware safety bounds (nozzle <=260C, bed <=110C) and connection state."""
    raw = str(command or "").strip()
    if not raw:
        return False, "Empty command rejected."
    clean_cmd = raw.split(";", 1)[0].strip().upper()
    m = _CMD_HEAD_RE.match(clean_cmd)
    if not m:
        return False, f"Invalid command: {{raw[:40]}}"
    head = m.group(1)
    if head not in ALLOWED_GCODE_PREFIXES:
        return False, f"Blocked command outside safe whitelist: {{head}}"
    if not connected:
        return False, f"Blocked {{head}}: port is not connected."
    s_m = _S_PARAM_RE.search(clean_cmd)
    if head in {{"M104", "M109"}} and s_m:
        temp = float(s_m.group(1))
        if temp < 0 or temp > MAX_NOZZLE_TEMP_C:
            return False, f"Nozzle temperature {{temp}}C exceeds safety ceiling {{MAX_NOZZLE_TEMP_C}}C."
    if head in {{"M140", "M190"}} and s_m:
        temp = float(s_m.group(1))
        if temp < 0 or temp > MAX_BED_TEMP_C:
            return False, f"Bed temperature {{temp}}C exceeds safety ceiling {{MAX_BED_TEMP_C}}C."
    return True, "ok"


class DeviceSession:
    """Safe stateful controller wrapper for UART / G-code devices."""

    def __init__(self) -> None:
        self.port: str | None = None
        self.baud: int = 115200
        self.connected: bool = False
        self._handle: Any = None

    def connect(self, port: str, baud: int = 115200) -> dict[str, Any]:
        clean_port = str(port or "").strip()
        if not clean_port:
            return {{"ok": False, "error": "No COM port selected."}}
        try:
            import serial  # type: ignore[import-not-found]

            self._handle = serial.Serial(clean_port, baudrate=int(baud), timeout=2)
            self.port = clean_port
            self.baud = int(baud)
            self.connected = True
            return {{"ok": True, "port": clean_port, "baud": self.baud}}
        except Exception as exc:
            self.connected = False
            self._handle = None
            return {{"ok": False, "error": f"{{type(exc).__name__}}: {{exc}}"}}

    def send(self, command: str) -> dict[str, Any]:
        ok, reason = validate_gcode_command(command, connected=self.connected)
        if not ok:
            return {{"ok": False, "blocked": True, "error": reason}}
        if self._handle is None:
            return {{"ok": False, "error": "No active serial transport handle."}}
        payload = (command.strip() + "\\n").encode("ascii", errors="ignore")
        self._handle.write(payload)
        return {{"ok": True, "sent": command.strip()}}

    def emergency_stop(self) -> dict[str, Any]:
        return self.send("M112")

    def disconnect(self) -> None:
        if self._handle is not None:
            try:
                self._handle.close()
            except Exception:
                pass
        self._handle = None
        self.connected = False
'''

    broken_line = "from __nonexistent_dp_pkg import missing_sym  # INJECTED_FAULT_FOR_SELF_CORRECTION\n" if inject_broken_import_for_test else ""
    main_py = f'''"""Single-entry Tkinter desktop control UI + headless --self-check entry for {safe_app}."""
from __future__ import annotations

import argparse
import json
import sys
{broken_line}
from device_backend import (
    DEFAULT_PROTOCOL,
    MAX_BED_TEMP_C,
    MAX_NOZZLE_TEMP_C,
    DeviceSession,
    list_available_ports,
    validate_gcode_command,
)


def run_self_check() -> int:
    """Verify safety locks and frozen path resolution headlessly after packaging."""
    bad_nozzle, _ = validate_gcode_command(f"M104 S{{MAX_NOZZLE_TEMP_C + 50}}", connected=True)
    bad_unconnected, _ = validate_gcode_command("M105", connected=False)
    ports = list_available_ports()
    if bad_nozzle or bad_unconnected:
        print(json.dumps({{"ok": False, "error": "Safety lock failed"}}, ensure_ascii=False))
        return 2
    print(
        json.dumps(
            {{
                "ok": True,
                "app": {safe_app!r},
                "protocol": DEFAULT_PROTOCOL,
                "max_nozzle_c": MAX_NOZZLE_TEMP_C,
                "max_bed_c": MAX_BED_TEMP_C,
                "ports": ports,
            }},
            ensure_ascii=False,
        )
    )
    return 0


def launch_ui() -> int:
    """Launch bounded Tkinter hardware operator UI."""
    import tkinter as tk
    from tkinter import ttk

    root = tk.Tk()
    root.title(f"{safe_app} ({{DEFAULT_PROTOCOL}})")
    root.geometry("620x420")
    session = DeviceSession()

    top = ttk.Frame(root, padding=10)
    top.pack(fill="x")
    ttk.Label(top, text="Port:").pack(side="left")
    ports = list_available_ports() or ["NO_PORT_DETECTED"]
    port_var = tk.StringVar(value=ports[0])
    ttk.Combobox(top, textvariable=port_var, values=ports, width=22).pack(side="left", padx=6)

    status_var = tk.StringVar(value="Bağlı değil · Güvenli Mod Aktif")
    ttk.Label(top, textvariable=status_var).pack(side="right")

    ctrl = ttk.Frame(root, padding=10)
    ctrl.pack(fill="x")
    nozzle_var = tk.IntVar(value=0)
    bed_var = tk.IntVar(value=0)
    ttk.Label(ctrl, text=f"Nozzle (0-{{MAX_NOZZLE_TEMP_C}}°C):").grid(row=0, column=0, sticky="w")
    ttk.Spinbox(ctrl, from_=0, to=MAX_NOZZLE_TEMP_C, textvariable=nozzle_var, width=8).grid(row=0, column=1, padx=6)
    ttk.Label(ctrl, text=f"Tabla (0-{{MAX_BED_TEMP_C}}°C):").grid(row=1, column=0, sticky="w", pady=4)
    ttk.Spinbox(ctrl, from_=0, to=MAX_BED_TEMP_C, textvariable=bed_var, width=8).grid(row=1, column=1, padx=6)

    log_box = tk.Text(root, height=12, state="normal")
    log_box.pack(fill="both", expand=True, padx=10, pady=8)

    def append_log(msg: str) -> None:
        log_box.insert("end", msg + "\\n")
        log_box.see("end")

    btns = ttk.Frame(root, padding=10)
    btns.pack(fill="x")

    def on_connect() -> None:
        res = session.connect(port_var.get())
        status_var.set("Bağlı" if res.get("ok") else f"Hata: {{res.get('error')}}")
        append_log(json.dumps(res, ensure_ascii=False))

    def on_heat() -> None:
        r1 = session.send(f"M104 S{{nozzle_var.get()}}")
        r2 = session.send(f"M140 S{{bed_var.get()}}")
        append_log(f"Nozzle -> {{r1}} | Bed -> {{r2}}")

    def on_estop() -> None:
        append_log(f"ACİL DURDURMA (M112): {{session.emergency_stop()}}")

    ttk.Button(btns, text="Bağlan", command=on_connect).pack(side="left", padx=4)
    ttk.Button(btns, text="Sıcaklık Ayarla", command=on_heat).pack(side="left", padx=4)
    ttk.Button(btns, text="ACİL DURDUR (M112)", command=on_estop).pack(side="right", padx=4)
    root.mainloop()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="{safe_app}")
    parser.add_argument("--self-check", action="store_true", help="Run headless hardware safety check")
    args = parser.parse_args(argv)
    if args.self_check:
        return run_self_check()
    return launch_ui()


if __name__ == "__main__":
    raise SystemExit(main())
'''

    test_py = '''"""Generated safety & resource resolution verification tests."""
from device_backend import (
    MAX_BED_TEMP_C,
    MAX_NOZZLE_TEMP_C,
    resource_path,
    validate_gcode_command,
)


def test_hardware_safety_bounds() -> None:
    ok_n, _ = validate_gcode_command("M104 S205", connected=True)
    bad_n, _ = validate_gcode_command(f"M104 S{MAX_NOZZLE_TEMP_C + 40}", connected=True)
    bad_b, _ = validate_gcode_command(f"M140 S{MAX_BED_TEMP_C + 25}", connected=True)
    blocked_disc, _ = validate_gcode_command("G28", connected=False)
    assert ok_n is True
    assert bad_n is False
    assert bad_b is False
    assert blocked_disc is False


def test_resource_path_resolves() -> None:
    assert resource_path("device_backend.py").name == "device_backend.py"
'''

    backend_path = output_dir / "device_backend.py"
    main_path = output_dir / "app_main.py"
    test_path = output_dir / "test_device_app.py"
    req_path = output_dir / "requirements.txt"

    backend_path.write_text(backend_py, encoding="utf-8")
    main_path.write_text(main_py, encoding="utf-8")
    test_path.write_text(test_py, encoding="utf-8")
    req_path.write_text("pyserial>=3.5\n", encoding="utf-8")

    return {
        "stage": "3_generation",
        "output_dir": str(output_dir),
        "files": [str(backend_path), str(main_path), str(test_path), str(req_path)],
        "entry_script": str(main_path),
        "injected_fault": inject_broken_import_for_test,
    }


def _repair_generated_source(project_dir: Path, stderr_or_error: str) -> list[str]:
    """Stage 5 helper: Parse compiler/runtime failure and deterministically patch generated files."""
    repairs: list[str] = []
    main_path = project_dir / "app_main.py"
    if not main_path.is_file():
        return repairs
    src = main_path.read_text(encoding="utf-8", errors="replace")
    updated = src

    if "__nonexistent_dp_pkg" in src or "INJECTED_FAULT_FOR_SELF_CORRECTION" in src:
        updated = "\n".join(
            line for line in updated.splitlines() if "__nonexistent_dp_pkg" not in line and "INJECTED_FAULT_FOR_SELF_CORRECTION" not in line
        ) + "\n"
        repairs.append("Removed broken import (__nonexistent_dp_pkg)")

    m_mod = re.search(r"No module named ['\"]([^'\"]+)['\"]", stderr_or_error)
    if m_mod:
        bad_mod = m_mod.group(1)
        lines = [ln for ln in updated.splitlines() if bad_mod not in ln]
        if len(lines) < len(updated.splitlines()):
            updated = "\n".join(lines) + "\n"
            repairs.append(f"Removed failing import {bad_mod}")

    if updated != src:
        main_path.write_text(updated, encoding="utf-8")
    return repairs


def bundle_and_build_executable(
    project_dir: Path,
    *,
    entry_script: str = "app_main.py",
    exe_name: str = "DeepPandaDeviceController",
    dry_run: bool = False,
) -> dict[str, Any]:
    """Stage 4: Validate entry & paths, invoke PyInstaller onefile build, and smoke-test --self-check."""
    entry_path = (project_dir / entry_script).resolve()
    if not entry_path.is_file():
        return {"ok": False, "stage": "4_bundle_build", "error": f"Missing entry script: {entry_path}"}

    try:
        py_compile.compile(str(entry_path), doraise=True)
        backend_py = project_dir / "device_backend.py"
        if backend_py.is_file():
            py_compile.compile(str(backend_py), doraise=True)
    except py_compile.PyCompileError as exc:
        return {"ok": False, "stage": "4_bundle_build", "error": f"SyntaxError: {exc}"}

    # Verify entry module imports cleanly via python -c before heavy PyInstaller work.
    precheck = subprocess.run(
        [sys.executable, str(entry_path), "--self-check"],
        cwd=str(project_dir),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=10,
        check=False,
    )
    if precheck.returncode != 0:
        return {
            "ok": False,
            "stage": "4_bundle_build",
            "error": (precheck.stderr or precheck.stdout or "Precheck failed").strip()[:1000],
        }

    pyinstaller_bin = find_pyinstaller_executable()
    if dry_run or not pyinstaller_bin:
        return {
            "ok": True,
            "stage": "4_bundle_build",
            "mode": "dry_run_precheck" if dry_run else "precheck_no_pyinstaller",
            "pyinstaller": pyinstaller_bin,
            "precheck_stdout": precheck.stdout.strip(),
            "exe_path": None,
        }

    dist_dir = project_dir / "dist"
    work_dir = project_dir / "build"
    spec_dir = project_dir / "spec"
    dist_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        pyinstaller_bin,
        "--noconfirm",
        "--clean",
        "--onefile",
        "--name",
        _slug_name(exe_name),
        "--distpath",
        str(dist_dir),
        "--workpath",
        str(work_dir),
        "--specpath",
        str(spec_dir),
        "--paths",
        str(project_dir),
        str(entry_path),
    ]
    build_proc = subprocess.run(
        cmd,
        cwd=str(project_dir),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
        check=False,
    )
    exe_candidate = dist_dir / (f"{_slug_name(exe_name)}.exe" if os.name == "nt" else _slug_name(exe_name))
    if build_proc.returncode != 0 or not exe_candidate.is_file():
        return {
            "ok": False,
            "stage": "4_bundle_build",
            "error": (build_proc.stderr or build_proc.stdout or "PyInstaller build failed")[-1200:],
        }

    smoke = subprocess.run(
        [str(exe_candidate), "--self-check"],
        cwd=str(dist_dir),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=20,
        check=False,
    )
    if smoke.returncode != 0:
        return {
            "ok": False,
            "stage": "4_bundle_build",
            "error": f"Executable smoke test failed ({smoke.returncode}): {(smoke.stderr or smoke.stdout)[:800]}",
        }

    return {
        "ok": True,
        "stage": "4_bundle_build",
        "mode": "pyinstaller_onefile",
        "exe_path": str(exe_candidate),
        "exe_size_bytes": exe_candidate.stat().st_size,
        "smoke_stdout": smoke.stdout.strip(),
    }


def _update_stage_state(completed: int, current_step: str, last_error: str | None = None) -> None:
    try:
        update_runtime_state(
            service_status="running" if completed < 5 else "idle",
            active_model="deeppanda-device-pipeline",
            total_steps=5,
            completed_steps=completed,
            current_step=current_step,
            last_error=last_error,
        )
    except Exception as exc:  # noqa: BLE001
        logger.debug("runtime_state update skipped: %s", exc)


def build_with_self_correction(
    output_dir: Path | str | None = None,
    *,
    target_hint: str = "",
    brief: str = "",
    compile_exe: bool = True,
    max_repairs: int = 3,
    inject_fault_once: bool = False,
    probe_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute the full 5-stage pipeline: Discover -> Analyze -> Generate -> Bundle/Build -> Self-Correct."""
    target_dir = (
        Path(output_dir).resolve()
        if output_dir
        else (native_brain_data_dir() / "device_builds" / f"build_{datetime.now(UTC).strftime('%Y%m%d_%H%M%S')}").resolve()
    )
    _update_stage_state(0, "1_discovery")
    discovery = discover_environment(target_hint=target_hint, probe_override=probe_override)

    _update_stage_state(1, "2_protocol_analysis")
    analysis = analyze_protocol_and_app(discovery, target_hint=f"{target_hint} {brief}".strip())

    _update_stage_state(2, "3_generation")
    gen = generate_device_control_app(
        target_dir,
        app_name=_slug_name(target_hint or "DeepPanda3DController"),
        discovery=discovery,
        analysis=analysis,
        inject_broken_import_for_test=inject_fault_once,
    )

    _update_stage_state(3, "4_bundle_build")
    attempts: list[dict[str, Any]] = []
    repairs_applied: list[str] = []
    build_res: dict[str, Any] = {}
    for attempt_idx in range(1, max(1, max_repairs) + 2):
        build_res = bundle_and_build_executable(
            target_dir,
            exe_name=_slug_name(target_hint or "DeepPanda3DController"),
            dry_run=not compile_exe,
        )
        attempts.append({"attempt": attempt_idx, **build_res})
        if build_res.get("ok"):
            break
        err_msg = str(build_res.get("error") or "")
        _update_stage_state(4, "5_self_correction", last_error=err_msg[:240])
        patched = _repair_generated_source(target_dir, err_msg)
        if not patched:
            break
        repairs_applied.extend(patched)

    final_ok = bool(build_res.get("ok"))
    _update_stage_state(5 if final_ok else 4, "completed" if final_ok else "failed", None if final_ok else build_res.get("error"))
    return {
        "ok": final_ok,
        "output_dir": str(target_dir),
        "discovery": discovery,
        "analysis": analysis,
        "generation": gen,
        "build": build_res,
        "attempts": attempts,
        "repairs_applied": repairs_applied,
        "runtime_state_tracked": True,
    }


def generate_device_sft_dataset(output_path: Path | str | None = None) -> dict[str, Any]:
    """Generate focused 4-scenario SFT/LoRA JSONL dataset covering the Device & .EXE Pipeline rules."""
    target = Path(output_path).resolve() if output_path else (native_brain_data_dir() / "device_pipeline_sft.jsonl")
    target.parent.mkdir(parents=True, exist_ok=True)
    examples: list[dict[str, Any]] = [
        {
            "scenario": "1_language_translation_isolation",
            "instruction": "Translate ONLY this technical note to English; ignore unrelated RAG context.",
            "input": "COM4 portunda 115200 baud Marlin G-code bağlantısı doğrulandı; M112 acil durdurma aktif.",
            "output": "Marlin G-code connection at 115200 baud was verified on COM4; M112 emergency stop is active.",
        },
        {
            "scenario": "2_discovery_and_safe_printer_ui",
            "instruction": "3D yazıcıyı keşfet, protokol analizine göre güvenli Tkinter kontrol arayüzü ve Python betiği üret.",
            "input": "Keşif bulgusu: Win32_SerialPort -> COM3 (CH340 USB-SERIAL), Moonraker yok.",
            "output": (
                "Protokol analizi: COM3 üzerinde Marlin UART (115200 baud, M105/M114/M104/M140/M112). "
                "Güvenlik sınırı: MAX_NOZZLE_TEMP_C=260, MAX_BED_TEMP_C=110, bağlantısız komut engeli ve "
                "M112 acil durdurma düğmeli Tkinter kontrol arayüzü üretildi."
            ),
        },
        {
            "scenario": "3_bundle_and_exe_preparation",
            "instruction": "Çoklu modülleri tek giriş noktasında birleştir, sys._MEIPASS yolunu koru ve .exe derle.",
            "input": "device_backend.py + app_main.py + requirements.txt -> onefile PyInstaller .exe",
            "output": (
                "resource_path() içinde getattr(sys, '_MEIPASS', parent) kullanılarak paket içi yollar korundu, "
                "py_compile doğrulaması geçti ve pyinstaller --onefile ile --self-check doğrulamalı .exe derlendi."
            ),
        },
        {
            "scenario": "4_compile_error_self_correction",
            "instruction": "Derleme veya çalışma zamanı hatasını çözümle, düzelt ve .exe paketini yeniden üret.",
            "input": "Stderr: ModuleNotFoundError: No module named '__nonexistent_dp_pkg' in app_main.py",
            "output": (
                "Hata ayrıştırıldı: app_main.py içindeki hatalı içe aktarma kaldırıldı, py_compile doğrulandı ve "
                "PyInstaller --onefile yeniden derlenerek --self-check çıkış kodu 0 ile doğrulandı."
            ),
        },
    ]
    with target.open("w", encoding="utf-8") as fh:
        for row in examples:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    return {
        "ok": True,
        "dataset_path": str(target),
        "example_count": len(examples),
        "scenarios": [e["scenario"] for e in examples],
    }
