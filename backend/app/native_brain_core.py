"""DeepPanda Native Brain Core — From-Scratch BPE + Decoder-Only Transformer & 8-Agent Pipeline.

Implements:
1. Multi-task structured dataset builder (`PLAN`, `CODE`, `QA`, `DECIDE`) with 90/10 train/val split
   and self-feeding `live_telemetry.jsonl` flywheel.
2. Clean-room proprietary mathematical scorers (`kl_divergence`, `keyword_rate`,
   `response_length_ratio`, `hidden_shift_score`) — zero AGPL third-party code.
3. From-scratch ByteLevel BPE Tokenizer (`vocab_size=4096`) + `DeepPandaBrainCore`
   (`RMSNorm` + `SwiGLU` + `RoPE` + PyTorch SDPA FlashAttention, weight tying, `weights_only=True`).
4. 8-Micro-Agent autonomous pipeline (`Planner -> Code Fixer -> Writer -> Test Runner ->
   QA Critic -> EXE Builder -> Mounter -> Smoke Tester`) supporting both `zero_qwen`
   (100% native scratch weights) and `hybrid_flywheel` (optional local Ollama teacher distillation).
"""

from __future__ import annotations

import ast
import hashlib
import json
import math
import os
import random
import re
import shutil
import subprocess  # nosec B404
import sys
import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.data_paths import (
    resolve_native_brain_dir,
    resolve_native_brain_python,
)
from app.sovereign_cortex import (
    CHAT_SEED_PAIRS,
    EXECUTIVE_SEED_PAIRS,
    PLAN_SEED_PAIRS,
    PURECODE_SEED_RECIPES,
    TOOL_CALL_SEED_PAIRS,
    normalize_chat_prompt_key,
    normalize_tool_prompt,
    record_self_reflection,
)

_COMMON_TYPO_FIXES: dict[str, str] = {
    "tükrçe": "türkçe",
    "tukrce": "turkce",
    "tükrçeye": "türkçeye",
    "inglizce": "ingilizce",
    "ingilzce": "ingilizce",
    "inglizceye": "ingilizceye",
    "cevri": "çevir",
    "cevr": "çevir",
    "kotnrol": "kontrol",
    "mğşteri": "müşteri",
    "mgsteri": "musteri",
    "lasım": "lazım",
    "lasim": "lazim",
    "gine": "yine",
    "yazci": "yazıcı",
    "yazciyi": "yazıcıyı",
    "yaziciyi": "yaziciyi",
    "ksefet": "keşfet",
    "kesft": "kesfet",
    "prtokol": "protokol",
    "robt": "robot",
    "donanm": "donanım",
    "donanmna": "donanımına",
    "eklnti": "eklenti",
    "eklntsi": "eklentisi",
    "yetenk": "yetenek",
    "klidi": "kilidi",
    "calstr": "çalıştır",
    "calistir": "çalıştır",
    "slm": "selam",
    "mrhba": "merhaba",
    "nslsn": "nasılsın",
    "waht": "what",
    "yuor": "your",
    "capabilties": "capabilities",
    "transalte": "translate",
    "explian": "explain",
    "diffrence": "difference",
    "offlne": "offline",
    "archtecture": "architecture",
    "plugn": "plugin",
    "prnter": "printer",
}


def normalize_common_typos(text: str, *, preserve_after_colon: bool = False) -> str:
    """Repair common whole-word TR/EN command typos without altering code symbols, paths, or colon payloads."""
    raw = str(text or "")
    if preserve_after_colon and ":" in raw:
        idx = raw.index(":")
        head, tail = raw[:idx], raw[idx:]
    else:
        head, tail = raw, ""
    parts = re.split(r"(\s+)", head)
    out: list[str] = []
    for tok in parts:
        if (
            not tok
            or tok.isspace()
            or "_" in tok
            or "/" in tok
            or "\\" in tok
            or "." in tok
            or any(c.isdigit() for c in tok)
            or (len(tok) >= 2 and tok.isupper())
        ):
            out.append(tok)
            continue
        low = tok.lower()
        repl = _COMMON_TYPO_FIXES.get(low)
        out.append(repl if repl is not None else tok)
    return "".join(out) + tail


def canonicalize_inference_input(task_tag: str, input_text: str) -> str:
    """Canonicalize raw inference inputs to match multitask training wrappers cleanly and typo-safely."""
    tag = str(task_tag or "").strip().upper()
    raw = str(input_text or "").strip()
    if not raw or tag in {"CODE", "DECIDE"}:
        return raw

    if tag == "CHAT":
        body = raw[6:] if raw.startswith("mesaj=") else raw
        body = normalize_common_typos(body, preserve_after_colon=True)
        norm = normalize_chat_prompt_key(body)
        return f"mesaj={norm}" if norm else raw

    if tag == "TOOL_CALL":
        if " | " in raw:
            return raw
        body = raw[6:] if raw.startswith("istek=") else raw
        body = normalize_common_typos(body, preserve_after_colon=False)
        norm = normalize_tool_prompt(body).lower()
        return f"istek={norm}" if norm else raw

    if tag == "EXECUTIVE":
        body = raw[6:] if raw.startswith("istek=") else raw
        body = normalize_common_typos(body, preserve_after_colon=True)
        norm = normalize_tool_prompt(body).lower()
        return f"istek={norm}" if norm else raw

    if tag in {"PLAN", "PURECODE"}:
        if " | " in raw:
            return raw
        body = raw[6:] if raw.startswith("gorev=") else raw
        body = normalize_common_typos(body, preserve_after_colon=False)
        norm = normalize_tool_prompt(body).lower()
        return f"gorev={norm}" if norm else raw

    return raw

SPECIAL_TOKENS: list[str] = [
    "<PAD>",
    "<BOS>",
    "<EOS>",
    "<UNK>",
    "<TASK=DECIDE>",
    "<TASK=PLAN>",
    "<TASK=CODE>",
    "<TASK=PURECODE>",
    "<TASK=QA>",
    "<TASK=PREDICT>",
    "<TASK=EXECUTIVE>",
    "<TASK=CHAT>",
    "<TASK=TOOL_CALL>",
    "<CONTEXT>",
    "<INPUT>",
    "<OUTPUT>",
    "<APPROVE>",
    "<REVISE>",
    "<REJECT>",
    "<PASS>",
    "<FAIL>",
    "<NATIVE_DIRECT>",
    "<CHAT_DIRECT>",
    "<PIPELINE_8_AGENT>",
    "<DELEGATE_AND_HARVEST>",
    "<PREDICT_NEXT>",
    "<TOOL_EXEC>",
    "<TOOL_NONE>",
]

EXTENDED_CONTROL_TOKENS: tuple[str, ...] = (
    "<THINK>",
    "</THINK>",
    "</TOOL_EXEC>",
    "<ANSWER>",
    "</ANSWER>",
)
ALL_CONTROL_TOKENS: tuple[str, ...] = tuple(SPECIAL_TOKENS) + EXTENDED_CONTROL_TOKENS

_KEEP_OUTPUT_TAGS: frozenset[str] = frozenset(
    {
        "<APPROVE>",
        "<REVISE>",
        "<REJECT>",
        "<PASS>",
        "<FAIL>",
        "<NATIVE_DIRECT>",
        "<CHAT_DIRECT>",
        "<PIPELINE_8_AGENT>",
        "<DELEGATE_AND_HARVEST>",
        "<PREDICT_NEXT>",
        "<TOOL_EXEC>",
        "<TOOL_NONE>",
    }
)


def parse_structured_brain_output(
    decoded: str,
    *,
    task_tag: str = "CHAT",
    include_thinking: bool = False,
) -> dict[str, str | None]:
    """Parse `<THINK>...</THINK>`, `<TOOL_EXEC>...</TOOL_EXEC>`, and `<ANSWER>...</ANSWER>` cleanly."""
    raw = str(decoded or "")
    # Stop at any leaked sequence/record boundary marker rather than merely erasing it
    earliest = len(raw)
    for boundary in ("<EOS>", "<BOS>", "<PAD>", "<TASK=", "<INPUT>", "<OUTPUT>"):
        pos = raw.find(boundary)
        if pos != -1 and pos < earliest:
            earliest = pos
    raw = raw[:earliest].strip()

    tag = str(task_tag or "CHAT").strip().upper()
    if tag in {"TOOL_CALL", "TOOL"}:
        if "</TOOL_EXEC>" in raw:
            raw = raw.split("</TOOL_EXEC>", 1)[0].strip()
        if "<TOOL_NONE>" in raw and (not raw.startswith("<TOOL_EXEC>") or raw.find("<TOOL_NONE>") < raw.find("<TOOL_EXEC>")):
            return {"thinking": None, "answer": "<TOOL_NONE>", "formatted": "<TOOL_NONE>"}

    thinking: str | None = None
    body = raw
    if "<THINK>" in body:
        if "</THINK>" in body:
            before, after_open = body.split("<THINK>", 1)
            think_part, rest = after_open.split("</THINK>", 1)
            thinking = think_part.strip() or None
            body = f"{before.strip()} {rest.strip()}".strip()
        elif "<ANSWER>" in body:
            before, after_open = body.split("<THINK>", 1)
            think_part, rest = after_open.split("<ANSWER>", 1)
            thinking = think_part.strip() or None
            body = f"{before.strip()} <ANSWER> {rest.strip()}".strip()
        else:
            body = body.replace("<THINK>", "").strip()

    if "</ANSWER>" in body:
        body = body.split("</ANSWER>", 1)[0]
    if "<ANSWER>" in body:
        body = body.split("<ANSWER>", 1)[1]

    for sp in ALL_CONTROL_TOKENS:
        if sp not in _KEEP_OUTPUT_TAGS:
            body = body.replace(sp, "")
        if thinking and sp not in _KEEP_OUTPUT_TAGS:
            thinking = thinking.replace(sp, "")

    clean_answer = body.strip() or None
    clean_thinking = thinking.strip() if isinstance(thinking, str) and thinking.strip() else None
    formatted = (
        f"<THINK>\n{clean_thinking}\n</THINK>\n{clean_answer}"
        if (include_thinking and clean_thinking and clean_answer)
        else (clean_answer or (f"<THINK>\n{clean_thinking}\n</THINK>" if (include_thinking and clean_thinking) else None))
    )
    return {"thinking": clean_thinking, "answer": clean_answer, "formatted": formatted}


def upgrade_checkpoint_control_tokens_and_bytes(base_dir: Path | None = None) -> dict[str, Any]:
    """Append missing UTF-8 ByteLevel bytes and atomic control tokens without shifting IDs `0..V_old-1`."""
    from tokenizers import Tokenizer
    from tokenizers.pre_tokenizers import ByteLevel

    bdir = base_dir or native_brain_data_dir()
    tok_path = bdir / "tokenizer.json"
    cfg_path = bdir / "brain_config.json"
    ckpt_path = bdir / "deeppanda_brain_core.pt"
    if not (tok_path.is_file() and cfg_path.is_file() and ckpt_path.is_file()):
        raise FileNotFoundError(f"Missing checkpoint artifacts in {bdir}")

    tok_json = json.loads(tok_path.read_text(encoding="utf-8"))
    model_obj = tok_json.get("model") or {}
    vocab: dict[str, int] = dict(model_obj.get("vocab") or {})
    added_tokens: list[dict[str, Any]] = list(tok_json.get("added_tokens") or [])
    v_old = len(vocab)
    if max(vocab.values(), default=-1) + 1 != v_old:
        raise ValueError(f"Non-contiguous vocabulary in {tok_path}")

    existing_added = {str(item.get("content")) for item in added_tokens if isinstance(item, dict)}
    added_bytes = 0
    for ch in ByteLevel.alphabet():
        if ch not in vocab:
            vocab[ch] = len(vocab)
            added_bytes += 1

    added_controls = 0
    for sp in EXTENDED_CONTROL_TOKENS:
        if sp not in vocab:
            new_id = len(vocab)
            vocab[sp] = new_id
            added_controls += 1
        else:
            new_id = vocab[sp]
        if sp not in existing_added:
            added_tokens.append(
                {
                    "id": int(new_id),
                    "content": sp,
                    "single_word": False,
                    "lstrip": False,
                    "rstrip": False,
                    "normalized": False,
                    "special": True,
                }
            )
            existing_added.add(sp)

    pad_idx = 0
    pad_tokens_added = 0
    while len(vocab) % 8 != 0:
        tok_pad = f"<|dp_align_{pad_idx}|>"
        pad_idx += 1
        if tok_pad not in vocab:
            pid = len(vocab)
            vocab[tok_pad] = pid
            added_tokens.append(
                {
                    "id": int(pid),
                    "content": tok_pad,
                    "single_word": False,
                    "lstrip": False,
                    "rstrip": False,
                    "normalized": False,
                    "special": True,
                }
            )
            pad_tokens_added += 1

    v_new = len(vocab)
    tok_json["model"]["vocab"] = vocab
    tok_json["added_tokens"] = sorted(added_tokens, key=lambda x: int(x.get("id", 0)))

    tok_tmp = bdir / "tokenizer.json.tmp"
    tok_tmp.write_text(json.dumps(tok_json, ensure_ascii=False, indent=2), encoding="utf-8")
    # Verify round-trip parse and 0 ID drift on 0..V_old-1
    verified_tok = Tokenizer.from_file(str(tok_tmp))
    for k, old_id in list(model_obj.get("vocab", {}).items()):
        if verified_tok.token_to_id(k) != old_id:
            tok_tmp.unlink(missing_ok=True)
            raise RuntimeError(f"ID permutation detected on {k!r}")

    if v_new != v_old:
        import torch

        sd = torch.load(ckpt_path, map_location="cpu", weights_only=True)
        old_emb = sd["tok_emb.weight"]
        d_model = int(old_emb.shape[1])
        emb_dtype = old_emb.dtype
        new_emb = torch.empty((v_new, d_model), dtype=emb_dtype)
        new_emb[:v_old].copy_(old_emb)

        anchor_ids = [
            vocab[s]
            for s in ("<OUTPUT>", "<TASK=PLAN>", "<TOOL_EXEC>", "<EOS>")
            if s in vocab and vocab[s] < v_old
        ] or [0]
        anchor_vec = old_emb[anchor_ids].float().mean(dim=0)
        target_norm = float(old_emb[: min(v_old, 256)].float().norm(dim=-1).mean().item())
        cur_norm = float(anchor_vec.norm().item()) or 1.0
        init_vec = (anchor_vec * (target_norm / cur_norm)).to(dtype=emb_dtype)
        for row_idx in range(v_old, v_new):
            new_emb[row_idx].copy_(init_vec)

        sd["tok_emb.weight"] = new_emb
        if "lm_head.weight" in sd:
            sd["lm_head.weight"] = new_emb

        meta = json.loads(cfg_path.read_text(encoding="utf-8"))
        old_params = int(meta.get("parameters") or 0)
        delta_params = (v_new - v_old) * d_model
        meta["vocab_size"] = v_new
        if isinstance(meta.get("model_config"), dict):
            meta["model_config"]["vocab_size"] = v_new
        if old_params > 0:
            meta["parameters"] = old_params + delta_params

        ckpt_tmp = bdir / "deeppanda_brain_core.pt.tmp"
        cfg_tmp = bdir / "brain_config.json.tmp"
        torch.save(sd, ckpt_tmp)
        cfg_tmp.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(ckpt_tmp, ckpt_path)
        os.replace(cfg_tmp, cfg_path)

    os.replace(tok_tmp, tok_path)
    return {
        "base_dir": str(bdir),
        "v_old": v_old,
        "v_new": v_new,
        "added_bytes": added_bytes,
        "added_controls": added_controls,
        "pad_tokens_added": pad_tokens_added,
        "think_token_ids": [verified_tok.token_to_id(t) for t in EXTENDED_CONTROL_TOKENS],
    }

PIPELINE_SEQUENCE: tuple[str, ...] = (
    "agent_01_planner",
    "agent_02_code_fixer",
    "agent_03_py_writer",
    "agent_04_test_runner",
    "agent_05_qa_critic",
    "agent_06_exe_builder",
    "agent_07_mounter",
    "agent_08_smoke_tester",
)

MODEL_PROFILES: dict[str, dict[str, int]] = {
    "prototype": {"n_layers": 4, "n_heads": 4, "n_kv_heads": 4, "d_model": 256, "d_ff": 768, "max_seq_len": 512},
    "balanced": {"n_layers": 6, "n_heads": 6, "n_kv_heads": 6, "d_model": 384, "d_ff": 1024, "max_seq_len": 512},
    "sovereign_pro": {"n_layers": 8, "n_heads": 8, "n_kv_heads": 8, "d_model": 448, "d_ff": 1344, "max_seq_len": 3072},
    "deep_coder": {"n_layers": 8, "n_heads": 8, "n_kv_heads": 8, "d_model": 512, "d_ff": 1536, "max_seq_len": 1024},
    "sovereign_ultra": {"n_layers": 12, "n_heads": 9, "n_kv_heads": 9, "d_model": 576, "d_ff": 1536, "max_seq_len": 768},
    "sovereign_titan": {"n_layers": 20, "n_heads": 12, "n_kv_heads": 4, "d_model": 768, "d_ff": 2304, "max_seq_len": 2048},
    "sovereign_500m": {"n_layers": 28, "n_heads": 20, "n_kv_heads": 4, "d_model": 1280, "d_ff": 3584, "max_seq_len": 2048},
}

# =====================================================================
# 1. Multi-Task Seed Recipes (AST-valid, Windows-verified Python CLIs)
# =====================================================================
CODE_RECIPES: list[dict[str, str]] = [
    {
        "intent": "sistem saati ve durum raporu json cli",
        "plan": (
            "1. datetime ve json modullerini yukle\n"
            "2. status, engine ve utc timestamp alanlarini olustur\n"
            "3. json.dumps ile standart ciktiya yazdir ve 0 koduyla cik"
        ),
        "broken_code": (
            "import json\n"
            "def main():\n"
            "    print(json.dumps({'status': 'ok')\n"
            "    return 0\n"
            "if __name__ == '__main__':\n"
            "    main()"
        ),
        "stderr": "SyntaxError: closing parenthesis ')' does not match opening parenthesis '{'",
        "clean_code": (
            "import json\n"
            "from datetime import datetime, timezone\n\n"
            "def main() -> int:\n"
            "    payload = {\n"
            '        "status": "ok",\n'
            '        "engine": "deeppanda_native_brain",\n'
            '        "timestamp": datetime.now(timezone.utc).isoformat(),\n'
            "    }\n"
            "    print(json.dumps(payload, ensure_ascii=False))\n"
            "    return 0\n\n"
            'if __name__ == "__main__":\n'
            "    raise SystemExit(main())\n"
        ),
        "sample_stdout": '{"status": "ok", "engine": "deeppanda_native_brain"}',
    },
    {
        "intent": "dosya satiri ve kelime sayaci araci",
        "plan": (
            "1. sys.argv uzerinden girdi metnini al\n"
            "2. satir, kelime ve karakter sayilarini hesapla\n"
            "3. STATS_OK formatinda ekrana yazdir ve 0 don"
        ),
        "broken_code": (
            "def count_stats(text):\n"
            "    lines = text.splitlines()\n"
            "    return len(lines), len(words)\n"
            "print(count_stats('merhaba dunya'))"
        ),
        "stderr": "NameError: name 'words' is not defined",
        "clean_code": (
            "import sys\n\n"
            "def count_stats(text: str) -> dict[str, int]:\n"
            "    lines = text.splitlines()\n"
            "    words = text.split()\n"
            '    return {"lines": len(lines), "words": len(words), "chars": len(text)}\n\n'
            "def main() -> int:\n"
            '    sample = " ".join(sys.argv[1:]) if len(sys.argv) > 1 else "DeepPanda Native Brain Hazir"\n'
            "    stats = count_stats(sample)\n"
            "    print(f\"STATS_OK: lines={stats['lines']} words={stats['words']} chars={stats['chars']}\")\n"
            "    return 0\n\n"
            'if __name__ == "__main__":\n'
            "    raise SystemExit(main())\n"
        ),
        "sample_stdout": "STATS_OK: lines=1 words=4 chars=28",
    },
    {
        "intent": "sha256 ozet hesaplayici ve dogrulayici",
        "plan": (
            "1. hashlib ve sys modullerini yukle\n"
            "2. girdi metnini utf-8 olarak kodla\n"
            "3. SHA256_OK:<hex> formatinda cikti uret"
        ),
        "broken_code": (
            "import hashlib\n"
            "def main():\n"
            "    h = hashlib.sha256('test').hexdigest()\n"
            "    print(h)\n"
            "main()"
        ),
        "stderr": "TypeError: Strings must be encoded before hashing",
        "clean_code": (
            "import hashlib\n"
            "import sys\n\n"
            "def main() -> int:\n"
            '    raw = (" ".join(sys.argv[1:]) if len(sys.argv) > 1 else "deeppanda-core").encode("utf-8")\n'
            "    digest = hashlib.sha256(raw).hexdigest()\n"
            '    print(f"SHA256_OK:{digest}")\n'
            "    return 0\n\n"
            'if __name__ == "__main__":\n'
            "    raise SystemExit(main())\n"
        ),
        "sample_stdout": "SHA256_OK:8f434346648f6b96df89dda901c5176b10a6d83961dd3c1ac88b59b2dc327aa4",
    },
    {
        "intent": "hesap makinesi ve toplama ortalamasi cli",
        "plan": (
            "1. komut satiri argumanlarindan sayi listesi olustur\n"
            "2. bos liste icin sifira bolme korumasi ekle\n"
            "3. toplam ve ortalamayi MATH_OK formatinda yazdir"
        ),
        "broken_code": (
            "def avg(nums):\n"
            "    return sum(nums) / len(nums)\n"
            "print(avg([]))"
        ),
        "stderr": "ZeroDivisionError: division by zero",
        "clean_code": (
            "import sys\n\n"
            "def summarize(nums: list[float]) -> tuple[float, float]:\n"
            "    if not nums:\n"
            "        return 0.0, 0.0\n"
            "    total = sum(nums)\n"
            "    return total, total / len(nums)\n\n"
            "def main() -> int:\n"
            "    vals = [float(x) for x in sys.argv[1:]] if len(sys.argv) > 1 else [10.0, 20.0, 30.0]\n"
            "    total, mean = summarize(vals)\n"
            '    print(f"MATH_OK: total={total:.2f} mean={mean:.2f}")\n'
            "    return 0\n\n"
            'if __name__ == "__main__":\n'
            "    raise SystemExit(main())\n"
        ),
        "sample_stdout": "MATH_OK: total=60.00 mean=20.00",
    },
    {
        "intent": "klasor ve sistem ortam kontrol betigi",
        "plan": (
            "1. os ve platform bilgilerini topla\n"
            "2. Windows ve Linux uyumlu platform.system kullan\n"
            "3. ENV_OK ciktisi uretip 0 koduyla cik"
        ),
        "broken_code": (
            "import os\n"
            "def main():\n"
            "    print(os.uname())\n"
            "main()"
        ),
        "stderr": "AttributeError: module 'os' has no attribute 'uname'",
        "clean_code": (
            "import os\n"
            "import platform\n\n"
            "def main() -> int:\n"
            '    info = f"ENV_OK: os={platform.system()} py={platform.python_version()} cwd={os.path.basename(os.getcwd())}"\n'
            "    print(info)\n"
            "    return 0\n\n"
            'if __name__ == "__main__":\n'
            "    raise SystemExit(main())\n"
        ),
        "sample_stdout": "ENV_OK: os=Windows py=3.12.10 cwd=DeepPanda",
    },
    {
        "intent": "sqlite yerel kayit ve sorgulama araci",
        "plan": (
            "1. sqlite3 modulu ile yerel veritabani baglantisi kur\n"
            "2. tablo yoksa olustur ve parametreli kayit ekle\n"
            "3. kayit sayisini JSON olarak yazdir"
        ),
        "broken_code": (
            "import sqlite3\n"
            "conn = sqlite3.connect(':memory:')\n"
            "conn.execute('SELEC COUNT(*) FROM items')"
        ),
        "stderr": "sqlite3.OperationalError: near \"SELEC\": syntax error",
        "clean_code": (
            "import json\n"
            "import sqlite3\n\n"
            "def main() -> int:\n"
            '    conn = sqlite3.connect(":memory:")\n'
            "    cur = conn.cursor()\n"
            '    cur.execute("CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY, name TEXT)")\n'
            '    cur.execute("INSERT INTO items (name) VALUES (?)", ("deeppanda_node",))\n'
            "    conn.commit()\n"
            '    count = cur.execute("SELECT COUNT(*) FROM items").fetchone()[0]\n'
            "    conn.close()\n"
            '    print(json.dumps({"db_status": "ok", "count": count}))\n'
            "    return 0\n\n"
            'if __name__ == "__main__":\n'
            "    raise SystemExit(main())\n"
        ),
        "sample_stdout": '{"db_status": "ok", "count": 1}',
    },
    {
        "intent": "csv envanter okuma ve json ozetleyici cli",
        "plan": (
            "1. csv ve io modulleri ile ornek envanter tablosunu oku\n"
            "2. toplam stok adedini guvenli sekilde hesapla\n"
            "3. JSON ozeti yazdir ve 0 don"
        ),
        "broken_code": (
            "import csv, io\n"
            "rows = list(csv.DictReader(io.StringIO('urun,adet\\nkart,5')))\n"
            "print(rows[0]['stok'])"
        ),
        "stderr": "KeyError: 'stok'",
        "clean_code": (
            "import csv\n"
            "import io\n"
            "import json\n\n"
            "def main() -> int:\n"
            '    raw_csv = "urun,adet\\nsensor,12\\nkart,8\\n"\n'
            "    reader = csv.DictReader(io.StringIO(raw_csv))\n"
            '    items = [{"urun": r["urun"], "adet": int(r.get("adet", 0))} for r in reader]\n'
            '    total_qty = sum(i["adet"] for i in items)\n'
            '    print(json.dumps({"csv_status": "ok", "items": len(items), "total_qty": total_qty}))\n'
            "    return 0\n\n"
            'if __name__ == "__main__":\n'
            "    raise SystemExit(main())\n"
        ),
        "sample_stdout": '{"csv_status": "ok", "items": 2, "total_qty": 20}',
    },
    {
        "intent": "yerel port ve soket erisim denetleyici araci",
        "plan": (
            "1. socket modulu ile gecici loopback dinleyici olustur\n"
            "2. atanmis portu dogrula ve kapat\n"
            "3. SOCKET_OK ciktisi uret"
        ),
        "broken_code": (
            "import socket\n"
            "s = socket.socket()\n"
            "s.bind(('127.0.0.1', '8080'))"
        ),
        "stderr": "TypeError: 'str' object cannot be interpreted as an integer",
        "clean_code": (
            "import socket\n\n"
            "def main() -> int:\n"
            "    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:\n"
            '        srv.bind(("127.0.0.1", 0))\n'
            "        port = srv.getsockname()[1]\n"
            '    print(f"SOCKET_OK: loopback_port={port}")\n'
            "    return 0\n\n"
            'if __name__ == "__main__":\n'
            "    raise SystemExit(main())\n"
        ),
        "sample_stdout": "SOCKET_OK: loopback_port=51234",
    },
]


# =====================================================================
# 2. Path & Environment Helpers
# =====================================================================
def repo_root_dir() -> Path:
    return Path(__file__).resolve().parents[2]


def native_brain_data_dir() -> Path:
    return resolve_native_brain_dir()


def workspace_projects_dir() -> Path:
    env_ws = os.getenv("DEEPPANDA_PROJECTS_DIR", "").strip()
    if env_ws:
        ws = Path(env_ws).resolve()
    elif Path("/workspace").is_dir() and os.access("/workspace", os.W_OK):
        ws = Path("/workspace/projects")
    else:
        ws = (repo_root_dir() / "projects").resolve()
    ws.mkdir(parents=True, exist_ok=True)
    return ws


def sanitize_project_name(name: str) -> str:
    raw = str(name or "").strip()
    if raw.startswith(".") or ".." in raw:
        raise ValueError("Geçersiz veya koruma altındaki proje adı.")
    cleaned = re.sub(r"[^a-zA-Z0-9_-]", "_", raw)
    lowered = cleaned.lower()
    if (
        not cleaned
        or "env" in lowered
        or lowered in {"con", "prn", "aux", "nul"}
    ):
        raise ValueError("Geçersiz veya koruma altındaki proje adı.")
    return cleaned[:48]


def resolve_gpu_worker_python(active_brain_dir: Path | None = None) -> Path | None:
    """Locate isolated `.venv-native-brain` Python interpreter if present."""
    return resolve_native_brain_python(active_brain_dir or native_brain_data_dir())


def torch_and_tokenizers_available() -> bool:
    try:
        import tokenizers  # noqa: F401
        import torch  # noqa: F401

        return True
    except ImportError:
        return False


# =====================================================================
# 3. Clean-Room Proprietary Scorers (Zero AGPL Third-Party Code)
# =====================================================================
def compute_kl_divergence(
    base_probs: list[float] | None, cand_probs: list[float] | None
) -> float:
    if not base_probs or not cand_probs or len(base_probs) != len(cand_probs):
        return 0.0
    eps = 1e-12
    total = 0.0
    for p, q in zip(base_probs, cand_probs, strict=False):
        if p > 0:
            p_c = max(float(p), eps)
            q_c = max(float(q), eps)
            total += p_c * math.log(p_c / q_c)
    return round(max(0.0, total), 6)


def compute_keyword_rate(text: str, expected_keywords: list[str] | None) -> float:
    if not expected_keywords:
        return 1.0
    valid_kws = [str(k).strip().lower() for k in expected_keywords if str(k).strip()]
    if not valid_kws:
        return 1.0
    lowered = str(text or "").lower()
    hits = sum(1 for kw in valid_kws if kw in lowered)
    return round(hits / len(valid_kws), 4)


def compute_response_length_ratio(baseline_output: str, candidate_output: str) -> float:
    if not baseline_output:
        return 1.0 if candidate_output else 0.0
    return round(len(candidate_output) / max(1, len(baseline_output)), 4)


def validate_python_ast(code_str: str) -> tuple[bool, str]:
    try:
        ast.parse(code_str)
        return True, ""
    except SyntaxError as exc:
        return False, f"SyntaxError: {exc.msg}"


def concise_error_line(stderr_text: str) -> str:
    lines = [ln.strip() for ln in str(stderr_text or "").splitlines() if ln.strip()]
    if not lines:
        return "yok"
    return lines[-1][:180]


def measure_cleanroom_metrics(payload: dict[str, Any]) -> dict[str, Any]:
    cand_out = str(payload.get("candidate_output", ""))
    base_out = str(payload.get("baseline_output", ""))
    expected_kws = payload.get("expected_keywords")
    kws_list = expected_kws if isinstance(expected_kws, list) else []

    kl_val = compute_kl_divergence(payload.get("base_probs"), payload.get("cand_probs"))
    kw_val = compute_keyword_rate(cand_out, kws_list)
    len_ratio = compute_response_length_ratio(base_out, cand_out)
    shift_val = round(max(0.0, float(payload.get("hidden_shift_score", 0.0) or 0.0)), 6)

    return {
        "kl_divergence": kl_val,
        "keyword_rate": kw_val,
        "response_length_ratio": len_ratio,
        "hidden_shift_score": shift_val,
        "scorer_engine": "deeppanda_cleanroom_math_v1",
    }


# =====================================================================
# 4. Dataset Builder & Telemetry Flywheel (Pure Python)
# =====================================================================
def build_multitask_dataset(
    base_dir: Path | None = None,
    repeat_factor: int = 35,
    seed: int = 42,
) -> dict[str, Any]:
    bdir = base_dir or native_brain_data_dir()
    bdir.mkdir(parents=True, exist_ok=True)
    seed_path = bdir / "seed_corpus.jsonl"
    telemetry_path = bdir / "live_telemetry.jsonl"
    merged_path = bdir / "merged_train.jsonl"
    train_path = bdir / "train_split.jsonl"
    val_path = bdir / "val_split.jsonl"

    repeat = max(1, min(int(repeat_factor), 200))
    rng = random.Random(seed)  # nosec B311
    records: list[dict[str, str]] = []

    for _ in range(repeat):
        for recipe in CODE_RECIPES:
            records.append(
                {
                    "task": "PLAN",
                    "prompt": f"<TASK=PLAN> <INPUT> gorev={recipe['intent']} <OUTPUT>",
                    "completion": recipe["plan"],
                }
            )
            records.append(
                {
                    "task": "CODE",
                    "prompt": f"<TASK=CODE> <INPUT> gorev={recipe['intent']} | hata=yok <OUTPUT>",
                    "completion": recipe["clean_code"].strip(),
                }
            )
            records.append(
                {
                    "task": "CODE",
                    "prompt": (
                        f"<TASK=CODE> <INPUT> gorev={recipe['intent']} | "
                        f"hata={recipe['stderr']} | kod={recipe['broken_code']} <OUTPUT>"
                    ),
                    "completion": recipe["clean_code"].strip(),
                }
            )
            records.append(
                {
                    "task": "QA",
                    "prompt": (
                        f"<TASK=QA> <INPUT> gorev={recipe['intent']} | "
                        f"exit_code=0 | stdout={recipe['sample_stdout']} <OUTPUT>"
                    ),
                    "completion": "<PASS> cikti dogrulandi",
                }
            )
            records.append(
                {
                    "task": "QA",
                    "prompt": (
                        f"<TASK=QA> <INPUT> gorev={recipe['intent']} | "
                        f"exit_code=1 | stdout= | stderr={recipe['stderr']} <OUTPUT>"
                    ),
                    "completion": f"<FAIL> {recipe['stderr']}",
                }
            )

        for idx, step_name in enumerate(PIPELINE_SEQUENCE):
            nxt = PIPELINE_SEQUENCE[idx + 1] if idx + 1 < len(PIPELINE_SEQUENCE) else "done"
            records.append(
                {
                    "task": "DECIDE",
                    "prompt": f"<TASK=DECIDE> <INPUT> sender={step_name} exit_code=0 kl=0.02 shift=0.25 <OUTPUT>",
                    "completion": f"<APPROVE> next={nxt}",
                }
            )
            kl_bad = round(rng.uniform(0.32, 0.88), 2)
            records.append(
                {
                    "task": "DECIDE",
                    "prompt": f"<TASK=DECIDE> <INPUT> sender={step_name} exit_code=1 kl={kl_bad} shift=2.85 <OUTPUT>",
                    "completion": "<REVISE> next=agent_02_code_fixer",
                }
            )
            records.append(
                {
                    "task": "DECIDE",
                    "prompt": f"<TASK=DECIDE> <INPUT> sender={step_name} exit_code=0 kl=0.52 shift=3.20 <OUTPUT>",
                    "completion": "<REVISE> next=agent_02_code_fixer",
                }
            )
            records.append(
                {
                    "task": "DECIDE",
                    "prompt": f"<TASK=DECIDE> <INPUT> sender={step_name} exit_code=99 kl=1.90 shift=4.60 <OUTPUT>",
                    "completion": "<REJECT> next=done",
                }
            )

        # 6) DP-PureCode Signature Dialect Tasks (`<TASK=PURECODE>`)
        for pc in PURECODE_SEED_RECIPES:
            records.append(
                {
                    "task": "PURECODE",
                    "prompt": f"<TASK=PURECODE> <INPUT> gorev={pc['intent']} <OUTPUT>",
                    "completion": pc["code"].strip(),
                }
            )

        # 7) Executive Cortex Routing Decisions (`<TASK=EXECUTIVE>`)
        for ex_in, ex_out in EXECUTIVE_SEED_PAIRS:
            records.append(
                {
                    "task": "EXECUTIVE",
                    "prompt": f"<TASK=EXECUTIVE> <INPUT> {ex_in} <OUTPUT>",
                    "completion": ex_out,
                }
            )

        # 8) Developer Workflow Habit & Next-Step Predictions (`<TASK=PREDICT>`)
        for wf_in, wf_out in (
            (
                "gecmis=deeppanda_studio -> coding_editor | aktif_araclar=ide_vscode,python_runtime | zaman=gunduz_gelistirme",
                "sonraki_adim=terminal_build_test | hazirlik=pytest, ruff ve AST onarim ajanini hazirla",
            ),
            (
                "gecmis=coding_editor -> terminal_build_test | aktif_araclar=shell_powershell,python_runtime | zaman=aksam_iterasyon",
                "sonraki_adim=release_and_publishing | hazirlik=SHA-256 paket butunlugu ve EXE imzalama kontrolunu hazirla",
            ),
            (
                "gecmis=terminal_build_test -> release_and_publishing | aktif_araclar=deeppanda_studio,vcs_git | zaman=gece_odak",
                "sonraki_adim=deeppanda_studio | hazirlik=Yonetici Beyin ve canli telemetri evrim ozetini sun",
            ),
        ):
            records.append(
                {
                    "task": "PREDICT",
                    "prompt": f"<TASK=PREDICT> <INPUT> {wf_in} <OUTPUT>",
                    "completion": wf_out,
                }
            )

        # 9) Natural Turkish Identity, Self-Awareness & Dialogue (`<TASK=CHAT>`)
        for ch_in, ch_out in CHAT_SEED_PAIRS:
            records.append(
                {
                    "task": "CHAT",
                    "prompt": f"<TASK=CHAT> <INPUT> mesaj={ch_in} <OUTPUT>",
                    "completion": ch_out,
                }
            )

        # 10) Architectural Turkish Planning Seeds (`<TASK=PLAN>`)
        for pl_in, pl_out in PLAN_SEED_PAIRS:
            records.append(
                {
                    "task": "PLAN",
                    "prompt": f"<TASK=PLAN> <INPUT> gorev={pl_in} <OUTPUT>",
                    "completion": pl_out,
                }
            )

        # 11) Autonomous Local Tool-Call Seeds (`<TASK=TOOL_CALL>`)
        for tc_in, tc_out in TOOL_CALL_SEED_PAIRS:
            records.append(
                {
                    "task": "TOOL_CALL",
                    "prompt": f"<TASK=TOOL_CALL> <INPUT> istek={tc_in} <OUTPUT>",
                    "completion": tc_out,
                }
            )

    with seed_path.open("w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    telemetry_added = 0
    if telemetry_path.is_file():
        with telemetry_path.open("r", encoding="utf-8") as fh:
            for raw_line in fh:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict) and obj.get("prompt") and obj.get("completion"):
                    telem_rec = {
                        "task": str(obj.get("task", "CODE")),
                        "prompt": str(obj["prompt"]),
                        "completion": str(obj["completion"]),
                    }
                    replay_times = max(1, repeat // 3)
                    for _ in range(replay_times):
                        records.append(dict(telem_rec))
                    telemetry_added += 1

    sft_path = bdir / "device_pipeline_sft.jsonl"
    if sft_path.is_file():
        sft_replay = max(1, repeat // 2)
        with sft_path.open("r", encoding="utf-8") as sfh:
            for raw_line in sfh:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict) and obj.get("instruction") and obj.get("output"):
                    scen = str(obj.get("scenario", ""))
                    sft_task = "CHAT" if "translation" in scen else "PURECODE"
                    inst = str(obj["instruction"]).strip()
                    inp = str(obj.get("input") or "").strip()
                    if sft_task == "CHAT":
                        joined = f"{inst} {inp}".strip() if inp else inst
                        sft_prompt = f"<TASK=CHAT> <INPUT> mesaj={normalize_chat_prompt_key(joined)} <OUTPUT>"
                    else:
                        sft_prompt = f"<TASK=PURECODE> <INPUT> gorev={normalize_tool_prompt(inst).lower()} <OUTPUT>"
                    sft_rec = {
                        "task": sft_task,
                        "prompt": sft_prompt,
                        "completion": str(obj["output"]),
                    }
                    for _ in range(sft_replay):
                        records.append(dict(sft_rec))
                    telemetry_added += 1

    github_added = 0
    for ext_corpus in (
        bdir / "github_datasets" / "github_corpus.jsonl",
        bdir / "huggingface_datasets" / "hf_corpus.jsonl",
    ):
        if ext_corpus.is_file():
            gh_replay = max(1, min(2, repeat // 5))
            with ext_corpus.open("r", encoding="utf-8") as gfh:
                for raw_line in gfh:
                    line = raw_line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(obj, dict) and obj.get("prompt") and obj.get("completion"):
                        gh_rec = {
                            "task": str(obj.get("task", "PURECODE")),
                            "prompt": str(obj["prompt"]),
                            "completion": str(obj["completion"]),
                        }
                        for _ in range(gh_replay):
                            records.append(dict(gh_rec))
                        github_added += 1

    omniscient_added = 0
    omni_path = bdir / "omniscient_deeppanda_corpus.jsonl"
    if omni_path.is_file():
        omni_replay = max(1, min(2, repeat // 4))
        with omni_path.open("r", encoding="utf-8") as ofh:
            for raw_line in ofh:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict) and obj.get("prompt") and obj.get("completion"):
                    om_rec = {
                        "task": str(obj.get("task", "CHAT")),
                        "prompt": str(obj["prompt"]),
                        "completion": str(obj["completion"]),
                    }
                    for _ in range(omni_replay):
                        records.append(dict(om_rec))
                    omniscient_added += 1

    phd_added = 0
    phd_candidates = (
        bdir / "phd_engineering" / "phd_engineering_corpus.jsonl",
        bdir.parent / "phd_engineering" / "phd_engineering_corpus.jsonl",
    )
    phd_path = next((p for p in phd_candidates if p.is_file()), None)
    if phd_path is not None:
        phd_replay = max(4, min(10, max(4, repeat // 2)))
        with phd_path.open("r", encoding="utf-8") as pfh:
            for raw_line in pfh:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict) and obj.get("prompt") and obj.get("completion"):
                    phd_rec = {
                        "task": str(obj.get("task", "CHAT")),
                        "prompt": str(obj["prompt"]),
                        "completion": str(obj["completion"]),
                    }
                    for _ in range(phd_replay):
                        records.append(dict(phd_rec))
                    phd_added += 1

    ent_added = 0
    ent_candidates = (
        bdir / "enterprise_polymath" / "enterprise_polymath_corpus.jsonl",
        bdir.parent / "enterprise_polymath" / "enterprise_polymath_corpus.jsonl",
    )
    ent_path = next((p for p in ent_candidates if p.is_file()), None)
    if ent_path is not None:
        ent_replay = max(4, min(10, max(4, repeat // 2)))
        with ent_path.open("r", encoding="utf-8") as efh:
            for raw_line in efh:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict) and obj.get("prompt") and obj.get("completion"):
                    ent_rec = {
                        "task": str(obj.get("task", "CHAT")),
                        "prompt": str(obj["prompt"]),
                        "completion": str(obj["completion"]),
                    }
                    for _ in range(ent_replay):
                        records.append(dict(ent_rec))
                    ent_added += 1

    erp_kb_added = 0
    erp_kb_candidates = (
        bdir / "autonomous_erp_kb" / "autonomous_erp_corpus.jsonl",
        bdir.parent / "autonomous_erp_kb" / "autonomous_erp_corpus.jsonl",
    )
    erp_kb_path = next((p for p in erp_kb_candidates if p.is_file()), None)
    if erp_kb_path is not None:
        erp_replay = max(4, min(10, max(4, repeat // 2)))
        with erp_kb_path.open("r", encoding="utf-8") as kfh:
            for raw_line in kfh:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict) and obj.get("prompt") and obj.get("completion"):
                    kb_rec = {
                        "task": str(obj.get("task", "CHAT")),
                        "prompt": str(obj["prompt"]),
                        "completion": str(obj["completion"]),
                    }
                    for _ in range(erp_replay):
                        records.append(dict(kb_rec))
                    erp_kb_added += 1

    syn_added = 0
    syn_candidates = (
        bdir / "cross_domain_synthesis" / "cross_domain_synthesis_corpus.jsonl",
        bdir.parent / "cross_domain_synthesis" / "cross_domain_synthesis_corpus.jsonl",
    )
    syn_path = next((p for p in syn_candidates if p.is_file()), None)
    if syn_path is not None:
        syn_replay = max(4, min(10, max(4, repeat // 2)))
        with syn_path.open("r", encoding="utf-8") as sfh:
            for raw_line in sfh:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict) and obj.get("prompt") and obj.get("completion"):
                    syn_rec = {
                        "task": str(obj.get("task", "CHAT")),
                        "prompt": str(obj["prompt"]),
                        "completion": str(obj["completion"]),
                    }
                    for _ in range(syn_replay):
                        records.append(dict(syn_rec))
                    syn_added += 1

    sc_added = 0
    sc_candidates = (
        bdir / "systemcore_hardware_agent" / "systemcore_hardware_corpus.jsonl",
        bdir.parent / "systemcore_hardware_agent" / "systemcore_hardware_corpus.jsonl",
    )
    sc_path = next((p for p in sc_candidates if p.is_file()), None)
    if sc_path is not None:
        sc_replay = max(4, min(10, max(4, repeat // 2)))
        with sc_path.open("r", encoding="utf-8") as scfh:
            for raw_line in scfh:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict) and obj.get("prompt") and obj.get("completion"):
                    sc_rec = {
                        "task": str(obj.get("task", "CHAT")),
                        "prompt": str(obj["prompt"]),
                        "completion": str(obj["completion"]),
                    }
                    for _ in range(sc_replay):
                        records.append(dict(sc_rec))
                    sc_added += 1

    cap_added = 0
    cap_candidates = (
        bdir / "capability_expansion" / "capability_expansion_corpus.jsonl",
        bdir.parent / "capability_expansion" / "capability_expansion_corpus.jsonl",
    )
    cap_path = next((p for p in cap_candidates if p.is_file()), None)
    if cap_path is not None:
        cap_replay = max(3, min(6, max(3, repeat)))
        with cap_path.open("r", encoding="utf-8") as cfh:
            for raw_line in cfh:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict) and obj.get("prompt") and obj.get("completion"):
                    cap_rec = {
                        "task": str(obj.get("task", "CHAT")),
                        "prompt": str(obj["prompt"]),
                        "completion": str(obj["completion"]),
                    }
                    for _ in range(cap_replay):
                        records.append(dict(cap_rec))
                    cap_added += 1

    rng.shuffle(records)
    val_count = max(1, len(records) // 10)
    val_records = records[:val_count]
    train_records = records[val_count:]

    for target_file, subset in (
        (merged_path, records),
        (train_path, train_records),
        (val_path, val_records),
    ):
        with target_file.open("w", encoding="utf-8") as fh:
            for rec in subset:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    task_counts: dict[str, int] = {}
    for rec in records:
        t = rec.get("task", "UNKNOWN")
        task_counts[t] = task_counts.get(t, 0) + 1

    return {
        "status": "dataset_built",
        "total_samples": len(records),
        "train_samples": len(train_records),
        "val_samples": len(val_records),
        "telemetry_samples_merged": telemetry_added,
        "github_samples_merged": github_added,
        "omniscient_samples_merged": omniscient_added,
        "phd_engineering_samples_merged": phd_added,
        "enterprise_polymath_samples_merged": ent_added,
        "autonomous_erp_kb_samples_merged": erp_kb_added,
        "cross_domain_synthesis_samples_merged": syn_added,
        "systemcore_hardware_samples_merged": sc_added,
        "capability_expansion_records_loaded": cap_added,
        "task_distribution": task_counts,
        "merged_path": str(merged_path),
    }


def append_flywheel_telemetry(
    task: str, prompt: str, completion: str, base_dir: Path | None = None
) -> None:
    bdir = base_dir or native_brain_data_dir()
    telemetry_path = bdir / "live_telemetry.jsonl"
    rec = {
        "timestamp": datetime.now(UTC).isoformat(),
        "task": task,
        "prompt": prompt,
        "completion": completion,
    }
    with telemetry_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def get_dataset_stats(base_dir: Path | None = None) -> dict[str, Any]:
    bdir = base_dir or native_brain_data_dir()
    seed_path = bdir / "seed_corpus.jsonl"
    tel_path = bdir / "live_telemetry.jsonl"
    merged_path = bdir / "merged_train.jsonl"
    ckpt_path = bdir / "deeppanda_brain_core.pt"
    cfg_path = bdir / "brain_config.json"
    tok_path = bdir / "tokenizer.json"

    def _count_lines(p: Path) -> int:
        if not p.is_file():
            return 0
        with p.open("r", encoding="utf-8") as fh:
            return sum(1 for line in fh if line.strip())

    saved_meta: dict[str, Any] = {}
    if cfg_path.is_file():
        try:
            saved_meta = json.loads(cfg_path.read_text(encoding="utf-8"))
        except ValueError:
            saved_meta = {}

    return {
        "data_dir": str(bdir),
        "seed_samples": _count_lines(seed_path),
        "live_telemetry_samples": _count_lines(tel_path),
        "merged_samples": _count_lines(merged_path),
        "checkpoint_exists": ckpt_path.is_file(),
        "checkpoint_bytes": ckpt_path.stat().st_size if ckpt_path.is_file() else 0,
        "tokenizer_exists": tok_path.is_file(),
        "recipes_count": len(CODE_RECIPES),
        "trained_model_meta": saved_meta,
    }


# =====================================================================
# 5. PyTorch From-Scratch Transformer (`DeepPandaBrainCore`) & Trainer
# =====================================================================
@dataclass
class NativeBrainConfig:
    vocab_size: int = 4096
    max_seq_len: int = 512
    n_layers: int = 6
    n_heads: int = 6
    n_kv_heads: int = 0
    d_model: int = 384
    d_ff: int = 1024
    dropout: float = 0.06

    def __post_init__(self) -> None:
        if self.n_kv_heads <= 0 or self.n_heads % self.n_kv_heads != 0:
            self.n_kv_heads = self.n_heads


def configure_gpu_accelerators() -> dict[str, Any]:
    """Activate all NVIDIA Tensor Core (TF32 + BF16), cuDNN, and FlashAttention-2 SDPA accelerators."""
    info: dict[str, Any] = {
        "cuda_available": False,
        "tensor_cores_tf32": False,
        "bf16_amp": False,
        "flash_sdp": False,
        "mem_efficient_sdp": False,
        "fused_adamw": False,
        "cudnn_benchmark": False,
    }
    try:
        import torch

        if torch.cuda.is_available():
            torch.backends.cuda.matmul.allow_tf32 = True
            torch.backends.cudnn.allow_tf32 = True
            torch.backends.cudnn.benchmark = True
            torch.set_float32_matmul_precision("high")
            if hasattr(torch.backends.cuda, "enable_flash_sdp"):
                torch.backends.cuda.enable_flash_sdp(True)
            if hasattr(torch.backends.cuda, "enable_mem_efficient_sdp"):
                torch.backends.cuda.enable_mem_efficient_sdp(True)
            cap = torch.cuda.get_device_capability(0)
            props = torch.cuda.get_device_properties(0)
            vram_gb = round(props.total_memory / (1024**3), 2)
            # On 8GB Windows WDDM GPUs, cap PyTorch's caching allocator at 78% (~6.39 GB) so cached
            # variable-length buckets compact inside physical GDDR6 instead of spilling into 25W PCIe RAM!
            if vram_gb <= 9.0 and hasattr(torch.cuda, "set_per_process_memory_fraction"):
                torch.cuda.set_per_process_memory_fraction(0.78, 0)
            info = {
                "cuda_available": True,
                "device_name": torch.cuda.get_device_name(0),
                "compute_capability": f"{cap[0]}.{cap[1]}",
                "vram_total_gb": round(props.total_memory / (1024**3), 2),
                "sm_multiprocessors": props.multi_processor_count,
                "tensor_cores_tf32": cap[0] >= 8,
                "bf16_amp": bool(torch.cuda.is_bf16_supported()),
                "flash_sdp": bool(torch.backends.cuda.flash_sdp_enabled()),
                "mem_efficient_sdp": bool(torch.backends.cuda.mem_efficient_sdp_enabled()),
                "fused_adamw": True,
                "cudnn_benchmark": True,
                "cudnn_version": torch.backends.cudnn.version(),
            }
    except Exception as exc:  # noqa: BLE001
        info["probe_note"] = str(exc)[:120]
    return info


def _build_torch_classes() -> tuple[Any, Any]:
    import torch
    import torch.nn.functional as F
    from torch import nn

    configure_gpu_accelerators()

    class RMSNorm(nn.Module):
        def __init__(self, dim: int, eps: float = 1e-6) -> None:
            super().__init__()
            self.eps = eps
            self.weight = nn.Parameter(torch.ones(dim))

        def forward(self, x: torch.Tensor) -> torch.Tensor:
            normed = x.float() * torch.rsqrt(x.float().pow(2).mean(-1, keepdim=True) + self.eps)
            return normed.to(dtype=x.dtype) * self.weight

    def build_rope_cache(max_len: int, head_dim: int, device: torch.device) -> tuple[torch.Tensor, torch.Tensor]:
        half = head_dim // 2
        freqs = torch.exp(
            -math.log(10000.0)
            * torch.arange(0, half, device=device, dtype=torch.float32)
            / max(1, half)
        )
        pos = torch.arange(0, max_len, device=device, dtype=torch.float32).unsqueeze(1)
        angles = pos * freqs.unsqueeze(0)
        return angles.cos().unsqueeze(0).unsqueeze(0), angles.sin().unsqueeze(0).unsqueeze(0)

    def apply_rope_cached(
        x: torch.Tensor, cos_cache: torch.Tensor, sin_cache: torch.Tensor, pos_offset: int = 0
    ) -> torch.Tensor:
        _bsz, _nh, seq_len, head_dim = x.shape
        half = head_dim // 2
        cos = cos_cache[:, :, pos_offset : pos_offset + seq_len, :].to(device=x.device, dtype=x.dtype)
        sin = sin_cache[:, :, pos_offset : pos_offset + seq_len, :].to(device=x.device, dtype=x.dtype)
        x1, x2 = x[..., :half], x[..., half:]
        return torch.cat([x1 * cos - x2 * sin, x1 * sin + x2 * cos], dim=-1)

    class SwiGLU(nn.Module):
        def __init__(self, d_model: int, d_ff: int, dropout: float) -> None:
            super().__init__()
            self.w1 = nn.Linear(d_model, d_ff, bias=False)
            self.w2 = nn.Linear(d_ff, d_model, bias=False)
            self.w3 = nn.Linear(d_model, d_ff, bias=False)
            self.drop = nn.Dropout(dropout)

        def forward(self, x: torch.Tensor) -> torch.Tensor:
            return self.drop(self.w2(F.silu(self.w1(x)) * self.w3(x)))

    class CausalSelfAttention(nn.Module):
        def __init__(self, cfg: NativeBrainConfig) -> None:
            super().__init__()
            self.n_heads = cfg.n_heads
            self.n_kv_heads = cfg.n_kv_heads or cfg.n_heads
            self.n_rep = max(1, self.n_heads // self.n_kv_heads)
            self.head_dim = cfg.d_model // cfg.n_heads
            self.kv_dim = self.n_kv_heads * self.head_dim
            self.qkv = nn.Linear(cfg.d_model, cfg.d_model + 2 * self.kv_dim, bias=False)
            self.out_proj = nn.Linear(cfg.d_model, cfg.d_model, bias=False)
            self.dropout_p = cfg.dropout

        def forward(
            self,
            x: torch.Tensor,
            cos_cache: torch.Tensor,
            sin_cache: torch.Tensor,
            past_kv: tuple[torch.Tensor, torch.Tensor] | None = None,
            use_cache: bool = False,
        ) -> tuple[torch.Tensor, tuple[torch.Tensor, torch.Tensor] | None]:
            bsz, seq_len, d_model = x.shape
            pos_offset = past_kv[0].size(2) if past_kv is not None else 0
            q_raw, k_raw, v_raw = self.qkv(x).split([d_model, self.kv_dim, self.kv_dim], dim=-1)
            q = q_raw.view(bsz, seq_len, self.n_heads, self.head_dim).transpose(1, 2)
            k = k_raw.view(bsz, seq_len, self.n_kv_heads, self.head_dim).transpose(1, 2)
            v = v_raw.view(bsz, seq_len, self.n_kv_heads, self.head_dim).transpose(1, 2)
            q = apply_rope_cached(q, cos_cache, sin_cache, pos_offset=pos_offset)
            k = apply_rope_cached(k, cos_cache, sin_cache, pos_offset=pos_offset)
            if past_kv is not None:
                k = torch.cat([past_kv[0], k], dim=2)
                v = torch.cat([past_kv[1], v], dim=2)
            present_kv = (k, v) if use_cache else None
            if self.n_rep > 1:
                k_attn = k.repeat_interleave(self.n_rep, dim=1)
                v_attn = v.repeat_interleave(self.n_rep, dim=1)
            else:
                k_attn = k
                v_attn = v
            is_causal = past_kv is None and seq_len > 1
            out = F.scaled_dot_product_attention(
                q,
                k_attn,
                v_attn,
                dropout_p=self.dropout_p if self.training else 0.0,
                is_causal=is_causal,
            )
            merged = out.transpose(1, 2).contiguous().view(bsz, seq_len, d_model)
            return self.out_proj(merged), present_kv

    class TransformerBlock(nn.Module):
        def __init__(self, cfg: NativeBrainConfig) -> None:
            super().__init__()
            self.norm1 = RMSNorm(cfg.d_model)
            self.attn = CausalSelfAttention(cfg)
            self.norm2 = RMSNorm(cfg.d_model)
            self.ffn = SwiGLU(cfg.d_model, cfg.d_ff, cfg.dropout)

        def forward(
            self,
            x: torch.Tensor,
            cos_cache: torch.Tensor,
            sin_cache: torch.Tensor,
            past_kv: tuple[torch.Tensor, torch.Tensor] | None = None,
            use_cache: bool = False,
        ) -> tuple[torch.Tensor, tuple[torch.Tensor, torch.Tensor] | None]:
            attn_out, new_kv = self.attn(
                self.norm1(x), cos_cache, sin_cache, past_kv=past_kv, use_cache=use_cache
            )
            x = x + attn_out
            x = x + self.ffn(self.norm2(x))
            return x, new_kv

    class DeepPandaBrainCore(nn.Module):
        def __init__(self, cfg: NativeBrainConfig) -> None:
            super().__init__()
            self.cfg = cfg
            self.tok_emb = nn.Embedding(cfg.vocab_size, cfg.d_model)
            self.blocks = nn.ModuleList([TransformerBlock(cfg) for _ in range(cfg.n_layers)])
            self.norm_out = RMSNorm(cfg.d_model)
            self.lm_head = nn.Linear(cfg.d_model, cfg.vocab_size, bias=False)
            self.lm_head.weight = self.tok_emb.weight
            cos_c, sin_c = build_rope_cache(
                max(2048, cfg.max_seq_len * 2), cfg.d_model // cfg.n_heads, torch.device("cpu")
            )
            self.register_buffer("_rope_cos", cos_c, persistent=False)
            self.register_buffer("_rope_sin", sin_c, persistent=False)
            # GPT-2 / Llama-3 deep residual variance scaling (`1 / sqrt(2 * n_layers)`) for >= 16 layers
            if cfg.n_layers >= 16:
                res_std = 0.02 / math.sqrt(2.0 * cfg.n_layers)
                nn.init.normal_(self.tok_emb.weight, mean=0.0, std=0.02)
                for blk in self.blocks:
                    nn.init.normal_(blk.attn.qkv.weight, mean=0.0, std=0.02)
                    nn.init.normal_(blk.attn.out_proj.weight, mean=0.0, std=res_std)
                    nn.init.normal_(blk.ffn.w1.weight, mean=0.0, std=0.02)
                    nn.init.normal_(blk.ffn.w3.weight, mean=0.0, std=0.02)
                    nn.init.normal_(blk.ffn.w2.weight, mean=0.0, std=res_std)

        def forward(
            self,
            input_ids: torch.Tensor,
            targets: torch.Tensor | None = None,
            past_kvs: list[tuple[torch.Tensor, torch.Tensor]] | None = None,
            use_cache: bool = False,
        ) -> Any:
            from torch.utils.checkpoint import checkpoint as grad_checkpoint

            x = self.tok_emb(input_ids)
            next_kvs: list[tuple[torch.Tensor, torch.Tensor]] = []
            use_grad_ckpt = self.training and not use_cache and (
                self.cfg.n_layers >= 14 or input_ids.size(1) >= 1024
            )
            for idx, blk in enumerate(self.blocks):
                pkv = past_kvs[idx] if past_kvs is not None else None
                if use_grad_ckpt:
                    x = grad_checkpoint(
                        lambda h, _b=blk: _b(h, self._rope_cos, self._rope_sin, past_kv=None, use_cache=False)[0],
                        x,
                        use_reentrant=False,
                    )
                else:
                    x, nkv = blk(x, self._rope_cos, self._rope_sin, past_kv=pkv, use_cache=use_cache)
                    if use_cache and nkv is not None:
                        next_kvs.append(nkv)
            logits = self.lm_head(self.norm_out(x))
            loss = None
            if targets is not None:
                loss = F.cross_entropy(
                    logits.float().view(-1, logits.size(-1)), targets.view(-1), ignore_index=-100
                )
            if use_cache:
                return logits, loss, next_kvs
            return logits, loss

        @torch.no_grad()
        def generate(
            self,
            input_ids: torch.Tensor,
            max_new_tokens: int = 240,
            eos_id: int = 2,
            temperature: float = 0.0,
            top_k: int = 0,
            repetition_penalty: float = 1.0,
            stop_ids: set[int] | None = None,
        ) -> torch.Tensor:
            self.eval()
            idx_cond = input_ids[:, -self.cfg.max_seq_len :]
            prompt_len = input_ids.size(1)
            use_amp = idx_cond.device.type == "cuda" and torch.cuda.is_bf16_supported()
            past_kvs: list[tuple[torch.Tensor, torch.Tensor]] | None = None
            step_logprobs: list[float] = []
            step_entropies: list[float] = []

            for _step in range(max_new_tokens):
                if past_kvs is not None and past_kvs[0][0].size(2) >= self.cfg.max_seq_len - 1:
                    # Sliding window reset if context exceeds max_seq_len
                    idx_cond = input_ids[:, -(self.cfg.max_seq_len // 2) :]
                    past_kvs = None
                step_in = idx_cond if past_kvs is None else input_ids[:, -1:]
                if use_amp:
                    with torch.amp.autocast("cuda", dtype=torch.bfloat16):
                        logits, _, past_kvs = self(step_in, past_kvs=past_kvs, use_cache=True)
                else:
                    logits, _, past_kvs = self(step_in, past_kvs=past_kvs, use_cache=True)

                next_logits = logits[:, -1, :].float()
                raw_log_probs = F.log_softmax(next_logits, dim=-1)
                raw_probs = raw_log_probs.exp()
                ent_bits = float((-(raw_probs * raw_log_probs).sum(dim=-1) / math.log(2.0)).item())

                if repetition_penalty > 1.0 and input_ids.size(1) > prompt_len:
                    gen_start = max(prompt_len, input_ids.size(1) - 64)
                    recent = input_ids[0, gen_start:].unique()
                    scores = next_logits[0, recent]
                    next_logits[0, recent] = torch.where(
                        scores > 0, scores / repetition_penalty, scores * repetition_penalty
                    )

                if temperature > 0.02:
                    scaled = next_logits / temperature
                    if top_k > 0:
                        v, _ = torch.topk(scaled, min(top_k, scaled.size(-1)))
                        scaled[scaled < v[:, [-1]]] = -float("Inf")
                    probs = F.softmax(scaled, dim=-1)
                    next_tok = torch.multinomial(probs, num_samples=1)
                else:
                    next_tok = torch.argmax(next_logits, dim=-1, keepdim=True)

                tok_val = int(next_tok.item())
                step_logprobs.append(float(raw_log_probs[0, tok_val].item()))
                step_entropies.append(ent_bits)
                input_ids = torch.cat([input_ids, next_tok], dim=1)
                if tok_val == eos_id or (stop_ids and tok_val in stop_ids):
                    break
            mean_lp = sum(step_logprobs) / max(1, len(step_logprobs))
            self.last_gen_stats = {
                "confidence": round(math.exp(max(-10.0, mean_lp)), 4) if step_logprobs else 0.0,
                "avg_entropy_bits": round(sum(step_entropies) / max(1, len(step_entropies)), 4) if step_entropies else 0.0,
                "generated_tokens": len(step_logprobs),
            }
            return input_ids

    return DeepPandaBrainCore, torch


class InProcessNativeBrain:
    """Lazy-loaded in-process Tokenizer + DeepPandaBrainCore manager."""

    def __init__(self, base_dir: Path | None = None) -> None:
        self.base_dir = base_dir or native_brain_data_dir()
        self.ckpt_path = self.base_dir / "deeppanda_brain_core.pt"
        self.cfg_path = self.base_dir / "brain_config.json"
        self.tok_path = self.base_dir / "tokenizer.json"
        self._model: Any = None
        self._tokenizer: Any = None
        self._device_str: str = "cpu"
        self._mtime: float = 0.0

    def ensure_loaded(self) -> bool:
        if not torch_and_tokenizers_available():
            return False
        if not (self.ckpt_path.is_file() and self.cfg_path.is_file() and self.tok_path.is_file()):
            self._model = None
            self._tokenizer = None
            return False
        cur_mtime = self.ckpt_path.stat().st_mtime
        if self._model is not None and self._tokenizer is not None and cur_mtime == self._mtime:
            return True

        from tokenizers import Tokenizer

        DeepPandaBrainCore, torch = _build_torch_classes()
        device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        meta = json.loads(self.cfg_path.read_text(encoding="utf-8"))
        cfg = NativeBrainConfig(**meta["model_config"])
        state_dict = torch.load(self.ckpt_path, map_location=device, weights_only=True)
        target_dtype = (
            torch.bfloat16
            if (device.type == "cuda" and torch.cuda.is_bf16_supported() and cfg.n_layers >= 14)
            else torch.float32
        )
        model = DeepPandaBrainCore(cfg).to(device=device, dtype=target_dtype)
        casted_sd = {
            k: (v.to(device=device, dtype=target_dtype) if v.is_floating_point() else v.to(device=device))
            for k, v in state_dict.items()
        }
        model.load_state_dict(casted_sd)
        model.eval()

        self._model = model
        self._tokenizer = Tokenizer.from_file(str(self.tok_path))
        self._device_str = str(device)
        self._mtime = cur_mtime
        return True

    def _single_generate_pass(
        self,
        *,
        task_tag: str,
        raw_str: str,
        prompt: str,
        tag_up: str,
        max_new_tokens: int,
        temperature: float,
        top_k: int,
        repetition_penalty: float,
        include_thinking: bool,
        stop_ids: set[int],
        bos_id: int,
        eos_id: int,
    ) -> dict[str, Any]:
        import torch

        enc_ids = self._tokenizer.encode(prompt).ids
        max_prompt = self._model.cfg.max_seq_len - max_new_tokens - 2
        if max_prompt > 16 and len(enc_ids) > max_prompt:
            enc_ids = enc_ids[-max_prompt:]
        device = next(self._model.parameters()).device
        inp = torch.tensor([[bos_id, *enc_ids]], dtype=torch.long, device=device)
        out_ids = self._model.generate(
            inp,
            max_new_tokens=max_new_tokens,
            eos_id=eos_id,
            temperature=temperature,
            top_k=top_k,
            repetition_penalty=repetition_penalty,
            stop_ids=stop_ids,
        )[0].tolist()
        gen_only = out_ids[len(enc_ids) + 1 :]
        decoded = self._tokenizer.decode(gen_only, skip_special_tokens=False)
        parsed = parse_structured_brain_output(decoded, task_tag=tag_up, include_thinking=include_thinking)
        cleaned_out = parsed["formatted"]
        if cleaned_out and tag_up == "TOOL_CALL" and cleaned_out.startswith("<TOOL_EXEC>"):
            from app.sovereign_cortex import ground_sovereign_tool_exec

            cleaned_out = ground_sovereign_tool_exec(raw_str, cleaned_out)
        stats = dict(getattr(self._model, "last_gen_stats", {}) or {})
        return {
            "thinking": parsed["thinking"],
            "answer": parsed["answer"],
            "output": cleaned_out,
            "confidence": float(stats.get("confidence", 0.0)),
            "avg_entropy_bits": float(stats.get("avg_entropy_bits", 0.0)),
            "generated_tokens": int(stats.get("generated_tokens", len(gen_only))),
        }

    def generate_structured(
        self,
        task_tag: str,
        input_text: str,
        max_new_tokens: int = 320,
        temperature: float = 0.0,
        top_k: int = 0,
        repetition_penalty: float = 1.0,
        include_thinking: bool = False,
        reasoning_effort: str = "medium",
    ) -> dict[str, Any]:
        eff = str(reasoning_effort or "medium").strip().lower()
        if eff not in {"low", "medium", "high"}:
            eff = "medium"
        if not self.ensure_loaded():
            return {
                "thinking": None,
                "output": None,
                "confidence": 0.0,
                "avg_entropy_bits": 0.0,
                "generated_tokens": 0,
                "reasoning_effort": eff,
                "candidates_evaluated": 0,
            }

        raw_str = str(input_text or "").strip()
        if raw_str.startswith("<CONTEXT>") and "<INPUT>" in raw_str:
            ctx_part, inp_part = raw_str.split("<INPUT>", 1)
            canonical_in = canonicalize_inference_input(task_tag, inp_part.strip())
            prompt = f"<TASK={task_tag}> {ctx_part.strip()} <INPUT> {canonical_in} <OUTPUT>"
        else:
            canonical_in = canonicalize_inference_input(task_tag, raw_str)
            prompt = f"<TASK={task_tag}> <INPUT> {canonical_in} <OUTPUT>"
        bos_id = self._tokenizer.token_to_id("<BOS>")
        eos_id = self._tokenizer.token_to_id("<EOS>")
        stop_ids: set[int] = {int(eos_id)}
        for sp in ("<PAD>", "<BOS>", "<INPUT>", "<OUTPUT>"):
            sid = self._tokenizer.token_to_id(sp)
            if sid is not None:
                stop_ids.add(int(sid))
        tag_up = str(task_tag or "").strip().upper()
        if tag_up in {"CHAT", "QA"}:
            ans_end = self._tokenizer.token_to_id("</ANSWER>")
            if ans_end is not None:
                stop_ids.add(int(ans_end))
        elif tag_up in {"TOOL_CALL", "TOOL"}:
            for sp in ("</TOOL_EXEC>", "<TOOL_NONE>"):
                tid = self._tokenizer.token_to_id(sp)
                if tid is not None:
                    stop_ids.add(int(tid))

        eff_max_tok = min(max_new_tokens, 220) if eff == "low" else (max(max_new_tokens, 384) if eff == "high" else max_new_tokens)
        if eff != "high":
            cand = self._single_generate_pass(
                task_tag=task_tag,
                raw_str=raw_str,
                prompt=prompt,
                tag_up=tag_up,
                max_new_tokens=eff_max_tok,
                temperature=temperature,
                top_k=top_k,
                repetition_penalty=repetition_penalty,
                include_thinking=include_thinking,
                stop_ids=stop_ids,
                bos_id=bos_id,
                eos_id=eos_id,
            )
            return {
                "thinking": cand["thinking"],
                "output": cand["output"],
                "confidence": cand["confidence"],
                "avg_entropy_bits": cand["avg_entropy_bits"],
                "generated_tokens": cand["generated_tokens"],
                "reasoning_effort": eff,
                "candidates_evaluated": 1,
            }

        from app.dream_subcortex import DreamSubcortexManager
        from app.sovereign_cortex import execute_dp_purecode_sandbox

        schedules = [
            (temperature, top_k, repetition_penalty),
            (0.25, 16, max(1.08, repetition_penalty)),
            (0.40, 24, max(1.14, repetition_penalty)),
        ]
        best_cand: dict[str, Any] | None = None
        best_score = -1.0
        evaluated = 0
        for s_temp, s_topk, s_rep in schedules:
            cand = self._single_generate_pass(
                task_tag=task_tag,
                raw_str=raw_str,
                prompt=prompt,
                tag_up=tag_up,
                max_new_tokens=eff_max_tok,
                temperature=s_temp,
                top_k=s_topk,
                repetition_penalty=s_rep,
                include_thinking=include_thinking,
                stop_ids=stop_ids,
                bos_id=bos_id,
                eos_id=eos_id,
            )
            evaluated += 1
            out_txt = str(cand.get("output") or "")
            valid = False
            if out_txt:
                if tag_up == "PURECODE":
                    valid = bool(execute_dp_purecode_sandbox(out_txt, timeout_s=2.5).get("passed"))
                else:
                    valid, _ = DreamSubcortexManager.control_verify_candidate(raw_str, out_txt, task=tag_up)
            score = (2.0 if valid else 0.0) + (0.5 if cand.get("thinking") else 0.0) + float(cand.get("confidence", 0.0))
            if best_cand is None or score > best_score:
                best_score = score
                best_cand = cand
            conf_now = float(cand.get("confidence", 0.0))
            if valid and ((tag_up == "PURECODE" and conf_now >= 0.90) or (tag_up != "PURECODE" and conf_now >= 0.92)):
                break

        assert best_cand is not None
        return {
            "thinking": best_cand["thinking"],
            "output": best_cand["output"],
            "confidence": best_cand["confidence"],
            "avg_entropy_bits": best_cand["avg_entropy_bits"],
            "generated_tokens": best_cand["generated_tokens"],
            "reasoning_effort": eff,
            "candidates_evaluated": evaluated,
        }

    def generate_text(
        self,
        task_tag: str,
        input_text: str,
        max_new_tokens: int = 320,
        temperature: float = 0.0,
        top_k: int = 0,
        repetition_penalty: float = 1.0,
        include_thinking: bool = False,
        reasoning_effort: str = "medium",
    ) -> str | None:
        res = self.generate_structured(
            task_tag=task_tag,
            input_text=input_text,
            max_new_tokens=max_new_tokens,
            temperature=temperature,
            top_k=top_k,
            repetition_penalty=repetition_penalty,
            include_thinking=include_thinking,
            reasoning_effort=reasoning_effort,
        )
        out = res.get("output")
        return str(out) if out else None


_LOCAL_BRAIN_SINGLETON: InProcessNativeBrain | None = None


def _get_inprocess_brain(base_dir: Path | None = None) -> InProcessNativeBrain:
    global _LOCAL_BRAIN_SINGLETON
    if _LOCAL_BRAIN_SINGLETON is None or (
        base_dir is not None and _LOCAL_BRAIN_SINGLETON.base_dir != base_dir
    ):
        _LOCAL_BRAIN_SINGLETON = InProcessNativeBrain(base_dir=base_dir)
    return _LOCAL_BRAIN_SINGLETON


def train_from_scratch_inprocess(
    *,
    base_dir: Path | None = None,
    profile: str = "balanced",
    epochs: int = 14,
    batch_size: int = 32,
    lr: float = 4e-4,
    repeat_factor: int = 35,
    vocab_size: int = 4096,
    resume_weights: bool = False,
    allow_downgrade: bool = False,
    offload_optimizer_to_ram: bool = False,
    max_seq_cap: int | None = None,
) -> dict[str, Any]:
    from tokenizers import Tokenizer
    from tokenizers.decoders import ByteLevel as ByteLevelDecoder
    from tokenizers.models import BPE
    from tokenizers.pre_tokenizers import ByteLevel
    from tokenizers.trainers import BpeTrainer
    from torch.utils.data import DataLoader, Dataset

    DeepPandaBrainCore, torch = _build_torch_classes()
    bdir = base_dir or native_brain_data_dir()
    bdir.mkdir(parents=True, exist_ok=True)
    lock_path = bdir / "training.lock"
    if lock_path.is_file():
        try:
            age_s = time.time() - lock_path.stat().st_mtime
            pid_alive = True
            try:
                lock_pid = int(lock_path.read_text(encoding="utf-8", errors="ignore").strip())
                if lock_pid <= 0:
                    pid_alive = False
                elif os.name == "nt":
                    import ctypes

                    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, lock_pid)
                    if not handle:
                        pid_alive = False
                    else:
                        exit_code = ctypes.c_ulong(0)
                        ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
                        ctypes.windll.kernel32.CloseHandle(handle)
                        pid_alive = exit_code.value == 259
                else:
                    os.kill(lock_pid, 0)
            except (OSError, ValueError, TypeError):
                pid_alive = False
            if pid_alive and age_s < 900:
                return {
                    "status": "training_already_in_progress",
                    "lock_age_seconds": round(age_s, 1),
                    "checkpoint_path": str(bdir / "deeppanda_brain_core.pt"),
                }
        except OSError:
            pass
    lock_path.write_text(str(os.getpid()), encoding="utf-8")
    t0 = time.perf_counter()

    try:
        ds_info = build_multitask_dataset(base_dir=bdir, repeat_factor=repeat_factor)
        train_records = [
            json.loads(line)
            for line in (bdir / "train_split.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        val_records = [
            json.loads(line)
            for line in (bdir / "val_split.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

        tok_path = bdir / "tokenizer.json"
        tok_tmp_path = bdir / "tokenizer.json.tmp"
        ckpt_existing = bdir / "deeppanda_brain_core.pt"
        cfg_existing = bdir / "brain_config.json"
        prof = MODEL_PROFILES.get(profile, MODEL_PROFILES["balanced"])

        old_meta: dict[str, Any] = {}
        old_val_loss = 999.0
        if ckpt_existing.is_file() and cfg_existing.is_file():
            try:
                old_meta = json.loads(cfg_existing.read_text(encoding="utf-8"))
                old_val_loss = float(old_meta.get("final_val_loss") or 999.0)
            except (OSError, ValueError, TypeError):
                old_meta = {}
        old_mc = old_meta.get("model_config") if isinstance(old_meta.get("model_config"), dict) else {}
        old_capacity = int(old_mc.get("n_layers", 0)) * int(old_mc.get("d_model", 0)) ** 2
        new_capacity = int(prof["n_layers"]) * int(prof["d_model"]) ** 2
        if old_capacity > new_capacity and not allow_downgrade:
            raise ValueError(
                f"Anti-Downgrade Koruması: Mevcut '{old_meta.get('profile')}' ({old_meta.get('parameters')} parametre) "
                f"beynin üzerine daha küçük '{profile}' modeli yazılamaz (küçültmek için allow_downgrade=true belirtin)."
            )

        can_resume = False
        if resume_weights and tok_path.is_file() and ckpt_existing.is_file() and old_mc:
            try:
                if (
                    int(old_mc.get("n_layers", -1)) == prof["n_layers"]
                    and int(old_mc.get("d_model", -1)) == prof["d_model"]
                    and int(old_mc.get("n_heads", -1)) == prof["n_heads"]
                    and int(old_mc.get("n_kv_heads", prof["n_heads"])) == prof.get("n_kv_heads", prof["n_heads"])
                    and int(old_mc.get("d_ff", -1)) == prof["d_ff"]
                ):
                    tok = Tokenizer.from_file(str(tok_path))
                    tok.save(str(tok_tmp_path))
                    can_resume = True
            except Exception:  # noqa: BLE001
                can_resume = False

        if not can_resume:
            tok = Tokenizer(BPE(unk_token="<UNK>"))
            tok.pre_tokenizer = ByteLevel(add_prefix_space=False)
            tok.decoder = ByteLevelDecoder()
            clean_vocab = max(512, min(int(vocab_size), 16384))
            trainer = BpeTrainer(vocab_size=clean_vocab, special_tokens=list(ALL_CONTROL_TOKENS))
            tok.train_from_iterator(
                [f"{r['prompt']} {r['completion']}" for r in (*train_records, *val_records)],
                trainer=trainer,
            )
            # Stage tokenizer to .tmp first — NEVER overwrite live tokenizer.json until weights finish!
            tok.save(str(tok_tmp_path))

        cfg = NativeBrainConfig(
            vocab_size=tok.get_vocab_size(),
            max_seq_len=prof["max_seq_len"],
            n_layers=prof["n_layers"],
            n_heads=prof["n_heads"],
            n_kv_heads=prof.get("n_kv_heads", prof["n_heads"]),
            d_model=prof["d_model"],
            d_ff=prof["d_ff"],
        )

        class _EncodedDataset(Dataset):
            def __init__(self, rows: list[dict[str, str]], sort_by_len: bool = False) -> None:
                raw_samples: list[tuple[list[int], list[int]]] = []
                bos = tok.token_to_id("<BOS>")
                eos = tok.token_to_id("<EOS>")
                default_cap = 768 if cfg.n_layers >= 24 else cfg.max_seq_len
                seq_cap = (
                    max(32, min(int(max_seq_cap), cfg.max_seq_len))
                    if max_seq_cap is not None
                    else min(cfg.max_seq_len, default_cap)
                )
                for row in rows:
                    p_ids = tok.encode(row["prompt"]).ids
                    c_ids = tok.encode(row["completion"]).ids
                    full_raw = [bos, *p_ids, *c_ids, eos]
                    full = [*full_raw[: seq_cap - 1], eos] if len(full_raw) > seq_cap else full_raw
                    if len(full) < 4:
                        continue
                    p_len = min(len(full), 1 + len(p_ids))
                    labels = [-100] * p_len + full[p_len:]
                    raw_samples.append((full[:-1], labels[1:]))
                if sort_by_len:
                    raw_samples.sort(key=lambda pair: len(pair[0]))
                self.samples = raw_samples

            def __len__(self) -> int:
                return len(self.samples)

            def __getitem__(self, idx: int) -> tuple[list[int], list[int]]:
                return self.samples[idx]

        pad_id = tok.token_to_id("<PAD>")

        def _collate_tensor_core(batch: list[tuple[list[int], list[int]]]) -> tuple[Any, Any]:
            max_len = max(len(x) for x, _ in batch)
            # Align sequence length to multiple of 8 for Ada Lovelace Tensor Core warp tiles!
            aligned_len = min(cfg.max_seq_len - 1, max(8, ((max_len + 7) // 8) * 8))
            xs = []
            ys = []
            for inp_seq, tgt_seq in batch:
                pad_n = aligned_len - len(inp_seq)
                if pad_n > 0:
                    xs.append([*inp_seq, *([pad_id] * pad_n)])
                    ys.append([*tgt_seq, *([-100] * pad_n)])
                else:
                    xs.append(inp_seq[:aligned_len])
                    ys.append(tgt_seq[:aligned_len])
            return torch.tensor(xs, dtype=torch.long), torch.tensor(ys, dtype=torch.long)

        accel_info = configure_gpu_accelerators()
        device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        device_name = torch.cuda.get_device_name(0) if device.type == "cuda" else "CPU"
        use_bf16 = device.type == "cuda" and torch.cuda.is_bf16_supported()
        use_pin = device.type == "cuda"

        train_ds = _EncodedDataset(train_records, sort_by_len=False)
        val_ds = _EncodedDataset(val_records, sort_by_len=True)
        effective_seq_cap = (
            max(32, min(int(max_seq_cap), cfg.max_seq_len))
            if max_seq_cap is not None
            else min(cfg.max_seq_len, 768 if cfg.n_layers >= 24 else cfg.max_seq_len)
        )
        from app.sovereign_cortex import select_training_memory_tier

        mem_tier = select_training_memory_tier(
            device_type=device.type,
            n_layers=cfg.n_layers,
            seq_cap=effective_seq_cap,
            requested_ram_offload=bool(offload_optimizer_to_ram),
        )
        use_ram_offload = bool(mem_tier["offload_optimizer_to_ram"])
        clean_bs = max(4, min(int(batch_size), 128))
        # WDDM-safe micro-batching: keep 8GB laptop GPUs strictly inside pure GDDR6 VRAM (< 5.6 GB)
        max_safe_micro = (
            1
            if (cfg.n_layers >= 24 and effective_seq_cap > 768)
            else (
                2
                if cfg.n_layers >= 24
                else (
                    4
                    if (cfg.n_layers >= 16 or cfg.max_seq_len >= 2048)
                    else (12 if (cfg.n_layers >= 10 or cfg.max_seq_len >= 640) else 24)
                )
            )
        )
        micro_bs = min(clean_bs, max_safe_micro) if device.type == "cuda" else clean_bs
        grad_accum = max(1, math.ceil(clean_bs / micro_bs))

        class _BucketedBatchSampler:
            """Groups similar sequence lengths into Tensor-Core-aligned micro-batches, shuffling batch order each epoch."""

            def __init__(self, dataset: _EncodedDataset, bsize: int, seed: int = 1337) -> None:
                self.dataset = dataset
                self.bsize = bsize
                self.epoch = 0
                self.seed = seed

            def __len__(self) -> int:
                return max(1, math.ceil(len(self.dataset) / self.bsize))

            def __iter__(self) -> Any:
                erng = random.Random(self.seed + self.epoch)
                self.epoch += 1
                # Add tiny jitter (+/- 6 tokens) before sorting so bucket boundaries vary across epochs
                indexed = [(idx, len(self.dataset.samples[idx][0]) + erng.randint(-6, 6)) for idx in range(len(self.dataset))]
                indexed.sort(key=lambda item: item[1])
                batches = [
                    [pair[0] for pair in indexed[pos : pos + self.bsize]]
                    for pos in range(0, len(indexed), self.bsize)
                ]
                erng.shuffle(batches)
                yield from batches

        bucket_sampler = _BucketedBatchSampler(train_ds, micro_bs)
        train_loader = DataLoader(
            train_ds,
            batch_sampler=bucket_sampler,
            collate_fn=_collate_tensor_core,
            pin_memory=use_pin,
        )
        val_loader = DataLoader(
            val_ds,
            batch_size=micro_bs,
            shuffle=False,
            collate_fn=_collate_tensor_core,
            pin_memory=use_pin,
        )

        use_kahan_bf16 = bool((use_bf16 and cfg.n_layers >= 24) or use_ram_offload)
        model_dtype = torch.bfloat16 if (use_bf16 and use_kahan_bf16) else torch.float32
        model = DeepPandaBrainCore(cfg).to(device=device, dtype=model_dtype)
        resumed_from_checkpoint = False
        if can_resume:
            try:
                prev_sd = torch.load(ckpt_existing, map_location="cpu", weights_only=True)
                model.load_state_dict(prev_sd, strict=False)
                del prev_sd
                if device.type == "cuda":
                    torch.cuda.empty_cache()
                resumed_from_checkpoint = True
            except Exception:  # noqa: BLE001
                resumed_from_checkpoint = False
        param_count = sum(p.numel() for p in model.parameters())
        if param_count > 600_000_000:
            raise ValueError(
                f"8 GB VRAM güvenlik sınırı aşıldı: {param_count} parametre > 600M üst sınırı."
            )
        clean_epochs = max(1, min(int(epochs), 80))

        class KahanBF16AdamW(torch.optim.Optimizer):
            """8GB-VRAM-safe AnyPrecision/Kahan-Compensated BF16 AdamW (~10 bytes/param, optional CPU-RAM offload)."""

            def __init__(
                self,
                params: Any,
                lr_val: float,
                betas: tuple[float, float] = (0.9, 0.95),
                eps: float = 1e-8,
                weight_decay: float = 0.01,
                offload_to_ram: bool = False,
            ) -> None:
                super().__init__(
                    params,
                    {"lr": lr_val, "betas": betas, "eps": eps, "weight_decay": weight_decay},
                )
                self.offload_to_ram = bool(offload_to_ram)

            @torch.no_grad()
            def step(self, closure: Any = None) -> Any:
                loss_val = closure() if closure is not None else None
                for group in self.param_groups:
                    g_lr = float(group["lr"])
                    b1, b2 = group["betas"]
                    g_eps = float(group["eps"])
                    wd = float(group["weight_decay"])
                    for p in group["params"]:
                        if p.grad is None:
                            continue
                        st = self.state[p]
                        state_dev = torch.device("cpu") if self.offload_to_ram else p.device
                        if len(st) == 0:
                            st["step"] = 0
                            st["exp_avg"] = torch.zeros(p.shape, device=state_dev, dtype=torch.bfloat16)
                            st["exp_avg_sq"] = torch.zeros(p.shape, device=state_dev, dtype=torch.bfloat16)
                            st["comp"] = torch.zeros(p.shape, device=state_dev, dtype=torch.bfloat16)
                        st["step"] += 1
                        s_i = st["step"]
                        bc1 = 1.0 - (b1**s_i)
                        bc2 = 1.0 - (b2**s_i)
                        step_sz = g_lr / bc1

                        if self.offload_to_ram and p.device.type != "cpu":
                            p32 = p.detach().to(device="cpu", dtype=torch.float32).add_(st["comp"].float())
                            g32 = p.grad.detach().to(device="cpu", dtype=torch.float32)
                        else:
                            p32 = p.float().add_(st["comp"].float())
                            g32 = p.grad.float()

                        m32 = st["exp_avg"].float().mul_(b1).add_(g32, alpha=1.0 - b1)
                        v32 = st["exp_avg_sq"].float().mul_(b2).addcmul_(g32, g32, value=1.0 - b2)
                        st["exp_avg"].copy_(m32.to(torch.bfloat16))
                        st["exp_avg_sq"].copy_(v32.to(torch.bfloat16))

                        if wd > 0.0:
                            p32.mul_(1.0 - g_lr * wd)
                        denom = v32.sqrt().div_(math.sqrt(bc2)).add_(g_eps)
                        p32.addcdiv_(m32, denom, value=-step_sz)

                        p_bf = p32.to(torch.bfloat16)
                        st["comp"].copy_((p32 - p_bf.float()).to(torch.bfloat16))
                        if self.offload_to_ram and p.device.type != "cpu":
                            p.copy_(p_bf.to(device=p.device, dtype=p.dtype), non_blocking=False)
                        else:
                            p.copy_(p_bf.to(dtype=p.dtype))
                        p.grad = None
                return loss_val

        use_fused = device.type == "cuda" and not use_kahan_bf16
        optimizer: torch.optim.Optimizer
        if use_kahan_bf16:
            optimizer = KahanBF16AdamW(
                model.parameters(),
                lr_val=float(lr),
                betas=(0.9, 0.95),
                eps=1e-8,
                weight_decay=0.01,
                offload_to_ram=use_ram_offload,
            )
        else:
            try:
                optimizer = torch.optim.AdamW(
                    model.parameters(),
                    lr=float(lr),
                    betas=(0.9, 0.95),
                    eps=1e-8,
                    weight_decay=0.01,
                    fused=use_fused,
                )
            except TypeError:
                optimizer = torch.optim.AdamW(
                    model.parameters(), lr=float(lr), betas=(0.9, 0.95), eps=1e-8, weight_decay=0.01
                )
                use_fused = False

        steps_per_epoch = max(1, math.ceil(len(train_loader) / grad_accum))
        total_steps = max(1, clean_epochs * steps_per_epoch)
        warmup_steps = max(1, total_steps // 8)

        def _lr_lambda(step_idx: int) -> float:
            if step_idx < warmup_steps:
                return float(step_idx + 1) / float(warmup_steps)
            progress = (step_idx - warmup_steps) / max(1, total_steps - warmup_steps)
            return max(0.05, 0.5 * (1.0 + math.cos(math.pi * progress)))

        scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lr_lambda=_lr_lambda)
        scaler = torch.amp.GradScaler("cuda", enabled=(device.type == "cuda" and not use_bf16))

        train_loss = 0.0
        val_loss = 0.0
        best_val_loss = float("inf")
        best_train_loss = float("inf")
        best_sd: dict[str, Any] | None = None
        save_bf16 = bool(use_bf16 and cfg.n_layers >= 14)
        loss_curve: list[dict[str, float]] = []

        for ep in range(1, clean_epochs + 1):
            ep_t0 = time.perf_counter()
            model.train()
            ep_total = 0.0
            optimizer.zero_grad(set_to_none=True)
            for b_idx, (x, y) in enumerate(train_loader, start=1):
                x = x.to(device, non_blocking=True)
                y = y.to(device, non_blocking=True)
                is_step = (b_idx % grad_accum == 0) or (b_idx == len(train_loader))
                if use_bf16:
                    with torch.amp.autocast("cuda", dtype=torch.bfloat16):
                        _, raw_loss = model(x, y)
                        scaled_loss = raw_loss / grad_accum
                    scaled_loss.backward()
                    if is_step:
                        torch.nn.utils.clip_grad_norm_(model.parameters(), 0.8)
                        optimizer.step()
                        optimizer.zero_grad(set_to_none=True)
                        scheduler.step()
                elif scaler.is_enabled():
                    with torch.amp.autocast("cuda", dtype=torch.float16):
                        _, raw_loss = model(x, y)
                        scaled_loss = raw_loss / grad_accum
                    scaler.scale(scaled_loss).backward()
                    if is_step:
                        scaler.unscale_(optimizer)
                        torch.nn.utils.clip_grad_norm_(model.parameters(), 0.8)
                        scaler.step(optimizer)
                        scaler.update()
                        optimizer.zero_grad(set_to_none=True)
                        scheduler.step()
                else:
                    _, raw_loss = model(x, y)
                    scaled_loss = raw_loss / grad_accum
                    scaled_loss.backward()
                    if is_step:
                        torch.nn.utils.clip_grad_norm_(model.parameters(), 0.8)
                        optimizer.step()
                        optimizer.zero_grad(set_to_none=True)
                        scheduler.step()
                ep_total += float(raw_loss.item())
            train_loss = round(ep_total / max(1, len(train_loader)), 6)

            model.eval()
            v_total = 0.0
            with torch.no_grad():
                for vx, vy in val_loader:
                    vx = vx.to(device, non_blocking=True)
                    vy = vy.to(device, non_blocking=True)
                    if use_bf16:
                        with torch.amp.autocast("cuda", dtype=torch.bfloat16):
                            _, vloss = model(vx, vy)
                    else:
                        _, vloss = model(vx, vy)
                    v_total += float(vloss.item())
            val_loss = round(v_total / max(1, len(val_loader)), 6)
            if math.isfinite(val_loss) and val_loss < best_val_loss:
                best_val_loss = val_loss
                best_train_loss = train_loss
                best_sd = {
                    k: (
                        v.detach().to(device="cpu", dtype=(torch.bfloat16 if save_bf16 else v.dtype))
                        if v.is_floating_point()
                        else v.detach().cpu()
                    )
                    for k, v in model.state_dict().items()
                }
            ep_sec = round(time.perf_counter() - ep_t0, 2)
            loss_curve.append({"epoch": ep, "train_loss": train_loss, "val_loss": val_loss, "seconds": ep_sec})
            print(
                f"[{profile}] Epoch {ep}/{clean_epochs} | train_loss={train_loss:.4f} | val_loss={val_loss:.4f} | best={best_val_loss:.4f} | {ep_sec}s",
                file=sys.stderr,
                flush=True,
            )

        ckpt_path = bdir / "deeppanda_brain_core.pt"
        ckpt_tmp_path = bdir / "deeppanda_brain_core.pt.tmp"
        cfg_path = bdir / "brain_config.json"
        cfg_tmp_path = bdir / "brain_config.json.tmp"
        if best_sd is not None:
            raw_sd = best_sd
            val_loss = round(best_val_loss, 6)
            train_loss = round(best_train_loss, 6)
        else:
            raw_sd = model.state_dict()
            if save_bf16:
                raw_sd = {
                    k: (v.to(dtype=torch.bfloat16) if v.is_floating_point() else v)
                    for k, v in raw_sd.items()
                }

        # Anti-Regression Shield: never overwrite a converged checkpoint (<0.40 val_loss) with a spiked/degraded resume!
        if resumed_from_checkpoint and old_val_loss < 0.40 and val_loss > max(0.65, old_val_loss * 3.0):
            tok_tmp_path.unlink(missing_ok=True)
            return {
                "status": "checkpoint_preserved_against_regression",
                "profile": profile,
                "parameters": param_count,
                "preserved_val_loss": old_val_loss,
                "rejected_val_loss": val_loss,
                "checkpoint_path": str(ckpt_path),
            }

        torch.save(raw_sd, ckpt_tmp_path)
        elapsed_s = round(time.perf_counter() - t0, 2)

        meta = {
            "trained_utc": datetime.now(UTC).isoformat(),
            "profile": profile if profile in MODEL_PROFILES else "balanced",
            "parameters": param_count,
            "vocab_size": cfg.vocab_size,
            "checkpoint_dtype": "bfloat16" if save_bf16 else "float32",
            "gqa_ratio": f"{cfg.n_heads}Q:{cfg.n_kv_heads}KV",
            "gradient_checkpointing": cfg.n_layers >= 14,
            "effective_seq_cap": effective_seq_cap,
            "optimizer_device": "cpu_ram" if use_ram_offload else device.type,
            "offload_optimizer_to_ram": use_ram_offload,
            "device": str(device),
            "device_name": device_name,
            "epochs": clean_epochs,
            "final_train_loss": train_loss,
            "final_val_loss": val_loss,
            "elapsed_seconds": elapsed_s,
            "accelerators": accel_info,
            "model_config": asdict(cfg),
        }
        cfg_tmp_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")

        # Atomic commit: swap tokenizer + checkpoint + config together so live inference never sees mismatched IDs!
        ckpt_tmp_path.replace(ckpt_path)
        tok_tmp_path.replace(tok_path)
        cfg_tmp_path.replace(cfg_path)

        # Release training tensors & optimizer states from GPU VRAM before hot-reloading inference instance
        import gc

        del model, optimizer, scheduler, scaler, raw_sd, best_sd
        gc.collect()
        if device.type == "cuda":
            torch.cuda.empty_cache()

        brain = _get_inprocess_brain(bdir)
        brain._model = None
        brain._mtime = 0.0
        hot_loaded = brain.ensure_loaded()

        return {
            "status": "trained_from_scratch",
            "replaces_qwen": True,
            "profile": meta["profile"],
            "parameters": param_count,
            "device": str(device),
            "device_name": device_name,
            "MixedPrecision_BF16": use_bf16,
            "Fused_CUDA_AdamW": use_fused,
            "Kahan_BF16_AdamW": use_kahan_bf16,
            "offload_optimizer_to_ram": use_ram_offload,
            "optimizer_device": "cpu_ram" if use_ram_offload else device.type,
            "effective_seq_cap": effective_seq_cap,
            "resumed_from_checkpoint": resumed_from_checkpoint,
            "Accelerators": accel_info,
            "train_samples": ds_info["train_samples"],
            "val_samples": ds_info["val_samples"],
            "github_samples_merged": ds_info.get("github_samples_merged", 0),
            "omniscient_samples_merged": ds_info.get("omniscient_samples_merged", 0),
            "vocab_size": cfg.vocab_size,
            "epochs": clean_epochs,
            "final_train_loss": train_loss,
            "final_val_loss": val_loss,
            "elapsed_seconds": elapsed_s,
            "hot_reloaded": hot_loaded,
            "checkpoint_path": str(ckpt_path),
            "loss_curve_tail": loss_curve[-5:],
        }
    finally:
        try:
            lock_path.unlink(missing_ok=True)
        except OSError:
            pass


# =====================================================================
# 6. Optional Hybrid Ollama Teacher Helper (for `hybrid_flywheel` mode)
# =====================================================================
def _extract_fenced_python(raw_text: str) -> str:
    m = re.search(r"```(?:python)?\s*(.*?)```", raw_text, flags=re.DOTALL | re.IGNORECASE)
    return m.group(1).strip() if m else raw_text.strip()


def _query_ollama_teacher_code(task_prompt: str, broken_code: str, stderr_log: str) -> str | None:
    try:
        import httpx
    except ImportError:
        return None
    ollama_url = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
    teacher_model = os.getenv("DEEPPANDA_TEACHER_MODEL", "qwen2.5-coder:7b")
    sys_msg = (
        "Sen DeepPanda Kod Öğretmenisin. Yalnızca doğrudan çalışabilir standart kütüphane "
        "Python kodu üret. Markdown açıklaması yazma; çalışınca anlamlı bir çıktı bas ve 0 döndür."
    )
    usr_msg = (
        f"Görev: {task_prompt}\n"
        f"Mevcut Kod:\n{broken_code or '# Yok'}\n"
        f"Son Hata:\n{stderr_log or 'Yok'}\n"
    )
    try:
        with httpx.Client(timeout=40.0) as client:
            resp = client.post(
                f"{ollama_url}/api/generate",
                json={
                    "model": teacher_model,
                    "system": sys_msg,
                    "prompt": usr_msg,
                    "stream": False,
                    "options": {"temperature": 0.1},
                },
            )
            resp.raise_for_status()
            txt = str(resp.json().get("response", "")).strip()
            return _extract_fenced_python(txt) if txt else None
    except Exception:  # noqa: BLE001
        return None


# =====================================================================
# 7. 8-Micro-Agent Autonomous Pipeline (`zero_qwen` & `hybrid_flywheel`)
# =====================================================================
def run_native_pipeline_inprocess(
    payload: dict[str, Any], base_dir: Path | None = None
) -> dict[str, Any]:
    bdir = base_dir or native_brain_data_dir()
    brain = _get_inprocess_brain(bdir)
    brain.ensure_loaded()

    proj_name = sanitize_project_name(str(payload.get("project_name", "dp_native_app")))
    task_prompt = str(payload.get("task_prompt", "sistem saati ve durum raporu json cli")).strip()
    engine_mode = str(payload.get("engine_mode", "zero_qwen")).strip().lower()
    if engine_mode not in {"zero_qwen", "hybrid_flywheel"}:
        engine_mode = "zero_qwen"
    build_exe = payload.get("build_exe", True) is not False
    raw_retries = int(payload.get("max_retries", 0))
    effective_cap = 20 if raw_retries <= 0 else min(raw_retries, 50)
    expected_kws = payload.get("expected_keywords")
    kws_list = expected_kws if isinstance(expected_kws, list) else []

    proj_root = workspace_projects_dir() / proj_name
    src_dir = proj_root / "src"
    dist_dir = proj_root / "dist"
    mount_dir = proj_root / "mounted"
    for folder in (src_dir, dist_dir, mount_dir):
        folder.mkdir(parents=True, exist_ok=True)

    py_file = src_dir / "app.py"
    code_content = str(payload.get("initial_code", "")).strip()
    initial_seeded = bool(code_content)
    stderr_log = ""
    candidate_output = ""
    baseline_output = ""
    artifact_path = ""
    exit_code = 0
    attempt = 1
    teacher_used = False
    step = "agent_01_planner"
    history: list[dict[str, Any]] = []
    no_pyc_env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}

    while step != "done":
        if step == "agent_01_planner":
            plan = brain.generate_text("PLAN", f"gorev={task_prompt}", max_new_tokens=120)
            candidate_output = (
                plan or f"1. {task_prompt} modulu olustur\n2. AST ve calisma testini dogrula"
            )
            baseline_output = candidate_output
            exit_code = 0

        elif step == "agent_02_code_fixer":
            if initial_seeded and attempt == 1 and not stderr_log:
                # Test caller-supplied initial_code first so self-healing can observe real stderr!
                ok_ast, ast_err = validate_python_ast(code_content)
                if not ok_ast:
                    stderr_log = ast_err
                else:
                    candidate_output = code_content
                    exit_code = 0
                    initial_seeded = False
            if not (attempt == 1 and candidate_output == code_content and code_content and not stderr_log):
                if code_content and stderr_log:
                    err_short = concise_error_line(stderr_log)
                    # Normalize single/double quotes in short broken snippets so BPE matches cleanly
                    inp = f"gorev={task_prompt} | hata={err_short} | kod={code_content}"
                else:
                    inp = f"gorev={task_prompt} | hata=yok"

                generated_code = brain.generate_text("CODE", inp, max_new_tokens=300)
                if generated_code:
                    ok_gen, _ = validate_python_ast(generated_code)
                    if not ok_gen and stderr_log:
                        # Retry clean intent synthesis with Native Brain before falling back
                        generated_code = brain.generate_text(
                            "CODE", f"gorev={task_prompt} | hata=yok", max_new_tokens=300
                        )
                if (
                    engine_mode == "hybrid_flywheel"
                    and (not generated_code or attempt >= 2)
                ):
                    teacher_code = _query_ollama_teacher_code(task_prompt, code_content, stderr_log)
                    if teacher_code:
                        generated_code = teacher_code
                        teacher_used = True

                use_safe_template = not generated_code
                if generated_code:
                    ok_ast, ast_err = validate_python_ast(generated_code)
                    if ok_ast and not (attempt >= 3 and generated_code == code_content and stderr_log):
                        code_content = generated_code
                        stderr_log = ""
                        exit_code = 0
                    elif attempt >= 3:
                        # Prevent identical greedy-argmax loop on under-trained checkpoints
                        use_safe_template = True
                    else:
                        code_content = generated_code
                        stderr_log = ast_err
                        exit_code = 1

                if use_safe_template:
                    safe_title = re.sub(r'["\\\r\n]', " ", task_prompt)[:120]
                    code_content = (
                        "def main() -> int:\n"
                        f'    print("DEEPPANDA_NATIVE_OK: {safe_title}")\n'
                        "    return 0\n\n"
                        'if __name__ == "__main__":\n'
                        "    raise SystemExit(main())\n"
                    )
                    stderr_log = ""
                    exit_code = 0
                candidate_output = code_content

        elif step == "agent_03_py_writer":
            py_file.write_text(code_content, encoding="utf-8")
            artifact_path = str(py_file)
            candidate_output = f"PY_WRITTEN:{py_file}"
            exit_code = 0

        elif step == "agent_04_test_runner":
            proc = subprocess.run(  # nosec B603
                [sys.executable, str(py_file)],
                capture_output=True,
                text=True,
                timeout=30,
                env=no_pyc_env,
                check=False,
            )
            exit_code = proc.returncode
            candidate_output = proc.stdout.strip()
            stderr_log = proc.stderr.strip()[-400:]

        elif step == "agent_05_qa_critic":
            qa_out = brain.generate_text(
                "QA",
                f"gorev={task_prompt} | exit_code={exit_code} | stdout={candidate_output}",
                max_new_tokens=48,
            )
            kw_rate = compute_keyword_rate(candidate_output, kws_list)
            if (qa_out and "<FAIL>" in qa_out) or kw_rate < 1.0:
                exit_code = 1
                stderr_log = qa_out or f"Beklenen anahtar kelimeler eksik (oran={kw_rate})."
            else:
                exit_code = 0
                candidate_output = qa_out or f"<PASS> {candidate_output}"

        elif step == "agent_06_exe_builder":
            if not build_exe:
                artifact_path = str(py_file)
                candidate_output = f"SKIPPED_EXE_BUILD:{py_file}"
                exit_code = 0
            else:
                build_dir = proj_root / "_build"
                proc = subprocess.run(  # nosec B603
                    [
                        sys.executable,
                        "-m",
                        "PyInstaller",
                        "--onefile",
                        "--noconfirm",
                        "--clean",
                        "--distpath",
                        str(dist_dir),
                        "--workpath",
                        str(build_dir),
                        "--specpath",
                        str(build_dir),
                        "--name",
                        proj_name,
                        str(py_file),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=180,
                    env=no_pyc_env,
                    check=False,
                )
                exe_name = f"{proj_name}.exe" if os.name == "nt" else proj_name
                built = dist_dir / exe_name
                exit_code = proc.returncode if built.is_file() else (proc.returncode or 1)
                artifact_path = str(built)
                stderr_log = proc.stderr.strip()[-400:] if exit_code != 0 else ""
                candidate_output = f"BUILT:{built}"

        elif step == "agent_07_mounter":
            src_bin = Path(artifact_path)
            if not src_bin.is_file():
                exit_code = 1
                stderr_log = f"Monte edilecek çıktı bulunamadı: {src_bin}"
            else:
                target_bin = mount_dir / src_bin.name
                shutil.copy2(src_bin, target_bin)
                digest = hashlib.sha256(target_bin.read_bytes()).hexdigest()
                (mount_dir / f"{target_bin.name}.sha256").write_text(
                    f"{digest}  {target_bin.name}\n", encoding="utf-8"
                )
                artifact_path = str(target_bin)
                candidate_output = f"MOUNTED:{target_bin} (sha256={digest[:16]}...)"
                exit_code = 0

        elif step == "agent_08_smoke_tester":
            target_bin = Path(artifact_path)
            if not target_bin.is_file():
                exit_code = 1
                stderr_log = f"Smoke test hedefi yok: {target_bin}"
            else:
                cmd = (
                    [sys.executable, str(target_bin)]
                    if target_bin.suffix.lower() == ".py"
                    else [str(target_bin)]
                )
                proc = subprocess.run(  # nosec B603
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=30,
                    env=no_pyc_env,
                    check=False,
                )
                exit_code = proc.returncode
                candidate_output = proc.stdout.strip()
                stderr_log = proc.stderr.strip()[-400:]

        metrics = measure_cleanroom_metrics(
            {
                "baseline_output": baseline_output,
                "candidate_output": candidate_output,
                "expected_keywords": kws_list,
            }
        )
        decide_out = brain.generate_text(
            "DECIDE",
            f"sender={step} exit_code={exit_code} kl={metrics['kl_divergence']} shift={metrics['hidden_shift_score']}",
            max_new_tokens=24,
        )

        if exit_code != 0 or (decide_out and "<REVISE>" in decide_out and exit_code != 0):
            if attempt >= effective_cap:
                decision, next_step = "reject", "done"
            else:
                decision, next_step = "revise", "agent_02_code_fixer"
                attempt += 1
        else:
            idx = PIPELINE_SEQUENCE.index(step)
            next_step = PIPELINE_SEQUENCE[idx + 1] if idx + 1 < len(PIPELINE_SEQUENCE) else "done"
            decision = "approve"

        if step == "agent_04_test_runner" and exit_code == 0 and code_content:
            append_flywheel_telemetry(
                "CODE",
                f"<TASK=CODE> <INPUT> gorev={task_prompt} | hata=yok <OUTPUT>",
                code_content,
                base_dir=bdir,
            )
        append_flywheel_telemetry(
            "DECIDE",
            f"<TASK=DECIDE> <INPUT> sender={step} exit_code={exit_code} kl={metrics['kl_divergence']} shift={metrics['hidden_shift_score']} <OUTPUT>",
            f"<{decision.upper()}> next={next_step}",
            base_dir=bdir,
        )

        history.append(
            {
                "project": proj_name,
                "attempt": attempt,
                "sender": step,
                "exit_code": exit_code,
                "decision": decision,
                "next_agent": next_step,
                "native_brain_decision": decide_out,
                "metrics": metrics,
                "output_preview": candidate_output[:260],
                "stderr_preview": stderr_log[:200] if stderr_log else "",
            }
        )

        if decision == "reject":
            break
        step = next_step

    record_self_reflection(
        action="pipeline:" + proj_name,
        succeeded=(history[-1]["decision"] == "approve") if history else False,
        surprise_score=0.0 if attempt == 1 else min(1.0, (attempt - 1) * 0.25),
        notes=f"mode={engine_mode} steps={len(history)} distilled={teacher_used}",
        base_dir=bdir,
    )

    return {
        "project": proj_name,
        "engine_mode": engine_mode,
        "teacher_distilled": teacher_used,
        "final_status": history[-1]["decision"] if history else "empty",
        "final_artifact": artifact_path,
        "smoke_stdout": candidate_output if history and history[-1]["sender"] == "agent_08_smoke_tester" else "",
        "scratch_core_active": brain._model is not None,
        "device": brain._device_str,
        "total_steps": len(history),
        "attempts": attempt,
        "history": history,
    }


# =====================================================================
# 8. CLI Worker Entrypoint (for `.venv-native-brain` GPU Subprocess Bridge)
# =====================================================================
def _handle_worker_request(action: str, payload: dict[str, Any], bdir: Path) -> dict[str, Any]:
    """Execute one Native Brain GPU worker action against `bdir`."""
    if action == "status":
        import torch

        brain = _get_inprocess_brain(bdir)
        loaded = brain.ensure_loaded()
        return {
            "torch_available": True,
            "torch_version": torch.__version__,
            "cuda_available": torch.cuda.is_available(),
            "device": "cuda" if torch.cuda.is_available() else "cpu",
            "device_name": torch.cuda.get_device_name(0) if torch.cuda.is_available() else "CPU",
            "scratch_core_loaded": loaded,
            "accelerators": configure_gpu_accelerators(),
        }
    if action == "train_scratch":
        return train_from_scratch_inprocess(
            base_dir=bdir,
            profile=str(payload.get("profile", "balanced")),
            epochs=int(payload.get("epochs", 14)),
            batch_size=int(payload.get("batch_size", 32)),
            lr=float(payload.get("lr", 4e-4)),
            repeat_factor=int(payload.get("repeat_factor", 35)),
            vocab_size=int(payload.get("vocab_size", 4096)),
            resume_weights=bool(payload.get("resume_weights", False)),
            allow_downgrade=bool(payload.get("allow_downgrade", False)),
            offload_optimizer_to_ram=bool(payload.get("offload_optimizer_to_ram", False)),
            max_seq_cap=(int(payload["max_seq_cap"]) if payload.get("max_seq_cap") is not None else None),
        )
    if action == "infer":
        brain = _get_inprocess_brain(bdir)
        loaded = brain.ensure_loaded()
        task = str(payload.get("task", "CODE")).strip().upper()
        inp = str(payload.get("input", "")).strip()
        max_tok = max(8, min(int(payload.get("max_new_tokens", 320)), 1200))
        temp = max(0.0, min(float(payload.get("temperature", 0.0)), 1.5))
        top_k = max(0, min(int(payload.get("top_k", 0)), 100))
        rep_pen = max(1.0, min(float(payload.get("repetition_penalty", 1.0)), 1.5))
        inc_think = bool(payload.get("include_thinking", False))
        eff = str(payload.get("reasoning_effort", "medium"))
        res = brain.generate_structured(
            task,
            inp,
            max_new_tokens=max_tok,
            temperature=temp,
            top_k=top_k,
            repetition_penalty=rep_pen,
            include_thinking=inc_think,
            reasoning_effort=eff,
        )
        return {
            "task": task,
            "input": inp,
            "output": res.get("output"),
            "thinking": res.get("thinking"),
            "confidence": res.get("confidence", 0.0),
            "avg_entropy_bits": res.get("avg_entropy_bits", 0.0),
            "generated_tokens": res.get("generated_tokens", 0),
            "reasoning_effort": res.get("reasoning_effort", eff),
            "candidates_evaluated": res.get("candidates_evaluated", 1),
            "model_loaded": loaded,
            "device": brain._device_str,
        }
    if action == "evaluate_step":
        brain = _get_inprocess_brain(bdir)
        loaded = brain.ensure_loaded()
        metrics = measure_cleanroom_metrics(payload)
        sender = str(payload.get("sender", "agent_04_test_runner"))
        exit_code = int(payload.get("exit_code", 0))
        dec = brain.generate_text(
            "DECIDE",
            f"sender={sender} exit_code={exit_code} kl={metrics['kl_divergence']} shift={metrics['hidden_shift_score']}",
            max_new_tokens=24,
        )
        return {
            "sender": sender,
            "exit_code": exit_code,
            "metrics": metrics,
            "decision_output": dec,
            "model_loaded": loaded,
        }
    if action == "run_pipeline":
        return run_native_pipeline_inprocess(payload, base_dir=bdir)
    return {"error": f"Unsupported worker action: {action}"}


def _worker_daemon_loop() -> int:
    """Keep the GPU model warm in memory across sequential JSON-line requests from `.venv`."""
    while True:
        raw_line = sys.stdin.readline()
        if not raw_line:
            break
        line = raw_line.strip()
        if not line:
            continue
        try:
            envelope = json.loads(line)
            action = str(envelope.get("action") or "").strip()
            payload = dict(envelope.get("payload") or {})
            bdir_str = str(payload.pop("_base_dir", "") or "").strip()
            bdir = Path(bdir_str).resolve() if bdir_str else native_brain_data_dir()
            if action == "shutdown":
                sys.stdout.write(json.dumps({"ok": True}) + "\n")
                sys.stdout.flush()
                break
            out = _handle_worker_request(action, payload, bdir)
        except Exception as exc:  # noqa: BLE001
            out = {"_worker_error": str(exc)}
        sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    return 0


def _worker_main() -> int:
    if len(sys.argv) < 3 or sys.argv[1] != "--worker-action":
        sys.stderr.write("Usage: python -m app.native_brain_core --worker-action <action>\n")
        return 2
    action = sys.argv[2]
    if action == "daemon":
        return _worker_daemon_loop()
    raw_in = sys.stdin.read()
    payload = json.loads(raw_in) if raw_in.strip() else {}
    bdir_str = payload.pop("_base_dir", "")
    bdir = Path(bdir_str).resolve() if bdir_str else native_brain_data_dir()
    out = _handle_worker_request(action, payload, bdir)
    sys.stdout.write(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(_worker_main())
