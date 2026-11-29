"""Native command-line interface for DeepPanda's offline AST knowledge graph (`python -m graphify.cli`)."""

from __future__ import annotations

import argparse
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
from tools.build_local_graph import write_graph  # noqa: E402


def _load(graph_path: Path) -> tuple[KnowledgeGraph, dict[str, Any]]:
    resolved = graph_path.expanduser().resolve()
    default_path = (ROOT_DIR / "graphify-out" / "graph.json").resolve()
    if not resolved.is_file():
        if resolved != default_path:
            raise FileNotFoundError(f"Belirtilen grafik dosyası bulunamadı: {graph_path}")
        write_graph(ROOT_DIR, force=True)
    raw = json.loads(resolved.read_text(encoding="utf-8"))
    return KnowledgeGraph(raw), raw.get("metadata", {})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="graphify",
        description="DeepPanda yerel Python AST bilgi grafiği CLI aracı",
    )
    parser.add_argument(
        "--graph",
        type=Path,
        default=ROOT_DIR / "graphify-out" / "graph.json",
        help="graph.json dosya yolu",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status", help="Grafik düğüm, kenar ve dosya istatistiklerini gösterir")

    p_build = sub.add_parser("build", help="Yerel Python AST grafiğini yeniden üretir")
    p_build.add_argument("--root", type=Path, default=ROOT_DIR)
    p_build.add_argument("--force", action="store_true", default=True)

    p_search = sub.add_parser("search", help="Dosya, sınıf veya fonksiyon arar")
    p_search.add_argument("query", help="Aranacak terim")
    p_search.add_argument("--limit", type=int, default=20)

    p_nb = sub.add_parser("neighbors", help="Bir düğümün komşu import ve sembol bağlantılarını listeler")
    p_nb.add_argument("node", help="Düğüm kimliği veya etiketi")
    p_nb.add_argument("--depth", type=int, default=1)
    p_nb.add_argument("--relation", default="")
    p_nb.add_argument("--limit", type=int, default=25)

    p_path = sub.add_parser("path", help="İki dosya/sembol arasındaki en kısa bağımlılık yolunu bulur")
    p_path.add_argument("source", help="Kaynak düğüm")
    p_path.add_argument("target", help="Hedef düğüm")
    p_path.add_argument("--max-hops", type=int, default=6)

    p_hubs = sub.add_parser("hubs", help="En yüksek bağlantılı mimari merkez düğümleri listeler")
    p_hubs.add_argument("--limit", type=int, default=20)

    args = parser.parse_args(argv)

    if args.cmd == "build":
        gp, rp, graph = write_graph(args.root, force=args.force)
        out: dict[str, Any] = {
            "status": "built",
            "graph_path": str(gp),
            "report_path": str(rp),
            "nodes": len(graph["nodes"]),
            "edges": len(graph["links"]),
            "metadata": graph["metadata"],
        }
    else:
        kg, meta = _load(args.graph)
        if args.cmd == "status":
            out = {
                "graph_path": str(args.graph),
                "nodes": len(kg.nodes),
                "edges": len(kg.edges),
                "metadata": meta,
            }
        elif args.cmd == "search":
            ids = kg.find(args.query, limit=max(1, min(args.limit, 100)))
            out = {"query": args.query, "count": len(ids), "matches": [kg.describe(i) for i in ids]}
        elif args.cmd == "neighbors":
            nid = kg.resolve(args.node)
            out = kg.neighbors(
                nid,
                depth=max(1, min(args.depth, 3)),
                relation=args.relation.strip() or None,
                limit=max(1, min(args.limit, 100)),
            )
        elif args.cmd == "path":
            src = kg.resolve(args.source)
            dst = kg.resolve(args.target)
            route = kg.shortest_path(src, dst, max_hops=max(1, min(args.max_hops, 12)))
            out = {
                "source": kg.describe(src),
                "target": kg.describe(dst),
                "found": route is not None,
                "path": [kg.describe(n) for n in route] if route else [],
            }
        else:
            ranked = sorted(kg.nodes.keys(), key=lambda nid: (-len(kg.adjacency[nid]), nid))[
                : max(1, min(args.limit, 100))
            ]
            out = {"count": len(ranked), "hubs": [kg.describe(n) for n in ranked]}

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
