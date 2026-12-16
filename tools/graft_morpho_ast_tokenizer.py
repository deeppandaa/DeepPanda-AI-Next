"""DP-CMG: DeepPanda Morpho-AST Contextual Manifold Tokenizer Extension & Neural Embedding Graft.

Implements the lossless 4-stage vocabulary & embedding upgrade without corrupting pretrained weights:
1. Append-Only Native ByteLevel BPE Merge Extension (0% ID permutation on existing 0..V_old-1 tokens).
2. DP-CMG Dual-Space Embedding Solve:
   - Component 1 (v_lex): Root-biased inverse-self-information weighted composition of subword vectors.
   - Component 2 (v_ctx): Single-pass self-distilled causal `norm_out` hidden-manifold top-16 dual projection.
   - Norm-preserving fusion (`0.65 * v_lex + 0.35 * v_ctx`) rescaled to expected token embedding norm.
3. Stage A — Frozen-Backbone Surgical Row Calibration (only [V_old : V_new] embedding rows receive gradient).
4. Stage B — Low-LR Harmonic Full-Model Polish via `train_from_scratch_inprocess(resume_weights=True)`.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.native_brain_core import (
    ALL_CONTROL_TOKENS,
    NativeBrainConfig,
    _build_torch_classes,
    build_multitask_dataset,
    configure_gpu_accelerators,
    train_from_scratch_inprocess,
)

# Turkish morphology fragments + reasoning + Python AST / DeepPanda domain atoms boosted 1.5x during merge mining
_MORPHO_AST_RE = re.compile(
    r"(?:lar|ler|nin|nın|nun|nün|yor|ecek|acak|arak|erek|daki|deki|dır|dir|tır|tir|mez|maz|"
    r"async|def|invoke|return|assert|import|dataclass|self|payload|action|plugin|selftest|"
    r"TOOL_EXEC|THINK|ANSWER|robot|marlin|proxydhcp|ed25519|vana1|moment|gcode|pyinstaller|"
    r"öncül|sonuç|çevir|güvenlik|kontrol|eklenti|doğrula)$",
    re.IGNORECASE,
)


def _morpho_ast_multiplier(piece_str: str) -> float:
    clean = piece_str.lstrip("\u0120").strip()
    if len(clean) >= 3 and _MORPHO_AST_RE.search(clean):
        return 1.5
    return 1.0


def extend_bpe_tokenizer_append_only(
    base_dir: Path,
    *,
    target_vocab_size: int,
    corpus_texts: list[str],
) -> dict[str, Any]:
    """Extend ByteLevel BPE merges append-only so every existing ID `0..V_old-1` stays identical."""
    from tokenizers import Tokenizer  # type: ignore[import-untyped]
    from tokenizers.pre_tokenizers import ByteLevel  # type: ignore[import-untyped]

    tok_path = base_dir / "tokenizer.json"
    tok_json = json.loads(tok_path.read_text(encoding="utf-8"))
    model_obj = tok_json["model"]
    vocab: dict[str, int] = dict(model_obj["vocab"])
    merges: list[list[str]] = [
        m if isinstance(m, list) else m.split(" ", 1) for m in (model_obj.get("merges") or [])
    ]
    v_old = len(vocab)
    if target_vocab_size <= v_old or target_vocab_size % 8 != 0:
        raise ValueError(f"target_vocab_size ({target_vocab_size}) must be > {v_old} and divisible by 8")

    old_tok = Tokenizer.from_file(str(tok_path))
    id_to_piece: list[str] = [""] * v_old
    for piece, tid in vocab.items():
        if 0 <= int(tid) < v_old:
            id_to_piece[int(tid)] = piece

    special_set = set(ALL_CONTROL_TOKENS) | {str(a.get("content")) for a in (tok_json.get("added_tokens") or []) if isinstance(a, dict)}
    split_re = re.compile("(" + "|".join(re.escape(s) for s in sorted(special_set, key=len, reverse=True)) + ")")
    pre_tok = ByteLevel(add_prefix_space=False)

    # Remove any redundant unused span_counts pass and count raw word/code spans cleanly
    raw_word_counts: Counter[str] = Counter()
    for txt in corpus_texts:
        for seg in split_re.split(txt):
            if not seg or seg in special_set:
                continue
            for _piece_bl, (start, end) in pre_tok.pre_tokenize_str(seg):
                raw_sub = seg[start:end]
                if len(raw_sub) >= 2:
                    raw_word_counts[raw_sub] += 1

    # Retain top 45,000 most informative word/code spans for fast, clean BPE merge mining
    encoded_spans: list[tuple[list[int], int]] = []
    for raw_sub, cnt in raw_word_counts.most_common(45000):
        ids = old_tok.encode(raw_sub, add_special_tokens=False).ids
        if len(ids) >= 2:
            encoded_spans.append((list(ids), cnt))

    # Build initial adjacent pair utility index across encoded_spans
    pair_counts: Counter[tuple[int, int]] = Counter()
    pair_to_spans: dict[tuple[int, int], set[int]] = {}
    for s_idx, (seq, cnt) in enumerate(encoded_spans):
        for i in range(len(seq) - 1):
            pair = (seq[i], seq[i + 1])
            pair_counts[pair] += cnt
            pair_to_spans.setdefault(pair, set()).add(s_idx)

    needed = target_vocab_size - v_old
    new_token_specs: list[tuple[int, int, int, str]] = []  # (new_id, left_id, right_id, merged_piece)

    for _step in range(needed):
        # Pick highest utility valid pair (skip already-in-vocab or control tokens)
        best_pair: tuple[int, int] | None = None
        best_util = -1.0
        for min_cnt in (2, 1):
            for pair, cnt in pair_counts.most_common(96):
                if cnt < min_cnt:
                    break
                a_id, b_id = pair
                if a_id >= len(id_to_piece) or b_id >= len(id_to_piece):
                    continue
                a_str, b_str = id_to_piece[a_id], id_to_piece[b_id]
                if not a_str or not b_str or a_str in special_set or b_str in special_set:
                    continue
                merged_str = a_str + b_str
                if merged_str in vocab or len(merged_str) > 28:
                    continue
                util = float(cnt) * _morpho_ast_multiplier(merged_str)
                if util > best_util:
                    best_util = util
                    best_pair = pair
            if best_pair is not None:
                break
        if best_pair is None:
            break

        a_id, b_id = best_pair
        a_str, b_str = id_to_piece[a_id], id_to_piece[b_id]
        merged_str = a_str + b_str
        new_id = len(vocab)
        vocab[merged_str] = new_id
        id_to_piece.append(merged_str)
        merges.append([a_str, b_str])
        new_token_specs.append((new_id, a_id, b_id, merged_str))

        affected = list(pair_to_spans.get(best_pair, ()))
        for s_idx in affected:
            seq, cnt = encoded_spans[s_idx]
            if len(seq) < 2:
                continue
            for i in range(len(seq) - 1):
                old_p = (seq[i], seq[i + 1])
                pair_counts[old_p] -= cnt
                if pair_counts[old_p] <= 0:
                    pair_counts.pop(old_p, None)
            new_seq: list[int] = []
            i = 0
            while i < len(seq):
                if i + 1 < len(seq) and seq[i] == a_id and seq[i + 1] == b_id:
                    new_seq.append(new_id)
                    i += 2
                else:
                    new_seq.append(seq[i])
                    i += 1
            encoded_spans[s_idx] = (new_seq, cnt)
            for i in range(len(new_seq) - 1):
                npair = (new_seq[i], new_seq[i + 1])
                pair_counts[npair] += cnt
                pair_to_spans.setdefault(npair, set()).add(s_idx)
        pair_to_spans.pop(best_pair, None)

    v_new = len(vocab)
    if v_new != target_vocab_size:
        raise RuntimeError(f"Mined {v_new} < target {target_vocab_size}; add more corpus text")

    tok_json["model"]["vocab"] = vocab
    tok_json["model"]["merges"] = merges
    tok_tmp = base_dir / "tokenizer.graft.tmp.json"
    tok_tmp.write_text(json.dumps(tok_json, ensure_ascii=False, indent=2), encoding="utf-8")
    new_tok = Tokenizer.from_file(str(tok_tmp))

    # Strict invariants: 0 ID drift on 0..V_old-1 + lossless round-trip + compression check
    for k, oid in model_obj["vocab"].items():
        if new_tok.token_to_id(k) != int(oid):
            tok_tmp.unlink(missing_ok=True)
            raise RuntimeError(f"Old token ID drift detected on {k!r}")

    probe_strs = [
        "DeepPanda yerel sinir ağı eklentileri doğrulayarak çevrimdışı çalışır ve donanımı korur.",
        "tükrçe soruya inglizce cevap verme mğşteri lisans vana1 kotnrol et lasım",
        "async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]: return {'ok': True}",
        '<TOOL_EXEC> {"plugin": "deeppanda_native_brain", "action": "device_pipeline_discover", "args": {}} </TOOL_EXEC>',
    ]
    old_total, new_total = 0, 0
    for ps in probe_strs:
        o_ids = old_tok.encode(ps).ids
        n_ids = new_tok.encode(ps).ids
        dec = new_tok.decode(n_ids, skip_special_tokens=False)
        if dec != ps or "\ufffd" in dec:
            tok_tmp.unlink(missing_ok=True)
            raise RuntimeError(f"UTF-8 round-trip failure on {ps!r} -> {dec!r}")
        old_total += len(o_ids)
        new_total += len(n_ids)

    return {
        "tok_tmp": tok_tmp,
        "v_old": v_old,
        "v_new": v_new,
        "added_merges": len(new_token_specs),
        "new_token_specs": new_token_specs,
        "probe_tokens_old": old_total,
        "probe_tokens_new": new_total,
        "compression_gain_pct": round(100.0 * (old_total - new_total) / max(1, old_total), 2),
        "sample_merged_pieces": [s[3].replace("\u0120", " ") for s in new_token_specs[:24]],
    }


def _flatten_constituents(
    tid: int,
    v_old: int,
    spec_map: dict[int, tuple[int, int]],
) -> list[int]:
    if tid < v_old or tid not in spec_map:
        return [tid]
    l_id, r_id = spec_map[tid]
    return _flatten_constituents(l_id, v_old, spec_map) + _flatten_constituents(r_id, v_old, spec_map)


def apply_dp_cmg_embedding_graft(
    base_dir: Path,
    *,
    target_vocab_size: int,
    stage_a_epochs: int,
    stage_b_epochs: int,
    stage_b_lr: float,
    batch_size: int,
    repeat_factor: int,
    profile: str,
) -> dict[str, Any]:
    """Execute Append-Only BPE + DP-CMG Dual-Space Manifold Solve + Stage A & Stage B Calibration."""
    import torch
    import torch.nn.functional as F
    from tokenizers import Tokenizer  # type: ignore[import-untyped]
    from torch.utils.data import DataLoader, Dataset

    t0 = time.perf_counter()
    build_multitask_dataset(base_dir=base_dir, repeat_factor=max(2, min(repeat_factor, 4)))
    train_rows = [
        json.loads(line)
        for line in (base_dir / "train_split.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    cap_path = REPO_ROOT / "data" / "native_brain" / "capability_expansion" / "capability_expansion_corpus.jsonl"
    cap_rows = (
        [json.loads(line) for line in cap_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        if cap_path.is_file()
        else []
    )
    corpus_texts = [f"{r['prompt']} {r['completion']}" for r in (*train_rows, *cap_rows, *cap_rows)]
    for src_glob in (
        list((REPO_ROOT / "backend" / "app").rglob("*.py")),
        list((REPO_ROOT / "tools").glob("*.py")),
        list(REPO_ROOT.glob("README*.md")),
    ):
        for p in src_glob:
            try:
                corpus_texts.append(p.read_text(encoding="utf-8", errors="ignore")[:4000])
            except OSError:
                continue

    ext_info = extend_bpe_tokenizer_append_only(
        base_dir,
        target_vocab_size=target_vocab_size,
        corpus_texts=corpus_texts,
    )
    v_old = int(ext_info["v_old"])
    v_new = int(ext_info["v_new"])
    tok_tmp: Path = ext_info["tok_tmp"]
    old_tok = Tokenizer.from_file(str(base_dir / "tokenizer.json"))
    new_tok = Tokenizer.from_file(str(tok_tmp))

    DeepPandaBrainCore, _torch = _build_torch_classes()
    configure_gpu_accelerators()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

    meta = json.loads((base_dir / "brain_config.json").read_text(encoding="utf-8"))
    old_cfg = NativeBrainConfig(**meta["model_config"])
    sd_old = torch.load(base_dir / "deeppanda_brain_core.pt", map_location="cpu", weights_only=True)
    model_dtype = sd_old["tok_emb.weight"].dtype

    old_model = DeepPandaBrainCore(old_cfg).to(device=device, dtype=model_dtype)
    old_model.load_state_dict(
        {k: (v.to(device=device, dtype=model_dtype) if v.is_floating_point() else v.to(device=device)) for k, v in sd_old.items()}
    )
    old_model.eval()

    # Token frequencies on training corpus for self-information lexical weights
    tok_freq: Counter[int] = Counter()
    all_old_seqs: list[list[int]] = []
    bos_id = int(old_tok.token_to_id("<BOS>"))
    for row in (*cap_rows[:1200], *train_rows[:800]):
        ids = [bos_id, *old_tok.encode(row["prompt"]).ids, *old_tok.encode(row["completion"]).ids][:192]
        if len(ids) >= 6:
            all_old_seqs.append(ids)
            tok_freq.update(ids)
    total_toks = float(sum(tok_freq.values()) or 1.0)

    # Collect target head tokens we need contextual manifold projections for
    spec_map = {int(nid): (int(lid), int(rid)) for nid, lid, rid, _ in ext_info["new_token_specs"]}
    new_constit: dict[int, list[int]] = {
        int(nid): _flatten_constituents(int(nid), v_old, spec_map) for nid in spec_map
    }
    wanted_first_sub: dict[int, list[int]] = {}
    for nid, subs in new_constit.items():
        wanted_first_sub.setdefault(subs[0], []).append(nid)

    e_old_f = old_model.tok_emb.weight.detach().float()  # [V_old, d_model]
    d_model = int(e_old_f.shape[1])
    ctx_sums = torch.zeros((v_old, d_model), dtype=torch.float32, device=device)
    ctx_hits = torch.zeros((v_old,), dtype=torch.int32, device=device)

    # Single batched @torch.no_grad() pass extracting causal norm_out manifold neighborhoods
    pad_id = int(old_tok.token_to_id("<PAD>"))
    use_bf16_amp = bool(device.type == "cuda" and model_dtype == torch.bfloat16)
    with torch.no_grad():
        for start in range(0, min(len(all_old_seqs), 1600), 32):
            chunk = all_old_seqs[start : start + 32]
            mlen = max(len(x) for x in chunk)
            batch_t = torch.tensor(
                [x + [pad_id] * (mlen - len(x)) for x in chunk],
                dtype=torch.long,
                device=device,
            )
            with torch.amp.autocast("cuda", dtype=torch.bfloat16, enabled=use_bf16_amp):
                x_h = old_model.tok_emb(batch_t)
                for blk in old_model.blocks:
                    x_h, _ = blk(x_h, old_model._rope_cos, old_model._rope_sin, past_kv=None, use_cache=False)
                h_norm = old_model.norm_out(x_h).float()  # [B, L, d]

            for bi, seq in enumerate(chunk):
                for pos in range(len(seq) - 1):
                    nxt = seq[pos + 1]
                    if nxt not in wanted_first_sub or int(ctx_hits[nxt].item()) >= 16:
                        continue
                    logits = h_norm[bi, pos] @ e_old_f.T  # [V_old]
                    top_v, top_i = torch.topk(logits, 16)
                    top_p = F.softmax(top_v / 0.8, dim=-1)
                    ctx_sums[nxt] += top_p @ e_old_f[top_i]
                    ctx_hits[nxt] += 1

    # Dual-space solve: v_fused = 0.65 * v_lex + 0.35 * v_ctx (or v_lex if 0 hits), norm-matched!
    row_norms = e_old_f.norm(dim=-1)
    new_emb_cpu = torch.empty((v_new, d_model), dtype=model_dtype)
    new_emb_cpu[:v_old].copy_(sd_old["tok_emb.weight"])

    ctx_populated = 0
    for nid in range(v_old, v_new):
        subs = new_constit.get(nid, [0])
        weights = []
        for idx_s, sid in enumerate(subs):
            info = -math.log((tok_freq.get(sid, 0) + 1.0) / total_toks)
            weights.append(info * (1.25 if idx_s == 0 else 1.0))
        w_sum = sum(weights) or 1.0
        alphas = [w / w_sum for w in weights]

        sub_t = torch.tensor(subs, dtype=torch.long, device=device)
        alpha_t = torch.tensor(alphas, dtype=torch.float32, device=device).unsqueeze(1)
        v_lex = (alpha_t * e_old_f[sub_t]).sum(dim=0)
        target_norm = float((alpha_t.squeeze(1) * row_norms[sub_t]).sum().item())

        first_s = subs[0]
        hits = int(ctx_hits[first_s].item())
        if hits > 0:
            v_ctx = ctx_sums[first_s] / float(hits)
            fused = 0.65 * v_lex + 0.35 * v_ctx
            ctx_populated += 1
        else:
            fused = v_lex
        cur_n = float(fused.norm().item()) or 1.0
        new_emb_cpu[nid].copy_((fused * (target_norm / cur_n)).to(dtype=model_dtype).cpu())

    del old_model
    if device.type == "cuda":
        torch.cuda.empty_cache()

    # Build expanded model with grafted embeddings and run Stage A (frozen backbone row lock)
    new_cfg_dict = dict(meta["model_config"])
    new_cfg_dict["vocab_size"] = v_new
    new_cfg = NativeBrainConfig(**new_cfg_dict)
    grafted_sd = dict(sd_old)
    grafted_sd["tok_emb.weight"] = new_emb_cpu
    if "lm_head.weight" in grafted_sd:
        grafted_sd["lm_head.weight"] = new_emb_cpu

    model = DeepPandaBrainCore(new_cfg).to(device=device, dtype=model_dtype)
    model.load_state_dict(
        {k: (v.to(device=device, dtype=model_dtype) if v.is_floating_point() else v.to(device=device)) for k, v in grafted_sd.items()}
    )

    # Freeze all non-embedding parameters & mask grad[:V_old] = 0 so only [V_old:V_new] learn in Stage A
    for name, param in model.named_parameters():
        if name == "tok_emb.weight":
            param.requires_grad = True
        else:
            param.requires_grad = False

    def _mask_old_rows(grad: torch.Tensor) -> torch.Tensor:
        out = grad.clone()
        out[:v_old].zero_()
        return out

    hook_handle = model.tok_emb.weight.register_hook(_mask_old_rows)

    eos_id = int(new_tok.token_to_id("<EOS>"))
    pad_new = int(new_tok.token_to_id("<PAD>"))
    seq_cap = min(new_cfg.max_seq_len, 768)

    class _GraftDS(Dataset):
        def __init__(self, rows: list[dict[str, str]]) -> None:
            self.samples: list[tuple[list[int], list[int]]] = []
            for row in rows:
                pi = new_tok.encode(row["prompt"]).ids
                ci = new_tok.encode(row["completion"]).ids
                full_raw = [bos_id, *pi, *ci, eos_id]
                full = [*full_raw[: seq_cap - 1], eos_id] if len(full_raw) > seq_cap else full_raw
                if len(full) < 4:
                    continue
                p_len = min(len(full), 1 + len(pi))
                labels = [-100] * p_len + full[p_len:]
                self.samples.append((full[:-1], labels[1:]))

        def __len__(self) -> int:
            return len(self.samples)

        def __getitem__(self, idx: int) -> tuple[list[int], list[int]]:
            return self.samples[idx]

    def _collate(batch: list[tuple[list[int], list[int]]]) -> tuple[Any, Any]:
        ml = max(len(x) for x, _ in batch)
        al = min(new_cfg.max_seq_len - 1, max(8, ((ml + 7) // 8) * 8))
        xs, ys = [], []
        for x_seq, y_seq in batch:
            pn = al - len(x_seq)
            xs.append([*x_seq, *([pad_new] * pn)] if pn > 0 else x_seq[:al])
            ys.append([*y_seq, *([-100] * pn)] if pn > 0 else y_seq[:al])
        return torch.tensor(xs, dtype=torch.long), torch.tensor(ys, dtype=torch.long)

    g_bs = 4 if new_cfg.n_layers >= 24 else max(4, min(batch_size, 16))
    g_ds = _GraftDS(train_rows)
    g_loader = DataLoader(g_ds, batch_size=g_bs, shuffle=True, collate_fn=_collate)
    opt_a = torch.optim.AdamW([model.tok_emb.weight], lr=2e-3, weight_decay=0.0)
    old_emb_pinned = sd_old["tok_emb.weight"].to(device=device, dtype=model_dtype).clone()

    stage_a_losses: list[float] = []
    model.train()
    for ep in range(1, max(1, stage_a_epochs) + 1):
        tot_l, n_b = 0.0, 0
        for xb, yb in g_loader:
            xb, yb = xb.to(device), yb.to(device)
            opt_a.zero_grad(set_to_none=True)
            with torch.amp.autocast("cuda", dtype=torch.bfloat16, enabled=use_bf16_amp):
                _, loss = model(xb, targets=yb)
            loss.backward()
            torch.nn.utils.clip_grad_norm_([model.tok_emb.weight], 1.0)
            opt_a.step()
            with torch.no_grad():
                model.tok_emb.weight[:v_old].copy_(old_emb_pinned)
            tot_l += float(loss.item())
            n_b += 1
        ep_l = round(tot_l / max(1, n_b), 4)
        stage_a_losses.append(ep_l)
        print(f"[DP-CMG Stage A] Epoch {ep}/{stage_a_epochs} | row_loss={ep_l}", flush=True)

    hook_handle.remove()

    # Verify old rows [:V_old] stayed 100% untouched during Stage A!
    old_max_diff = float((model.tok_emb.weight[:v_old].cpu() - sd_old["tok_emb.weight"]).abs().max().item())
    if old_max_diff > 1e-6:
        raise RuntimeError(f"Old embedding drift after Stage A: {old_max_diff}")

    # Persist Stage A + extended tokenizer atomically so Stage B resumes directly on it
    final_sd = {k: v.detach().cpu() for k, v in model.state_dict().items()}
    meta["vocab_size"] = v_new
    meta["model_config"] = new_cfg_dict
    meta["parameters"] = sum(p.numel() for p in model.parameters())
    meta["final_val_loss"] = float(stage_a_losses[-1])
    meta["dp_cmg_graft"] = {
        "v_old": v_old,
        "v_new": v_new,
        "ctx_populated": ctx_populated,
        "compression_gain_pct": ext_info["compression_gain_pct"],
        "stage_a_losses": stage_a_losses,
    }
    ckpt_tmp = base_dir / "deeppanda_brain_core.graft.tmp.pt"
    cfg_tmp = base_dir / "brain_config.graft.tmp.json"
    torch.save(final_sd, ckpt_tmp)
    cfg_tmp.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tok_tmp, base_dir / "tokenizer.json")
    os.replace(ckpt_tmp, base_dir / "deeppanda_brain_core.pt")
    os.replace(cfg_tmp, base_dir / "brain_config.json")

    del model, opt_a, sd_old, grafted_sd, final_sd
    if device.type == "cuda":
        torch.cuda.empty_cache()

    # Stage B — Harmonic full-network cosine polish on new single-token Morpho-AST vocabulary
    stage_b_res = train_from_scratch_inprocess(
        base_dir=base_dir,
        profile=profile,
        epochs=stage_b_epochs,
        batch_size=batch_size,
        lr=stage_b_lr,
        repeat_factor=repeat_factor,
        vocab_size=v_new,
        resume_weights=True,
        offload_optimizer_to_ram=False,
        max_seq_cap=768,
    )

    return {
        "base_dir": str(base_dir),
        "v_old": v_old,
        "v_new": v_new,
        "ctx_manifold_populated": ctx_populated,
        "old_row_max_diff_stage_a": old_max_diff,
        "compression_gain_pct": ext_info["compression_gain_pct"],
        "probe_tokens_old": ext_info["probe_tokens_old"],
        "probe_tokens_new": ext_info["probe_tokens_new"],
        "sample_merged_pieces": ext_info["sample_merged_pieces"][:12],
        "stage_a_losses": stage_a_losses,
        "stage_b_final_val_loss": stage_b_res.get("final_val_loss"),
        "stage_b_parameters": stage_b_res.get("parameters"),
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", choices=("subcortex", "master", "both"), default="both")
    args = ap.parse_args()

    out: dict[str, Any] = {}
    main_dir = REPO_ROOT / "data" / "native_brain"
    sub_dir = main_dir / "dream_subcortex"

    if args.target in {"subcortex", "both"}:
        out["subcortex"] = apply_dp_cmg_embedding_graft(
            sub_dir,
            target_vocab_size=8192,
            stage_a_epochs=2,
            stage_b_epochs=3,
            stage_b_lr=1.5e-4,
            batch_size=32,
            repeat_factor=5,
            profile="sovereign_pro",
        )
        from app.intel_igpu_coprocessor import get_intel_igpu_dream_engine

        eng = get_intel_igpu_dream_engine(sub_dir)
        out["openvino_export"] = eng.export_to_onnx(force=True)

    if args.target in {"master", "both"}:
        out["master"] = apply_dp_cmg_embedding_graft(
            main_dir,
            target_vocab_size=12288,
            stage_a_epochs=1,
            stage_b_epochs=2,
            stage_b_lr=9e-5,
            batch_size=16,
            repeat_factor=5,
            profile="sovereign_500m",
        )

    print(json.dumps(out, indent=2, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
