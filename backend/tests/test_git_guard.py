from __future__ import annotations

from pathlib import Path

from tools.git_guard import (
    INLINE_ALLOW_MARKER,
    check_python_ast_and_hygiene,
    install_pre_commit_hook,
    inspect_paths,
    is_forbidden_filename,
    scan_text_for_secrets,
)


def test_forbidden_filename_detection() -> None:
    assert is_forbidden_filename(".env") is not None
    assert is_forbidden_filename("deploy/.env.prod") is not None
    assert is_forbidden_filename("secrets/server.pem") is not None
    assert is_forbidden_filename("tools/license_private_key.json") is not None
    assert is_forbidden_filename("desktop/settings.ini") is not None
    assert is_forbidden_filename(".env.example") is None
    assert is_forbidden_filename(".ai-next-cloud.env.example") is None
    assert is_forbidden_filename("backend/app/main.py") is None


def test_secret_scanner_catches_tokens_and_respects_allow_marker() -> None:
    gh_token = "ghp_" + ("A1b2C3d4E5f6" * 3)
    openai_key = "sk-proj-" + ("Z9y8X7w6V5u4" * 4)
    hits = scan_text_for_secrets("backend/app/demo.py", f'TOKEN = "{gh_token}"\nKEY = "{openai_key}"\n')
    assert len(hits) == 2
    assert {h.category for h in hits} == {"SECRET"}

    allowed = scan_text_for_secrets(
        "backend/app/demo.py",
        f'TOKEN = "{gh_token}"  # {INLINE_ALLOW_MARKER}\n',
    )
    assert allowed == []


def test_python_ast_future_and_plugins_init_hygiene() -> None:
    bad_syntax = check_python_ast_and_hygiene("backend/app/broken.py", "def oops(:\n    pass\n")
    assert len(bad_syntax) == 1
    assert bad_syntax[0].category == "PYTHON_AST"

    bad_future = check_python_ast_and_hygiene(
        "backend/app/misplaced.py",
        "import os\nfrom __future__ import annotations\n",
    )
    assert len(bad_future) == 1
    assert bad_future[0].category == "PYTHON_FUTURE"

    good_future = check_python_ast_and_hygiene(
        "backend/app/clean.py",
        '"""Module docstring."""\nfrom __future__ import annotations\nimport os\n',
    )
    assert good_future == []

    good_plugin_init = check_python_ast_and_hygiene(
        "backend/app/plugins/__init__.py",
        'from app.plugins.gateway import PluginGateway\n__all__ = ["PluginGateway"]\n',
    )
    assert good_plugin_init == []

    bad_plugin_init = check_python_ast_and_hygiene(
        "backend/app/plugins/__init__.py",
        "from backend.app.plugins import memory\n",
    )
    assert len(bad_plugin_init) == 1
    assert bad_plugin_init[0].category == "PLUGIN_INIT"


def test_inspect_paths_blocks_oversized_and_env_files(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("SECRET=1\n", encoding="utf-8")
    (tmp_path / "big.bin").write_bytes(b"x" * 2048)
    (tmp_path / "ok.py").write_text("from __future__ import annotations\nX = 1\n", encoding="utf-8")

    violations = inspect_paths(
        tmp_path,
        [".env", "big.bin", "ok.py"],
        max_bytes=1024,
        run_ruff=False,
    )
    categories = {v.category for v in violations}
    assert categories == {"FORBIDDEN_FILE", "LARGE_FILE"}


def test_install_pre_commit_hook_creates_executable_script(tmp_path: Path) -> None:
    (tmp_path / ".git" / "hooks").mkdir(parents=True)
    hook = install_pre_commit_hook(tmp_path)
    assert hook.is_file()
    content = hook.read_text(encoding="utf-8")
    assert "tools/git_guard.py" in content
    assert "--staged" in content
