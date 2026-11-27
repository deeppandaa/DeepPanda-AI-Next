from __future__ import annotations

import logging
from functools import partial
from pathlib import Path
from typing import Any

from app.cleanup_engine import run_selective_cleanup, scan_cleanup_categories
from app.plugins.contracts import PluginManifest
from app.plugins.integration_errors import require_approval
from app.plugins.worker_lifecycle import run_thread

logger = logging.getLogger(__name__)


class CleanupPlugin:
    """Selectable, category-scoped storage & ephemeral cache cleanup plugin."""

    manifest = PluginManifest(
        plugin_id="cleanup",
        display_name="Seçmeli Hafıza & Önbellek Temizliği",
        description=(
            "Uzun süreli kullanımda şişme yapabilecek geçici proje sanal ortamlarını, pip/npm önbelleklerini, "
            "eski derleme/yedek klasörlerini, arama/görsel geçicilerini ve SQLite boş alanlarını kategori seçerek temizler."
        ),
        actions=("scan", "run"),
    )

    def __init__(
        self,
        data_dir: str | Path | None = None,
        workspace_root: str | Path | None = None,
    ) -> None:
        self.data_dir = data_dir
        self.workspace_root = workspace_root

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action == "scan":
            return await run_thread(partial(self.scan, payload), logger)
        if action == "run":
            return await run_thread(partial(self.run, payload), logger)
        raise ValueError(f"Unsupported cleanup action: {action}")

    def scan(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        data = payload or {}
        keep = data.get("keep_latest", 2)
        days = data.get("older_than_days", 0)
        if isinstance(keep, bool) or not isinstance(keep, int) or not 0 <= keep <= 100:
            raise ValueError("keep_latest 0 ile 100 arasında tam sayı olmalıdır.")
        if isinstance(days, bool) or not isinstance(days, int) or not 0 <= days <= 3650:
            raise ValueError("older_than_days 0 ile 3650 arasında tam sayı olmalıdır.")
        return scan_cleanup_categories(
            data_dir=self.data_dir,
            workspace_root=self.workspace_root,
            keep_latest=keep,
            older_than_days=days,
        )

    def run(self, payload: dict[str, Any]) -> dict[str, Any]:
        require_approval(payload, "Seçili geçici önbellek ve kayıtları temizlemek için açık onay gerekir.")
        categories = payload.get("categories")
        if categories is None:
            raise ValueError("categories (seçilen kategori listesi veya '1,2,4') zorunludur.")
        keep = payload.get("keep_latest", 2)
        days = payload.get("older_than_days", 0)
        if isinstance(keep, bool) or not isinstance(keep, int) or not 0 <= keep <= 100:
            raise ValueError("keep_latest 0 ile 100 arasında tam sayı olmalıdır.")
        if isinstance(days, bool) or not isinstance(days, int) or not 0 <= days <= 3650:
            raise ValueError("older_than_days 0 ile 3650 arasında tam sayı olmalıdır.")
        return run_selective_cleanup(
            categories,
            data_dir=self.data_dir,
            workspace_root=self.workspace_root,
            keep_latest=keep,
            older_than_days=days,
        )
