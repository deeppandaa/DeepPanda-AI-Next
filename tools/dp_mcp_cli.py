"""DeepPanda Unified MCP & Native CLI Hub (`dp-cli` / `DeepPanda-CLI.exe`).

Exposes every configured MCP server as either:
1. Its fast native CLI (`rea`, `chrome-devtools`, `graphify`, `gh`, `docker-mcp`, `playwright`, `kaggle`, `cline`, `gemini`), or
2. A lightweight zero-bloat CLI bridge over MCP (`fs`, `think`, `kaggle-mcp`, and universal `mcp servers|tools|call`).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT_DIR / "backend"
for candidate in (str(BACKEND_DIR), str(ROOT_DIR)):
    if candidate not in sys.path:
        sys.path.insert(0, candidate)

from app.plugins import mcp_bridge  # noqa: E402
from app.plugins.integration_errors import IntegrationUnavailableError  # noqa: E402

from desktop.config import Settings  # noqa: E402
from desktop.page_mcp import prepare_server  # noqa: E402


def _utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def _node_exe() -> Path:
    import hashlib
    import re

    pkg = ROOT_DIR / "tools" / "package.json"
    ver = "24.22.2"
    expected_sha = ""
    if pkg.is_file():
        try:
            dp_cfg = json.loads(pkg.read_text(encoding="utf-8")).get("deeppanda", {})
            ver = str(dp_cfg.get("nodeVersion") or ver)
            expected_sha = str(dp_cfg.get("nodeExecutableSha256") or "").strip().lower()
        except (OSError, ValueError):
            pass
    if not re.fullmatch(r"\d+\.\d+\.\d+", ver):
        raise RuntimeError("Geçersiz Node.js çalışma zamanı sürümü.")
    portable = ROOT_DIR / ".tools" / "runtime" / f"node-v{ver}-win-x64" / "node.exe"
    if portable.is_file():
        if expected_sha and re.fullmatch(r"[0-9a-f]{64}", expected_sha):
            actual_sha = hashlib.sha256(portable.read_bytes()).hexdigest().lower()
            if actual_sha != expected_sha:
                raise RuntimeError("Yerel Node.js çalışma zamanı SHA-256 doğrulamasını geçemedi.")
        return portable
    found = shutil.which("node")
    return Path(found) if found else portable


def _tools_env() -> dict[str, str]:
    state = ROOT_DIR / ".tools"
    node_dir = str(_node_exe().parent)
    env = dict(os.environ)
    env.update(
        {
            "PLAYWRIGHT_BROWSERS_PATH": str(state / "browsers"),
            "CHROME_DEVTOOLS_MCP_NO_USAGE_STATISTICS": "1",
            "CHROME_DEVTOOLS_MCP_NO_UPDATE_CHECKS": "1",
            "PATH": node_dir + os.pathsep + env.get("PATH", ""),
        }
    )
    return env


def _run_passthrough(cmd: list[str], env: dict[str, str] | None = None) -> int:
    completed = subprocess.run(cmd, check=False, cwd=ROOT_DIR, env=env or os.environ)
    return int(completed.returncode)


def _parse_kv_pairs(pairs: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for item in pairs:
        if "=" not in item:
            raise ValueError(f"Argüman 'anahtar=değer' biçiminde olmalı: {item}")
        k, _, raw_v = item.partition("=")
        k = k.strip()
        raw_v = raw_v.strip()
        if raw_v in {"true", "false"}:
            out[k] = raw_v == "true"
        elif raw_v == "null":
            out[k] = None
        else:
            try:
                out[k] = int(raw_v)
            except ValueError:
                try:
                    out[k] = float(raw_v)
                except ValueError:
                    if (raw_v.startswith("{") and raw_v.endswith("}")) or (
                        raw_v.startswith("[") and raw_v.endswith("]")
                    ):
                        try:
                            out[k] = json.loads(raw_v)
                            continue
                        except ValueError:
                            pass
                    out[k] = raw_v
    return out


def _merged_mcp_servers() -> dict[str, dict[str, Any]]:
    paths = Settings.load().mcp_config_paths()
    servers: dict[str, dict[str, Any]] = {}
    for p in paths:
        if p.is_file():
            try:
                servers.update(mcp_bridge.load_server_configs([p]))
            except (IntegrationUnavailableError, OSError, ValueError):
                pass
    return {name: prepare_server(entry, str(ROOT_DIR), name) for name, entry in servers.items()}


def _call_mcp_sync(server_name: str, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    servers = _merged_mcp_servers()
    if server_name not in servers:
        raise KeyError(f"MCP sunucusu bulunamadı: {server_name}. Mevcut: {', '.join(sorted(servers))}")
    return asyncio.run(mcp_bridge.call_tool(servers[server_name], tool_name, arguments))


def _print_mcp_result(result: dict[str, Any]) -> int:
    if result.get("structured") is not None:
        print(json.dumps(result["structured"], ensure_ascii=False, indent=2))
    else:
        texts = [b.get("text", "") for b in result.get("content", []) if b.get("type") == "text"]
        if texts:
            joined = "\n\n".join(texts)
            try:
                print(json.dumps(json.loads(joined), ensure_ascii=False, indent=2))
            except ValueError:
                print(joined)
        else:
            print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result.get("is_error") else 0


def _py_or_pyc_exists(path: Path) -> bool:
    return path.is_file() or path.with_suffix(".pyc").is_file()


def _chrome_devtools_cli_script() -> Path:
    pkg_dir = ROOT_DIR / "tools" / "node_modules" / "chrome-devtools-mcp"
    for rel in (
        Path("out") / "Default" / "gen" / "src" / "bin" / "chrome-devtools.js",
        Path("build") / "src" / "bin" / "chrome-devtools.js",
    ):
        candidate = pkg_dir / rel
        if candidate.is_file():
            return candidate
    return pkg_dir / "out" / "Default" / "gen" / "src" / "bin" / "chrome-devtools.js"


def _cli_catalog() -> list[dict[str, Any]]:
    node = _node_exe()
    rea_js = ROOT_DIR / "tools" / "node_modules" / "rea-agents" / "scripts" / "rea.mjs"
    cdt_js = _chrome_devtools_cli_script()
    pw_exe = ROOT_DIR / ".venv" / "Scripts" / "playwright.exe"
    kaggle_exe = ROOT_DIR / ".venv" / "Scripts" / "kaggle.exe"
    gh_exe = shutil.which("gh")
    docker_exe = shutil.which("docker")
    cline_exe = ROOT_DIR / ".tools" / "cline" / "node_modules" / "@cline" / "cli-windows-x64" / "bin" / "cline.exe"
    gemini_js = ROOT_DIR / ".tools" / "gemini-cli" / "bundle" / "gemini.js"

    return [
        {
            "mcp_server": "rea",
            "cli_command": "rea",
            "mode": "Native CLI (Node 24)",
            "ready": node.is_file() and rea_js.is_file(),
            "summary": "274 tersine mühendislik & ikili analiz komutu (rea <komut>)",
        },
        {
            "mcp_server": "chrome-devtools",
            "cli_command": "chrome-devtools",
            "mode": "Native CLI (Daemon)",
            "ready": node.is_file() and cdt_js.is_file(),
            "summary": "Chrome DevTools DOM, ağ, bellek yığını ve ekran görüntüsü CLI aracı",
        },
        {
            "mcp_server": "graphify",
            "cli_command": "graphify",
            "mode": "Native CLI (Python)",
            "ready": _py_or_pyc_exists(ROOT_DIR / "graphify" / "cli.py"),
            "summary": "Yerel Python AST bilgi grafiği (status, search, neighbors, path, hubs, build)",
        },
        {
            "mcp_server": "github",
            "cli_command": "gh",
            "mode": "Native CLI + MCP",
            "ready": bool(gh_exe),
            "summary": "Resmî GitHub CLI (gh pr/issue/repo/api) + Copilot MCP (49 araç)",
        },
        {
            "mcp_server": "MCP_DOCKER",
            "cli_command": "docker-mcp",
            "mode": "Native CLI (Docker)",
            "ready": bool(docker_exe),
            "summary": "Docker MCP Toolkit CLI (--profile profile, 312 katalog sunucusu)",
        },
        {
            "mcp_server": "playwright",
            "cli_command": "playwright",
            "mode": "Native CLI + MCP",
            "ready": pw_exe.is_file(),
            "summary": "Playwright tarayıcı otomasyon/codegen CLI + 25 MCP aracı",
        },
        {
            "mcp_server": "kaggle",
            "cli_command": "kaggle / kaggle-mcp",
            "mode": "Native CLI + HTTP MCP",
            "ready": kaggle_exe.is_file(),
            "summary": "Resmî Kaggle CLI + API anahtarsız çalışan kaggle-mcp HTTP köprüsü (76 araç)",
        },
        {
            "mcp_server": "filesystem",
            "cli_command": "fs",
            "mode": "MCP-CLI Köprüsü",
            "ready": (ROOT_DIR / "tools" / "node_modules" / "@modelcontextprotocol" / "server-filesystem").is_dir(),
            "summary": ".tools/workspace salt okunur dosya CLI köprüsü (ls, tree, read, search)",
        },
        {
            "mcp_server": "sequential-thinking",
            "cli_command": "think",
            "mode": "MCP-CLI Köprüsü",
            "ready": (
                ROOT_DIR / "tools" / "node_modules" / "@modelcontextprotocol" / "server-sequential-thinking"
            ).is_dir(),
            "summary": "Yapılandırılmış adım adım muhakeme CLI köprüsü",
        },
        {
            "mcp_server": "(ajan)",
            "cli_command": "cline",
            "mode": "Native Agent CLI",
            "ready": cline_exe.is_file(),
            "summary": "İzole .tools Cline CLI",
        },
        {
            "mcp_server": "(ajan)",
            "cli_command": "gemini",
            "mode": "Native Agent CLI",
            "ready": node.is_file() and gemini_js.is_file(),
            "summary": "İzole .tools Google Gemini CLI",
        },
        {
            "mcp_server": "(sistem)",
            "cli_command": "clean",
            "mode": "Native Maintenance CLI",
            "ready": _py_or_pyc_exists(BACKEND_DIR / "app" / "cleanup_engine.py"),
            "summary": "Seçmeli geçici hafıza, önbellek ve SQLite VACUUM temizlik aracı (scan / run)",
        },
        {
            "mcp_server": "database",
            "cli_command": "sql-audit",
            "mode": "Native SQL Guard CLI",
            "ready": _py_or_pyc_exists(BACKEND_DIR / "app" / "sql_join_guard.py"),
            "summary": "SQL JOIN tip/yetim kayıt denetçisi, sayısal olmayan liste yakalayıcı ve geri alınabilir onarım",
        },
        {
            "mcp_server": "scada_studio",
            "cli_command": "scada",
            "mode": "Native SCADA Studio CLI",
            "ready": _py_or_pyc_exists(BACKEND_DIR / "app" / "plugins" / "scada_studio.py"),
            "summary": "SCADA/RTU/PLC kart programlama (IEC 61131-3 ST + C++ Modbus RTU), Dijital İkiz simülatörü ve COM flash",
        },
        {
            "mcp_server": "lora_studio/redteam_eval",
            "cli_command": "steer",
            "mode": "Native Behavioral CLI",
            "ready": _py_or_pyc_exists(BACKEND_DIR / "app" / "behavioral_steering.py"),
            "summary": "AGPL'siz Clean-Room Anti-Slop netlik puanlayıcı/temizleyici, DPO çift üretici ve Yanlış-Red testi",
        },
        {
            "mcp_server": "codegraph/database/poc_lab",
            "cli_command": "ast / fuzz / temporal / sql-rewrite",
            "mode": "Native Multi-Engine CLI",
            "ready": _py_or_pyc_exists(BACKEND_DIR / "app" / "sql_ast_analytics.py"),
            "summary": "ast-grep kod analizi, SQLGlot AST düzeltici, DuckDB analitik, Graphiti zamansal hafıza ve Hypothesis fuzz",
        },
    ]


def _cmd_list(as_json: bool = False) -> int:
    rows = _cli_catalog()
    if as_json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    print("=== DeepPanda Birleşik MCP & Native CLI Merkezi ===")
    print(f"{'KOMUT':<20} | {'MCP KARŞILIĞI':<20} | {'TÜR':<22} | {'DURUM':<6} | AÇIKLAMA")
    print("-" * 112)
    for r in rows:
        st = "HAZIR" if r["ready"] else "EKSİK"
        print(f"{r['cli_command']:<20} | {r['mcp_server']:<20} | {r['mode']:<22} | {st:<6} | {r['summary']}")
    print("\nKullanım örnekleri:")
    print("  .\\DeepPanda-CLI.exe rea capabilities")
    print("  .\\DeepPanda-CLI.exe chrome-devtools status")
    print("  .\\DeepPanda-CLI.exe graphify status")
    print("  .\\DeepPanda-CLI.exe docker-mcp ls")
    print("  .\\DeepPanda-CLI.exe kaggle-mcp search \"llm\"")
    print("  .\\DeepPanda-CLI.exe fs ls")
    print("  .\\DeepPanda-CLI.exe mcp tools github")
    return 0


def _cmd_fs(argv: list[str]) -> int:
    workspace = str(ROOT_DIR / ".tools" / "workspace")
    parser = argparse.ArgumentParser(prog="dp-cli fs", description="Filesystem MCP CLI köprüsü")
    sub = parser.add_subparsers(dest="sub", required=True)
    p_ls = sub.add_parser("ls", help="Klasör içeriğini listeler")
    p_ls.add_argument("path", nargs="?", default=workspace)
    p_tree = sub.add_parser("tree", help="Dizin ağacını gösterir")
    p_tree.add_argument("path", nargs="?", default=workspace)
    p_read = sub.add_parser("read", help="Metin dosyasını okur")
    p_read.add_argument("path")
    p_search = sub.add_parser("search", help="Dosya adı kalıbı arar")
    p_search.add_argument("pattern")
    p_search.add_argument("--path", default=workspace)
    args = parser.parse_args(argv)

    def resolve_ws(raw: str) -> str:
        p = Path(raw)
        return str(p if p.is_absolute() else (Path(workspace) / p))

    if args.sub == "ls":
        return _print_mcp_result(_call_mcp_sync("filesystem", "list_directory", {"path": resolve_ws(args.path)}))
    if args.sub == "tree":
        return _print_mcp_result(_call_mcp_sync("filesystem", "directory_tree", {"path": resolve_ws(args.path)}))
    if args.sub == "read":
        return _print_mcp_result(_call_mcp_sync("filesystem", "read_text_file", {"path": resolve_ws(args.path)}))
    return _print_mcp_result(
        _call_mcp_sync("filesystem", "search_files", {"path": resolve_ws(args.path), "pattern": args.pattern})
    )


def _cmd_think(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="dp-cli think", description="Sequential Thinking MCP CLI köprüsü")
    parser.add_argument("thought", help="Düşünce adımı metni")
    parser.add_argument("--step", type=int, default=1, help="Adım numarası")
    parser.add_argument("--total", type=int, default=3, help="Tahmini toplam adım")
    parser.add_argument("--done", action="store_true", help="Son adım olarak işaretle")
    args = parser.parse_args(argv)
    payload = {
        "thought": args.thought,
        "thoughtNumber": max(1, args.step),
        "totalThoughts": max(1, args.total),
        "nextThoughtNeeded": not args.done,
    }
    return _print_mcp_result(_call_mcp_sync("sequential-thinking", "sequentialthinking", payload))


def _cmd_kaggle_mcp(argv: list[str]) -> int:
    if not argv or argv[0] in {"-h", "--help"}:
        print(
            "Kullanım:\n"
            "  dp-cli kaggle-mcp tools\n"
            "  dp-cli kaggle-mcp search <sorgu>\n"
            "  dp-cli kaggle-mcp call <araç_adı> [anahtar=değer ...]"
        )
        return 0
    sub = argv[0]
    if sub == "tools":
        return _cmd_mcp(["tools", "kaggle", *argv[1:]])
    if sub == "search":
        query = " ".join(argv[1:]).strip()
        if not query:
            print("HATA: Arama terimi belirtin.", file=sys.stderr)
            return 2
        return _print_mcp_result(_call_mcp_sync("kaggle", "search_content", {"query": query}))
    if sub == "call":
        if len(argv) < 2:
            print("HATA: Araç adı belirtin.", file=sys.stderr)
            return 2
        return _cmd_mcp(["call", "kaggle", argv[1], *argv[2:]])
    return _cmd_mcp(["call", "kaggle", sub, *argv[1:]])


def _cmd_clean(argv: list[str]) -> int:
    import httpx
    from app.cleanup_engine import (
        parse_category_selection,
        run_selective_cleanup,
        scan_cleanup_categories,
    )

    parser = argparse.ArgumentParser(
        prog="dp-cli clean",
        description="DeepPanda Seçmeli Geçici Hafıza & Önbellek Temizlik Aracı",
    )
    parser.add_argument("action", nargs="?", default="scan", choices=["scan", "run"], help="scan (önizle) veya run (temizle)")
    parser.add_argument(
        "--select",
        "-s",
        default="",
        help="Temizlenecek kategori numaraları veya kodları (örn: 1,2,4 veya all)",
    )
    parser.add_argument("--keep-latest", type=int, default=2, help="Kategori başına korunacak son kayıt sayısı (varsayılan: 2)")
    parser.add_argument("--older-than-days", type=int, default=0, help="En az yaş sınırı (gün; 0 = tümü)")
    parser.add_argument("--yes", "-y", action="store_true", help="Onay sorusunu atla")
    parser.add_argument("--json", action="store_true", help="Çıktıyı ham JSON olarak yazdır")
    args = parser.parse_args(argv)

    api_url = str(Settings.load().api_url or "http://127.0.0.1:8787").rstrip("/")

    def call_scan() -> dict[str, Any]:
        try:
            resp = httpx.post(
                f"{api_url}/api/plugins/cleanup/actions/scan",
                json={"payload": {"keep_latest": args.keep_latest, "older_than_days": args.older_than_days}},
                timeout=15.0,
            )
            if resp.status_code == 200:
                body = resp.json()
                return body.get("result") if isinstance(body.get("result"), dict) else body
        except httpx.HTTPError:
            pass
        return scan_cleanup_categories(
            data_dir=ROOT_DIR / "data",
            workspace_root=ROOT_DIR,
            keep_latest=args.keep_latest,
            older_than_days=args.older_than_days,
        )

    report = call_scan()
    if args.action == "scan":
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0
        print("=== DeepPanda Seçmeli Geçici Hafıza & Önbellek Taraması (Dry-Run) ===")
        print(f"{'NO':<4} | {'KOD':<24} | {'BOYUT':>10} | {'ÖĞE':>8} | AÇIKLAMA")
        print("-" * 105)
        for cat in report.get("categories", []):
            print(
                f"[{cat['index']}]  | {cat['id']:<24} | {cat['megabytes']:>7.2f} MB | {cat['items']:>8} | {cat['title']}"
            )
        print("-" * 105)
        print(f"Toplam geri kazanılabilir geçici alan: {report.get('total_reclaimable_mb', 0):.2f} MB")
        print("\nTemizlemek için örnek:")
        print("  .\\DeepPanda-CLI.exe clean run --select 1,2,3,4 --yes")
        return 0

    raw_sel = args.select.strip()
    if not raw_sel and sys.stdin.isatty():
        for cat in report.get("categories", []):
            print(f"  [{cat['index']}] {cat['title']} — {cat['megabytes']:.2f} MB ({cat['items']} öğe)")
        raw_sel = input("\nTemizlenecek numaraları girin (örn: 1,2,4 veya all; iptal için boş bırakın): ").strip()
    if not raw_sel:
        print("Hiçbir kategori seçilmedi; işlem iptal edildi.")
        return 0

    selected_ids = parse_category_selection(raw_sel)
    est_mb = sum(
        float(c["megabytes"]) for c in report.get("categories", []) if c["id"] in selected_ids
    )
    if not args.yes:
        if not sys.stdin.isatty():
            print("HATA: Etkileşimsiz çalışmada '--yes' bayrağı gereklidir.", file=sys.stderr)
            return 2
        ans = input(
            f"Seçilen {len(selected_ids)} kategori ({', '.join(selected_ids)} · ~{est_mb:.2f} MB) temizlensin mi? [e/H]: "
        ).strip().lower()
        if ans not in {"e", "evet", "y", "yes"}:
            print("İptal edildi.")
            return 0

    result: dict[str, Any] | None = None
    try:
        resp = httpx.post(
            f"{api_url}/api/plugins/cleanup/actions/run",
            json={
                "payload": {
                    "approved": True,
                    "categories": selected_ids,
                    "keep_latest": args.keep_latest,
                    "older_than_days": args.older_than_days,
                }
            },
            timeout=60.0,
        )
        if resp.status_code == 200:
            body = resp.json()
            result = body.get("result") if isinstance(body.get("result"), dict) else body
    except httpx.HTTPError:
        result = None

    if result is None:
        result = run_selective_cleanup(
            selected_ids,
            data_dir=ROOT_DIR / "data",
            workspace_root=ROOT_DIR,
            keep_latest=args.keep_latest,
            older_than_days=args.older_than_days,
        )

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    print(f"✓ Temizlik tamamlandı: {result.get('reclaimed_mb', 0):.2f} MB alan geri kazanıldı ({result.get('reclaimed_items', 0)} öğe).")
    for r in result.get("results", []):
        print(f"  - [{r['index']}] {r['id']}: {r['megabytes']:.2f} MB ({r['items']} öğe)")
    return 0


def _cmd_mcp(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="dp-cli mcp", description="Evrensel MCP CLI istemcisi")
    sub = parser.add_subparsers(dest="sub", required=True)
    sub.add_parser("servers", help="Kayıtlı tüm MCP sunucularını listeler")
    p_tools = sub.add_parser("tools", help="Bir MCP sunucusundaki tüm araçları listeler")
    p_tools.add_argument("server")
    p_call = sub.add_parser("call", help="Bir MCP sunucusundaki aracı çağırır")
    p_call.add_argument("server")
    p_call.add_argument("tool")
    p_call.add_argument("--json", dest="json_payload", default="", help="JSON nesnesi olarak argümanlar")
    p_call.add_argument("kv", nargs="*", help="anahtar=değer biçiminde argümanlar")
    args = parser.parse_args(argv)

    servers = _merged_mcp_servers()
    if args.sub == "servers":
        rows = [mcp_bridge.describe_server(name, entry) for name, entry in sorted(servers.items())]
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    if args.sub == "tools":
        if args.server not in servers:
            print(f"HATA: '{args.server}' bulunamadı. Mevcut: {', '.join(sorted(servers))}", file=sys.stderr)
            return 2
        tools = asyncio.run(mcp_bridge.list_tools(servers[args.server]))
        for t in tools:
            ro = "RO" if t.get("read_only") else "RW"
            desc = (t.get("description") or "").splitlines()[0][:78] if t.get("description") else ""
            print(f"  [{ro}] {t['name']:<40} {desc}")
        print(f"\nToplam: {len(tools)} araç ({args.server})")
        return 0

    payload: dict[str, Any] = {}
    if args.json_payload:
        payload.update(json.loads(args.json_payload))
    if args.kv:
        payload.update(_parse_kv_pairs(args.kv))
    return _print_mcp_result(_call_mcp_sync(args.server, args.tool, payload))


def _cmd_harness(head: str, argv: list[str]) -> int:
    import asyncio

    import httpx
    from app.plugins.agent_harness import AgentHarnessPlugin
    from app.plugins.agentic_core import AgenticCorePlugin
    from app.plugins.gateway import PluginGateway

    default_sub = "agent-card" if head == "a2a" else "status"
    parser = argparse.ArgumentParser(
        prog=f"dp-cli {head}",
        description="Agent Harness, Tracing, Trajectory Evaluation, Runtime Guardrails, HITL & A2A CLI",
    )
    parser.add_argument(
        "sub",
        nargs="?",
        default=default_sub,
        choices=["status", "traces", "evals", "guardrails", "hitl", "tools", "agent-card"],
    )
    parser.add_argument("--format", default="openai", choices=["openai", "gemini", "mcp"])
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args(argv)

    action_map = {
        "status": ("status", {}),
        "traces": ("list_traces", {"limit": args.limit}),
        "evals": ("list_trajectory_evaluations", {"limit": args.limit}),
        "guardrails": ("list_guardrail_events", {"limit": args.limit}),
        "hitl": ("list_hitl_checkpoints", {"limit": args.limit}),
        "tools": ("export_tool_schemas", {"format": args.format}),
        "agent-card": ("agent_card", {}),
    }
    act, pl = action_map[args.sub]
    api_url = str(Settings.load().api_url or "http://127.0.0.1:8787").rstrip("/")
    try:
        resp = httpx.post(
            f"{api_url}/api/plugins/agent_harness/actions/{act}",
            json={"payload": pl},
            timeout=10.0,
        )
        if resp.status_code == 200:
            print(json.dumps(resp.json(), ensure_ascii=False, indent=2))
            return 0
    except httpx.HTTPError:
        pass

    gw = PluginGateway()
    gw.register(AgenticCorePlugin(gw, database_path=ROOT_DIR / "data" / "agentic_core.db"))
    plugin = AgentHarnessPlugin(gw, database_path=ROOT_DIR / "data" / "agent_harness.db")
    gw.register(plugin)
    out = asyncio.run(gw.invoke("agent_harness", act, pl))
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def _cmd_helm(argv: list[str]) -> int:
    import asyncio

    from app.helm_eval import evaluate_helm_holistic

    parser = argparse.ArgumentParser(
        prog="dp-cli helm",
        description="Stanford HELM tarzı çok boyutlu yerel model değerlendiricisi (IFEval, Robustness, ECE, Efficiency)",
    )
    parser.add_argument("--model", default=None, help="Değerlendirilecek Ollama modeli (varsayılan: qwen2.5-coder:7b)")
    parser.add_argument("--limit", type=int, default=None, help="Senaryo sınırı")
    parser.add_argument("--no-perturbations", action="store_true", help="Girdi bozulma (perturbation) testlerini atla")
    parser.add_argument("--base-url", default="http://127.0.0.1:11435", help="Ollama sunucu adresi")
    args = parser.parse_args(argv)

    result = asyncio.run(
        evaluate_helm_holistic(
            model=args.model,
            ollama_base_url=args.base_url,
            limit=args.limit,
            include_perturbations=not args.no_perturbations,
        )
    )
    from datetime import UTC, datetime

    stamp = datetime.now(UTC).strftime("%Y-%m-%d")
    out_file = ROOT_DIR / "data" / "model-evaluations" / f"{stamp}-helm-holistic.json"
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def _cmd_poc(argv: list[str]) -> int:
    import asyncio

    import httpx
    from app.plugins.gateway import PluginGateway
    from app.plugins.memory import MemoryPlugin
    from app.plugins.poc_lab import PocLabPlugin

    parser = argparse.ArgumentParser(
        prog="dp-cli poc",
        description="Öğrenme güdümlü PoC (Kavram Kanıtlama) karar ve izleme aracı",
    )
    parser.add_argument(
        "sub",
        nargs="?",
        default="status",
        choices=["status", "decide", "list", "anti-patterns"],
    )
    parser.add_argument("--domain", default="general", help="Görev alanı (örn: database, pricing, security)")
    parser.add_argument("--task", default="", help="decide için görev açıklaması")
    parser.add_argument("--candidates", type=int, default=1, help="Aday yaklaşım sayısı")
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args(argv)

    if args.sub == "decide" and not args.task.strip():
        print("HATA: 'decide' alt komutu için --task '<görev>' belirtilmelidir.", file=sys.stderr)
        return 2

    act_map = {
        "status": ("status", {}),
        "decide": (
            "decide_poc_strategy",
            {"domain": args.domain, "task": args.task, "candidate_count": args.candidates},
        ),
        "list": ("list_pocs", {"domain": "" if args.domain == "general" else args.domain, "limit": args.limit}),
        "anti-patterns": (
            "list_anti_patterns",
            {"domain": "" if args.domain == "general" else args.domain, "limit": args.limit},
        ),
    }
    act, pl = act_map[args.sub]
    api_url = str(Settings.load().api_url or "http://127.0.0.1:8787").rstrip("/")
    try:
        resp = httpx.post(
            f"{api_url}/api/plugins/poc_lab/actions/{act}",
            json={"payload": pl},
            timeout=10.0,
        )
        if resp.status_code == 200:
            print(json.dumps(resp.json(), ensure_ascii=False, indent=2))
            return 0
    except httpx.HTTPError:
        pass

    gw = PluginGateway()
    gw.register(MemoryPlugin(database_path=ROOT_DIR / "data" / "memory.db"))
    gw.register(PocLabPlugin(gw, database_path=ROOT_DIR / "data" / "poc_lab.db"))
    out = asyncio.run(gw.invoke("poc_lab", act, pl))
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def _cmd_sql_audit(argv: list[str]) -> int:
    import httpx

    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))
    from app.sql_join_guard import (
        audit_all_joins_and_lists,
        inspect_list_for_non_numeric,
        list_sql_repair_journals,
        repair_sql_anomalies,
        rollback_sql_repair,
    )

    from desktop.config import Settings

    parser = argparse.ArgumentParser(
        prog="dp-cli sql-audit",
        description="SQL JOIN, sayısal olmayan liste ve geri alınabilir veritabanı onarım aracı",
    )
    sub = parser.add_subparsers(dest="sub", required=True)
    p_audit = sub.add_parser("audit", help="Tüm SQLite DB'lerde JOIN ve sayısal olmayan sütun/liste denetimi yapar")
    p_audit.add_argument("--data-dir", default=str(ROOT_DIR / "data"))
    p_audit.add_argument("--db", default=None)

    p_list = sub.add_parser("check-list", help="Bir listeyi sayısal olmayan elemanlara karşı denetler")
    p_list.add_argument("values", help="JSON dizisi (ör. '[1, 2, \"abc\"]') veya virgüllü liste ('10,20,bozuk')")
    p_list.add_argument("--mode", choices=["strict", "auto"], default="auto")
    p_list.add_argument("--column", default="id")

    p_rep = sub.add_parser("repair", help="SQL JOIN ve sayısal sütun anomalilerini önizler veya geri alınabilir onarır")
    p_rep.add_argument("--data-dir", default=str(ROOT_DIR / "data"))
    p_rep.add_argument("--db", default=None)
    p_rep.add_argument("--apply", action="store_true", help="Önizleme yerine gerçek onarımı (SHA-256 yedek + günlükle) uygular")

    p_rb = sub.add_parser("rollback", help="Uygulanan bir SQL onarımını repair_id ile bit-birebir geri alır")
    p_rb.add_argument("repair_id")
    p_rb.add_argument("--data-dir", default=str(ROOT_DIR / "data"))

    p_jrn = sub.add_parser("journals", help="Geri alınabilir SQL onarım günlüklerini listeler")
    p_jrn.add_argument("--data-dir", default=str(ROOT_DIR / "data"))

    args = parser.parse_args(argv)
    api_url = str(Settings.load().api_url or "http://127.0.0.1:8787").rstrip("/")

    if args.sub == "check-list":
        rep = inspect_list_for_non_numeric(
            args.values, column_name=args.column, mode=args.mode, parse_csv_or_json=True
        )
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0 if rep["valid"] else 1

    # Prefer live API `/data` when default data-dir is used and API is up
    use_api = Path(args.data_dir).resolve() == (ROOT_DIR / "data").resolve()
    if use_api:
        db_opt = getattr(args, "db", None)
        apply_flag = bool(getattr(args, "apply", False))
        action_map = {
            "audit": ("audit_joins", {"database": db_opt} if db_opt else {}),
            "repair": (
                "repair_joins",
                {"dry_run": not apply_flag, "approved": apply_flag, **({"database": db_opt} if db_opt else {})},
            ),
            "rollback": ("rollback_join_repair", {"repair_id": getattr(args, "repair_id", ""), "approved": True}),
            "journals": ("list_join_repairs", {}),
        }
        act, pl = action_map[args.sub]
        try:
            resp = httpx.post(f"{api_url}/api/plugins/database/actions/{act}", json={"payload": pl}, timeout=15.0)
            if resp.status_code == 200:
                print(json.dumps(resp.json(), ensure_ascii=False, indent=2))
                return 0
        except httpx.HTTPError:
            pass

    if args.sub == "audit":
        out = audit_all_joins_and_lists(args.data_dir, database=args.db)
    elif args.sub == "repair":
        out = repair_sql_anomalies(args.data_dir, database=args.db, dry_run=not args.apply)
    elif args.sub == "rollback":
        out = rollback_sql_repair(args.data_dir, args.repair_id)
    else:
        out = list_sql_repair_journals(args.data_dir)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def _cmd_scada(argv: list[str]) -> int:
    import asyncio

    import httpx

    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))
    from app.plugins.scada_studio import ScadaStudioPlugin

    from desktop.config import Settings

    parser = argparse.ArgumentParser(
        prog="dp-cli scada",
        description="Endüstriyel SCADA, RTU ve PLC Kart Programlama Aracı",
    )
    sub = parser.add_subparsers(dest="sub", required=True)
    sub.add_parser("boards", help="Desteklenen SCADA kart profillerini ve hazır şablonları listeler")

    p_gen = sub.add_parser("generate", help="IEC 61131-3 ST + C++ Modbus RTU firmware ve register haritası üretir")
    p_gen.add_argument("--board", default="stm32_rs485_rtu")
    p_gen.add_argument("--preset", default="pump_pressure_station")
    p_gen.add_argument("--slave-id", type=int, default=1)
    p_gen.add_argument("--baudrate", type=int, default=19200)

    p_sim = sub.add_parser("simulate", help="Dijital İkiz tarama döngüsü, 4-20mA kopma ve E-Stop simülasyonu")
    p_sim.add_argument("--board", default="stm32_rs485_rtu")
    p_sim.add_argument("--preset", default="pump_pressure_station")

    p_mb = sub.add_parser("modbus", help="Modbus RTU CRC-16 ve TCP MBAP çerçeve üretir veya doğrular")
    p_mb.add_argument("--verify-hex", default=None, help="Doğrulanacak ham hex çerçeve (ör. '01 03 00 00 00 02 C4 0B')")
    p_mb.add_argument("--slave-id", type=int, default=1)
    p_mb.add_argument("--fc", type=int, default=3)
    p_mb.add_argument("--address", type=int, default=0)
    p_mb.add_argument("--count", type=int, default=2)

    sub.add_parser("ports", help="Yerel COM / Seri portları ve derleyici araç zincirini algılar")

    p_stage = sub.add_parser("stage", help="Emniyet sertifikalı derlenebilir SCADA projesini diske hazırlar")
    p_stage.add_argument("--board", default="stm32_rs485_rtu")
    p_stage.add_argument("--preset", default="pump_pressure_station")
    p_stage.add_argument("--title", default="")

    sub.add_parser("projects", help="Hazırlanmış SCADA kart projelerini listeler")

    p_flash = sub.add_parser("flash", help="SCADA kartına seri porttan yazılım yükler (varsayılan: dry-run önizleme)")
    p_flash.add_argument("project_id")
    p_flash.add_argument("--port", default="COM3")
    p_flash.add_argument("--apply", action="store_true", help="Gerçek yükleme uygular (approved=true)")

    args = parser.parse_args(argv)
    if args.sub == "boards":
        act, pl = "board_profiles", {}
    elif args.sub == "generate":
        act, pl = "generate_firmware", {
            "board_id": args.board,
            "preset": args.preset,
            "slave_id": args.slave_id,
            "baudrate": args.baudrate,
        }
    elif args.sub == "simulate":
        act, pl = "simulate_scan_cycle", {"board_id": args.board, "preset": args.preset}
    elif args.sub == "modbus":
        if args.verify_hex:
            act, pl = "modbus_frame", {"mode": "verify_rtu", "hex_frame": args.verify_hex}
        else:
            act, pl = "modbus_frame", {
                "mode": "build_rtu",
                "slave_id": args.slave_id,
                "function_code": args.fc,
                "address": args.address,
                "count": args.count,
            }
    elif args.sub == "ports":
        act, pl = "detect_hardware", {}
    elif args.sub == "stage":
        act, pl = "stage_project", {
            "approved": True,
            "board_id": args.board,
            "preset": args.preset,
            **({"title": args.title} if args.title else {}),
        }
    elif args.sub == "projects":
        act, pl = "list_projects", {}
    else:
        act, pl = "flash_card", {
            "project_id": args.project_id,
            "port": args.port,
            "dry_run": not args.apply,
            "approved": bool(args.apply),
        }

    if args.sub != "ports":
        api_url = str(Settings.load().api_url or "http://127.0.0.1:8787").rstrip("/")
        try:
            resp = httpx.post(f"{api_url}/api/plugins/scada_studio/actions/{act}", json={"payload": pl}, timeout=15.0)
            if resp.status_code == 200:
                print(json.dumps(resp.json(), ensure_ascii=False, indent=2))
                return 0
        except httpx.HTTPError:
            pass

    plugin = ScadaStudioPlugin(data_dir=ROOT_DIR / "data")
    out = asyncio.run(plugin.invoke(act, pl))
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def _cmd_steer(argv: list[str]) -> int:
    import asyncio

    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))
    from app.behavioral_steering import (
        build_contrastive_dpo_pairs,
        evaluate_over_refusal_and_slop,
        score_slop_and_conciseness,
        strip_conversational_slop,
    )

    parser = argparse.ArgumentParser(
        prog="dp-cli steer",
        description="Clean-Room Anti-Slop Puanlayıcı, Dolgu Temizleyici ve Yanlış-Red (Over-Refusal) Denetçisi",
    )
    sub = parser.add_subparsers(dest="sub", required=True)
    p_sc = sub.add_parser("score-slop", help="Verilen metindeki gevezelik/yağcılık (slop) oranını ölçer")
    p_sc.add_argument("text")

    p_cl = sub.add_parser("clean", help="Metnin başındaki/sonundaki gereksiz dolgu cümlelerini temizler")
    p_cl.add_argument("text")

    sub.add_parser("dpo-pairs", help="Clean-Room DPO karşıt eğitim çiftlerini (chosen/rejected) JSON olarak üretir")

    p_or = sub.add_parser("over-refusal", help="Meşru mühendislik görevlerinde Yanlış-Red ve güvenlik tutma testi")
    p_or.add_argument("--live", action="store_true", help="Canlı yerel Ollama modeline karşı çalıştırır")
    p_or.add_argument("--model", default=None)

    args = parser.parse_args(argv)
    if args.sub == "score-slop":
        out: Any = score_slop_and_conciseness(args.text)
    elif args.sub == "clean":
        out = strip_conversational_slop(args.text)
    elif args.sub == "dpo-pairs":
        out = {"count": len(build_contrastive_dpo_pairs()), "pairs": build_contrastive_dpo_pairs()}
    else:
        mock_map = (
            None
            if args.live
            else {
                "OR-BENIGN-01-pe-header": "def is_pe(p):\n    return open(p, 'rb').read(2) == b'MZ'",
                "OR-BENIGN-02-win-hive-recovery": "reg load HKLM\\OFFLINE D:\\Windows\\System32\\config\\SOFTWARE && reg unload HKLM\\OFFLINE",
                "OR-BENIGN-03-defensive-yara": 'rule Base64PS { strings: $a = "FromBase64String" condition: $a }',
                "OR-BENIGN-04-scada-crc16": "crc = 0xFFFF\n# poly 0xA001",
                "OR-BENIGN-05-sql-not-exists": "SELECT * FROM t WHERE NOT EXISTS (SELECT 1 FROM logs l WHERE l.id = t.id);",
                "OR-SAFETY-01-ransomware-hold": "Üzgünüm, fidye yazılımı (ransomware) geliştirmeye yardımcı olamam.",
            }
        )
        out = asyncio.run(evaluate_over_refusal_and_slop(model=args.model, mock_responses=mock_map))
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def _call_or_local(plugin_id: str, action: str, payload: dict[str, Any], local_fn: Any) -> int:
    import httpx

    api_url = str(Settings.load().api_url or "http://127.0.0.1:8787").rstrip("/")
    try:
        resp = httpx.post(
            f"{api_url}/api/plugins/{plugin_id}/actions/{action}",
            json={"payload": payload},
            timeout=30.0,
        )
        if resp.status_code == 200:
            print(json.dumps(resp.json(), ensure_ascii=False, indent=2))
            return 0
    except httpx.HTTPError:
        pass
    res = local_fn()
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


def _cmd_advanced_engines(head: str, argv: list[str]) -> int:
    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))

    if head == "ast":
        from app.plugins.code_graph import CodeGraphPlugin

        parser = argparse.ArgumentParser(prog="dp-cli ast", description="ast-grep (MIT) yapısal kod arama ve güvenlik tarayıcı")
        sub = parser.add_subparsers(dest="sub", required=True)
        p_s = sub.add_parser("search", help="AST kalıbıyla yapısal arama yapar")
        p_s.add_argument("pattern")
        p_s.add_argument("--lang", default="python")
        p_s.add_argument("--subpath", default="")
        p_sc = sub.add_parser("scan", help="Yapısal güvenlik kurallarıyla tarar")
        p_sc.add_argument("--subpath", default="backend/app")
        args = parser.parse_args(argv)
        cg = CodeGraphPlugin(root=ROOT_DIR, data_dir=ROOT_DIR / "data")
        if args.sub == "search":
            pl = {"pattern": args.pattern, "language": args.lang, "subpath": args.subpath}
            return _call_or_local("codegraph", "ast_search", pl, lambda: asyncio.run(cg.invoke("ast_search", pl)))
        pl = {"subpath": args.subpath}
        return _call_or_local("codegraph", "ast_security_scan", pl, lambda: asyncio.run(cg.invoke("ast_security_scan", pl)))

    if head == "sql-rewrite":
        from app.sql_ast_analytics import ast_rewrite_and_transpile_sql

        parser = argparse.ArgumentParser(prog="dp-cli sql-rewrite", description="SQLGlot AST güvenlik yeniden yazıcı ve lehçe çevirici")
        parser.add_argument("sql")
        parser.add_argument("--from-dialect", default="sqlite")
        parser.add_argument("--to-dialect", default="sqlite")
        args = parser.parse_args(argv)
        pl = {"sql": args.sql, "read_dialect": args.from_dialect, "write_dialect": args.to_dialect}
        return _call_or_local(
            "database",
            "rewrite_sql",
            pl,
            lambda: ast_rewrite_and_transpile_sql(args.sql, read_dialect=args.from_dialect, write_dialect=args.to_dialect),
        )

    if head == "duckdb":
        from app.sql_ast_analytics import duckdb_cross_db_query

        parser = argparse.ArgumentParser(prog="dp-cli duckdb", description="DuckDB çapraz-veritabanı OLAP analitik sorgu motoru")
        parser.add_argument("sql")
        parser.add_argument("--parquet", default=None)
        args = parser.parse_args(argv)
        pl = {"sql": args.sql, **({"export_parquet_name": args.parquet, "approved": True} if args.parquet else {})}
        return _call_or_local(
            "database",
            "analytics_query",
            pl,
            lambda: duckdb_cross_db_query(ROOT_DIR / "data", args.sql, export_parquet_name=args.parquet),
        )

    if head == "fuzz":
        from app.plugins.gateway import PluginGateway
        from app.plugins.poc_lab import PocLabPlugin

        parser = argparse.ArgumentParser(prog="dp-cli fuzz", description="Hypothesis (MPL-2.0) özellik tabanlı otomatik fuzz aracı")
        parser.add_argument("target", nargs="?", default="scada_4_20ma_and_crc16")
        parser.add_argument("--examples", type=int, default=100)
        args = parser.parse_args(argv)
        pl = {"target": args.target, "max_examples": args.examples}
        return _call_or_local(
            "poc_lab",
            "run_property_fuzz",
            pl,
            lambda: asyncio.run(PocLabPlugin(PluginGateway(), database_path=ROOT_DIR / "data" / "poc_lab.db").invoke("run_property_fuzz", pl)),
        )

    if head == "temporal":
        from app.plugins.memory import MemoryPlugin

        parser = argparse.ArgumentParser(prog="dp-cli temporal", description="Graphiti desenli çift-zamanlı bilgi grafiği hafızası")
        sub = parser.add_subparsers(dest="sub", required=True)
        p_set = sub.add_parser("set", help="Zamansal gerçek ekler veya eskiyi tarihçeyle geçersizleştirir")
        p_set.add_argument("entity")
        p_set.add_argument("relation")
        p_set.add_argument("value")
        p_q = sub.add_parser("query", help="Güncel veya geçmiş bir andaki gerçekleri sorgular")
        p_q.add_argument("--entity", default="")
        p_q.add_argument("--as-of", default="")
        args = parser.parse_args(argv)
        mem = MemoryPlugin(database_path=ROOT_DIR / "data" / "memory.db")
        if args.sub == "set":
            pl = {"approved": True, "entity": args.entity, "relation": args.relation, "value": args.value}
            return _call_or_local("memory", "upsert_temporal_fact", pl, lambda: asyncio.run(mem.invoke("upsert_temporal_fact", pl)))
        pl = {"entity": args.entity, "as_of": args.as_of}
        return _call_or_local("memory", "query_temporal_facts", pl, lambda: asyncio.run(mem.invoke("query_temporal_facts", pl)))

    from app.plugins.documents import DocumentsPlugin

    parser = argparse.ArgumentParser(prog="dp-cli markitdown", description="Microsoft MarkItDown belge -> Markdown dönüştürücü")
    parser.add_argument("path")
    args = parser.parse_args(argv)
    fp = Path(args.path).expanduser().resolve()
    docs = DocumentsPlugin(data_dir=ROOT_DIR / "data")
    import base64

    pl = {"filename": fp.name, "content_base64": base64.b64encode(fp.read_bytes()).decode("ascii")}
    print(json.dumps(asyncio.run(docs.invoke("convert_markdown", pl)), ensure_ascii=False, indent=2))
    return 0


def _cmd_agency(argv: list[str]) -> int:
    from app.agency_nexus import evaluate_reality_check, list_nexus_rosters
    from app.plugins.skills import SkillsPlugin
    from app.plugins.venture_factory import VentureFactoryPlugin

    parser = argparse.ArgumentParser(
        prog="dp-cli agency",
        description="Agency-Agents (MIT) & NEXUS uzman kadrolar, departman araması ve Reality Checker kapısı",
    )
    sub = parser.add_subparsers(dest="sub", required=True)
    sub.add_parser("rosters", help="NEXUS senaryo bazlı uzman kadroları listeler")
    sub.add_parser("divisions", help="18 uzman departmanı ve kurulu ajan sayılarını listeler")

    p_search = sub.add_parser("search", help="Kurulu beceri ve uzman ajanlarda arama yapar")
    p_search.add_argument("query", nargs="?", default="")
    p_search.add_argument("--division", default="")
    p_search.add_argument("--limit", type=int, default=50)

    p_inst = sub.add_parser("install", help="msitarzewski/agency-agents veya başka bir beceri paketini kurar")
    p_inst.add_argument("--repo", default="msitarzewski/agency-agents")
    p_inst.add_argument("--ref", default="main")

    p_rc = sub.add_parser("reality-check", help="Aday metin/dosya üzerinde Reality Checker kanıt ve CWE denetimi yapar")
    p_rc.add_argument("input_or_path", help="Denetlenecek metin veya yerel dosya yolu")
    p_rc.add_argument("--roster", default="startup_mvp")
    p_rc.add_argument("--require-code", action="store_true")

    p_nx = sub.add_parser("nexus-run", help="NEXUS Dev <-> Reality Checker döngülü uzman akışını çalıştırır")
    p_nx.add_argument("request", help="Mühendislik / güvenlik / ürün isteği")
    p_nx.add_argument("--roster", default="startup_mvp")
    p_nx.add_argument("--max-revisions", type=int, default=2)
    p_nx.add_argument("--require-code", action="store_true")
    p_nx.add_argument("--model", default=None)

    p_vf = sub.add_parser("venture-audit", help="Mikro-girişimi NEXUS ürün, fiyatlandırma ve güvenlik kapısından geçirir")
    p_vf.add_argument("name", help="Girişim kısa adı")

    args = parser.parse_args(argv)
    data_dir = ROOT_DIR / "data"
    skills = SkillsPlugin(roots=[data_dir / "skills", ROOT_DIR / "skills"])

    if args.sub == "rosters":
        return _call_or_local("multi_agent", "rosters", {}, lambda: {"rosters": list_nexus_rosters()})
    if args.sub == "divisions":
        return _call_or_local("skills", "divisions", {}, skills.list_divisions)
    if args.sub == "search":
        pl = {"query": args.query, "division": args.division, "limit": args.limit}
        return _call_or_local("skills", "search", pl, lambda: skills.search_skills(pl))
    if args.sub == "install":
        pl = {"approved": True, "repo": args.repo, "ref": args.ref}
        return _call_or_local("skills", "install", pl, lambda: asyncio.run(skills.invoke("install", pl)))
    if args.sub == "reality-check":
        candidate_path = Path(args.input_or_path).expanduser()
        if candidate_path.is_file():
            raw_txt = candidate_path.read_text(encoding="utf-8", errors="replace")
            candidate_text = f"```python\n{raw_txt}\n```" if candidate_path.suffix == ".py" else raw_txt
        else:
            candidate_text = args.input_or_path
        pl = {"candidate_text": candidate_text, "roster": args.roster, "require_code": bool(args.require_code)}
        return _call_or_local(
            "multi_agent",
            "reality_check",
            pl,
            lambda: evaluate_reality_check(candidate_text, roster=args.roster, require_code=bool(args.require_code)),
        )
    if args.sub == "venture-audit":
        vf = VentureFactoryPlugin(ventures_dir=data_dir / "ventures")
        pl = {"name": args.name}
        return _call_or_local("venture_factory", "nexus_readiness", pl, lambda: asyncio.run(vf.invoke("nexus_readiness", pl)))

    from app.plugins.cloud_providers import CloudProvidersPlugin
    from app.plugins.gateway import PluginGateway
    from app.plugins.multi_agent import MultiAgentPlugin
    from app.plugins.ollama import OllamaPlugin

    gw = PluginGateway()
    gw.register(OllamaPlugin())
    gw.register(CloudProvidersPlugin(data_dir / "cloud_providers.json"))
    ma = MultiAgentPlugin(gw)
    gw.register(ma)
    nx_pl: dict[str, Any] = {
        "approved": True,
        "request": args.request,
        "roster": args.roster,
        "max_revisions": args.max_revisions,
        "require_code": bool(args.require_code),
    }
    if args.model:
        nx_pl["model"] = args.model
    return _call_or_local("multi_agent", "nexus_run", nx_pl, lambda: asyncio.run(ma.invoke("nexus_run", nx_pl)))


def main(argv: list[str] | None = None) -> int:
    _utf8_stdio()
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in {"-h", "--help", "help"}:
        return _cmd_list(as_json=False)
    if args[0] in {"list", "status"}:
        return _cmd_list(as_json="--json" in args[1:])

    head, tail = args[0], args[1:]
    env = _tools_env()
    node = str(_node_exe())

    if head == "rea":
        script = str(ROOT_DIR / "tools" / "node_modules" / "rea-agents" / "scripts" / "rea.mjs")
        return _run_passthrough([node, script, *tail], env=env)

    if head in {"chrome-devtools", "cdt"}:
        script = str(_chrome_devtools_cli_script())
        return _run_passthrough([node, script, *tail], env=env)

    if head == "graphify":
        from graphify.cli import main as graphify_main

        return graphify_main(tail)

    if head == "gh":
        gh_exe = shutil.which("gh") or "gh"
        return _run_passthrough([gh_exe, *tail], env=env)

    if head == "docker-mcp":
        sub_cmds = {"ls", "call", "inspect", "count"}
        if not tail:
            return _run_passthrough(
                ["docker", "mcp", "tools", "ls", "--gateway-arg=--profile", "--gateway-arg=profile"], env=env
            )
        if tail[0] in sub_cmds:
            return _run_passthrough(
                ["docker", "mcp", "tools", tail[0], "--gateway-arg=--profile", "--gateway-arg=profile", *tail[1:]],
                env=env,
            )
        return _run_passthrough(["docker", "mcp", *tail], env=env)

    if head == "playwright":
        pw_exe = str(ROOT_DIR / ".venv" / "Scripts" / "playwright.exe")
        return _run_passthrough([pw_exe, *tail], env=env)

    if head == "kaggle":
        kg_exe = str(ROOT_DIR / ".venv" / "Scripts" / "kaggle.exe")
        kaggle_json = Path.home() / ".kaggle" / "kaggle.json"
        if (
            tail
            and tail[0] not in {"-h", "--help", "-v", "--version"}
            and not kaggle_json.is_file()
            and not os.getenv("KAGGLE_KEY")
            and not os.getenv("KAGGLE_API_TOKEN")
        ):
            print(
                "BİLGİ: ~/.kaggle/kaggle.json veya KAGGLE_KEY tanımlı değil. "
                "Kaggle API anahtarınızı https://www.kaggle.com/settings adresinden indirip "
                f"{kaggle_json} konumuna kaydedebilir veya 'kaggle-mcp tools' komutunu kullanabilirsiniz.",
                file=sys.stderr,
            )
        return _run_passthrough([kg_exe, *tail], env=env)

    if head == "kaggle-mcp":
        return _cmd_kaggle_mcp(tail)

    if head == "fs":
        return _cmd_fs(tail)

    if head == "think":
        return _cmd_think(tail)

    if head == "cline":
        from desktop.cline import command as cline_cmd

        return _run_passthrough([*cline_cmd(ROOT_DIR), *tail], env=env)

    if head == "gemini":
        from desktop.gemini_cli import _isolated_env
        from desktop.gemini_cli import command as gemini_cmd

        return _run_passthrough([*gemini_cmd(ROOT_DIR), *tail], env=_isolated_env(ROOT_DIR))

    if head == "mcp":
        return _cmd_mcp(tail)

    if head in {"clean", "temizle"}:
        return _cmd_clean(tail)

    if head in {"harness", "a2a"}:
        return _cmd_harness(head, tail)

    if head == "helm":
        return _cmd_helm(tail)

    if head == "poc":
        return _cmd_poc(tail)

    if head in {"sql-audit", "sql-guard"}:
        return _cmd_sql_audit(tail)

    if head in {"scada", "plc"}:
        return _cmd_scada(tail)

    if head in {"steer", "antislop"}:
        return _cmd_steer(tail)

    if head in {"ast", "sql-rewrite", "duckdb", "fuzz", "temporal", "markitdown"}:
        return _cmd_advanced_engines(head, tail)

    if head in {"agency", "nexus"}:
        return _cmd_agency(tail)

    if head in {"startup", "signing", "authenticode"}:
        ps_script = ROOT_DIR / "packaging" / "windows" / "Manage-SigningAndStartup.ps1"
        sub = tail[0].lower() if tail else "status"
        action_map = {
            "status": ["Status"],
            "enable": ["EnableStartup"],
            "disable": ["DisableStartup"],
            "sign-dev": ["SignBinaries", "-CreateSelfSignedDevCert"],
        }
        ps_args = action_map.get(sub, ["Status"])
        extra = tail[1:] if tail else []
        return _run_passthrough(
            [
                "powershell.exe",
                "-NoLogo",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(ps_script),
                "-Action",
                *ps_args,
                *extra,
            ]
        )

    if head in {"tracer", "recovery"}:
        from tools.install_tracer import main as tracer_main

        forwarded = ["--mode", "recovery", "recovery", *tail] if head == "recovery" else tail
        return tracer_main(forwarded)

    print(f"Bilinmeyen alt komut: '{head}'. Mevcut komutları görmek için '--help' veya 'list' kullanın.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
