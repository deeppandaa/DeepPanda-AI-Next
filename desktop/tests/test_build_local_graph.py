from __future__ import annotations

import json
import tempfile
from pathlib import Path
from unittest import TestCase

from app.plugins.graphify import GraphifyPlugin

from tools.build_local_graph import build_graph, write_graph


class LocalGraphTests(TestCase):
    def test_graph_indexes_local_imports_and_definitions_without_source_text(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            package = root / "backend" / "app"
            plugins = package / "plugins"
            plugins.mkdir(parents=True)
            (package / "__init__.py").write_text("", encoding="utf-8")
            (package / "main.py").write_text(
                "from app.plugins import graphify\n\n"
                "PRIVATE_LITERAL = 'must not be copied into graph'\n"
                "def start():\n    return graphify\n",
                encoding="utf-8",
            )
            (plugins / "__init__.py").write_text("", encoding="utf-8")
            (plugins / "graphify.py").write_text(
                "class GraphifyPlugin:\n    pass\n",
                encoding="utf-8",
            )

            graph = build_graph(root)
            serialized = json.dumps(graph)
            self.assertNotIn("PRIVATE_LITERAL", serialized)
            self.assertNotIn("must not be copied", serialized)
            self.assertIn(
                ("file:backend/app/main.py", "file:backend/app/plugins/graphify.py", "imports"),
                {
                    (edge["source"], edge["target"], edge["relation"])
                    for edge in graph["links"]
                },
            )
            self.assertIn("GraphifyPlugin", {node["label"] for node in graph["nodes"]})
            self.assertEqual(graph["metadata"]["source_files"], 4)

    def test_graph_skips_invalid_python_and_generated_directories(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            root.joinpath("ok.py").write_text("def run(): pass\n", encoding="utf-8")
            root.joinpath("bad.py").write_text("def invalid(:\n", encoding="utf-8")
            generated = root / "node_modules"
            generated.mkdir()
            (generated / "ignored.py").write_text("def leaked(): pass\n", encoding="utf-8")
            runtime = root / "runtimes" / "stdlib"
            runtime.mkdir(parents=True)
            (runtime / "ignored.py").write_text("def runtime_symbol(): pass\n", encoding="utf-8")

            graph = build_graph(root)
            self.assertEqual(graph["metadata"]["source_files"], 1)
            self.assertEqual(graph["metadata"]["skipped_files"], [{"path": "bad.py", "reason": "SyntaxError"}])
            labels = {node["label"] for node in graph["nodes"]}
            self.assertNotIn("leaked", labels)
            self.assertNotIn("runtime_symbol", labels)

    def test_existing_graph_is_not_overwritten_without_force(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            graph_path, report_path, _ = write_graph(root)
            before_graph = graph_path.read_bytes()
            before_report = report_path.read_bytes()
            with self.assertRaises(FileExistsError):
                write_graph(root)
            self.assertEqual(graph_path.read_bytes(), before_graph)
            self.assertEqual(report_path.read_bytes(), before_report)
            write_graph(root, force=True)
            self.assertEqual(graph_path.read_bytes(), before_graph)

    def test_graphify_plugin_can_query_generated_local_graph(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "app.py"
            source.write_text("def entrypoint():\n    return 'local'\n", encoding="utf-8")
            graph_path, _report_path, _graph = write_graph(root)

            summary = GraphifyPlugin(graph_path).summary({})
            matches = GraphifyPlugin(graph_path).query({"query": "entrypoint"})
            self.assertEqual(summary["nodes"], 2)
            self.assertEqual(matches["matches"][0]["label"], "entrypoint")
