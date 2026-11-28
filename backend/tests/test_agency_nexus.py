"""Comprehensive tests for Agency-Agents (MIT) & NEXUS Integration across DeepPanda AI Next.

Verifies all 5 integrated capabilities:
1. SkillsPlugin multi-format discovery (SKILL.md + Agency-Agents frontmatter .md + 18 divisions + search).
2. Reality Checker (`evaluate_reality_check` & `multi_agent.reality_check`): default NEEDS_WORK posture,
   anti-fantasy red flags, AST stub detection, and CWE security checks (CWE-798, CWE-89, CWE-78, CWE-400).
3. Structured NEXUS Handoff Envelopes (`build_nexus_handoff` + `render_handoff_markdown`).
4. MultiAgentPlugin `rosters` & `nexus_run` with automatic `Developer <-> Reality Checker` retry loop
   (NEEDS_WORK on attempt 1 -> revised clean code + PASS on attempt 2) + strict action contract check.
5. AgentHarnessPlugin `nexus_quality_loop` orchestration & VentureFactoryPlugin `nexus_readiness` pricing/launch gate.
"""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from typing import Any

import pytest
from app.agency_nexus import (
    AGENCY_DIVISIONS,
    NEXUS_ROSTERS,
    build_nexus_handoff,
    evaluate_reality_check,
    render_handoff_markdown,
)
from app.plugins.action_contracts import PluginPayloadError, validate_action_payload
from app.plugins.agent_harness import AgentHarnessPlugin
from app.plugins.gateway import PluginGateway
from app.plugins.multi_agent import MultiAgentApprovalRequired, MultiAgentPlugin
from app.plugins.skills import RECOMMENDED_SOURCES, SkillsPlugin
from app.plugins.venture_factory import VentureFactoryPlugin


class AgencySkillsCatalogTests(unittest.TestCase):
    def test_recommended_sources_include_agency_agents_mit(self) -> None:
        repos = {entry["repo"]: entry for entry in RECOMMENDED_SOURCES}
        self.assertIn("msitarzewski/agency-agents", repos)
        self.assertEqual(repos["msitarzewski/agency-agents"]["license"], "MIT")
        self.assertEqual(len(AGENCY_DIVISIONS), 18)

    def test_discovers_agency_frontmatter_agents_by_division_and_excludes_non_division_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack = root / "agency-agents"

            # Valid specialist agents across multiple divisions
            eng = pack / "engineering"
            sec = pack / "security"
            tst = pack / "testing"
            strat = pack / "strategy"
            integ = pack / "integrations" / "cursor"
            for d in (eng, sec, tst, strat, integ):
                d.mkdir(parents=True, exist_ok=True)

            (eng / "engineering-embedded-firmware-engineer.md").write_text(
                "---\nname: Embedded Firmware Engineer\n"
                "description: Bare-metal and RTOS deterministic firmware specialist.\n"
                "emoji: 🔩\nvibe: Hardware that cannot afford to crash.\n---\n\n# Rules\nNo malloc.",
                encoding="utf-8",
            )
            (sec / "security-ai-generated-code-auditor.md").write_text(
                "---\nname: AI-Generated Code Security Auditor\n"
                "description: Hunts hardcoded secrets, broken RLS, and prompt-injection sinks.\n"
                "color: '#4F46E5'\n---\n\n# Audit Steps\nScan CWE-798.",
                encoding="utf-8",
            )
            (tst / "testing-reality-checker.md").write_text(
                "---\nname: Reality Checker\n"
                "description: Defaults to NEEDS WORK and stops fantasy approvals.\n---\n\n# Gate\nProve it.",
                encoding="utf-8",
            )
            # Non-division files must be ignored even if they contain frontmatter
            (strat / "nexus-strategy.md").write_text(
                "---\nname: Strategy Doc\ndescription: Should not be indexed as agent.\n---\n# Doc",
                encoding="utf-8",
            )
            (integ / "converted.md").write_text(
                "---\nname: Converted Output\ndescription: Should be ignored.\n---\n# Output",
                encoding="utf-8",
            )
            # Standard SKILL.md pack alongside agency-agents
            replica_dir = root / "replica-skill" / "replica-architect"
            replica_dir.mkdir(parents=True)
            (replica_dir / "SKILL.md").write_text(
                "---\nname: replica-architect\ndescription: Architecture blueprint skill.\n---\n# Blueprint",
                encoding="utf-8",
            )
            (replica_dir / "helper-template.md").write_text(
                "---\nname: Helper\ndescription: Sibling file inside SKILL.md folder.\n---\n# Template",
                encoding="utf-8",
            )

            plugin = SkillsPlugin(roots=[root])
            divs = asyncio.run(plugin.invoke("divisions", {}))
            self.assertEqual(divs["total_installed"], 4)
            by_div = {d["id"]: d["installed_count"] for d in divs["divisions"]}
            self.assertEqual(by_div["engineering"], 1)
            self.assertEqual(by_div["security"], 1)
            self.assertEqual(by_div["testing"], 1)
            self.assertEqual(by_div["skills"], 1)

            sec_search = asyncio.run(plugin.invoke("search", {"query": "rls", "division": "security"}))
            self.assertEqual(sec_search["total"], 1)
            self.assertEqual(sec_search["skills"][0]["id"], "agency-agents:security-ai-generated-code-auditor")
            self.assertEqual(sec_search["skills"][0]["kind"], "agency_agent")

            # Lookup works by slug, pack:slug, or display name
            by_slug = asyncio.run(plugin.invoke("get", {"skill": "testing-reality-checker"}))
            by_name = asyncio.run(plugin.invoke("get", {"skill": "Embedded Firmware Engineer"}))
            self.assertEqual(by_slug["division"], "testing")
            self.assertIn("No malloc.", by_name["body"])


class RealityCheckerAndHandoffTests(unittest.TestCase):
    def test_reality_checker_rejects_fantasy_approvals_stubs_and_cwe_flaws(self) -> None:
        # 1. Fantasy approval without code/test evidence -> NEEDS_WORK
        fantasy = evaluate_reality_check(
            "Uygulama tamamlandı! Puanım 99/100, A+ sertifikalı, zero issues found, %100 üretime hazır!",
            require_code=True,
        )
        self.assertEqual(fantasy["verdict"], "NEEDS_WORK")
        self.assertTrue(fantasy["fantasy_flags"])
        self.assertTrue(fantasy["blocking_issues"])

        # 2. Vibe-coded snippet with hardcoded OpenAI key (CWE-798), f-string SQL (CWE-89), and stubbed function
        insecure_code = (
            "```python\n"
            'API_KEY = "sk-proj-1234567890abcdefghijklmnop"\n'
            "def fetch_user(conn, uid):\n"
            '    return conn.execute(f"SELECT * FROM users WHERE id = {uid}").fetchall()\n'
            "def unfinished_validator(x):\n"
            "    pass\n"
            "```"
        )
        sec_audit = evaluate_reality_check(insecure_code, roster="ai_code_security_audit", require_code=True)
        self.assertEqual(sec_audit["verdict"], "NEEDS_WORK")
        cwes = {item["cwe"] for item in sec_audit["cwe_findings"]}
        self.assertIn("CWE-798", cwes)
        self.assertIn("CWE-89", cwes)
        self.assertTrue(any("unfinished_validator" in b for b in sec_audit["blocking_issues"]))

        # 3. Embedded SCADA roster flags post-init malloc (CWE-400)
        rtos_bad = "```c\nvoid control_task(void) { int *buf = (int*)malloc(256); }\n```"
        emb_audit = evaluate_reality_check(rtos_bad, roster="embedded_scada_firmware", require_code=True)
        self.assertEqual(emb_audit["verdict"], "NEEDS_WORK")
        self.assertEqual(emb_audit["cwe_findings"][0]["cwe"], "CWE-400")

        # 4. Clean verified Python implementation + unit test + reviewer PASS -> PASS
        clean_code = (
            "```python\n"
            "import unittest\n\n"
            "def clamp_4_20ma(ma: float) -> str:\n"
            "    if ma < 3.6 or ma > 21.0:\n"
            "        return 'FAULT_NAMUR_NE43'\n"
            "    return 'NORMAL'\n\n"
            "class TestNamur(unittest.TestCase):\n"
            "    def test_bounds(self) -> None:\n"
            "        self.assertEqual(clamp_4_20ma(2.1), 'FAULT_NAMUR_NE43')\n"
            "        self.assertEqual(clamp_4_20ma(12.0), 'NORMAL')\n"
            "```"
        )
        passed = evaluate_reality_check(
            clean_code,
            reviewer_text="Tüm sınır koşulları kanıtlandı. VERDICT: PASS",
            roster="embedded_scada_firmware",
            require_code=True,
        )
        self.assertEqual(passed["verdict"], "PASS")
        self.assertEqual(passed["cwe_findings"], [])
        self.assertTrue(passed["has_test_evidence"])
        self.assertIn(passed["realistic_grade"], {"A-", "B+"})

        # 5. Syntactically valid Python whose unittest FAILS at runtime -> caught by isolated sandbox!
        broken_logic_code = (
            "```python\n"
            "import unittest\n\n"
            "def broken_sum(a: int, b: int) -> int:\n"
            "    return a - b\n\n"
            "class TestBroken(unittest.TestCase):\n"
            "    def test_sum(self) -> None:\n"
            "        self.assertEqual(broken_sum(10, 5), 15)\n"
            "```"
        )
        runtime_caught = evaluate_reality_check(
            broken_logic_code,
            reviewer_text="VERDICT: PASS",
            require_code=True,
        )
        self.assertEqual(runtime_caught["verdict"], "NEEDS_WORK")
        self.assertTrue(any("birim testi başarısız oldu" in b for b in runtime_caught["blocking_issues"]))

    def test_structured_nexus_handoff_envelope_and_markdown(self) -> None:
        h = build_nexus_handoff(
            from_agent="testing-reality-checker",
            from_division="testing",
            to_agent="engineering-senior-developer",
            to_division="engineering",
            phase="Phase 4 -> Phase 3 Retry",
            verdict="NEEDS_WORK",
            attempt=1,
            summary="Eksik birim testi ve TODO yer tutucusu tespit edildi.",
            acceptance_criteria=["NAMUR NE43 <3.6mA tel kopması yakalanmalı"],
            blocking_issues=["Fonksiyon gövdesi TODO içeriyor"],
        )
        md = render_handoff_markdown(h)
        self.assertTrue(h["handoff_id"].startswith("nxs-"))
        self.assertIn("# NEXUS QA Verdict: NEEDS_WORK", md)
        self.assertIn("Düzeltilmesi Zorunlu Bulgular", md)
        self.assertIn("NAMUR NE43", md)


class _FakeNexusGateway:
    """Simulates a Dev <-> Reality Checker revision loop where Attempt 1 fails QA and Attempt 2 passes."""

    def __init__(self) -> None:
        self.dev_calls = 0
        self.prompts_seen: list[str] = []

    async def invoke(self, plugin_id: str, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if (plugin_id, action) == ("cloud_providers", "catalog"):
            return {"providers": []}
        if (plugin_id, action) == ("ollama", "models"):
            return {"models": [{"name": "qwen2.5-coder:7b"}]}
        if (plugin_id, action) == ("ollama", "chat"):
            sys_p = payload.get("system_prompt", "")
            msg = payload.get("message", "")
            self.prompts_seen.append(msg)
            if "security-architect" in sys_p or "project-manager-senior" in sys_p:
                text = "- Parametreli SQL sorgusu kullanılmalı\n- Birim testleri eklenmeli"
            elif "security-ai-generated-code-auditor" in sys_p or "engineering-backend-architect" in sys_p:
                text = "Mimari: SQLite `?` yer tutucusu ve kiracı `owner_user_id` filtresi zorunlu."
            elif "security-appsec-engineer" in sys_p or "engineering-senior-developer" in sys_p:
                self.dev_calls += 1
                if self.dev_calls == 1:
                    # Attempt 1 intentionally ships an unsafe f-string SQL bug!
                    text = (
                        "```python\n"
                        "def get_orders(conn, tenant_id):\n"
                        '    return conn.execute(f"SELECT id FROM orders WHERE owner_user_id = \'{tenant_id}\'").fetchall()\n'
                        "```"
                    )
                else:
                    # Attempt 2 fixes the CWE-89 issue and adds unittest after receiving NEEDS_WORK handoff!
                    text = (
                        "```python\n"
                        "import sqlite3\nimport unittest\n\n"
                        "def get_orders(conn: sqlite3.Connection, tenant_id: str) -> list[tuple[int]]:\n"
                        '    return conn.execute("SELECT id FROM orders WHERE owner_user_id = ?", (tenant_id,)).fetchall()\n\n'
                        "class TestOrders(unittest.TestCase):\n"
                        "    def test_parameterized_tenant_filter(self) -> None:\n"
                        "        conn = sqlite3.connect(':memory:')\n"
                        "        conn.execute('CREATE TABLE orders (id INTEGER, owner_user_id TEXT)')\n"
                        "        conn.execute('INSERT INTO orders VALUES (1, ?)', ('u1',))\n"
                        "        self.assertEqual(get_orders(conn, 'u1'), [(1,)])\n"
                        "```"
                    )
            elif "testing-reality-checker" in sys_p:
                text = (
                    "VERDICT: NEEDS_WORK\n- [!] Parametresiz f-string SQL kullanılmış."
                    if self.dev_calls == 1
                    else "Parametreli sorgu ve birim testi doğrulandı. VERDICT: PASS"
                )
            else:
                text = "Nihai doğrulanmış CWE-89 yaması ve birim testi hazır."
            return {"model": "qwen2.5-coder:7b", "done": True, "done_reason": "stop", "message": {"content": text}}
        raise AssertionError(f"Unexpected call: {plugin_id}.{action}")


class NexusPipelineAndIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_nexus_run_executes_dev_reality_checker_retry_loop_until_pass(self) -> None:
        gw = _FakeNexusGateway()
        plugin = MultiAgentPlugin(gw)  # type: ignore[arg-type]

        rosters_res = await plugin.invoke("rosters", {})
        self.assertEqual(len(rosters_res["rosters"]), len(NEXUS_ROSTERS))

        with self.assertRaises(MultiAgentApprovalRequired):
            await plugin.invoke("nexus_run", {"request": "Denetle"})

        res = await plugin.invoke(
            "nexus_run",
            {
                "approved": True,
                "request": "Kiracı izolasyonlu sipariş sorgusunu güvenli hale getir.",
                "roster": "ai_code_security_audit",
                "max_revisions": 2,
                "require_code": True,
            },
        )
        self.assertEqual(res["status"], "completed")
        self.assertEqual(res["roster"], "ai_code_security_audit")
        self.assertEqual(res["qa_attempts"], 2)
        self.assertEqual(res["qa_iterations"][0]["verdict"], "NEEDS_WORK")
        self.assertEqual(res["qa_iterations"][0]["cwe_findings"][0]["cwe"], "CWE-89")
        self.assertEqual(res["qa_iterations"][1]["verdict"], "PASS")
        self.assertEqual(res["reality_check"]["verdict"], "PASS")
        self.assertGreaterEqual(res["handoff_count"], 4)
        # Verify developer received the structured NEXUS QA Verdict: NEEDS_WORK handoff on Attempt 2
        self.assertTrue(any("# NEXUS QA Verdict: NEEDS_WORK" in p for p in gw.prompts_seen))

    def test_nexus_run_strict_action_contract_validation(self) -> None:
        validate_action_payload(
            "multi_agent",
            "nexus_run",
            {"approved": True, "request": "Build MVP", "roster": "startup_mvp", "max_revisions": 2, "require_code": True},
        )
        with pytest.raises(PluginPayloadError):
            validate_action_payload(
                "multi_agent",
                "nexus_run",
                {"approved": True, "request": "Build MVP", "unknown_field": 123},
            )

    async def test_agent_harness_nexus_quality_loop_and_venture_factory_readiness(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vf = VentureFactoryPlugin(ventures_dir=root / "ventures")
            gw = PluginGateway()
            gw.register(vf)
            harness = AgentHarnessPlugin(gw, database_path=root / "harness.db")
            gw.register(harness)

            await vf.invoke(
                "create_venture",
                {
                    "approved": True,
                    "name": "scada_calc",
                    "title": "SCADA 4-20mA Pro",
                    "description": "Endüstriyel NAMUR NE43 çevrim hesaplayıcı ve Modbus tanılama aracı.",
                    "price_try": 720.0,
                    "plan": "annual",
                },
            )
            await vf.invoke("package_venture", {"name": "scada_calc"})

            orch = await harness.invoke(
                "orchestrate",
                {
                    "pattern": "nexus_quality_loop",
                    "goal": "Denetle: scada_calc lansman hazırlığı",
                    "tasks": [
                        {"plugin_id": "venture_factory", "action": "nexus_readiness", "payload": {"name": "scada_calc"}},
                    ],
                },
            )
            self.assertEqual(orch["status"], "completed")
            self.assertEqual(orch["pattern"], "nexus_quality_loop")
            self.assertEqual(len(orch["nexus_handoffs"]), 1)
            self.assertEqual(orch["reality_check_gate"]["verdict"], "PASS")

            readiness = await vf.invoke("nexus_readiness", {"name": "scada_calc"})
            self.assertEqual(readiness["launch_verdict"], "PASS")
            self.assertEqual(readiness["readiness_score"], 100.0)
            self.assertEqual(len(readiness["pricing_strategy"]["tiers"]), 3)


if __name__ == "__main__":
    unittest.main()
