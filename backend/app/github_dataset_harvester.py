"""License-Verified GitHub Open-Source Dataset & Algorithm Harvester for Sovereign Cortex.

Fetches permissive-licensed (`MIT`, `Apache-2.0`, `BSD-2-Clause`, `BSD-3-Clause`, `0BSD`,
`Unlicense`, `CC0-1.0`) instruction datasets and pure-Python algorithm repositories from GitHub,
rejects copyleft (`GPL`, `AGPL`, `LGPL`) or unlicensed sources, validates Python AST & stdlib
purity, transforms code into DeepPanda's `DP-PureCode v1` dialect, and persists deduplicated
training samples into `<native_brain>/github_datasets/github_corpus.jsonl`.
"""

from __future__ import annotations

import ast
import hashlib
import io
import json
import os
import re
import subprocess  # nosec B404
import sys
import urllib.error
import urllib.request
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.data_paths import resolve_native_brain_dir
from app.sovereign_cortex import (
    analyze_dp_code_signature,
    canonicalize_to_dp_purecode,
    normalize_chat_prompt_key,
    record_self_reflection,
)

ALLOWED_SPDX_LICENSES: frozenset[str] = frozenset(
    {
        "MIT",
        "Apache-2.0",
        "BSD-2-Clause",
        "BSD-3-Clause",
        "0BSD",
        "Unlicense",
        "CC0-1.0",
    }
)

_FORBIDDEN_CALL_PATTERNS = re.compile(
    r"\b(?:os\.system|subprocess\.Popen|eval\s*\(|exec\s*\(|ctypes\.windll|shutil\.rmtree)\b"
)

CURATED_GITHUB_SOURCES: tuple[dict[str, str], ...] = (
    {
        "id": "turkish_code_instructions",
        "repo": "alztrk/turkish-code-instructions",
        "kind": "jsonl",
        "branch": "main",
        "path": "output/dataset.jsonl",
        "description": "MIT lisanslı Türkçe Python kodlama talimatları, mimari kalıplar ve en iyi pratikler veri seti.",
    },
    {
        "id": "keon_algorithms",
        "repo": "keon/algorithms",
        "kind": "zip_py",
        "branch": "main",
        "path": "algorithms/",
        "description": "MIT lisanslı saf Python veri yapıları ve algoritmalar koleksiyonu (graf, DP, arama, sıralama, ağaç, sıkıştırma).",
    },
    {
        "id": "thealgorithms_python_core",
        "repo": "TheAlgorithms/Python",
        "kind": "curated_raw_py",
        "branch": "master",
        "path": "sorts,searches,graphs,ciphers,hashes,data_structures,strings",
        "description": "MIT lisanslı TheAlgorithms/Python çekirdek algoritmaları.",
    },
)

_THEALGORITHMS_RAW_FILES: tuple[tuple[str, str], ...] = (
    ("sorts/quick_sort.py", "hizli siralama quick sort algoritmasi"),
    ("sorts/merge_sort.py", "birlestirmeli siralama merge sort algoritmasi"),
    ("sorts/heap_sort.py", "yigin siralamasi heap sort algoritmasi"),
    ("searches/binary_search.py", "ikili arama binary search algoritmasi"),
    ("graphs/breadth_first_search.py", "genislik oncelikli graf arama bfs algoritmasi"),
    ("graphs/depth_first_search.py", "derinlik oncelikli graf arama dfs algoritmasi"),
    ("ciphers/caesar_cipher.py", "sezar sifreleme caesar cipher modulu"),
    ("ciphers/xor_cipher.py", "xor sifreleme ve cozme modulu"),
    ("hashes/djb2.py", "djb2 metin karmasi hash algoritmasi"),
    ("strings/knuth_morris_pratt.py", "kmp alt dizgi arama knuth morris pratt algoritmasi"),
    ("strings/levenshtein_distance.py", "levenshtein metin duzenleme mesafesi algoritmasi"),
    ("dynamic_programming/knapsack.py", "sirt cantasi knapsack dinamik programlama algoritmasi"),
    ("dynamic_programming/longest_common_subsequence.py", "en uzun ortak alt dizi lcs algoritmasi"),
    ("data_structures/trie/trie.py", "trie on ek agaci veri yapisi"),
    ("data_structures/disjoint_set/disjoint_set.py", "ayrik kume union find veri yapisi"),
)

_CATEGORY_TR_MAP: dict[str, str] = {
    "array": "dizi",
    "arrays": "dizi",
    "backtrack": "geri izleme",
    "backtracking": "geri izleme",
    "bfs": "genislik oncelikli arama",
    "bit": "bit manipulasyonu",
    "bit_manipulation": "bit manipulasyonu",
    "compression": "sikistirma",
    "data_structures": "veri yapisi",
    "dfs": "derinlik oncelikli arama",
    "dp": "dinamik programlama",
    "dynamic_programming": "dinamik programlama",
    "graph": "graf",
    "greedy": "acgozlu algoritma",
    "heap": "yigin heap",
    "linkedlist": "bagli liste",
    "linked_list": "bagli liste",
    "map": "sozluk hash haritasi",
    "maths": "matematik",
    "matrix": "matris",
    "queues": "kuyruk",
    "search": "arama",
    "set": "kume",
    "sort": "siralama",
    "stack": "yigin stack",
    "strings": "metin isleme",
    "tree": "agac",
}


def _resolve_github_token() -> str:
    for env_key in ("GITHUB_TOKEN", "GH_TOKEN"):
        val = os.getenv(env_key, "").strip()
        if val:
            return val
    try:
        proc = subprocess.run(  # nosec B603 B607
            ["gh", "auth", "token"],
            capture_output=True,
            text=True,
            timeout=3.0,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
    except OSError:
        pass
    return ""


def _http_get_bytes(url: str, token: str = "", timeout_s: float = 25.0, max_bytes: int = 18_000_000) -> bytes:
    if not url.startswith(("https://api.github.com/", "https://raw.githubusercontent.com/", "https://codeload.github.com/")):
        raise ValueError(f"Yalnızca resmi GitHub HTTPS uç noktalarına izin verilir: {url}")
    headers = {
        "User-Agent": "DeepPanda-Sovereign-Harvester/1.5",
        "Accept": "application/vnd.github+json" if "api.github.com" in url else "*/*",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers, method="GET")  # nosec B310
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:  # nosec B310
        return resp.read(max_bytes)


def verify_github_repo_license(repo: str, token: str = "") -> dict[str, Any]:
    """Verify repository exists on GitHub and carries an approved permissive SPDX license."""
    clean_repo = str(repo or "").strip().strip("/")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", clean_repo):
        raise ValueError(f"Geçersiz GitHub depo adı biçimi ('owner/repo' beklenir): {clean_repo}")
    raw = _http_get_bytes(f"https://api.github.com/repos/{clean_repo}", token=token, timeout_s=12.0)
    meta = json.loads(raw.decode("utf-8", errors="replace"))
    lic_obj = meta.get("license") or {}
    spdx = str(lic_obj.get("spdx_id") or "").strip()
    if spdx not in ALLOWED_SPDX_LICENSES:
        raise ValueError(
            f"GitHub deposu '{clean_repo}' ticari uyumlu açık lisansa sahip değil (tespit edilen: {spdx or 'YOK'}). "
            f"Yalnızca {sorted(ALLOWED_SPDX_LICENSES)} lisanslı veri setleri kabul edilir."
        )
    return {
        "repo": str(meta.get("full_name") or clean_repo),
        "license": spdx,
        "stars": int(meta.get("stargazers_count") or 0),
        "default_branch": str(meta.get("default_branch") or "main"),
    }


def _is_stdlib_pure_and_safe(py_code: str) -> bool:
    if len(py_code) < 45 or len(py_code) > 3600:
        return False
    if _FORBIDDEN_CALL_PATTERNS.search(py_code) or "input(" in py_code:
        return False
    try:
        tree = ast.parse(py_code)
    except SyntaxError:
        return False
    stdlib_names = set(sys.stdlib_module_names) if hasattr(sys, "stdlib_module_names") else set()
    has_def = False
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            has_def = True
        elif isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = alias.name.split(".")[0]
                if stdlib_names and root_mod not in stdlib_names:
                    return False
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:
                return False
            if node.module:
                root_mod = node.module.split(".")[0]
                if stdlib_names and root_mod not in stdlib_names and root_mod != "__future__":
                    return False
    return has_def


def _extract_prose_summary(response_text: str) -> str:
    """Extract clean introductory Turkish explanation before code fences."""
    before_fence = response_text.split("```", 1)[0].strip()
    lines = [
        re.sub(r"^#+\s*", "", ln.strip())
        for ln in before_fence.splitlines()
        if ln.strip() and not ln.strip().startswith(("```", "|"))
    ]
    joined = " ".join(lines).strip()
    joined = re.sub(r"\s+", " ", joined)
    if 40 <= len(joined) <= 460 and joined.endswith((".", "!", "?")):
        return joined
    return ""


class GitHubDatasetHarvester:
    """Downloads, license-checks, sanitizes, and converts GitHub datasets for Sovereign Cortex."""

    def __init__(self, base_dir: Path | None = None) -> None:
        self.base_dir = resolve_native_brain_dir(base_dir)
        self.gh_dir = self.base_dir / "github_datasets"
        self.gh_dir.mkdir(parents=True, exist_ok=True)
        self.corpus_path = self.gh_dir / "github_corpus.jsonl"
        self.manifest_path = self.gh_dir / "harvest_manifest.json"

    def status(self) -> dict[str, Any]:
        manifest: dict[str, Any] = {}
        if self.manifest_path.is_file():
            try:
                manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                manifest = {}
        sample_count = 0
        task_breakdown: dict[str, int] = {}
        if self.corpus_path.is_file():
            try:
                for ln in self.corpus_path.read_text(encoding="utf-8").splitlines():
                    if ln.strip():
                        sample_count += 1
                        obj = json.loads(ln)
                        t = str(obj.get("task") or "PURECODE")
                        task_breakdown[t] = task_breakdown.get(t, 0) + 1
            except (OSError, ValueError):
                pass
        return {
            "corpus_path": str(self.corpus_path),
            "corpus_exists": self.corpus_path.is_file(),
            "total_github_samples": sample_count,
            "task_breakdown": task_breakdown,
            "allowed_licenses": sorted(ALLOWED_SPDX_LICENSES),
            "curated_sources": list(CURATED_GITHUB_SOURCES),
            "last_harvest": manifest,
        }

    def harvest(
        self,
        *,
        sources: list[str] | None = None,
        custom_repo: str = "",
        custom_jsonl_path: str = "",
        max_samples_per_source: int = 180,
    ) -> dict[str, Any]:
        token = _resolve_github_token()
        cap = max(10, min(int(max_samples_per_source), 600))

        # Load existing corpus for deduplication
        existing_records: list[dict[str, str]] = []
        seen_keys: set[tuple[str, str]] = set()
        if self.corpus_path.is_file():
            for ln in self.corpus_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                s = ln.strip()
                if not s:
                    continue
                try:
                    row = json.loads(s)
                    k = (str(row.get("task", "")), str(row.get("prompt", ""))[:200])
                    if k not in seen_keys:
                        seen_keys.add(k)
                        existing_records.append(row)
                except ValueError:
                    continue

        wanted = set(sources) if sources else {s["id"] for s in CURATED_GITHUB_SOURCES}
        harvest_reports: list[dict[str, Any]] = []
        newly_added = 0

        def _add_record(task: str, prompt: str, completion: str, repo_name: str) -> bool:
            nonlocal newly_added
            key = (task, prompt[:200])
            if key in seen_keys:
                return False
            seen_keys.add(key)
            existing_records.append(
                {
                    "task": task,
                    "prompt": prompt,
                    "completion": completion,
                    "source_repo": repo_name,
                }
            )
            newly_added += 1
            return True

        for src in CURATED_GITHUB_SOURCES:
            if src["id"] not in wanted:
                continue
            repo_name = src["repo"]
            try:
                lic_info = verify_github_repo_license(repo_name, token=token)
                branch = lic_info["default_branch"] or src["branch"]
                src_added = 0

                if src["kind"] == "jsonl":
                    raw_url = f"https://raw.githubusercontent.com/{repo_name}/{branch}/{src['path']}"
                    content = _http_get_bytes(raw_url, token=token, timeout_s=30.0).decode("utf-8", errors="ignore")
                    for line in content.splitlines():
                        if src_added >= cap:
                            break
                        if not line.strip():
                            continue
                        try:
                            item = json.loads(line)
                        except ValueError:
                            continue
                        instr = str(item.get("instruction") or item.get("prompt") or "").strip()
                        resp = str(item.get("response") or item.get("output") or item.get("completion") or "").strip()
                        if len(instr) < 8 or len(resp) < 25:
                            continue
                        # Extract Python code blocks if present
                        blocks = re.findall(r"```(?:python|py)\s*(.*?)```", resp, flags=re.DOTALL | re.IGNORECASE)
                        for blk in blocks[:1]:
                            if _is_stdlib_pure_and_safe(blk):
                                dp_code = canonicalize_to_dp_purecode(blk, task_hint=instr[:80])
                                if dp_code and analyze_dp_code_signature(dp_code)["ast_valid"]:
                                    clean_task = re.sub(r"\s+", " ", instr.split("?")[0]).strip()[:120]
                                    if _add_record(
                                        "PURECODE",
                                        f"<TASK=PURECODE> <INPUT> gorev={clean_task} <OUTPUT>",
                                        dp_code,
                                        repo_name,
                                    ):
                                        src_added += 1
                        # Also extract concise Turkish engineering Q&A prose
                        prose = _extract_prose_summary(resp)
                        if prose and "?" in instr:
                            q_part = normalize_chat_prompt_key(instr.split(".")[0])[:120]
                            if len(q_part) >= 10 and _add_record(
                                "CHAT",
                                f"<TASK=CHAT> <INPUT> mesaj={q_part} <OUTPUT>",
                                prose,
                                repo_name,
                            ):
                                src_added += 1

                elif src["kind"] == "zip_py":
                    zip_url = f"https://codeload.github.com/{repo_name}/zip/refs/heads/{branch}"
                    zbytes = _http_get_bytes(zip_url, token=token, timeout_s=35.0)
                    with zipfile.ZipFile(io.BytesIO(zbytes)) as zf:
                        for member in zf.namelist():
                            if src_added >= cap:
                                break
                            if not member.endswith(".py") or "/tests/" in member or member.endswith("__init__.py"):
                                continue
                            parts = member.split("/")
                            if len(parts) < 3 or parts[1] != "algorithms":
                                continue
                            cat_en = parts[2] if len(parts) >= 4 else "algoritma"
                            cat_tr = _CATEGORY_TR_MAP.get(cat_en, cat_en.replace("_", " "))
                            stem = Path(member).stem.replace("_", " ")
                            py_src = zf.read(member).decode("utf-8", errors="ignore")
                            if not _is_stdlib_pure_and_safe(py_src):
                                continue
                            dp_code = canonicalize_to_dp_purecode(py_src, task_hint=f"{cat_tr}_{stem}")
                            if dp_code and analyze_dp_code_signature(dp_code)["ast_valid"]:
                                intent_str = f"{cat_tr} {stem} python algoritmasi"
                                if _add_record(
                                    "PURECODE",
                                    f"<TASK=PURECODE> <INPUT> gorev={intent_str[:120]} <OUTPUT>",
                                    dp_code,
                                    repo_name,
                                ):
                                    src_added += 1

                elif src["kind"] == "curated_raw_py":
                    for rel_path, tr_intent in _THEALGORITHMS_RAW_FILES:
                        if src_added >= cap:
                            break
                        raw_url = f"https://raw.githubusercontent.com/{repo_name}/{branch}/{rel_path}"
                        try:
                            py_src = _http_get_bytes(raw_url, token=token, timeout_s=15.0).decode(
                                "utf-8", errors="ignore"
                            )
                        except (OSError, urllib.error.URLError):
                            continue
                        if not _is_stdlib_pure_and_safe(py_src):
                            continue
                        dp_code = canonicalize_to_dp_purecode(py_src[:3200], task_hint=tr_intent)
                        if (
                            dp_code
                            and analyze_dp_code_signature(dp_code)["ast_valid"]
                            and _add_record(
                                "PURECODE",
                                f"<TASK=PURECODE> <INPUT> gorev={tr_intent} <OUTPUT>",
                                dp_code,
                                repo_name,
                            )
                        ):
                            src_added += 1

                harvest_reports.append(
                    {
                        "source_id": src["id"],
                        "repo": repo_name,
                        "license": lic_info["license"],
                        "stars": lic_info["stars"],
                        "status": "ok",
                        "samples_harvested": src_added,
                    }
                )
            except Exception as exc:  # noqa: BLE001
                harvest_reports.append(
                    {
                        "source_id": src["id"],
                        "repo": repo_name,
                        "status": "error",
                        "error": str(exc)[:240],
                    }
                )

        # Optional custom GitHub repository harvest
        if custom_repo.strip():
            c_repo = custom_repo.strip()
            lic_info = verify_github_repo_license(c_repo, token=token)
            branch = lic_info["default_branch"]
            c_added = 0
            if custom_jsonl_path.strip():
                raw_url = f"https://raw.githubusercontent.com/{c_repo}/{branch}/{custom_jsonl_path.strip().lstrip('/')}"
                content = _http_get_bytes(raw_url, token=token, timeout_s=30.0).decode("utf-8", errors="ignore")
                for line in content.splitlines():
                    if c_added >= cap or not line.strip():
                        continue
                    try:
                        item = json.loads(line)
                    except ValueError:
                        continue
                    instr = str(item.get("instruction") or item.get("prompt") or "").strip()
                    resp = str(item.get("response") or item.get("output") or item.get("completion") or "").strip()
                    blocks = re.findall(r"```(?:python|py)\s*(.*?)```", resp, flags=re.DOTALL | re.IGNORECASE)
                    for blk in blocks[:1]:
                        if _is_stdlib_pure_and_safe(blk):
                            dp_code = canonicalize_to_dp_purecode(blk, task_hint=instr[:80])
                            if dp_code and _add_record(
                                "PURECODE",
                                f"<TASK=PURECODE> <INPUT> gorev={instr[:120]} <OUTPUT>",
                                dp_code,
                                c_repo,
                            ):
                                c_added += 1
            harvest_reports.append(
                {
                    "source_id": "custom_repo",
                    "repo": c_repo,
                    "license": lic_info["license"],
                    "stars": lic_info["stars"],
                    "status": "ok",
                    "samples_harvested": c_added,
                }
            )

        # Atomic write of deduplicated GitHub corpus & manifest
        tmp_corpus = self.corpus_path.with_suffix(".jsonl.tmp")
        with tmp_corpus.open("w", encoding="utf-8") as fh:
            for row in existing_records:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        tmp_corpus.replace(self.corpus_path)

        corpus_sha = hashlib.sha256(self.corpus_path.read_bytes()).hexdigest() if self.corpus_path.is_file() else ""
        manifest_data = {
            "harvested_utc": datetime.now(UTC).isoformat(),
            "newly_added_samples": newly_added,
            "total_corpus_samples": len(existing_records),
            "corpus_sha256": corpus_sha,
            "sources": harvest_reports,
        }
        self.manifest_path.write_text(json.dumps(manifest_data, ensure_ascii=False, indent=2), encoding="utf-8")
        record_self_reflection(
            action="github_dataset_harvest",
            succeeded=True,
            surprise_score=0.4 if newly_added > 0 else 0.05,
            notes=f"new={newly_added} total={len(existing_records)}",
            base_dir=self.base_dir,
        )
        return manifest_data


_GH_HARVESTER_SINGLETON: GitHubDatasetHarvester | None = None


def get_github_dataset_harvester(base_dir: Path | None = None) -> GitHubDatasetHarvester:
    global _GH_HARVESTER_SINGLETON
    target = resolve_native_brain_dir(base_dir)
    if _GH_HARVESTER_SINGLETON is None or _GH_HARVESTER_SINGLETON.base_dir != target:
        _GH_HARVESTER_SINGLETON = GitHubDatasetHarvester(base_dir=target)
    return _GH_HARVESTER_SINGLETON
