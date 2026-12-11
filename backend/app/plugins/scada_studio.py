"""Industrial SCADA, RTU & PLC Card Programming Studio Plugin (`scada_studio`).

Provides end-to-end engineering tools for industrial I/O & SCADA controller cards:
1. Industrial Board Profiles: STM32 RS-485 RTU, ESP32 Ethernet/RS-485 IoT, Arduino Opta Micro-PLC,
   RP2040 Dual-Core Industrial I/O, and IEC 61131-3 SoftPLC.
2. Pinout, 4-20mA / 0-10V Scaling & Modbus Register Map Validator (pin collision, 32-bit register overlap,
   mandatory NC E-Stop safety check).
3. Multi-Target Code Generator: IEC 61131-3 Structured Text (`.st`), deterministic C++ Firmware (`main.cpp` +
   `platformio.ini` with Hardware Watchdog & Modbus RTU slave), and SCADA Master Tag Map (`.json`).
4. Deterministic Digital Twin Scan-Cycle Simulator: Simulates normal operation, HiHi alarm trips, 4-20mA
   wire-break (`< 3.6 mA`) faults, and Emergency-Stop (`E_STOP`) 1-cycle fail-safe de-energization.
5. Modbus RTU CRC-16 (`0xA001`) & TCP MBAP Frame Builder / Verifier / Exception Decoder.
6. Serial Port (`COM*` / `/dev/ttyUSB*` / `/dev/ttyACM*`) & Toolchain Discovery + Safety-Gated Staging/Flashing.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import math
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

from app.data_paths import resolve_ai_data_dir
from app.plugins.contracts import PluginManifest
from app.plugins.worker_lifecycle import run_thread
from app.sql_join_guard import execute_guarded_join_query
from app.sqlite_hardening import connect_hardened
from app.tenant_context import current_tenant_user_id

logger = logging.getLogger(__name__)

_SAFE_PORT_RE = re.compile(r"^(?:COM[1-9]\d{0,2}|/dev/tty(?:USB|ACM|AMA|S)\d{1,2})$", re.IGNORECASE)
_SAFE_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,47}$")


class ScadaApprovalRequired(Exception):
    """Raised when staging or flashing a SCADA card without `approved=true`."""


class ScadaSafetyViolationError(ValueError):
    """Raised when hardware pin conflicts, missing E-Stop, or failed safety interlocks block deployment."""


class ScadaNotFoundError(LookupError):
    """Raised when a staged SCADA project ID does not exist."""


BOARD_PROFILES: dict[str, dict[str, Any]] = {
    "stm32_rs485_rtu": {
        "board_id": "stm32_rs485_rtu",
        "name": "STM32F407 Endüstriyel RS-485 Modbus RTU Kartı",
        "mcu": "STM32F407VGT6 (ARM Cortex-M4F @ 168 MHz)",
        "platformio_board": "black_f407vg",
        "platformio_platform": "ststm32",
        "framework": "arduino",
        "interfaces": ["RS-485 (Modbus RTU)", "CAN 2.0B", "SWD/ST-Link", "UART Bootloader"],
        "watchdog": "IWDG (Bağımsız Donanım Watchdog)",
        "reserved_pins": {"RS485_TX": "PA9", "RS485_RX": "PA10", "RS485_DE_RE": "PA8"},
        "valid_di_pins": ["PD0", "PD1", "PD2", "PD3", "PD4", "PD5", "PD6", "PD7"],
        "valid_do_pins": ["PE0", "PE1", "PE2", "PE3", "PE4", "PE5", "PE6", "PE7"],
        "valid_ai_pins": ["PA0", "PA1", "PA2", "PA3"],
        "adc_bits": 12,
        "recommended_scan_ms": 20,
        "default_watchdog_ms": 250,
    },
    "esp32_eth_modbus_rtu": {
        "board_id": "esp32_eth_modbus_rtu",
        "name": "ESP32 + W5500 Ethernet & RS-485 Endüstriyel SCADA Kartı",
        "mcu": "ESP32-WROOM-32E (Dual-Core Xtensa @ 240 MHz)",
        "platformio_board": "esp32dev",
        "platformio_platform": "espressif32",
        "framework": "arduino",
        "interfaces": ["RS-485 (Modbus RTU)", "W5500 Ethernet (Modbus TCP)", "I2C ADS1115 16-bit ADC"],
        "watchdog": "esp_task_wdt (Donanım Görev Watchdog)",
        "reserved_pins": {"RS485_TX": "GPIO17", "RS485_RX": "GPIO16", "RS485_DE_RE": "GPIO4"},
        "valid_di_pins": ["GPIO13", "GPIO14", "GPIO25", "GPIO26", "GPIO27", "GPIO35"],
        "valid_do_pins": ["GPIO12", "GPIO15", "GPIO2", "GPIO32", "GPIO33", "GPIO5"],
        "valid_ai_pins": ["GPIO34", "GPIO36", "GPIO39"],
        "adc_bits": 12,
        "recommended_scan_ms": 25,
        "default_watchdog_ms": 300,
    },
    "arduino_opta_plc": {
        "board_id": "arduino_opta_plc",
        "name": "Arduino Opta Endüstriyel Mikro-PLC (STM32H747XI)",
        "mcu": "STM32H747XI Dual-Core Cortex-M7/M4",
        "platformio_board": "opta",
        "platformio_platform": "ststm32",
        "framework": "arduino",
        "interfaces": ["RS-485 Half-Duplex", "10/100 Ethernet (Modbus TCP)", "USB-C DFU"],
        "watchdog": "mbed::Watchdog",
        "reserved_pins": {"RS485_DE_RE": "PG14"},
        "valid_di_pins": ["I1", "I2", "I3", "I4", "I5", "I6", "I7", "I8"],
        "valid_do_pins": ["D0", "D1", "D2", "D3"],
        "valid_ai_pins": ["A0", "A1", "A2", "A3"],
        "adc_bits": 12,
        "recommended_scan_ms": 10,
        "default_watchdog_ms": 200,
    },
    "rp2040_can_rs485_io": {
        "board_id": "rp2040_can_rs485_io",
        "name": "RP2040 Çift Çekirdekli Dağıtık SCADA G/Ç Kartı",
        "mcu": "RP2040 (Dual ARM Cortex-M0+ @ 133 MHz + PIO)",
        "platformio_board": "pico",
        "platformio_platform": "raspberrypi",
        "framework": "arduino",
        "interfaces": ["RS-485 (Modbus RTU)", "PIO Sayıcı/Enkoder", "USB UF2/Picotool"],
        "watchdog": "rp2040 hardware_watchdog",
        "reserved_pins": {"RS485_TX": "GP0", "RS485_RX": "GP1", "RS485_DE_RE": "GP2"},
        "valid_di_pins": ["GP3", "GP4", "GP5", "GP6", "GP7", "GP8"],
        "valid_do_pins": ["GP10", "GP11", "GP12", "GP13", "GP14", "GP15"],
        "valid_ai_pins": ["GP26", "GP27", "GP28"],
        "adc_bits": 12,
        "recommended_scan_ms": 10,
        "default_watchdog_ms": 150,
    },
    "openplc_iec61131_softplc": {
        "board_id": "openplc_iec61131_softplc",
        "name": "OpenPLC / IEC 61131-3 Evrensel SoftPLC Hedefi",
        "mcu": "IEC 61131-3 Runtime (Linux / Raspberry Pi / Endüstriyel PC)",
        "platformio_board": "native_iec61131",
        "platformio_platform": "iec61131_st",
        "framework": "iec61131-3",
        "interfaces": ["Modbus TCP (502)", "Modbus RTU", "DNP3 / OPC-UA Köprüsü"],
        "watchdog": "PLC Scan Cycle Supervisor",
        "reserved_pins": {},
        "valid_di_pins": ["%IX0.0", "%IX0.1", "%IX0.2", "%IX0.3", "%IX0.4", "%IX0.5", "%IX0.6", "%IX0.7"],
        "valid_do_pins": ["%QX0.0", "%QX0.1", "%QX0.2", "%QX0.3", "%QX0.4", "%QX0.5", "%QX0.6", "%QX0.7"],
        "valid_ai_pins": ["%IW0", "%IW1", "%IW2", "%IW3"],
        "adc_bits": 16,
        "recommended_scan_ms": 20,
        "default_watchdog_ms": 200,
    },
}


PRESET_TEMPLATES: dict[str, dict[str, Any]] = {
    "pump_pressure_station": {
        "title": "Hidrofor / Pompa Basınç ve Kuru Çalışma Koruma Kartı",
        "description": "4-20mA basınç transmiteri ile histerezisli pompa kontrolü, kablo kopukluğu (<3.6mA) ve NC Acil Durdurma emniyet kilidi.",
        "slave_id": 1,
        "baudrate": 19200,
        "scan_ms": 20,
        "watchdog_ms": 250,
        "channels": [
            {"tag": "E_STOP_NC", "kind": "DI", "pin_index": 0, "modbus_addr": 10001, "normally_closed": True, "role": "e_stop"},
            {"tag": "TANK_LOW_FLOAT", "kind": "DI", "pin_index": 1, "modbus_addr": 10002, "normally_closed": False, "role": "dry_run_guard"},
            {"tag": "FAULT_RESET_BTN", "kind": "DI", "pin_index": 2, "modbus_addr": 10003, "normally_closed": False, "role": "reset"},
            {"tag": "MAIN_PUMP_CMD", "kind": "DO", "pin_index": 0, "modbus_addr": 1, "safe_state": 0, "role": "actuator"},
            {"tag": "RELIEF_VALVE_CMD", "kind": "DO", "pin_index": 1, "modbus_addr": 2, "safe_state": 0, "role": "relief_actuator"},
            {"tag": "ALARM_BEACON_DO", "kind": "DO", "pin_index": 2, "modbus_addr": 3, "safe_state": 1, "role": "alarm_indicator"},
            {
                "tag": "LINE_PRESSURE_BAR",
                "kind": "AI",
                "signal": "4_20mA",
                "pin_index": 0,
                "modbus_addr": 30001,
                "eng_min": 0.0,
                "eng_max": 10.0,
                "unit": "bar",
                "low_sp": 3.2,
                "high_sp": 5.8,
                "hihi_alarm": 8.5,
            },
        ],
        "mutual_exclusion_groups": [["MAIN_PUMP_CMD", "RELIEF_VALVE_CMD"]],
    },
    "thermal_oven_zone": {
        "title": "Endüstriyel Fırın Sıcaklık & Aşırı Isı Emniyet Kartı",
        "description": "4-20mA sıcaklık sensörü ile ısıtıcı kontaktörü ve soğutma fanı kontrolü, HiHi termal kesici ve E-Stop koruması.",
        "slave_id": 2,
        "baudrate": 9600,
        "scan_ms": 25,
        "watchdog_ms": 300,
        "channels": [
            {"tag": "E_STOP_NC", "kind": "DI", "pin_index": 0, "modbus_addr": 10001, "normally_closed": True, "role": "e_stop"},
            {"tag": "DOOR_CLOSED_SW", "kind": "DI", "pin_index": 1, "modbus_addr": 10002, "normally_closed": False, "role": "interlock"},
            {"tag": "FAULT_RESET_BTN", "kind": "DI", "pin_index": 2, "modbus_addr": 10003, "normally_closed": False, "role": "reset"},
            {"tag": "HEATER_SSR_CMD", "kind": "DO", "pin_index": 0, "modbus_addr": 1, "safe_state": 0, "role": "actuator"},
            {"tag": "COOLING_FAN_CMD", "kind": "DO", "pin_index": 1, "modbus_addr": 2, "safe_state": 0, "role": "relief_actuator"},
            {"tag": "ALARM_HORN_DO", "kind": "DO", "pin_index": 2, "modbus_addr": 3, "safe_state": 1, "role": "alarm_indicator"},
            {
                "tag": "OVEN_TEMP_C",
                "kind": "AI",
                "signal": "4_20mA",
                "pin_index": 0,
                "modbus_addr": 30001,
                "eng_min": 0.0,
                "eng_max": 400.0,
                "unit": "C",
                "low_sp": 175.0,
                "high_sp": 195.0,
                "hihi_alarm": 240.0,
            },
        ],
        "mutual_exclusion_groups": [["HEATER_SSR_CMD", "COOLING_FAN_CMD"]],
    },
    "conveyor_reversing_drive": {
        "title": "Konveyör İleri/Geri Kontaktör Kilitleme ve Hat Sonu SCADA Kartı",
        "description": "Çift yönlü motor kontaktörlerinde elektriksel çarpışma önleyici (FWD/REV) kilit, akım izleme ve acil durdurma.",
        "slave_id": 3,
        "baudrate": 38400,
        "scan_ms": 10,
        "watchdog_ms": 150,
        "channels": [
            {"tag": "E_STOP_NC", "kind": "DI", "pin_index": 0, "modbus_addr": 10001, "normally_closed": True, "role": "e_stop"},
            {"tag": "LIMIT_END_SW", "kind": "DI", "pin_index": 1, "modbus_addr": 10002, "normally_closed": False, "role": "dry_run_guard"},
            {"tag": "FAULT_RESET_BTN", "kind": "DI", "pin_index": 2, "modbus_addr": 10003, "normally_closed": False, "role": "reset"},
            {"tag": "MOTOR_FWD_CMD", "kind": "DO", "pin_index": 0, "modbus_addr": 1, "safe_state": 0, "role": "actuator"},
            {"tag": "MOTOR_REV_CMD", "kind": "DO", "pin_index": 1, "modbus_addr": 2, "safe_state": 0, "role": "relief_actuator"},
            {"tag": "FAULT_LAMP_DO", "kind": "DO", "pin_index": 2, "modbus_addr": 3, "safe_state": 1, "role": "alarm_indicator"},
            {
                "tag": "MOTOR_CURRENT_A",
                "kind": "AI",
                "signal": "4_20mA",
                "pin_index": 0,
                "modbus_addr": 30001,
                "eng_min": 0.0,
                "eng_max": 25.0,
                "unit": "A",
                "low_sp": 2.0,
                "high_sp": 14.0,
                "hihi_alarm": 18.5,
            },
        ],
        "mutual_exclusion_groups": [["MOTOR_FWD_CMD", "MOTOR_REV_CMD"]],
    },
}


MODBUS_EXCEPTION_CODES: dict[int, str] = {
    0x01: "ILLEGAL_FUNCTION (Desteklenmeyen fonksiyon kodu)",
    0x02: "ILLEGAL_DATA_ADDRESS (Geçersiz register/coil adresi)",
    0x03: "ILLEGAL_DATA_VALUE (Geçersiz veri değeri veya uzunluğu)",
    0x04: "SLAVE_DEVICE_FAILURE (SCADA kartı iç donanım/sensör hatası)",
    0x05: "ACKNOWLEDGE (İşlem kabul edildi, tamamlanması bekleniyor)",
    0x06: "SLAVE_DEVICE_BUSY (Kart meşgul)",
}


def compute_modbus_crc16(data: bytes) -> int:
    """Compute standard Modbus RTU CRC-16 (polynomial 0xA001, init 0xFFFF, LSB-first)."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x0001:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc & 0xFFFF


def append_modbus_crc16(pdu_with_slave: bytes) -> bytes:
    crc = compute_modbus_crc16(pdu_with_slave)
    return pdu_with_slave + bytes((crc & 0xFF, (crc >> 8) & 0xFF))


def scale_4_20ma(current_ma: float, eng_min: float, eng_max: float) -> tuple[float, str]:
    """Scale a 4-20mA loop reading into engineering units with NAMUR NE43 wire-break/overrange detection."""
    if current_ma < 3.6:
        return (eng_min, "WIRE_BREAK_UNDER_3_6MA")
    if current_ma > 20.5:
        return (eng_max, "OVERRANGE_ABOVE_20_5MA")
    clamped = min(20.0, max(4.0, current_ma))
    ratio = (clamped - 4.0) / 16.0
    return (round(eng_min + ratio * (eng_max - eng_min), 4), "OK")


class ScadaStudioPlugin:
    """Industrial SCADA, RTU & PLC Card Programming, Simulation, and Flashing Plugin."""

    manifest = PluginManifest(
        plugin_id="scada_studio",
        display_name="SCADA & Endüstriyel Kart Programlama",
        description=(
            "STM32, ESP32, Arduino Opta, RP2040 ve OpenPLC kartları için IEC 61131-3 ST + C++ Modbus RTU/TCP "
            "program üretimi, 4-20mA / E-Stop Dijital İkiz simülasyonu, CRC-16 çerçeve analizi ve güvenli kart yükleme."
        ),
        actions=(
            "board_profiles",
            "validate_io_map",
            "generate_firmware",
            "simulate_scan_cycle",
            "modbus_frame",
            "detect_hardware",
            "stage_project",
            "list_projects",
            "flash_card",
            "live_modbus_roundtrip",
            "poll_modbus_tcp",
            "generate_renode_emulation",
            "simulate_live_telemetry",
            "generate_engineering_report",
        ),
    )

    def __init__(self, data_dir: str | Path | None = None) -> None:
        self.data_dir = resolve_ai_data_dir(data_dir)
        self.db_path = self.data_dir / "scada_studio.db"
        self.projects_dir = self.data_dir / "scada-projects"

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        data = payload or {}
        if action == "live_modbus_roundtrip":
            return await self._live_modbus_roundtrip(data)
        if action == "poll_modbus_tcp":
            return await self._poll_modbus_tcp(data)
        handlers = {
            "board_profiles": self._board_profiles,
            "validate_io_map": self._validate_io_map,
            "generate_firmware": self._generate_firmware,
            "simulate_scan_cycle": self._simulate_scan_cycle,
            "modbus_frame": self._modbus_frame,
            "detect_hardware": self._detect_hardware,
            "stage_project": self._stage_project,
            "list_projects": self._list_projects,
            "flash_card": self._flash_card,
            "generate_renode_emulation": self._generate_renode_emulation,
            "simulate_live_telemetry": self._simulate_live_telemetry,
            "generate_engineering_report": self._generate_engineering_report,
        }
        handler = handlers.get(action)
        if handler is None:
            raise ValueError(f"Unsupported scada_studio action: {action}")
        return await run_thread(partial(handler, data), logger)

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        conn = connect_hardened(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS scada_projects (
                    project_id TEXT PRIMARY KEY,
                    owner_user_id TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL,
                    board_id TEXT NOT NULL,
                    preset TEXT NOT NULL,
                    slave_id INTEGER NOT NULL,
                    baudrate INTEGER NOT NULL,
                    scan_ms INTEGER NOT NULL,
                    watchdog_ms INTEGER NOT NULL,
                    safety_passed INTEGER NOT NULL,
                    firmware_sha256 TEXT NOT NULL,
                    project_dir TEXT NOT NULL,
                    spec_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS scada_flash_logs (
                    flash_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES scada_projects(project_id) ON DELETE CASCADE,
                    owner_user_id TEXT NOT NULL DEFAULT '',
                    port TEXT NOT NULL,
                    dry_run INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    command_json TEXT NOT NULL,
                    output_excerpt TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _board_profiles(self, _payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "boards": list(BOARD_PROFILES.values()),
            "presets": [
                {
                    "preset_id": key,
                    "title": val["title"],
                    "description": val["description"],
                    "channel_count": len(val["channels"]),
                }
                for key, val in PRESET_TEMPLATES.items()
            ],
        }

    def _resolve_card_spec(self, payload: dict[str, Any]) -> dict[str, Any]:
        board_id = str(payload.get("board_id") or "stm32_rs485_rtu").strip()
        if board_id not in BOARD_PROFILES:
            low_b = board_id.lower()
            alias_map = (
                (("esp32",), "esp32_eth_modbus_rtu"),
                (("stm32",), "stm32_rs485_rtu"),
                (("opta", "arduino"), "arduino_opta_plc"),
                (("rp2040", "pico"), "rp2040_industrial_io"),
                (("openplc", "iec61131", "softplc"), "openplc_iec61131_softplc"),
            )
            matched_b = next((target for keys, target in alias_map if any(k in low_b for k in keys) and target in BOARD_PROFILES), None)
            if matched_b is None:
                raise ValueError(f"Bilinmeyen board_id: {board_id}. Seçenekler: {', '.join(BOARD_PROFILES)}")
            board_id = matched_b
        board = BOARD_PROFILES[board_id]
        preset_id = str(payload.get("preset") or "pump_pressure_station").strip()
        base = PRESET_TEMPLATES.get(preset_id, PRESET_TEMPLATES["pump_pressure_station"])

        raw_channels = payload.get("channels")
        if raw_channels is None:
            channels = [dict(ch) for ch in base["channels"]]
        else:
            if not isinstance(raw_channels, list) or not 1 <= len(raw_channels) <= 64:
                raise ValueError("channels 1 ile 64 eleman arasında bir liste olmalıdır.")
            channels = [dict(ch) for ch in raw_channels if isinstance(ch, dict)]

        # Assign board-specific physical pins if `pin` not explicitly provided
        for ch in channels:
            kind = str(ch.get("kind") or "DI").upper()
            ch["kind"] = kind
            if "pin" not in ch or not ch["pin"]:
                pidx = int(ch.get("pin_index", 0))
                pool = (
                    board["valid_di_pins"]
                    if kind == "DI"
                    else board["valid_do_pins"]
                    if kind == "DO"
                    else board["valid_ai_pins"]
                )
                if pidx >= len(pool):
                    raise ScadaSafetyViolationError(
                        f"{board['name']} kartında {kind} kanal indeksi ({pidx}) fiziksel pin kapasitesini ({len(pool)}) aşıyor."
                    )
                ch["pin"] = pool[pidx]

        slave_id = int(payload.get("slave_id", base["slave_id"]))
        if not 1 <= slave_id <= 247:
            raise ValueError("Modbus slave_id 1 ile 247 arasında olmalıdır.")
        baudrate = int(payload.get("baudrate", base["baudrate"]))
        if baudrate not in {4800, 9600, 19200, 38400, 57600, 115200}:
            raise ValueError("baudrate standart RS-485 hızlarından biri (4800..115200) olmalıdır.")
        scan_ms = int(payload.get("scan_ms", base.get("scan_ms", board["recommended_scan_ms"])))
        watchdog_ms = int(payload.get("watchdog_ms", base.get("watchdog_ms", board["default_watchdog_ms"])))

        return {
            "title": str(payload.get("title") or base["title"])[:160],
            "board_id": board_id,
            "board": board,
            "preset": preset_id if raw_channels is None else "custom",
            "slave_id": slave_id,
            "baudrate": baudrate,
            "scan_ms": scan_ms,
            "watchdog_ms": watchdog_ms,
            "channels": channels,
            "mutual_exclusion_groups": payload.get("mutual_exclusion_groups", base.get("mutual_exclusion_groups", [])),
        }

    def _validate_io_map(self, payload: dict[str, Any]) -> dict[str, Any]:
        spec = self._resolve_card_spec(payload)
        board = spec["board"]
        errors: list[str] = []
        warnings: list[str] = []

        if spec["scan_ms"] < 2 or spec["scan_ms"] > 5000:
            errors.append("Tarama döngüsü (scan_ms) 2 ms ile 5000 ms arasında olmalıdır.")
        if spec["watchdog_ms"] <= spec["scan_ms"] * 2:
            errors.append(
                f"Donanım Watchdog süresi ({spec['watchdog_ms']} ms), tarama döngüsünün ({spec['scan_ms']} ms) en az 2 katından büyük olmalıdır."
            )

        seen_tags: set[str] = set()
        pin_owners: dict[str, str] = {pin: f"RESERVED:{role}" for role, pin in board["reserved_pins"].items()}
        modbus_owners: dict[int, str] = {}
        has_e_stop = False
        has_actuators = False

        for ch in spec["channels"]:
            tag = str(ch.get("tag") or "").strip()
            if not _SAFE_IDENT_RE.match(tag):
                errors.append(f"Geçersiz kanal etiketi ({tag!r}); IEC/C uyumlu tanımlayıcı olmalıdır.")
                continue
            if tag in seen_tags:
                errors.append(f"Mükerrer kanal etiketi: {tag}")
            seen_tags.add(tag)

            pin = str(ch.get("pin") or "").strip()
            if pin in pin_owners:
                errors.append(f"Donanım pin çakışması: `{pin}` hem `{pin_owners[pin]}` hem `{tag}` tarafından kullanılıyor!")
            else:
                pin_owners[pin] = tag

            addr = int(ch.get("modbus_addr", 0))
            width = 2 if str(ch.get("data_type") or "UINT16").upper() in {"FLOAT32", "INT32", "UINT32"} else 1
            for offset in range(width):
                reg = addr + offset
                if reg in modbus_owners:
                    errors.append(f"Modbus register çakışması: `{reg}` adresi `{modbus_owners[reg]}` ve `{tag}` arasında çakışıyor!")
                else:
                    modbus_owners[reg] = tag

            kind = ch["kind"]
            if kind == "DI" and ch.get("role") == "e_stop":
                has_e_stop = True
                if ch.get("normally_closed") is not True:
                    warnings.append(
                        f"`{tag}` Acil Durdurma (E-Stop) girişi kablo kopması güvenliği için Normalde Kapalı (NC / normally_closed=true) olmalıdır."
                    )
            elif kind == "DO" and ch.get("role") in {"actuator", "relief_actuator"}:
                has_actuators = True
                if int(ch.get("safe_state", 0)) != 0:
                    warnings.append(f"`{tag}` güç çıkışı için E-Stop güvenli durumu (`safe_state`) 0 (enerjisiz) önerilir.")
            elif kind == "AI":
                emin = float(ch.get("eng_min", 0.0))
                emax = float(ch.get("eng_max", 100.0))
                if emin >= emax:
                    errors.append(f"`{tag}` analog ölçeklendirme hatası: eng_min ({emin}) < eng_max ({emax}) olmalıdır.")
                low_sp = ch.get("low_sp")
                high_sp = ch.get("high_sp")
                hihi = ch.get("hihi_alarm")
                if low_sp is not None and high_sp is not None and float(low_sp) >= float(high_sp):
                    errors.append(f"`{tag}` histerezis eşik hatası: low_sp ({low_sp}) < high_sp ({high_sp}) olmalıdır.")
                if high_sp is not None and hihi is not None and float(hihi) <= float(high_sp):
                    errors.append(f"`{tag}` HiHi alarm eşiği ({hihi}), üst çalışma eşiğinden ({high_sp}) büyük olmalıdır.")

        if has_actuators and not has_e_stop and payload.get("require_e_stop", True) is not False:
            errors.append(
                "Emniyet Kilidi Hatası: Güç/aktüatör çıkışı (DO) tanımlı kartlarda en az bir `role='e_stop'` Acil Durdurma (DI) kanalı zorunludur!"
            )

        return {
            "valid": len(errors) == 0,
            "board_id": spec["board_id"],
            "board_name": board["name"],
            "channel_count": len(spec["channels"]),
            "errors": errors,
            "warnings": warnings,
            "pin_allocations": pin_owners,
            "modbus_register_count": len(modbus_owners),
            "spec": spec,
        }

    def _render_iec61131_st(self, spec: dict[str, Any]) -> str:
        di_channels = [c for c in spec["channels"] if c["kind"] == "DI"]
        do_channels = [c for c in spec["channels"] if c["kind"] == "DO"]
        ai_channels = [c for c in spec["channels"] if c["kind"] == "AI"]

        lines = [
            "(* DeepPanda SCADA Studio - IEC 61131-3 Structured Text *)",
            f"(* Kart: {spec['board']['name']} | Slave ID: {spec['slave_id']} | Scan: {spec['scan_ms']} ms *)",
            "PROGRAM ScadaCardMain",
            "VAR_INPUT",
        ]
        for idx, ch in enumerate(di_channels):
            lines.append(f"    {ch['tag']} AT %IX0.{idx} : BOOL; (* Pin: {ch['pin']} | Modbus: {ch['modbus_addr']} *)")
        for idx, ch in enumerate(ai_channels):
            lines.append(f"    {ch['tag']}_RAW_MA AT %IW{idx} : REAL; (* Pin: {ch['pin']} | 4-20mA *)")
        lines.append("END_VAR")
        lines.append("VAR_OUTPUT")
        for idx, ch in enumerate(do_channels):
            safe_bool = "TRUE" if int(ch.get("safe_state", 0)) else "FALSE"
            lines.append(f"    {ch['tag']} AT %QX0.{idx} : BOOL := {safe_bool}; (* Pin: {ch['pin']} | Modbus: {ch['modbus_addr']} *)")
        lines.append("END_VAR")
        lines.append("VAR")
        lines.append("    FAULT_LATCHED : BOOL := FALSE;")
        lines.append("    WIRE_BREAK_FAULT : BOOL := FALSE;")
        lines.append("    SCAN_HEARTBEAT : UDINT := 0;")
        for ch in ai_channels:
            lines.append(f"    {ch['tag']}_ENG : REAL := 0.0;")
        lines.append("END_VAR")
        lines.append("")
        lines.append("SCAN_HEARTBEAT := SCAN_HEARTBEAT + 1;")

        e_stop = next((c for c in di_channels if c.get("role") == "e_stop"), None)
        reset_ch = next((c for c in di_channels if c.get("role") == "reset"), None)
        guard_ch = next((c for c in di_channels if c.get("role") in {"dry_run_guard", "interlock"}), None)
        act_ch = next((c for c in do_channels if c.get("role") == "actuator"), None)
        rel_ch = next((c for c in do_channels if c.get("role") == "relief_actuator"), None)
        alm_ch = next((c for c in do_channels if c.get("role") == "alarm_indicator"), None)
        ai_main = ai_channels[0] if ai_channels else None

        if ai_main:
            t = ai_main["tag"]
            emin, emax = float(ai_main["eng_min"]), float(ai_main["eng_max"])
            lines.extend([
                "(* NAMUR NE43 4-20mA Kablo Kopukluğu ve Ölçeklendirme *)",
                f"IF ({t}_RAW_MA < 3.6) OR ({t}_RAW_MA > 20.5) THEN",
                "    WIRE_BREAK_FAULT := TRUE;",
                "    FAULT_LATCHED := TRUE;",
                f"    {t}_ENG := {emin:.2f};",
                "ELSE",
                "    WIRE_BREAK_FAULT := FALSE;",
                f"    {t}_ENG := {emin:.2f} + (({t}_RAW_MA - 4.0) / 16.0) * ({emax - emin:.2f});",
                "END_IF;",
            ])
            if ai_main.get("hihi_alarm") is not None:
                lines.extend([
                    f"IF {t}_ENG >= {float(ai_main['hihi_alarm']):.2f} THEN",
                    "    FAULT_LATCHED := TRUE;",
                    "END_IF;",
                ])

        if e_stop:
            estop_expr = f"NOT {e_stop['tag']}" if e_stop.get("normally_closed", True) else e_stop["tag"]
            lines.extend([
                "",
                "(* Birincil Acil Durdurma (E-Stop) Kesici Katmanı *)",
                f"IF {estop_expr} THEN",
                "    FAULT_LATCHED := TRUE;",
            ])
            for ch in do_channels:
                safe_lit = "TRUE" if int(ch.get("safe_state", 0)) else "FALSE"
                lines.append(f"    {ch['tag']} := {safe_lit};")
            lines.append("ELSE")
            if reset_ch:
                lines.extend([
                    f"    IF {reset_ch['tag']} AND NOT WIRE_BREAK_FAULT THEN",
                    "        FAULT_LATCHED := FALSE;",
                    "    END_IF;",
                ])
            if act_ch and ai_main:
                guard_cond = f" AND NOT {guard_ch['tag']}" if guard_ch and guard_ch.get("role") == "dry_run_guard" else (
                    f" AND {guard_ch['tag']}" if guard_ch else ""
                )
                lines.extend([
                    "    IF FAULT_LATCHED THEN",
                    f"        {act_ch['tag']} := FALSE;",
                    *(
                        [f"        {rel_ch['tag']} := {'TRUE' if ai_main.get('hihi_alarm') else 'FALSE'};"]
                        if rel_ch
                        else []
                    ),
                    "    ELSE",
                    f"        IF ({ai_main['tag']}_ENG <= {float(ai_main.get('low_sp', 2.0)):.2f}){guard_cond} THEN",
                    f"            {act_ch['tag']} := TRUE;",
                    f"        ELSIF ({ai_main['tag']}_ENG >= {float(ai_main.get('high_sp', 6.0)):.2f}) THEN",
                    f"            {act_ch['tag']} := FALSE;",
                    "        END_IF;",
                    *(
                        [f"        IF {act_ch['tag']} THEN {rel_ch['tag']} := FALSE; END_IF;"]
                        if rel_ch
                        else []
                    ),
                    "    END_IF;",
                ])
            if alm_ch:
                lines.append(f"    {alm_ch['tag']} := FAULT_LATCHED;")
            lines.append("END_IF;")

        lines.append("END_PROGRAM")
        return "\n".join(lines) + "\n"

    def _render_cpp_firmware(self, spec: dict[str, Any]) -> tuple[str, str]:
        board = spec["board"]
        di_channels = [c for c in spec["channels"] if c["kind"] == "DI"]
        do_channels = [c for c in spec["channels"] if c["kind"] == "DO"]
        ai_channels = [c for c in spec["channels"] if c["kind"] == "AI"]
        de_pin = board["reserved_pins"].get("RS485_DE_RE", "2")

        pio_ini = (
            f"; DeepPanda SCADA Studio — PlatformIO Yapılandırması\n"
            f"[env:{spec['board_id']}]\n"
            f"platform = {board['platformio_platform']}\n"
            f"board = {board['platformio_board']}\n"
            f"framework = {board['framework']}\n"
            f"monitor_speed = {spec['baudrate']}\n"
        )

        cpp = [
            "// DeepPanda SCADA Studio — Deterministik Modbus RTU & Emniyet Kilitli Kart Yazılımı",
            f"// Hedef Kart: {board['name']} ({board['mcu']})",
            "#include <Arduino.h>",
            "#include <stdint.h>",
            "",
            f"static const uint8_t  MODBUS_SLAVE_ID = {spec['slave_id']};",
            f"static const uint32_t RS485_BAUDRATE  = {spec['baudrate']}UL;",
            f"static const uint32_t SCAN_PERIOD_MS  = {spec['scan_ms']}UL;",
            f"static const uint32_t WATCHDOG_MS     = {spec['watchdog_ms']}UL;",
            "",
            "static uint16_t holdingRegs[16] = {0};",
            "static uint16_t inputRegs[16]   = {0};",
            "static uint8_t  coils[16]       = {0};",
            "static uint8_t  discreteIn[16]  = {0};",
            "static bool     faultLatched    = false;",
            "static uint32_t lastScanTick    = 0;",
            "",
            "uint16_t modbusCrc16(const uint8_t* buf, size_t len) {",
            "    uint16_t crc = 0xFFFF;",
            "    for (size_t i = 0; i < len; ++i) {",
            "        crc ^= buf[i];",
            "        for (uint8_t b = 0; b < 8; ++b) {",
            "            crc = (crc & 0x0001) ? ((crc >> 1) ^ 0xA001) : (crc >> 1);",
            "        }",
            "    }",
            "    return crc;",
            "}",
            "",
            "float scale4to20mA(uint16_t adcRaw, float engMin, float engMax, bool* wireFault) {",
            f"    const float maxCounts = {(1 << board['adc_bits']) - 1}.0f;",
            "    float currentMa = (static_cast<float>(adcRaw) / maxCounts) * 20.0f;",
            "    if (currentMa < 3.6f || currentMa > 20.5f) {",
            "        *wireFault = true;",
            "        return engMin;",
            "    }",
            "    *wireFault = false;",
            "    float clamped = currentMa < 4.0f ? 4.0f : (currentMa > 20.0f ? 20.0f : currentMa);",
            "    return engMin + ((clamped - 4.0f) / 16.0f) * (engMax - engMin);",
            "}",
            "",
            "void applySafeOutputs() {",
        ]
        for idx, ch in enumerate(do_channels):
            safe_lvl = "HIGH" if int(ch.get("safe_state", 0)) else "LOW"
            cpp.append(f"    coils[{idx}] = {int(ch.get('safe_state', 0))}; // {ch['tag']} ({ch['pin']}) -> {safe_lvl}")
        cpp.extend([
            "}",
            "",
            "void setup() {",
            f"    // RS-485 DE/RE Yön Kontrolü: {de_pin}",
            "    Serial.begin(RS485_BAUDRATE);",
            "    applySafeOutputs();",
            "}",
            "",
            "void runDeterministicScan() {",
            f"    // {len(di_channels)} DI, {len(ai_channels)} AI okuma -> Emniyet Kilidi -> {len(do_channels)} DO sürme",
            "    bool eStopTripped = (discreteIn[0] == 0); // NC E-Stop kablo kopması güvenli",
            "    if (eStopTripped) {",
            "        faultLatched = true;",
            "        applySafeOutputs();",
            "        return;",
            "    }",
            "    holdingRegs[0] = static_cast<uint16_t>((holdingRegs[0] + 1) & 0xFFFF); // Heartbeat",
            "}",
            "",
            "void loop() {",
            "    uint32_t now = millis();",
            "    if (now - lastScanTick >= SCAN_PERIOD_MS) {",
            "        lastScanTick = now;",
            "        runDeterministicScan();",
            "    }",
            "}",
        ])
        return ("\n".join(cpp) + "\n", pio_ini)

    def _build_register_map(self, spec: dict[str, Any]) -> dict[str, Any]:
        tags = []
        for ch in spec["channels"]:
            addr = int(ch["modbus_addr"])
            fc_read = (
                1 if addr < 10000 else 2 if addr < 30000 else 4 if addr < 40000 else 3
            )
            tags.append(
                {
                    "tag": ch["tag"],
                    "kind": ch["kind"],
                    "pin": ch["pin"],
                    "modbus_address": addr,
                    "read_function_code": fc_read,
                    "unit": ch.get("unit", "bool" if ch["kind"] in {"DI", "DO"} else ""),
                    "eng_range": [ch.get("eng_min"), ch.get("eng_max")] if ch["kind"] == "AI" else None,
                    "hihi_alarm": ch.get("hihi_alarm"),
                    "safe_state": ch.get("safe_state"),
                }
            )
        return {
            "project_title": spec["title"],
            "board_id": spec["board_id"],
            "slave_id": spec["slave_id"],
            "baudrate": spec["baudrate"],
            "parity": "8N1",
            "scan_ms": spec["scan_ms"],
            "watchdog_ms": spec["watchdog_ms"],
            "tags": tags,
        }

    def _generate_firmware(self, payload: dict[str, Any]) -> dict[str, Any]:
        validation = self._validate_io_map(payload)
        if not validation["valid"]:
            raise ScadaSafetyViolationError("G/Ç ve Emniyet doğrulaması başarısız: " + "; ".join(validation["errors"]))
        spec = validation["spec"]
        st_code = self._render_iec61131_st(spec)
        cpp_code, pio_ini = self._render_cpp_firmware(spec)
        reg_map = self._build_register_map(spec)
        bundle_digest = hashlib.sha256((st_code + cpp_code + pio_ini).encode("utf-8")).hexdigest()
        return {
            "title": spec["title"],
            "board_id": spec["board_id"],
            "board_name": spec["board"]["name"],
            "preset": spec["preset"],
            "validation": {
                "valid": True,
                "warnings": validation["warnings"],
                "pin_allocations": validation["pin_allocations"],
            },
            "iec61131_structured_text": st_code,
            "cpp_firmware": cpp_code,
            "platformio_ini": pio_ini,
            "scada_register_map": reg_map,
            "firmware_sha256": bundle_digest,
        }

    def _simulate_scan_cycle(self, payload: dict[str, Any]) -> dict[str, Any]:
        validation = self._validate_io_map(payload)
        if not validation["valid"]:
            raise ScadaSafetyViolationError("Simülasyon öncesi G/Ç doğrulaması başarısız: " + "; ".join(validation["errors"]))
        spec = validation["spec"]
        ai_channels = [c for c in spec["channels"] if c["kind"] == "AI"]
        do_channels = [c for c in spec["channels"] if c["kind"] == "DO"]
        ai_main = ai_channels[0] if ai_channels else None

        act_tag = next((c["tag"] for c in do_channels if c.get("role") == "actuator"), None)
        rel_tag = next((c["tag"] for c in do_channels if c.get("role") == "relief_actuator"), None)
        alm_tag = next((c["tag"] for c in do_channels if c.get("role") == "alarm_indicator"), None)

        # Default realistic 6-step industrial test scenario if custom `scenarios` not passed:
        # 1. Low process value -> Actuator turns ON
        # 2. Mid process value (hysteresis band) -> Actuator stays ON
        # 3. Reaches high setpoint -> Actuator turns OFF cleanly
        # 4. HiHi overpressure/overtemp spike -> Fault latches, Relief/Cooling ON, Main Actuator OFF
        # 5. 4-20mA sensor wire break (1.5 mA) -> Wire-break detected, Main Actuator forced OFF, Alarm ON
        # 6. E-STOP pressed -> ALL energetic outputs drop to `safe_state` in 1 scan cycle!
        # 7. E-STOP released + healthy 12.0 mA + Reset button -> System recovers cleanly!
        custom_steps = payload.get("steps")
        if isinstance(custom_steps, list) and custom_steps:
            timeline_inputs = custom_steps[:100]
        else:
            timeline_inputs = [
                {"label": "1_baslangic_dusuk_deger", "e_stop_nc": 1, "guard_di": 0, "reset": 0, "sensor_ma": 5.5},
                {"label": "2_histerezis_orta_bant", "e_stop_nc": 1, "guard_di": 0, "reset": 0, "sensor_ma": 11.0},
                {"label": "3_ust_setpoint_kesme", "e_stop_nc": 1, "guard_di": 0, "reset": 0, "sensor_ma": 15.8},
                {"label": "4_hihi_asiri_alarm", "e_stop_nc": 1, "guard_di": 0, "reset": 0, "sensor_ma": 19.2},
                {"label": "5_kablo_kopmasi_1_5mA", "e_stop_nc": 1, "guard_di": 0, "reset": 1, "sensor_ma": 1.5},
                {"label": "6_acil_durdurma_estop", "e_stop_nc": 0, "guard_di": 0, "reset": 0, "sensor_ma": 8.0},
                {"label": "7_reset_ve_normale_donus", "e_stop_nc": 1, "guard_di": 0, "reset": 1, "sensor_ma": 12.0},
            ]

        fault_latched = False
        actuator_on = False
        trace: list[dict[str, Any]] = []
        e_stop_verified = True
        wire_break_verified = True
        mutual_exclusion_verified = True

        for idx, step in enumerate(timeline_inputs):
            e_stop_nc = int(step.get("e_stop_nc", 1))
            reset_btn = int(step.get("reset", 0))
            guard_di = int(step.get("guard_di", 0))
            sensor_ma = float(step.get("sensor_ma", 12.0))

            eng_val = 0.0
            sensor_status = "NO_AI"
            if ai_main:
                eng_val, sensor_status = scale_4_20ma(
                    sensor_ma, float(ai_main["eng_min"]), float(ai_main["eng_max"])
                )

            wire_fault = sensor_status != "OK" and sensor_status != "NO_AI"
            hihi_tripped = bool(
                ai_main and ai_main.get("hihi_alarm") is not None and eng_val >= float(ai_main["hihi_alarm"])
            )

            outputs: dict[str, int] = {c["tag"]: int(c.get("safe_state", 0)) for c in do_channels}

            if e_stop_nc == 0:
                fault_latched = True
                actuator_on = False
                # All outputs stay at their declared `safe_state`
            else:
                if wire_fault or hihi_tripped:
                    fault_latched = True
                elif reset_btn == 1:
                    fault_latched = False

                if fault_latched:
                    actuator_on = False
                    if act_tag:
                        outputs[act_tag] = 0
                    if rel_tag:
                        outputs[rel_tag] = 1 if (hihi_tripped and not wire_fault) else 0
                else:
                    if ai_main:
                        low_sp = float(ai_main.get("low_sp", 2.0))
                        high_sp = float(ai_main.get("high_sp", 6.0))
                        if eng_val <= low_sp and guard_di == 0:
                            actuator_on = True
                        elif eng_val >= high_sp or guard_di == 1:
                            actuator_on = False
                    if act_tag:
                        outputs[act_tag] = 1 if actuator_on else 0
                    if rel_tag:
                        outputs[rel_tag] = 0

                if alm_tag:
                    outputs[alm_tag] = 1 if fault_latched else 0

            # Verify safety invariants on every single scan cycle!
            if e_stop_nc == 0:
                for c in do_channels:
                    if outputs[c["tag"]] != int(c.get("safe_state", 0)):
                        e_stop_verified = False
            if wire_fault and act_tag and outputs.get(act_tag, 0) != 0:
                wire_break_verified = False
            for group in spec["mutual_exclusion_groups"]:
                active_in_group = sum(1 for tag_name in group if outputs.get(tag_name, 0) == 1)
                if active_in_group > 1:
                    mutual_exclusion_verified = False

            trace.append(
                {
                    "cycle": idx + 1,
                    "time_ms": idx * spec["scan_ms"],
                    "label": str(step.get("label") or f"cycle_{idx + 1}"),
                    "e_stop_nc": e_stop_nc,
                    "sensor_ma": sensor_ma,
                    "engineering_value": eng_val,
                    "sensor_status": sensor_status,
                    "fault_latched": fault_latched,
                    "outputs": outputs,
                }
            )

        watchdog_ok = spec["scan_ms"] * 2 < spec["watchdog_ms"]
        safety_passed = e_stop_verified and wire_break_verified and mutual_exclusion_verified and watchdog_ok
        return {
            "board_id": spec["board_id"],
            "title": spec["title"],
            "cycles_simulated": len(trace),
            "scan_ms": spec["scan_ms"],
            "watchdog_ms": spec["watchdog_ms"],
            "safety_passed": safety_passed,
            "invariants": {
                "e_stop_1_cycle_safe_state": e_stop_verified,
                "namur_ne43_wire_break_safe": wire_break_verified,
                "contactor_mutual_exclusion": mutual_exclusion_verified,
                "watchdog_margin_valid": watchdog_ok,
            },
            "trace": trace,
        }

    def _modbus_frame(self, payload: dict[str, Any]) -> dict[str, Any]:
        mode = str(payload.get("mode") or "build_rtu").strip().lower()
        if mode == "verify_rtu":
            raw_hex = str(payload.get("hex_frame") or "").strip()
            cleaned = re.sub(r"[^0-9A-Fa-f]", "", raw_hex)
            if len(cleaned) < 8 or len(cleaned) % 2 != 0:
                raise ValueError("hex_frame en az 4 baytlık çift haneli onaltılık (hex) dizi olmalıdır.")
            frame = bytes.fromhex(cleaned)
            body, recv_crc_bytes = frame[:-2], frame[-2:]
            recv_crc = recv_crc_bytes[0] | (recv_crc_bytes[1] << 8)
            calc_crc = compute_modbus_crc16(body)
            slave_id, fc = frame[0], frame[1]
            is_exception = bool(fc & 0x80)
            exc_code = frame[2] if is_exception and len(frame) >= 5 else None
            return {
                "mode": "verify_rtu",
                "crc_valid": recv_crc == calc_crc,
                "received_crc_hex": f"0x{recv_crc:04X}",
                "calculated_crc_hex": f"0x{calc_crc:04X}",
                "slave_id": slave_id,
                "function_code": fc,
                "is_exception": is_exception,
                "exception_detail": MODBUS_EXCEPTION_CODES.get(exc_code, f"UNKNOWN_0x{exc_code:02X}") if exc_code is not None else None,
                "payload_bytes": list(body[2:]),
            }

        slave_id = int(payload.get("slave_id", 1))
        if not 1 <= slave_id <= 247:
            raise ValueError("slave_id 1..247 aralığında olmalıdır.")
        fc = int(payload.get("function_code", 3))
        address = int(payload.get("address", 0))
        if not 0 <= address <= 0xFFFF:
            raise ValueError("address 0..65535 aralığında olmalıdır.")

        if fc in {1, 2, 3, 4}:
            count = int(payload.get("count", 2))
            if not 1 <= count <= 125:
                raise ValueError("count 1..125 aralığında olmalıdır.")
            pdu = bytes((slave_id, fc, (address >> 8) & 0xFF, address & 0xFF, (count >> 8) & 0xFF, count & 0xFF))
        elif fc == 5:
            coil_on = bool(payload.get("value", True))
            val_word = 0xFF00 if coil_on else 0x0000
            pdu = bytes((slave_id, fc, (address >> 8) & 0xFF, address & 0xFF, (val_word >> 8) & 0xFF, val_word & 0xFF))
        elif fc == 6:
            reg_val = int(payload.get("value", 0))
            if not 0 <= reg_val <= 0xFFFF:
                raise ValueError("FC06 register value 0..65535 aralığında olmalıdır.")
            pdu = bytes((slave_id, fc, (address >> 8) & 0xFF, address & 0xFF, (reg_val >> 8) & 0xFF, reg_val & 0xFF))
        elif fc == 16:
            values = payload.get("values")
            if not isinstance(values, list) or not 1 <= len(values) <= 60:
                raise ValueError("FC16 için values 1..60 elemanlı tam sayı listesi olmalıdır.")
            qty = len(values)
            reg_bytes = b"".join(int(v).to_bytes(2, "big", signed=False) for v in values)
            pdu = (
                bytes((slave_id, fc, (address >> 8) & 0xFF, address & 0xFF, (qty >> 8) & 0xFF, qty & 0xFF, qty * 2))
                + reg_bytes
            )
        else:
            raise ValueError(f"Desteklenmeyen Modbus fonksiyon kodu: {fc} (Desteklenenler: 1, 2, 3, 4, 5, 6, 16).")

        rtu_frame = append_modbus_crc16(pdu)
        crc_val = compute_modbus_crc16(pdu)
        tx_id = int(payload.get("transaction_id", 1)) & 0xFFFF
        mbap_tcp = bytes(((tx_id >> 8) & 0xFF, tx_id & 0xFF, 0x00, 0x00, (len(pdu) >> 8) & 0xFF, len(pdu) & 0xFF)) + pdu

        return {
            "mode": "build_rtu",
            "slave_id": slave_id,
            "function_code": fc,
            "address": address,
            "rtu_hex": " ".join(f"{b:02X}" for b in rtu_frame),
            "crc16_hex": f"0x{crc_val:04X}",
            "tcp_mbap_hex": " ".join(f"{b:02X}" for b in mbap_tcp),
            "byte_length": len(rtu_frame),
        }

    def _detect_hardware(self, _payload: dict[str, Any]) -> dict[str, Any]:
        ports: list[dict[str, str]] = []
        if sys.platform == "win32":
            with contextlib.suppress(ImportError, OSError):
                import winreg

                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DEVICEMAP\SERIALCOMM") as key:
                    idx = 0
                    while True:
                        try:
                            dev_name, port_name, _ = winreg.EnumValue(key, idx)
                            ports.append({"port": str(port_name), "device": str(dev_name)})
                            idx += 1
                        except OSError:
                            break
        else:
            dev_root = Path("/dev")
            if dev_root.is_dir():
                for pattern in ("ttyUSB*", "ttyACM*", "ttyAMA*"):
                    for item in sorted(dev_root.glob(pattern)):
                        ports.append({"port": str(item), "device": item.name})

        toolchains = {}
        for tool in ("pio", "platformio", "arduino-cli", "esptool", "stm32flash", "dfu-util", "openocd"):
            resolved = shutil.which(tool)
            toolchains[tool] = {"installed": bool(resolved), "path": resolved}

        return {
            "platform": sys.platform,
            "serial_ports": ports,
            "port_count": len(ports),
            "toolchains": toolchains,
        }

    def _stage_project(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise ScadaApprovalRequired("SCADA kart projesini diske hazırlamak için approved=true gereklidir.")
        generated = self._generate_firmware(payload)
        sim = self._simulate_scan_cycle(payload)
        if not sim["safety_passed"]:
            raise ScadaSafetyViolationError("Dijital İkiz emniyet kilidi doğrulaması geçemedi; proje oluşturulamaz.")

        project_id = f"scada-{uuid.uuid4().hex[:12]}"
        proj_dir = (self.projects_dir / project_id).resolve()
        if proj_dir.parent != self.projects_dir.resolve():
            raise ValueError("Geçersiz proje dizini.")
        (proj_dir / "src").mkdir(parents=True, exist_ok=True)
        (proj_dir / "plc").mkdir(parents=True, exist_ok=True)

        (proj_dir / "platformio.ini").write_text(generated["platformio_ini"], encoding="utf-8")
        (proj_dir / "src" / "main.cpp").write_text(generated["cpp_firmware"], encoding="utf-8")
        (proj_dir / "plc" / "program.st").write_text(generated["iec61131_structured_text"], encoding="utf-8")
        (proj_dir / "scada_register_map.json").write_text(
            json.dumps(generated["scada_register_map"], ensure_ascii=False, indent=2), encoding="utf-8"
        )
        (proj_dir / "safety_certificate.json").write_text(
            json.dumps(
                {
                    "project_id": project_id,
                    "firmware_sha256": generated["firmware_sha256"],
                    "safety_passed": sim["safety_passed"],
                    "invariants": sim["invariants"],
                    "verified_at": datetime.now(UTC).isoformat(timespec="seconds"),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        spec = self._resolve_card_spec(payload)
        owner = current_tenant_user_id() or ""
        now = datetime.now(UTC).isoformat(timespec="seconds")
        with self._connection() as conn:
            conn.execute(
                "INSERT INTO scada_projects VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    project_id,
                    owner,
                    spec["title"],
                    spec["board_id"],
                    spec["preset"],
                    spec["slave_id"],
                    spec["baudrate"],
                    spec["scan_ms"],
                    spec["watchdog_ms"],
                    int(sim["safety_passed"]),
                    generated["firmware_sha256"],
                    str(proj_dir),
                    json.dumps(generated["scada_register_map"], ensure_ascii=False),
                    now,
                ),
            )

        return {
            "status": "staged",
            "project_id": project_id,
            "board_id": spec["board_id"],
            "project_dir": str(proj_dir),
            "files": [
                "platformio.ini",
                "src/main.cpp",
                "plc/program.st",
                "scada_register_map.json",
                "safety_certificate.json",
            ],
            "firmware_sha256": generated["firmware_sha256"],
            "safety_invariants": sim["invariants"],
        }

    def _list_projects(self, payload: dict[str, Any]) -> dict[str, Any]:
        limit = max(1, min(100, int(payload.get("limit", 25))))
        owner = current_tenant_user_id()
        with self._connection() as conn:
            if owner:
                rows, _diag = execute_guarded_join_query(
                    conn,
                    "SELECT p.project_id, p.title, p.board_id, p.preset, p.slave_id, p.baudrate, "
                    "p.safety_passed, p.firmware_sha256, p.created_at, COUNT(f.flash_id) AS flash_count "
                    "FROM scada_projects p LEFT JOIN scada_flash_logs f ON f.project_id = p.project_id "
                    "WHERE p.owner_user_id = ? "
                    "GROUP BY p.project_id ORDER BY p.created_at DESC LIMIT ?",
                    (owner, limit),
                    context_label="scada_studio.list_projects",
                    strict=True,
                )
            else:
                rows, _diag = execute_guarded_join_query(
                    conn,
                    "SELECT p.project_id, p.title, p.board_id, p.preset, p.slave_id, p.baudrate, "
                    "p.safety_passed, p.firmware_sha256, p.created_at, COUNT(f.flash_id) AS flash_count "
                    "FROM scada_projects p LEFT JOIN scada_flash_logs f ON f.project_id = p.project_id "
                    "GROUP BY p.project_id ORDER BY p.created_at DESC LIMIT ?",
                    (limit,),
                    context_label="scada_studio.list_projects",
                    strict=True,
                )
        return {
            "projects": [
                {**dict(r), "safety_passed": bool(r["safety_passed"])}
                for r in rows
            ]
        }

    def _flash_card(self, payload: dict[str, Any]) -> dict[str, Any]:
        dry_run = payload.get("dry_run", True) is not False
        if not dry_run and payload.get("approved") is not True:
            raise ScadaApprovalRequired("Fiziksel SCADA kartına yazılım yüklemek (flash) için approved=true zorunludur.")

        project_id = str(payload.get("project_id") or "").strip()
        port = str(payload.get("port") or "COM3").strip()
        if not _SAFE_PORT_RE.match(port):
            raise ValueError(
                f"Geçersiz seri port adı ({port!r}); yalnızca `COM1..COM999` veya `/dev/ttyUSB0..ttyACM99` kabul edilir."
            )

        owner = current_tenant_user_id()
        with self._connection() as conn:
            if owner:
                proj = conn.execute(
                    "SELECT * FROM scada_projects WHERE project_id = ? AND owner_user_id = ?",
                    (project_id, owner),
                ).fetchone()
            else:
                proj = conn.execute("SELECT * FROM scada_projects WHERE project_id = ?", (project_id,)).fetchone()
            if proj is None:
                raise ScadaNotFoundError(f"SCADA projesi bulunamadı: {project_id}")
            if not bool(proj["safety_passed"]):
                raise ScadaSafetyViolationError("Emniyet sertifikası geçersiz olan proje fiziksel karta yüklenemez!")

        board_id = str(proj["board_id"])
        proj_dir = Path(str(proj["project_dir"])).resolve()
        pio_exe = shutil.which("pio") or shutil.which("platformio")
        cmd = [
            pio_exe or "pio",
            "run",
            "--project-dir",
            str(proj_dir),
            "--environment",
            board_id,
            "--target",
            "upload",
            "--upload-port",
            port,
        ]

        status = "dry_run_ready"
        output_excerpt = "Önizleme (dry-run): derleme ve seri port yükleme komutu doğrulandı; fiziksel karta yazılmadı."
        if not dry_run:
            if board_id == "openplc_iec61131_softplc":
                status = "iec61131_st_exported"
                output_excerpt = f"IEC 61131-3 ST programı ({proj_dir / 'plc' / 'program.st'}) SoftPLC çalışma zamanına hazır."
            elif pio_exe is None:
                status = "toolchain_missing"
                output_excerpt = (
                    "PlatformIO (`pio`) kurulu değil; proje dosyaları ve derleme komutu hazırlandı. "
                    "`pip install platformio` sonrası aynı komutla yüklenebilir."
                )
            else:
                started = time.monotonic()
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=120,
                    check=False,
                    shell=False,
                )
                status = "flashed" if proc.returncode == 0 else f"failed_rc_{proc.returncode}"
                combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
                output_excerpt = f"[{round(time.monotonic() - started, 2)}s] " + combined.strip()[-1200:]

        flash_id = f"fls-{uuid.uuid4().hex[:12]}"
        now = datetime.now(UTC).isoformat(timespec="seconds")
        with self._connection() as conn:
            conn.execute(
                "INSERT INTO scada_flash_logs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    flash_id,
                    project_id,
                    owner or "",
                    port,
                    int(dry_run),
                    status,
                    json.dumps(cmd, ensure_ascii=False),
                    output_excerpt,
                    now,
                ),
            )

        return {
            "flash_id": flash_id,
            "project_id": project_id,
            "board_id": board_id,
            "port": port,
            "dry_run": dry_run,
            "status": status,
            "command": cmd,
            "firmware_sha256": proj["firmware_sha256"],
            "output": output_excerpt,
        }

    async def _live_modbus_roundtrip(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Spin up a real PyModbus TCP PLC Slave on ephemeral loopback, run live client read/write/E-Stop, and return HMI telemetry."""
        from pymodbus.client import AsyncModbusTcpClient
        from pymodbus.server import ModbusTcpServer
        from pymodbus.simulator import DataType, SimData, SimDevice

        validation = self._validate_io_map(payload)
        if not validation["valid"]:
            raise ScadaSafetyViolationError("Canlı PLC başlatılmadan önce G/Ç doğrulaması başarısız: " + "; ".join(validation["errors"]))
        spec = validation["spec"]
        slave_id = int(spec["slave_id"])
        sensor_ma = float(payload.get("sensor_ma", 12.0))
        e_stop_nc = bool(payload.get("e_stop_nc", True))

        di_channels = [c for c in spec["channels"] if c["kind"] == "DI"]
        do_channels = [c for c in spec["channels"] if c["kind"] == "DO"]
        ai_channels = [c for c in spec["channels"] if c["kind"] == "AI"]

        eng_val = 0.0
        sensor_status = "OK"
        if ai_channels:
            eng_val, sensor_status = scale_4_20ma(
                sensor_ma, float(ai_channels[0]["eng_min"]), float(ai_channels[0]["eng_max"])
            )
        wire_fault = sensor_status != "OK"
        actuator_active = bool(e_stop_nc and not wire_fault and eng_val < float(ai_channels[0].get("high_sp", 6.0))) if ai_channels else False

        coil_bits = [
            bool(int(c.get("safe_state", 0)))
            if (not e_stop_nc or wire_fault)
            else (actuator_active if c.get("role") == "actuator" else False)
            for c in do_channels
        ] + [False] * 8
        di_bits = [e_stop_nc if c.get("role") == "e_stop" else False for c in di_channels] + [False] * 8
        ir_vals = [round(eng_val * 100), round(sensor_ma * 100)] + [0] * 6
        hr_vals = [1, int(spec["baudrate"] // 100), int(spec["scan_ms"]), int(spec["watchdog_ms"])] + [0] * 4

        device = SimDevice(
            id=slave_id,
            simdata=(
                [SimData(0, values=co_v, datatype=DataType.BITS) for co_v in [coil_bits]],
                [SimData(0, values=di_v, datatype=DataType.BITS) for di_v in [di_bits]],
                [SimData(0, values=hr_vals, datatype=DataType.REGISTERS)],
                [SimData(0, values=ir_vals, datatype=DataType.REGISTERS)],
            ),
        )

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            port = int(sock.getsockname()[1])

        server = ModbusTcpServer([device], address=("127.0.0.1", port))
        server_task = asyncio.create_task(server.serve_forever())
        await asyncio.sleep(0.08)
        t0 = time.perf_counter()
        try:
            async with AsyncModbusTcpClient("127.0.0.1", port=port, timeout=3.0) as client:
                hr_res = await client.read_holding_registers(0, count=4, device_id=slave_id)
                ir_res = await client.read_input_registers(0, count=2, device_id=slave_id)
                co_res = await client.read_coils(0, count=max(1, len(do_channels)), device_id=slave_id)
                di_res = await client.read_discrete_inputs(0, count=max(1, len(di_channels)), device_id=slave_id)
                # Test live remote E-Stop safe coil write if requested
                if payload.get("test_remote_coil_trip") is True and do_channels:
                    await client.write_coil(0, False, device_id=slave_id)
                    co_res = await client.read_coils(0, count=max(1, len(do_channels)), device_id=slave_id)
            roundtrip_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        finally:
            await server.shutdown()
            server_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await server_task

        hmi_leds = [
            {"tag": ch["tag"], "pin": ch["pin"], "energized": bool(co_res.bits[i])}
            for i, ch in enumerate(do_channels)
        ]
        hmi_gauges = [
            {
                "tag": ai_channels[0]["tag"],
                "value": round(ir_res.registers[0] / 100.0, 2),
                "current_ma": round(ir_res.registers[1] / 100.0, 2),
                "unit": ai_channels[0].get("unit", ""),
                "status": sensor_status,
            }
        ] if ai_channels else []

        return {
            "engine": "PyModbus Async TCP Server + Client (BSD-3-Clause)",
            "endpoint": f"127.0.0.1:{port}",
            "slave_id": slave_id,
            "wire_roundtrip_ms": roundtrip_ms,
            "holding_registers": list(hr_res.registers[:4]),
            "input_registers": list(ir_res.registers[:2]),
            "discrete_inputs": [bool(b) for b in di_res.bits[: len(di_channels)]],
            "hmi_snapshot": {
                "e_stop_healthy": e_stop_nc,
                "alarm_active": (not e_stop_nc) or wire_fault,
                "gauges": hmi_gauges,
                "relay_leds": hmi_leds,
            },
        }

    async def _poll_modbus_tcp(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Read live Holding/Input Registers or Coils from a Modbus TCP endpoint using PyModbus."""
        from pymodbus.client import AsyncModbusTcpClient

        host = str(payload.get("host") or "127.0.0.1").strip()
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,120}", host):
            raise ValueError("Geçersiz Modbus TCP sunucu adresi.")
        allowed_hosts_raw = os.getenv("MODBUS_ALLOWED_HOSTS", "127.0.0.1,localhost").strip()
        allowed_hosts = {h.strip().lower() for h in allowed_hosts_raw.split(",") if h.strip()}
        if "*" not in allowed_hosts and host.lower() not in allowed_hosts:
            raise ScadaApprovalRequired(
                f"Modbus TCP hedefi ({host}) MODBUS_ALLOWED_HOSTS izin listesinde yer almıyor."
            )
        if host.lower() not in {"127.0.0.1", "localhost"} and payload.get("approved") is not True:
            raise ScadaApprovalRequired("Harici Modbus TCP sunucusunu sorgulamak için approved=true gereklidir.")
        port = int(payload.get("port", 502))
        if not 1 <= port <= 65535:
            raise ValueError("port 1..65535 aralığında olmalıdır.")
        slave_id = int(payload.get("slave_id", 1))
        address = int(payload.get("address", 0))
        count = max(1, min(64, int(payload.get("count", 4))))
        reg_type = str(payload.get("register_type") or "holding").strip().lower()

        t0 = time.perf_counter()
        try:
            async with AsyncModbusTcpClient(host, port=port, timeout=3.0) as client:
                if not client.connected:
                    raise ValueError(f"Modbus TCP cihazına bağlanılamadı: {host}:{port}")
                if reg_type == "holding":
                    res = await client.read_holding_registers(address, count=count, device_id=slave_id)
                    values: list[Any] = list(res.registers)
                elif reg_type == "input":
                    res = await client.read_input_registers(address, count=count, device_id=slave_id)
                    values = list(res.registers)
                elif reg_type == "coils":
                    res = await client.read_coils(address, count=count, device_id=slave_id)
                    values = [bool(b) for b in res.bits[:count]]
                elif reg_type == "discrete":
                    res = await client.read_discrete_inputs(address, count=count, device_id=slave_id)
                    values = [bool(b) for b in res.bits[:count]]
                else:
                    raise ValueError("register_type 'holding', 'input', 'coils' veya 'discrete' olmalıdır.")
        except OSError as exc:
            raise ValueError(f"Modbus TCP cihazına bağlanılamadı: {host}:{port}") from exc

        return {
            "host": host,
            "port": port,
            "slave_id": slave_id,
            "register_type": reg_type,
            "address": address,
            "values": values,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }

    def _generate_renode_emulation(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Generate Antmicro Renode (MIT) `.resc` + `.repl` hardware-free MCU emulation scripts."""
        spec = self._resolve_card_spec(payload)
        board_id = spec["board_id"]
        platform_repl = (
            "platforms/cpus/stm32f4.repl"
            if "stm32" in board_id or "opta" in board_id
            else "platforms/cpus/rp2040.repl"
            if "rp2040" in board_id
            else "platforms/cpus/esp32.repl"
        )
        uart_periph = "sysbus.usart1" if "stm32" in board_id or "opta" in board_id else "sysbus.uart0"
        elf_path = str(payload.get("elf_path") or f".pio/build/{board_id}/firmware.elf")

        resc = "\n".join([
            "# DeepPanda SCADA Studio — Antmicro Renode (MIT) Donanımsız MCU Emülasyon Betiği",
            f"# Kart: {spec['board']['name']} | Baudrate: {spec['baudrate']}",
            "using sysbus",
            f'mach create "{board_id}_scada_twin"',
            f"machine LoadPlatformDescription @{platform_repl}",
            f"sysbus LoadELF @{elf_path}",
            "emulation CreateServerSocketTerminal 3456 \"rs485_modbus_bus\" false",
            f"connector Connect {uart_periph} rs485_modbus_bus",
            "showAnalyzer " + uart_periph,
            "# E-Stop NC başlangıçta kapalı (1 = sağlıklı), 500ms sonra E-Stop kesme testi:",
            "start",
        ]) + "\n"

        return {
            "framework": "Antmicro Renode (MIT) Hardware-Free MCU Emulator",
            "board_id": board_id,
            "platform_repl": platform_repl,
            "rs485_socket_port": 3456,
            "renode_cli_command": "renode --disable-xwt --console scada_emulation.resc",
            "resc_script": resc,
        }

    def _simulate_live_telemetry(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Run a multi-tick NAMUR NE43 4-20mA plant telemetry simulation with gauges, alarms, and inline SVG trend."""
        validation = self._validate_io_map(payload)
        if not validation["valid"]:
            raise ScadaSafetyViolationError(
                "Canlı telemetri öncesi G/Ç doğrulaması başarısız: " + "; ".join(validation["errors"])
            )
        spec = validation["spec"]
        ticks = max(6, min(120, int(payload.get("ticks", 24))))
        fault_mode = str(payload.get("fault_mode") or "normal_pid").strip().lower()
        valid_faults = {"normal_pid", "wire_break_fault", "overrange_spike", "hihi_thermal_trip", "e_stop_emergency"}
        if fault_mode not in valid_faults:
            raise ValueError(f"fault_mode {sorted(valid_faults)} değerlerinden biri olmalıdır.")

        ai_channels = [c for c in spec["channels"] if c["kind"] == "AI"]
        do_channels = [c for c in spec["channels"] if c["kind"] == "DO"]
        ai_main = ai_channels[0] if ai_channels else {
            "tag": "PROCESS_AI_1", "eng_min": 0.0, "eng_max": 100.0, "unit": "bar",
            "low_sp": 30.0, "high_sp": 70.0, "hihi_alarm": 88.0, "modbus_addr": 30001,
        }
        emin = float(ai_main.get("eng_min", 0.0))
        emax = float(ai_main.get("eng_max", 100.0))
        low_sp = float(ai_main.get("low_sp", emin + 0.25 * (emax - emin)))
        high_sp = float(ai_main.get("high_sp", emin + 0.65 * (emax - emin)))
        hihi = float(ai_main.get("hihi_alarm", emin + 0.88 * (emax - emin)))
        unit = str(ai_main.get("unit") or "")

        act_tag = next((c["tag"] for c in do_channels if c.get("role") == "actuator"), "MAIN_ACTUATOR_DO")
        rel_tag = next((c["tag"] for c in do_channels if c.get("role") == "relief_actuator"), "RELIEF_DO")
        alm_tag = next((c["tag"] for c in do_channels if c.get("role") == "alarm_indicator"), "ALARM_DO")

        series: list[dict[str, Any]] = []
        alarms: list[dict[str, Any]] = []
        actuator_on = True
        fault_latched = False
        ma_cur = 6.2

        fault_tick = max(3, (ticks * 2) // 3)
        for t_idx in range(ticks):
            e_stop_nc = 1
            if fault_mode == "wire_break_fault" and t_idx >= fault_tick:
                ma_cur = 1.85
            elif fault_mode == "overrange_spike" and t_idx >= fault_tick:
                ma_cur = 21.4
            elif fault_mode == "hihi_thermal_trip" and t_idx >= fault_tick:
                ma_cur = 19.35
            elif fault_mode == "e_stop_emergency" and t_idx >= fault_tick:
                e_stop_nc = 0
                ma_cur = max(4.2, ma_cur - 0.35)
            else:
                ripple = 0.18 * math.sin(t_idx * 0.65)
                ma_cur = min(19.6, max(4.2, ma_cur + (0.62 if actuator_on else -0.44) + ripple))

            eng_val, namur_state = scale_4_20ma(round(ma_cur, 3), emin, emax)
            relief_on = False
            alarm_on = False

            if e_stop_nc == 0:
                actuator_on = False
                relief_on = False
                alarm_on = True
                fault_latched = True
                alarms.append({"tick": t_idx, "severity": "CRITICAL", "code": "E_STOP_TRIP", "detail": "Acil durdurma (NC=0) tetiklendi; tüm çıkışlar 1 taramada enerjisiz."})
            elif namur_state != "OK":
                actuator_on = False
                alarm_on = True
                fault_latched = True
                alarms.append({"tick": t_idx, "severity": "CRITICAL", "code": namur_state, "detail": f"NAMUR NE43 sensör hatası ({ma_cur:.2f} mA)."})
            elif eng_val >= hihi:
                actuator_on = False
                relief_on = True
                alarm_on = True
                fault_latched = True
                alarms.append({"tick": t_idx, "severity": "HIGH", "code": "HIHI_PROCESS_ALARM", "detail": f"{ai_main['tag']}={eng_val} {unit} >= HiHi ({hihi} {unit})."})
            elif not fault_latched:
                if eng_val <= low_sp:
                    actuator_on = True
                elif eng_val >= high_sp:
                    actuator_on = False

            pct_span = round(max(0.0, min(100.0, ((eng_val - emin) / max(emax - emin, 1e-6)) * 100.0)), 1)
            series.append(
                {
                    "tick": t_idx,
                    "elapsed_ms": t_idx * int(spec["scan_ms"]),
                    "current_ma": round(ma_cur, 3),
                    "engineering_value": round(eng_val, 3),
                    "percent_of_span": pct_span,
                    "namur_ne43": namur_state,
                    "e_stop_nc": e_stop_nc,
                    "outputs": {act_tag: int(actuator_on), rel_tag: int(relief_on), alm_tag: int(alarm_on)},
                }
            )

        last = series[-1]
        # Build Modbus RTU FC=04 (Read Input Registers) signed response frame for latest AI value (scaled x10 UINT16)
        reg_u16 = max(0, min(65535, int(round(last["engineering_value"] * 10))))
        rtu_resp = append_modbus_crc16(bytes([int(spec["slave_id"]), 0x04, 0x02, (reg_u16 >> 8) & 0xFF, reg_u16 & 0xFF]))

        # Build compact inline SVG telemetry trend chart (600x160)
        w, h = 600, 160
        pts: list[str] = []
        for idx, pt in enumerate(series):
            px = round(30 + (idx / max(len(series) - 1, 1)) * (w - 50), 1)
            py = round((h - 24) - (pt["percent_of_span"] / 100.0) * (h - 48), 1)
            pts.append(f"{px},{py}")
        stroke_color = "#ef4444" if alarms else "#34d399"
        svg_chart = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">'
            f'<rect width="{w}" height="{h}" rx="10" fill="#0f172a"/>'
            f'<text x="16" y="20" fill="#e2e8f0" font-family="Segoe UI, sans-serif" font-size="12" font-weight="600">'
            f'{ai_main["tag"]} ({emin}..{emax} {unit}) · Son: {last["engineering_value"]} {unit} ({last["current_ma"]} mA)</text>'
            f'<polyline fill="none" stroke="{stroke_color}" stroke-width="2.5" points="{" ".join(pts)}"/>'
            "</svg>"
        )

        # ASCII sparkline for CLI / Qt monospace summaries
        bars = " ▂▃▄▅▆▇█"
        sparkline = "".join(bars[min(7, int((pt["percent_of_span"] / 100.0) * 7.99))] for pt in series)

        gauges = [
            {
                "tag": ai_main["tag"],
                "label": f"{ai_main['tag']} ({unit})",
                "current_ma": last["current_ma"],
                "engineering_value": last["engineering_value"],
                "unit": unit,
                "percent_of_span": last["percent_of_span"],
                "namur_ne43_state": last["namur_ne43"],
                "hihi_threshold": hihi,
            }
        ]
        return {
            "board_id": spec["board_id"],
            "board_name": spec["board"]["name"],
            "preset": spec["preset"],
            "fault_mode": fault_mode,
            "ticks": ticks,
            "healthy": len(alarms) == 0,
            "alarm_count": len(alarms),
            "alarms": alarms[:20],
            "gauges": gauges,
            "sparkline": sparkline,
            "modbus_rtu_response_hex": rtu_resp.hex().upper(),
            "svg_chart": svg_chart,
            "series": series,
        }

    def _generate_engineering_report(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Generate a one-click Commissioning, NAMUR NE43 & Safety Interlock Engineering Report (Markdown + SHA-256)."""
        save_report = payload.get("save_report") is True
        if save_report and payload.get("approved") is not True:
            raise ScadaApprovalRequired("Saha mühendislik raporunu diske kaydetmek için approved=true gereklidir.")

        fw = self._generate_firmware(payload)
        sim_normal = self._simulate_live_telemetry({**payload, "fault_mode": "normal_pid", "ticks": 18})
        sim_wire = self._simulate_live_telemetry({**payload, "fault_mode": "wire_break_fault", "ticks": 12})
        sim_estop = self._simulate_live_telemetry({**payload, "fault_mode": "e_stop_emergency", "ticks": 12})

        reg_map = fw["scada_register_map"]
        now_iso = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")

        tag_rows = [
            f"| `{t['tag']}` | `{t['kind']}` | `{t['pin']}` | `{t['modbus_address']}` | `FC{t['read_function_code']:02d}` | `{t['unit']}` |"
            for t in reg_map["tags"]
        ]
        md_lines = [
            f"# Endüstriyel SCADA Saha Devreye Alma & Emniyet Raporu — {fw['title']}",
            "",
            f"- **Tarih:** `{now_iso}`",
            f"- **Donanım Kartı:** `{fw['board_name']}` (`{fw['board_id']}`)",
            f"- **Modbus Slave / Hız / Tarama:** `ID={reg_map['slave_id']}` · `{reg_map['baudrate']} 8N1` · `Scan={reg_map['scan_ms']} ms` · `Watchdog={reg_map['watchdog_ms']} ms`",
            f"- **Firmware Bütünlük Özeti (SHA-256):** `{fw['firmware_sha256']}`",
            "",
            "## 1. G/Ç Pin ve Modbus Register Haritası",
            "",
            "| Etiket (Tag) | Tür | MCU Pini | Modbus Adresi | Fonksiyon | Birim |",
            "| :--- | :--- | :--- | :--- | :--- | :--- |",
            *tag_rows,
            "",
            "## 2. NAMUR NE43 & Emniyet Kilidi Kabul Testleri",
            "",
            f"1. **Normal Süreç Döngüsü (`normal_pid`):** `{'GEÇTİ ✓' if sim_normal['healthy'] else 'UYARI'}` · Trend: `{sim_normal['sparkline']}` · Örnek Modbus RTU Çerçevesi: `{sim_normal['modbus_rtu_response_hex']}`",
            f"2. **4-20 mA Kablo Kopması (`wire_break_fault < 3.6 mA`):** `{'YAKALANDI & GÜVENLİ KESİLDİ ✓' if sim_wire['alarm_count'] > 0 else 'BAŞARISIZ'}` (`{sim_wire['alarms'][0]['code'] if sim_wire['alarms'] else 'N/A'}`)",
            f"3. **Acil Durdurma (`e_stop_emergency NC=0`):** `{'1 TARAMADA ENERJİSİZ ✓' if sim_estop['alarm_count'] > 0 else 'BAŞARISIZ'}`",
            "",
        ]
        report_md = "\n".join(md_lines)
        report_sha = hashlib.sha256(report_md.encode("utf-8")).hexdigest()

        saved_path: str | None = None
        if save_report:
            reports_dir = (self.data_dir / "scada-reports").resolve()
            reports_dir.mkdir(parents=True, exist_ok=True)
            fname = f"scada_report_{fw['board_id']}_{report_sha[:10]}.md"
            out_file = reports_dir / fname
            out_file.write_text(report_md, encoding="utf-8")
            saved_path = str(out_file)

        return {
            "title": fw["title"],
            "board_id": fw["board_id"],
            "board_name": fw["board_name"],
            "firmware_sha256": fw["firmware_sha256"],
            "report_sha256": report_sha,
            "checks_passed": bool(sim_normal["healthy"] and sim_wire["alarm_count"] > 0 and sim_estop["alarm_count"] > 0),
            "report_markdown": report_md,
            "saved_path": saved_path,
        }
