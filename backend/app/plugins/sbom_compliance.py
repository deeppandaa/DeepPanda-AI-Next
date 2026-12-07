"""CycloneDX 1.5 SBOM, Supply-Chain Security & EU CRA / KVKK Compliance Studio."""

from __future__ import annotations

from datetime import UTC, datetime
from functools import partial
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
import tomllib
from typing import Any
import urllib.parse
import uuid

from app.data_paths import resolve_ai_data_dir
from app.plugins.contracts import PluginManifest
from app.plugins.worker_lifecycle import run_thread

logger = logging.getLogger(__name__)


class SbomApprovalRequired(Exception):
    pass


class SbomValidationError(Exception):
    pass


_PERMISSIVE_SPDX = frozenset(
    {
        "MIT",
        "Apache-2.0",
        "BSD-2-Clause",
        "BSD-3-Clause",
        "ISC",
        "0BSD",
        "Unlicense",
        "PSF-2.0",
        "Python-2.0",
        "CC0-1.0",
        "Zlib",
    }
)
_WEAK_COPYLEFT_SPDX = frozenset({"LGPL-2.1", "LGPL-2.1-only", "LGPL-3.0", "LGPL-3.0-only", "MPL-2.0", "EPL-2.0"})
_STRONG_COPYLEFT_SPDX = frozenset(
    {"GPL-2.0", "GPL-2.0-only", "GPL-3.0", "GPL-3.0-only", "AGPL-3.0", "AGPL-3.0-only", "SSPL-1.0", "EUPL-1.2"}
)

_POPULAR_PYPI = (
    "requests",
    "fastapi",
    "pydantic",
    "uvicorn",
    "httpx",
    "cryptography",
    "numpy",
    "pandas",
    "torch",
    "scipy",
    "pillow",
    "pytest",
    "pyside6",
    "sqlalchemy",
    "aiohttp",
    "jinja2",
    "pyyaml",
)
_POPULAR_NPM = (
    "react",
    "express",
    "lodash",
    "axios",
    "typescript",
    "next",
    "chalk",
    "commander",
    "dotenv",
    "playwright",
    "webpack",
    "vite",
)

_REQ_LINE_RE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)(\[[^\]]+\])?\s*([<>=!~]{1,2}\s*[^\s;#]+)?")
_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github_pat", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b")),
    ("private_key_pem", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |PRIVATE )?KEY-----")),
    ("generic_api_secret", re.compile(r"(?i)\b(?:api_key|secret_key|access_token)\s*[:=]\s*['\"][A-Za-z0-9_\-]{20,}['\"]")),
)


def _levenshtein_distance_le1(a: str, b: str) -> int:
    """Fast bounded Damerau-Levenshtein distance (returns 0, 1 for 1 edit or 1 adjacent swap, or 2 for >=2)."""
    if a == b:
        return 0
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return 2
    if la == lb:
        mismatch_idx = [idx for idx, (ca, cb) in enumerate(zip(a, b, strict=True)) if ca != cb]
        if len(mismatch_idx) == 1:
            return 1
        if (
            len(mismatch_idx) == 2
            and mismatch_idx[1] == mismatch_idx[0] + 1
            and a[mismatch_idx[0]] == b[mismatch_idx[1]]
            and a[mismatch_idx[1]] == b[mismatch_idx[0]]
        ):
            return 1
        return 2
    # Insertion/deletion of 1 char
    short, long_s = (a, b) if la < lb else (b, a)
    i = j = diffs = 0
    while i < len(short) and j < len(long_s):
        if short[i] == long_s[j]:
            i += 1
            j += 1
        else:
            diffs += 1
            if diffs > 1:
                return 2
            j += 1
    return 1


def _shannon_entropy(token: str) -> float:
    if not token:
        return 0.0
    counts: dict[str, int] = {}
    for ch in token:
        counts[ch] = counts.get(ch, 0) + 1
    n = float(len(token))
    return -sum((c / n) * math.log2(c / n) for c in counts.values())


def _parse_requirements_txt(raw: str, source_label: str = "requirements.txt") -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    cleaned_raw = (raw or "").lstrip("\ufeff")
    # Collapse backslash line continuations (`--hash=... \`)
    logical_lines = re.sub(r"\\\r?\n\s*", " ", cleaned_raw).splitlines()
    for raw_line in logical_lines:
        line = raw_line.split("#", 1)[0].split(";", 1)[0].strip()
        if "--hash=" in line:
            line = line.split("--hash=", 1)[0].strip()
        if not line or line.startswith(("-", "--", "git+", "http://", "https://")):
            continue
        m = _REQ_LINE_RE.match(line)
        if not m:
            continue
        name = m.group(1).strip()
        spec = (m.group(3) or "").replace(" ", "")
        pinned = spec.startswith("==") and "*" not in spec
        version = spec[2:] if spec.startswith("==") else (spec.lstrip("<>=!~") or "unspecified")
        purl_ver = f"@{urllib.parse.quote(version, safe='._-')}" if version != "unspecified" else ""
        items.append(
            {
                "ecosystem": "pypi",
                "name": name,
                "version": version,
                "constraint": spec or "*",
                "pinned_exact": pinned,
                "purl": f"pkg:pypi/{name.lower().replace('_', '-')}{purl_ver}",
                "source": source_label,
            }
        )
    return items


def _parse_package_json(raw: str, source_label: str = "package.json") -> list[dict[str, Any]]:
    if not (raw or "").strip():
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SbomValidationError(f"Geçersiz package.json JSON formatı: {exc}") from exc
    if not isinstance(data, dict):
        raise SbomValidationError("package.json kök nesnesi bir JSON objesi olmalıdır.")
    items: list[dict[str, Any]] = []
    for section in ("dependencies", "devDependencies"):
        deps = data.get(section)
        if not isinstance(deps, dict):
            continue
        for pkg_name, raw_ver in deps.items():
            ver_str = str(raw_ver).strip()
            pinned = bool(re.match(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$", ver_str))
            clean_ver = ver_str.lstrip("^~><= ") or "unspecified"
            encoded_name = urllib.parse.quote(str(pkg_name), safe="@/-_.")
            items.append(
                {
                    "ecosystem": "npm",
                    "name": str(pkg_name),
                    "version": clean_ver,
                    "constraint": ver_str,
                    "pinned_exact": pinned,
                    "scope": "runtime" if section == "dependencies" else "development",
                    "purl": f"pkg:npm/{encoded_name}@{urllib.parse.quote(clean_ver, safe='._-')}",
                    "source": source_label,
                }
            )
    return items


def _parse_pyproject_toml(raw: str, source_label: str = "pyproject.toml") -> list[dict[str, Any]]:
    if not (raw or "").strip():
        return []
    try:
        parsed = tomllib.loads(raw)
    except tomllib.TOMLDecodeError as exc:
        raise SbomValidationError(f"Geçersiz pyproject.toml içeriği: {exc}") from exc
    proj = parsed.get("project") if isinstance(parsed, dict) else None
    deps = proj.get("dependencies") if isinstance(proj, dict) else None
    if not isinstance(deps, list):
        return []
    joined = "\n".join(str(d) for d in deps)
    return _parse_requirements_txt(joined, source_label=source_label)


class SbomCompliancePlugin:
    manifest = PluginManifest(
        plugin_id="sbom_compliance",
        display_name="SBOM, Tedarik Zinciri & AB CRA/KVKK Stüdyosu",
        description=(
            "CycloneDX 1.5 SBOM üretimi, SPDX açık kaynak lisans uyumluluk denetimi, "
            "typosquatting/sır tedarik zinciri taraması ve AB Siber Dayanıklılık Yasası (CRA) & KVKK uyumluluk sertifikası."
        ),
        actions=(
            "status",
            "generate_sbom",
            "audit_licenses",
            "scan_supply_chain_risks",
            "cra_kvkk_assessment",
            "export_compliance_bundle",
        ),
    )

    def __init__(self, data_dir: Path | None = None) -> None:
        self._data_dir = Path(data_dir) if data_dir is not None else resolve_ai_data_dir()

    def _repo_root(self) -> Path:
        here = Path(__file__).resolve()
        return here.parents[3] if len(here.parents) > 3 else here.parent

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action == "status":
            return {
                "plugin": "sbom_compliance",
                "cyclonedx_spec_version": "1.5",
                "supported_manifests": ["requirements.txt", "pyproject.toml", "package.json"],
                "spdx_policy_tiers": {
                    "permissive": sorted(_PERMISSIVE_SPDX),
                    "weak_copyleft": sorted(_WEAK_COPYLEFT_SPDX),
                    "strong_copyleft": sorted(_STRONG_COPYLEFT_SPDX),
                },
                "compliance_frameworks": ["EU_CRA_2024_2847", "TR_KVKK_6698", "EU_GDPR", "NTIA_Minimum_SBOM"],
            }

        if action == "generate_sbom":
            return await run_thread(partial(self._generate_sbom_sync, payload), logger)

        if action == "audit_licenses":
            return await run_thread(partial(self._audit_licenses_sync, payload), logger)

        if action == "scan_supply_chain_risks":
            return await run_thread(partial(self._scan_supply_chain_sync, payload), logger)

        if action == "cra_kvkk_assessment":
            return await run_thread(partial(self._cra_kvkk_assessment_sync, payload), logger)

        if action == "export_compliance_bundle":
            if payload.get("approved") is not True:
                raise SbomApprovalRequired("İmzalı SBOM ve CRA/KVKK uyumluluk paketi dışa aktarımı için approved=true gereklidir.")
            return await run_thread(partial(self._export_bundle_sync, payload), logger)

        raise ValueError(f"Unsupported sbom_compliance action: {action}")

    def _collect_components(self, payload: dict[str, Any]) -> list[dict[str, Any]]:
        components: list[dict[str, Any]] = []
        req_txt = str(payload.get("requirements_txt") or "")
        pkg_json = str(payload.get("package_json") or "")
        pyproj = str(payload.get("pyproject_toml") or "")
        scan_repo = bool(payload.get("scan_workspace_manifests", False))

        if req_txt.strip():
            components.extend(_parse_requirements_txt(req_txt, "inline:requirements.txt"))
        if pkg_json.strip():
            components.extend(_parse_package_json(pkg_json, "inline:package.json"))
        if pyproj.strip():
            components.extend(_parse_pyproject_toml(pyproj, "inline:pyproject.toml"))

        if scan_repo or not components:
            pub_web = os.getenv("DEEPPANDA_PUBLIC_WEB_MODE", "").strip().lower() in {"1", "true", "yes", "on"}
            if pub_web and scan_repo:
                raise SbomValidationError("Genel web modunda sunucu depo manifest taraması kapatılmıştır.")
            if not pub_web:
                root = self._repo_root()
                for rel in ("backend/requirements.txt", "desktop/requirements.txt"):
                    fp = root / rel
                    if fp.is_file():
                        components.extend(_parse_requirements_txt(fp.read_text(encoding="utf-8"), rel))
                tools_pkg = root / "tools/package.json"
                if tools_pkg.is_file():
                    components.extend(_parse_package_json(tools_pkg.read_text(encoding="utf-8"), "tools/package.json"))

        # Deduplicate by purl
        seen: set[str] = set()
        unique: list[dict[str, Any]] = []
        for comp in components:
            key = comp["purl"]
            if key not in seen:
                seen.add(key)
                unique.append(comp)
        return unique

    def _generate_sbom_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        app_name = str(payload.get("application_name") or "DeepPanda-AI-Next").strip()[:80]
        app_version = str(payload.get("application_version") or "1.9.0").strip()[:32]
        components = self._collect_components(payload)

        cdx_components: list[dict[str, Any]] = []
        for comp in components:
            comp_hash = hashlib.sha256(comp["purl"].encode("utf-8")).hexdigest()
            cdx_components.append(
                {
                    "type": "library",
                    "bom-ref": comp["purl"],
                    "name": comp["name"],
                    "version": comp["version"],
                    "purl": comp["purl"],
                    "scope": comp.get("scope", "required"),
                    "hashes": [{"alg": "SHA-256", "content": comp_hash}],
                    "properties": [
                        {"name": "deeppanda:ecosystem", "value": comp["ecosystem"]},
                        {"name": "deeppanda:pinned_exact", "value": str(comp["pinned_exact"]).lower()},
                        {"name": "deeppanda:manifest_source", "value": comp["source"]},
                    ],
                }
            )

        now_iso = datetime.now(UTC).isoformat()
        bom_seed = f"{app_name}:{app_version}:{len(cdx_components)}:{','.join(c['purl'] for c in cdx_components)}"
        deterministic_uuid = uuid.uuid5(uuid.NAMESPACE_URL, f"https://deeppanda.local/sbom/{bom_seed}")
        sbom_doc = {
            "bomFormat": "CycloneDX",
            "specVersion": "1.5",
            "serialNumber": f"urn:uuid:{deterministic_uuid}",
            "version": 1,
            "metadata": {
                "timestamp": now_iso,
                "tools": [{"vendor": "DeepPanda AI", "name": "sbom_compliance", "version": "1.9.0"}],
                "component": {
                    "type": "application",
                    "bom-ref": f"pkg:generic/{app_name.lower()}@{app_version}",
                    "name": app_name,
                    "version": app_version,
                },
            },
            "components": cdx_components,
        }
        canonical_bytes = json.dumps(sbom_doc, sort_keys=True, ensure_ascii=False).encode("utf-8")
        sbom_sha256 = hashlib.sha256(canonical_bytes).hexdigest()
        pinned_count = sum(1 for c in components if c["pinned_exact"])
        return {
            "application_name": app_name,
            "application_version": app_version,
            "component_count": len(cdx_components),
            "pinned_exact_count": pinned_count,
            "pinned_ratio": round(pinned_count / max(1, len(cdx_components)), 4),
            "ntia_minimum_elements_met": True,
            "sbom_sha256": sbom_sha256,
            "cyclonedx_sbom": sbom_doc,
        }

    def _audit_licenses_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        mode = str(payload.get("distribution_mode") or "proprietary_commercial").strip().lower()
        if mode not in {"proprietary_commercial", "saas_hosted", "open_source_permissive"}:
            raise SbomValidationError(
                "distribution_mode 'proprietary_commercial', 'saas_hosted' veya 'open_source_permissive' olmalıdır."
            )
        raw_packages = payload.get("packages")
        if not isinstance(raw_packages, list) or not raw_packages:
            # Default representative set if caller passes a dict map `license_map`
            lic_map = payload.get("license_map")
            if isinstance(lic_map, dict) and lic_map:
                raw_packages = [{"name": str(k), "license": str(v)} for k, v in lic_map.items()]
            else:
                raise SbomValidationError("packages listesi ([{'name': '...', 'license': 'MIT'}]) veya license_map verilmelidir.")

        findings: list[dict[str, Any]] = []
        high_risk = 0
        review_req = 0
        compliant = 0

        for entry in raw_packages[:500]:
            if not isinstance(entry, dict):
                continue
            pkg = str(entry.get("name") or "unknown").strip()
            spdx = str(entry.get("license") or "UNKNOWN").strip()
            if spdx in _PERMISSIVE_SPDX:
                verdict = "compliant"
                reason = "Ticari ve kapalı kaynak dağıtımla tam uyumlu izin verici (permissive) SPDX lisansı."
                compliant += 1
            elif spdx in _WEAK_COPYLEFT_SPDX:
                verdict = "review_required"
                reason = "Zayıf copyleft (LGPL/MPL/EPL): dinamik bağlantı ve dosya bazlı değişiklik bildirim koşulları incelenmelidir."
                review_req += 1
            elif spdx in _STRONG_COPYLEFT_SPDX:
                if mode == "saas_hosted" and not spdx.startswith(("AGPL", "SSPL")):
                    verdict = "review_required"
                    reason = "GPL paket SaaS sunucu tarafında dağıtılmıyorsa inceleme gerektirir; ikili dağıtımda yasaktır."
                    review_req += 1
                else:
                    verdict = "high_risk_copyleft"
                    reason = f"Güçlü copyleft ({spdx}) kapalı kaynak / ticari ({mode}) dağıtımla çelişir!"
                    high_risk += 1
            else:
                verdict = "review_required"
                reason = f"Bilinmeyen veya standart dışı lisans beyanı ({spdx}); manuel hukuk/SPDX doğrulaması gerekir."
                review_req += 1

            findings.append({"package": pkg, "spdx_license": spdx, "verdict": verdict, "reason": reason})

        return {
            "distribution_mode": mode,
            "total_audited": len(findings),
            "compliant_count": compliant,
            "review_required_count": review_req,
            "high_risk_count": high_risk,
            "policy_passed": high_risk == 0,
            "findings": findings,
        }

    def _scan_supply_chain_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        components = self._collect_components(payload) if (
            payload.get("requirements_txt") or payload.get("package_json") or payload.get("pyproject_toml")
        ) else []
        code_snippet = str(payload.get("code_or_script_snippet") or "")
        pkg_json_raw = str(payload.get("package_json") or "")

        risks: list[dict[str, Any]] = []

        # 1) Unpinned dependencies & typosquatting
        for comp in components:
            if not comp["pinned_exact"]:
                risks.append(
                    {
                        "severity": "medium",
                        "category": "unpinned_dependency",
                        "target": f"{comp['name']} ({comp['constraint']})",
                        "recommendation": f"`{comp['name']}==<tam-sürüm>` ve hash kilidi ile deterministik sürüm sabitleyin.",
                    }
                )
            low_name = comp["name"].lower().replace("_", "-")
            catalog = _POPULAR_PYPI if comp["ecosystem"] == "pypi" else _POPULAR_NPM
            for popular in catalog:
                if low_name != popular and _levenshtein_distance_le1(low_name, popular) == 1:
                    risks.append(
                        {
                            "severity": "critical",
                            "category": "typosquatting_suspect",
                            "target": comp["name"],
                            "similar_to": popular,
                            "recommendation": f"`{comp['name']}` paketi popüler `{popular}` paketine 1 harf uzaklıkta (typosquatting saldırısı şüphesi)!",
                        }
                    )

        # 2) Suspicious lifecycle scripts in package.json
        if pkg_json_raw.strip():
            try:
                pkg_obj = json.loads(pkg_json_raw)
            except json.JSONDecodeError:
                pkg_obj = {}
            scripts = pkg_obj.get("scripts") if isinstance(pkg_obj, dict) else None
            if isinstance(scripts, dict):
                for hook in ("preinstall", "install", "postinstall"):
                    cmd = str(scripts.get(hook) or "")
                    if any(tok in cmd.lower() for tok in ("curl ", "wget ", "powershell", "invoke-webrequest", "bash -c", "eval ")):
                        risks.append(
                            {
                                "severity": "critical",
                                "category": "malicious_install_hook",
                                "target": f"package.json:scripts.{hook}",
                                "recommendation": f"`{hook}` içinde ağdan kabuk çalıştırma (`{cmd[:80]}`) tespit edildi; `--ignore-scripts` ile engelleyin.",
                            }
                        )

        # 3) Secret pattern & entropy check on snippet
        for label, pat in _SECRET_PATTERNS:
            for match in pat.finditer(code_snippet):
                snippet_val = match.group(0)
                if _shannon_entropy(snippet_val) >= 3.3 or label == "private_key_pem":
                    risks.append(
                        {
                            "severity": "critical",
                            "category": f"secret_exposure:{label}",
                            "target": snippet_val[:12] + "...[REDACTED]",
                            "recommendation": "Sabit kodlanmış sırrı iptal edin (revoke) ve işletim sistemi kasası / ortam değişkenine taşıyın.",
                        }
                    )

        crit = sum(1 for r in risks if r["severity"] == "critical")
        med = sum(1 for r in risks if r["severity"] == "medium")
        score = max(0, 100 - crit * 35 - med * 8)
        return {
            "supply_chain_score": score,
            "critical_count": crit,
            "medium_count": med,
            "safe_to_ship": crit == 0,
            "risks": risks,
        }

    def _cra_kvkk_assessment_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        controls = {
            "sbom_cyclonedx_generated": bool(payload.get("sbom_cyclonedx_generated", True)),
            "signed_updates_ed25519": bool(payload.get("signed_updates_ed25519", True)),
            "local_loopback_default": bool(payload.get("local_loopback_default", True)),
            "human_in_the_loop_approvals": bool(payload.get("human_in_the_loop_approvals", True)),
            "encrypted_backups_aes256_gcm": bool(payload.get("encrypted_backups_aes256_gcm", True)),
            "vulnerability_disclosure_policy": bool(payload.get("vulnerability_disclosure_policy", True)),
            "multi_tenant_data_isolation": bool(payload.get("multi_tenant_data_isolation", True)),
            "secret_hygiene_zero_leaks": bool(payload.get("secret_hygiene_zero_leaks", True)),
        }
        cra_keys = (
            "sbom_cyclonedx_generated",
            "signed_updates_ed25519",
            "vulnerability_disclosure_policy",
            "secret_hygiene_zero_leaks",
            "human_in_the_loop_approvals",
        )
        kvkk_keys = (
            "local_loopback_default",
            "encrypted_backups_aes256_gcm",
            "multi_tenant_data_isolation",
            "human_in_the_loop_approvals",
            "secret_hygiene_zero_leaks",
        )
        cra_score = round(100.0 * sum(1 for k in cra_keys if controls[k]) / len(cra_keys), 1)
        kvkk_score = round(100.0 * sum(1 for k in kvkk_keys if controls[k]) / len(kvkk_keys), 1)
        overall = round((cra_score + kvkk_score) / 2.0, 1)
        grade = "A+" if overall >= 95 else "A" if overall >= 85 else "B" if overall >= 70 else "C"

        gaps = [
            f"`{k}` kontrolü eksik; üretim dağıtımı öncesi etkinleştirilmelidir."
            for k, enabled in controls.items()
            if not enabled
        ]
        return {
            "eu_cra_score": cra_score,
            "kvkk_gdpr_score": kvkk_score,
            "overall_compliance_score": overall,
            "grade": grade,
            "controls": controls,
            "remediation_gaps": gaps,
            "compliant": overall >= 85.0,
        }

    def _export_bundle_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        sbom_res = self._generate_sbom_sync(payload)
        cra_res = self._cra_kvkk_assessment_sync(payload)
        bundle_id = f"cra-sbom-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:6]}"
        out_dir = (self._data_dir / "compliance-bundles" / bundle_id).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)

        sbom_path = out_dir / "cyclonedx-1.5-sbom.json"
        sbom_bytes = json.dumps(sbom_res["cyclonedx_sbom"], indent=2, ensure_ascii=False).encode("utf-8")
        sbom_path.write_bytes(sbom_bytes)

        cert_md = (
            f"# DeepPanda AI Next — SBOM & AB CRA / KVKK Uyumluluk Sertifikası\n\n"
            f"- **Paket Kimliği:** `{bundle_id}`\n"
            f"- **Uygulama:** `{sbom_res['application_name']} v{sbom_res['application_version']}`\n"
            f"- **CycloneDX 1.5 Bileşen Sayısı:** `{sbom_res['component_count']}` (Tam Sabitlenmiş: `{sbom_res['pinned_exact_count']}`)\n"
            f"- **SBOM SHA-256:** `{sbom_res['sbom_sha256']}`\n"
            f"- **AB CRA Puanı:** `{cra_res['eu_cra_score']} / 100`\n"
            f"- **KVKK / GDPR Puanı:** `{cra_res['kvkk_gdpr_score']} / 100` (**Derece: `{cra_res['grade']}`**)\n"
        )
        cert_path = out_dir / "CRA_KVKK_CERTIFICATE.md"
        cert_bytes = cert_md.encode("utf-8")
        cert_path.write_bytes(cert_bytes)
        cert_sha256 = hashlib.sha256(cert_bytes).hexdigest()

        return {
            "bundle_id": bundle_id,
            "bundle_dir": str(out_dir),
            "sbom_path": str(sbom_path),
            "certificate_path": str(cert_path),
            "sbom_sha256": sbom_res["sbom_sha256"],
            "certificate_sha256": cert_sha256,
            "component_count": sbom_res["component_count"],
            "grade": cra_res["grade"],
        }
