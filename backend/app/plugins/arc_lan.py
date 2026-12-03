"""Deterministic ARC-AGI Symbolic Grid Solver & Signed Chunked LAN Bundle Protocol."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import tempfile
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any, ClassVar

from app.data_paths import resolve_ai_data_dir
from app.plugins.contracts import PluginManifest
from app.plugins.worker_lifecycle import run_thread

logger = logging.getLogger(__name__)

Grid = list[list[int]]
GridOp = Callable[[Grid], Grid]


class ArcLanApprovalRequired(Exception):
    pass


class LanBundleIntegrityError(Exception):
    pass


def validate_arc_grid(grid: Any, *, max_dim: int = 64) -> Grid:
    if not isinstance(grid, list) or not (1 <= len(grid) <= max_dim):
        raise ValueError(f"ARC matrisi 1..{max_dim} satır içermelidir.")
    first = grid[0]
    if not isinstance(first, list) or not (1 <= len(first) <= max_dim):
        raise ValueError(f"ARC matrisi 1..{max_dim} sütun içermelidir.")
    w = len(first)
    out: Grid = []
    for r in grid:
        if not isinstance(r, list) or len(r) != w:
            raise ValueError("ARC matrisi dikdörtgen (eşit sütunlu) olmalıdır.")
        row_vals: list[int] = []
        for cell in r:
            if isinstance(cell, bool) or not isinstance(cell, int) or not 0 <= cell <= 9:
                raise ValueError("ARC hücre değerleri 0..9 arası tam sayı olmalıdır.")
            row_vals.append(cell)
        out.append(row_vals)
    return out


def _bg_color(grid: Grid) -> int:
    counts: dict[int, int] = {}
    for row in grid:
        for val in row:
            counts[val] = counts.get(val, 0) + 1
    return max(counts, key=lambda k: (counts[k], -k))


def find_connected_components(grid: Grid, *, diagonal: bool = False) -> list[dict[str, Any]]:
    bg = _bg_color(grid)
    remaining = {(r, c) for r, row in enumerate(grid) for c, val in enumerate(row) if val != bg}
    components: list[dict[str, Any]] = []
    while remaining:
        start = min(remaining)
        remaining.remove(start)
        cells = [start]
        stack = [start]
        while stack:
            r, c = stack.pop()
            neighbors = [(r - 1, c), (r + 1, c), (r, c - 1), (r, c + 1)]
            if diagonal:
                neighbors.extend([(r - 1, c - 1), (r - 1, c + 1), (r + 1, c - 1), (r + 1, c + 1)])
            for nb in neighbors:
                if nb in remaining:
                    remaining.remove(nb)
                    cells.append(nb)
                    stack.append(nb)
        rs = [p[0] for p in cells]
        cs = [p[1] for p in cells]
        components.append({
            "color": grid[start[0]][start[1]],
            "size": len(cells),
            "bbox": [min(rs), min(cs), max(rs), max(cs)],
            "cells": sorted(cells),
        })
    components.sort(key=lambda item: (-item["size"], item["bbox"]))
    return components


def op_identity(g: Grid) -> Grid:
    return [r[:] for r in g]


def op_rotate90(g: Grid) -> Grid:
    return [list(r) for r in zip(*g[::-1], strict=True)]


def op_rotate180(g: Grid) -> Grid:
    return op_rotate90(op_rotate90(g))


def op_rotate270(g: Grid) -> Grid:
    return op_rotate90(op_rotate180(g))


def op_flip_horizontal(g: Grid) -> Grid:
    return [r[::-1] for r in g]


def op_flip_vertical(g: Grid) -> Grid:
    return [r[:] for r in g[::-1]]


def op_transpose(g: Grid) -> Grid:
    return [list(r) for r in zip(*g, strict=True)]


def op_crop_foreground(g: Grid) -> Grid:
    bg = _bg_color(g)
    pts = [(r, c) for r, row in enumerate(g) for c, v in enumerate(row) if v != bg]
    if not pts:
        return op_identity(g)
    r0, r1 = min(p[0] for p in pts), max(p[0] for p in pts)
    c0, c1 = min(p[1] for p in pts), max(p[1] for p in pts)
    return [row[c0 : c1 + 1] for row in g[r0 : r1 + 1]]


def op_keep_largest_object(g: Grid) -> Grid:
    comps = find_connected_components(g)
    if not comps:
        return op_identity(g)
    bg = _bg_color(g)
    keep = {tuple(pt) for pt in comps[0]["cells"]}
    return [[g[r][c] if (r, c) in keep else bg for c in range(len(g[0]))] for r in range(len(g))]


def op_keep_smallest_object(g: Grid) -> Grid:
    comps = find_connected_components(g)
    if not comps:
        return op_identity(g)
    bg = _bg_color(g)
    keep = {tuple(pt) for pt in comps[-1]["cells"]}
    return [[g[r][c] if (r, c) in keep else bg for c in range(len(g[0]))] for r in range(len(g))]


def op_scale_2x(g: Grid) -> Grid:
    if len(g) > 30 or len(g[0]) > 30:
        return op_identity(g)
    out: Grid = []
    for row in g:
        expanded = [v for v in row for _ in (0, 1)]
        out.append(expanded[:])
        out.append(expanded[:])
    return out


def op_tile_2x2(g: Grid) -> Grid:
    if len(g) > 30 or len(g[0]) > 30:
        return op_identity(g)
    top = [r + r for r in g]
    return top + [r[:] for r in top]


def op_gravity_down(g: Grid) -> Grid:
    bg = _bg_color(g)
    h, w = len(g), len(g[0])
    out = [[bg] * w for _ in range(h)]
    for c in range(w):
        col_vals = [g[r][c] for r in range(h) if g[r][c] != bg]
        start_r = h - len(col_vals)
        for idx, val in enumerate(col_vals):
            out[start_r + idx][c] = val
    return out


ARC_PRIMITIVES: dict[str, GridOp] = {
    "identity": op_identity,
    "rotate90": op_rotate90,
    "rotate180": op_rotate180,
    "rotate270": op_rotate270,
    "flip_horizontal": op_flip_horizontal,
    "flip_vertical": op_flip_vertical,
    "transpose": op_transpose,
    "crop_foreground": op_crop_foreground,
    "keep_largest_object": op_keep_largest_object,
    "keep_smallest_object": op_keep_smallest_object,
    "scale_2x": op_scale_2x,
    "tile_2x2": op_tile_2x2,
    "gravity_down": op_gravity_down,
}


def _infer_color_map(pairs: list[tuple[Grid, Grid]]) -> dict[int, int] | None:
    mapping: dict[int, int] = {}
    for src, dst in pairs:
        if len(src) != len(dst) or len(src[0]) != len(dst[0]):
            return None
        for sr, dr in zip(src, dst, strict=True):
            for sv, dv in zip(sr, dr, strict=True):
                if sv in mapping and mapping[sv] != dv:
                    return None
                mapping[sv] = dv
    return mapping


class ArcLanPlugin:
    """ARC-AGI deterministic symbolic program synthesizer and HMAC/TLS-pinned LAN bundle engine."""

    manifest = PluginManifest(
        plugin_id="arc_lan",
        display_name="ARC-AGI Sembolik Çözücü & LAN Kapsül Aktarımı",
        description=(
            "Bağlı bileşen, simetri, ölçekleme, yerçekimi ve renk eşleme kurallarıyla deterministik "
            "ARC-AGI görsel matris çözücüsü ve TLS parmak izi + HMAC doğrulamalı parçalı LAN paket protokolü."
        ),
        actions=(
            "arc_primitives",
            "arc_analyze_grid",
            "arc_transform",
            "arc_solve",
            "lan_pack_bundle",
            "lan_verify_and_unpack",
        ),
    )

    max_bundle_bytes: ClassVar[int] = 10_000_000

    def __init__(self, bundles_dir: str | Path | None = None) -> None:
        data_root = resolve_ai_data_dir()
        self.bundles_dir = Path(bundles_dir or (data_root / "lan_bundles")).expanduser().resolve()

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        handlers = {
            "arc_primitives": self._arc_primitives,
            "arc_analyze_grid": partial(self._arc_analyze_grid, payload),
            "arc_transform": partial(self._arc_transform, payload),
            "arc_solve": partial(self._arc_solve, payload),
            "lan_pack_bundle": partial(self._lan_pack_bundle, payload),
            "lan_verify_and_unpack": partial(self._lan_verify_and_unpack, payload),
        }
        handler = handlers.get(action)
        if handler is None:
            raise ValueError(f"Unsupported arc_lan action: {action}")
        return await run_thread(handler, logger)

    @staticmethod
    def _arc_primitives() -> dict[str, Any]:
        return {"primitives": list(ARC_PRIMITIVES), "count": len(ARC_PRIMITIVES)}

    @staticmethod
    def _arc_analyze_grid(payload: dict[str, Any]) -> dict[str, Any]:
        g = validate_arc_grid(payload.get("grid"))
        comps = find_connected_components(g, diagonal=bool(payload.get("diagonal", False)))
        palette = sorted({v for row in g for v in row})
        return {
            "height": len(g),
            "width": len(g[0]),
            "background_color": _bg_color(g),
            "palette": palette,
            "component_count": len(comps),
            "components": comps[:30],
        }

    @staticmethod
    def _arc_transform(payload: dict[str, Any]) -> dict[str, Any]:
        g = validate_arc_grid(payload.get("grid"))
        op_name = str(payload.get("operation") or "").strip()
        if op_name not in ARC_PRIMITIVES:
            raise ValueError(f"Bilinmeyen ARC dönüşümü: {op_name}. Seçenekler: {', '.join(ARC_PRIMITIVES)}")
        out = ARC_PRIMITIVES[op_name](g)
        return {"operation": op_name, "output_grid": out, "shape": [len(out), len(out[0])]}

    @staticmethod
    def _arc_solve(payload: dict[str, Any]) -> dict[str, Any]:
        raw_train = payload.get("train")
        if not isinstance(raw_train, list) or not 1 <= len(raw_train) <= 12:
            raise ValueError("train 1 ile 12 arası {input, output} çifti içermelidir.")
        pairs: list[tuple[Grid, Grid]] = []
        for item in raw_train:
            if not isinstance(item, dict):
                raise TypeError("Her train öğesi {input, output} nesnesi olmalıdır.")
            pairs.append((validate_arc_grid(item.get("input")), validate_arc_grid(item.get("output"))))

        raw_test = payload.get("test_input")
        test_grid = validate_arc_grid(raw_test) if raw_test is not None else pairs[0][0]

        # 1) Single primitive search
        for name, fn in ARC_PRIMITIVES.items():
            if all(fn(src) == dst for src, dst in pairs):
                return {
                    "solved": True,
                    "synthesized_program": [name],
                    "predicted_output": fn(test_grid),
                    "candidates_evaluated": len(ARC_PRIMITIVES),
                }

        # 2) Direct color-map inference
        cmap = _infer_color_map(pairs)
        if cmap is not None:
            pred = [[cmap.get(v, v) for v in row] for row in test_grid]
            return {
                "solved": True,
                "synthesized_program": [f"color_map({cmap})"],
                "predicted_output": pred,
                "candidates_evaluated": len(ARC_PRIMITIVES) + 1,
            }

        # 3) 2-step DSL composition search (op1 -> op2, plus op1 -> color_map)
        evaluated = len(ARC_PRIMITIVES) + 1
        for n1, f1 in ARC_PRIMITIVES.items():
            if n1 == "identity":
                continue
            step1_grids = [f1(src) for src, _ in pairs]
            for n2, f2 in ARC_PRIMITIVES.items():
                if n2 == "identity":
                    continue
                evaluated += 1
                if all(f2(mid) == dst for mid, (_, dst) in zip(step1_grids, pairs, strict=True)):
                    return {
                        "solved": True,
                        "synthesized_program": [n1, n2],
                        "predicted_output": f2(f1(test_grid)),
                        "candidates_evaluated": evaluated,
                    }
            cmap2 = _infer_color_map(list(zip(step1_grids, [dst for _, dst in pairs], strict=True)))
            if cmap2 is not None:
                mid_test = f1(test_grid)
                return {
                    "solved": True,
                    "synthesized_program": [n1, f"color_map({cmap2})"],
                    "predicted_output": [[cmap2.get(v, v) for v in row] for row in mid_test],
                    "candidates_evaluated": evaluated + 1,
                }

        return {
            "solved": False,
            "synthesized_program": [],
            "predicted_output": op_identity(test_grid),
            "candidates_evaluated": evaluated,
            "detail": "Verilen eğitim çiftlerini tam sağlayan deterministik 1-2 adımlı DSL programı bulunamadı.",
        }

    def _lan_pack_bundle(self, payload: dict[str, Any]) -> dict[str, Any]:
        filename = re.sub(r"[^A-Za-z0-9._-]+", "_", str(payload.get("filename") or "capsule.json").strip())[:120]
        if not filename or filename.startswith("."):
            filename = "bundle.dat"
        peer_secret = str(payload.get("shared_secret") or "").strip()
        if len(peer_secret) < 8:
            raise ValueError("LAN paketi imzalamak için en az 8 karakterli shared_secret zorunludur.")
        tls_fp = str(payload.get("tls_cert_sha256") or "").strip().lower().replace(":", "")
        if tls_fp and not re.fullmatch(r"[0-9a-f]{64}", tls_fp):
            raise ValueError("tls_cert_sha256 64 haneli SHA-256 parmak izi olmalıdır.")

        if payload.get("content_base64"):
            raw = base64.b64decode(str(payload["content_base64"]), validate=True)
        else:
            raw = str(payload.get("text_content") or "").encode("utf-8")
        if not raw or len(raw) > self.max_bundle_bytes:
            raise ValueError(f"Paket boyutu 1 ile {self.max_bundle_bytes} bayt arasında olmalıdır.")

        chunk_size = max(1024, min(int(payload.get("chunk_size_bytes") or 65_536), 1_048_576))
        chunks: list[dict[str, Any]] = []
        prev_hash = "0" * 64
        for idx, offset in enumerate(range(0, len(raw), chunk_size)):
            part = raw[offset : offset + chunk_size]
            part_sha = hashlib.sha256(part).hexdigest()
            chain_sha = hashlib.sha256(f"{prev_hash}:{idx}:{part_sha}".encode()).hexdigest()
            prev_hash = chain_sha
            chunks.append({
                "index": idx,
                "size": len(part),
                "sha256": part_sha,
                "chain_sha256": chain_sha,
                "data_b64": base64.b64encode(part).decode("ascii"),
            })

        total_sha = hashlib.sha256(raw).hexdigest()
        bundle_id = f"lan-{uuid.uuid4().hex[:12]}"
        created_at = datetime.now(UTC).isoformat(timespec="seconds")
        header = {
            "bundle_id": bundle_id,
            "filename": filename,
            "total_bytes": len(raw),
            "total_sha256": total_sha,
            "chunk_count": len(chunks),
            "final_chain_sha256": prev_hash,
            "tls_cert_sha256": tls_fp,
            "created_at": created_at,
        }
        canonical = json.dumps(header, sort_keys=True, separators=(",", ":")).encode("utf-8")
        signature = hmac.new(peer_secret.encode("utf-8"), canonical, hashlib.sha256).hexdigest()
        return {
            "status": "packed",
            "bundle": {**header, "hmac_sha256": signature, "chunks": chunks},
        }

    def _lan_verify_and_unpack(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise ArcLanApprovalRequired("LAN paketini doğrulayıp diske açmak için approved=true gereklidir.")
        bundle = payload.get("bundle")
        if not isinstance(bundle, dict):
            raise TypeError("bundle bir JSON nesnesi olmalıdır.")
        peer_secret = str(payload.get("shared_secret") or "").strip()
        if len(peer_secret) < 8:
            raise ValueError("shared_secret en az 8 karakter olmalıdır.")
        expected_tls = str(payload.get("expected_tls_cert_sha256") or "").strip().lower().replace(":", "")
        bundle_tls = str(bundle.get("tls_cert_sha256") or "").strip().lower().replace(":", "")
        if expected_tls and not hmac.compare_digest(expected_tls, bundle_tls):
            raise LanBundleIntegrityError("Eş (peer) TLS sertifika parmak izi uyuşmuyor!")

        header = {
            "bundle_id": bundle.get("bundle_id"),
            "filename": bundle.get("filename"),
            "total_bytes": bundle.get("total_bytes"),
            "total_sha256": bundle.get("total_sha256"),
            "chunk_count": bundle.get("chunk_count"),
            "final_chain_sha256": bundle.get("final_chain_sha256"),
            "tls_cert_sha256": bundle.get("tls_cert_sha256", ""),
            "created_at": bundle.get("created_at"),
        }
        canonical = json.dumps(header, sort_keys=True, separators=(",", ":")).encode("utf-8")
        expected_sig = hmac.new(peer_secret.encode("utf-8"), canonical, hashlib.sha256).hexdigest()
        received_sig = str(bundle.get("hmac_sha256") or "")
        if not received_sig or not hmac.compare_digest(expected_sig, received_sig):
            raise LanBundleIntegrityError("LAN paket HMAC-SHA256 imzası geçersiz!")

        chunks = bundle.get("chunks")
        if not isinstance(chunks, list) or len(chunks) != int(bundle.get("chunk_count") or -1):
            raise LanBundleIntegrityError("Parça (chunk) sayısı manifest ile uyuşmuyor.")

        assembled = bytearray()
        prev_hash = "0" * 64
        for idx, ch in enumerate(chunks):
            if not isinstance(ch, dict) or ch.get("index") != idx:
                raise LanBundleIntegrityError(f"Parça sırası bozuk (beklenen #{idx}).")
            part = base64.b64decode(str(ch.get("data_b64") or ""), validate=True)
            part_sha = hashlib.sha256(part).hexdigest()
            if part_sha != ch.get("sha256"):
                raise LanBundleIntegrityError(f"Parça #{idx} SHA-256 özeti bozulmuş!")
            chain_sha = hashlib.sha256(f"{prev_hash}:{idx}:{part_sha}".encode()).hexdigest()
            if chain_sha != ch.get("chain_sha256"):
                raise LanBundleIntegrityError(f"Parça #{idx} zincir özeti (hash-chain) kırılmış!")
            prev_hash = chain_sha
            assembled.extend(part)
            if len(assembled) > self.max_bundle_bytes:
                raise LanBundleIntegrityError("Birleştirilen paket izin verilen maksimum boyutu aştı.")

        raw = bytes(assembled)
        if hashlib.sha256(raw).hexdigest() != bundle.get("total_sha256"):
            raise LanBundleIntegrityError("Toplam dosya SHA-256 özeti eşleşmedi!")

        save_to_disk = bool(payload.get("save_to_disk", True))
        saved_path = ""
        if save_to_disk:
            safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", str(bundle.get("filename") or "bundle.dat"))[:120]
            self.bundles_dir.mkdir(parents=True, exist_ok=True)
            dest = (self.bundles_dir / f"{bundle.get('bundle_id')}_{safe_name}").resolve()
            if not dest.is_relative_to(self.bundles_dir):
                raise ValueError("Geçersiz hedef dosya yolu.")
            fd, tmp = tempfile.mkstemp(dir=str(self.bundles_dir), prefix=".lan-")
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(raw)
                os.replace(tmp, dest)
            except BaseException:
                Path(tmp).unlink(missing_ok=True)
                raise
            saved_path = str(dest)

        return {
            "verified": True,
            "bundle_id": bundle.get("bundle_id"),
            "filename": bundle.get("filename"),
            "bytes": len(raw),
            "sha256": bundle.get("total_sha256"),
            "saved_path": saved_path,
        }
