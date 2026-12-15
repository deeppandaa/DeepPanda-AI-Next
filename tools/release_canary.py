"""20-Item Pre-Build Release Canary Gate for DeepPanda Agentic AI."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
for p in (str(BACKEND), str(ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)


def _run_canary() -> tuple[int, list[dict[str, Any]]]:
    os.environ.setdefault("DEEPPANDA_ALLOW_INSECURE_NO_AUTH", "1")
    from app.autonomous_erp_and_doc_harvester import AutonomousErpAndDocHarvester
    from app.data_paths import (
        load_persistent_config,
        reset_runtime_state,
        update_runtime_state,
    )
    from app.device_pipeline import (
        analyze_protocol_and_app,
        build_with_self_correction,
        discover_environment,
        generate_device_sft_dataset,
        validate_printer_gcode_command,
    )
    from app.main import create_app
    from app.persona import (
        APP_VERSION,
        build_hardware_scope_guard,
        build_turn_language_guard,
        extract_translation_target_lang,
    )
    from app.sovereign_cortex import (
        detect_sovereign_autonomous_tool_plan,
        detect_sovereign_synthesis_proposal,
        is_device_or_exe_pipeline_request,
        is_generic_coding_capability_question,
        select_sovereign_compute_lane,
        select_training_memory_tier,
        should_emit_single_background_bundle,
    )
    from fastapi.testclient import TestClient

    app = create_app()
    plugin_gateway = app.state.plugin_gateway
    results: list[dict[str, Any]] = []

    def check(idx: int, name: str, fn: Callable[[], None]) -> None:
        try:
            fn()
            results.append({"id": idx, "name": name, "passed": True})
        except Exception as exc:  # noqa: BLE001
            results.append({"id": idx, "name": name, "passed": False, "error": f"{type(exc).__name__}: {exc}"})

    with tempfile.TemporaryDirectory() as tmpdir_raw:
        tmpdir = Path(tmpdir_raw)

        # 1. Persistent config schema
        def c1() -> None:
            cfg = load_persistent_config(APP_VERSION)
            assert cfg["version"] == APP_VERSION
            assert float(cfg["server"]["advisor_timeout_sec"]) >= 3.0
            assert cfg["localization"]["disable_rag_on_translation"] is True

        # 2. Runtime state clean reset
        def c2() -> None:
            st = reset_runtime_state(active_language="tr")
            assert st["service_status"] == "idle"
            assert st["last_error"] is None
            assert st["multi_task"]["total_steps"] == 0

        # 3. FastAPI /api/health version match
        def c3() -> None:
            with TestClient(app) as client:
                r = client.get("/api/health")
                assert r.status_code == 200
                body = r.json()
                assert body.get("version") == APP_VERSION
                assert app.version == APP_VERSION

        # 4. Isolated English translation target lock
        def c4() -> None:
            assert extract_translation_target_lang("bunu ingilizce çevir") == "en"
            lock = build_turn_language_guard("en")
            assert "English only" in lock

        # 5. Turkish translation lock
        def c5() -> None:
            assert extract_translation_target_lang("translate this to turkish") == "tr"
            lock = build_turn_language_guard("tr")
            assert "Türkçe" in lock

        # 6. Semantic markdown chunker (zero mid-word bold slicing)
        def c6() -> None:
            sample = (
                "# FastAPI Mimarisi\n\n"
                "**FastAPI** yüksek performanslı Python API çatısıdır.\n\n"
                "## Qdrant Vektör Deposu\n\n"
                + ("Vektör arama cümlesi temiz bölümlenir ve kelime kesilmez. " * 22)
            )
            chunks = AutonomousErpAndDocHarvester._chunk_markdown(sample, chunk_chars=320, overlap=80)
            assert chunks, "Expected non-empty semantic chunks"
            assert not any(c.startswith("astAPI") or c.count("**") % 2 == 1 for c in chunks), chunks

        # 7. Anti-KOBİ hardware scope detection
        def c7() -> None:
            assert is_device_or_exe_pipeline_request("3d yazıcı keşfet ve .exe kontrol arayüzü üret") is True
            assert is_device_or_exe_pipeline_request("Türkiye KOBİ ERP muhasebe raporu hazırla") is False

        # 8. Anti-KOBİ scope guard text
        def c8() -> None:
            guard = build_hardware_scope_guard()
            assert "KOBİ" in guard and "MAX_NOZZLE_TEMP_C=260" in guard and "M112" in guard

        # 9. ASCII-folded Turkish capability detection
        def c9() -> None:
            assert is_generic_coding_capability_question("program yazabiliyormusun") is True
            assert is_generic_coding_capability_question("sohbette nasılsın peki") is False

        # 10. Strict CPU/RAM/GPU Compute Lane Governor
        def c10() -> None:
            lane = select_sovereign_compute_lane(
                intent="chat",
                language="tr",
                has_prior_turns=True,
                is_open_topical_chat=True,
            )
            assert lane == "cpu_light"

        # 11. Strict Memory Tier Governor
        def c11() -> None:
            cpu_tier = select_training_memory_tier(device_type="cpu", n_layers=24, seq_cap=2048, requested_ram_offload=True)
            gpu_tier = select_training_memory_tier(device_type="cuda", n_layers=24, seq_cap=2048, requested_ram_offload=False)
            assert cpu_tier["offload_optimizer_to_ram"] is False
            assert gpu_tier["offload_optimizer_to_ram"] is True

        # 12. Multi-tool Watch/DOS/RAG bundle planning
        def c12() -> None:
            plan = detect_sovereign_autonomous_tool_plan("watch dos ve rag durumunu tek dosya olarak raporla")
            plugins = {p for p, _, _ in plan}
            assert "repo_watch" in plugins and "workspace" in plugins
            assert should_emit_single_background_bundle("watch dos ve rag tek dosya", len(plan)) is True

        # 13. Hardware discovery proposal routing
        def c13() -> None:
            plan = detect_sovereign_autonomous_tool_plan("bağlı 3d yazıcı com portunu keşfet")
            assert ("deeppanda_native_brain", "device_pipeline_discover") in {(p, a) for p, a, _ in plan}

        # 14. Hardware .exe synthesis proposal routing
        def c14() -> None:
            prop = detect_sovereign_synthesis_proposal("3d yazıcı kontrol arayüzü ve exe üret")
            assert prop is not None and prop["action"] == "device_pipeline_build_exe"

        # 15. Gateway device_pipeline_discover execution
        def c15() -> None:
            res = asyncio.run(
                plugin_gateway.invoke(
                    "deeppanda_native_brain",
                    "device_pipeline_discover",
                    {"target_hint": "3D yazıcı"},
                )
            )
            assert "discovery" in res and "analysis" in res

        # 16. Physical 3D printer safety lock enforcement
        def c16() -> None:
            ok_good, _ = validate_printer_gcode_command("M104 S205", connected=True)
            bad_hot, _ = validate_printer_gcode_command("M104 S350", connected=True)
            bad_bed, _ = validate_printer_gcode_command("M140 S150", connected=True)
            bad_disc, _ = validate_printer_gcode_command("G28", connected=False)
            assert ok_good is True and bad_hot is False and bad_bed is False and bad_disc is False

        # 17. Discovery -> Moonraker HTTP protocol inference
        def c17() -> None:
            disc = discover_environment(
                "moonraker",
                probe_override={"serial_ports": [], "network_services": [{"host": "127.0.0.1", "port": 7125}]},
            )
            ana = analyze_protocol_and_app(disc, target_hint="klipper moonraker")
            assert ana["protocol"] == "moonraker_http"

        # 18. Self-correction loop repairs broken import + passes --self-check
        def c18() -> None:
            old_rt = os.environ.get("DEEPPANDA_RUNTIME_STATE_PATH")
            rt_file = tmpdir / "rt_state.json"
            os.environ["DEEPPANDA_RUNTIME_STATE_PATH"] = str(rt_file)
            try:
                res = build_with_self_correction(
                    output_dir=tmpdir / "canary_device_app",
                    target_hint="CanaryPrinterUI",
                    compile_exe=False,
                    inject_fault_once=True,
                )
                assert res["ok"] is True
                assert res["repairs_applied"], "Expected Stage 5 self-correction repair"
                assert rt_file.is_file()
                rt_data = json.loads(rt_file.read_text(encoding="utf-8"))
                assert rt_data["multi_task"]["completed_steps"] == 5
            finally:
                if old_rt is None:
                    os.environ.pop("DEEPPANDA_RUNTIME_STATE_PATH", None)
                else:
                    os.environ["DEEPPANDA_RUNTIME_STATE_PATH"] = old_rt

        # 19. 4-scenario SFT dataset generation with zero KOBİ drift
        def c19() -> None:
            out_jsonl = tmpdir / "sft.jsonl"
            sft = generate_device_sft_dataset(out_jsonl)
            assert sft["example_count"] == 4
            txt = out_jsonl.read_text(encoding="utf-8").lower()
            assert "kobi" not in txt and "erp" not in txt and "e-fatura" not in txt

        # 20. Runtime state error telemetry update sanity
        def c20() -> None:
            old_rt = os.environ.get("DEEPPANDA_RUNTIME_STATE_PATH")
            rt_file = tmpdir / "rt_advisor.json"
            os.environ["DEEPPANDA_RUNTIME_STATE_PATH"] = str(rt_file)
            try:
                st = update_runtime_state(
                    service_status="fallback",
                    active_model="qwen2.5-fast:7b",
                    last_error="gemini timeout (14s) -> qwen2.5-fast:7b",
                )
                assert st["service_status"] == "fallback"
                assert "timeout" in str(st["last_error"])
            finally:
                if old_rt is None:
                    os.environ.pop("DEEPPANDA_RUNTIME_STATE_PATH", None)
                else:
                    os.environ["DEEPPANDA_RUNTIME_STATE_PATH"] = old_rt

        checks: list[tuple[int, str, Callable[[], None]]] = [
            (1, "persistent_config_schema", c1),
            (2, "runtime_state_clean_reset", c2),
            (3, "health_version_sync", c3),
            (4, "isolated_translation_en_lock", c4),
            (5, "isolated_translation_tr_lock", c5),
            (6, "semantic_markdown_chunker", c6),
            (7, "anti_kobi_hardware_detector", c7),
            (8, "anti_kobi_scope_guard", c8),
            (9, "ascii_tr_capability_detection", c9),
            (10, "compute_lane_cpu_light", c10),
            (11, "training_memory_tier_governor", c11),
            (12, "watch_dos_rag_single_bundle", c12),
            (13, "device_discovery_tool_route", c13),
            (14, "device_exe_proposal_route", c14),
            (15, "gateway_device_discover_exec", c15),
            (16, "printer_physical_safety_lock", c16),
            (17, "moonraker_protocol_inference", c17),
            (18, "device_self_correction_loop", c18),
            (19, "four_scenario_sft_dataset", c19),
            (20, "advisor_timeout_runtime_state", c20),
        ]
        for idx, name, fn in checks:
            check(idx, name, fn)

    passed_count = sum(1 for item in results if item["passed"])
    return passed_count, results


def main() -> int:
    passed_count, results = _run_canary()
    summary = {
        "total": len(results),
        "passed": passed_count,
        "failed": len(results) - passed_count,
        "results": results,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if passed_count == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
