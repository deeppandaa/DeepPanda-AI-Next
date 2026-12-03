from __future__ import annotations

import json
import logging
import math
import os
import re
import sqlite3
import time
import uuid
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

import httpx
from app.data_paths import resolve_ai_data_dir
from app.legacy_memory_browser import browse_legacy_memory
from app.plugins.contracts import PluginManifest
from app.plugins.worker_lifecycle import run_thread
from app.sql_join_guard import build_safe_numeric_in_clause
from app.tenant_context import current_tenant_user_id

logger = logging.getLogger(__name__)


class MemoryWriteApprovalRequired(Exception):
    pass


class MemoryProposalNotFoundError(Exception):
    pass


PERSONAL_DOCUMENT_PATTERN = re.compile(r"(?i)\b(?:cv|resume|curriculum vitae|cover letter|özgeçmiş|ön yazı)\b")
SECRET_VALUE_PATTERN = re.compile(
    r"(?i)\b(?:[a-z0-9_]*(?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|password|parola|şifre|bearer)[a-z0-9_]*)"
    r"\s*[:=]\s*[\"']?([^\s\"'`]{8,})"
)
TOKEN_PATTERN = re.compile(
    r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9_-]{20,}|xox[baprs]-[A-Za-z0-9-]{20,}|AKIA[0-9A-Z]{16})\b"
)


def memory_rejection_reason(text: str) -> str:
    if PERSONAL_DOCUMENT_PATTERN.search(text):
        return "personal_document"
    if SECRET_VALUE_PATTERN.search(text) or TOKEN_PATTERN.search(text):
        return "credential_like_content"
    return ""


CURATED_DECISION_CARDS: tuple[dict[str, str], ...] = (
    {
        "card_id": "agenticseek",
        "title": "Karar Kartı: AgenticSeek (Otonom Yerel Ajan Referansı)",
        "category": "library_knowledge",
        "domain": "agent_architecture",
        "license": "GPL-3.0",
        "source": "decision-note:github.com/Fosowl/agenticSeek",
        "content": (
            "Kanonik kaynak: https://github.com/Fosowl/agenticSeek (main). "
            "Alan: tarayıcı, kodlama, planlama ve ajan yönlendirme özellikli yerel-öncelikli otonom asistan referansı. "
            "Karar uyumu: görev ayrıştırma ve çok adımlı kullanıcı deneyimini incelemek için uygundur; ancak DeepPanda'nın "
            "açık onay, yedekleme ve yol kapsamı (path-scope) politikalarıyla karşılaştırılmalıdır. "
            "Kısıtlar: GPL-3.0 lisanslıdır — lisans uyumluluğu doğrulanmadan kod kopyalanmamalı, yalnızca mimari referans alınmalıdır."
        ),
    },
    {
        "card_id": "coolify",
        "title": "Karar Kartı: Coolify (Kendi Sunucunda PaaS Kontrol Düzlemi)",
        "category": "library_knowledge",
        "domain": "devops_paas",
        "license": "Apache-2.0",
        "source": "decision-note:github.com/coollabsio/coolify",
        "content": (
            "Kanonik kaynak: https://github.com/coollabsio/coolify (main). "
            "Alan: SSH üzerinden erişilen VPS/bare-metal sunuculara uygulama, veritabanı ve servis dağıtımı yapan PaaS kontrol düzlemi. "
            "Karar uyumu: sunucu operasyon sorumluluğu kabul edildiğinde kendi barındırdığın dağıtım için güçlü adaydır; serverless "
            "platformların sıfır-operasyon muadili değildir. "
            "Kısıtlar: Apache-2.0; yama, yedekleme, ağ güvenliği ve gizli anahtar yönetimi operatöre aittir."
        ),
    },
    {
        "card_id": "documenso",
        "title": "Karar Kartı: Documenso (Açık Kaynak Elektronik Belge İmzalama)",
        "category": "library_knowledge",
        "domain": "document_signing",
        "license": "AGPL-3.0",
        "source": "decision-note:github.com/documenso/documenso",
        "content": (
            "Kanonik kaynak: https://github.com/documenso/documenso (TypeScript, React Router v7, Hono, Prisma, PostgreSQL). "
            "Alan: kendi sunucunda barındırılabilir açık kaynak elektronik imza altyapısı. "
            "Karar uyumu: veri sahipliği ve denetlenebilir TypeScript yığını gerektiren imza akışları için değerlendirilir. "
            "Kısıtlar: AGPL-3.0 ağ üzerinden kullanım yükümlülükleri ticari SaaS entegrasyonu öncesinde hukuki inceleme gerektirir."
        ),
    },
    {
        "card_id": "openbb",
        "title": "Karar Kartı: OpenBB (Finansal Veri ve Analitik Platformu)",
        "category": "library_knowledge",
        "domain": "finance_data",
        "license": "Other/Verify",
        "source": "decision-note:github.com/openbq-org/OpenBB",
        "content": (
            "Kanonik kaynak: https://github.com/openbq-org/OpenBB (develop). "
            "Alan: finansal analistler, kantitatif araştırmacılar ve yapay zeka ajanları için çoklu sağlayıcı veri katmanı (Python + REST API). "
            "Karar uyumu: çoklu finansal veri sağlayıcısını tek şemada birleştirmek için uygundur; açık kaynak veri platformu ile "
            "barındırılan ticari Workspace ürünü birbirine karıştırılmamalıdır. "
            "Kısıtlar: alt bileşen ve veri sağlayıcı lisansları ayrı ayrı doğrulanmalıdır; çıktılar yatırım tavsiyesi değildir."
        ),
    },
    {
        "card_id": "openvoice",
        "title": "Karar Kartı: OpenVoice (Yerel Ses Sentezi ve Ton Klonlama)",
        "category": "library_knowledge",
        "domain": "speech_tts",
        "license": "MIT",
        "source": "decision-note:myshell-ai/OpenVoice",
        "content": (
            "Alan: metinden sese (TTS) ve referans ses tonu/stili klonlama (V1/V2 MIT lisanslı). "
            "Karar uyumu: desteklenen diller (EN, ES, FR, ZH, JA, KO) ve GPU/CPU gecikme bütçesi ürünle örtüştüğünde yerel ses üretimi için uygundur. "
            "Kısıtlar: V2 README'sinden doğrudan Türkçe desteği varsayılmamalıdır; ses klonlama açık konuşmacı onayı, provenans ve "
            "kimliğe bürünme önlemleri gerektirir."
        ),
    },
    {
        "card_id": "scrapling",
        "title": "Karar Kartı: Scrapling (Uyarlanabilir Python Web Veri Çekme Çatısı)",
        "category": "library_knowledge",
        "domain": "web_extraction",
        "license": "BSD-3-Clause",
        "source": "decision-note:github.com/D4Vinci/Scrapling",
        "content": (
            "Kanonik kaynak: https://github.com/D4Vinci/Scrapling (main). "
            "Alan: ayrıştırıcı, oturum tabanlı Fetcher, DynamicFetcher, asenkron örümcek (spider), kontrol noktası devamı ve MCP/RAG entegrasyonu. "
            "Karar uyumu: değişen DOM yapılarında yapılandırılmış veri çıkarımı gerektiğinde önce en hafif uyumlu Fetcher ile başlanmalıdır. "
            "Kısıtlar: BSD-3-Clause; hedef site kullanım koşullarına, robots kurallarına ve resmi API önceliğine kesin uyulmalıdır."
        ),
    },
    {
        "card_id": "twenty",
        "title": "Karar Kartı: Twenty (Kod Olarak Özelleştirilebilir CRM Yapıtaşları)",
        "category": "library_knowledge",
        "domain": "crm_platform",
        "license": "Other/Verify",
        "source": "decision-note:github.com/twentyhq/twenty",
        "content": (
            "Kanonik kaynak: https://github.com/twentyhq/twenty (Nx, NestJS, PostgreSQL, Redis, React). "
            "Alan: özel iş nesneleri, görünümler, iş akışları ve ajan uzantıları sunan modern CRM platformu. "
            "Karar uyumu: kendi sunucunda genişletilebilir TypeScript/NestJS tabanlı CRM ihtiyacı olduğunda değerlendirilir. "
            "Kısıtlar: dizin/alt paket lisansları (AGPL/ticari katman ayrımları) üretim kullanımından önce mutlaka kontrol edilmelidir."
        ),
    },
    {
        "card_id": "anyrpg_core",
        "title": "Karar Kartı: AnyRPG Core (Unity Tabanlı C# RPG Sistemleri)",
        "category": "library_knowledge",
        "domain": "game_engine_rpg",
        "license": "MIT",
        "source": "decision-note:AnyRPGCore-master@1b7fb2b38ed6",
        "content": (
            "Provenans: AnyRPGCore-master.zip (SHA-256: 1b7fb2b38ed665ef515a6340858ca84fc46b55340ab033b19cc7727e4d4be839). "
            "Alan: Unity (6000.3.10f1) üzerinde çalışan hazır yetenek (Ability), karakter beceri verisi ve oyun yöneticisi C# çatısı. "
            "Karar uyumu: yalnızca hedef çalışma zamanı Unity olan RPG projelerinde tercih edilir; bağımsız (Unity dışı) motor değildir."
        ),
    },
    {
        "card_id": "godot",
        "title": "Karar Kartı: Godot Engine (2D/3D Sahne Ağacı ve Editör Motoru)",
        "category": "library_knowledge",
        "domain": "game_engine",
        "license": "MIT",
        "source": "decision-note:godot-master@f533b6856f35",
        "content": (
            "Provenans: godot-master.zip (SHA-256: f533b6856f354ab1493c3fcd011bf4724f582e6ffef7b25ea230a112562423cc). "
            "Alan: C++ çekirdekli, GDScript/C# betik destekli, entegre sahne/düğüm (Node/SceneTree) editörlü çapraz platform 2D/3D oyun motoru. "
            "Karar uyumu: görsel sahne düzenleme, varlık içe/dışa aktarma ve tek editörde 2D/3D üretim öncelikli olduğunda birinci tercihtir."
        ),
    },
    {
        "card_id": "libgdx",
        "title": "Karar Kartı: libGDX (Java/JVM Çapraz Platform Oyun Çatısı)",
        "category": "library_knowledge",
        "domain": "game_framework_jvm",
        "license": "Apache-2.0",
        "source": "decision-note:libgdx-master@f120789a7ed9",
        "content": (
            "Provenans: libgdx-master.zip (SHA-256: f120789a7ed9976e7b68bec509b1d295b09a7e72db08a553532684d0822ad314). "
            "Alan: ApplicationListener, Game/Screen ve InputProcessor arayüzleriyle doğrudan kod kontrollü Java/Gradle oyun çatısı. "
            "Karar uyumu: görsel editör yerine JVM ekosistemi, masaüstü/mobil arka uçlar ve açık yaşam döngüsü kontrolü istendiğinde seçilir; "
            "ECS varsayılan olarak yerleşik değildir."
        ),
    },
    {
        "card_id": "openrpg",
        "title": "Karar Kartı: OpenRpg (C#/.NET Motor-Bağımsız RPG Kural Yapıtaşları)",
        "category": "library_knowledge",
        "domain": "game_rules_dotnet",
        "license": "MIT/Verify",
        "source": "decision-note:OpenRpg-master@3cdbad2ab8ce",
        "content": (
            "Provenans: OpenRpg-master.zip (SHA-256: 3cdbad2ab8ce35430060bdf9f34088151a50081ed16e1c5ff516fa522c49b6ac). "
            "Alan: statik Templates ile çalışma zamanı TemplateData'yı, etkileri (Effects), yetenekleri ve savaş aksiyonlarını ayıran C#/.NET kütüphanesi. "
            "Karar uyumu: kendi render motoruna temiz veri/kural ayrımı eklemek isteyen projeler için idealdir; tek başına tam oyun motoru değildir."
        ),
    },
    {
        "card_id": "phaser",
        "title": "Karar Kartı: Phaser 4 (HTML5 Canvas/WebGL Tarayıcı 2D Oyun Çatısı)",
        "category": "library_knowledge",
        "domain": "game_framework_web",
        "license": "MIT",
        "source": "decision-note:phaser-master@6599e4587170",
        "content": (
            "Provenans: phaser-master.zip v4.2.1 (SHA-256: 6599e45871702bc3dc54b0f7a22be99d9dfc664b8f512af06aced534db11a31f). "
            "Alan: düğüm tabanlı WebGL/Canvas render mimarisi, Game/Scene yaşam döngüsü ve Arcade fizik testlerine sahip JS/TS 2D oyun çatısı. "
            "Karar uyumu: tarayıcıdan anında çalışan web-öncelikli 2D oyunlar ve TypeScript araç zinciri için en hızlı yoldur."
        ),
    },
    {
        "card_id": "deeppanda_architecture_boundary",
        "title": "Karar Kartı: DeepPanda Çoklu Proje Sınır ve Güvenlik Sözleşmesi",
        "category": "project_fact",
        "domain": "workspace_governance",
        "license": "Internal",
        "source": "decision-note:deeppanda-workspace-map",
        "content": (
            "Kural özeti: çalışma alanı araması sınırlı metin/doküman uzantılarıyla sorgu bazlı yapılır; çalışma zamanı veritabanları, "
            "imzalama anahtarları, müşteri paket kimlik bilgileri ve .env dosyaları asla indekslenmez veya istemlere kopyalanmaz. "
            "Dosya yazma, komut çalıştırma, paket kurulumu ve dış ağ/yayın işlemleri açık onay (approved=true) ve geri alma planı gerektirir."
        ),
    },
    {
        "card_id": "heretic_cleanroom_boundary",
        "title": "Karar Kartı: Heretic (AGPL-3.0) Sınırı ve Clean-Room Anti-Slop / Yanlış-Red Katmanı",
        "category": "library_knowledge",
        "domain": "llm_steering_eval",
        "license": "AGPL-3.0 (Excluded) / Internal Clean-Room",
        "source": "decision-note:github.com/p-e-w/heretic",
        "content": (
            "Kanonik kaynak: https://github.com/p-e-w/heretic (AGPL-3.0, PyTorch safetensors yönlü aktivasyon çıkarma). "
            "Karar uyumu: AGPL-3.0 ticari copyleft riski, GGUF/Ollama format uyumsuzluğu ve güvenlik kilidi kaldırma (abliteration) "
            "riskleri nedeniyle doğrudan gömülmez. Bunun yerine AGPL'siz Clean-Room `behavioral_steering.py` modülü ile "
            "Anti-Slop netlik puanlama/temizleme, DPO karşıt çift üretimi ve meşru görev Yanlış-Red (False-Refusal) ölçümü kullanılır."
        ),
    },
)


class MemoryPlugin:
    manifest = PluginManifest(
        plugin_id="memory",
        display_name="Local Memory",
        description="Onaylı notları yerel SQLite veritabanında saklar, arar ve öğrenme önerilerini onay kuyruğunda tutar.",
        actions=(
            "remember", "search", "semantic_search", "timeline", "taxonomy", "export", "import", "preview_source", "delete_source",
            "propose", "proposals", "approve_proposal", "reject_proposal",
            "save_playbook", "list_playbooks", "match_playbook",
            "list_decision_cards", "seed_decision_cards",
            "vector_status", "vector_reindex",
            "legacy_list", "legacy_get",
            "upsert_temporal_fact", "query_temporal_facts", "temporal_history",
        ),
    )
    max_portable_memories = 5_000
    max_portable_bytes = 10_000_000
    max_pending_proposals = 50
    memories_collection = "deeppanda_memories"
    playbooks_collection = "deeppanda_playbooks"
    proposal_categories = frozenset(
        {"preference", "project_fact", "procedure", "research", "task_history", "library_knowledge", "agent_workflow", "general"}
    )

    def __init__(
        self,
        database_path: str | Path | None = None,
        *,
        qdrant_url: str | None = None,
        ollama_base_url: str | None = None,
        embed_model: str | None = None,
        http_transport: httpx.BaseTransport | None = None,
    ) -> None:
        if database_path is None:
            data_root = resolve_ai_data_dir()
            database_path = data_root / "memory.db"
        self.database_path = Path(database_path).expanduser().resolve()
        self.proposal_ttl_seconds = max(60, int(os.getenv("MEMORY_PROPOSAL_TTL_SECONDS", str(7 * 24 * 60 * 60))))
        raw_qdrant = os.getenv("QDRANT_URL", "") if qdrant_url is None else qdrant_url
        raw_ollama = os.getenv("OLLAMA_BASE_URL", "") if ollama_base_url is None else ollama_base_url
        self.qdrant_url = raw_qdrant.strip().rstrip("/")
        self.ollama_base_url = raw_ollama.strip().rstrip("/")
        self.embed_model = (embed_model or os.getenv("MEMORY_EMBED_MODEL", "nomic-embed-text:latest")).strip()
        self.http_transport = http_transport
        self._ensured_collections: set[tuple[str, int]] = set()
        self._vector_backoff_until: float = 0.0

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action in {"legacy_list", "legacy_get"}:
            return await run_thread(lambda: browse_legacy_memory(self.database_path, action, payload), logger)
        handlers: dict[str, Callable[[], dict[str, Any]]] = {
            "remember": partial(self._remember, payload),
            "search": partial(self._search, payload),
            "semantic_search": partial(self._semantic_search, payload),
            "timeline": partial(self._timeline, payload),
            "taxonomy": self._taxonomy,
            "export": partial(self._export, payload),
            "import": partial(self._import, payload),
            "preview_source": partial(self._preview_source, payload),
            "delete_source": partial(self._delete_source, payload),
            "propose": partial(self._propose, payload),
            "proposals": self._proposals,
            "approve_proposal": partial(self._approve_proposal, payload),
            "reject_proposal": partial(self._reject_proposal, payload),
            "save_playbook": partial(self._save_playbook, payload),
            "list_playbooks": partial(self._list_playbooks, payload),
            "match_playbook": partial(self._match_playbook, payload),
            "list_decision_cards": partial(self._list_decision_cards, payload),
            "seed_decision_cards": partial(self._seed_decision_cards, payload),
            "vector_status": self._vector_status,
            "vector_reindex": partial(self._vector_reindex, payload),
            "upsert_temporal_fact": partial(self._upsert_temporal_fact, payload),
            "query_temporal_facts": partial(self._query_temporal_facts, payload),
            "temporal_history": partial(self._temporal_history, payload),
        }
        handler = handlers.get(action)
        if handler is None:
            raise ValueError(f"Unsupported memory action: {action}")
        return await run_thread(handler, logger)

    def _connect(self) -> sqlite3.Connection:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.database_path, timeout=5)
        connection.row_factory = sqlite3.Row
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS memories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                project TEXT NOT NULL,
                category TEXT NOT NULL,
                title TEXT NOT NULL,
                content TEXT NOT NULL
            )
            """
        )
        columns = {row[1] for row in connection.execute("PRAGMA table_info(memories)").fetchall()}
        if "source" not in columns:
            connection.execute("ALTER TABLE memories ADD COLUMN source TEXT NOT NULL DEFAULT 'manual'")
        if "owner_user_id" not in columns:
            connection.execute("ALTER TABLE memories ADD COLUMN owner_user_id TEXT NOT NULL DEFAULT ''")
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_memories_project_created ON memories(owner_user_id, project, created_at DESC)"
        )
        connection.execute("CREATE INDEX IF NOT EXISTS idx_memories_source ON memories(owner_user_id, source)")
        connection.execute("CREATE INDEX IF NOT EXISTS idx_memories_category ON memories(owner_user_id, category)")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS memory_proposals (
                proposal_id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                expires_at REAL NOT NULL,
                project TEXT NOT NULL,
                category TEXT NOT NULL,
                title TEXT NOT NULL,
                content TEXT NOT NULL,
                source TEXT NOT NULL,
                reason TEXT NOT NULL,
                owner_user_id TEXT NOT NULL DEFAULT ''
            )
            """
        )
        prop_cols = {row[1] for row in connection.execute("PRAGMA table_info(memory_proposals)").fetchall()}
        if "owner_user_id" not in prop_cols:
            connection.execute("ALTER TABLE memory_proposals ADD COLUMN owner_user_id TEXT NOT NULL DEFAULT ''")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS memory_playbooks (
                playbook_id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                domain TEXT NOT NULL,
                title TEXT NOT NULL,
                trigger_pattern TEXT NOT NULL,
                steps_json TEXT NOT NULL,
                constraints_json TEXT NOT NULL,
                success_count INTEGER NOT NULL DEFAULT 1,
                owner_user_id TEXT NOT NULL DEFAULT ''
            )
            """
        )
        pbk_cols = {row[1] for row in connection.execute("PRAGMA table_info(memory_playbooks)").fetchall()}
        if "owner_user_id" not in pbk_cols:
            connection.execute("ALTER TABLE memory_playbooks ADD COLUMN owner_user_id TEXT NOT NULL DEFAULT ''")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS temporal_facts (
                fact_id TEXT PRIMARY KEY,
                owner_user_id TEXT NOT NULL DEFAULT '',
                entity TEXT NOT NULL,
                relation TEXT NOT NULL,
                value TEXT NOT NULL,
                valid_from TEXT NOT NULL,
                invalidated_at TEXT,
                superseded_by TEXT NOT NULL DEFAULT '',
                source TEXT NOT NULL DEFAULT 'manual',
                confidence REAL NOT NULL DEFAULT 1.0,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_temporal_entity_rel ON temporal_facts(owner_user_id, entity, relation, invalidated_at)"
        )
        return connection

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _remember(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise MemoryWriteApprovalRequired("Saving memory requires approved=true.")

        title = self._required_text(payload, "title", 200)
        content = self._required_text(payload, "content", 10_000)
        project = self._optional_text(payload, "project", 200)
        category = self._optional_text(payload, "category", 80) or "general"
        source = self._optional_text(payload, "source", 200) or "manual"
        owner = current_tenant_user_id() or ""
        created_at = datetime.now(UTC).isoformat(timespec="seconds")

        with self._connection() as connection:
            cursor = connection.execute(
                """
                INSERT INTO memories (created_at, project, category, title, content, source, owner_user_id)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (created_at, project, category, title, content, source, owner),
            )
            memory_id = cursor.lastrowid
        indexed = False
        if memory_id is not None and self._vector_available():
            indexed = self._upsert_vector_point(
                self.memories_collection,
                int(memory_id),
                f"{title}\n{category}\n{content}",
                {
                    "memory_id": int(memory_id),
                    "project": project,
                    "category": category,
                    "source": source,
                    "owner_user_id": owner,
                },
            )
        return {"status": "saved", "id": memory_id, "created_at": created_at, "vector_indexed": indexed}

    def _search(self, payload: dict[str, Any]) -> dict[str, Any]:
        query = self._required_text(payload, "query", 500)
        project = self._optional_text(payload, "project", 200)
        category = self._optional_text(payload, "category", 80)
        source = self._optional_text(payload, "source", 200)
        limit = self._limit(payload.get("limit"), default=10, maximum=50)
        owner = current_tenant_user_id() or ""
        pattern = f"%{query}%"
        sql = "SELECT id, created_at, project, category, title, content, source FROM memories WHERE owner_user_id = ? AND (title LIKE ? OR content LIKE ?)"
        parameters: list[Any] = [owner, pattern, pattern]
        if project:
            sql += " AND project = ?"
            parameters.append(project)
        if category:
            sql += " AND category = ?"
            parameters.append(category)
        if source:
            sql += " AND source = ?"
            parameters.append(source)
        if payload.get("ids") is not None:
            in_frag, in_params, _ = build_safe_numeric_in_clause("id", payload["ids"], strict_integer=True)
            sql += f" AND {in_frag}"
            parameters.extend(in_params)
        sql += " ORDER BY created_at DESC, id DESC LIMIT ?"
        parameters.append(limit)
        with self._connection() as connection:
            rows = connection.execute(sql, parameters).fetchall()
        return {"memories": [dict(row) for row in rows]}

    def _timeline(self, payload: dict[str, Any]) -> dict[str, Any]:
        project = self._optional_text(payload, "project", 200)
        limit = self._limit(payload.get("limit"), default=20, maximum=100)
        owner = current_tenant_user_id() or ""
        sql = "SELECT id, created_at, project, category, title, content, source FROM memories WHERE owner_user_id = ?"
        parameters: list[Any] = [owner]
        if project:
            sql += " AND project = ?"
            parameters.append(project)
        sql += " ORDER BY created_at DESC, id DESC LIMIT ?"
        parameters.append(limit)
        with self._connection() as connection:
            rows = connection.execute(sql, parameters).fetchall()
        return {"memories": [dict(row) for row in rows]}

    def _taxonomy(self) -> dict[str, list[str]]:
        owner = current_tenant_user_id() or ""
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT DISTINCT category,project,source FROM memories WHERE owner_user_id = ? ORDER BY category,project,source",
                (owner,),
            ).fetchall()
        return {
            "categories": sorted({row["category"] for row in rows if row["category"]}),
            "projects": sorted({row["project"] for row in rows if row["project"]}),
            "sources": sorted({row["source"] for row in rows if row["source"]}),
        }

    def _export(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise MemoryWriteApprovalRequired("Exporting memory requires approved=true.")
        owner = current_tenant_user_id() or ""
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT id,created_at,project,category,title,content,source FROM memories WHERE owner_user_id = ? ORDER BY id LIMIT ?",
                (owner, self.max_portable_memories + 1),
            ).fetchall()
        if len(rows) > self.max_portable_memories:
            raise ValueError(f"Memory export exceeds the {self.max_portable_memories}-entry limit.")
        export = {
            "format": "deep-panda-memory-v1",
            "exported_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "memories": [dict(row) for row in rows],
        }
        if len(json.dumps(export, ensure_ascii=False).encode("utf-8")) > self.max_portable_bytes:
            raise ValueError(f"Memory export exceeds the {self.max_portable_bytes}-byte limit.")
        return export

    def _import(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise MemoryWriteApprovalRequired("Importing memories requires approved=true.")
        if payload.get("format") != "deep-panda-memory-v1":
            raise ValueError("Unsupported memory import format.")
        memories = payload.get("memories")
        if not isinstance(memories, list) or len(memories) > self.max_portable_memories:
            raise TypeError(f"memories must be a list with at most {self.max_portable_memories} entries.")
        encoded = json.dumps(memories, ensure_ascii=False, allow_nan=False).encode("utf-8")
        if len(encoded) > self.max_portable_bytes:
            raise ValueError(f"Memory import exceeds the {self.max_portable_bytes}-byte limit.")
        normalized: list[tuple[str, str, str, str, str]] = []
        for index, item in enumerate(memories):
            if not isinstance(item, dict):
                raise TypeError(f"memories[{index}] must be an object.")
            title = self._required_text(item, "title", 200)
            content = self._required_text(item, "content", 10_000)
            project = self._optional_text(item, "project", 200)
            category = self._optional_text(item, "category", 80) or "general"
            source = self._optional_text(item, "source", 200) or "import"
            normalized.append((title, content, project, category, source))

        imported = 0
        duplicates = 0
        owner = current_tenant_user_id() or ""
        now = datetime.now(UTC).isoformat(timespec="seconds")
        with self._connection() as connection:
            existing = {
                (row["title"], row["content"], row["project"], row["category"], row["source"])
                for row in connection.execute(
                    "SELECT title,content,project,category,source FROM memories WHERE owner_user_id = ?",
                    (owner,),
                )
            }
            seen = set(existing)
            for entry in normalized:
                if entry in seen:
                    duplicates += 1
                    continue
                title, content, project, category, source = entry
                connection.execute(
                    "INSERT INTO memories(created_at,project,category,title,content,source,owner_user_id) VALUES(?,?,?,?,?,?,?)",
                    (now, project, category, title, content, source, owner),
                )
                seen.add(entry)
                imported += 1
        return {"status": "imported", "imported": imported, "duplicates": duplicates}

    def _preview_source(self, payload: dict[str, Any]) -> dict[str, Any]:
        source = self._required_text(payload, "source", 200)
        owner = current_tenant_user_id() or ""
        with self._connection() as connection:
            count = connection.execute(
                "SELECT COUNT(*) FROM memories WHERE owner_user_id=? AND source=?",
                (owner, source),
            ).fetchone()[0]
            rows = connection.execute(
                "SELECT id,created_at,project,category,title,content,source FROM memories WHERE owner_user_id=? AND source=? ORDER BY id LIMIT 100",
                (owner, source),
            ).fetchall()
        return {"source": source, "count": count, "memories": [dict(row) for row in rows]}

    def _delete_source(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise MemoryWriteApprovalRequired("Deleting a memory source requires approved=true.")
        source = self._required_text(payload, "source", 200)
        owner = current_tenant_user_id() or ""
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT id,created_at,project,category,title,content,source FROM memories WHERE owner_user_id=? AND source=? ORDER BY id LIMIT ?",
                (owner, source, self.max_portable_memories + 1),
            ).fetchall()
            if len(rows) > self.max_portable_memories:
                raise ValueError(f"Source deletion exceeds the {self.max_portable_memories}-entry backup limit.")
            memories = [dict(row) for row in rows]
            backup = {
                "format": "deep-panda-memory-v1",
                "exported_at": datetime.now(UTC).isoformat(timespec="seconds"),
                "source": source,
                "memories": memories,
            }
            encoded_backup = json.dumps(backup, ensure_ascii=False).encode("utf-8")
            if len(encoded_backup) > self.max_portable_bytes:
                raise ValueError(f"Source deletion backup exceeds the {self.max_portable_bytes}-byte limit.")
            backup_dir = self.database_path.parent / "memory-backups"
            backup_dir.mkdir(parents=True, exist_ok=True)
            backup_path = backup_dir / f"source-{uuid.uuid4().hex}.json"
            temporary_path = backup_path.with_suffix(".tmp")
            file_descriptor = os.open(temporary_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(file_descriptor, "wb") as handle:
                handle.write(encoded_backup)
            os.replace(temporary_path, backup_path)
            connection.execute("DELETE FROM memories WHERE owner_user_id=? AND source=?", (owner, source))
        return {"source": source, "deleted": len(memories), "backup_path": str(backup_path)}

    def _propose(self, payload: dict[str, Any]) -> dict[str, Any]:
        content = self._required_text(payload, "content", 10_000)
        title = self._optional_text(payload, "title", 200) or " ".join(content.split())[:80]
        project = self._optional_text(payload, "project", 200)
        category = self._optional_text(payload, "category", 80) or "general"
        if category not in self.proposal_categories:
            category = "general"
        source = self._optional_text(payload, "source", 200) or "agent"
        reason = self._optional_text(payload, "reason", 500)
        rejection = memory_rejection_reason(f"{title}\n{content}")
        if rejection:
            return {"status": "not_saved", "reason": rejection}
        owner = current_tenant_user_id() or ""
        now = time.time()
        proposal_id = uuid.uuid4().hex
        with self._connection() as connection:
            connection.execute("DELETE FROM memory_proposals WHERE expires_at <= ?", (now,))
            duplicate = connection.execute(
                "SELECT proposal_id FROM memory_proposals WHERE owner_user_id=? AND content=? AND project=? AND category=?",
                (owner, content, project, category),
            ).fetchone()
            if duplicate is not None:
                return {"status": "approval_required", "proposal_id": duplicate["proposal_id"], "duplicate": True}
            overflow = (
                connection.execute("SELECT COUNT(*) FROM memory_proposals WHERE owner_user_id=?", (owner,)).fetchone()[0]
                - self.max_pending_proposals
                + 1
            )
            if overflow > 0:
                connection.execute(
                    "DELETE FROM memory_proposals WHERE proposal_id IN (SELECT proposal_id FROM memory_proposals WHERE owner_user_id=? ORDER BY expires_at LIMIT ?)",
                    (owner, overflow),
                )
            connection.execute(
                "INSERT INTO memory_proposals (proposal_id, created_at, expires_at, project, category, title, content, source, reason, owner_user_id) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    proposal_id, datetime.now(UTC).isoformat(timespec="seconds"), now + self.proposal_ttl_seconds,
                    project, category, title, content, source, reason, owner,
                ),
            )
        return {"status": "approval_required", "proposal_id": proposal_id, "expires_in": self.proposal_ttl_seconds}

    def _proposals(self) -> dict[str, Any]:
        now = time.time()
        owner = current_tenant_user_id() or ""
        with self._connection() as connection:
            connection.execute("DELETE FROM memory_proposals WHERE expires_at <= ?", (now,))
            rows = connection.execute(
                "SELECT * FROM memory_proposals WHERE owner_user_id=? ORDER BY created_at DESC",
                (owner,),
            ).fetchall()
        return {
            "proposals": [
                {
                    # SIM118 önerisi burada hatalı olurdu: sqlite3.Row'da `key in row` anahtarları değil DEĞERLERİ itereler.
                    **{key: row[key] for key in row.keys() if key not in {"expires_at", "owner_user_id"}},  # noqa: SIM118
                    "expires_in": max(0, int(row["expires_at"] - now)),
                }
                for row in rows
            ]
        }

    def _approve_proposal(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise MemoryWriteApprovalRequired("Approving a learning proposal requires approved=true.")
        proposal_id = self._required_text(payload, "proposal_id", 64)
        owner = current_tenant_user_id() or ""
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM memory_proposals WHERE proposal_id=? AND owner_user_id=? AND expires_at > ?",
                (proposal_id, owner, time.time()),
            ).fetchone()
            if row is None:
                raise MemoryProposalNotFoundError("Learning proposal was not found or has expired.")
            connection.execute("DELETE FROM memory_proposals WHERE proposal_id=? AND owner_user_id=?", (proposal_id, owner))
            if memory_rejection_reason(f"{row['title']}\n{row['content']}"):
                return {"status": "not_saved", "proposal_id": proposal_id, "reason": "unsafe_content"}
            created_at = datetime.now(UTC).isoformat(timespec="seconds")
            cursor = connection.execute(
                "INSERT INTO memories(created_at,project,category,title,content,source,owner_user_id) VALUES(?,?,?,?,?,?,?)",
                (created_at, row["project"], row["category"], row["title"], row["content"], row["source"], owner),
            )
        return {"status": "saved", "proposal_id": proposal_id, "id": cursor.lastrowid, "created_at": created_at}

    def _reject_proposal(self, payload: dict[str, Any]) -> dict[str, Any]:
        proposal_id = self._required_text(payload, "proposal_id", 64)
        owner = current_tenant_user_id() or ""
        with self._connection() as connection:
            deleted = connection.execute(
                "DELETE FROM memory_proposals WHERE proposal_id=? AND owner_user_id=?",
                (proposal_id, owner),
            ).rowcount
        if not deleted:
            raise MemoryProposalNotFoundError("Learning proposal was not found or has expired.")
        return {"status": "rejected", "proposal_id": proposal_id}

    @staticmethod
    def _feature_vector(text: str) -> Counter[str]:
        cleaned = re.sub(r"[^\w\sçğıöşüÇĞİÖŞÜ]", " ", text.casefold())
        words = [w for w in cleaned.split() if len(w) >= 2]
        vec: Counter[str] = Counter()
        for w in words:
            vec[f"w:{w}"] += 2.0
            if len(w) >= 4:
                vec[f"p:{w[:4]}"] += 1.2
        compact = " ".join(words)
        for idx in range(max(0, len(compact) - 2)):
            tri = compact[idx : idx + 3]
            if not tri.isspace():
                vec[f"g:{tri}"] += 0.5
        return vec

    @classmethod
    def _cosine_similarity(cls, a_text: str, b_text: str) -> float:
        va = cls._feature_vector(a_text)
        vb = cls._feature_vector(b_text)
        if not va or not vb:
            return 0.0
        dot = sum(va[k] * vb[k] for k in va.keys() & vb.keys())
        if dot <= 0.0:
            return 0.0
        norm_a = math.sqrt(sum(v * v for v in va.values()))
        norm_b = math.sqrt(sum(v * v for v in vb.values()))
        if norm_a == 0.0 or norm_b == 0.0:
            return 0.0
        return round(min(1.0, dot / (norm_a * norm_b)), 4)

    def _vector_configured(self) -> bool:
        return bool(self.qdrant_url and self.ollama_base_url and self.embed_model)

    def _vector_available(self) -> bool:
        return self._vector_configured() and time.monotonic() >= self._vector_backoff_until

    def _http_client(self, timeout: float = 12.0) -> httpx.Client:
        return httpx.Client(timeout=timeout, transport=self.http_transport)

    def _embed_text(self, client: httpx.Client, text: str) -> list[float] | None:
        snippet = text.strip()[:4_000]
        if not snippet:
            return None
        resp = client.post(
            f"{self.ollama_base_url}/api/embed",
            json={"model": self.embed_model, "input": snippet},
        )
        if resp.status_code == 404:
            resp = client.post(
                f"{self.ollama_base_url}/api/embeddings",
                json={"model": self.embed_model, "prompt": snippet},
            )
        if resp.status_code >= 400:
            return None
        body = resp.json()
        vec = None
        if isinstance(body, dict):
            embeddings = body.get("embeddings")
            if isinstance(embeddings, list) and embeddings and isinstance(embeddings[0], list):
                vec = embeddings[0]
            elif isinstance(body.get("embedding"), list):
                vec = body["embedding"]
        if not isinstance(vec, list) or len(vec) < 4:
            return None
        return [float(x) for x in vec]

    def _ensure_collection(self, client: httpx.Client, collection: str, dim: int) -> bool:
        key = (collection, dim)
        if key in self._ensured_collections:
            return True
        chk = client.get(f"{self.qdrant_url}/collections/{collection}")
        if chk.status_code == 404:
            crt = client.put(
                f"{self.qdrant_url}/collections/{collection}",
                json={"vectors": {"size": dim, "distance": "Cosine"}},
            )
            if crt.status_code >= 400:
                return False
        elif chk.status_code >= 400:
            return False
        self._ensured_collections.add(key)
        return True

    def _upsert_vector_point(
        self, collection: str, point_id: int | str, text: str, meta: dict[str, Any]
    ) -> bool:
        if not self._vector_available():
            return False
        try:
            with self._http_client() as client:
                vec = self._embed_text(client, text)
                if not vec or not self._ensure_collection(client, collection, len(vec)):
                    return False
                up = client.put(
                    f"{self.qdrant_url}/collections/{collection}/points",
                    json={"points": [{"id": point_id, "vector": vec, "payload": meta}]},
                )
                return up.status_code < 400
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            self._vector_backoff_until = time.monotonic() + 15.0
            logger.debug("Qdrant/Ollama vector upsert skipped (%s): %s", collection, exc)
            return False

    def _search_vector_points(
        self,
        collection: str,
        query: str,
        limit: int,
        must_filters: dict[str, str] | None = None,
    ) -> list[dict[str, Any]] | None:
        if not self._vector_available():
            return None
        try:
            with self._http_client() as client:
                vec = self._embed_text(client, query)
                if not vec:
                    return None
                chk = client.get(f"{self.qdrant_url}/collections/{collection}")
                if chk.status_code != 200:
                    return None
                req_body: dict[str, Any] = {
                    "vector": vec,
                    "limit": limit,
                    "with_payload": True,
                }
                if must_filters:
                    must = [
                        {"key": k, "match": {"value": v}}
                        for k, v in must_filters.items()
                        if v
                    ]
                    if must:
                        req_body["filter"] = {"must": must}
                sr = client.post(
                    f"{self.qdrant_url}/collections/{collection}/points/search",
                    json=req_body,
                )
                if sr.status_code >= 400:
                    return None
                data = sr.json()
                result = data.get("result") if isinstance(data, dict) else None
                return result if isinstance(result, list) else None
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            self._vector_backoff_until = time.monotonic() + 15.0
            logger.debug("Qdrant/Ollama vector search fallback (%s): %s", collection, exc)
            return None

    def _vector_status(self) -> dict[str, Any]:
        configured = self._vector_configured()
        if not configured:
            return {
                "configured": False,
                "qdrant_url": self.qdrant_url,
                "ollama_base_url": self.ollama_base_url,
                "embed_model": self.embed_model,
                "qdrant_reachable": False,
                "embed_ready": False,
                "embed_dimension": 0,
                "memories_points": 0,
                "playbooks_points": 0,
            }
        qdrant_ok = False
        embed_dim = 0
        mem_pts = 0
        pbk_pts = 0
        try:
            with self._http_client(timeout=12.0) as client:
                r_q = client.get(f"{self.qdrant_url}/collections")
                qdrant_ok = r_q.status_code == 200
                if qdrant_ok:
                    for col, target in ((self.memories_collection, "mem"), (self.playbooks_collection, "pbk")):
                        rc = client.get(f"{self.qdrant_url}/collections/{col}")
                        if rc.status_code == 200:
                            cnt = int(((rc.json().get("result") or {}).get("points_count")) or 0)
                            if target == "mem":
                                mem_pts = cnt
                            else:
                                pbk_pts = cnt
                vec = self._embed_text(client, "deeppanda vector health probe")
                if vec:
                    embed_dim = len(vec)
        except (httpx.HTTPError, ValueError, TypeError):
            pass
        return {
            "configured": True,
            "qdrant_url": self.qdrant_url,
            "ollama_base_url": self.ollama_base_url,
            "embed_model": self.embed_model,
            "qdrant_reachable": qdrant_ok,
            "embed_ready": embed_dim > 0,
            "embed_dimension": embed_dim,
            "memories_points": mem_pts,
            "playbooks_points": pbk_pts,
        }

    def _vector_reindex(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise MemoryWriteApprovalRequired("Reindexing vector memory requires approved=true.")
        if not self._vector_configured():
            raise ValueError("QDRANT_URL ve OLLAMA_BASE_URL yapılandırılmamış.")
        self._vector_backoff_until = 0.0
        limit = self._limit(payload.get("limit"), default=500, maximum=2_000)
        owner = current_tenant_user_id() or ""
        with self._connection() as connection:
            mem_rows = connection.execute(
                "SELECT id, project, category, title, content, source, owner_user_id FROM memories WHERE owner_user_id = ? ORDER BY id DESC LIMIT ?",
                (owner, limit),
            ).fetchall()
            pbk_rows = connection.execute(
                "SELECT * FROM memory_playbooks WHERE owner_user_id = ? ORDER BY updated_at DESC LIMIT ?",
                (owner, min(limit, 500)),
            ).fetchall()

        indexed_mem = 0
        indexed_pbk = 0
        dim = 0
        with self._http_client(timeout=15.0) as client:
            probe = self._embed_text(client, "deeppanda reindex probe")
            if not probe:
                raise ValueError(f"Embedding modeli ({self.embed_model}) vektör döndürmedi.")
            dim = len(probe)
            if not self._ensure_collection(client, self.memories_collection, dim):
                raise ValueError("Qdrant deeppanda_memories koleksiyonu hazırlanamadı.")
            if not self._ensure_collection(client, self.playbooks_collection, dim):
                raise ValueError("Qdrant deeppanda_playbooks koleksiyonu hazırlanamadı.")

            mem_points: list[dict[str, Any]] = []
            for row in mem_rows:
                vec = self._embed_text(client, f"{row['title']}\n{row['category']}\n{row['content']}")
                if vec and len(vec) == dim:
                    mem_points.append({
                        "id": int(row["id"]),
                        "vector": vec,
                        "payload": {
                            "memory_id": int(row["id"]),
                            "project": row["project"],
                            "category": row["category"],
                            "source": row["source"],
                            "owner_user_id": row["owner_user_id"],
                        },
                    })
            if mem_points:
                up = client.put(
                    f"{self.qdrant_url}/collections/{self.memories_collection}/points",
                    json={"points": mem_points},
                )
                if up.status_code < 400:
                    indexed_mem = len(mem_points)

            pbk_points: list[dict[str, Any]] = []
            for row in pbk_rows:
                steps = json.loads(row["steps_json"])
                vec = self._embed_text(
                    client,
                    f"{row['title']}\n{row['domain']}\n{row['trigger_pattern']}\n{' '.join(steps)}",
                )
                if vec and len(vec) == dim:
                    pt_uuid = str(uuid.uuid5(uuid.NAMESPACE_DNS, row["playbook_id"]))
                    pbk_points.append({
                        "id": pt_uuid,
                        "vector": vec,
                        "payload": {
                            "playbook_id": row["playbook_id"],
                            "domain": row["domain"],
                            "owner_user_id": row["owner_user_id"],
                        },
                    })
            if pbk_points:
                up2 = client.put(
                    f"{self.qdrant_url}/collections/{self.playbooks_collection}/points",
                    json={"points": pbk_points},
                )
                if up2.status_code < 400:
                    indexed_pbk = len(pbk_points)

        return {
            "status": "reindexed",
            "embed_model": self.embed_model,
            "embed_dimension": dim,
            "indexed_memories": indexed_mem,
            "indexed_playbooks": indexed_pbk,
        }

    def _semantic_search(self, payload: dict[str, Any]) -> dict[str, Any]:
        query = self._required_text(payload, "query", 500)
        project = self._optional_text(payload, "project", 200)
        category = self._optional_text(payload, "category", 80)
        limit = self._limit(payload.get("limit"), default=10, maximum=50)
        min_score_raw = payload.get("min_score", 0.10)
        if isinstance(min_score_raw, bool) or not isinstance(min_score_raw, (int, float)):
            raise TypeError("min_score must be a number.")
        min_score = max(0.0, min(float(min_score_raw), 1.0))
        owner = current_tenant_user_id() or ""

        dense_scores: dict[int, float] = {}
        engine = "local_lexical"
        hits = self._search_vector_points(
            self.memories_collection,
            query,
            limit=max(limit * 3, 25),
            must_filters={"project": project, "category": category, "owner_user_id": owner},
        )
        if hits is not None:
            engine = "qdrant_vector"
            for h in hits:
                if not isinstance(h, dict):
                    continue
                meta = h.get("payload") if isinstance(h.get("payload"), dict) else {}
                if owner and meta.get("owner_user_id", "") != owner:
                    continue
                mid = meta.get("memory_id", h.get("id"))
                if isinstance(mid, int):
                    dense_scores[mid] = max(0.0, min(1.0, float(h.get("score") or 0.0)))

        sql = "SELECT id, created_at, project, category, title, content, source FROM memories WHERE owner_user_id = ?"
        params: list[Any] = [owner]
        if project:
            sql += " AND project = ?"
            params.append(project)
        if category:
            sql += " AND category = ?"
            params.append(category)
        sql += " ORDER BY id DESC LIMIT 2000"
        with self._connection() as connection:
            rows = connection.execute(sql, params).fetchall()

        scored: list[dict[str, Any]] = []
        for row in rows:
            doc = f"{row['title']} {row['title']} {row['category']} {row['content']}"
            lex_score = self._cosine_similarity(query, doc)
            d_score = dense_scores.get(int(row["id"]), 0.0)
            score = round(max(lex_score, d_score), 4)
            if score >= min_score:
                scored.append({**dict(row), "similarity_score": score})
        scored.sort(key=lambda item: (item["similarity_score"], item["id"]), reverse=True)
        return {"query": query, "engine": engine, "memories": scored[:limit]}

    def _save_playbook(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise MemoryWriteApprovalRequired("Saving a playbook requires approved=true.")
        title = self._required_text(payload, "title", 200)
        trigger_pattern = self._required_text(payload, "trigger_pattern", 500)
        domain = self._optional_text(payload, "domain", 80) or "general"
        steps_raw = payload.get("steps")
        if isinstance(steps_raw, str):
            steps = [s.strip() for s in steps_raw.splitlines() if s.strip()]
        elif isinstance(steps_raw, list):
            steps = [str(s).strip() for s in steps_raw if isinstance(s, str) and s.strip()]
        else:
            steps = []
        if not 1 <= len(steps) <= 20 or any(len(s) > 400 for s in steps):
            raise ValueError("steps must contain 1 to 20 strings (max 400 chars each).")

        constraints_raw = payload.get("constraints", [])
        if isinstance(constraints_raw, str):
            constraints = [c.strip() for c in constraints_raw.splitlines() if c.strip()]
        elif isinstance(constraints_raw, list):
            constraints = [str(c).strip() for c in constraints_raw if isinstance(c, str) and c.strip()]
        else:
            constraints = []
        if len(constraints) > 20:
            raise ValueError("constraints may have at most 20 items.")

        combined_text = "\n".join([title, trigger_pattern, *steps, *constraints])
        rejection = memory_rejection_reason(combined_text)
        if rejection:
            raise ValueError(f"Playbook rejected due to sensitive content ({rejection}).")

        owner = current_tenant_user_id() or ""
        now = datetime.now(UTC).isoformat(timespec="seconds")
        with self._connection() as connection:
            existing = connection.execute(
                "SELECT playbook_id, success_count FROM memory_playbooks WHERE owner_user_id=? AND title=? AND domain=?",
                (owner, title, domain),
            ).fetchone()
            if existing is not None:
                playbook_id = existing["playbook_id"]
                new_count = int(existing["success_count"]) + 1
                connection.execute(
                    """
                    UPDATE memory_playbooks
                    SET updated_at=?, trigger_pattern=?, steps_json=?, constraints_json=?, success_count=?
                    WHERE playbook_id=? AND owner_user_id=?
                    """,
                    (
                        now,
                        trigger_pattern,
                        json.dumps(steps, ensure_ascii=False),
                        json.dumps(constraints, ensure_ascii=False),
                        new_count,
                        playbook_id,
                        owner,
                    ),
                )
                return self._upsert_playbook_and_return("updated", playbook_id, new_count, domain, title, trigger_pattern, steps, owner)

            playbook_id = f"pbk-{uuid.uuid4().hex[:12]}"
            connection.execute(
                "INSERT INTO memory_playbooks (playbook_id, created_at, updated_at, domain, title, trigger_pattern, steps_json, constraints_json, success_count, owner_user_id) VALUES(?,?,?,?,?,?,?,?,1,?)",
                (
                    playbook_id,
                    now,
                    now,
                    domain,
                    title,
                    trigger_pattern,
                    json.dumps(steps, ensure_ascii=False),
                    json.dumps(constraints, ensure_ascii=False),
                    owner,
                ),
            )
        return self._upsert_playbook_and_return("saved", playbook_id, 1, domain, title, trigger_pattern, steps, owner)

    def _upsert_playbook_and_return(
        self,
        status_label: str,
        playbook_id: str,
        success_count: int,
        domain: str,
        title: str,
        trigger_pattern: str,
        steps: list[str],
        owner: str = "",
    ) -> dict[str, Any]:
        pt_uuid = str(uuid.uuid5(uuid.NAMESPACE_DNS, playbook_id))
        indexed = self._upsert_vector_point(
            self.playbooks_collection,
            pt_uuid,
            f"{title}\n{domain}\n{trigger_pattern}\n{' '.join(steps)}",
            {"playbook_id": playbook_id, "domain": domain, "owner_user_id": owner},
        )
        return {
            "status": status_label,
            "playbook_id": playbook_id,
            "success_count": success_count,
            "vector_indexed": indexed,
        }

    def _list_playbooks(self, payload: dict[str, Any]) -> dict[str, Any]:
        domain = self._optional_text(payload, "domain", 80)
        limit = self._limit(payload.get("limit"), default=25, maximum=100)
        owner = current_tenant_user_id() or ""
        sql = "SELECT * FROM memory_playbooks WHERE owner_user_id = ?"
        params: list[Any] = [owner]
        if domain:
            sql += " AND domain = ?"
            params.append(domain)
        sql += " ORDER BY success_count DESC, updated_at DESC LIMIT ?"
        params.append(limit)
        with self._connection() as connection:
            rows = connection.execute(sql, params).fetchall()
        return {
            "playbooks": [
                {
                    "playbook_id": r["playbook_id"],
                    "domain": r["domain"],
                    "title": r["title"],
                    "trigger_pattern": r["trigger_pattern"],
                    "steps": json.loads(r["steps_json"]),
                    "constraints": json.loads(r["constraints_json"]),
                    "success_count": r["success_count"],
                    "updated_at": r["updated_at"],
                }
                for r in rows
            ]
        }

    def _match_playbook(self, payload: dict[str, Any]) -> dict[str, Any]:
        scenario = self._required_text(payload, "scenario", 1_000)
        domain = self._optional_text(payload, "domain", 80)
        limit = self._limit(payload.get("limit"), default=5, maximum=20)
        owner = current_tenant_user_id() or ""
        items = self._list_playbooks({"domain": domain, "limit": 100})["playbooks"]
        dense_by_id: dict[str, float] = {}
        engine = "local_lexical"
        filters: dict[str, str] = {"owner_user_id": owner}
        if domain:
            filters["domain"] = domain
        hits = self._search_vector_points(
            self.playbooks_collection,
            scenario,
            limit=max(limit * 3, 20),
            must_filters=filters,
        )
        if hits is not None:
            engine = "qdrant_vector"
            for h in hits:
                if isinstance(h, dict) and isinstance(h.get("payload"), dict):
                    if owner and h["payload"].get("owner_user_id", "") != owner:
                        continue
                    pid = h["payload"].get("playbook_id")
                    if isinstance(pid, str):
                        dense_by_id[pid] = max(0.0, min(1.0, float(h.get("score") or 0.0)))
        matches: list[dict[str, Any]] = []
        for pb in items:
            doc = f"{pb['title']} {pb['trigger_pattern']} {' '.join(pb['steps'])}"
            lex_sim = self._cosine_similarity(scenario, doc)
            sim = max(lex_sim, dense_by_id.get(pb["playbook_id"], 0.0))
            bonus = min(0.08, math.log1p(pb["success_count"]) * 0.02) if sim > 0.08 else 0.0
            score = round(min(1.0, sim + bonus), 4)
            if score >= 0.08:
                matches.append({**pb, "score": score})
        matches.sort(key=lambda x: (x["score"], x["success_count"]), reverse=True)
        return {"scenario": scenario, "engine": engine, "matches": matches[:limit]}

    def _list_decision_cards(self, payload: dict[str, Any]) -> dict[str, Any]:
        domain_filter = self._optional_text(payload, "domain", 80).casefold()
        owner = current_tenant_user_id() or ""
        cards = [
            dict(card)
            for card in CURATED_DECISION_CARDS
            for _ in (0,)
            if not domain_filter or domain_filter in card["domain"].casefold()
        ]
        with self._connection() as connection:
            seeded_sources = {
                row["source"]
                for row in connection.execute(
                    "SELECT DISTINCT source FROM memories WHERE owner_user_id = ? AND source LIKE 'decision-note:%'",
                    (owner,),
                ).fetchall()
            }
        for card in cards:
            card["seeded_in_memory"] = card["source"] in seeded_sources
        return {"count": len(cards), "cards": cards}

    def _seed_decision_cards(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise MemoryWriteApprovalRequired("Seeding decision cards requires approved=true.")
        project = self._optional_text(payload, "project", 200) or "DeepPanda-AI-Next"
        owner = current_tenant_user_id() or ""
        now = datetime.now(UTC).isoformat(timespec="seconds")
        inserted_ids: list[tuple[int, dict[str, str]]] = []
        skipped = 0

        with self._connection() as connection:
            existing_sources = {
                row["source"]
                for row in connection.execute(
                    "SELECT source FROM memories WHERE owner_user_id = ? AND source LIKE 'decision-note:%'",
                    (owner,),
                ).fetchall()
            }
            for card in CURATED_DECISION_CARDS:
                if card["source"] in existing_sources:
                    skipped += 1
                    continue
                if memory_rejection_reason(f"{card['title']}\n{card['content']}"):
                    skipped += 1
                    continue
                cur = connection.execute(
                    "INSERT INTO memories(created_at,project,category,title,content,source,owner_user_id) VALUES(?,?,?,?,?,?,?)",
                    (now, project, card["category"], card["title"], card["content"], card["source"], owner),
                )
                if cur.lastrowid is not None:
                    inserted_ids.append((int(cur.lastrowid), card))
                existing_sources.add(card["source"])

        vector_indexed = 0
        if inserted_ids and self._vector_available():
            owner = current_tenant_user_id()
            for mem_id, card in inserted_ids:
                ok = self._upsert_vector_point(
                    self.memories_collection,
                    mem_id,
                    f"{card['title']}\n{card['domain']}\n{card['content']}",
                    {
                        "memory_id": mem_id,
                        "project": project,
                        "category": card["category"],
                        "source": card["source"],
                        "owner_user_id": owner,
                    },
                )
                if ok:
                    vector_indexed += 1

        return {
            "status": "seeded",
            "total_cards": len(CURATED_DECISION_CARDS),
            "inserted": len(inserted_ids),
            "already_present": skipped,
            "vector_indexed": vector_indexed,
            "project": project,
        }

    def _upsert_temporal_fact(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Bi-temporal knowledge graph fact upsert (Graphiti Apache-2.0 pattern).

        Never overwrites historical facts: if `(entity, relation)` currently has an active fact with a
        different `value`, stamps `invalidated_at` + `superseded_by` on the old fact and inserts the new truth.
        """
        if payload.get("approved") is not True:
            raise MemoryWriteApprovalRequired("Zamansal bilgi grafiği kaydı için approved=true gereklidir.")
        entity = self._required_text(payload, "entity", 160)
        relation = self._required_text(payload, "relation", 120)
        value = self._required_text(payload, "value", 4_000)
        if memory_rejection_reason(f"{entity}\n{relation}\n{value}"):
            raise ValueError("Hassas anahtar veya kişisel belge içeren zamansal gerçek kaydedilemez.")
        source = self._optional_text(payload, "source", 200) or "agent"
        valid_from = self._optional_text(payload, "valid_from", 64) or datetime.now(UTC).isoformat(timespec="milliseconds")
        conf_raw = payload.get("confidence", 1.0)
        confidence = max(0.0, min(1.0, float(conf_raw))) if isinstance(conf_raw, (int, float)) else 1.0
        owner = current_tenant_user_id() or ""
        now = datetime.now(UTC).isoformat(timespec="milliseconds")

        with self._connection() as conn:
            active = conn.execute(
                "SELECT fact_id, value, valid_from FROM temporal_facts "
                "WHERE owner_user_id = ? AND entity = ? AND relation = ? AND invalidated_at IS NULL "
                "ORDER BY created_at DESC LIMIT 1",
                (owner, entity, relation),
            ).fetchone()
            if active is not None and str(active["value"]) == value:
                return {
                    "status": "unchanged_active",
                    "fact_id": active["fact_id"],
                    "entity": entity,
                    "relation": relation,
                    "value": value,
                    "superseded_fact_id": None,
                }

            new_id = f"tf-{uuid.uuid4().hex[:12]}"
            superseded_id: str | None = None
            if active is not None:
                superseded_id = str(active["fact_id"])
                conn.execute(
                    "UPDATE temporal_facts SET invalidated_at = ?, superseded_by = ? "
                    "WHERE owner_user_id = ? AND entity = ? AND relation = ? AND invalidated_at IS NULL",
                    (valid_from, new_id, owner, entity, relation),
                )

            conn.execute(
                "INSERT INTO temporal_facts VALUES (?, ?, ?, ?, ?, ?, NULL, '', ?, ?, ?)",
                (new_id, owner, entity, relation, value, valid_from, source, confidence, now),
            )

        return {
            "status": "superseded_and_inserted" if superseded_id else "inserted",
            "fact_id": new_id,
            "entity": entity,
            "relation": relation,
            "value": value,
            "valid_from": valid_from,
            "superseded_fact_id": superseded_id,
        }

    def _query_temporal_facts(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Query current active facts (`as_of=None`) or point-in-time historical truth (`as_of=...`)."""
        entity = self._optional_text(payload, "entity", 160)
        relation = self._optional_text(payload, "relation", 120)
        as_of = self._optional_text(payload, "as_of", 64)
        limit = self._limit(payload.get("limit"), default=50, maximum=200)
        owner = current_tenant_user_id() or ""

        clauses = ["owner_user_id = ?"]
        params: list[Any] = [owner]
        if entity:
            clauses.append("entity = ?")
            params.append(entity)
        if relation:
            clauses.append("relation = ?")
            params.append(relation)

        if as_of:
            clauses.append("valid_from <= ? AND (invalidated_at IS NULL OR invalidated_at > ?)")
            params.extend([as_of, as_of])
        else:
            clauses.append("invalidated_at IS NULL")

        params.append(limit)
        with self._connection() as conn:
            rows = conn.execute(
                f"SELECT fact_id, entity, relation, value, valid_from, invalidated_at, superseded_by, source, confidence "
                f"FROM temporal_facts WHERE {' AND '.join(clauses)} ORDER BY valid_from DESC LIMIT ?",
                params,
            ).fetchall()

        return {
            "mode": "point_in_time" if as_of else "current_active",
            "as_of": as_of or None,
            "count": len(rows),
            "facts": [dict(r) for r in rows],
        }

    def _temporal_history(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Return complete bi-temporal evolution lineage for an entity (and optional relation)."""
        entity = self._required_text(payload, "entity", 160)
        relation = self._optional_text(payload, "relation", 120)
        owner = current_tenant_user_id() or ""
        sql = (
            "SELECT fact_id, entity, relation, value, valid_from, invalidated_at, superseded_by, source, confidence "
            "FROM temporal_facts WHERE owner_user_id = ? AND entity = ?"
        )
        params: list[Any] = [owner, entity]
        if relation:
            sql += " AND relation = ?"
            params.append(relation)
        sql += " ORDER BY valid_from ASC, created_at ASC LIMIT 200"
        with self._connection() as conn:
            rows = conn.execute(sql, params).fetchall()
        return {"entity": entity, "relation": relation or None, "timeline": [dict(r) for r in rows]}

    @staticmethod
    def _required_text(payload: dict[str, Any], key: str, max_length: int) -> str:
        value = payload.get(key)
        if not isinstance(value, str) or not value.strip() or len(value) > max_length:
            raise ValueError(f"{key} must be a non-empty string up to {max_length} characters.")
        return value.strip()

    @classmethod
    def _optional_text(cls, payload: dict[str, Any], key: str, max_length: int) -> str:
        value = payload.get(key, "")
        if value is None or value == "":
            return ""
        return cls._required_text(payload, key, max_length)

    @staticmethod
    def _limit(value: Any, default: int, maximum: int) -> int:
        if value is None:
            return default
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError("limit must be an integer.")
        return max(1, min(value, maximum))