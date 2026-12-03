"""DeepPanda AI Next — Self-Evolution Tool Synthesizer (Canlı Eklenti Sentezleyicisi).

Bu eklenti, DeepPanda'nın çalışma anında (runtime) yeni yeteneklerini ve araç setini
otonom olarak genişletmesini sağlar. Çekirdek eklentilerin üzerine yazılması engellenir,
yalnızca geçerli asenkron Plugin sözleşmesini sağlayan modüller atomik olarak monte edilir.
"""

from __future__ import annotations

import ast
import importlib.util
import inspect
import json
import logging
import os
import re
import sys
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any

from app.data_paths import resolve_ai_data_dir
from app.plugins.contracts import Plugin, PluginManifest
from app.plugins.gateway import PluginPermissionDeniedError
from app.tenant_context import current_tenant_role

if TYPE_CHECKING:
    from app.plugins.gateway import PluginGateway

logger = logging.getLogger(__name__)

PLUGIN_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]{2,63}$")
WINDOWS_RESERVED = frozenset({
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
})
MAX_CODE_CHARS = 100_000


class SelfEvolutionApprovalRequired(Exception):
    pass


class SelfEvolutionValidationError(Exception):
    pass


class SelfEvolutionPlugin:
    manifest = PluginManifest(
        plugin_id="self_evolution",
        display_name="Self-Evolution Synthesizer",
        description=(
            "Otonom araç sentezleyici; DeepPanda'nın çalışma anında (runtime) yeni "
            "eklentiler üretmesini, test etmesini ve canlı olarak sisteme bağlamasını sağlar."
        ),
        actions=("synthesize", "list_synthesized", "remove_synthesized", "load_all"),
    )

    def __init__(self, gateway: PluginGateway, dynamic_dir: Path | None = None) -> None:
        self.gateway = gateway
        data_dir = resolve_ai_data_dir()
        self.dynamic_dir = (dynamic_dir or data_dir / "dynamic_plugins").resolve()
        self.dynamic_dir.mkdir(parents=True, exist_ok=True)
        self._meta_file = self.dynamic_dir / "synthesized_meta.json"
        self._lock = threading.Lock()
        self._protected_ids: set[str] = {
            item["id"] for item in self.gateway.list_plugins()
        } | {"self_evolution", "venture_factory", "windows_watchdog", "chat_attachments"}
        self._load_saved_plugins()

    def _is_protected(self, plugin_id: str, dynamic_meta: dict[str, Any]) -> bool:
        if plugin_id in self._protected_ids:
            return True
        existing_ids = {item["id"] for item in self.gateway.list_plugins()}
        return plugin_id in existing_ids and plugin_id not in dynamic_meta

    def _safe_plugin_path(self, plugin_id: str) -> Path:
        if not PLUGIN_ID_PATTERN.fullmatch(plugin_id) or plugin_id in WINDOWS_RESERVED:
            raise SelfEvolutionValidationError(
                f"Geçersiz plugin_id: '{plugin_id}'. Küçük harf, rakam ve alt çizgi içermeli (3-64 karakter)."
            )
        candidate = (self.dynamic_dir / f"{plugin_id}.py").resolve()
        if not candidate.is_relative_to(self.dynamic_dir):
            raise SelfEvolutionValidationError("Eklenti dosya yolu izinli dizin dışına çıkamaz.")
        return candidate

    def _load_saved_plugins(self) -> None:
        """Sunucu başladığında önceden üretilmiş dinamik eklentileri güvenli şekilde yükler."""
        with self._lock:
            meta = self._read_meta()
            for plugin_id in list(meta):
                if self._is_protected(plugin_id, meta):
                    logger.warning("Korunan çekirdek eklenti kimliği atlandı: %s", plugin_id)
                    continue
                try:
                    file_path = self._safe_plugin_path(plugin_id)
                except SelfEvolutionValidationError:
                    continue
                if file_path.is_file():
                    try:
                        self._mount_plugin_file(plugin_id, file_path)
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("Dinamik eklenti yüklenemedi %s: %s", plugin_id, exc)

    def _mount_plugin_file(self, plugin_id: str, file_path: Path) -> Plugin:
        module_name = f"app.plugins.dynamic.{plugin_id}"
        spec = importlib.util.spec_from_file_location(module_name, file_path)
        if spec is None or spec.loader is None:
            raise SelfEvolutionValidationError(f"Modül yükleme spesifikasyonu oluşturulamadı: {file_path}")

        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        try:
            spec.loader.exec_module(module)
        except Exception:
            sys.modules.pop(module_name, None)
            raise

        plugin_instance: Plugin | None = None
        for item_name in dir(module):
            item = getattr(module, item_name)
            if (
                isinstance(item, type)
                and hasattr(item, "manifest")
                and hasattr(item, "invoke")
                and getattr(item.manifest, "plugin_id", None) == plugin_id
            ):
                plugin_instance = item()
                break

        if plugin_instance is None:
            sys.modules.pop(module_name, None)
            raise SelfEvolutionValidationError(
                f"Modül içinde '{plugin_id}' kimliğine sahip geçerli bir Plugin sınıfı bulunamadı."
            )

        if not inspect.iscoroutinefunction(plugin_instance.invoke):
            sys.modules.pop(module_name, None)
            raise SelfEvolutionValidationError(
                f"'{plugin_id}' eklentisinin invoke metodu asenkron ('async def invoke') olmalıdır."
            )

        actions = getattr(plugin_instance.manifest, "actions", ())
        if (
            not isinstance(actions, (tuple, list))
            or not 1 <= len(actions) <= 32
            or any(not isinstance(a, str) or not a.strip() for a in actions)
            or len(set(actions)) != len(actions)
        ):
            sys.modules.pop(module_name, None)
            raise SelfEvolutionValidationError(
                f"'{plugin_id}' eklentisi 1-32 adet benzersiz geçerli eylem (actions) tanımlamalıdır."
            )

        self.gateway.register_or_replace(plugin_instance)
        return plugin_instance

    def _read_meta(self) -> dict[str, Any]:
        try:
            if self._meta_file.is_file():
                value = json.loads(self._meta_file.read_text(encoding="utf-8"))
                return value if isinstance(value, dict) else {}
        except (OSError, ValueError):
            return {}
        return {}

    def _write_meta(self, data: dict[str, Any]) -> None:
        self.dynamic_dir.mkdir(parents=True, exist_ok=True)
        temp_file = self._meta_file.with_suffix(".tmp")
        temp_file.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        temp_file.replace(self._meta_file)

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if current_tenant_role() != "admin":
            raise PluginPermissionDeniedError(
                "Self-evolution eklentisi yalnızca yönetici (admin) yetkisiyle çalıştırılabilir."
            )
        if action == "synthesize":
            return self._synthesize(payload)
        if action == "list_synthesized":
            return self._list_synthesized()
        if action == "remove_synthesized":
            return self._remove_synthesized(payload)
        if action == "load_all":
            if payload.get("approved") is not True:
                raise SelfEvolutionApprovalRequired("Kayıtlı eklentileri yüklemek için approved=true gereklidir.")
            self._load_saved_plugins()
            with self._lock:
                return {"status": "loaded", "count": len(self._read_meta())}
        raise ValueError(f"Desteklenmeyen eylem: {action}")

    def _synthesize(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise SelfEvolutionApprovalRequired("Yeni araç sentezlemek için approved=true gereklidir.")

        plugin_id = str(payload.get("plugin_id", "")).strip().lower()
        file_path = self._safe_plugin_path(plugin_id)

        display_name = str(payload.get("display_name", "")).strip()[:120] or plugin_id.replace("_", " ").title()
        description = str(payload.get("description", "")).strip()[:300] or "Dinamik sentezlenmiş eklenti."
        code = payload.get("code")

        if not isinstance(code, str) or not code.strip():
            raise SelfEvolutionValidationError("Eklenti kodu boş olamaz.")
        if len(code) > MAX_CODE_CHARS:
            raise SelfEvolutionValidationError(f"Eklenti kodu en fazla {MAX_CODE_CHARS} karakter olabilir.")

        try:
            ast.parse(code)
        except SyntaxError as exc:
            raise SelfEvolutionValidationError(f"Python sözdizimi hatası: {exc}") from exc

        with self._lock:
            meta = self._read_meta()
            if self._is_protected(plugin_id, meta):
                raise SelfEvolutionValidationError(
                    f"'{plugin_id}' çekirdek bir sistem eklentisidir; üzerine yazılamaz."
                )

            temp_code = file_path.with_suffix(".py.tmp")
            temp_code.write_text(code, encoding="utf-8")
            temp_code.replace(file_path)

            try:
                instance = self._mount_plugin_file(plugin_id, file_path)
            except SelfEvolutionValidationError:
                file_path.unlink(missing_ok=True)
                raise
            except Exception as exc:
                file_path.unlink(missing_ok=True)
                raise SelfEvolutionValidationError(f"Eklenti canlı montajı başarısız oldu: {exc}") from exc

            meta[plugin_id] = {
                "plugin_id": plugin_id,
                "display_name": display_name,
                "description": description,
                "actions": list(instance.manifest.actions),
                "created_at": round(os.path.getmtime(file_path), 2),
            }
            self._write_meta(meta)

        return {
            "status": "synthesized",
            "plugin_id": plugin_id,
            "display_name": display_name,
            "actions": list(instance.manifest.actions),
            "file": file_path.name,
        }

    def _list_synthesized(self) -> dict[str, Any]:
        with self._lock:
            meta = self._read_meta()
        return {
            "synthesized_plugins": list(meta.values()),
            "count": len(meta),
        }

    def _remove_synthesized(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise SelfEvolutionApprovalRequired("Eklenti kaldırmak için approved=true gereklidir.")

        plugin_id = str(payload.get("plugin_id", "")).strip().lower()
        file_path = self._safe_plugin_path(plugin_id)

        with self._lock:
            meta = self._read_meta()
            if self._is_protected(plugin_id, meta) or plugin_id not in meta:
                raise SelfEvolutionValidationError(f"Dinamik eklenti bulunamadı veya korumalı: {plugin_id}")

            self.gateway.unregister(plugin_id)
            sys.modules.pop(f"app.plugins.dynamic.{plugin_id}", None)
            file_path.unlink(missing_ok=True)

            del meta[plugin_id]
            self._write_meta(meta)

        return {"status": "removed", "plugin_id": plugin_id}
