"""Unit & integration tests for DeepPanda Native Brain (`deeppanda_native_brain`)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from app.native_brain_core import (
    CODE_RECIPES,
    PIPELINE_SEQUENCE,
    build_multitask_dataset,
    compute_keyword_rate,
    compute_kl_divergence,
    compute_response_length_ratio,
    get_dataset_stats,
    measure_cleanroom_metrics,
    resolve_gpu_worker_python,
    sanitize_project_name,
    validate_python_ast,
)
from app.plugins.deeppanda_native_brain import DeepPandaNativeBrainPlugin
from app.plugins.integration_errors import IntegrationApprovalRequired


def test_all_seed_recipes_have_valid_ast_and_broken_code_examples() -> None:
    assert len(CODE_RECIPES) >= 8
    for recipe in CODE_RECIPES:
        ok_clean, err_clean = validate_python_ast(recipe["clean_code"])
        assert ok_clean is True, f"Clean recipe {recipe['intent']} failed AST: {err_clean}"
        assert "__name__" in recipe["clean_code"]
        assert recipe["stderr"]


def test_cleanroom_scorers_math_and_safety() -> None:
    assert compute_kl_divergence([0.5, 0.5], [0.5, 0.5]) == 0.0
    kl_shifted = compute_kl_divergence([0.9, 0.1], [0.2, 0.8])
    assert kl_shifted > 1.0

    assert compute_keyword_rate("STATS_OK: lines=2 words=5", ["STATS_OK", "words="]) == 1.0
    assert compute_keyword_rate("STATS_OK: lines=2", ["STATS_OK", "missing_token"]) == 0.5
    assert compute_response_length_ratio("1234567890", "12345") == 0.5

    m = measure_cleanroom_metrics(
        {
            "baseline_output": "hello world",
            "candidate_output": "hello world ok",
            "expected_keywords": ["hello", "ok"],
            "base_probs": [0.7, 0.3],
            "cand_probs": [0.68, 0.32],
            "hidden_shift_score": 0.15,
        }
    )
    assert m["scorer_engine"] == "deeppanda_cleanroom_math_v1"
    assert m["keyword_rate"] == 1.0
    assert 0.0 <= m["kl_divergence"] < 0.05
    assert m["hidden_shift_score"] == 0.15


def test_sanitize_project_name_blocks_traversal_and_reserved() -> None:
    assert sanitize_project_name("dp_native_app") == "dp_native_app"
    with pytest.raises(ValueError):
        sanitize_project_name(".hidden")
    with pytest.raises(ValueError):
        sanitize_project_name("my_env_secret")
    with pytest.raises(ValueError):
        sanitize_project_name("CON")


def test_multitask_dataset_builder_splits_and_merges_telemetry(tmp_path: Path) -> None:
    bdir = tmp_path / "native_brain"
    bdir.mkdir(parents=True)
    (bdir / "live_telemetry.jsonl").write_text(
        '{"task": "CODE", "prompt": "<TASK=CODE> <INPUT> gorev=custom <OUTPUT>", "completion": "print(1)"}\n',
        encoding="utf-8",
    )
    res = build_multitask_dataset(base_dir=bdir, repeat_factor=2)
    assert res["status"] == "dataset_built"
    assert res["telemetry_samples_merged"] == 1
    assert res["train_samples"] + res["val_samples"] == res["total_samples"]
    assert {"PLAN", "CODE", "PURECODE", "QA", "DECIDE", "PREDICT", "EXECUTIVE"}.issubset(
        set(res["task_distribution"].keys())
    )

    stats = get_dataset_stats(bdir)
    assert stats["merged_samples"] == res["total_samples"]
    assert stats["live_telemetry_samples"] == 1


def test_sovereign_dp_purecode_shadow_harvester_and_workflow_sensor(tmp_path: Path) -> None:
    from app.sovereign_cortex import (
        MultiAIShadowHarvester,
        WorkflowActivitySensor,
        analyze_dp_code_signature,
        canonicalize_to_dp_purecode,
    )

    sloppy = "def calc(x):\n    try:\n        return x * 2\n    except:\n        return 0\n"
    pure = canonicalize_to_dp_purecode(sloppy, task_hint="double_calc")
    assert pure is not None
    assert "# [DP:CONTRACT]" in pure
    assert "# [DP:SELFTEST]" in pure
    sig = analyze_dp_code_signature(pure)
    assert sig["ast_valid"] is True
    assert sig["bare_excepts"] == 0
    assert sig["has_selftest"] is True
    assert sig["signature_score"] >= 0.65

    harvester = MultiAIShadowHarvester(base_dir=tmp_path / "sov")
    h_res = harvester.observe_turn(
        provider="anthropic",
        model="claude-sonnet",
        user_prompt="liste toplami hesaplayan python fonksiyonu yaz",
        assistant_reply="İşte çözüm:\n```python\ndef total(xs: list[int]) -> int:\n    return sum(xs)\n```",
    )
    assert h_res["harvested"] is True
    assert h_res["purecode_converted"] == 1

    sensor = WorkflowActivitySensor(base_dir=tmp_path / "sov")
    sensor.record_observation(
        snapshot={
            "timestamp": "2026-12-05T18:00:00Z",
            "category": "coding_editor",
            "window_hint": "app.py - Visual Studio Code",
            "foreground_kind": "ide",
            "active_dev_stack": ["ide_vscode", "python_runtime"],
            "time_phase": "aksam_iterasyon",
        }
    )
    sensor.record_observation(
        snapshot={
            "timestamp": "2026-12-05T18:01:00Z",
            "category": "terminal_build_test",
            "window_hint": "PowerShell",
            "foreground_kind": "shell",
            "active_dev_stack": ["shell_powershell"],
            "time_phase": "aksam_iterasyon",
        }
    )
    pred = sensor.predict_next_user_action()
    assert "predicted_next_category" in pred
    assert pred["proactive_recommendation"]


def test_local_ai_radar_and_metadata_inspector(tmp_path: Path) -> None:
    import struct
    import sys

    from app.ai_radar_and_curiosity import inspect_pe_binary_static

    pe_buf = bytearray(0x200)
    pe_buf[0:2] = b"MZ"
    struct.pack_into("<I", pe_buf, 0x3C, 0x40)
    pe_buf[0x40:0x44] = b"PE\x00\x00"
    struct.pack_into("<HHIIIHH", pe_buf, 0x44, 0x8664, 1, 0, 0, 0, 0xF0, 0x22)
    struct.pack_into("<H", pe_buf, 0x58, 0x20B)
    struct.pack_into("<H", pe_buf, 0x58 + 68, 3)
    pe_buf[0x160:0x188] = b"python312.dll\x00nvcuda.dll\x00"
    sample_pe = tmp_path / "sample_x64.exe"
    sample_pe.write_bytes(bytes(pe_buf))

    info = inspect_pe_binary_static(sample_pe)
    assert info["ok"] is True
    assert info["is_pe"] is True
    assert info["arch"] == "x64"
    assert info["tech_stack"]

    sys_info = inspect_pe_binary_static(sys.executable)
    assert sys_info["ok"] is True

    async def _run() -> None:
        plugin = DeepPandaNativeBrainPlugin(base_dir=tmp_path / "radar_nb")
        scan = await plugin.invoke("scan_ai_radar", {"max_curiosity_inspections": 2})
        assert "running_ai_processes" in scan
        assert "installed_ai_ecosystem" in scan
        feed = await plugin.invoke("curiosity_feed", {"limit": 5})
        assert "discoveries" in feed

        idle_st = await plugin.invoke("idle_evolve_status", {})
        assert "pending_unabsorbed_lessons" in idle_st
        assert "gpu_status" in idle_st

        sample_dir = tmp_path / "f_drive_mock"
        sample_dir.mkdir(parents=True)
        (sample_dir / "DeepPanda-License-Admin").mkdir()
        (sample_dir / "DeepPanda-License-Admin" / "secret.py").write_text("x = 1\n", encoding="utf-8")
        (sample_dir / "algo.py").write_text(
            "def fib_step(a: int, b: int) -> tuple[int, int]:\n"
            "    '''Advance Fibonacci pair.'''\n"
            "    nxt = a + b\n"
            "    return b, nxt\n",
            encoding="utf-8",
        )
        disk_res = await plugin.invoke(
            "explore_disk_curiosity",
            {"approved": True, "target_root": str(sample_dir), "max_items_to_learn": 5},
        )
        assert disk_res["protected_items_skipped"] >= 1
        assert disk_res["new_lessons_queued_for_idle_gpu"] == 1

    asyncio.run(_run())


def test_plugin_approval_gates_and_readonly_actions(tmp_path: Path) -> None:
    async def _run() -> None:
        plugin = DeepPandaNativeBrainPlugin(base_dir=tmp_path / "nb_plugin")
        st = await plugin.invoke("status", {})
        assert st["plugin"] == "deeppanda_native_brain"
        assert st["qwen_dependency"] is False
        assert list(PIPELINE_SEQUENCE) == st["pipeline_agents"]

        for mutating in ("build_dataset", "train_scratch", "run_pipeline"):
            with pytest.raises(IntegrationApprovalRequired):
                await plugin.invoke(mutating, {})

        built = await plugin.invoke("build_dataset", {"approved": True, "repeat_factor": 2})
        assert built["total_samples"] > 50

        eval_ok = await plugin.invoke(
            "evaluate_step",
            {"sender": "agent_04_test_runner", "exit_code": 0, "candidate_output": "OK"},
        )
        assert eval_ok["sender"] == "agent_04_test_runner"
        assert eval_ok["decision_output"] is not None

    asyncio.run(_run())


def test_brain_location_settings_per_user_override_and_default_reset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_file = tmp_path / "user_profile" / "native_brain_location.json"
    monkeypatch.setenv("DEEPPANDA_BRAIN_LOCATION_CONFIG", str(cfg_file))
    monkeypatch.delenv("DEEPPANDA_NATIVE_BRAIN_DIR", raising=False)

    async def _run() -> None:
        plugin = DeepPandaNativeBrainPlugin()
        loc_default = await plugin.invoke("get_brain_location", {})
        assert loc_default["source"] == "fixed_default"
        assert loc_default["is_custom"] is False

        with pytest.raises(IntegrationApprovalRequired):
            await plugin.invoke("set_brain_location", {"brain_dir": str(tmp_path / "my_brain")})

        # Seed a sample file in initial dir to verify copy_existing
        initial_dir = Path(loc_default["active_brain_dir"])
        initial_dir.mkdir(parents=True, exist_ok=True)
        (initial_dir / "brain_config.json").write_text('{"profile": "prototype"}', encoding="utf-8")

        custom_dir = tmp_path / "custom_learning_hub"
        updated = await plugin.invoke(
            "set_brain_location",
            {"approved": True, "brain_dir": str(custom_dir), "copy_existing": True},
        )
        assert updated["status"] == "brain_location_updated"
        assert updated["source"] == "user_settings"
        assert updated["is_custom"] is True
        assert Path(updated["active_brain_dir"]) == custom_dir.resolve()
        assert (custom_dir / "brain_config.json").is_file()

        # Unsafe paths must be rejected
        with pytest.raises(ValueError):
            await plugin.invoke(
                "set_brain_location",
                {"approved": True, "brain_dir": str(tmp_path / "DeepPanda-License-Admin")},
            )

        reset_res = await plugin.invoke("reset_brain_location", {"approved": True})
        assert reset_res["status"] == "brain_location_reset_to_default"
        assert reset_res["source"] == "fixed_default"
        assert reset_res["is_custom"] is False

    asyncio.run(_run())


def test_prototype_scratch_training_and_fast_py_pipeline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if resolve_gpu_worker_python() is None:
        pytest.skip(".venv-native-brain not provisioned on this runner")

    async def _run() -> None:
        projects_tmp = tmp_path / "projects"
        monkeypatch.setenv("DEEPPANDA_PROJECTS_DIR", str(projects_tmp))
        plugin = DeepPandaNativeBrainPlugin(base_dir=tmp_path / "nb_train")

        trained = await plugin.invoke(
            "train_scratch",
            {
                "approved": True,
                "profile": "prototype",
                "epochs": 4,
                "batch_size": 32,
                "lr": 0.0008,
                "repeat_factor": 4,
                "vocab_size": 2048,
            },
        )
        assert trained["status"] == "trained_from_scratch"
        assert trained["hot_reloaded"] is True
        assert Path(trained["checkpoint_path"]).is_file()

        pipe = await plugin.invoke(
            "run_pipeline",
            {
                "approved": True,
                "project_name": "nb_fast_test",
                "task_prompt": "hesap makinesi ve toplama ortalamasi cli",
                "engine_mode": "zero_qwen",
                "build_exe": False,
            },
        )
        assert pipe["final_status"] == "approve"
        assert Path(pipe["final_artifact"]).is_file()
        assert len(pipe["history"]) >= 8

    asyncio.run(_run())


def test_github_dataset_harvester_license_gate_and_dataset_merge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    import app.github_dataset_harvester as gh_mod
    from app.github_dataset_harvester import (
        ALLOWED_SPDX_LICENSES,
        GitHubDatasetHarvester,
        _is_stdlib_pure_and_safe,
        verify_github_repo_license,
    )
    from app.native_brain_core import MODEL_PROFILES
    from app.sovereign_cortex import canonicalize_to_dp_purecode

    assert "sovereign_ultra" in MODEL_PROFILES
    assert MODEL_PROFILES["sovereign_ultra"]["n_layers"] == 12
    assert MODEL_PROFILES["sovereign_ultra"]["d_model"] == 576
    assert "MIT" in ALLOWED_SPDX_LICENSES
    assert "GPL-3.0" not in ALLOWED_SPDX_LICENSES
    assert "AGPL-3.0" not in ALLOWED_SPDX_LICENSES

    # Copyleft GPL-3.0 repo must be rejected by verify_github_repo_license
    monkeypatch.setattr(
        gh_mod,
        "_http_get_bytes",
        lambda url, **_kw: json.dumps(
            {"full_name": "copyleft/gpl-repo", "license": {"spdx_id": "GPL-3.0"}, "default_branch": "main"}
        ).encode("utf-8"),
    )
    with pytest.raises(ValueError, match="ticari uyumlu"):
        verify_github_repo_license("copyleft/gpl-repo")

    # Permissive MIT repo must pass
    monkeypatch.setattr(
        gh_mod,
        "_http_get_bytes",
        lambda url, **_kw: json.dumps(
            {"full_name": "permissive/mit-repo", "license": {"spdx_id": "MIT"}, "stargazers_count": 42, "default_branch": "main"}
        ).encode("utf-8"),
    )
    lic_ok = verify_github_repo_license("permissive/mit-repo")
    assert lic_ok["license"] == "MIT"
    assert _is_stdlib_pure_and_safe(
        "def binary_search(arr: list[int], target: int) -> int:\n    lo, hi = 0, len(arr) - 1\n    while lo <= hi:\n        mid = (lo + hi) // 2\n        if arr[mid] == target:\n            return mid\n        lo = mid + 1 if arr[mid] < target else lo\n        hi = mid - 1 if arr[mid] > target else hi\n    return -1\n"
    )
    assert not _is_stdlib_pure_and_safe("import os\ndef bad():\n    os.system('calc')\n")

    bdir = tmp_path / "nb_gh"
    harvester = GitHubDatasetHarvester(base_dir=bdir)
    dp_code = canonicalize_to_dp_purecode(
        "def binary_search(arr: list[int], target: int) -> int:\n    return arr.index(target) if target in arr else -1\n",
        task_hint="binary_search",
    )
    assert dp_code is not None
    with harvester.corpus_path.open("w", encoding="utf-8") as fh:
        fh.write(
            json.dumps(
                {
                    "task": "PURECODE",
                    "prompt": "<TASK=PURECODE> <INPUT> gorev=ikili arama binary search <OUTPUT>",
                    "completion": dp_code,
                    "source_repo": "permissive/mit-repo",
                },
                ensure_ascii=False,
            )
            + "\n"
        )

    st = harvester.status()
    assert st["total_github_samples"] == 1
    built = build_multitask_dataset(base_dir=bdir, repeat_factor=2)
    assert built["github_samples_merged"] == 1


def test_sovereign_titan_gqa_sandbox_hf_license_and_tool_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    import app.github_dataset_harvester as gh_mod
    from app.github_dataset_harvester import verify_huggingface_dataset_license
    from app.native_brain_core import (
        MODEL_PROFILES,
        NativeBrainConfig,
        _build_torch_classes,
        torch_and_tokenizers_available,
    )
    from app.sovereign_cortex import (
        canonicalize_to_dp_purecode,
        detect_sovereign_readonly_tool,
        execute_dp_purecode_sandbox,
        is_safe_for_isolated_selftest,
    )

    assert "sovereign_titan" in MODEL_PROFILES
    assert MODEL_PROFILES["sovereign_titan"]["n_heads"] == 12
    assert MODEL_PROFILES["sovereign_titan"]["n_kv_heads"] == 4
    assert MODEL_PROFILES["sovereign_titan"]["max_seq_len"] == 2048

    # HuggingFace license gate: reject CC-BY-NC / GPL, accept MIT / Apache-2.0
    monkeypatch.setattr(
        gh_mod,
        "_http_get_bytes",
        lambda url, **_kw: json.dumps({"id": "bad/nc-ds", "tags": ["license:cc-by-nc-4.0"]}).encode("utf-8"),
    )
    with pytest.raises(ValueError, match="ticari uyumlu"):
        verify_huggingface_dataset_license("bad/nc-ds")

    monkeypatch.setattr(
        gh_mod,
        "_http_get_bytes",
        lambda url, **_kw: json.dumps({"id": "good/apache-ds", "tags": ["license:apache-2.0"], "downloads": 99}).encode("utf-8"),
    )
    hf_ok = verify_huggingface_dataset_license("good/apache-ds")
    assert hf_ok["license"] == "APACHE-2.0"

    # Isolated self-healing sandbox check
    safe_ok, _ = is_safe_for_isolated_selftest("def add(a: int, b: int) -> int:\n    return a + b\n")
    assert safe_ok is True
    unsafe_ok, reason = is_safe_for_isolated_selftest("import socket\nsocket.socket()\n")
    assert unsafe_ok is False
    assert "BlockedImport:socket" in reason

    valid_dp = canonicalize_to_dp_purecode(
        "def double_val(x: int) -> int:\n    return x * 2\n\ndef _dp_selftest() -> int:\n    assert double_val(21) == 42\n    return 0\n",
        task_hint="double_val",
    )
    assert valid_dp is not None
    sbx_pass = execute_dp_purecode_sandbox(valid_dp, timeout_s=3.0)
    assert sbx_pass["executed"] is True
    assert sbx_pass["passed"] is True

    # Readonly autonomous tool detection
    ro = detect_sovereign_readonly_tool("sistem donanımına ve ekran kartı vram durumuna bak")
    assert ro is not None and ro[0] == "system" and ro[1] == "hardware"

    # GQA 3:1 KV-Cache shape & deterministic generation check
    if torch_and_tokenizers_available():
        DeepPandaBrainCore, torch = _build_torch_classes()
        gqa_cfg = NativeBrainConfig(vocab_size=256, max_seq_len=64, n_layers=2, n_heads=6, n_kv_heads=2, d_model=192, d_ff=384)
        gqa_model = DeepPandaBrainCore(gqa_cfg)
        x_in = torch.tensor([[1, 5, 9, 12]], dtype=torch.long)
        logits, _, kvs = gqa_model(x_in, use_cache=True)
        assert logits.shape == (1, 4, 256)
        assert kvs[0][0].shape[1] == 2  # 2 KV heads instead of 6 Q heads!
        out_gen = gqa_model.generate(x_in, max_new_tokens=5, eos_id=2)
        assert out_gen.shape[1] >= 5


def test_omniscient_dataset_pruner_auditor_and_500m_profile_bounds(tmp_path: Path) -> None:
    from app.deeppanda_omniscient_dataset import audit_prune_and_enrich_dataset
    from app.native_brain_core import MODEL_PROFILES, build_multitask_dataset

    assert "sovereign_500m" in MODEL_PROFILES
    p500 = MODEL_PROFILES["sovereign_500m"]
    assert p500["n_layers"] == 28
    assert p500["n_heads"] == 20
    assert p500["n_kv_heads"] == 4
    assert p500["d_model"] == 1280

    bdir = tmp_path / "nb_omni"
    bdir.mkdir(parents=True, exist_ok=True)
    # Seed intentional duplicates + corrupt AST + overlength bloat to verify pruning
    (bdir / "live_telemetry.jsonl").write_text(
        '{"task": "CODE", "prompt": "<TASK=CODE> <INPUT> gorev=dup <OUTPUT>", "completion": "def f() -> int:\\n    return 1\\n"}\n'
        '{"task": "CODE", "prompt": "<TASK=CODE> <INPUT> gorev=dup <OUTPUT>", "completion": "def f() -> int:\\n    return 1\\n"}\n'
        '{"task": "CODE", "prompt": "<TASK=CODE> <INPUT> gorev=bad_ast <OUTPUT>", "completion": "def broken(:"}\n',
        encoding="utf-8",
    )
    audit = audit_prune_and_enrich_dataset(base_dir=bdir)
    assert audit["all_quality_tests_passed"] is True
    assert audit["plugins_total"] >= 50
    assert audit["plugins_chat_covered"] == audit["plugins_total"]
    assert audit["plugins_tool_covered"] == audit["plugins_total"]
    assert audit["prune_summary"]["live_telemetry"]["pruned"] == 2
    assert audit["prune_summary"]["live_telemetry"]["after"] == 1

    built = build_multitask_dataset(base_dir=bdir, repeat_factor=4)
    assert built["omniscient_samples_merged"] >= 1500
    assert "TOOL_CALL" in built["task_distribution"]


def test_indirect_scada_and_watchdog_tool_exec_schema_grounding() -> None:
    import json

    from app.sovereign_cortex import ground_sovereign_tool_exec, normalize_tool_prompt

    # 1. Preserve decimals, negative numbers, paths, and error names in normalize_tool_prompt
    norm = normalize_tool_prompt("  2.4 mA  ve -11 çıkış koduyla F:/scada/app.elf KeyError: 'tax_rate'?! ")
    assert "2.4 mA" in norm
    assert "-11" in norm
    assert "F:/scada/app.elf" in norm
    assert "KeyError: 'tax_rate'" in norm

    # 2. scada_studio.generate_firmware indirect parameter grounding
    fw_grounded = ground_sovereign_tool_exec(
        "istek=Endüstriyel fırın senaryosu için Opta mikro-PLC kartına adres 7, 57600 baud hızı, 12 ms tarama periyodu ve 280 ms bekçi zamanlayıcısıyla yazılım üret",
        '<TOOL_EXEC> {"plugin": "scada_studio", "action": "generate_firmware", "args": {"board_id": "arduino_opta_plc", "preset": "thermal_oven_zone", "slave_id": 1, "baudrate": 9600, "scan_ms": 20, "watchdog_ms": 250}}',
    )
    fw_obj = json.loads(fw_grounded.replace("<TOOL_EXEC>", "", 1).strip())
    assert fw_obj["args"] == {
        "board_id": "arduino_opta_plc",
        "preset": "thermal_oven_zone",
        "slave_id": 7,
        "baudrate": 57600,
        "scan_ms": 12,
        "watchdog_ms": 280,
    }

    # 3. windows_watchdog `name` (watch_process) vs `process_name` (report_incident) schema distinction
    wp_grounded = ground_sovereign_tool_exec(
        "istek=Arka planda çalışan opcua_collector sürecini python -m collector.main başlatma komutu ve F:/scada_services/collector kaynak diziniyle çökme korumasına al",
        '<TOOL_EXEC> {"plugin": "windows_watchdog", "action": "watch_process", "args": {"name": "demo", "command": "python app.py"}}',
    )
    wp_obj = json.loads(wp_grounded.replace("<TOOL_EXEC>", "", 1).strip())
    assert "process_name" not in wp_obj["args"]
    assert wp_obj["args"] == {
        "name": "opcua_collector",
        "command": "python -m collector.main",
        "source_root": "F:/scada_services/collector",
    }

    rep_grounded = ground_sovereign_tool_exec(
        "istek=Az önce -11 çıkış koduyla beklenmedik şekilde sonlanan fatura_aktarici servisinin KeyError: 'tax_rate' hata çıktısını arıza günlüğüne işle",
        '<TOOL_EXEC> {"plugin": "windows_watchdog", "action": "report_incident", "args": {"process_name": "old", "exit_code": 1, "stderr": "RuntimeError: x"}}',
    )
    rep_obj = json.loads(rep_grounded.replace("<TOOL_EXEC>", "", 1).strip())
    assert "name" not in rep_obj["args"]
    assert rep_obj["args"] == {
        "process_name": "fatura_aktarici",
        "exit_code": -11,
        "stderr": "KeyError: 'tax_rate'",
    }


def test_anti_downgrade_lock_anti_stutter_and_dream_subcortex_interrogation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    from app.dream_subcortex import DreamSubcortexManager
    from app.native_brain_core import resolve_gpu_worker_python
    from app.plugins.deeppanda_native_brain import DeepPandaNativeBrainPlugin
    from app.sovereign_cortex import (
        build_sovereign_offline_chat_fallback,
        classify_sovereign_intent,
        has_token_stutter_or_gibberish,
        verify_native_chat_relevance,
    )

    # 1. Exact stutter, mojibake, and meta-capability intent classification guard
    assert classify_sovereign_intent("program üretebilir misin") == "chat"
    assert classify_sovereign_intent("uygulama geliştirebilir misin") == "chat"
    assert classify_sovereign_intent("bana exe derleyebilir misin") == "chat"
    assert classify_sovereign_intent("söylesem script oluşturabilir misin peki") == "chat"
    assert classify_sovereign_intent("sha256 hesaplayan program üretebilir misin") == "code"
    assert has_token_stutter_or_gibberish("İyi bottomaturerior bö bö bö bö bö.") is True
    assert verify_native_chat_relevance("program yazabilir misin söylesem peki", "İyi bottomaturerior bö bö bö bö bö.") is False
    safe_fb = build_sovereign_offline_chat_fallback("program yazabilir misin söylesem peki")
    assert verify_native_chat_relevance("program yazabilir misin söylesem peki", safe_fb) is True

    # 2. Anti-Downgrade Lock: smaller profile cannot overwrite an existing 506M Master Core without allow_downgrade=True
    bdir = tmp_path / "nb_locked"
    bdir.mkdir(parents=True, exist_ok=True)
    (bdir / "deeppanda_brain_core.pt").write_bytes(b"MASTER_SENTINEL")
    (bdir / "brain_config.json").write_text(
        json.dumps(
            {
                "profile": "sovereign_500m",
                "parameters": 506010880,
                "final_val_loss": 0.0701,
                "model_config": {"n_layers": 28, "d_model": 1280, "n_heads": 20, "n_kv_heads": 4, "d_ff": 3584},
            }
        ),
        encoding="utf-8",
    )

    if resolve_gpu_worker_python() is not None:
        plugin = DeepPandaNativeBrainPlugin(base_dir=bdir)
        with pytest.raises((ValueError, RuntimeError), match="Anti-Downgrade"):
            asyncio.run(
                plugin.invoke(
                    "train_scratch",
                    {"approved": True, "profile": "balanced", "epochs": 1, "repeat_factor": 2},
                )
            )
        assert (bdir / "deeppanda_brain_core.pt").read_bytes() == b"MASTER_SENTINEL"

    # 3. Dream Subcortex isolation & Master Core interrogation/mentorship loop
    mgr = DreamSubcortexManager(master_base_dir=bdir)
    (mgr.sub_dir / "deeppanda_brain_core.pt").write_bytes(b"SUB_MOCK")
    monkeypatch.setattr(mgr, "_infer_on_dir", lambda target_dir, task, inp, max_tok=220: "bö bö bö bö." if target_dir == mgr.sub_dir else "")
    rep = mgr.interrogate_and_mentor(auto_retrain_on_fail=False)
    from app.dream_subcortex import INTERROGATION_PROBES
    assert rep["trusted"] is False
    assert rep["mentorship_triggered"] is True
    assert rep["mentorship_lessons_taught_by_master"] == len(INTERROGATION_PROBES)
    assert (mgr.sub_dir / "live_telemetry.jsonl").is_file()
    assert (bdir / "deeppanda_brain_core.pt").read_bytes() == b"MASTER_SENTINEL"


def test_sovereign_tool_plan_group_and_executive_schema_bridge() -> None:
    from app.main import create_app
    from fastapi.testclient import TestClient

    app = create_app()
    with TestClient(app) as client:
        # 1. Group selection must pick api:windows_host for EXE / Desktop / custom folder save requests
        group_resp = client.post(
            "/api/chat/tool-plan",
            json={
                "message": "benim için bir yılan oyunu yazar mısın exe'ye çevirip masa üstüne kayıt et",
                "model": "deeppanda-sovereign",
                "context": "",
                "tools": [
                    {
                        "name": "api:windows_host",
                        "description": "Windows dosya ve EXE paketleme",
                        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
                    },
                    {
                        "name": "api:system",
                        "description": "Sistem donanımı",
                        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
                    },
                ],
            },
        )
        assert group_resp.status_code == 200
        assert group_resp.json()["tool"] == "api:windows_host"

        # 2. Read-only hardware group selection via api:system prefix match
        hw_resp = client.post(
            "/api/chat/tool-plan",
            json={
                "message": "ekran kartı ve vram donanım durumunu göster",
                "model": "deeppanda-sovereign",
                "context": "",
                "tools": [
                    {
                        "name": "api:windows_host",
                        "description": "Windows dosya",
                        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
                    },
                    {
                        "name": "api:system",
                        "description": "Sistem donanımı",
                        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
                    },
                ],
            },
        )
        assert hw_resp.status_code == 200
        assert hw_resp.json()["tool"] == "api:system"

        # 3. Open-ended 'sen yap' & mandatory save target resolution + <TOOL_EXEC_VERIFIED> gate
        from app.sovereign_cortex import (
            derive_default_workspace_py_path,
            has_mandatory_save_or_tool_intent,
            is_open_ended_action_approval,
        )

        assert is_open_ended_action_approval("sen yap") is True
        assert is_open_ended_action_approval("tamam sen yap :D") is True
        assert has_mandatory_save_or_tool_intent(
            "sen yap",
            [{"role": "assistant", "content": "Bu kurallara göre oyunu yazıp EXE kaydedebilirim."}],
        ) is True
        assert derive_default_workspace_py_path("yılan oyunu kodunu yaz ve kaydet").startswith("agent_sandbox/")
        assert derive_default_workspace_py_path("yılan oyunu kodunu yaz ve kaydet").endswith(".py")

        verified_resp = client.post(
            "/api/chat",
            json={
                "message": "sen yap",
                "model": "deeppanda-sovereign",
                "mode": "agent",
                "tool_results": [
                    {
                        "name": "api:windows_host / windows_host.project_package",
                        "status": "completed",
                        "result": {
                            "packaged": True,
                            "desktop_executable": r"C:\Users\demo\Desktop\snake_game.exe",
                        },
                    }
                ],
                "current_turn_tool_results": 1,
            },
        )
        assert verified_resp.status_code == 200
        v_json = verified_resp.json()
        assert v_json["intent_route"]["intent"] == "sovereign_tool_verified"
        assert "<TOOL_EXEC_VERIFIED>" in v_json["message"]["content"]
        assert "<CHAT_DIRECT>" not in v_json["message"]["content"]
        assert "snake_game.exe" in v_json["message"]["content"]


def test_sovereign_watch_dos_rag_single_bundle(tmp_path: Path) -> None:
    import re
    from unittest.mock import patch

    from app.main import create_app
    from app.plugins.contracts import PluginManifest
    from app.plugins.gateway import PluginGateway
    from app.plugins.sessions import SessionsPlugin
    from app.plugins.workflows import WorkflowsPlugin
    from app.sovereign_cortex import (
        detect_sovereign_autonomous_tool_plan,
        should_emit_single_background_bundle,
    )
    from fastapi.testclient import TestClient

    plan = detect_sovereign_autonomous_tool_plan(
        "watch duruma bak, dos workspace dosyalarını listele ve rag hafızada deeppanda ara tek dosya çıktı ver"
    )
    plan_pairs = {(p, a) for p, a, _ in plan}
    assert ("repo_watch", "list") in plan_pairs
    assert ("workspace", "list") in plan_pairs
    assert ("windows_host", "status") in plan_pairs
    assert ("memory", "search") in plan_pairs
    mem_entry = next(args for p, a, args in plan if p == "memory" and a == "search")
    assert "deeppanda" in mem_entry["query"].lower()
    assert should_emit_single_background_bundle("watch duruma bak tek dosya ver", 2) is True

    class _MockToolPlugin:
        def __init__(self, pid: str, actions: tuple[str, ...]) -> None:
            self.manifest = PluginManifest(pid, pid, "mock", actions)
            self.calls: list[tuple[str, dict]] = []

        async def invoke(self, action: str, payload: dict) -> dict:
            self.calls.append((action, dict(payload)))
            if self.manifest.plugin_id == "deeppanda_native_brain":
                if action == "infer":
                    return {"output": ""}
                if action == "predict_next":
                    return {"predicted_next_category": "workspace", "proactive_recommendation": "ok"}
            if self.manifest.plugin_id == "ollama" and action == "models":
                return {"models": [{"name": "qwen2.5-coder:7b"}]}
            return {"ok": True, "plugin": self.manifest.plugin_id, "action": action, "payload": payload}

    gw = PluginGateway()
    nb_mock = _MockToolPlugin("deeppanda_native_brain", ("infer", "predict_next", "search_qdrant_engineering_kb"))
    gw.register(_MockToolPlugin("ollama", ("models", "chat")))
    gw.register(nb_mock)
    gw.register(_MockToolPlugin("repo_watch", ("list", "polling_status", "check")))
    gw.register(_MockToolPlugin("workspace", ("list", "read")))
    gw.register(_MockToolPlugin("windows_host", ("status",)))
    gw.register(_MockToolPlugin("memory", ("search",)))
    gw.register(_MockToolPlugin("documents", ("search",)))
    gw.register(_MockToolPlugin("codegraph", ("search",)))
    gw.register(WorkflowsPlugin())
    gw.register(SessionsPlugin(tmp_path / "sess.db"))

    out_root = tmp_path / "workspace_out"
    with patch("app.main.resolve_workspace_out_dir", return_value=out_root), TestClient(create_app(gw)) as client:
        resp = client.post(
            "/api/chat",
            json={
                "message": "watch kontrol et, dos workspace listele ve rag hafızada sqlite ara tek dosya çıktı ver",
                "model": "deeppanda-sovereign",
                "mode": "agent",
            },
        )
        assert resp.status_code == 200, resp.text
        text = resp.json()["message"]["content"]
        assert "repo_watch.list" in text
        assert "workspace.list" in text
        assert "memory.search" in text
        m_dl = re.search(r"(/api/multi-agent/files/[a-f0-9]+/[^)\s]+)", text)
        assert m_dl is not None, text
        dl_res = client.get(m_dl.group(1))
        assert dl_res.status_code == 200
        dl_body = dl_res.text
        assert "repo_watch.list" in dl_body
        assert "sqlite" in dl_body

    from app.sovereign_cortex import (
        detect_sovereign_synthesis_proposal,
        select_sovereign_compute_lane,
        select_training_memory_tier,
    )

    rw_prop = detect_sovereign_synthesis_proposal("github repo deeppandaa/DeepPanda-AI-Next watch'a ekle")
    assert rw_prop is not None
    assert rw_prop["plugin"] == "repo_watch" and rw_prop["action"] == "add"
    assert rw_prop["args"]["repository"] == "deeppandaa/DeepPanda-AI-Next"
    rep_prop = detect_sovereign_synthesis_proposal("sistem durum raporunu pdf olarak dışa aktar")
    assert rep_prop is not None
    assert rep_prop["plugin"] == "reports" and rep_prop["action"] == "export"
    assert rep_prop["args"]["format"] == "pdf"

    # Workload governor: CPU-only tools/translations stay off GPU; CPU never routes to redundant RAM offload
    assert select_sovereign_compute_lane(intent="chat", language="tr", has_deterministic_tools=True) == "cpu_light"
    assert select_sovereign_compute_lane(intent="chat", language="en", translation_target="en") == "cpu_light"
    assert select_sovereign_compute_lane(intent="code", language="tr") == "gpu_token"
    assert select_training_memory_tier(device_type="cpu", n_layers=28, seq_cap=2048, requested_ram_offload=True)["offload_optimizer_to_ram"] is False
    assert select_training_memory_tier(device_type="cuda", n_layers=8, seq_cap=2048, requested_ram_offload=False)["offload_optimizer_to_ram"] is False
    assert select_training_memory_tier(device_type="cuda", n_layers=28, seq_cap=2048, requested_ram_offload=False)["optimizer_device"] == "cpu_ram"

    # Assert CPU tool turn in TestClient NEVER invoked deeppanda_native_brain.infer (GPU)
    assert all(act != "infer" for act, _ in nb_mock.calls)
    assert any(act == "predict_next" and pay.get("allow_gpu") is False for act, pay in nb_mock.calls)


def test_native_brain_ram_optimizer_offload(tmp_path: Path) -> None:
    import pytest

    torch = pytest.importorskip("torch")
    pytest.importorskip("tokenizers")
    from app.native_brain_core import train_from_scratch_inprocess

    ram_dir = tmp_path / "ram_offload_brain"
    ram_res = train_from_scratch_inprocess(
        base_dir=ram_dir,
        profile="prototype",
        epochs=1,
        batch_size=8,
        repeat_factor=1,
        vocab_size=512,
        offload_optimizer_to_ram=True,
        max_seq_cap=128,
    )
    assert ram_res["status"] == "trained_from_scratch"
    expected_offload = bool(torch.cuda.is_available())
    assert ram_res["offload_optimizer_to_ram"] is expected_offload
    assert ram_res["optimizer_device"] == ("cpu_ram" if expected_offload else "cpu")
    assert ram_res["effective_seq_cap"] == 128
    assert (ram_dir / "deeppanda_brain_core.pt").is_file()


def test_structured_control_tokens_typo_canonicalizer_and_tool_json_extraction() -> None:
    from app.native_brain_core import (
        ALL_CONTROL_TOKENS,
        EXTENDED_CONTROL_TOKENS,
        canonicalize_inference_input,
        parse_structured_brain_output,
    )
    from app.sovereign_cortex import extract_tool_exec_json

    assert "<THINK>" in EXTENDED_CONTROL_TOKENS and "</ANSWER>" in ALL_CONTROL_TOKENS
    # Colon preserves translation payload while repairing typos in command prefix
    c_chat = canonicalize_inference_input("CHAT", "mesaj=Sadece şu metni inglizceye cevri: Keep snake_case_id intact")
    assert "ingilizceye çevir:" in c_chat
    assert "snake_case_id" in c_chat

    # TOOL_CALL lowercases cleanly without mutating plugin IDs
    c_tool = canonicalize_inference_input("TOOL_CALL", "istek=sbom_compliance eklentisini kotnrol et")
    assert c_tool == "istek=sbom_compliance eklentisini kontrol et"

    # Thinking + Answer parsing truncates leaked boundaries and keeps <THINK> separated
    parsed = parse_structured_brain_output(
        "<THINK> Öncül 1 -> Sonuç </THINK> <ANSWER> Net cevap </ANSWER> <TASK=CHAT> sızıntı",
        task_tag="CHAT",
        include_thinking=False,
    )
    assert parsed["thinking"] == "Öncül 1 -> Sonuç"
    assert parsed["answer"] == "Net cevap"
    assert parsed["formatted"] == "Net cevap"

    # Trailing boundary-safe JSON extraction
    obj = extract_tool_exec_json('<TOOL_EXEC> {"plugin": "system", "action": "hardware", "args": {}} </TOOL_EXEC> extra')
    assert obj == {"plugin": "system", "action": "hardware", "args": {}}



