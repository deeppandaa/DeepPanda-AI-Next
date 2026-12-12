"""Tests for LinkedIn 2026 Software/Platform/Cloud/Postgres engineering tools."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.live_model_arena import (
    LiveModelArena,
    choose_model_for_question,
    classify_question_domain,
)
from app.main import create_app
from app.plugins.agentic_core import classify_action_risk
from app.sovereign_cortex import detect_sovereign_readonly_tool


class LinkedInSweToolsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.gateway = create_app().state.plugin_gateway

    def test_postgres_ddl_and_query_auditor_catches_locks_float_and_fk_indexes(self) -> None:
        bad_sql = """
        CREATE TABLE orders (
            id BIGSERIAL PRIMARY KEY,
            customer_id BIGINT REFERENCES customers(id),
            total_amount FLOAT NOT NULL
        );
        CREATE INDEX idx_orders_created ON orders(created_at);
        SELECT * FROM orders WHERE note ILIKE '%urgent%' OFFSET 500;
        """
        res = asyncio.run(
            self.gateway.invoke("database", "audit_postgres_ddl_and_queries", {"sql": bad_sql})
        )
        rules = {f["rule"] for f in res["findings"]}
        self.assertIn("PG-QUERY-01-SELECT-STAR", rules)
        self.assertIn("PG-LOCK-02-INDEX-CONCURRENTLY", rules)
        self.assertIn("PG-PRECISION-03-FLOAT-MONEY", rules)
        self.assertIn("PG-PAGINATION-04-DEEP-OFFSET", rules)
        self.assertIn("PG-SCAN-05-LEADING-WILDCARD", rules)
        self.assertIn("PG-FK-06-MISSING-INDEX", rules)
        self.assertTrue(
            any("CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_orders_customer_id" in d for d in res["recommended_ddl"])
        )

    def test_cloud_iac_and_serverless_auditor_and_blueprints(self) -> None:
        bad_tf = '''
        resource "aws_s3_bucket" "b" { acl = "public-read" }
        resource "aws_iam_policy" "p" { policy = "{\\"Action\\": \\"*\\", \\"Resource\\": \\"*\\"}" }
        resource "aws_lambda_function" "fn" { handler = "index.handler" }
        '''
        audit = asyncio.run(
            self.gateway.invoke("iac_shield", "audit_cloud_iac_and_serverless", {"kind": "terraform", "content": bad_tf})
        )
        self.assertFalse(audit["passed"])
        rules = {f["rule"] for f in audit["findings"]}
        self.assertIn("CLOUD-IAM-01-WILDCARD", rules)
        self.assertIn("CLOUD-NET-02-PUBLIC-EXPOSURE", rules)
        self.assertIn("CLOUD-CRYPTO-03-ENCRYPTION", rules)
        self.assertIn("SERVERLESS-04-MISSING-DLQ", rules)

        for target in ("aws_serverless_cdk", "terraform_k8s_eks", "ansible_k8s_hardening"):
            bp = asyncio.run(
                self.gateway.invoke("iac_shield", "generate_cloud_iac_blueprint", {"target": target, "service_name": "billing"})
            )
            self.assertEqual(bp["target"], target)
            self.assertGreater(len(bp["content"]), 60)

    def test_event_driven_topology_and_observability_bundle(self) -> None:
        for broker in ("kafka", "sqs_eventbridge", "rabbitmq"):
            topo = asyncio.run(
                self.gateway.invoke(
                    "chaos_resilience",
                    "design_event_driven_topology",
                    {"broker": broker, "domain": "payments", "partitions": 16},
                )
            )
            self.assertEqual(topo["broker"], broker)
            self.assertIn("payments_outbox", topo["outbox_ddl"])
            self.assertEqual(topo["retry_and_dlq"]["dlq_topic_or_queue"], "payments.events.dlq")

        obs = asyncio.run(
            self.gateway.invoke(
                "chaos_resilience",
                "generate_observability_bundle",
                {"service_name": "checkout-api", "p95_budget_ms": 250},
            )
        )
        self.assertIn("HighP95Latency_checkout_api", obs["prometheus_alert_rules_yaml"])
        self.assertEqual(len(obs["grafana_dashboard_json"]["panels"]), 3)
        self.assertIn("trace_id", obs["otel_structured_logging"]["structured_json_fields"])

    def test_multi_stack_service_scaffold_and_routing_awareness(self) -> None:
        for stack in ("python_fastapi", "typescript_node", "go_nethttp", "csharp_aspnet", "java21_spring"):
            res = asyncio.run(
                self.gateway.invoke("api_forge", "generate_service_scaffold", {"stack": stack, "service_name": "orders"})
            )
            self.assertEqual(res["stack"], stack)
            self.assertIn("/health", res["code"])

        self.assertEqual(classify_question_domain("Go ve PostgreSQL ile Kafka outbox tasarla"), "code")
        self.assertEqual(classify_question_domain("AWS CDK Lambda DynamoDB SQS mimarisi"), "code")
        self.assertEqual(classify_action_risk("iac_shield", "generate_cloud_iac_blueprint")["risk_tier"], "draft")
        self.assertEqual(classify_action_risk("chaos_resilience", "design_event_driven_topology")["risk_tier"], "draft")
        self.assertEqual(
            detect_sovereign_readonly_tool("kafka outbox dlq olay güdümlü mimari çıkar")[:2],
            ("chaos_resilience", "design_event_driven_topology"),
        )

    def test_complex_swe_routing_skips_tiny_sub_3b_models_when_heavier_available(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            arena = LiveModelArena(path=Path(tmpdir) / "scores.json")
            arena.record("qwen2.5-coder:1.5b", "code", 0.3, 1.0)
            arena.record("qwen2.5-coder:14b", "code", 2.2, 1.0)

            class FakeRouting:
                @staticmethod
                def _installed_chat_models(cat):
                    return ["qwen2.5-coder:1.5b", "qwen2.5-coder:14b"]

                @staticmethod
                def _area_priorities(area, rep):
                    return ["qwen2.5-coder:1.5b", "qwen2.5-coder:14b"]

                @staticmethod
                def report():
                    return {}

                @staticmethod
                def _fits_vram_budget(m, cat):
                    return True

            with patch("app.live_model_arena.get_live_arena", return_value=arena):
                picked = choose_model_for_question(
                    "Go ve PostgreSQL ile Kafka outbox + AWS CDK mimarisi tasarla",
                    FakeRouting(),
                    {"models": [{"name": "qwen2.5-coder:1.5b"}, {"name": "qwen2.5-coder:14b"}]},
                )
        assert picked is not None
        self.assertEqual(picked["domain"], "code")
        self.assertEqual(picked["model"], "qwen2.5-coder:14b")


if __name__ == "__main__":
    unittest.main()
