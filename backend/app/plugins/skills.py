from __future__ import annotations

import io
import logging
import os
import re
import shutil
import tarfile
from functools import partial
from pathlib import Path, PurePosixPath
from typing import Any

import httpx
import yaml
from app.agency_nexus import AGENCY_DIVISIONS, NON_DIVISION_DIRS
from app.data_paths import resolve_ai_data_dir
from app.plugins.contracts import PluginManifest
from app.plugins.gateway import PluginGateway
from app.plugins.integration_errors import (
    IntegrationNotFoundError,
    IntegrationUnavailableError,
    require_approval,
)
from app.plugins.worker_lifecycle import run_thread

logger = logging.getLogger(__name__)

_REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}/[A-Za-z0-9][A-Za-z0-9_.-]{0,99}")
_REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9_./-]{0,99}")
_SKILL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/\s-]{0,160}")

RECOMMENDED_SOURCES = (
    {"repo": "Jakeschincariol/replica-skill", "ref": "HEAD", "license": "MIT",
     "description": "Replica paketi: recon, architect, design, backend, build, test, diff, deploy, launch becerileri."},
    {"repo": "safishamsi/graphify", "ref": "v3", "license": "MIT",
     "description": "graphify: kod tabanından bilgi grafiği çıkarma becerisi (graph.json + GRAPH_REPORT.md)."},
    {"repo": "msitarzewski/agency-agents", "ref": "main", "license": "MIT",
     "description": "Agency-Agents & NEXUS: 18 departmanda uzman yapay zekâ ajanları, Reality Checker ve senaryo kadroları."},
)


def parse_skill_file(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8", errors="replace")
    metadata: dict[str, Any] = {}
    body = text
    has_frontmatter = False
    if text.startswith("---"):
        parts = text.split("\n---", 1)
        if len(parts) == 2:
            try:
                loaded = yaml.safe_load(parts[0][3:])
            except yaml.YAMLError:
                loaded = None
            if isinstance(loaded, dict):
                metadata = loaded
                has_frontmatter = True
            body = parts[1].lstrip("-").lstrip("\n")
    default_name = path.parent.name if path.name == "SKILL.md" else path.stem
    name = metadata.get("name") if isinstance(metadata.get("name"), str) and metadata.get("name").strip() else default_name
    description = metadata.get("description") if isinstance(metadata.get("description"), str) else ""
    vibe = metadata.get("vibe") if isinstance(metadata.get("vibe"), str) else ""
    emoji = metadata.get("emoji") if isinstance(metadata.get("emoji"), str) else ""
    color = metadata.get("color") if isinstance(metadata.get("color"), str) else ""
    return {
        "name": name.strip(),
        "slug": path.parent.name if path.name == "SKILL.md" else path.stem,
        "description": " ".join(description.split())[:1_000],
        "vibe": " ".join(vibe.split())[:300],
        "emoji": emoji.strip()[:16],
        "color": color.strip()[:32],
        "has_frontmatter": has_frontmatter,
        "body": body,
    }


class SkillsPlugin:
    """Discovers SKILL.md skill packs and Agency-Agents frontmatter specialists, and applies them locally."""

    manifest = PluginManifest(
        plugin_id="skills",
        display_name="Beceriler & Uzman Ajanlar (SKILL.md / Agency-Agents)",
        description="replica-skill, graphify ve agency-agents paketlerini departman bazlı keşfeder, arar, yerel Qwen ile uygular ve onaylı kurar.",
        actions=("list", "get", "apply", "install", "sources", "divisions", "search"),
    )

    max_archive_bytes = 50_000_000
    max_files = 5_000
    max_body_chars = 24_000

    def __init__(self, gateway: PluginGateway | None = None, roots: list[Path] | None = None) -> None:
        self.gateway = gateway
        data_dir = resolve_ai_data_dir()
        self.install_root = (data_dir / "skills").resolve()
        if roots is None:
            configured = os.getenv("SKILLS_DIRS", "")
            roots = [Path(item).expanduser() for item in configured.split(os.pathsep) if item.strip()]
            roots = roots or [self.install_root, Path("/workspace/skills")]
        self.roots = [root.resolve() for root in roots]

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action == "sources":
            return {"sources": list(RECOMMENDED_SOURCES), "install_root": str(self.install_root)}
        if action == "divisions":
            return await run_thread(self.list_divisions, logger)
        if action == "search":
            return await run_thread(partial(self.search_skills, payload), logger)
        if action == "list":
            return await run_thread(partial(self.list_skills, payload), logger)
        if action == "get":
            skill = await run_thread(partial(self.get_skill, payload.get("skill")), logger)
            return skill
        if action == "apply":
            return await self.apply(payload)
        if action == "install":
            require_approval(payload, "Beceri paketi indirip kurmak için açık onay gerekir.")
            return await self.install(payload)
        raise ValueError(f"Unsupported skills action: {action}")

    def discover(self) -> dict[str, dict[str, Any]]:
        skills: dict[str, dict[str, Any]] = {}
        for root in self.roots:
            if not root.is_dir():
                continue
            # 1. Standard SKILL.md skill packs (replica-skill, graphify, custom skills)
            for skill_file in sorted(root.rglob("SKILL.md")):
                relative = skill_file.relative_to(root)
                if len(relative.parts) > 5 or any(part.startswith(".") for part in relative.parts[:-1]):
                    continue
                try:
                    parsed = parse_skill_file(skill_file)
                except OSError:
                    continue
                pack = relative.parts[0] if len(relative.parts) > 2 else root.name
                skill_id = f"{pack}:{parsed['name']}"
                if skill_id in skills:
                    continue
                skills[skill_id] = {
                    **parsed,
                    "id": skill_id,
                    "pack": pack,
                    "division": "skills",
                    "division_label": "Beceri Paketleri (SKILL.md)",
                    "kind": "skill",
                    "path": str(skill_file),
                }

            # 2. Agency-Agents style frontmatter specialist .md files (<pack>/<division>/<agent>.md or <division>/<agent>.md)
            for md_file in sorted(root.rglob("*.md")):
                stem_upper = md_file.stem.upper()
                if (
                    md_file.name == "SKILL.md"
                    or stem_upper in {"README", "LICENSE", "CONTRIBUTING", "SECURITY", "CHANGELOG", "QUICKSTART", "EXECUTIVE-BRIEF"}
                    or stem_upper.startswith(("README_", "README-", "CONTRIBUTING_", "CONTRIBUTING-"))
                ):
                    continue
                relative = md_file.relative_to(root)
                if len(relative.parts) < 2 or len(relative.parts) > 4:
                    continue
                if any(part.startswith(".") or part in NON_DIVISION_DIRS for part in relative.parts[:-1]):
                    continue
                # Skip sibling support files inside a SKILL.md directory (e.g. replica-recon/recon-map.md)
                if (md_file.parent / "SKILL.md").is_file():
                    continue
                if len(relative.parts) >= 3:
                    pack = relative.parts[0]
                    division = relative.parts[1]
                else:
                    pack = root.name
                    division = relative.parts[0]
                if division in NON_DIVISION_DIRS:
                    continue
                try:
                    head = md_file.open("r", encoding="utf-8", errors="replace").read(512)
                except OSError:
                    continue
                if not head.startswith("---\n") and not head.startswith("---\r\n"):
                    continue
                try:
                    parsed = parse_skill_file(md_file)
                except OSError:
                    continue
                if not parsed.get("has_frontmatter") or not parsed.get("description"):
                    continue
                slug = parsed["slug"]
                skill_id = f"{pack}:{slug}"
                if skill_id in skills:
                    continue
                div_meta = AGENCY_DIVISIONS.get(division, {})
                skills[skill_id] = {
                    **parsed,
                    "id": skill_id,
                    "pack": pack,
                    "division": division,
                    "division_label": div_meta.get("tr_label") or div_meta.get("label") or division,
                    "kind": "agency_agent",
                    "path": str(md_file),
                }
        return skills

    def list_divisions(self) -> dict[str, Any]:
        discovered = self.discover()
        counts: dict[str, int] = {}
        for item in discovered.values():
            div = str(item.get("division") or "skills")
            counts[div] = counts.get(div, 0) + 1
        divisions = [
            {
                "id": div_id,
                **meta,
                "installed_count": counts.get(div_id, 0),
            }
            for div_id, meta in AGENCY_DIVISIONS.items()
        ]
        if counts.get("skills"):
            divisions.insert(
                0,
                {
                    "id": "skills",
                    "label": "Skill Packs",
                    "tr_label": "Beceri Paketleri (SKILL.md)",
                    "icon": "Package",
                    "color": "#10B981",
                    "installed_count": counts["skills"],
                },
            )
        return {
            "divisions": divisions,
            "total_installed": len(discovered),
        }

    def list_skills(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        skills = self.discover()
        pl = payload or {}
        div_filter = str(pl.get("division") or "").strip().casefold()
        pack_filter = str(pl.get("pack") or "").strip().casefold()
        kind_filter = str(pl.get("kind") or "").strip().casefold()
        items = []
        for skill in skills.values():
            if div_filter and str(skill.get("division", "")).casefold() != div_filter:
                continue
            if pack_filter and str(skill.get("pack", "")).casefold() != pack_filter:
                continue
            if kind_filter and str(skill.get("kind", "")).casefold() != kind_filter:
                continue
            items.append({key: value for key, value in skill.items() if key not in {"body", "has_frontmatter"}})
        return {
            "roots": [str(root) for root in self.roots],
            "skills": items,
            "count": len(items),
        }

    def search_skills(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        pl = payload or {}
        query = str(pl.get("query") or "").strip().casefold()
        division = str(pl.get("division") or "").strip().casefold()
        kind = str(pl.get("kind") or "").strip().casefold()
        raw_limit = pl.get("limit", 50)
        if isinstance(raw_limit, bool) or not isinstance(raw_limit, int) or not 1 <= raw_limit <= 500:
            raise ValueError("limit 1 ile 500 arasında bir tam sayı olmalıdır.")
        matches = []
        for skill in self.discover().values():
            if division and str(skill.get("division", "")).casefold() != division:
                continue
            if kind and str(skill.get("kind", "")).casefold() != kind:
                continue
            if query:
                haystack = " ".join(
                    str(skill.get(k, "")) for k in ("id", "name", "slug", "division", "division_label", "description", "vibe")
                ).casefold()
                if query not in haystack:
                    continue
            matches.append({key: value for key, value in skill.items() if key not in {"body", "has_frontmatter"}})
            if len(matches) >= raw_limit:
                break
        return {"query": query, "division": division or None, "total": len(matches), "skills": matches}

    def get_skill(self, skill_id: Any) -> dict[str, Any]:
        if not isinstance(skill_id, str) or not skill_id.strip() or not _SKILL_ID.fullmatch(skill_id.strip()):
            raise ValueError("skill must be a skill id from the list action (pack:name).")
        key = skill_id.strip()
        skills = self.discover()
        skill = skills.get(key) or next(
            (
                item
                for item in skills.values()
                if item["name"] == key
                or item.get("slug") == key
                or f"{item['pack']}:{item['name']}" == key
            ),
            None,
        )
        if skill is None:
            raise IntegrationNotFoundError(f"Beceri bulunamadı: {key}")
        spec_path = Path(skill["path"])
        if spec_path.name == "SKILL.md":
            folder = spec_path.parent
            files = sorted(
                str(path.relative_to(folder)).replace("\\", "/")
                for path in folder.rglob("*")
                if path.is_file() and path.name != "SKILL.md"
            )[:200]
        else:
            files = []
        return {
            **{k: v for k, v in skill.items() if k != "has_frontmatter"},
            "body": skill["body"][: self.max_body_chars * 2],
            "files": files,
        }

    async def apply(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self.gateway is None:
            raise IntegrationUnavailableError("Beceri uygulamak için yerel model geçidi gerekir.")
        message = payload.get("message")
        if not isinstance(message, str) or not message.strip() or len(message) > 20_000:
            raise ValueError("message must be non-empty text up to 20000 characters.")
        skill = await run_thread(partial(self.get_skill, payload.get("skill")), logger)
        system_prompt = (
            "Aşağıdaki beceri talimatlarını uygula. Talimatlar araç/komut çalıştırmanı isterse bunu yapma; "
            "bunun yerine kullanıcıya atılacak adımları ve komutları açıkça yaz. Türkçe yanıt ver.\n\n"
            f"# Beceri: {skill['name']}\n{skill['body'][: self.max_body_chars]}"
        )
        request: dict[str, Any] = {"message": message, "system_prompt": system_prompt}
        model = payload.get("model")
        if isinstance(model, str) and model.strip():
            request["model"] = model.strip()
        result = await self.gateway.invoke("ollama", "chat", request)
        content = ""
        if isinstance(result, dict):
            message_obj = result.get("message")
            content = message_obj.get("content", "") if isinstance(message_obj, dict) else ""
        return {"skill": skill["id"], "model": result.get("model") if isinstance(result, dict) else None, "answer": content}

    async def install(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise PermissionError("Yetki paketi kurulumu için approved=true gereklidir.")
        repo = payload.get("repo", RECOMMENDED_SOURCES[0]["repo"])
        ref = payload.get("ref", "HEAD")
        if not isinstance(repo, str) or not _REPO.fullmatch(repo) or ".." in repo:
            raise ValueError("repo must look like owner/name.")
        if not isinstance(ref, str) or not _REF.fullmatch(ref) or ".." in ref:
            raise ValueError("ref must be a branch, tag or commit.")
        url = f"https://codeload.github.com/{repo}/tar.gz/{ref}"
        async with (
            httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=10.0), follow_redirects=True) as client,
            client.stream("GET", url) as response,
        ):
            if response.status_code == 404:
                raise IntegrationNotFoundError(f"GitHub deposu veya ref bulunamadı: {repo}@{ref}")
            response.raise_for_status()
            buffer = io.BytesIO()
            async for chunk in response.aiter_bytes():
                buffer.write(chunk)
                if buffer.tell() > self.max_archive_bytes:
                    raise ValueError("Arşiv 50 MB sınırını aşıyor.")
        owner_part, repo_part = repo.split("/", 1)
        target = self.install_root / f"{owner_part}__{repo_part}"
        count = await run_thread(partial(self._extract, buffer.getvalue(), target), logger)
        skills = [skill for skill in self.discover().values() if skill["path"].startswith(str(target))]
        return {"repo": repo, "ref": ref, "path": str(target), "files": count, "skills": [skill["id"] for skill in skills]}

    def _extract(self, archive: bytes, target: Path) -> int:
        staging = target.with_name(target.name + ".partial")
        if staging.exists():
            shutil.rmtree(staging)
        staging.mkdir(parents=True)
        count = 0
        total = 0
        max_total = self.max_archive_bytes * 2
        try:
            with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as bundle:
                for member in bundle:
                    if not member.isfile():
                        continue
                    parts = PurePosixPath(member.name).parts[1:]
                    if not parts or any(part in {"", ".", ".."} or part.startswith("/") for part in parts):
                        continue
                    if parts[0] in {".git", ".github"}:
                        continue
                    count += 1
                    if count > self.max_files or member.size > max_total:
                        raise ValueError("Arşiv dosya/boyut sınırını aşıyor.")
                    destination = staging.joinpath(*parts)
                    if not destination.resolve().is_relative_to(staging.resolve()):
                        continue
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    source = bundle.extractfile(member)
                    if source is None:
                        continue
                    with source, destination.open("wb") as handle:
                        while True:
                            chunk = source.read(65_536)
                            if not chunk:
                                break
                            total += len(chunk)
                            if total > max_total:
                                raise ValueError("Arşiv açılmış dosya boyutu sınırını aşıyor.")
                            handle.write(chunk)
            if target.exists():
                shutil.rmtree(target)
            staging.rename(target)
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        return count
