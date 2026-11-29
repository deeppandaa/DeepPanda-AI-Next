"""Stdio MCP server exposing DeepPanda's local AST knowledge graph (`python -m graphify.serve <graph.json>`)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT_DIR / "backend"
for candidate in (str(BACKEND_DIR), str(ROOT_DIR)):
    if candidate not in sys.path:
        sys.path.insert(0, candidate)

from app.plugins.graphify import KnowledgeGraph  # noqa: E402
from mcp.server.fastmcp import FastMCP  # noqa: E402

mcp = FastMCP("graphify")
_GRAPH_ARG = Path(sys.argv[1]) if len(sys.argv) > 1 and not sys.argv[1].startswith("-") else Path("graphify-out/graph.json")
GRAPH_PATH = _GRAPH_ARG if _GRAPH_ARG.is_absolute() else (ROOT_DIR / _GRAPH_ARG)


_DEFAULT_GRAPH_PATH = (ROOT_DIR / "graphify-out" / "graph.json").resolve()
_GRAPH_CACHE: tuple[int, KnowledgeGraph, dict[str, Any]] | None = None


def _load_graph() -> tuple[KnowledgeGraph, dict[str, Any]]:
    global _GRAPH_CACHE
    resolved = GRAPH_PATH.resolve()
    if not resolved.is_file():
        if resolved != _DEFAULT_GRAPH_PATH:
            raise FileNotFoundError(f"Belirtilen özel grafik dosyası bulunamadı: {GRAPH_PATH}")
        from tools.build_local_graph import write_graph

        write_graph(ROOT_DIR, force=True)
    stat_ns = resolved.stat().st_mtime_ns
    if _GRAPH_CACHE is not None and _GRAPH_CACHE[0] == stat_ns:
        return _GRAPH_CACHE[1], _GRAPH_CACHE[2]
    raw = json.loads(resolved.read_text(encoding="utf-8"))
    kg = KnowledgeGraph(raw)
    meta = raw.get("metadata", {})
    _GRAPH_CACHE = (stat_ns, kg, meta)
    return kg, meta


@mcp.tool(annotations={"readOnlyHint": True})
def graphify_status() -> dict[str, Any]:
    """Return node, edge, and source-file statistics for the local codebase knowledge graph."""
    kg, meta = _load_graph()
    return {
        "graph_path": str(GRAPH_PATH),
        "nodes": len(kg.nodes),
        "edges": len(kg.edges),
        "metadata": meta,
    }


@mcp.tool(annotations={"readOnlyHint": True})
def graphify_search(query: str, limit: int = 20) -> dict[str, Any]:
    """Search files, classes, and functions in the codebase knowledge graph."""
    kg, _ = _load_graph()
    bounded = max(1, min(int(limit), 100))
    matches = kg.find(query, limit=bounded)
    return {
        "query": query,
        "count": len(matches),
        "matches": [kg.describe(node_id) for node_id in matches],
    }


@mcp.tool(annotations={"readOnlyHint": True})
def graphify_neighbors(node: str, depth: int = 1, relation: str = "", limit: int = 25) -> dict[str, Any]:
    """Inspect imports and symbol definitions connected to a file or symbol node."""
    kg, _ = _load_graph()
    resolved = kg.resolve(node)
    bounded_depth = max(1, min(int(depth), 3))
    bounded_limit = max(1, min(int(limit), 100))
    return kg.neighbors(resolved, depth=bounded_depth, relation=relation.strip() or None, limit=bounded_limit)


@mcp.tool(annotations={"readOnlyHint": True})
def graphify_shortest_path(source: str, target: str, max_hops: int = 6) -> dict[str, Any]:
    """Find the shortest structural dependency path between two files or symbols."""
    kg, _ = _load_graph()
    src_id = kg.resolve(source)
    dst_id = kg.resolve(target)
    bounded_hops = max(1, min(int(max_hops), 12))
    path = kg.shortest_path(src_id, dst_id, max_hops=bounded_hops)
    return {
        "source": kg.describe(src_id),
        "target": kg.describe(dst_id),
        "found": path is not None,
        "path": [kg.describe(n) for n in path] if path else [],
    }


@mcp.tool(annotations={"readOnlyHint": True})
def graphify_top_hubs(limit: int = 20) -> dict[str, Any]:
    """List the most connected architectural hub files and symbols in the repository."""
    kg, _ = _load_graph()
    bounded = max(1, min(int(limit), 100))
    ranked = sorted(kg.nodes.keys(), key=lambda nid: (-len(kg.adjacency[nid]), nid))[:bounded]
    return {
        "count": len(ranked),
        "hubs": [kg.describe(nid) for nid in ranked],
    }


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
