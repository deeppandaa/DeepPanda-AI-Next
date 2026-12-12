"""Offline Dockerfile, Docker Compose, Kubernetes & GitHub Actions CIS / SLSA Hardening Auditor (`iac_shield`)."""

from __future__ import annotations

import hashlib
import logging
import re
import uuid
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

import yaml
from app.data_paths import resolve_ai_data_dir
from app.plugins.contracts import PluginManifest
from app.plugins.worker_lifecycle import run_thread

logger = logging.getLogger(__name__)


class IacShieldApprovalRequired(Exception):
    pass


class IacShieldValidationError(Exception):
    pass


_GHA_UNTRUSTED_EXPR_RE = re.compile(
    r"\$\{\{\s*github\.event\.(?:issue\.title|issue\.body|pull_request\.title|pull_request\.body|pull_request\.head\.ref|comment\.body|commits\[)"
)


class IacShieldPlugin:
    manifest = PluginManifest(
        plugin_id="iac_shield",
        display_name="IaC Güvenlik Kalkanı (Dockerfile, Compose, K8s & GitHub Actions CIS/SLSA)",
        description=(
            "Çevrimdışı CIS Docker Benchmark, Kubernetes Restricted Pod Security ve GitHub Actions SLSA "
            "komut enjeksiyonu denetçisi; tek tıkla sıkılaştırılmış (non-root, read_only, cap_drop) IaC üreticisi."
        ),
        actions=(
            "status",
            "audit_dockerfile",
            "audit_compose_or_k8s",
            "audit_github_workflow",
            "generate_hardened_iac",
            "audit_cloud_iac_and_serverless",
            "generate_cloud_iac_blueprint",
        ),
    )

    def __init__(self, data_dir: Path | None = None) -> None:
        self._data_dir = Path(data_dir) if data_dir is not None else resolve_ai_data_dir()

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action == "status":
            return {
                "plugin": "iac_shield",
                "benchmarks": ["CIS_Docker_v1.6", "K8s_Pod_Security_Restricted", "GitHub_Actions_SLSA_L3"],
                "supported_stacks": ["python_fastapi", "nodejs_service", "go_static_binary"],
            }

        if action == "audit_dockerfile":
            return await run_thread(partial(self._audit_dockerfile_sync, payload), logger)

        if action == "audit_compose_or_k8s":
            return await run_thread(partial(self._audit_compose_k8s_sync, payload), logger)

        if action == "audit_github_workflow":
            return await run_thread(partial(self._audit_gha_sync, payload), logger)

        if action == "generate_hardened_iac":
            if bool(payload.get("save_bundle", False)) and payload.get("approved") is not True:
                raise IacShieldApprovalRequired("Sıkılaştırılmış IaC paketini diske yazmak için approved=true gereklidir.")
            return await run_thread(partial(self._generate_hardened_sync, payload), logger)

        if action == "audit_cloud_iac_and_serverless":
            return await run_thread(partial(self._audit_cloud_iac_sync, payload), logger)

        if action == "generate_cloud_iac_blueprint":
            return await run_thread(partial(self._generate_cloud_iac_sync, payload), logger)

        raise ValueError(f"Unsupported iac_shield action: {action}")

    def _audit_dockerfile_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        text = str(payload.get("dockerfile_content") or "")
        if not text.strip():
            raise IacShieldValidationError("dockerfile_content boş olamaz.")

        findings: list[dict[str, Any]] = []
        has_user = False
        has_healthcheck = False
        last_user = "root"

        for lineno, raw_line in enumerate(text.splitlines(), 1):
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            upper = line.upper()
            if upper.startswith("FROM "):
                img = line.split()[1]
                if ":latest" in img.lower() or (":" not in img and "@" not in img and img.lower() != "scratch"):
                    findings.append(
                        {
                            "rule": "CIS-DOCKER-4.1-TAG",
                            "severity": "medium",
                            "line": lineno,
                            "message": f"Sabitlenmemiş taban imaj (`{img}`); tam sürüm veya `@sha256:` özeti kullanın.",
                        }
                    )
            elif upper.startswith("USER "):
                has_user = True
                last_user = line.split(None, 1)[1].strip()
            elif upper.startswith("HEALTHCHECK "):
                has_healthcheck = True
            elif upper.startswith("ADD ") and ("http://" in line.lower() or "https://" in line.lower()):
                findings.append(
                    {
                        "rule": "CIS-DOCKER-4.9-ADD",
                        "severity": "high",
                        "line": lineno,
                        "message": "Uzak URL ile `ADD` kullanımı doğrulamasız dosya çeker; `curl --fail` + `sha256sum -c` kullanın.",
                    }
                )
            elif upper.startswith("RUN ") and re.search(r"(?:curl|wget)\b.*\|\s*(?:sh|bash)\b", line, re.IGNORECASE):
                findings.append(
                    {
                        "rule": "SLSA-PIPE-SHELL",
                        "severity": "critical",
                        "line": lineno,
                        "message": "Doğrulanmamış `curl/wget | sh` uzaktan kabuk çalıştırma zinciri tespit edildi!",
                    }
                )
            elif upper.startswith(("ENV ", "ARG ")) and re.search(r"(?i)\b(PASSWORD|SECRET|API_KEY|PRIVATE_KEY|TOKEN)\s*=", line):
                findings.append(
                    {
                        "rule": "CIS-DOCKER-4.10-SECRET",
                        "severity": "critical",
                        "line": lineno,
                        "message": "`ENV`/`ARG` katmanında gizli anahtar tanımı imaj geçmişinde kalıcı olarak sızar!",
                    }
                )

        if not has_user or last_user in {"root", "0", "0:0"}:
            findings.append(
                {
                    "rule": "CIS-DOCKER-4.1-USER",
                    "severity": "high",
                    "line": 1,
                    "message": "Konteyner `root` kullanıcısıyla çalışıyor; `USER 10001:10001` tanımlayın.",
                }
            )
        if not has_healthcheck:
            findings.append(
                {
                    "rule": "CIS-DOCKER-4.6-HEALTHCHECK",
                    "severity": "low",
                    "line": 1,
                    "message": "`HEALTHCHECK` yönergesi tanımlanmamış.",
                }
            )

        crit = sum(1 for f in findings if f["severity"] == "critical")
        high = sum(1 for f in findings if f["severity"] == "high")
        med = sum(1 for f in findings if f["severity"] == "medium")
        score = max(0, 100 - crit * 35 - high * 20 - med * 10 - (len(findings) - crit - high - med) * 4)
        return {
            "hardening_score": score,
            "cis_passed": crit == 0 and high == 0,
            "findings": findings,
        }

    def _audit_compose_k8s_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        raw_yaml = str(payload.get("manifest_yaml") or "")
        if not raw_yaml.strip():
            raise IacShieldValidationError("manifest_yaml boş olamaz.")
        try:
            docs = [d for d in yaml.safe_load_all(raw_yaml) if isinstance(d, dict)]
        except yaml.YAMLError as exc:
            raise IacShieldValidationError(f"Geçersiz YAML formatı: {exc}") from exc
        if not docs:
            raise IacShieldValidationError("YAML içinde geçerli bir manifest nesnesi bulunamadı.")

        findings: list[dict[str, Any]] = []
        for doc in docs:
            # Docker Compose check
            services = doc.get("services")
            if isinstance(services, dict):
                for svc_name, svc in services.items():
                    if not isinstance(svc, dict):
                        continue
                    if svc.get("privileged") is True:
                        findings.append(
                            {
                                "rule": "CIS-COMPOSE-PRIVILEGED",
                                "severity": "critical",
                                "target": f"service:{svc_name}",
                                "message": "`privileged: true` tüm host çekirdek yetkilerini konteynere açar!",
                            }
                        )
                    if svc.get("network_mode") == "host":
                        findings.append(
                            {
                                "rule": "CIS-COMPOSE-HOSTNET",
                                "severity": "high",
                                "target": f"service:{svc_name}",
                                "message": "`network_mode: host` konteyner ağ izolasyonunu devre dışı bırakır.",
                            }
                        )
                    if svc.get("read_only") is not True:
                        findings.append(
                            {
                                "rule": "CIS-COMPOSE-READONLY",
                                "severity": "medium",
                                "target": f"service:{svc_name}",
                                "message": "`read_only: true` kök dosya sistemi koruması etkin değil.",
                            }
                        )
                    cap_drop = [str(c).upper() for c in (svc.get("cap_drop") or [])]
                    if "ALL" not in cap_drop:
                        findings.append(
                            {
                                "rule": "CIS-COMPOSE-CAPDROP",
                                "severity": "medium",
                                "target": f"service:{svc_name}",
                                "message": "`cap_drop: [ALL]` Linux yetenek kısıtlaması eksik.",
                            }
                        )
                    for port_entry in svc.get("ports") or []:
                        p_str = str(port_entry)
                        if not p_str.startswith("127.0.0.1:") and ":" in p_str:
                            findings.append(
                                {
                                    "rule": "DP-LOOPBACK-PORT",
                                    "severity": "high",
                                    "target": f"service:{svc_name} ({p_str})",
                                    "message": "Port dış ağ arayüzlerine (`0.0.0.0`) açık; `127.0.0.1:HOST:CONTAINER` ile sınırlayın.",
                                }
                            )

            # Kubernetes Pod / Deployment check
            kind = str(doc.get("kind") or "")
            if kind in {"Pod", "Deployment", "StatefulSet", "DaemonSet"}:
                spec = doc.get("spec") or {}
                if kind != "Pod":
                    spec = ((spec.get("template") or {}).get("spec")) or {}
                for c in (spec.get("containers") or []):
                    if not isinstance(c, dict):
                        continue
                    c_name = str(c.get("name") or "container")
                    sc = c.get("securityContext") or {}
                    if sc.get("allowPrivilegeEscalation") is not False or sc.get("runAsNonRoot") is not True:
                        findings.append(
                            {
                                "rule": "K8S-PSS-RESTRICTED",
                                "severity": "high",
                                "target": f"{kind}:{c_name}",
                                "message": "`runAsNonRoot: true` ve `allowPrivilegeEscalation: false` zorunludur.",
                            }
                        )

        crit = sum(1 for f in findings if f["severity"] == "critical")
        high = sum(1 for f in findings if f["severity"] == "high")
        med = sum(1 for f in findings if f["severity"] == "medium")
        score = max(0, 100 - crit * 35 - high * 20 - med * 10)
        return {
            "hardening_score": score,
            "passed": crit == 0 and high == 0,
            "findings": findings,
        }

    def _audit_gha_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        raw_wf = str(payload.get("workflow_yaml") or "")
        if not raw_wf.strip():
            raise IacShieldValidationError("workflow_yaml boş olamaz.")
        try:
            wf = yaml.safe_load(raw_wf)
        except yaml.YAMLError as exc:
            raise IacShieldValidationError(f"Geçersiz GitHub Actions YAML formatı: {exc}") from exc
        if not isinstance(wf, dict):
            raise IacShieldValidationError("Workflow kök nesnesi sözlük olmalıdır.")

        findings: list[dict[str, Any]] = []
        triggers = wf.get("on") or wf.get(True) or {}
        if isinstance(triggers, dict) and "pull_request_target" in triggers:
            findings.append(
                {
                    "rule": "SLSA-GHA-PR-TARGET",
                    "severity": "high",
                    "location": "on.pull_request_target",
                    "message": "`pull_request_target` çatal (fork) PR'larda depo sırlarına erişebilir; PR head checkout yapılmadığından emin olun.",
                }
            )
        if "permissions" not in wf:
            findings.append(
                {
                    "rule": "SLSA-GHA-PERMISSIONS",
                    "severity": "medium",
                    "location": "root",
                    "message": "En az yetki için üst düzey `permissions: { contents: read }` bloğu eksik.",
                }
            )

        for lineno, line in enumerate(raw_wf.splitlines(), 1):
            if _GHA_UNTRUSTED_EXPR_RE.search(line):
                findings.append(
                    {
                        "rule": "SLSA-GHA-SCRIPT-INJECTION",
                        "severity": "critical",
                        "location": f"line:{lineno}",
                        "message": "Güvenilmeyen PR/Issue metninin `${{ github.event... }}` ile doğrudan kabuğa gömülmesi komut enjeksiyonuna yol açar! `env:` üzerinden aktarın.",
                    }
                )

        crit = sum(1 for f in findings if f["severity"] == "critical")
        high = sum(1 for f in findings if f["severity"] == "high")
        score = max(0, 100 - crit * 40 - high * 20 - (len(findings) - crit - high) * 10)
        return {
            "slsa_score": score,
            "safe": crit == 0 and high == 0,
            "findings": findings,
        }

    def _generate_hardened_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        stack = str(payload.get("stack") or "python_fastapi").strip().lower()
        port = min(max(int(payload.get("service_port") or 8080), 1024), 65535)
        svc_name = re.sub(r"[^a-z0-9_-]+", "-", str(payload.get("service_name") or "sovereign-api").lower()).strip("-") or "sovereign-api"

        if stack == "nodejs_service":
            dockerfile = (
                "FROM node:22.12-bookworm-slim\n"
                "WORKDIR /app\n"
                "RUN groupadd -g 10001 appgrp && useradd -u 10001 -g appgrp -s /usr/sbin/nologin -M appusr\n"
                "COPY package*.json ./\n"
                "RUN npm ci --omit=dev --ignore-scripts\n"
                "COPY --chown=10001:10001 . .\n"
                "USER 10001:10001\n"
                f"EXPOSE {port}\n"
                f'HEALTHCHECK --interval=30s --timeout=4s CMD node -e "fetch(\'http://127.0.0.1:{port}/health\').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"\n'
                'CMD ["node", "server.js"]\n'
            )
        else:
            dockerfile = (
                "FROM python:3.12.10-slim-bookworm\n"
                "ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1\n"
                "WORKDIR /app\n"
                "RUN groupadd -g 10001 appgrp && useradd -u 10001 -g appgrp -s /usr/sbin/nologin -M appusr\n"
                "COPY requirements.txt ./\n"
                "RUN pip install --no-cache-dir -r requirements.txt\n"
                "COPY --chown=10001:10001 . .\n"
                "USER 10001:10001\n"
                f"EXPOSE {port}\n"
                f'HEALTHCHECK --interval=30s --timeout=4s CMD python -c "import urllib.request; urllib.request.urlopen(\'http://127.0.0.1:{port}/health\', timeout=3)"\n'
                f'CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "{port}"]\n'
            )

        compose = (
            "services:\n"
            f"  {svc_name}:\n"
            "    build:\n"
            "      context: .\n"
            "    read_only: true\n"
            "    tmpfs:\n"
            "      - /tmp:size=64m,noexec,nosuid,nodev\n"
            "    cap_drop:\n"
            "      - ALL\n"
            "    security_opt:\n"
            "      - no-new-privileges:true\n"
            "    ports:\n"
            f'      - "127.0.0.1:{port}:{port}"\n'
            "    restart: unless-stopped\n"
        )

        saved_dir = ""
        if bool(payload.get("save_bundle", False)):
            bid = f"iac-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:6]}"
            out = (self._data_dir / "iac-shield" / bid).resolve()
            out.mkdir(parents=True, exist_ok=True)
            (out / "Dockerfile").write_text(dockerfile, encoding="utf-8")
            (out / "docker-compose.hardened.yml").write_text(compose, encoding="utf-8")
            saved_dir = str(out)

        return {
            "stack": stack,
            "service_name": svc_name,
            "dockerfile": dockerfile,
            "docker_compose_yml": compose,
            "dockerfile_sha256": hashlib.sha256(dockerfile.encode("utf-8")).hexdigest(),
            "saved_bundle_dir": saved_dir,
        }

    def _audit_cloud_iac_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Audit Terraform/OpenTofu, AWS CDK/CloudFormation serverless, or Ansible IaC specs."""
        kind = str(payload.get("kind") or "terraform").strip().lower()
        content = str(payload.get("content") or payload.get("iac_content") or "")
        if not content.strip() or len(content) > 120_000:
            raise IacShieldValidationError("content alanı 1 ile 120000 karakter arasında olmalıdır.")

        findings: list[dict[str, str]] = []
        low = content.lower()

        if re.search(r'(?:\\?["\'])\*(?:\\?["\'])', content) and any(
            k in low for k in ("iam", "action", "resource", "policy")
        ):
            findings.append({
                "rule": "CLOUD-IAM-01-WILDCARD",
                "severity": "critical",
                "detail": "IAM politikasında joker ('*') Action veya Resource bulundu; en az ayrıcalık ilkesiyle daraltın.",
            })
        if re.search(r"\bpublic-read(?:-write)?\b|0\.0\.0\.0/0", low) and "ingress" in low or "public-read" in low:
            findings.append({
                "rule": "CLOUD-NET-02-PUBLIC-EXPOSURE",
                "severity": "high",
                "detail": "S3 public-read ACL veya 0.0.0.0/0 genel erişim riski tespit edildi.",
            })
        if any(k in low for k in ("aws_s3_bucket", "aws_dynamodb_table", "aws_sqs_queue")) and not any(
            enc in low for enc in ("kms", "server_side_encryption", "sse", "encrypted")
        ):
            findings.append({
                "rule": "CLOUD-CRYPTO-03-ENCRYPTION",
                "severity": "high",
                "detail": "Depolama/kuyruk kaynağında (S3/DynamoDB/SQS) KMS veya SSE şifreleme yapılandırması eksik.",
            })
        if "aws_lambda" in low or "lambda.function" in low:
            if "dead_letter" not in low and "dlq" not in low:
                findings.append({
                    "rule": "SERVERLESS-04-MISSING-DLQ",
                    "severity": "medium",
                    "detail": "AWS Lambda fonksiyonu için asenkron hata yakalama (DLQ / SQS) tanımlanmamış.",
                })
            if "timeout" not in low:
                findings.append({
                    "rule": "SERVERLESS-05-TIMEOUT-UNSET",
                    "severity": "low",
                    "detail": "Lambda timeout ve reserved concurrency sınırlarını açıkça belirleyin.",
                })
        if kind == "ansible":
            if re.search(r"state:\s*latest", low):
                findings.append({
                    "rule": "ANSIBLE-06-UNPINNED-LATEST",
                    "severity": "medium",
                    "detail": "Ansible paketlerinde 'state: latest' sürüm kaymasına yol açar; sabit sürüm kullanın.",
                })
            if any(sec in low for sec in ("password:", "token:", "secret:")) and "no_log:" not in low:
                findings.append({
                    "rule": "ANSIBLE-07-MISSING-NOLOG",
                    "severity": "high",
                    "detail": "Hassas görevlerde 'no_log: true' eksik; parola/gizli anahtar konsola sızabilir.",
                })
        if re.search(r"(?:aws_secret_access_key|akia[0-9a-z]{16}|password\s*[:=]\s*['\"][^${\n]{4,})", content, re.IGNORECASE):
            findings.append({
                "rule": "CLOUD-SEC-08-HARDCODED-SECRET",
                "severity": "critical",
                "detail": "IaC tanımı içinde düz metin gizli anahtar/parola tespit edildi; Secrets Manager/SSM kullanın.",
            })

        weights = {"critical": 30, "high": 18, "medium": 10, "low": 4}
        penalty = sum(weights.get(f["severity"], 5) for f in findings)
        return {
            "kind": kind,
            "score": max(0, 100 - penalty),
            "passed": not any(f["severity"] in {"critical", "high"} for f in findings),
            "findings": findings,
        }

    def _generate_cloud_iac_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Generate hardened AWS Serverless CDK (TypeScript), Terraform EKS/PG, or Ansible K8s blueprints."""
        target = str(payload.get("target") or "aws_serverless_cdk").strip().lower()
        svc = re.sub(r"[^a-z0-9_-]+", "-", str(payload.get("service_name") or "deeppanda-svc").lower()).strip("-") or "deeppanda-svc"

        if target == "aws_serverless_cdk":
            code = (
                "import * as cdk from 'aws-cdk-lib';\n"
                "import * as apigw from 'aws-cdk-lib/aws-apigateway';\n"
                "import * as dynamodb from 'aws-cdk-lib/aws-dynamodb';\n"
                "import * as lambda from 'aws-cdk-lib/aws-lambda';\n"
                "import * as sqs from 'aws-cdk-lib/aws-sqs';\n\n"
                f"// Hardened AWS Serverless Stack for {svc} (API Gateway + Lambda + SQS/DLQ + DynamoDB)\n"
                "export class ServiceStack extends cdk.Stack {\n"
                "  constructor(scope: cdk.App, id: string, props?: cdk.StackProps) {\n"
                "    super(scope, id, props);\n"
                "    const dlq = new sqs.Queue(this, 'DeadLetterQueue', { encryption: sqs.QueueEncryption.KMS_MANAGED, retentionPeriod: cdk.Duration.days(14) });\n"
                "    const queue = new sqs.Queue(this, 'EventsQueue', { encryption: sqs.QueueEncryption.KMS_MANAGED, deadLetterQueue: { queue: dlq, maxReceiveCount: 3 } });\n"
                "    const table = new dynamodb.Table(this, 'StateTable', { partitionKey: { name: 'pk', type: dynamodb.AttributeType.STRING }, billingMode: dynamodb.BillingMode.PAY_PER_REQUEST, pointInTimeRecovery: true, encryption: dynamodb.TableEncryption.AWS_MANAGED });\n"
                "    const fn = new lambda.Function(this, 'ApiHandler', { runtime: lambda.Runtime.NODEJS_22_X, handler: 'index.handler', code: lambda.Code.fromAsset('dist'), timeout: cdk.Duration.seconds(15), reservedConcurrentExecutions: 50, environment: { TABLE_NAME: table.tableName, QUEUE_URL: queue.queueUrl } });\n"
                "    table.grantReadWriteData(fn);\n"
                "    queue.grantSendMessages(fn);\n"
                "    new apigw.LambdaRestApi(this, 'HttpApi', { handler: fn, defaultCorsPreflightOptions: { allowOrigins: ['https://app.example.com'] } });\n"
                "  }\n"
                "}\n"
            )
            ext = "ts"
        elif target == "ansible_k8s_hardening":
            code = (
                "---\n"
                f"- name: Harden Kubernetes Linux Node ({svc})\n"
                "  hosts: k8s_nodes\n"
                "  become: true\n"
                "  tasks:\n"
                "    - name: Disable swap for kubelet determinism\n"
                "      ansible.builtin.command: swapoff -a\n"
                "      changed_when: false\n"
                "    - name: Enforce strict kernel network and TLS posture\n"
                "      ansible.posix.sysctl:\n"
                "        name: '{{ item.key }}'\n"
                "        value: '{{ item.value }}'\n"
                "        sysctl_set: true\n"
                "      loop:\n"
                "        - { key: 'net.ipv4.ip_forward', value: '1' }\n"
                "        - { key: 'net.ipv4.conf.all.rp_filter', value: '1' }\n"
            )
            ext = "yml"
        elif target == "terraform_k8s_eks":
            code = (
                'terraform {\n  required_version = ">= 1.8.0"\n}\n\n'
                f'resource "aws_s3_bucket" "{svc.replace("-", "_")}_artifacts" {{\n'
                f'  bucket = "{svc}-artifacts"\n}}\n\n'
                f'resource "aws_s3_bucket_server_side_encryption_configuration" "sse" {{\n'
                f'  bucket = aws_s3_bucket.{svc.replace("-", "_")}_artifacts.id\n'
                '  rule {\n    apply_server_side_encryption_by_default { sse_algorithm = "AES256" }\n  }\n}\n'
            )
            ext = "tf"
        else:
            raise IacShieldValidationError("target 'aws_serverless_cdk', 'terraform_k8s_eks' veya 'ansible_k8s_hardening' olmalıdır.")

        return {
            "target": target,
            "service_name": svc,
            "filename": f"{svc}_{target}.{ext}",
            "content": code,
            "sha256": hashlib.sha256(code.encode("utf-8")).hexdigest(),
        }
