"""Dynamic Shape Detection, Percentile Sequence Bucketing & Recompilation Tracker.

Clean-Room PyTorch / CUDA / LLM adaptation of the core engineering techniques from
Intel Habana's Dynamic Shapes optimization methodology:
1. Input Dynamicity Profiling (`analyze_sequence_dynamicity`) — quantifies unique batch shapes,
   tail-batch remainder recompilations (`drop_last=False`), and naive static padding waste.
2. 64-Aligned Percentile Bucketing (`compute_sequence_buckets`) — groups variable-length SFT/RAG
   sequences into `K` discrete tensor-core-aligned buckets to bound graph compilations while
   minimizing dummy pad-token FLOP waste.
3. Static AST Dynamic-Op Scanner (`scan_python_dynamic_ops`) — detects data-dependent tensor ops
   (`x[x > 0]`, `nonzero`, `unique`, `masked_select`, `.item()` inside `forward()`, and
   `DataLoader` without `drop_last=True`) and suggests static equivalents (`torch.where`).
4. Runtime Module Shape & Recompilation Tracker (`ShapeRecompilationTracker`) — hooks `torch.nn.Module`
   (or records shape traces) to separate input-driven recompilations from suspected dynamic ops.
5. Ollama KV-Cache Context Window Bucketing (`snap_ollama_ctx_bucket`) — eliminates runner
   KV-cache reallocation ping-pong (`8192 <-> 16384`) across multi-step agent turns.
"""

from __future__ import annotations

import ast
import math
from typing import Any

STANDARD_CTX_BUCKETS: tuple[int, ...] = (2048, 4096, 8192, 16384, 32768)
STANDARD_IMAGE_BUCKETS: tuple[int, ...] = (256, 384, 512, 640, 768)


def estimate_message_tokens(messages: list[dict[str, Any]]) -> int:
    total_chars = sum(len(str(m.get("content") or "")) for m in messages if isinstance(m, dict))
    # Approximate ~3.6 UTF-8 chars/token + 6chat-template tokens per message
    return max(16, math.ceil(total_chars / 3.6) + 6 * max(1, len(messages)))


def align_up(value: int, multiple: int = 64) -> int:
    if multiple <= 1:
        return max(1, value)
    return max(multiple, ((max(1, value) + multiple - 1) // multiple) * multiple)


def snap_ollama_ctx_bucket(
    requested_ctx: int,
    *,
    floor_ctx: int = 0,
    buckets: tuple[int, ...] = STANDARD_CTX_BUCKETS,
) -> int:
    """Snap `num_ctx` to a discrete bucket >= `max(requested_ctx, floor_ctx)` to avoid KV-cache reallocation."""
    target = max(int(requested_ctx), int(floor_ctx))
    for b in sorted(buckets):
        if b >= target:
            return b
    return align_up(target, 1024)


def snap_image_resolution_bucket(size: int, buckets: tuple[int, ...] = STANDARD_IMAGE_BUCKETS) -> int:
    """Snap an image dimension to the nearest standard 64-aligned UNet bucket."""
    return min(buckets, key=lambda b: abs(b - int(size)))


def analyze_sequence_dynamicity(
    lengths: list[int],
    *,
    batch_size: int = 4,
    drop_last: bool = False,
    align_to: int = 1,
) -> dict[str, Any]:
    """Profile batch shape diversity and padding waste across a sequence dataset."""
    if batch_size < 1 or batch_size > 1024:
        raise ValueError("batch_size must be between 1 and 1024.")
    clean = [max(1, int(x)) for x in lengths if int(x) > 0]
    if not clean:
        raise ValueError("lengths must contain at least one positive integer.")

    max_global = align_up(max(clean), align_to)
    min_global = min(clean)
    total_real_tokens = 0
    total_dynamic_padded = 0
    total_naive_static_padded = 0
    batch_shapes: list[tuple[int, int]] = []

    for start in range(0, len(clean), batch_size):
        batch = clean[start : start + batch_size]
        if drop_last and len(batch) < batch_size:
            continue
        bs = len(batch)
        batch_max = align_up(max(batch), align_to)
        batch_shapes.append((bs, batch_max))
        real_sum = sum(batch)
        total_real_tokens += real_sum
        total_dynamic_padded += bs * batch_max
        total_naive_static_padded += bs * max_global

    unique_shapes = sorted(set(batch_shapes))
    tail_shape_mismatch = (len(clean) % batch_size != 0) and not drop_last
    naive_waste = (
        round((total_naive_static_padded - total_real_tokens) / total_naive_static_padded, 4)
        if total_naive_static_padded > 0
        else 0.0
    )
    dynamic_waste = (
        round((total_dynamic_padded - total_real_tokens) / total_dynamic_padded, 4)
        if total_dynamic_padded > 0
        else 0.0
    )

    unique_count = len(unique_shapes)
    if unique_count <= 3:
        level = "low"
    elif unique_count <= 10:
        level = "moderate"
    else:
        level = "high"

    recommendations: list[str] = []
    if tail_shape_mismatch:
        recommendations.append(
            "Son parti (tail batch) daha küçük boyutta olduğu için ekstra derleme tetikler; eğitimde `dataloader_drop_last=True` kullanın."
        )
    if unique_count > 6:
        recommendations.append(
            f"Veri setinde {unique_count} farklı `(batch, seq_len)` şekli tespit edildi; yüzdelik dilim (percentile) "
            "bucketing + `group_by_length=True` ile benzersiz şekil sayısını 4–6 kovaya indirin."
        )
    if naive_waste >= 0.35:
        recommendations.append(
            f"Tüm örnekleri maksimum uzunluğa ({max_global}) sabitlemek %{round(naive_waste * 100, 1)} dolgu (pad) "
            "israfına yol açar; tekil sabit dolgu yerine kademeli (bucketed) dolgu tercih edin."
        )

    return {
        "sample_count": len(clean),
        "batch_size": batch_size,
        "drop_last": drop_last,
        "min_length": min_global,
        "max_length": max_global,
        "mean_length": round(sum(clean) / len(clean), 1),
        "total_batches": len(batch_shapes),
        "unique_shape_count": unique_count,
        "unique_shapes_preview": [{"batch": b, "seq_len": s} for b, s in unique_shapes[:16]],
        "tail_batch_causes_extra_shape": tail_shape_mismatch,
        "dynamic_batch_pad_waste_ratio": dynamic_waste,
        "naive_static_max_pad_waste_ratio": naive_waste,
        "dynamicity_level": level,
        "recommendations": recommendations,
    }


def compute_sequence_buckets(
    lengths: list[int],
    *,
    num_buckets: int = 4,
    align_to: int = 64,
    batch_size: int = 4,
    drop_last: bool = True,
    max_seq_cap: int | None = None,
) -> dict[str, Any]:
    """Compute percentile-based, tile-aligned sequence buckets and simulate length-grouped batching."""
    if not 1 <= num_buckets <= 16:
        raise ValueError("num_buckets must be between 1 and 16.")
    if align_to < 1 or align_to > 1024:
        raise ValueError("align_to must be between 1 and 1024.")
    clean = [
        min(max(1, int(x)), int(max_seq_cap)) if max_seq_cap else max(1, int(x))
        for x in lengths
        if int(x) > 0
    ]
    if not clean:
        raise ValueError("lengths must contain at least one positive integer.")

    sorted_lens = sorted(clean)
    n = len(sorted_lens)
    raw_bounds: list[int] = []
    for i in range(1, num_buckets + 1):
        idx = min(n - 1, max(0, math.ceil((i / num_buckets) * n) - 1))
        bound = align_up(sorted_lens[idx], align_to)
        if max_seq_cap:
            bound = min(bound, align_up(int(max_seq_cap), align_to))
        if not raw_bounds or bound > raw_bounds[-1]:
            raw_bounds.append(bound)

    # Ensure largest item always fits in top bucket
    top_needed = align_up(sorted_lens[-1], align_to)
    raw_bounds[-1] = max(raw_bounds[-1], top_needed)

    bucket_counts = {b: 0 for b in raw_bounds}
    for length in clean:
        chosen = next(b for b in raw_bounds if b >= length)
        bucket_counts[chosen] += 1

    # Simulate length-sorted + bucket-padded batches (equivalent to HuggingFace/TRL group_by_length + bucket pad)
    total_real = 0
    total_bucket_padded = 0
    bucket_batch_shapes: set[tuple[int, int]] = set()
    for start in range(0, len(sorted_lens), batch_size):
        batch = sorted_lens[start : start + batch_size]
        if drop_last and len(batch) < batch_size:
            continue
        max_in_batch = max(batch)
        bucket_len = next(b for b in raw_bounds if b >= max_in_batch)
        bucket_batch_shapes.add((len(batch), bucket_len))
        total_real += sum(batch)
        total_bucket_padded += len(batch) * bucket_len

    bucket_waste = (
        round((total_bucket_padded - total_real) / total_bucket_padded, 4)
        if total_bucket_padded > 0
        else 0.0
    )
    baseline = analyze_sequence_dynamicity(clean, batch_size=batch_size, drop_last=False, align_to=1)

    return {
        "buckets": raw_bounds,
        "align_to": align_to,
        "bucket_distribution": [
            {"bucket_seq_len": b, "record_count": bucket_counts[b]} for b in raw_bounds
        ],
        "before_unique_shapes": baseline["unique_shape_count"],
        "after_unique_shapes": len(bucket_batch_shapes),
        "recompilation_reduction_pct": (
            round(
                max(0.0, (baseline["unique_shape_count"] - len(bucket_batch_shapes)) / baseline["unique_shape_count"])
                * 100.0,
                1,
            )
            if baseline["unique_shape_count"] > 0
            else 0.0
        ),
        "naive_static_pad_waste_ratio": baseline["naive_static_max_pad_waste_ratio"],
        "bucketed_pad_waste_ratio": bucket_waste,
    }


DYNAMIC_OP_CALLS: dict[str, tuple[str, str]] = {
    "nonzero": (
        "high",
        "Çıktı boyutu tensör değerlerine bağlıdır; maske çarpımı veya `torch.where(cond, x, torch.zeros_like(x))` kullanın.",
    ),
    "unique": (
        "high",
        "`unique` veri bağımlı şekil üretir; ön işleme (CPU) aşamasına taşıyın veya sabit boyutlu `bincount`/`scatter_add` kullanın.",
    ),
    "masked_select": (
        "high",
        "`masked_select` değişken uzunluklu 1B tensör döndürür; sabit şekilli `torch.where(mask, x, 0)` ile değiştirin.",
    ),
    "argwhere": (
        "high",
        "`argwhere` veri bağımlı indeks sayısı döndürür; sabit şekilli maskeleme tercih edin.",
    ),
}


def scan_python_dynamic_ops(source_code: str, filename: str = "<source>") -> dict[str, Any]:
    """Static AST analyzer flagging PyTorch dynamic-shape ops, sync graph breaks, and DataLoader tail-batches."""
    if not isinstance(source_code, str) or not source_code.strip():
        raise ValueError("source_code must be non-empty Python code.")
    if len(source_code) > 500_000:
        raise ValueError("source_code exceeds 500 KB static scan limit.")
    try:
        tree = ast.parse(source_code, filename=filename)
    except SyntaxError as exc:
        raise ValueError(f"Python sözdizimi hatası ({filename}:{exc.lineno}): {exc.msg}") from exc

    findings: list[dict[str, Any]] = []

    class _Visitor(ast.NodeVisitor):
        def __init__(self) -> None:
            self.in_forward = False

        def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
            prev = self.in_forward
            if node.name == "forward":
                self.in_forward = True
            self.generic_visit(node)
            self.in_forward = prev

        def visit_Subscript(self, node: ast.Subscript) -> None:
            # Detect boolean mask indexing like x[x > 0] or x[mask_cmp]
            sl = node.slice
            if isinstance(sl, ast.Compare) or (
                isinstance(sl, ast.BoolOp)
                or (isinstance(sl, ast.UnaryOp) and isinstance(sl.op, ast.Invert))
            ):
                findings.append({
                    "line": node.lineno,
                    "kind": "boolean_mask_indexing",
                    "severity": "high",
                    "in_forward": self.in_forward,
                    "expression": ast.unparse(node)[:120],
                    "remediation": (
                        "Koşullu dilimleme (`x[x > 0]`) her adımda farklı çıktı boyutu üretir; "
                        "`torch.where(cond, x, torch.zeros_like(x))` ile statik şekle dönüştürün."
                    ),
                })
            self.generic_visit(node)

        def visit_Call(self, node: ast.Call) -> None:
            fn_name = ""
            if isinstance(node.func, ast.Name):
                fn_name = node.func.id
            elif isinstance(node.func, ast.Attribute):
                fn_name = node.func.attr

            if fn_name in DYNAMIC_OP_CALLS:
                sev, fix = DYNAMIC_OP_CALLS[fn_name]
                findings.append({
                    "line": node.lineno,
                    "kind": f"dynamic_op_{fn_name}",
                    "severity": sev,
                    "in_forward": self.in_forward,
                    "expression": ast.unparse(node)[:120],
                    "remediation": fix,
                })
            elif fn_name in {"item", "tolist"} and self.in_forward:
                findings.append({
                    "line": node.lineno,
                    "kind": f"host_sync_in_forward_{fn_name}",
                    "severity": "medium",
                    "in_forward": True,
                    "expression": ast.unparse(node)[:120],
                    "remediation": (
                        "`forward()` içinde `.item()` / `.tolist()` çağrısı GPU->CPU senkronizasyonu ve "
                        "`torch.compile` graf kırılmasına (graph break) yol açar; tensör operasyonları kullanın."
                    ),
                })
            elif fn_name == "DataLoader":
                kw_map = {kw.arg: kw.value for kw in node.keywords if kw.arg}
                drop_val = kw_map.get("drop_last")
                is_true = isinstance(drop_val, ast.Constant) and drop_val.value is True
                if not is_true:
                    findings.append({
                        "line": node.lineno,
                        "kind": "dataloader_missing_drop_last",
                        "severity": "low",
                        "in_forward": self.in_forward,
                        "expression": ast.unparse(node)[:120],
                        "remediation": (
                            "`DataLoader(..., drop_last=True)` eklenmezse son kalan küçük parti (tail batch) "
                            "ekstra şekil derlemesi tetikler."
                        ),
                    })
            self.generic_visit(node)

    _Visitor().visit(tree)
    return {
        "filename": filename,
        "finding_count": len(findings),
        "static_graph_ready": not any(f["severity"] in {"high", "medium"} for f in findings),
        "findings": findings,
    }


def _extract_shapes(obj: Any) -> Any:
    if hasattr(obj, "shape") and isinstance(tuple(obj.shape), tuple):
        return tuple(int(d) for d in obj.shape)
    if isinstance(obj, (list, tuple)):
        return tuple(_extract_shapes(item) for item in obj[:16])
    if isinstance(obj, dict):
        return tuple((str(k), _extract_shapes(v)) for k, v in sorted(obj.items())[:16])
    return type(obj).__name__


class ShapeRecompilationTracker:
    """Clean-Room PyTorch equivalent of `detect_recompilation_auto_model` using forward hooks or manual traces."""

    def __init__(self) -> None:
        self._seen_in: dict[str, set[Any]] = {}
        self._seen_pairs: dict[str, set[tuple[Any, Any]]] = {}
        self.step_events: list[dict[str, Any]] = []
        self._handles: list[Any] = []
        self.current_step: int = 0

    def step(self) -> None:
        self.current_step += 1

    def record_step(
        self,
        module_name: str,
        in_shape: Any,
        out_shape: Any,
        *,
        class_name: str = "Module",
        step: int | None = None,
    ) -> dict[str, Any] | None:
        step_idx = self.current_step if step is None else int(step)
        seen_inputs = self._seen_in.setdefault(module_name, set())
        seen_io = self._seen_pairs.setdefault(module_name, set())

        new_in = in_shape not in seen_inputs
        new_out = (in_shape, out_shape) not in seen_io
        seen_inputs.add(in_shape)
        seen_io.add((in_shape, out_shape))

        if not new_in and not new_out:
            return None

        comment = (
            "Recompiled due to new input shape"
            if new_in
            else "Already processed input shape still produced new output shape (dynamic op suspected)"
        )
        event = {
            "step": step_idx,
            "module": module_name,
            "class": class_name,
            "new_in": new_in,
            "new_out": new_out,
            "in_shape": in_shape,
            "out_shape": out_shape,
            "suspected_dynamic_op": (not new_in and new_out),
            "comment": comment,
        }
        self.step_events.append(event)
        return event

    def attach(self, model: Any, prefix: str = "Net") -> ShapeRecompilationTracker:
        """Attach PyTorch `register_forward_hook` listeners to every module in `model`."""
        for name, submodule in model.named_modules():
            mod_label = f"{prefix}/{name}" if name else prefix
            cls_label = f"{type(submodule).__module__}.{type(submodule).__qualname__}"

            def _hook(_mod: Any, inputs: Any, output: Any, label: str = mod_label, cls: str = cls_label) -> None:
                self.record_step(label, _extract_shapes(inputs), _extract_shapes(output), class_name=cls)

            self._handles.append(submodule.register_forward_hook(_hook))
        return self

    def detach(self) -> None:
        for h in self._handles:
            h.remove()
        self._handles.clear()

    def analyse_dynamicity(self) -> dict[str, Any]:
        counts: dict[str, int] = {}
        dyn_op_modules: set[str] = set()
        for ev in self.step_events:
            mod = ev["module"]
            counts[mod] = counts.get(mod, 0) + 1
            if ev["suspected_dynamic_op"]:
                dyn_op_modules.add(mod)

        leaderboard = [
            {
                "module": mod,
                "recompilation_count": cnt,
                "suspected_dynamic_op": mod in dyn_op_modules,
            }
            for mod, cnt in sorted(
                counts.items(),
                key=lambda kv: (-kv[1], 0 if kv[0] in dyn_op_modules else 1, kv[0]),
            )
        ]
        return {
            "total_recompilation_events": len(self.step_events),
            "suspected_dynamic_op_modules": sorted(dyn_op_modules),
            "step_events": list(self.step_events),
            "module_leaderboard": leaderboard,
        }
