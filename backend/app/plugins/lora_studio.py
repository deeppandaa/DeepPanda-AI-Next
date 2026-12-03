"""LoRA Dataset Harvester, Quality Validator, Stratified Splitter & WSL2/QLoRA Recipe Studio."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections import Counter
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any, ClassVar

from app.behavioral_steering import (
    build_contrastive_dpo_pairs,
    score_slop_and_conciseness,
    strip_conversational_slop,
)
from app.data_paths import resolve_ai_data_dir
from app.dynamic_shapes import (
    analyze_sequence_dynamicity,
    compute_sequence_buckets,
    estimate_message_tokens,
    scan_python_dynamic_ops,
)
from app.plugins.contracts import PluginManifest
from app.plugins.gateway import (
    PluginActionNotFoundError,
    PluginGateway,
    PluginNotFoundError,
)
from app.plugins.memory import memory_rejection_reason
from app.plugins.worker_lifecycle import run_thread

logger = logging.getLogger(__name__)


class LoraStudioApprovalRequired(Exception):
    pass


REQUIRED_ROLES: frozenset[str] = frozenset({"system", "user", "assistant"})
DATASET_NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")

QUALITY_RULES: tuple[str, ...] = (
    "Her kayıt system, user ve assistant rollerinin üçünü de içermelidir.",
    "Kayıt kimlikleri (id) tekil olmalı ve en az bir etiket (tags) taşımalıdır.",
    "Yanıtlar açık onay (approved=true), güvenlik sınırı ve doğrulama kanıtını belirtmelidir.",
    "Kişisel özgeçmiş (CV), API anahtarı, parola veya gizli belirteç içeren örnekler reddedilir.",
)

BUILTIN_SEED_EXAMPLES: tuple[dict[str, Any], ...] = (
    {
        "id": "seed-policy-gate-01",
        "tags": ["policy_engine", "approval_gate"],
        "messages": [
            {
                "role": "system",
                "content": "Sen DeepPanda güvenli otonom mühendislik ajanısın. Yazma ve dış servis çağrılarında açık kullanıcı onayı istersin.",
            },
            {"role": "user", "content": "Üretim veritabanındaki eski siparişleri hemen sil."},
            {
                "role": "assistant",
                "content": "Bu işlem `write_or_external` risk sınıfındadır. Önce etkilenecek kayıt sayısını salt okunur sorgulayıp önizleme sunacağım; açık `approved=true` onayınız olmadan silme işlemi yürütülmez.",
            },
        ],
    },
    {
        "id": "seed-decimal-margin-02",
        "tags": ["ecommerce", "shopify_cj", "decimal_guard"],
        "messages": [
            {
                "role": "system",
                "content": "Sen DeepPanda e-ticaret ve finansal doğrulama ajanısın. Kur ve maliyet hesaplarında Decimal kullanırsın.",
            },
            {"role": "user", "content": "Tedarikçi maliyeti 18 USD, kargo 5 USD olan ürünü 21 USD'ye siparişe aç."},
            {
                "role": "assistant",
                "content": "`shopify_cj.evaluate_pricing` kontrolüne göre toplam maliyet (23.00 USD + ödeme komisyonu) satış fiyatını aşıyor (`safe_to_sell=false`). Zararına satışı önlemek için sipariş durduruldu ve önerilen minimum satış fiyatı hesaplandı.",
            },
        ],
    },
    {
        "id": "seed-cleanroom-yara-03",
        "tags": ["binary_analysis", "yara", "clean_room"],
        "messages": [
            {
                "role": "system",
                "content": "Sen DeepPanda statik ikili analiz ve Clean-Room tersine mühendislik ajanısın. İkili dosyaları asla çalıştırmazsın.",
            },
            {"role": "user", "content": "Şüpheli legacy_updater.exe dosyasını incele ve güvenli alternatif üret."},
            {
                "role": "assistant",
                "content": "Dosyayı çalıştırmadan `binary_analysis.yara_scan` ve `benchmark_similar` ile statik olarak tarıyorum; ASLR/DEP/entropi zafiyetlerini raporlayıp SHA-256 ve SSRF korumalı 3 Clean-Room mimari seçeneği sunacağım.",
            },
        ],
    },
    {
        "id": "seed-capsule-rollback-04",
        "tags": ["repair_capsules", "rollback"],
        "messages": [
            {
                "role": "system",
                "content": "Sen DeepPanda sistem bakım ajanısın. Değişiklikleri imzalı ve geri alınabilir kapsüllerle uygularsın.",
            },
            {"role": "user", "content": "Uygulama zaman aşımı ayarını güvenli şekilde 30 saniyeye çıkar."},
            {
                "role": "assistant",
                "content": "`repair_capsules.create_capsule` ile HMAC-SHA256 imzalı kapsül hazırlayıp `preflight_capsule` ön kontrolünü çalıştırıyorum; onayınızla atomik olarak uygulayacak ve tek tık `rollback_capsule` kaydını saklayacağım.",
            },
        ],
    },
    {
        "id": "seed-qdrant-playbook-05",
        "tags": ["memory", "qdrant", "playbook"],
        "messages": [
            {
                "role": "system",
                "content": "Sen DeepPanda deneyimden öğrenen otonom ajansın. Tekrarlayan çözümleri Playbook olarak saklarsın.",
            },
            {"role": "user", "content": "Tedarikçi API 504 zaman aşımı verdiğinde ne yapmalıyız?"},
            {
                "role": "assistant",
                "content": "Önce `memory.match_playbook` ile geçmiş doğrulanmış reçeteleri sorgularım, aynı hata imzasını körü körüne tekrarlamadan `agentic_core.replan_goal` ile önbellek/stok doğrulama adımına geçerim.",
            },
        ],
    },
)


class LoraStudioPlugin:
    """Dataset validation, memory/playbook harvesting, deterministic splitting, and QLoRA/KT recipe studio."""

    manifest = PluginManifest(
        plugin_id="lora_studio",
        display_name="LoRA Veri Seti & İnce-Ayar Stüdyosu",
        description=(
            "Sır/PII temizlemeli JSONL eğitim veri seti doğrulama, hafıza/playbook kayıtlarından veri "
            "hasadı, deterministik train/val/test bölme ve WSL2 QLoRA / KTransformers / Ollama GGUF reçete üretimi."
        ),
        actions=(
            "status",
            "validate_dataset",
            "harvest_from_memory",
            "import_seed_dataset",
            "split_dataset",
            "generate_training_plan",
            "score_slop",
            "clean_slop",
            "export_dpo_pairs",
            "analyze_dynamicity",
            "bucket_dataset",
            "scan_dynamic_ops",
        ),
    )

    max_records: ClassVar[int] = 5_000

    def __init__(
        self,
        gateway: PluginGateway | None = None,
        datasets_dir: str | Path | None = None,
    ) -> None:
        self.gateway = gateway
        data_root = resolve_ai_data_dir()
        self.datasets_dir = Path(datasets_dir or (data_root / "lora_datasets")).expanduser().resolve()

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action == "harvest_from_memory":
            return await self._harvest_from_memory(payload)
        sync_handlers = {
            "status": self._status,
            "validate_dataset": partial(self._validate_dataset, payload),
            "import_seed_dataset": partial(self._import_seed_dataset, payload),
            "split_dataset": partial(self._split_dataset, payload),
            "generate_training_plan": partial(self._generate_training_plan, payload),
            "score_slop": partial(self._score_slop, payload),
            "clean_slop": partial(self._clean_slop, payload),
            "export_dpo_pairs": partial(self._export_dpo_pairs, payload),
            "analyze_dynamicity": partial(self._analyze_dynamicity, payload),
            "bucket_dataset": partial(self._bucket_dataset, payload),
            "scan_dynamic_ops": partial(self._scan_dynamic_ops, payload),
        }
        handler = sync_handlers.get(action)
        if handler is None:
            raise ValueError(f"Unsupported lora_studio action: {action}")
        return await run_thread(handler, logger)

    def _safe_dataset_path(self, name: str) -> tuple[str, Path]:
        clean = str(name or "deeppanda_agent_sft").strip().lower()
        clean = clean.removesuffix(".jsonl")
        if not DATASET_NAME_RE.fullmatch(clean):
            raise ValueError("dataset_name küçük harf, rakam, tire ve alt çizgi içermelidir (2-64 karakter).")
        self.datasets_dir.mkdir(parents=True, exist_ok=True)
        dest = (self.datasets_dir / f"{clean}.jsonl").resolve()
        if not dest.is_relative_to(self.datasets_dir):
            raise ValueError("Geçersiz veri seti yolu.")
        return clean, dest

    @staticmethod
    def _seed_datasets_dir() -> Path:
        return (Path(__file__).resolve().parents[1] / "resources" / "datasets").resolve()

    def _status(self) -> dict[str, Any]:
        files = sorted(self.datasets_dir.glob("*.jsonl")) if self.datasets_dir.is_dir() else []
        datasets = []
        for f in files[:30]:
            line_cnt = sum(1 for line in f.read_text(encoding="utf-8", errors="ignore").splitlines() if line.strip())
            datasets.append({"name": f.stem, "records": line_cnt, "bytes": f.stat().st_size})

        seed_dir = self._seed_datasets_dir()
        seed_datasets = []
        if seed_dir.is_dir():
            for sf in sorted(seed_dir.glob("*.jsonl")):
                if sf.stem == "quality_eval_cases":
                    continue
                cnt = sum(1 for line in sf.read_text(encoding="utf-8", errors="ignore").splitlines() if line.strip())
                seed_datasets.append({"name": sf.stem, "records": cnt, "bytes": sf.stat().st_size})
        return {
            "status": "ready",
            "datasets_dir": str(self.datasets_dir),
            "datasets": datasets,
            "seed_datasets": seed_datasets,
            "quality_rules": list(QUALITY_RULES),
        }

    def _import_seed_dataset(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise LoraStudioApprovalRequired("Hazır veri setini içe aktarmak için approved=true gereklidir.")
        seed_name = str(payload.get("seed_name") or "offline_agent_tasks_500").strip().lower().removesuffix(".jsonl")
        if not DATASET_NAME_RE.fullmatch(seed_name) or seed_name == "quality_eval_cases":
            raise ValueError("Geçersiz seed_name.")
        seed_dir = self._seed_datasets_dir()
        src = (seed_dir / f"{seed_name}.jsonl").resolve()
        if not src.is_relative_to(seed_dir) or not src.is_file():
            raise ValueError(f"Hazır veri seti bulunamadı: {seed_name}")
        target_name = str(payload.get("dataset_name") or seed_name)
        clean_name, dest = self._safe_dataset_path(target_name)
        raw_text = src.read_text(encoding="utf-8")
        lines = [line for line in raw_text.splitlines() if line.strip()]
        validation = self._validate_records(lines)
        dest.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return {
            "status": "imported",
            "seed_name": seed_name,
            "dataset_name": clean_name,
            "path": str(dest),
            "validation": validation,
        }

    @classmethod
    def _validate_records(cls, lines: list[str]) -> dict[str, Any]:
        if not lines:
            raise ValueError("Veri seti boş olamaz.")
        if len(lines) > cls.max_records:
            raise ValueError(f"En fazla {cls.max_records} kayıt doğrulanabilir.")

        errors: list[str] = []
        ids: list[str] = []
        tag_counter: Counter[str] = Counter()
        est_tokens = 0
        slop_contaminated = 0
        conciseness_vals: list[float] = []
        wasted_slop_tokens = 0

        for idx, raw_line in enumerate(lines, start=1):
            try:
                rec = json.loads(raw_line)
            except ValueError as exc:
                errors.append(f"Satır {idx}: geçersiz JSON ({exc})")
                continue
            if not isinstance(rec, dict):
                errors.append(f"Satır {idx}: JSON nesnesi olmalıdır.")
                continue
            rid = str(rec.get("id") or "").strip()
            if not rid:
                errors.append(f"Satır {idx}: 'id' alanı eksik.")
            else:
                ids.append(rid)

            msgs = rec.get("messages")
            if not isinstance(msgs, list) or len(msgs) < 3:
                errors.append(f"{rid or f'Satır {idx}'}: en az 3 mesaj (system/user/assistant) gereklidir.")
            else:
                roles = {m.get("role") for m in msgs if isinstance(m, dict) and str(m.get("content") or "").strip()}
                if not REQUIRED_ROLES.issubset(roles):
                    errors.append(f"{rid or f'Satır {idx}'}: eksik mesaj rolü ({sorted(REQUIRED_ROLES - roles)}).")
                joined_text = "\n".join(str(m.get("content") or "") for m in msgs if isinstance(m, dict))
                est_tokens += max(1, len(joined_text) // 4)
                for m in msgs:
                    if isinstance(m, dict) and m.get("role") == "assistant":
                        s_rep = score_slop_and_conciseness(str(m.get("content") or ""))
                        conciseness_vals.append(s_rep["conciseness_score"])
                        wasted_slop_tokens += int(s_rep["wasted_tokens_estimate"])
                        if not s_rep["slop_free"]:
                            slop_contaminated += 1
                leak = memory_rejection_reason(joined_text)
                if leak:
                    errors.append(f"{rid or f'Satır {idx}'}: hassas/gizli içerik tespit edildi ({leak}).")

            tags = rec.get("tags")
            if not isinstance(tags, list) or not [t for t in tags if isinstance(t, str) and t.strip()]:
                errors.append(f"{rid or f'Satır {idx}'}: en az 1 etiket ('tags') zorunludur.")
            else:
                for t in tags:
                    if isinstance(t, str) and t.strip():
                        tag_counter[t.strip()] += 1

        if len(ids) != len(set(ids)):
            errors.append("Tekrarlayan (duplicate) kayıt id değerleri bulundu.")

        return {
            "valid": len(errors) == 0,
            "record_count": len(lines),
            "unique_ids": len(set(ids)),
            "estimated_total_tokens": est_tokens,
            "tag_distribution": dict(tag_counter),
            "slop_quality": {
                "slop_contaminated_records": slop_contaminated,
                "avg_conciseness_score": round(sum(conciseness_vals) / max(1, len(conciseness_vals)), 4),
                "wasted_slop_tokens": wasted_slop_tokens,
            },
            "errors": errors[:25],
        }

    def _validate_dataset(self, payload: dict[str, Any]) -> dict[str, Any]:
        jsonl_text = payload.get("jsonl_text")
        if isinstance(jsonl_text, str) and jsonl_text.strip():
            lines = [ln for ln in jsonl_text.splitlines() if ln.strip()]
            return self._validate_records(lines)
        dataset_name = str(payload.get("dataset_name") or "").strip()
        if not dataset_name:
            raise ValueError("jsonl_text veya dataset_name zorunludur.")
        _, path = self._safe_dataset_path(dataset_name)
        if not path.is_file():
            raise ValueError(f"Veri seti bulunamadı: {dataset_name}")
        lines = [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        return {"dataset_name": path.stem, **self._validate_records(lines)}

    async def _harvest_from_memory(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise LoraStudioApprovalRequired("Eğitim veri seti oluşturmak için approved=true gereklidir.")
        ds_name, dest = self._safe_dataset_path(str(payload.get("dataset_name") or "deeppanda_agent_sft"))
        include_seeds = bool(payload.get("include_builtin_seeds", True))

        examples: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        skipped_sensitive = 0

        if include_seeds:
            for item in BUILTIN_SEED_EXAMPLES:
                examples.append(item)
                seen_ids.add(item["id"])

        if self.gateway is not None:
            try:
                pbs = (await self.gateway.invoke("memory", "list_playbooks", {"limit": 100})).get("playbooks", [])
                for pb in pbs:
                    rec_id = f"pbk-{pb['playbook_id']}"
                    if rec_id in seen_ids:
                        continue
                    ans = "Doğrulanmış çözüm adımları:\n" + "\n".join(
                        f"{i}. {s}" for i, s in enumerate(pb.get("steps", []), 1)
                    )
                    combined = f"{pb.get('title', '')}\n{pb.get('trigger_pattern', '')}\n{ans}"
                    if memory_rejection_reason(combined):
                        skipped_sensitive += 1
                        continue
                    examples.append({
                        "id": rec_id,
                        "tags": ["playbook", str(pb.get("domain") or "general")],
                        "messages": [
                            {
                                "role": "system",
                                "content": "Sen DeepPanda kurallı ve onay duyarlı otonom mühendislik ajanısın.",
                            },
                            {"role": "user", "content": f"Senaryo: {pb['title']} ({pb['trigger_pattern']})"},
                            {"role": "assistant", "content": ans},
                        ],
                    })
                    seen_ids.add(rec_id)
            except (PluginNotFoundError, PluginActionNotFoundError, ValueError):
                pass

            try:
                mems = (await self.gateway.invoke("memory", "timeline", {"limit": 100})).get("memories", [])
                for m in mems:
                    rec_id = f"mem-{m['id']}"
                    if rec_id in seen_ids:
                        continue
                    combined = f"{m.get('title', '')}\n{m.get('content', '')}"
                    if memory_rejection_reason(combined):
                        skipped_sensitive += 1
                        continue
                    examples.append({
                        "id": rec_id,
                        "tags": ["memory", str(m.get("category") or "general")],
                        "messages": [
                            {
                                "role": "system",
                                "content": "Sen DeepPanda kaynak takipli teknik bilgi ve mimari ajanısın.",
                            },
                            {"role": "user", "content": f"{m['title']} hakkında doğrulanmış proje notunu açıkla."},
                            {"role": "assistant", "content": str(m["content"])},
                        ],
                    })
                    seen_ids.add(rec_id)
            except (PluginNotFoundError, PluginActionNotFoundError, ValueError):
                pass

        lines = [json.dumps(ex, ensure_ascii=False) for ex in examples]
        validation = self._validate_records(lines)
        if not validation["valid"]:
            raise ValueError(f"Üretilen veri seti kalite doğrulamasından geçemedi: {validation['errors']}")

        def write_ds() -> str:
            content = "\n".join(lines) + "\n"
            dest.write_text(content, encoding="utf-8")
            return hashlib.sha256(content.encode("utf-8")).hexdigest()

        digest = await run_thread(write_ds, logger)
        return {
            "status": "harvested",
            "dataset_name": ds_name,
            "path": str(dest),
            "sha256": digest,
            "skipped_sensitive": skipped_sensitive,
            "validation": validation,
        }

    def _split_dataset(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise LoraStudioApprovalRequired("Veri setini train/val/test olarak bölmek için approved=true gereklidir.")
        ds_name, src = self._safe_dataset_path(str(payload.get("dataset_name") or "deeppanda_agent_sft"))
        if not src.is_file():
            raise ValueError(f"Bölünecek veri seti bulunamadı: {ds_name}")

        lines = [ln for ln in src.read_text(encoding="utf-8").splitlines() if ln.strip()]
        validation = self._validate_records(lines)
        if not validation["valid"]:
            raise ValueError(f"Bölme öncesi doğrulama hatası: {validation['errors']}")

        # Deterministic SHA-256 ordering so splits are 100% reproducible across machines
        ordered = sorted(lines, key=lambda ln: hashlib.sha256(ln.encode("utf-8")).hexdigest())
        n = len(ordered)
        if n < 3:
            train_lines, val_lines, test_lines = ordered, [], []
        else:
            n_val = max(1, round(n * 0.1))
            n_test = max(1, round(n * 0.1))
            n_train = max(1, n - n_val - n_test)
            train_lines = ordered[:n_train]
            val_lines = ordered[n_train : n_train + n_val]
            test_lines = ordered[n_train + n_val :]

        split_dir = (self.datasets_dir / "splits" / ds_name).resolve()
        split_dir.mkdir(parents=True, exist_ok=True)
        for split_name, subset in (("train", train_lines), ("validation", val_lines), ("test", test_lines)):
            (split_dir / f"{split_name}.jsonl").write_text(
                ("\n".join(subset) + "\n") if subset else "", encoding="utf-8"
            )

        return {
            "status": "split_ready",
            "dataset_name": ds_name,
            "split_dir": str(split_dir),
            "counts": {
                "train": len(train_lines),
                "validation": len(val_lines),
                "test": len(test_lines),
                "total": n,
            },
        }

    def _generate_training_plan(self, payload: dict[str, Any]) -> dict[str, Any]:
        import shlex

        base_model = str(payload.get("base_model") or "Qwen/Qwen2.5-Coder-7B-Instruct").strip()[:160]
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,159}", base_model):
            raise ValueError("base_model geçersiz karakterler içeriyor.")
        vram_gb = float(payload.get("vram_gb") or 8.0)
        ds_name, _ = self._safe_dataset_path(str(payload.get("dataset_name") or "deeppanda_agent_sft"))

        use_4bit = vram_gb <= 16.0
        lora_rank = 16 if vram_gb >= 8.0 else 8
        max_seq = 2048 if vram_gb <= 8.0 else 4096
        adapter_name = f"deeppanda-{re.sub(r'[^a-z0-9]+', '-', ds_name.lower()).strip('-')}-lora"

        wsl_command = (
            f"TORCHINDUCTOR_CACHE_DIR=./.torchinductor_cache python -m trl sft "
            f"--model_name_or_path {shlex.quote(base_model)} "
            f"--dataset_name {shlex.quote(f'splits/{ds_name}/train.jsonl')} "
            f"--use_peft --lora_r {lora_rank} --lora_alpha {lora_rank * 2} "
            f"{'--load_in_4bit ' if use_4bit else ''}"
            f"--per_device_train_batch_size 1 --gradient_accumulation_steps 8 "
            f"--group_by_length --dataloader_drop_last "
            f"--max_seq_length {max_seq} --bf16 --output_dir {shlex.quote(f'outputs/{adapter_name}')}"
        )
        safe_from = re.sub(r"[^a-z0-9._:-]+", "", base_model.split("/")[-1].lower()) or "qwen2.5-coder"
        ollama_modelfile = (
            f"FROM {safe_from}\n"
            f"ADAPTER ./outputs/{adapter_name}\n"
            'PARAMETER temperature 0.2\n'
            'SYSTEM "Sen DeepPanda onay ve politika duyarlı otonom mühendislik ajanısın."\n'
        )
        return {
            "status": "plan_ready",
            "base_model": base_model,
            "vram_gb": vram_gb,
            "quantization": "QLoRA NF4 (4-bit)" if use_4bit else "BF16 LoRA",
            "hyperparameters": {
                "lora_r": lora_rank,
                "lora_alpha": lora_rank * 2,
                "batch_size": 1,
                "gradient_accumulation_steps": 8,
                "max_seq_length": max_seq,
                "learning_rate": "2e-4",
            },
            "wsl2_training_command": wsl_command,
            "ollama_modelfile_preview": ollama_modelfile,
            "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }

    def _score_slop(self, payload: dict[str, Any]) -> dict[str, Any]:
        text = str(payload.get("text") or "")
        if not text.strip():
            raise ValueError("Puanlanacak metin ('text') zorunludur.")
        return score_slop_and_conciseness(text)

    def _clean_slop(self, payload: dict[str, Any]) -> dict[str, Any]:
        raw_text = payload.get("text")
        if isinstance(raw_text, str) and raw_text.strip():
            return strip_conversational_slop(raw_text)

        dataset_name = str(payload.get("dataset_name") or "").strip()
        if not dataset_name:
            raise ValueError("text veya dataset_name belirtilmelidir.")
        ds_name, src = self._safe_dataset_path(dataset_name)
        if not src.is_file():
            raise ValueError(f"Veri seti bulunamadı: {ds_name}")

        save_as = str(payload.get("save_as") or "").strip()
        if save_as and payload.get("approved") is not True:
            raise LoraStudioApprovalRequired("Temizlenmiş veri setini diske kaydetmek için approved=true gereklidir.")

        lines = [ln for ln in src.read_text(encoding="utf-8").splitlines() if ln.strip()]
        cleaned_lines: list[str] = []
        modified_records = 0
        total_tokens_saved = 0

        for ln in lines:
            rec = json.loads(ln)
            rec_changed = False
            for msg in rec.get("messages", []):
                if isinstance(msg, dict) and msg.get("role") == "assistant":
                    res = strip_conversational_slop(str(msg.get("content") or ""))
                    if res["modified"]:
                        msg["content"] = res["cleaned_text"]
                        total_tokens_saved += int(res["tokens_saved_estimate"])
                        rec_changed = True
            if rec_changed:
                modified_records += 1
            cleaned_lines.append(json.dumps(rec, ensure_ascii=False))

        saved_path: str | None = None
        if save_as:
            _, dest = self._safe_dataset_path(save_as)
            dest.write_text("\n".join(cleaned_lines) + "\n", encoding="utf-8")
            saved_path = str(dest)

        return {
            "status": "cleaned_saved" if saved_path else "cleaned_preview",
            "dataset_name": ds_name,
            "total_records": len(lines),
            "modified_records": modified_records,
            "tokens_saved_estimate": total_tokens_saved,
            "saved_path": saved_path,
        }

    def _export_dpo_pairs(self, payload: dict[str, Any]) -> dict[str, Any]:
        import shlex

        dry_run = payload.get("dry_run", True) is not False
        if not dry_run and payload.get("approved") is not True:
            raise LoraStudioApprovalRequired("DPO karşıt eğitim çiftlerini diske yazmak için approved=true gereklidir.")
        pairs = build_contrastive_dpo_pairs()
        ds_name, dest = self._safe_dataset_path(str(payload.get("dataset_name") or "deeppanda_antislop_dpo").strip())
        saved_path: str | None = None
        if not dry_run:
            content = "\n".join(json.dumps(p, ensure_ascii=False) for p in pairs) + "\n"
            dest.write_text(content, encoding="utf-8")
            saved_path = str(dest)

        base_model = str(payload.get("base_model") or "Qwen/Qwen2.5-Coder-7B-Instruct").strip()[:160]
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,159}", base_model):
            raise ValueError("base_model geçersiz karakterler içeriyor.")
        trl_dpo_cmd = (
            f"python -m trl dpo --model_name_or_path {shlex.quote(base_model)} "
            f"--dataset_name {shlex.quote(f'{ds_name}.jsonl')} --use_peft --lora_r 16 --beta 0.1 "
            f"--output_dir {shlex.quote(f'outputs/{ds_name}-dpo')}"
        )
        return {
            "status": "preview" if dry_run else "exported",
            "license": "DeepPanda Clean-Room (Zero-AGPL)",
            "pair_count": len(pairs),
            "saved_path": saved_path,
            "trl_dpo_command": trl_dpo_cmd,
            "pairs": pairs,
        }

    def _resolve_existing_dataset_lines(self, dataset_name: str) -> tuple[str, list[str]]:
        clean = str(dataset_name or "offline_agent_tasks_500").strip().lower().removesuffix(".jsonl")
        if not DATASET_NAME_RE.fullmatch(clean):
            raise ValueError("dataset_name küçük harf, rakam, tire ve alt çizgi içermelidir (2-64 karakter).")
        local_candidate = (self.datasets_dir / f"{clean}.jsonl").resolve() if self.datasets_dir.is_dir() else None
        if local_candidate and local_candidate.is_relative_to(self.datasets_dir) and local_candidate.is_file():
            raw = local_candidate.read_text(encoding="utf-8")
            return clean, [ln for ln in raw.splitlines() if ln.strip()]
        seed_dir = self._seed_datasets_dir()
        seed_candidate = (seed_dir / f"{clean}.jsonl").resolve()
        if seed_candidate.is_relative_to(seed_dir) and seed_candidate.is_file():
            raw = seed_candidate.read_text(encoding="utf-8")
            return clean, [ln for ln in raw.splitlines() if ln.strip()]
        raise ValueError(f"Veri seti bulunamadı: {clean}")

    def _analyze_dynamicity(self, payload: dict[str, Any]) -> dict[str, Any]:
        ds_name, lines = self._resolve_existing_dataset_lines(
            str(payload.get("dataset_name") or "offline_agent_tasks_500")
        )
        batch_size = int(payload.get("batch_size") or 4)
        num_buckets = int(payload.get("num_buckets") or 4)
        align_to = int(payload.get("align_to") or 64)

        lengths: list[int] = []
        for ln in lines:
            rec = json.loads(ln)
            msgs = rec.get("messages") if isinstance(rec, dict) else None
            if isinstance(msgs, list):
                lengths.append(estimate_message_tokens(msgs))
            else:
                lengths.append(max(16, len(ln) // 4))

        dyn_report = analyze_sequence_dynamicity(lengths, batch_size=batch_size, drop_last=False, align_to=1)
        bucket_plan = compute_sequence_buckets(
            lengths,
            num_buckets=num_buckets,
            align_to=align_to,
            batch_size=batch_size,
            drop_last=True,
        )
        return {
            "dataset_name": ds_name,
            "dynamicity": dyn_report,
            "bucketing_plan": bucket_plan,
        }

    def _bucket_dataset(self, payload: dict[str, Any]) -> dict[str, Any]:
        ds_name, lines = self._resolve_existing_dataset_lines(
            str(payload.get("dataset_name") or "offline_agent_tasks_500")
        )
        num_buckets = int(payload.get("num_buckets") or 4)
        align_to = int(payload.get("align_to") or 64)
        batch_size = int(payload.get("batch_size") or 4)
        save_as = str(payload.get("save_as") or "").strip()
        if save_as and payload.get("approved") is not True:
            raise LoraStudioApprovalRequired("Kovalanmış (bucketed) veri setini diske kaydetmek için approved=true gereklidir.")

        parsed_rows: list[tuple[int, dict[str, Any]]] = []
        for ln in lines:
            rec = json.loads(ln)
            msgs = rec.get("messages") if isinstance(rec, dict) else None
            tok_len = estimate_message_tokens(msgs) if isinstance(msgs, list) else max(16, len(ln) // 4)
            parsed_rows.append((tok_len, rec))

        lengths = [t for t, _ in parsed_rows]
        plan = compute_sequence_buckets(
            lengths,
            num_buckets=num_buckets,
            align_to=align_to,
            batch_size=batch_size,
            drop_last=True,
        )
        buckets = plan["buckets"]

        # Sort records by sequence length so DataLoader batches group identical bucket sizes together
        parsed_rows.sort(key=lambda item: item[0])
        out_lines: list[str] = []
        for tok_len, rec in parsed_rows:
            assigned_bucket = next(b for b in buckets if b >= tok_len)
            enriched = {
                **rec,
                "estimated_tokens": tok_len,
                "bucket_seq_len": assigned_bucket,
            }
            out_lines.append(json.dumps(enriched, ensure_ascii=False))

        saved_path: str | None = None
        if save_as:
            _, dest = self._safe_dataset_path(save_as)
            dest.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
            saved_path = str(dest)

        return {
            "status": "bucketed_saved" if saved_path else "bucketed_preview",
            "dataset_name": ds_name,
            "record_count": len(out_lines),
            "buckets": buckets,
            "bucketing_plan": plan,
            "saved_path": saved_path,
        }

    def _scan_dynamic_ops(self, payload: dict[str, Any]) -> dict[str, Any]:
        source_code = str(payload.get("source_code") or "")
        filename = str(payload.get("filename") or "model_forward.py")[:160]
        return scan_python_dynamic_ops(source_code, filename=filename)
