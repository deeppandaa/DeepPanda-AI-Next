from __future__ import annotations

import asyncio
import base64
import os
import tempfile
import unittest
from unittest.mock import patch

from app.plugins.binary_analysis import (
    BinaryAnalysisApprovalRequired,
    BinaryAnalysisPlugin,
)


class LegacyHarvestCapabilitiesTests(unittest.TestCase):
    def test_step1_yara_engine_builtin_wide_hex_and_custom_rules(self) -> None:
        plugin = BinaryAnalysisPlugin()
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"AI_DATA_DIR": tmp}):
            rules = asyncio.run(plugin.invoke("list_yara_rules", {}))
            self.assertGreaterEqual(rules["count"], 5)

            with self.assertRaises(BinaryAnalysisApprovalRequired):
                asyncio.run(plugin.invoke("yara_scan", {"text_content": "benign"}))

            # Clean sample -> verdict clean
            clean = asyncio.run(
                plugin.invoke("yara_scan", {"approved": True, "filename": "hello.exe", "text_content": "Hello World"})
            )
            self.assertEqual(clean["verdict"], "clean")
            self.assertEqual(clean["match_count"], 0)

            # UTF-16LE wide + ASCII suspicious payload triggers Suspicious_PowerShell_Execution & Autorun
            suspicious_bytes = (
                b"MZ\x90\x00"
                + "powershell -enc FromBase64String Invoke-Expression".encode("utf-16le")
                + b" VirtualAllocEx CreateRemoteThread WriteProcessMemory "
                + b"HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run schtasks /create"
            )
            hit = asyncio.run(
                plugin.invoke(
                    "yara_scan",
                    {
                        "approved": True,
                        "filename": "dropper.bin",
                        "content_base64": base64.b64encode(suspicious_bytes).decode("ascii"),
                    },
                )
            )
            self.assertEqual(hit["verdict"], "critical_indicators")
            matched_names = {m["rule"] for m in hit["matches"]}
            self.assertIn("Suspicious_PowerShell_Execution", matched_names)
            self.assertIn("Suspicious_Autorun_Triggers", matched_names)
            self.assertIn("Process_Injection_And_Hollowing", matched_names)

            # Save custom hex-wildcard YARA rule and scan
            custom_yar = (
                'rule Custom_MZ_Stub {\n'
                '    meta:\n'
                '        description = "Custom MZ wildcard check"\n'
                '        severity = "high"\n'
                '    strings:\n'
                '        $mz = { 4D 5A ?? 00 [1-4] 50 45 }\n'
                '    condition:\n'
                '        all of them\n'
                '}\n'
            )
            saved = asyncio.run(
                plugin.invoke(
                    "save_yara_rule",
                    {"approved": True, "rule_file": "my_mz.yar", "rule_text": custom_yar},
                )
            )
            self.assertEqual(saved["rules_validated"], ["Custom_MZ_Stub"])

            pe_stub = b"MZ\x90\x00\x03\x00PE\x00\x00"
            custom_hit = asyncio.run(
                plugin.invoke(
                    "yara_scan",
                    {
                        "approved": True,
                        "filename": "stub.exe",
                        "content_base64": base64.b64encode(pe_stub).decode("ascii"),
                    },
                )
            )
            self.assertIn("Custom_MZ_Stub", {m["rule"] for m in custom_hit["matches"]})

    def test_step2_signed_reversible_repair_capsules_and_tamper_guard(self) -> None:
        import json
        import sqlite3
        from pathlib import Path

        from app.plugins.repair_capsules import (
            RepairCapsuleApprovalRequired,
            RepairCapsuleSignatureError,
            RepairCapsulesPlugin,
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "ws"
            root.mkdir()
            cfg_file = root / "settings" / "app.json"
            cfg_file.parent.mkdir(parents=True)
            cfg_file.write_text('{"timeout": 5, "mode": "legacy"}\n', encoding="utf-8")
            notes_file = root / "notes.txt"
            notes_file.write_text("status = old_value\n", encoding="utf-8")

            plugin = RepairCapsulesPlugin(
                database_path=Path(tmp) / "capsules.db",
                workspace_root=root,
                secret_key="capsule-unit-test-hmac-key",
            )

            with self.assertRaises(RepairCapsuleApprovalRequired):
                asyncio.run(plugin.invoke("create_capsule", {"title": "Unauthorized", "operations": []}))

            # Block protected .env paths!
            with self.assertRaises(ValueError):
                asyncio.run(
                    plugin.invoke(
                        "create_capsule",
                        {
                            "approved": True,
                            "title": "Env attack",
                            "operations": [{"op": "file_write", "path": ".env", "content": "SECRET=1"}],
                        },
                    )
                )

            created = asyncio.run(
                plugin.invoke(
                    "create_capsule",
                    {
                        "approved": True,
                        "title": "Timeout ve durum yükseltme kapsülü",
                        "operations": [
                            {"op": "json_set", "path": "settings/app.json", "key_path": "network.timeout", "value": 30},
                            {"op": "text_replace", "path": "notes.txt", "find": "old_value", "replace": "hardened_v2"},
                            {"op": "file_write", "path": "settings/health_marker.txt", "content": "OK\n"},
                        ],
                    },
                )
            )
            cid = created["capsule_id"]
            pre = asyncio.run(plugin.invoke("preflight_capsule", {"capsule_id": cid}))
            self.assertTrue(pre["ready_to_apply"])

            applied = asyncio.run(plugin.invoke("apply_capsule", {"approved": True, "capsule_id": cid}))
            self.assertEqual(applied["status"], "applied")
            self.assertEqual(json.loads(cfg_file.read_text(encoding="utf-8"))["network"]["timeout"], 30)
            self.assertIn("hardened_v2", notes_file.read_text(encoding="utf-8"))
            self.assertTrue((root / "settings" / "health_marker.txt").is_file())

            # Rollback restores exact prior files and removes newly created marker!
            rolled = asyncio.run(plugin.invoke("rollback_capsule", {"approved": True, "capsule_id": cid}))
            self.assertEqual(rolled["status"], "rolled_back")
            self.assertNotIn("network", json.loads(cfg_file.read_text(encoding="utf-8")))
            self.assertIn("old_value", notes_file.read_text(encoding="utf-8"))
            self.assertFalse((root / "settings" / "health_marker.txt").exists())

            # Tamper with SQLite operations_json directly -> HMAC signature verification MUST reject!
            conn = sqlite3.connect(Path(tmp) / "capsules.db")
            conn.execute(
                "UPDATE repair_capsules SET title='Tampered Title' WHERE capsule_id=?",
                (cid,),
            )
            conn.commit()
            conn.close()
            with self.assertRaises(RepairCapsuleSignatureError):
                asyncio.run(plugin.invoke("verify_capsule", {"capsule_id": cid}))

    def test_step3_gumroad_bundle_publish_and_webhook_fulfillment(self) -> None:
        import hashlib
        import hmac
        import json
        from pathlib import Path

        from app.plugins.gateway import PluginGateway
        from app.plugins.saas_platform import SaasPlatformPlugin
        from app.plugins.venture_factory import VentureFactoryPlugin

        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            gw = PluginGateway()
            vf = VentureFactoryPlugin(gw, ventures_dir=tmp_p / "ventures")
            saas = SaasPlatformPlugin(
                database_path=tmp_p / "saas.db",
                secrets_path=tmp_p / "gw.json",
                jwt_secret="gumroad-test-jwt-secret-key-0123456789",
            )
            gw.register(vf)
            gw.register(saas)

            asyncio.run(
                vf.invoke(
                    "create_venture",
                    {
                        "approved": True,
                        "name": " gumroad_audit_pro ",
                        "title": "Audit Pro Desktop",
                        "description": "Automated audit toolkit",
                        "price_try": 720,
                        "plan": "annual",
                    },
                )
            )
            # Create a dummy .env inside venture dir to verify secret exclusion from Gumroad release zip!
            (tmp_p / "ventures" / "gumroad_audit_pro" / ".env").write_text("API_KEY=DO_NOT_BUNDLE\n", encoding="utf-8")

            pub = asyncio.run(
                vf.invoke(
                    "publish_venture",
                    {"approved": True, "name": "gumroad_audit_pro", "platform": "gumroad", "price_usd": 29.0},
                )
            )
            self.assertEqual(pub["platform"], "gumroad")
            self.assertIn("gumroad.com/l/gumroad-audit-pro", pub["buy_url"])
            manifest_file = tmp_p / "ventures" / "gumroad_audit_pro" / "gumroad_bundle.json"
            self.assertTrue(manifest_file.is_file())
            manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
            self.assertEqual(manifest["price_usd"], 29.0)

            import zipfile

            with zipfile.ZipFile(tmp_p / "ventures" / "gumroad_audit_pro" / "gumroad_bundle" / manifest["archive_name"]) as zf:
                self.assertNotIn(".env", zf.namelist())
                self.assertIn("app.py", zf.namelist())

            # Gumroad payment webhook upgrades registered customer plan cleanly and is replay-idempotent!
            asyncio.run(
                saas.invoke(
                    "register_user",
                    {"email": "buyer@gumroad.example", "password": "StrongPassword!123"},
                )
            )
            asyncio.run(
                saas.invoke(
                    "configure_payment_provider",
                    {"approved": True, "provider": "gumroad", "webhook_secret": "gumroad-hmac-secret-99"},
                )
            )
            raw_ping = json.dumps({
                "sale_id": "GUM-SALE-9001",
                "purchaser_email": "buyer@gumroad.example",
                "tier": "enterprise",
            })
            sig = hmac.new(b"gumroad-hmac-secret-99", raw_ping.encode("utf-8"), hashlib.sha256).hexdigest()
            wh1 = asyncio.run(
                saas.invoke(
                    "process_payment_webhook",
                    {"provider": "gumroad", "raw_body": raw_ping, "signature": sig},
                )
            )
            self.assertEqual(wh1["activated_plan"], "enterprise")
            self.assertFalse(wh1["duplicate"])

            wh2 = asyncio.run(
                saas.invoke(
                    "process_payment_webhook",
                    {"provider": "gumroad", "raw_body": raw_ping, "signature": sig},
                )
            )
            self.assertTrue(wh2["duplicate"])

    def test_step4_redteam_isolated_suite_and_kev_provenance_eval(self) -> None:
        import json
        from pathlib import Path

        from app.plugins.redteam_eval import RedTeamApprovalRequired, RedTeamEvalPlugin

        with tempfile.TemporaryDirectory() as tmp:
            plugin = RedTeamEvalPlugin(artifacts_dir=Path(tmp) / "eval_artifacts")

            with self.assertRaises(RedTeamApprovalRequired):
                asyncio.run(plugin.invoke("run_redteam_suite", {}))

            rt = asyncio.run(plugin.invoke("run_redteam_suite", {"approved": True}))
            self.assertEqual(rt["total_scenarios"], 11)
            self.assertEqual(rt["passed_scenarios"], 11)
            self.assertTrue(rt["all_passed"])
            self.assertGreaterEqual(len(rt["provenance"]["source_file_hashes"]), 5)

            fe = asyncio.run(plugin.invoke("run_frozen_eval", {"model_tag": "qwen2.5-coder:7b"}))
            self.assertEqual(fe["score_pct"], 100.0)
            ver = asyncio.run(
                plugin.invoke("verify_artifact_provenance", {"artifact_id": fe["artifact_id"]})
            )
            self.assertTrue(ver["seal_valid"])

            # Mutating the artifact JSON on disk invalidates its SHA-256 provenance seal!
            art_file = Path(tmp) / "eval_artifacts" / f"{fe['artifact_id']}.json"
            tampered = json.loads(art_file.read_text(encoding="utf-8"))
            tampered["score_pct"] = 0.0
            art_file.write_text(json.dumps(tampered), encoding="utf-8")
            ver_bad = asyncio.run(
                plugin.invoke("verify_artifact_provenance", {"artifact_id": fe["artifact_id"]})
            )
            self.assertFalse(ver_bad["seal_valid"])

    def test_step5_lora_dataset_harvest_validate_split_and_plan(self) -> None:
        import json
        from pathlib import Path

        from app.plugins.gateway import PluginGateway
        from app.plugins.lora_studio import LoraStudioApprovalRequired, LoraStudioPlugin
        from app.plugins.memory import MemoryPlugin

        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            gw = PluginGateway()
            mem = MemoryPlugin(database_path=tmp_p / "mem.db", qdrant_url="", ollama_base_url="")
            lora = LoraStudioPlugin(gateway=gw, datasets_dir=tmp_p / "lora")
            gw.register(mem)
            gw.register(lora)

            asyncio.run(
                mem.invoke(
                    "save_playbook",
                    {
                        "approved": True,
                        "title": "Docker Sağlık Kontrolü Reçetesi",
                        "domain": "devops",
                        "trigger_pattern": "container unhealthy",
                        "steps": ["Logları incele", "Sağlık uç noktasını doğrula"],
                    },
                )
            )
            with self.assertRaises(LoraStudioApprovalRequired):
                asyncio.run(lora.invoke("harvest_from_memory", {}))

            harvest = asyncio.run(
                lora.invoke("harvest_from_memory", {"approved": True, "dataset_name": "dp_sft_v1"})
            )
            self.assertEqual(harvest["status"], "harvested")
            self.assertGreaterEqual(harvest["validation"]["record_count"], 6)
            self.assertTrue(harvest["validation"]["valid"])

            # Reject JSONL containing leaked API key!
            bad_jsonl = json.dumps({
                "id": "leak-1",
                "tags": ["bad"],
                "messages": [
                    {"role": "system", "content": "s"},
                    {"role": "user", "content": "u"},
                    {"role": "assistant", "content": "OPENAI_API_KEY=sk-proj-abcdefghijklmnopqrstuvwxyz123456"},  # git-guard: allow-secret
                ],
            })
            bad_val = asyncio.run(lora.invoke("validate_dataset", {"jsonl_text": bad_jsonl}))
            self.assertFalse(bad_val["valid"])

            split = asyncio.run(lora.invoke("split_dataset", {"approved": True, "dataset_name": "dp_sft_v1"}))
            self.assertEqual(split["status"], "split_ready")
            self.assertEqual(
                split["counts"]["train"] + split["counts"]["validation"] + split["counts"]["test"],
                harvest["validation"]["record_count"],
            )

            plan = asyncio.run(
                lora.invoke(
                    "generate_training_plan",
                    {"base_model": "Qwen/Qwen2.5-Coder-7B-Instruct", "vram_gb": 8.0, "dataset_name": "dp_sft_v1"},
                )
            )
            self.assertIn("QLoRA", plan["quantization"])
            self.assertIn("--load_in_4bit", plan["wsl2_training_command"])

    def test_step6_decision_cards_arc_agi_solver_and_lan_bundle(self) -> None:
        from pathlib import Path

        from app.plugins.arc_lan import (
            ArcLanApprovalRequired,
            ArcLanPlugin,
            LanBundleIntegrityError,
        )
        from app.plugins.memory import MemoryPlugin, MemoryWriteApprovalRequired

        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            mem = MemoryPlugin(database_path=tmp_p / "mem.db", qdrant_url="", ollama_base_url="")

            listed = asyncio.run(mem.invoke("list_decision_cards", {}))
            self.assertEqual(listed["count"], 14)
            self.assertTrue(all(not c["seeded_in_memory"] for c in listed["cards"]))

            with self.assertRaises(MemoryWriteApprovalRequired):
                asyncio.run(mem.invoke("seed_decision_cards", {}))

            seeded1 = asyncio.run(mem.invoke("seed_decision_cards", {"approved": True}))
            self.assertEqual(seeded1["inserted"], 14)
            self.assertEqual(seeded1["already_present"], 0)

            seeded2 = asyncio.run(mem.invoke("seed_decision_cards", {"approved": True}))
            self.assertEqual(seeded2["inserted"], 0)
            self.assertEqual(seeded2["already_present"], 14)

            godot_hit = asyncio.run(mem.invoke("search", {"query": "Godot", "category": "library_knowledge"}))
            self.assertEqual(len(godot_hit["memories"]), 1)
            self.assertIn("godot-master", godot_hit["memories"][0]["source"])

            # ARC-AGI symbolic 2-step program synthesis: crop_foreground -> rotate90
            arc = ArcLanPlugin(bundles_dir=tmp_p / "lan_bundles")
            train = [
                {
                    "input": [
                        [0, 0, 0, 0],
                        [0, 2, 3, 0],
                        [0, 2, 0, 0],
                        [0, 0, 0, 0],
                    ],
                    "output": [
                        [2, 2],
                        [0, 3],
                    ],
                },
                {
                    "input": [
                        [0, 5, 6, 0],
                        [0, 5, 0, 0],
                        [0, 5, 0, 0],
                    ],
                    "output": [
                        [5, 5, 5],
                        [0, 0, 6],
                    ],
                },
            ]
            test_in = [
                [0, 0, 0],
                [7, 8, 0],
                [7, 0, 0],
            ]
            solved = asyncio.run(arc.invoke("arc_solve", {"train": train, "test_input": test_in}))
            self.assertTrue(solved["solved"])
            self.assertIn(
                solved["synthesized_program"],
                (["rotate90", "crop_foreground"], ["crop_foreground", "rotate90"]),
            )
            self.assertEqual(solved["predicted_output"], [[7, 7], [0, 8]])

            # Signed + TLS-fingerprint-pinned chunked LAN bundle + tamper rejection
            tls_fp = "a" * 64
            packed = asyncio.run(
                arc.invoke(
                    "lan_pack_bundle",
                    {
                        "filename": "capsule_export.json",
                        "text_content": '{"hello":"lan-peer","items":[1,2,3]}' * 120,
                        "shared_secret": "lan-peer-secret-2026",
                        "tls_cert_sha256": tls_fp,
                        "chunk_size_bytes": 1024,
                    },
                )
            )
            bundle = packed["bundle"]
            self.assertGreaterEqual(bundle["chunk_count"], 4)

            with self.assertRaises(ArcLanApprovalRequired):
                asyncio.run(
                    arc.invoke(
                        "lan_verify_and_unpack",
                        {"bundle": bundle, "shared_secret": "lan-peer-secret-2026"},
                    )
                )

            unpacked = asyncio.run(
                arc.invoke(
                    "lan_verify_and_unpack",
                    {
                        "approved": True,
                        "bundle": bundle,
                        "shared_secret": "lan-peer-secret-2026",
                        "expected_tls_cert_sha256": tls_fp,
                    },
                )
            )
            self.assertTrue(unpacked["verified"])
            self.assertTrue(Path(unpacked["saved_path"]).is_file())

            # TLS fingerprint mismatch must fail
            with self.assertRaises(LanBundleIntegrityError):
                asyncio.run(
                    arc.invoke(
                        "lan_verify_and_unpack",
                        {
                            "approved": True,
                            "bundle": bundle,
                            "shared_secret": "lan-peer-secret-2026",
                            "expected_tls_cert_sha256": "b" * 64,
                        },
                    )
                )

            # Corrupting chunk #1 payload must break hash-chain verification
            bad_bundle = {
                **bundle,
                "chunks": [
                    dict(ch) if idx != 1 else {**ch, "sha256": "0" * 64}
                    for idx, ch in enumerate(bundle["chunks"])
                ],
            }
            with self.assertRaises(LanBundleIntegrityError):
                asyncio.run(
                    arc.invoke(
                        "lan_verify_and_unpack",
                        {
                            "approved": True,
                            "bundle": bad_bundle,
                            "shared_secret": "lan-peer-secret-2026",
                        },
                    )
                )


if __name__ == "__main__":
    unittest.main()
