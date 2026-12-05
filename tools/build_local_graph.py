from __future__ import annotations

import argparse
import ast
import json
import os
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any

EXCLUDED_DIRS = frozenset({
    ".git", ".tools", ".venv", ".venv-native-brain", "__pycache__", "_tmp", "_build", "build", "data",
    "dist", "graphify-out", "models", "node_modules", "runtimes", ".pytest_cache",
})
MAX_SOURCE_FILES = 5_000


def _module_names(relative: Path) -> set[str]:
    parts = list(relative.with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts.pop()
    if not parts:
        return set()
    names = {".".join(parts)}
    if parts[:2] == ["backend", "app"]:
        names.add(".".join(parts[1:]))
    return names


def _source_paths(root: Path) -> list[Path]:
    sources: list[Path] = []
    for current, directories, filenames in os.walk(root):
        directories[:] = sorted(
            name for name in directories if name not in EXCLUDED_DIRS and not name.startswith(".venv")
        )
        current_path = Path(current)
        for name in filenames:
            path = current_path / name
            if not name.endswith(".py") or path.is_symlink():
                continue
            try:
                if not path.resolve().is_relative_to(root):
                    continue
            except (OSError, RuntimeError):
                continue
            sources.append(path)
        if len(sources) > MAX_SOURCE_FILES:
            raise ValueError(f"Source tree exceeds the {MAX_SOURCE_FILES}-file safety limit.")
    return sorted(sources)


def _project_module(root: Path, source: Path, module: str, alias: str) -> Path | None:
    relative = source.relative_to(root)
    if len(relative.parts) < 3 or relative.parts[0] != "projects":
        return None
    project_root = root / "projects" / relative.parts[1]
    parts = module.split(".") + alias.split(".")
    candidate = project_root.joinpath(*parts)
    options = (candidate.with_suffix(".py"), candidate / "__init__.py")
    return next((option for option in options if option.is_file()), None)


def build_graph(root: Path) -> dict[str, Any]:
    root = root.resolve()
    sources = _source_paths(root)
    module_paths: dict[str, list[Path]] = defaultdict(list)
    parsed: list[tuple[Path, ast.Module]] = []
    skipped: list[tuple[str, str]] = []

    for path in sources:
        relative = path.relative_to(root)
        try:
            tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=relative.as_posix())
        except (OSError, UnicodeError, SyntaxError) as error:
            skipped.append((relative.as_posix(), type(error).__name__))
            continue
        parsed.append((path, tree))
        for module in _module_names(relative):
            module_paths[module].append(path)

    nodes: list[dict[str, Any]] = []
    links: dict[tuple[str, str, str], dict[str, Any]] = {}
    source_ids: dict[Path, str] = {}
    definitions: list[tuple[Path, ast.AST, str, str]] = []

    for path, tree in parsed:
        relative = path.relative_to(root).as_posix()
        file_id = f"file:{relative}"
        source_ids[path] = file_id
        nodes.append({
            "id": file_id,
            "label": relative,
            "source_file": relative,
            "source_location": "",
            "kind": "file",
        })
        for item in ast.walk(tree):
            if isinstance(item, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                kind = "class" if isinstance(item, ast.ClassDef) else "function"
                symbol_id = f"symbol:{relative}:{item.lineno}:{kind}:{item.name}"
                nodes.append({
                    "id": symbol_id,
                    "label": item.name,
                    "source_file": relative,
                    "source_location": f"line {item.lineno}",
                    "kind": kind,
                })
                definitions.append((path, item, symbol_id, kind))
                links[(file_id, symbol_id, "defines")] = {
                    "source": file_id,
                    "target": symbol_id,
                    "relation": "defines",
                    "confidence": "exact",
                }

    def resolve(source: Path, module: str, alias: str = "") -> Path | None:
        project_local = _project_module(root, source, module, alias)
        if project_local is not None:
            return project_local
        candidate = f"{module}.{alias}" if alias else module
        matches = module_paths.get(candidate, ())
        if len(matches) == 1:
            return matches[0]
        if alias:
            matches = module_paths.get(module, ())
            if len(matches) == 1:
                return matches[0]
        return None

    for path, tree in parsed:
        source_id = source_ids[path]
        relative = path.relative_to(root)
        source_module_names = _module_names(relative)
        source_module = next(iter(sorted(source_module_names)), "")
        package = source_module.split(".")
        if relative.name != "__init__.py":
            package = package[:-1]

        for item in ast.walk(tree):
            imports: list[tuple[str, str]] = []
            if isinstance(item, ast.Import):
                imports.extend((alias.name, "") for alias in item.names)
            elif isinstance(item, ast.ImportFrom):
                base_parts = package[:max(0, len(package) - item.level + 1)] if item.level else []
                if item.module:
                    base_parts.extend(item.module.split("."))
                base = ".".join(base_parts) if item.level else (item.module or "")
                imports.extend((base, alias.name) for alias in item.names if alias.name != "*")

            for module, alias in imports:
                target_path = resolve(path, module, alias)
                if target_path is None or target_path not in source_ids or target_path == path:
                    continue
                target_id = source_ids[target_path]
                links[(source_id, target_id, "imports")] = {
                    "source": source_id,
                    "target": target_id,
                    "relation": "imports",
                    "confidence": "exact",
                }

    nodes.sort(key=lambda node: node["id"])
    ordered_links = [links[key] for key in sorted(links)]
    return {
        "metadata": {
            "generator": "DeepPanda local AST graph",
            "source_files": len(parsed),
            "skipped_files": [{"path": path, "reason": reason} for path, reason in skipped],
            "symbols": len(definitions),
        },
        "nodes": nodes,
        "links": ordered_links,
    }


def write_graph(root: Path, *, force: bool = False) -> tuple[Path, Path, dict[str, Any]]:
    root = root.resolve()
    output_dir = root / "graphify-out"
    graph_path = output_dir / "graph.json"
    report_path = output_dir / "GRAPH_REPORT.md"
    if output_dir.exists() and not output_dir.resolve().is_relative_to(root):
        raise ValueError("graphify-out must stay inside the selected repository root.")
    if not force and (graph_path.exists() or report_path.exists()):
        raise FileExistsError("Local graph output already exists; pass --force to replace it.")

    graph = build_graph(root)
    output_dir.mkdir(parents=True, exist_ok=True)
    report = (
        "# DeepPanda local source graph\n\n"
        "Generated locally from Python AST syntax. No source text is uploaded or copied into this graph. "
        "This structural index is not Graphify semantic analysis and contains no generated communities.\n\n"
        f"- Parsed Python files: {graph['metadata']['source_files']}\n"
        f"- Skipped Python files: {len(graph['metadata']['skipped_files'])}\n"
        f"- Classes/functions: {graph['metadata']['symbols']}\n"
        f"- Nodes: {len(graph['nodes'])}\n"
        f"- Edges: {len(graph['links'])}\n"
        "- Relations: exact file imports and file-to-symbol definitions\n"
    )
    temporary: list[Path] = []
    try:
        for destination, content in (
            (graph_path, json.dumps(graph, ensure_ascii=False, indent=2) + "\n"),
            (report_path, report),
        ):
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", newline="\n",
                dir=output_dir, prefix=f".{destination.name}.", suffix=".tmp", delete=False,
            ) as file:
                file.write(content)
                temporary.append(Path(file.name))
        os.replace(temporary[0], graph_path)
        temporary.pop(0)
        os.replace(temporary[0], report_path)
        temporary.pop(0)
    finally:
        for path in temporary:
            path.unlink(missing_ok=True)
    return graph_path, report_path, graph


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a local, offline Python source-structure graph.")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="Repository root (default: current directory).")
    parser.add_argument("--force", action="store_true", help="Replace existing graphify-out outputs.")
    args = parser.parse_args()
    try:
        graph_path, report_path, graph = write_graph(args.root, force=args.force)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(
        f"Local structural graph created: {graph_path}\n"
        f"Report: {report_path}\n"
        f"{graph['metadata']['source_files']} source files, "
        f"{graph['metadata']['symbols']} symbols, {len(graph['links'])} edges, "
        f"{len(graph['metadata']['skipped_files'])} skipped."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
