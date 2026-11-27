"""Tests for Industrial SCADA, RTU & PLC Card Programming Plugin (`scada_studio`)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from app.plugins.agentic_core import classify_action_risk
from app.plugins.scada_studio import (
    ScadaApprovalRequired,
    ScadaSafetyViolationError,
    ScadaStudioPlugin,
    compute_modbus_crc16,
    scale_4_20ma,
)
from app.sql_join_guard import audit_all_joins_and_lists


class TestScadaStudioPlugin:
    def test_board_profiles_and_presets_catalog(self, tmp_path: Path) -> None:
        plugin = ScadaStudioPlugin(data_dir=tmp_path)
        res = asyncio.run(plugin.invoke("board_profiles", {}))
        board_ids = {b["board_id"] for b in res["boards"]}
        assert {
            "stm32_rs485_rtu",
            "esp32_eth_modbus_rtu",
            "arduino_opta_plc",
            "rp2040_can_rs485_io",
            "openplc_iec61131_softplc",
        } == board_ids
        assert len(res["presets"]) >= 3

    def test_io_validator_catches_pin_collision_register_overlap_and_missing_estop(self, tmp_path: Path) -> None:
        plugin = ScadaStudioPlugin(data_dir=tmp_path)
        bad = asyncio.run(
            plugin.invoke(
                "validate_io_map",
                {
                    "board_id": "stm32_rs485_rtu",
                    "channels": [
                        # Collides with reserved RS485_DE_RE pin PA8!
                        {"tag": "PUMP_A", "kind": "DO", "pin": "PA8", "modbus_addr": 1, "role": "actuator"},
                        # Overlaps Modbus address 1!
                        {"tag": "PUMP_B", "kind": "DO", "pin": "PE1", "modbus_addr": 1, "role": "actuator"},
                    ],
                },
            )
        )
        assert bad["valid"] is False
        joined_errors = " | ".join(bad["errors"])
        assert "PA8" in joined_errors
        assert "Modbus register çakışması" in joined_errors
        assert "Emniyet Kilidi Hatası" in joined_errors

    def test_generate_firmware_across_all_5_boards(self, tmp_path: Path) -> None:
        plugin = ScadaStudioPlugin(data_dir=tmp_path)
        for board_id in (
            "stm32_rs485_rtu",
            "esp32_eth_modbus_rtu",
            "arduino_opta_plc",
            "rp2040_can_rs485_io",
            "openplc_iec61131_softplc",
        ):
            gen = asyncio.run(
                plugin.invoke(
                    "generate_firmware",
                    {"board_id": board_id, "preset": "pump_pressure_station", "slave_id": 5, "baudrate": 19200},
                )
            )
            assert "PROGRAM ScadaCardMain" in gen["iec61131_structured_text"]
            assert "END_PROGRAM" in gen["iec61131_structured_text"]
            assert "modbusCrc16" in gen["cpp_firmware"]
            assert "MODBUS_SLAVE_ID = 5" in gen["cpp_firmware"]
            assert len(gen["firmware_sha256"]) == 64

    def test_digital_twin_simulator_verifies_estop_wirebreak_and_hysteresis(self, tmp_path: Path) -> None:
        plugin = ScadaStudioPlugin(data_dir=tmp_path)
        sim = asyncio.run(
            plugin.invoke("simulate_scan_cycle", {"board_id": "esp32_eth_modbus_rtu", "preset": "thermal_oven_zone"})
        )
        assert sim["safety_passed"] is True
        assert sim["invariants"] == {
            "e_stop_1_cycle_safe_state": True,
            "namur_ne43_wire_break_safe": True,
            "contactor_mutual_exclusion": True,
            "watchdog_margin_valid": True,
        }
        # Cycle 5 is 1.5 mA wire-break -> heater MUST be 0 and alarm MUST be 1
        wire_step = sim["trace"][4]
        assert wire_step["sensor_status"] == "WIRE_BREAK_UNDER_3_6MA"
        assert wire_step["outputs"]["HEATER_SSR_CMD"] == 0
        assert wire_step["outputs"]["ALARM_HORN_DO"] == 1
        # Cycle 6 is E-STOP -> heater=0, fan=0, alarm=1 (declared safe_state)
        estop_step = sim["trace"][5]
        assert estop_step["outputs"]["HEATER_SSR_CMD"] == 0
        assert estop_step["outputs"]["COOLING_FAN_CMD"] == 0

        # Direct NAMUR NE43 scaling unit checks
        assert scale_4_20ma(12.0, 0.0, 10.0) == (5.0, "OK")
        assert scale_4_20ma(2.1, 0.0, 10.0)[1] == "WIRE_BREAK_UNDER_3_6MA"
        assert scale_4_20ma(21.2, 0.0, 10.0)[1] == "OVERRANGE_ABOVE_20_5MA"

    def test_modbus_rtu_crc16_builder_verifier_and_exception_decoder(self, tmp_path: Path) -> None:
        # Classic Modbus RTU reference vector: Slave=01, FC=03, Addr=0000, Count=0002 -> CRC=0x0BC4 -> `01 03 00 00 00 02 C4 0B`
        assert compute_modbus_crc16(bytes.fromhex("010300000002")) == 0x0BC4
        plugin = ScadaStudioPlugin(data_dir=tmp_path)
        built = asyncio.run(
            plugin.invoke("modbus_frame", {"mode": "build_rtu", "slave_id": 1, "function_code": 3, "address": 0, "count": 2})
        )
        assert built["rtu_hex"] == "01 03 00 00 00 02 C4 0B"

        verified = asyncio.run(plugin.invoke("modbus_frame", {"mode": "verify_rtu", "hex_frame": built["rtu_hex"]}))
        assert verified["crc_valid"] is True
        assert verified["is_exception"] is False

        # Corrupt one byte -> CRC must fail!
        corrupted = asyncio.run(
            plugin.invoke("modbus_frame", {"mode": "verify_rtu", "hex_frame": "01 03 00 01 00 02 C4 0B"})
        )
        assert corrupted["crc_valid"] is False

        # Exception frame: Slave=01, FC=0x83, Exc=0x02 (Illegal Data Address)
        exc_pdu = bytes.fromhex("018302")
        crc = compute_modbus_crc16(exc_pdu)
        exc_hex = (exc_pdu + bytes((crc & 0xFF, crc >> 8))).hex()
        exc_ver = asyncio.run(plugin.invoke("modbus_frame", {"mode": "verify_rtu", "hex_frame": exc_hex}))
        assert exc_ver["crc_valid"] is True
        assert exc_ver["is_exception"] is True
        assert "ILLEGAL_DATA_ADDRESS" in exc_ver["exception_detail"]

    def test_stage_project_flash_gate_and_sql_join_cleanliness(self, tmp_path: Path) -> None:
        plugin = ScadaStudioPlugin(data_dir=tmp_path)
        with pytest.raises(ScadaApprovalRequired):
            asyncio.run(plugin.invoke("stage_project", {"board_id": "arduino_opta_plc"}))

        staged = asyncio.run(
            plugin.invoke(
                "stage_project",
                {"approved": True, "board_id": "arduino_opta_plc", "preset": "conveyor_reversing_drive"},
            )
        )
        pid = staged["project_id"]
        proj_dir = Path(staged["project_dir"])
        assert (proj_dir / "src" / "main.cpp").is_file()
        assert (proj_dir / "plc" / "program.st").is_file()
        assert (proj_dir / "safety_certificate.json").is_file()

        # Dry-run flash works without `approved=true`; live flash requires `approved=true` and rejects unsafe port strings
        dry = asyncio.run(plugin.invoke("flash_card", {"project_id": pid, "port": "COM4", "dry_run": True}))
        assert dry["status"] == "dry_run_ready"
        assert "--upload-port" in dry["command"]

        with pytest.raises(ScadaApprovalRequired):
            asyncio.run(plugin.invoke("flash_card", {"project_id": pid, "port": "COM4", "dry_run": False}))

        with pytest.raises(ValueError, match="Geçersiz seri port"):
            asyncio.run(
                plugin.invoke("flash_card", {"project_id": pid, "port": "COM4; calc.exe", "dry_run": True})
            )

        with pytest.raises(ScadaSafetyViolationError):
            asyncio.run(
                plugin.invoke(
                    "stage_project",
                    {
                        "approved": True,
                        "board_id": "stm32_rs485_rtu",
                        "channels": [{"tag": "RAW_DO", "kind": "DO", "pin_index": 0, "modbus_addr": 1, "role": "actuator"}],
                    },
                )
            )

        listed = asyncio.run(plugin.invoke("list_projects", {}))
        assert len(listed["projects"]) == 1
        assert listed["projects"][0]["flash_count"] == 1

        # Confirm our SQL JOIN & Non-Numeric List Auditor gives `scada_studio.db` a 100% clean bill of health!
        sql_audit = audit_all_joins_and_lists(tmp_path)
        assert sql_audit["ok"] is True
        assert sql_audit["anomaly_count"] == 0

        # Confirm public web mode policy blocks hardware flashing while allowing simulation
        assert classify_action_risk("scada_studio", "flash_card", public_web_mode=True)["blocked"] is True
        assert classify_action_risk("scada_studio", "simulate_scan_cycle", public_web_mode=True)["blocked"] is False
