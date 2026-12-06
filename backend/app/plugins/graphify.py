from __future__ import annotations

import ast
import json
import logging
import os
import tempfile
from collections import Counter, defaultdict, deque
from functools import partial
from pathlib import Path
from typing import Any, ClassVar

from app.plugins.contracts import PluginManifest
from app.plugins.integration_errors import (
    IntegrationApprovalRequired,
    IntegrationNotFoundError,
    IntegrationUnavailableError,
)
from app.plugins.worker_lifecycle import run_thread

logger = logging.getLogger(__name__)


class KnowledgeGraph:
    """Undirected view of a graphify node-link graph.json (NetworkX format, 'links' or 'edges')."""

    def __init__(self, data: dict[str, Any]) -> None:
        nodes = data.get("nodes")
        links = data.get("links", data.get("edges"))
        if not isinstance(nodes, list) or not isinstance(links, list):
            raise TypeError("graph.json must contain 'nodes' and 'links' (or 'edges') lists.")
        self.nodes: dict[str, dict[str, Any]] = {}
        for node in nodes:
            if isinstance(node, dict) and "id" in node:
                self.nodes[str(node["id"])] = node
        self.adjacency: dict[str, list[tuple[str, dict[str, Any]]]] = {node_id: [] for node_id in self.nodes}
        self.edges: list[dict[str, Any]] = []
        for link in links:
            if not isinstance(link, dict):
                continue
            source, target = str(link.get("source")), str(link.get("target"))
            if source not in self.nodes or target not in self.nodes:
                continue
            self.edges.append(link)
            self.adjacency[source].append((target, link))
            self.adjacency[target].append((source, link))

    def label(self, node_id: str) -> str:
        return str(self.nodes[node_id].get("label") or node_id)

    def describe(self, node_id: str) -> dict[str, Any]:
        node = self.nodes[node_id]
        return {
            "id": node_id,
            "label": self.label(node_id),
            "source_file": node.get("source_file", ""),
            "source_location": node.get("source_location", ""),
            "community": node.get("community"),
            "degree": len(self.adjacency[node_id]),
        }

    def find(self, term: str, limit: int = 20) -> list[str]:
        words = [word for word in term.casefold().split() if word]
        if not words:
            return []
        scored = []
        for node_id, node in self.nodes.items():
            label = self.label(node_id).casefold()
            source = str(node.get("source_file", "")).casefold()
            if term.casefold() == node_id.casefold() or term.casefold() == label:
                score = 100.0
            else:
                score = sum(1.0 for word in words if word in label) + sum(0.5 for word in words if word in source)
            if score:
                scored.append((score, len(self.adjacency[node_id]), node_id))
        scored.sort(key=lambda item: (-item[0], -item[1], item[2]))
        return [node_id for _score, _degree, node_id in scored[:limit]]

    def resolve(self, term: Any) -> str:
        if not isinstance(term, str) or not term.strip():
            raise ValueError("node must be a node label or id.")
        if term in self.nodes:
            return term
        matches = self.find(term, limit=1)
        if not matches:
            raise IntegrationNotFoundError(f"Grafikte düğüm bulunamadı: {term}")
        return matches[0]

    def neighbors(self, node_id: str, depth: int, relation: str | None, limit: int) -> dict[str, Any]:
        seen = {node_id: 0}
        edges = []
        queue = deque([node_id])
        while queue and len(seen) < limit:
            current = queue.popleft()
            if seen[current] >= depth:
                continue
            for neighbor, link in self.adjacency[current]:
                if relation and link.get("relation") != relation:
                    continue
                edges.append({
                    "source": self.label(current),
                    "relation": link.get("relation", ""),
                    "confidence": link.get("confidence", ""),
                    "target": self.label(neighbor),
                })
                if neighbor not in seen:
                    seen[neighbor] = seen[current] + 1
                    queue.append(neighbor)
                    if len(seen) >= limit:
                        break
        return {
            "node": self.describe(node_id),
            "nodes": [self.describe(item) for item in seen if item != node_id],
            "edges": edges[: limit * 4],
        }

    def shortest_path(self, source: str, target: str, max_hops: int) -> list[str] | None:
        previous: dict[str, str | None] = {source: None}
        queue = deque([(source, 0)])
        while queue:
            current, hops = queue.popleft()
            if current == target:
                path = []
                node: str | None = current
                while node is not None:
                    path.append(node)
                    node = previous[node]
                return path[::-1]
            if hops >= max_hops:
                continue
            for neighbor, _link in self.adjacency[current]:
                if neighbor not in previous:
                    previous[neighbor] = current
                    queue.append((neighbor, hops + 1))
        return None


class GraphifyPlugin:
    """Queries and builds a local AST knowledge graph (graphify-out/graph.json) without needing networkx."""

    manifest = PluginManifest(
        plugin_id="graphify",
        display_name="graphify bilgi grafiği",
        description="Yerel AST'den graphify-out/graph.json üretme, özet, arama, komşular, en kısa yol ve GRAPH_REPORT.md okuma.",
        actions=("status", "build", "summary", "query", "neighbors", "path", "report"),
    )

    excluded_dirs: ClassVar[frozenset[str]] = frozenset({
        ".git", ".tools", ".venv", ".venv-native-brain", "__pycache__", "_tmp", "build", "data",
        "dist", "graphify-out", "models", "node_modules", "runtimes", ".pytest_cache", ".ruff_cache",
    })

    def __init__(self, graph_path: str | Path | None = None, workspace_root: str | Path | None = None) -> None:
        repo_fallback = Path(__file__).resolve().parents[3]
        docker_ws = Path("/workspace")
        base_ws = docker_ws if (os.name != "nt" and docker_ws.is_dir()) else repo_fallback
        self.graph_path = Path(
            graph_path or os.getenv("GRAPHIFY_GRAPH") or (base_ws / "graphify-out" / "graph.json")
        ).expanduser()
        default_ws = (
            self.graph_path.parent.parent
            if self.graph_path.parent.name == "graphify-out"
            else Path(os.getenv("WORKSPACE_ROOT") or base_ws)
        )
        self.workspace_root = Path(workspace_root or default_ws).expanduser().resolve()
        self._cache: tuple[float, KnowledgeGraph] | None = None

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        handlers = {
            "status": self.status,
            "build": self.build,
            "summary": self.summary,
            "query": self.query,
            "neighbors": self.neighbors,
            "path": self.path,
            "report": self.report,
        }
        handler = handlers.get(action)
        if handler is None:
            raise ValueError(f"Unsupported graphify action: {action}")
        return await run_thread(partial(handler, payload), logger)

    def graph(self) -> KnowledgeGraph:
        try:
            modified = self.graph_path.stat().st_mtime
        except OSError as exc:
            raise IntegrationUnavailableError(
                f"graph.json bulunamadı: {self.graph_path}. Mevcut bir graphify grafiğini bu yola koyun; "
                "graf üretimi ayrı bir işlemdir ve upstream Claude Code gerektirir. "
                "Kaynakları buluta göndermeden önce veri aktarımı iznini doğrulayın."
            ) from exc
        if self._cache is not None and self._cache[0] == modified:
            return self._cache[1]
        if self.graph_path.stat().st_size > 300_000_000:
            raise IntegrationUnavailableError("graph.json 300 MB sınırını aşıyor.")
        try:
            data = json.loads(self.graph_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise IntegrationUnavailableError(f"graph.json okunamadı: {exc}") from exc
        if not isinstance(data, dict):
            raise IntegrationUnavailableError("graph.json bir JSON nesnesi olmalı.")
        graph = KnowledgeGraph(data)
        self._cache = (modified, graph)
        return graph

    def status(self, _payload: dict[str, Any]) -> dict[str, Any]:
        exists = self.graph_path.is_file()
        report = self.graph_path.with_name("GRAPH_REPORT.md")
        return {
            "graph_path": str(self.graph_path),
            "exists": exists,
            "report_exists": report.is_file(),
            "html_exists": self.graph_path.with_name("graph.html").is_file(),
            "hint": "" if exists else (
                "Mevcut graph.json dosyasını GRAPHIFY_GRAPH yoluna koyun. "
                "Upstream graf üretimi Claude Code gerektirir; Copilot platform desteği doğrulanmadı. "
                "Kurulum ve kaynakların buluta aktarılması ayrıca değerlendirilmelidir."
            ),
        }

    def summary(self, payload: dict[str, Any]) -> dict[str, Any]:
        graph = self.graph()
        top = _limit(payload.get("top", 15), 1, 100)
        hubs = sorted(graph.nodes, key=lambda node_id: (-len(graph.adjacency[node_id]), node_id))[:top]
        communities = Counter(
            node.get("community") for node in graph.nodes.values() if node.get("community") is not None
        )
        return {
            "nodes": len(graph.nodes),
            "edges": len(graph.edges),
            "communities": len(communities),
            "largest_communities": [{"community": cid, "size": size} for cid, size in communities.most_common(10)],
            "relations": dict(Counter(str(edge.get("relation", "")) for edge in graph.edges).most_common(20)),
            "confidence": dict(Counter(str(edge.get("confidence", "")) for edge in graph.edges)),
            "god_nodes": [graph.describe(node_id) for node_id in hubs],
        }

    def query(self, payload: dict[str, Any]) -> dict[str, Any]:
        graph = self.graph()
        text = payload.get("query")
        if not isinstance(text, str) or not text.strip() or len(text) > 500:
            raise ValueError("query must be non-empty text up to 500 characters.")
        limit = _limit(payload.get("limit", 20), 1, 100)
        return {"query": text, "matches": [graph.describe(node_id) for node_id in graph.find(text, limit)]}

    def neighbors(self, payload: dict[str, Any]) -> dict[str, Any]:
        graph = self.graph()
        node_id = graph.resolve(payload.get("node"))
        relation = payload.get("relation") if isinstance(payload.get("relation"), str) else None
        return graph.neighbors(
            node_id,
            depth=_limit(payload.get("depth", 1), 1, 3),
            relation=relation or None,
            limit=_limit(payload.get("limit", 50), 1, 300),
        )

    def path(self, payload: dict[str, Any]) -> dict[str, Any]:
        graph = self.graph()
        source = graph.resolve(payload.get("source"))
        target = graph.resolve(payload.get("target"))
        route = graph.shortest_path(source, target, _limit(payload.get("max_hops", 8), 1, 20))
        return {
            "source": graph.describe(source),
            "target": graph.describe(target),
            "found": route is not None,
            "path": [graph.describe(node_id) for node_id in route or []],
        }

    def report(self, _payload: dict[str, Any]) -> dict[str, Any]:
        report = self.graph_path.with_name("GRAPH_REPORT.md")
        try:
            text = report.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise IntegrationUnavailableError(f"GRAPH_REPORT.md bulunamadı: {report}") from exc
        return {"path": str(report), "markdown": text[:60_000], "truncated": len(text) > 60_000}

    def build(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise IntegrationApprovalRequired("Yerel AST grafiği üretmek için approved=true gereklidir.")
        root = self.workspace_root.resolve()
        if not root.is_dir():
            raise IntegrationUnavailableError(f"Çalışma alanı kökü bulunamadı: {root}")

        py_files: list[Path] = []
        for cur, dirs, files in os.walk(root):
            dirs[:] = sorted(d for d in dirs if d not in self.excluded_dirs and not d.startswith("."))
            cur_p = Path(cur)
            for fname in sorted(files):
                if fname.endswith(".py"):
                    fp = cur_p / fname
                    if not fp.is_symlink():
                        py_files.append(fp)
                        if len(py_files) >= 5_000:
                            break
            if len(py_files) >= 5_000:
                break

        module_paths: dict[str, list[Path]] = defaultdict(list)
        parsed: list[tuple[Path, ast.Module]] = []
        skipped: list[dict[str, str]] = []

        def _mod_names(rel: Path) -> set[str]:
            parts = list(rel.with_suffix("").parts)
            if parts and parts[-1] == "__init__":
                parts.pop()
            if not parts:
                return set()
            out = {".".join(parts)}
            if parts[:2] == ["backend", "app"]:
                out.add(".".join(parts[1:]))
            return out

        for fp in py_files:
            rel = fp.relative_to(root)
            try:
                tree = ast.parse(fp.read_text(encoding="utf-8-sig"), filename=rel.as_posix())
            except (OSError, UnicodeError, SyntaxError) as exc:
                skipped.append({"path": rel.as_posix(), "reason": type(exc).__name__})
                continue
            parsed.append((fp, tree))
            for m in _mod_names(rel):
                module_paths[m].append(fp)

        nodes: list[dict[str, Any]] = []
        links: dict[tuple[str, str, str], dict[str, Any]] = {}
        source_ids: dict[Path, str] = {}
        symbol_count = 0

        for fp, tree in parsed:
            rel = fp.relative_to(root)
            rel_posix = rel.as_posix()
            community = "/".join(rel.parts[:2]) if len(rel.parts) >= 2 else rel.parts[0]
            fid = f"file:{rel_posix}"
            source_ids[fp] = fid
            nodes.append({
                "id": fid,
                "label": rel_posix,
                "source_file": rel_posix,
                "source_location": "",
                "community": community,
                "kind": "file",
            })
            for item in ast.walk(tree):
                if isinstance(item, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                    kind = "class" if isinstance(item, ast.ClassDef) else "function"
                    sid = f"symbol:{rel_posix}:{item.lineno}:{kind}:{item.name}"
                    symbol_count += 1
                    nodes.append({
                        "id": sid,
                        "label": item.name,
                        "source_file": rel_posix,
                        "source_location": f"line {item.lineno}",
                        "community": community,
                        "kind": kind,
                    })
                    links[(fid, sid, "defines")] = {
                        "source": fid,
                        "target": sid,
                        "relation": "defines",
                        "confidence": "exact",
                    }

        for fp, tree in parsed:
            sid = source_ids[fp]
            rel = fp.relative_to(root)
            mod_names = sorted(_mod_names(rel))
            src_mod = mod_names[0] if mod_names else ""
            pkg = src_mod.split(".")
            if rel.name != "__init__.py":
                pkg = pkg[:-1]
            for item in ast.walk(tree):
                imp_pairs: list[tuple[str, str]] = []
                if isinstance(item, ast.Import):
                    imp_pairs.extend((al.name, "") for al in item.names)
                elif isinstance(item, ast.ImportFrom):
                    base_parts = pkg[: max(0, len(pkg) - item.level + 1)] if item.level else []
                    if item.module:
                        base_parts.extend(item.module.split("."))
                    base = ".".join(base_parts) if item.level else (item.module or "")
                    imp_pairs.extend((base, al.name) for al in item.names if al.name != "*")
                for mod, alias in imp_pairs:
                    cand = f"{mod}.{alias}" if alias else mod
                    matches = module_paths.get(cand) or (module_paths.get(mod) if alias else None)
                    if matches and len(matches) == 1 and matches[0] in source_ids and matches[0] != fp:
                        tid = source_ids[matches[0]]
                        links[(sid, tid, "imports")] = {
                            "source": sid,
                            "target": tid,
                            "relation": "imports",
                            "confidence": "exact",
                        }

        nodes.sort(key=lambda n: n["id"])
        ordered_links = [links[k] for k in sorted(links)]
        graph_payload = {
            "metadata": {
                "generator": "DeepPanda local AST graph",
                "source_files": len(parsed),
                "skipped_files": skipped,
                "symbols": symbol_count,
            },
            "nodes": nodes,
            "links": ordered_links,
        }
        report_md = (
            "# DeepPanda Yerel Mimari Kaynak Grafiği\n\n"
            "Hiçbir kaynak kodu buluta gönderilmeden yerel Python AST ağacından üretilmiştir.\n\n"
            f"- İncelenen Python dosyası: **{len(parsed)}**\n"
            f"- Atlanan dosya: **{len(skipped)}**\n"
            f"- Sınıf / fonksiyon sembolü: **{symbol_count}**\n"
            f"- Toplam düğüm (node): **{len(nodes)}**\n"
            f"- Toplam bağıntı (edge): **{len(ordered_links)}**\n"
        )

        out_dir = self.graph_path.parent.resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        rep_path = self.graph_path.with_name("GRAPH_REPORT.md")
        for dest, body in (
            (self.graph_path.resolve(), json.dumps(graph_payload, ensure_ascii=False, indent=2) + "\n"),
            (rep_path.resolve(), report_md),
        ):
            fd, tmp = tempfile.mkstemp(dir=str(out_dir), prefix=".graphify-")
            try:
                with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                    handle.write(body)
                os.replace(tmp, dest)
            except BaseException:
                Path(tmp).unlink(missing_ok=True)
                raise

        self._cache = None
        return {
            "status": "built",
            "graph_path": str(self.graph_path),
            "report_path": str(rep_path),
            "source_files": len(parsed),
            "symbols": symbol_count,
            "nodes": len(nodes),
            "edges": len(ordered_links),
        }


def _limit(value: Any, low: int, high: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
        raise ValueError(f"value must be an integer between {low} and {high}.")
    return value
