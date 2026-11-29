from __future__ import annotations

import ast
import asyncio
import base64
import binascii
import hashlib
import json
import math
import os
import re
from collections import Counter
from pathlib import Path
from typing import Any, ClassVar

import capstone
import lief
from app.plugins.contracts import PluginManifest
from app.yara_engine import load_all_yara_rules, parse_yara_source, scan_bytes_with_yara

_SAFE_TARGET_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
_WINDOWS_RESERVED = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}

ARCHETYPE_CATALOG: dict[str, dict[str, Any]] = {
    "network_client": {
        "archetype_title": "Ağ İstemcisi, HTTP Tanılama & Senkronizasyon Aracı",
        "trigger_caps": {"network_communication", "tls_https_client"},
        "reference_apps": [
            {"name": "HTTPie / xh", "strength": "Okunabilir JSON çıktısı, otomatik zaman aşımı ve TLS doğrulaması"},
            {"name": "curl", "strength": "Deterministik çıkış kodları, yeniden deneme (--retry) ve vekil/başlık kontrolü"},
            {"name": "rclone", "strength": "--dry-run prova modu ve bütünlük (checksum) doğrulamalı aktarım"},
        ],
        "recommended_enhancements": [
            "Zorunlu bağlantı/okuma zaman aşımı (--timeout) ve yalnızca HTTPS/TLS izin listesi",
            "Otomasyon boru hatları için makine okunur --json çıktı bayrağı",
            "Yan etki üretmeden önce --dry-run simülasyon modu",
            "Özel/loopback IP aralıklarına karşı SSRF koruma filtresi",
        ],
    },
    "launcher_packager": {
        "archetype_title": "Masaüstü Başlatıcı (Launcher), Kurulum & Paket Yöneticisi",
        "trigger_caps": {"process_spawning", "archive_or_packaging", "windows_registry_access"},
        "reference_apps": [
            {"name": "Scoop / Winget", "strength": "SHA-256 manifest doğrulaması ve taşınabilir izole dizin yapısı"},
            {"name": "7-Zip / Zstandard", "strength": "Bozuk arşiv tespiti ve güvenli yol (Zip-Slip) koruması"},
            {"name": "Inno Setup", "strength": "Atomik kurulum/geri alma (rollback) günlüğü ve sessiz kurulum bayrakları"},
        ],
        "recommended_enhancements": [
            "Çalıştırma veya çıkarma öncesi zorunlu SHA-256 özet doğrulaması (--verify-sha256)",
            "Yarım kalan yazmaları önleyen geçici dosya + atomik yeniden adlandırma (atomic write)",
            "Alt süreçlerde ortam değişkeni (API anahtarı/sır) sızıntısını temizleyen güvenli çevre",
            "Kurulum ve değişiklik adımlarını geri alabilen denetim manifestosu",
        ],
    },
    "security_crypto": {
        "archetype_title": "Şifreleme, Lisans Doğrulama & Güvenlik Kasası",
        "trigger_caps": {"cryptography_or_security"},
        "reference_apps": [
            {"name": "age / minisign", "strength": "Minimalist modern kriptografi (Ed25519 / ChaCha20) ve sıfır karmaşık ayar"},
            {"name": "KeePassXC", "strength": "Bellekte sır sızıntısını önleme ve atomik kasa bütünlüğü"},
            {"name": "cosign", "strength": "İmzalı özet kanıtı ve kurcalama (tamper) tespiti"},
        ],
        "recommended_enhancements": [
            "Sabit zamanlı (constant-time) özet/imza karşılaştırması",
            "Zayıf MD5/SHA1 yerine SHA-256 / Ed25519 bütünlük doğrulaması",
            "Hata mesajlarında ham anahtar veya gizli dizge sızdırmama garantisi",
        ],
    },
    "desktop_utility": {
        "archetype_title": "Masaüstü Yönetim, Görsel & Üretkenlik Stüdyosu",
        "trigger_caps": {"graphics_rendering", "dotnet_managed_assembly"},
        "reference_apps": [
            {"name": "Sysinternals Process Explorer", "strength": "Donmayan asenkron arayüz ve tek bakışta durum özeti"},
            {"name": "ShareX / PowerToys", "strength": "Modüler iş akışı, kısayol odaklı hız ve dışa aktarma (JSON/CSV)"},
            {"name": "HandBrake", "strength": "Arka plan iş kuyruğu ve ilerleme yüzdesi raporlama"},
        ],
        "recommended_enhancements": [
            "Ana arayüz iş parçacığını (UI thread) bloklamayan arka plan görev yürütücüsü",
            "Tek tıkla JSON durum/tanılama raporu dışa aktarma",
            "Hem grafik arayüz (GUI) hem de başsız (headless CLI) çalışabilme",
        ],
    },
    "data_file_engine": {
        "archetype_title": "Dosya, Veritabanı & Yapılandırılmış Veri İşleme Motoru",
        "trigger_caps": {"database_or_storage", "file_or_data_processing"},
        "reference_apps": [
            {"name": "sqlite-utils / DuckDB CLI", "strength": "Şema doğrulama, parametreli sorgu ve hızlı JSON/CSV dönüşümü"},
            {"name": "ripgrep / fd", "strength": "Üst boyut sınırları, güvenli UTF-8 işleme ve öngörülebilir bellek kullanımı"},
            {"name": "jq", "strength": "Deterministik veri hattı ve sıfır yan etkili filtreleme"},
        ],
        "recommended_enhancements": [
            "Girdi boyutu sınırı ve bozuk veri/kodlama (UTF-8) koruması",
            "Atomik çıktı yazımı ve mevcut dosyayı ezmeden önce --dry-run önizleme",
            "Makine okunur --json özet çıktısı ve birim test kapsama paketi",
        ],
    },
}


def _shannon_entropy(data: bytes) -> float:
    if not data:
        return 0.0
    total = len(data)
    counts = Counter(data)
    entropy = -sum((cnt / total) * math.log2(cnt / total) for cnt in counts.values())
    return round(entropy, 3)


class BinaryAnalysisApprovalRequired(Exception):
    pass


class BinaryAnalysisPlugin:
    manifest = PluginManifest(
        plugin_id="binary_analysis",
        display_name="Static Binary Analysis & Re-Engineering",
        description=(
            "Onaylı yerel PE/ELF/Mach-O dosyalarından derin yetenek/güvenlik analizi çıkarır, "
            "benzer referans uygulamalarla kıyaslayarak sağlamlaştırma önerir ve çok seçenekli Clean-Room klon üretir."
        ),
        actions=(
            "inspect",
            "reengineer_spec",
            "benchmark_similar",
            "clone_software",
            "list_yara_rules",
            "save_yara_rule",
            "yara_scan",
        ),
    )
    max_binary_bytes = 10_000_000
    max_sections = 100
    max_libraries = 100
    max_symbols_per_library = 100
    max_disassembly_bytes = 256_000
    max_disassembly_instructions = 1_000
    max_function_records = 500
    max_strings = 500
    min_string_length = 4
    max_string_length = 512
    supported_variants: ClassVar[tuple[str, ...]] = ("auto", "cli_hardened", "desktop_studio", "service_api")

    def _yara_dir(self) -> Path:
        return (Path(os.getenv("AI_DATA_DIR", "/data")).expanduser() / "yara_rules").resolve()

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action == "inspect":
            return await asyncio.to_thread(self._inspect, payload)
        if action == "reengineer_spec":
            return await asyncio.to_thread(self._reengineer_spec, payload)
        if action == "benchmark_similar":
            return await asyncio.to_thread(self._benchmark_similar, payload)
        if action == "clone_software":
            return await asyncio.to_thread(self._clone_software, payload)
        if action == "list_yara_rules":
            return await asyncio.to_thread(self._list_yara_rules)
        if action == "save_yara_rule":
            return await asyncio.to_thread(self._save_yara_rule, payload)
        if action == "yara_scan":
            return await asyncio.to_thread(self._yara_scan, payload)
        raise ValueError(f"Unsupported binary analysis action: {action}")

    def _list_yara_rules(self) -> dict[str, Any]:
        rules = load_all_yara_rules(self._yara_dir())
        return {
            "count": len(rules),
            "rules": [
                {
                    "name": r.name,
                    "origin": r.origin,
                    "severity": r.meta.get("severity", "medium"),
                    "description": r.meta.get("description", ""),
                    "pattern_count": len(r.patterns),
                    "condition": r.condition,
                }
                for r in rules
            ],
        }

    def _save_yara_rule(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise BinaryAnalysisApprovalRequired("Saving a custom YARA rule requires approved=true.")
        rule_file = str(payload.get("rule_file") or "custom_rules").strip()
        safe_stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", Path(rule_file).stem).strip("_")[:64]
        if not safe_stem:
            raise ValueError("Geçerli bir rule_file adı gereklidir.")
        rule_text = str(payload.get("rule_text") or payload.get("yara_source") or "")
        compiled = parse_yara_source(rule_text, origin=f"custom:{safe_stem}.yar")
        y_dir = self._yara_dir()
        y_dir.mkdir(parents=True, exist_ok=True)
        dest = (y_dir / f"{safe_stem}.yar").resolve()
        if not dest.is_relative_to(y_dir):
            raise ValueError("Geçersiz YARA kural yolu.")
        dest.write_text(rule_text, encoding="utf-8")
        return {
            "status": "saved",
            "file": dest.name,
            "rules_validated": [r.name for r in compiled],
        }

    def _yara_scan(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise BinaryAnalysisApprovalRequired("YARA static scanning requires approved=true.")
        filename = str(payload.get("filename") or "sample.bin").strip()[:255]
        encoded = payload.get("content_base64")
        text_sample = payload.get("text_content")
        if isinstance(encoded, str) and encoded.strip():
            if len(encoded) > self.max_binary_bytes * 4 // 3 + 16:
                raise ValueError("content_base64 exceeds the binary size limit.")
            try:
                raw = base64.b64decode(encoded, validate=True)
            except (ValueError, binascii.Error) as exc:
                raise ValueError("content_base64 is invalid.") from exc
        elif isinstance(text_sample, str) and text_sample:
            raw = text_sample.encode("utf-8")
        else:
            raise ValueError("content_base64 veya text_content zorunludur.")

        if not raw or len(raw) > self.max_binary_bytes:
            raise ValueError(f"Sample must be between 1 byte and {self.max_binary_bytes} bytes.")

        rules = load_all_yara_rules(self._yara_dir())
        inline_rule = payload.get("inline_yara_rule") or payload.get("custom_yara_source")
        if isinstance(inline_rule, str) and inline_rule.strip():
            rules = [*rules, *parse_yara_source(inline_rule, origin="inline")]

        matches = scan_bytes_with_yara(raw, rules)
        severities = {m["severity"] for m in matches}
        verdict = (
            "critical_indicators"
            if "critical" in severities
            else ("suspicious_indicators" if matches else "clean")
        )
        return {
            "status": "scanned",
            "static_only": True,
            "filename": filename,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "size_bytes": len(raw),
            "rules_evaluated": len(rules),
            "verdict": verdict,
            "match_count": len(matches),
            "matches": matches,
        }

    def _inspect(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise BinaryAnalysisApprovalRequired("Static binary inspection requires approved=true.")
        filename = payload.get("filename")
        encoded = payload.get("content_base64")
        if not isinstance(filename, str) or not filename.strip() or len(filename) > 255:
            raise ValueError("filename must be a non-empty name up to 255 characters.")
        if not isinstance(encoded, str) or len(encoded) > self.max_binary_bytes * 4 // 3 + 16:
            raise ValueError("content_base64 is missing or exceeds the binary size limit.")
        try:
            raw = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error) as exc:
            raise ValueError("content_base64 is invalid.") from exc
        if not raw or len(raw) > self.max_binary_bytes:
            raise ValueError(f"Binary must be between 1 byte and {self.max_binary_bytes} bytes.")

        try:
            binary = lief.parse(raw)
        except Exception as exc:
            raise ValueError("LIEF could not parse this file as PE, ELF, or Mach-O metadata.") from exc
        if binary is None:
            raise ValueError("LIEF could not parse this file as PE, ELF, or Mach-O metadata.")
        try:
            result = self._metadata(binary, raw)
        except Exception as exc:
            raise ValueError("The parsed binary metadata is incomplete or unsupported.") from exc
        return {
            "status": "inspected",
            "static_only": True,
            "filename": filename.strip(),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "size_bytes": len(raw),
            "metadata": result,
        }

    def _extract_signals(self, meta: dict[str, Any]) -> dict[str, Any]:
        static = meta.get("static_analysis") if isinstance(meta.get("static_analysis"), dict) else {}
        raw_strings = static.get("strings") if isinstance(static.get("strings"), list) else []
        strings = [
            item["value"] if isinstance(item, dict) and isinstance(item.get("value"), str) else str(item)
            for item in raw_strings
            if isinstance(item, (dict, str))
        ]
        raw_libs = meta.get("libraries") if isinstance(meta.get("libraries"), list) else []
        raw_imports = meta.get("imports") if isinstance(meta.get("imports"), list) else []
        libraries = [
            *(str(lib) for lib in raw_libs if lib),
            *(str(imp["name"]) for imp in raw_imports if isinstance(imp, dict) and imp.get("name")),
        ]
        symbols: list[str] = []
        for imp in raw_imports:
            if isinstance(imp, dict) and isinstance(imp.get("symbols"), list):
                symbols.extend(str(s) for s in imp["symbols"] if s)
        sym_block = static.get("symbols") if isinstance(static.get("symbols"), dict) else {}
        for fn_list_key in ("functions", "exports"):
            for fn in sym_block.get(fn_list_key, []) if isinstance(sym_block.get(fn_list_key), list) else []:
                if isinstance(fn, dict) and fn.get("name"):
                    symbols.append(str(fn["name"]))

        lower_libs = [lib.lower() for lib in libraries]
        lower_syms = {s.lower() for s in symbols}
        lower_strings = [s.lower() for s in strings]

        subsystem = str(meta.get("subsystem", "console")).lower()
        is_gui = (
            "gui" in subsystem
            or any(lib.startswith(("user32", "qt6", "qt5", "gtk", "wx")) for lib in lower_libs)
            or any("windows.forms" in s or "pyside" in s or "qapplication" in s for s in lower_strings)
        )

        caps: list[str] = []
        if any(lib.startswith(("ws2_32", "wininet", "winhttp", "libcurl", "libsocket")) for lib in lower_libs) or any(
            "http://" in s or "https://" in s for s in lower_strings
        ):
            caps.append("network_communication")
        if any(lib.startswith(("winhttp", "schannel", "libssl", "crypt32")) for lib in lower_libs) or any(
            "https://" in s for s in lower_strings
        ):
            caps.append("tls_https_client")
        if any(lib.startswith(("gdi32", "d3d", "opengl", "vulkan", "gdiplus")) for lib in lower_libs):
            caps.append("graphics_rendering")
        if any(lib.startswith(("advapi32", "crypt32", "bcrypt", "ncrypt", "libcrypto")) for lib in lower_libs) or any(
            "sha256" in s or "ed25519" in s or "aes" in s for s in lower_strings
        ):
            caps.append("cryptography_or_security")
        if any(lib.startswith("mscoree") for lib in lower_libs):
            caps.append("dotnet_managed_assembly")
        if lower_syms & {
            "createprocessw", "createprocessa", "shellexecutew", "shellexecutea", "shellexecuteexw", "winexec", "popen", "execve",
        }:
            caps.append("process_spawning")
        if any(s.startswith(("regopenkey", "regsetvalue", "regqueryvalue")) for s in lower_syms):
            caps.append("windows_registry_access")
        if any(s.startswith(("openscmanager", "createservice", "createnamedpipe")) for s in lower_syms):
            caps.append("service_or_ipc_daemon")
        if any("sqlite" in lib or "odbc" in lib or "pq" in lib for lib in lower_libs) or any(
            "select " in s or "sqlite" in s for s in lower_strings
        ):
            caps.append("database_or_storage")
        if any("zlib" in lib or "lzma" in lib or "zip" in lib or "archive" in lib for lib in lower_libs) or any(
            ".zip" in s or ".7z" in s for s in lower_strings
        ):
            caps.append("archive_or_packaging")
        if any(s in lower_syms for s in ("createthread", "_beginthreadex", "pthread_create")):
            caps.append("multithreading_concurrency")
        if not caps:
            caps.append("file_or_data_processing")

        # Hardening & vulnerability surface audit
        dll_chars = {str(c).upper() for c in (meta.get("dll_characteristics") or [])}
        sections = meta.get("sections") if isinstance(meta.get("sections"), list) else []
        weaknesses: list[str] = []
        score = 80
        fmt = str(meta.get("format", "PE")).upper()
        if fmt == "PE":
            if dll_chars:
                if "DYNAMIC_BASE" not in dll_chars:
                    weaknesses.append("ASLR (DYNAMIC_BASE) kapalı; bellek yerleşimi tahmin edilebilir.")
                    score -= 15
                if "NX_COMPAT" not in dll_chars:
                    weaknesses.append("DEP/NX (NX_COMPAT) bayrağı eksik; veri sayfaları çalıştırılabilir riski taşır.")
                    score -= 15
                if "GUARD_CF" not in dll_chars:
                    weaknesses.append("Control Flow Guard (GUARD_CF) etkin değil.")
                    score -= 8
            else:
                weaknesses.append("PE güvenlik azaltım bayrakları (ASLR/DEP/CFG) doğrulanamadı.")
                score -= 10

        high_entropy_secs = [
            str(sec.get("name"))
            for sec in sections
            if isinstance(sec, dict) and float(sec.get("entropy") or 0.0) >= 7.2
        ]
        if high_entropy_secs:
            weaknesses.append(
                f"Yüksek entropili (sıkıştırılmış/paketlenmiş >=7.2) bölüm tespit edildi: {', '.join(high_entropy_secs)}."
            )
            score -= 12

        rwx_secs = [
            str(sec.get("name"))
            for sec in sections
            if isinstance(sec, dict) and sec.get("executable") and sec.get("writable")
        ]
        if rwx_secs:
            weaknesses.append(f"Hem yazılabilir hem çalıştırılabilir (RWX) tehlikeli bölüm: {', '.join(rwx_secs)}.")
            score -= 20

        risky_apis = sorted(
            lower_syms
            & {"winexec", "shellexecutea", "shellexecutew", "strcpy", "strcat", "sprintf", "gets", "system", "virtualalloc"}
        )
        if risky_apis:
            weaknesses.append(f"Bellek/komut enjeksiyonuna açık yerel API çağrıları: {', '.join(risky_apis)}.")
            score -= min(20, 6 * len(risky_apis))

        plaintext_urls = [s for s in strings if "http://" in s.lower() and "127.0.0.1" not in s and "localhost" not in s][:5]
        if plaintext_urls:
            weaknesses.append("Şifresiz düz HTTP uç nokta dizgeleri bulundu (MITM riski).")
            score -= 10

        if not weaknesses:
            weaknesses.append("Kritik ikili zafiyet bayrağı görülmedi; ancak bellek güvenliği ve girdi şeması katmanı eklenmelidir.")

        hardening_audit = {
            "original_hardening_score": max(15, min(95, score)),
            "clean_room_target_score": 96,
            "detected_weaknesses": weaknesses,
            "prescribed_hardening": [
                "Bellek güvenli Python 3.12 çalışma zamanı (buffer overflow ve RWX riskini sıfırlar)",
                "Girdi/dosya işleme öncesi SHA-256 bütünlük ve boyut sınırı doğrulaması",
                "Geçici dosya + os.replace ile yarım yazmayı önleyen atomik çıktı motoru",
                "Ağ hedeflerinde yalnızca HTTPS ve zorunlu zaman aşımı + özel IP (SSRF) engeli",
                "Yan etkisiz prova için --dry-run ve otomasyon için --json standart bayrakları",
            ],
        }

        flags = [s for s in strings if s.startswith(("-", "/")) and 2 <= len(s) < 30][:10]
        prompts = [
            s for s in strings if any(k in s.lower() for k in ("error", "success", "usage", "help", "press", "http"))
        ][:10]
        return {
            "is_gui": is_gui,
            "capabilities": caps,
            "libraries": libraries,
            "symbols_count": len(symbols),
            "flags": flags,
            "prompts": prompts,
            "hardening_audit": hardening_audit,
        }

    def _build_benchmark_and_options(
        self, target_name: str, is_gui: bool, caps: list[str], hardening_audit: dict[str, Any]
    ) -> tuple[dict[str, Any], list[dict[str, Any]], str]:
        cap_set = set(caps)
        matched_archetypes: list[dict[str, Any]] = []
        for key, entry in ARCHETYPE_CATALOG.items():
            overlap = cap_set & entry["trigger_caps"]
            if overlap:
                matched_archetypes.append({
                    "id": key,
                    "title": entry["archetype_title"],
                    "matched_capabilities": sorted(overlap),
                    "reference_apps": entry["reference_apps"],
                    "recommended_enhancements": entry["recommended_enhancements"],
                })
        if not matched_archetypes:
            fallback = ARCHETYPE_CATALOG["data_file_engine"]
            matched_archetypes.append({
                "id": "data_file_engine",
                "title": fallback["archetype_title"],
                "matched_capabilities": list(caps),
                "reference_apps": fallback["reference_apps"],
                "recommended_enhancements": fallback["recommended_enhancements"],
            })

        missing_features: list[str] = []
        for arch in matched_archetypes:
            for item in arch["recommended_enhancements"]:
                if item not in missing_features:
                    missing_features.append(item)

        has_net = "network_communication" in cap_set or "tls_https_client" in cap_set
        has_svc = "service_or_ipc_daemon" in cap_set or "database_or_storage" in cap_set

        options = [
            {
                "variant": "cli_hardened",
                "title": "Seçenek A — Sağlamlaştırılmış Profesyonel CLI & Otomasyon Paketi",
                "fit_score": 94 if not is_gui else 82,
                "stack": ["Python 3.12 stdlib", "argparse", "hashlib (SHA-256)", "Atomik Dosya Motoru"],
                "best_for": "Hızlı toplu işlem, CI/CD boru hatları, sıfır dış bağımlılık ve düşük bellek tüketimi",
                "added_value": [
                    "--json makine okunur çıktı",
                    "--dry-run prova modu",
                    "--verify-sha256 bütünlük kontrolü",
                    "SSRF ve zaman aşımı koruması",
                ],
            },
            {
                "variant": "desktop_studio",
                "title": "Seçenek B — Modern PySide6 Masaüstü Stüdyosu (GUI + CLI Çift Mod)",
                "fit_score": 95 if is_gui else 79,
                "stack": ["PySide6 (Qt6)", "Karanlık Stüdyo Teması", "JSON Rapor Dışa Aktarma", "Headless Çekirdek"],
                "best_for": "Son kullanıcıya görsel kontrol paneli, canlı doğrulama ve tek tık raporlama sunmak",
                "added_value": [
                    "Arayüzden bağımsız test edilebilir sağlamlaştırılmış çekirdek (core.py)",
                    "Sağlamlaştırma durumu ve SHA-256 doğrulama ekranı",
                    "Hem pencere modunda hem --headless/--json modunda çalışma",
                ],
            },
            {
                "variant": "service_api",
                "title": "Seçenek C — Yerel/Bulut HTTP Mikroservis & İstemci Mimarisi",
                "fit_score": 92 if (has_net or has_svc) else 76,
                "stack": ["HTTP JSON Servisi (/health, /execute)", "Şema & Boyut Doğrulama", "Python İstemci SDK"],
                "best_for": "Uygulamayı birden fazla istemciye, web arayüzüne veya otomasyon ajanlarına açmak",
                "added_value": [
                    "Standart /health ve onay kapılı /execute uç noktaları",
                    "İstek boyutu sınırı ve yapılandırılmış JSON yanıt sözleşmesi",
                    "Sıfır ek paketle bile çalışabilen yerleşik WSGI/HTTP sunucu çekirdeği",
                ],
            },
        ]
        options.sort(key=lambda item: item["fit_score"], reverse=True)
        recommended = options[0]["variant"]

        benchmark = {
            "primary_archetype": matched_archetypes[0]["title"],
            "matched_archetypes": matched_archetypes,
            "missing_industry_features": missing_features[:8],
            "score_improvement": (
                f"{hardening_audit['original_hardening_score']}/100 -> "
                f"{hardening_audit['clean_room_target_score']}/100"
            ),
        }
        return benchmark, options, recommended

    @staticmethod
    def _sanitize_target_name(raw_filename: Any) -> str:
        stem = Path(raw_filename).stem if isinstance(raw_filename, str) and raw_filename.strip() else "reengineered_app"
        cleaned = re.sub(r"[^a-z0-9_]+", "_", stem.lower()).strip("_")
        if cleaned and cleaned[0].isdigit():
            cleaned = f"app_{cleaned}"
        cleaned = cleaned[:63].rstrip("_")
        if not _SAFE_TARGET_RE.fullmatch(cleaned) or cleaned in _WINDOWS_RESERVED:
            return "reengineered_app"
        return cleaned

    def _reengineer_spec(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise BinaryAnalysisApprovalRequired("Re-engineering specification requires approved=true.")
        raw_meta = payload.get("metadata")
        if raw_meta is not None and not isinstance(raw_meta, dict):
            raise ValueError("metadata bir nesne (dict) olmalıdır.")
        meta = raw_meta if raw_meta is not None else self._inspect(payload)["metadata"]
        signals = self._extract_signals(meta)
        target_name = self._sanitize_target_name(payload.get("filename"))
        benchmark, options, recommended = self._build_benchmark_and_options(
            target_name, signals["is_gui"], signals["capabilities"], signals["hardening_audit"]
        )

        spec = {
            "target_name": target_name,
            "subsystem": "gui" if signals["is_gui"] else "console",
            "format": str(meta.get("format", "PE")),
            "detected_capabilities": signals["capabilities"],
            "cli_flags_detected": signals["flags"],
            "sample_strings": signals["prompts"],
            "suggested_python_stack": ["PySide6"] if signals["is_gui"] else ["argparse", "hashlib", "json"],
            "hardening_audit": signals["hardening_audit"],
            "similar_apps_benchmark": benchmark,
            "architecture_options": options,
            "recommended_variant": recommended,
        }
        return {"status": "specified", "spec": spec}

    def _benchmark_similar(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise BinaryAnalysisApprovalRequired("Similar-application benchmarking requires approved=true.")
        spec_res = self._reengineer_spec(payload)
        spec = spec_res["spec"]
        return {
            "status": "benchmarked",
            "target_name": spec["target_name"],
            "detected_capabilities": spec["detected_capabilities"],
            "hardening_audit": spec["hardening_audit"],
            "similar_apps_benchmark": spec["similar_apps_benchmark"],
            "architecture_options": spec["architecture_options"],
            "recommended_variant": spec["recommended_variant"],
        }

    def _clone_software(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise BinaryAnalysisApprovalRequired("Software cloning requires approved=true.")
        raw_spec = payload.get("spec")
        if raw_spec is not None and not isinstance(raw_spec, dict):
            raise ValueError("spec bir nesne (dict) olmalıdır.")
        spec = raw_spec if raw_spec is not None else self._reengineer_spec(payload)["spec"]
        target_name = spec.get("target_name", "cloned_app")
        if (
            not isinstance(target_name, str)
            or not _SAFE_TARGET_RE.fullmatch(target_name)
            or target_name in _WINDOWS_RESERVED
        ):
            raise ValueError(
                "target_name harfle başlamalı, yalnızca küçük harf/rakam/alt çizgi içermeli (2-64 karakter) ve güvenli olmalıdır."
            )

        requested_variant = str(payload.get("variant") or "auto").strip().lower()
        if requested_variant not in self.supported_variants:
            raise ValueError(f"variant şunlardan biri olmalıdır: {', '.join(self.supported_variants)}")

        is_gui = spec.get("subsystem") == "gui"
        if requested_variant == "auto":
            variant = str(spec.get("recommended_variant") or ("desktop_studio" if is_gui else "cli_hardened"))
        else:
            variant = requested_variant

        base_projects = (Path(os.getenv("AI_DATA_DIR", "/data")) / "projects").resolve()
        projects_dir = (base_projects / target_name).resolve()
        if not projects_dir.is_relative_to(base_projects) or projects_dir == base_projects:
            raise ValueError("Geçersiz klon hedef dizini.")
        projects_dir.mkdir(parents=True, exist_ok=True)

        caps = [str(c) for c in spec.get("detected_capabilities", []) if isinstance(c, str)] or [
            "file_or_data_processing"
        ]
        raw_flags = [str(f) for f in spec.get("cli_flags_detected", []) if isinstance(f, str)]
        safe_flags: list[str] = []
        seen_dests = {"help", "version", "json", "dry_run", "verify_sha256", "output", "input"}
        for flg in raw_flags:
            m = re.fullmatch(r"--?([a-zA-Z][a-zA-Z0-9_-]{1,24})", flg.strip())
            if m:
                dest = m.group(1).lower().replace("-", "_")
                if dest not in seen_dests:
                    seen_dests.add(dest)
                    safe_flags.append(f"--{m.group(1).lower()}")

        caps_literal = json.dumps(caps, ensure_ascii=False)
        title_str = json.dumps(f"{target_name.replace('_', ' ').title()} (Clean-Room {variant})", ensure_ascii=False)

        core_code = (
            f'"""Hardened Clean-Room Core Engine for {target_name}."""\n'
            "from __future__ import annotations\n\n"
            "import hashlib\n"
            "import ipaddress\n"
            "import json\n"
            "import os\n"
            "import tempfile\n"
            "from pathlib import Path\n"
            "from typing import Any\n"
            "from urllib.parse import urlparse\n\n"
            f"CAPABILITIES: list[str] = {caps_literal}\n"
            f"VARIANT: str = {json.dumps(variant)}\n"
            "MAX_INPUT_BYTES: int = 10_000_000\n\n"
            "def describe_capabilities() -> str:\n"
            '    return ", ".join(CAPABILITIES) if CAPABILITIES else "standard"\n\n'
            "def compute_sha256(data: bytes) -> str:\n"
            "    return hashlib.sha256(data).hexdigest()\n\n"
            "def verify_digest(data: bytes, expected_sha256: str) -> bool:\n"
            "    clean = expected_sha256.strip().lower()\n"
            "    if len(clean) != 64:\n"
            "        raise ValueError('expected_sha256 must be a 64-char hex digest.')\n"
            "    actual = compute_sha256(data)\n"
            "    return hashlib.compare_digest(actual, clean) if hasattr(hashlib, 'compare_digest') else actual == clean\n\n"
            "def validate_https_endpoint(url: str) -> str:\n"
            "    parsed = urlparse(url.strip())\n"
            "    if parsed.scheme != 'https' or not parsed.hostname:\n"
            "        raise ValueError('Only HTTPS endpoints with a valid hostname are allowed.')\n"
            "    host = parsed.hostname.lower()\n"
            "    if host in {'localhost'}:\n"
            "        raise ValueError('Loopback host is blocked by SSRF guard.')\n"
            "    try:\n"
            "        ip = ipaddress.ip_address(host)\n"
            "        if ip.is_private or ip.is_loopback or ip.is_link_local:\n"
            "            raise ValueError('Private or loopback IP is blocked by SSRF guard.')\n"
            "    except ValueError as exc:\n"
            "        if 'blocked by SSRF guard' in str(exc):\n"
            "            raise\n"
            "    return url.strip()\n\n"
            "def atomic_write_json(target: str | Path, payload: dict[str, Any], *, dry_run: bool = False) -> dict[str, Any]:\n"
            "    dest = Path(target).resolve()\n"
            "    encoded = json.dumps(payload, ensure_ascii=False, indent=2).encode('utf-8')\n"
            "    digest = compute_sha256(encoded)\n"
            "    if dry_run:\n"
            "        return {'status': 'dry_run', 'path': str(dest), 'bytes': len(encoded), 'sha256': digest}\n"
            "    dest.parent.mkdir(parents=True, exist_ok=True)\n"
            "    fd, tmp_name = tempfile.mkstemp(dir=str(dest.parent), prefix='.cleanroom-')\n"
            "    try:\n"
            "        with os.fdopen(fd, 'wb') as handle:\n"
            "            handle.write(encoded)\n"
            "        os.replace(tmp_name, dest)\n"
            "    except BaseException:\n"
            "        Path(tmp_name).unlink(missing_ok=True)\n"
            "        raise\n"
            "    return {'status': 'written', 'path': str(dest), 'bytes': len(encoded), 'sha256': digest}\n"
        )

        flag_lines = "".join(
            f"    parser.add_argument({json.dumps(flag)}, action='store_true', help='Re-engineered flag {flag}')\n"
            for flag in safe_flags[:8]
        )

        if variant == "desktop_studio":
            app_code = (
                f'"""Modern Clean-Room Studio Clone of {target_name} (PySide6 + Headless CLI)."""\n'
                "from __future__ import annotations\n\n"
                "import argparse\n"
                "import json\n"
                "import sys\n"
                "from core import CAPABILITIES, VARIANT, atomic_write_json, describe_capabilities\n\n"
                "def build_parser() -> argparse.ArgumentParser:\n"
                f'    parser = argparse.ArgumentParser(description="Clean-room studio clone of {target_name}")\n'
                f'    parser.add_argument("--version", action="version", version="{target_name} 2.0.0 (Clean-Room)")\n'
                '    parser.add_argument("--headless", action="store_true", help="Run without opening GUI window")\n'
                '    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON status")\n'
                '    parser.add_argument("--dry-run", action="store_true", help="Preview output without writing")\n'
                '    parser.add_argument("--export-report", default="", help="Export JSON status report path")\n'
                f"{flag_lines}"
                "    return parser\n\n"
                "def launch_gui() -> int:\n"
                "    from PySide6.QtWidgets import QApplication, QLabel, QMainWindow, QVBoxLayout, QWidget\n"
                "    app = QApplication.instance() or QApplication(sys.argv)\n"
                "    window = QMainWindow()\n"
                f"    window.setWindowTitle({title_str})\n"
                "    window.resize(720, 460)\n"
                "    central = QWidget()\n"
                "    layout = QVBoxLayout(central)\n"
                '    layout.addWidget(QLabel("Sağlamlaştırılmış Clean-Room Masaüstü Stüdyosu"))\n'
                '    layout.addWidget(QLabel(f"Yetenekler: {describe_capabilities()}"))\n'
                "    window.setCentralWidget(central)\n"
                "    window.show()\n"
                "    return app.exec()\n\n"
                "def main(argv: list[str] | None = None) -> int:\n"
                "    args = build_parser().parse_args(argv)\n"
                "    summary = {'app': "
                + json.dumps(target_name)
                + ", 'variant': VARIANT, 'capabilities': CAPABILITIES}\n"
                "    if args.export_report:\n"
                "        summary['export'] = atomic_write_json(args.export_report, summary, dry_run=args.dry_run)\n"
                "    if args.headless or args.json or argv is not None:\n"
                "        if args.json:\n"
                "            print(json.dumps(summary, ensure_ascii=False))\n"
                "        return 0\n"
                "    return launch_gui()\n\n"
                'if __name__ == "__main__":\n'
                "    raise SystemExit(main())\n"
            )
        elif variant == "service_api":
            app_code = (
                f'"""Modern Clean-Room Service API Clone of {target_name}."""\n'
                "from __future__ import annotations\n\n"
                "import argparse\n"
                "import json\n"
                "from typing import Any\n"
                "from core import CAPABILITIES, VARIANT, atomic_write_json, compute_sha256, describe_capabilities, validate_https_endpoint\n\n"
                "def handle_request(action: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:\n"
                "    body = payload or {}\n"
                "    if action == 'health':\n"
                "        return {'status': 'ok', 'service': "
                + json.dumps(target_name)
                + ", 'variant': VARIANT, 'capabilities': CAPABILITIES}\n"
                "    if action == 'execute':\n"
                "        data = str(body.get('data') or '').encode('utf-8')\n"
                "        if 'endpoint' in body and body['endpoint']:\n"
                "            validate_https_endpoint(str(body['endpoint']))\n"
                "        return {'status': 'executed', 'sha256': compute_sha256(data), 'dry_run': bool(body.get('dry_run', False))}\n"
                "    raise ValueError(f'Unsupported service action: {action}')\n\n"
                "def build_parser() -> argparse.ArgumentParser:\n"
                f'    parser = argparse.ArgumentParser(description="Clean-room service clone of {target_name}")\n'
                f'    parser.add_argument("--version", action="version", version="{target_name} 2.0.0 (Service)")\n'
                '    parser.add_argument("--json", action="store_true", help="Print health payload as JSON")\n'
                '    parser.add_argument("--dry-run", action="store_true", help="Dry-run service self-check")\n'
                f"{flag_lines}"
                "    return parser\n\n"
                "def main(argv: list[str] | None = None) -> int:\n"
                "    args = build_parser().parse_args(argv)\n"
                "    res = handle_request('health')\n"
                "    if args.json:\n"
                "        print(json.dumps(res, ensure_ascii=False))\n"
                "    _ = atomic_write_json('service_state.json', res, dry_run=True or args.dry_run)\n"
                "    return 0\n\n"
                'if __name__ == "__main__":\n'
                "    raise SystemExit(main())\n"
            )
        else:
            app_code = (
                f'"""Hardened Clean-Room CLI Clone of {target_name}."""\n'
                "from __future__ import annotations\n\n"
                "import argparse\n"
                "import json\n"
                "from pathlib import Path\n"
                "from core import CAPABILITIES, VARIANT, atomic_write_json, compute_sha256, describe_capabilities, verify_digest\n\n"
                "def build_parser() -> argparse.ArgumentParser:\n"
                f'    parser = argparse.ArgumentParser(description="Clean-room hardened CLI clone of {target_name}")\n'
                f'    parser.add_argument("--version", action="version", version="{target_name} 2.0.0 (Hardened CLI)")\n'
                '    parser.add_argument("--input", default="", help="Optional input file to inspect/hash")\n'
                '    parser.add_argument("--verify-sha256", default="", help="Expected 64-char SHA-256 digest")\n'
                '    parser.add_argument("--output", default="", help="Optional atomic JSON output file")\n'
                '    parser.add_argument("--dry-run", action="store_true", help="Simulate writes without touching disk")\n'
                '    parser.add_argument("--json", action="store_true", help="Output structured JSON")\n'
                f"{flag_lines}"
                "    return parser\n\n"
                "def main(argv: list[str] | None = None) -> int:\n"
                "    args = build_parser().parse_args(argv)\n"
                "    report: dict[str, object] = {\n"
                f"        'app': {json.dumps(target_name)},\n"
                "        'variant': VARIANT,\n"
                "        'capabilities': CAPABILITIES,\n"
                "        'summary': describe_capabilities(),\n"
                "    }\n"
                "    if args.input:\n"
                "        raw = Path(args.input).read_bytes()\n"
                "        report['input_sha256'] = compute_sha256(raw)\n"
                "        if args.verify_sha256 and not verify_digest(raw, args.verify_sha256):\n"
                "            raise SystemExit(2)\n"
                "    if args.output:\n"
                "        report['write_result'] = atomic_write_json(args.output, report, dry_run=args.dry_run)\n"
                "    if args.json:\n"
                "        print(json.dumps(report, ensure_ascii=False))\n"
                "    else:\n"
                f'        print("=== {target_name} Hardened Clean-Room Clone ===")\n'
                "    return 0\n\n"
                'if __name__ == "__main__":\n'
                "    raise SystemExit(main())\n"
            )

        test_code = (
            "from __future__ import annotations\n\n"
            "import tempfile\n"
            "import unittest\n"
            "from pathlib import Path\n\n"
            "import app\n"
            "import core\n\n"
            "class TestHardenedCleanRoomClone(unittest.TestCase):\n"
            "    def test_capabilities_metadata(self) -> None:\n"
            "        self.assertIsInstance(app.CAPABILITIES, list)\n"
            "        self.assertTrue(len(core.describe_capabilities()) > 0)\n\n"
            "    def test_entrypoint_runs_cleanly_in_json_and_dry_run_modes(self) -> None:\n"
            "        self.assertEqual(app.main(['--json', '--dry-run']), 0)\n\n"
            "    def test_sha256_integrity_verifier(self) -> None:\n"
            "        digest = core.compute_sha256(b'deeppanda-clean-room')\n"
            "        self.assertTrue(core.verify_digest(b'deeppanda-clean-room', digest))\n"
            "        self.assertFalse(core.verify_digest(b'tampered', digest))\n\n"
            "    def test_ssrf_and_https_endpoint_guard(self) -> None:\n"
            "        self.assertEqual(core.validate_https_endpoint('https://example.com/api'), 'https://example.com/api')\n"
            "        with self.assertRaises(ValueError):\n"
            "            core.validate_https_endpoint('http://example.com/insecure')\n"
            "        with self.assertRaises(ValueError):\n"
            "            core.validate_https_endpoint('https://127.0.0.1/internal')\n\n"
            "    def test_atomic_write_and_dry_run_safety(self) -> None:\n"
            "        with tempfile.TemporaryDirectory() as tmp:\n"
            "            out = Path(tmp) / 'result.json'\n"
            "            dry = core.atomic_write_json(out, {'ok': True}, dry_run=True)\n"
            "            self.assertEqual(dry['status'], 'dry_run')\n"
            "            self.assertFalse(out.exists())\n"
            "            written = core.atomic_write_json(out, {'ok': True}, dry_run=False)\n"
            "            self.assertEqual(written['status'], 'written')\n"
            "            self.assertTrue(out.is_file())\n\n"
            'if __name__ == "__main__":\n'
            "    unittest.main()\n"
        )

        ast.parse(core_code)
        ast.parse(app_code)
        ast.parse(test_code)

        manifest_data = {
            "project_name": target_name,
            "selected_variant": variant,
            "detected_capabilities": caps,
            "hardening_audit": spec.get("hardening_audit", {}),
            "similar_apps_benchmark": spec.get("similar_apps_benchmark", {}),
        }
        readme_md = (
            f"# {target_name} — Sağlamlaştırılmış Clean-Room Klonu (`{variant}`)\n\n"
            "Bu proje DeepPanda **Binary Analysis & Clean-Room Re-Engineering** motoru tarafından "
            "orijinal ikili kod kopyalanmadan, yetenek parmak izi ve benzer referans uygulama kıyaslamasıyla üretilmiştir.\n\n"
            f"- **Seçilen Mimari:** `{variant}`\n"
            f"- **Algılanan Yetenekler:** `{', '.join(caps)}`\n"
            "- **Eklenen Sağlamlaştırmalar:** SHA-256 doğrulama, atomik dosya yazımı, HTTPS/SSRF koruma kapısı, `--dry-run` ve `--json` desteği.\n"
        )

        (projects_dir / "core.py").write_text(core_code, encoding="utf-8")
        (projects_dir / "app.py").write_text(app_code, encoding="utf-8")
        (projects_dir / "test_app.py").write_text(test_code, encoding="utf-8")
        (projects_dir / "hardening_manifest.json").write_text(
            json.dumps(manifest_data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        (projects_dir / "README.md").write_text(readme_md, encoding="utf-8")

        return {
            "status": "cloned",
            "project_name": target_name,
            "variant": variant,
            "path": str(projects_dir),
            "files": ["core.py", "app.py", "test_app.py", "hardening_manifest.json", "README.md"],
        }

    def _metadata(self, binary: Any, raw: bytes) -> dict[str, Any]:
        if isinstance(binary, lief.PE.Binary):
            return self._with_static_analysis(binary, self._pe_metadata(binary), raw)
        if isinstance(binary, lief.ELF.Binary):
            return self._with_static_analysis(binary, self._elf_metadata(binary), raw)
        if isinstance(binary, lief.MachO.Binary):
            return self._with_static_analysis(binary, self._macho_metadata(binary), raw)
        if isinstance(binary, lief.MachO.FatBinary):
            slices = [
                self._with_static_analysis(item, self._macho_metadata(item), raw)
                for item in list(binary)[:8]
            ]
            return {"format": "Mach-O Universal", "slice_count": len(binary), "slices": slices}
        raise ValueError("Unsupported binary format.")

    def _with_static_analysis(self, binary: Any, metadata: dict[str, Any], raw: bytes) -> dict[str, Any]:
        return {**metadata, "static_analysis": self._static_analysis(binary, raw)}

    def _static_analysis(self, binary: Any, raw: bytes) -> dict[str, Any]:
        machine = self._machine_name(binary)
        strings, strings_truncated = self._extract_strings(raw, self.max_strings)
        entrypoint = int(getattr(binary, "entrypoint", 0))
        functions, functions_truncated = self._function_records(getattr(binary, "functions", []))
        exports, exports_truncated = self._function_records(getattr(binary, "exported_functions", []))
        symbols = {
            "entrypoint": f"0x{entrypoint:x}" if entrypoint else None,
            "functions": functions,
            "exports": exports,
            "functions_truncated": functions_truncated,
            "exports_truncated": exports_truncated,
        }
        arch_mode = self._capstone_arch(binary, machine)
        if arch_mode is None:
            return {
                "architecture": machine,
                "disassembly_supported": False,
                "entrypoint": symbols["entrypoint"],
                "instructions": [],
                "disassembly_truncated": False,
                "symbols": symbols,
                "strings": strings,
                "strings_truncated": strings_truncated,
            }

        sections = self._executable_sections(binary)
        ordered = self._entrypoint_first(sections, entrypoint)
        instructions, disassembly_truncated = self._disassemble_code(ordered, *arch_mode)
        return {
            "architecture": machine,
            "disassembly_supported": True,
            "entrypoint": symbols["entrypoint"],
            "instructions": instructions,
            "disassembly_truncated": disassembly_truncated,
            "symbols": symbols,
            "strings": strings,
            "strings_truncated": strings_truncated,
        }

    @staticmethod
    def _machine_name(binary: Any) -> str:
        if isinstance(binary, lief.PE.Binary):
            return str(binary.header.machine).split(".")[-1]
        if isinstance(binary, lief.ELF.Binary):
            return str(binary.header.machine_type).split(".")[-1]
        if isinstance(binary, lief.MachO.Binary):
            return str(binary.header.cpu_type).split(".")[-1]
        return "UNKNOWN"

    @staticmethod
    def _capstone_arch(binary: Any, machine: str) -> tuple[int, int] | None:
        normalized = machine.upper()
        if normalized in {"AMD64", "X86_64"}:
            return capstone.CS_ARCH_X86, capstone.CS_MODE_64
        if normalized in {"I386", "X86"}:
            return capstone.CS_ARCH_X86, capstone.CS_MODE_32
        if normalized in {"ARM64", "AARCH64"}:
            return capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM
        if normalized == "ARM":
            return capstone.CS_ARCH_ARM, capstone.CS_MODE_ARM
        if isinstance(binary, lief.ELF.Binary) and "64" in str(binary.header.identity_class) and "X86" in normalized:
            return capstone.CS_ARCH_X86, capstone.CS_MODE_64
        return None

    def _function_records(self, items: Any) -> tuple[list[dict[str, Any]], bool]:
        records: list[dict[str, Any]] = []
        source = list(items)
        for item in source[: self.max_function_records]:
            name = getattr(item, "name", None)
            address = int(getattr(item, "address", 0))
            size = int(getattr(item, "size", 0))
            record: dict[str, Any] = {"address": f"0x{address:x}", "size": size}
            if isinstance(name, str) and name:
                record["name"] = name[:255]
            records.append(record)
        return records, len(source) > self.max_function_records

    def _executable_sections(self, binary: Any) -> list[tuple[str, int, bytes]]:
        sections: list[tuple[str, int, bytes]] = []
        base = int(binary.optional_header.imagebase) if isinstance(binary, lief.PE.Binary) else 0
        for section in list(binary.sections)[: self.max_sections]:
            if isinstance(binary, lief.PE.Binary):
                executable = any("MEM_EXECUTE" in str(v) for v in section.characteristics_lists)
            elif isinstance(binary, lief.ELF.Binary):
                executable = "EXECINSTR" in str(getattr(section, "flags_list", []))
            else:
                executable = True
            if not executable:
                continue
            raw_content = bytes(getattr(section, "content", b""))
            if not raw_content:
                continue
            vaddr = int(getattr(section, "virtual_address", 0))
            address = base + vaddr if isinstance(binary, lief.PE.Binary) else vaddr
            sections.append((str(section.name)[:255], address, raw_content[: self.max_disassembly_bytes]))
        return sections

    @staticmethod
    def _entrypoint_first(
        sections: list[tuple[str, int, bytes]], entrypoint: int
    ) -> list[tuple[str, int, bytes]]:
        if not entrypoint:
            return sections
        prioritized: list[tuple[str, int, bytes]] = []
        rest: list[tuple[str, int, bytes]] = []
        for name, start, content in sections:
            end = start + len(content)
            if start <= entrypoint < end:
                offset = entrypoint - start
                prioritized.append((name, entrypoint, content[offset:]))
            else:
                rest.append((name, start, content))
        return prioritized + rest

    def _disassemble_code(
        self, sections: list[tuple[str, int, bytes]], arch: int, mode: int
    ) -> tuple[list[dict[str, str]], bool]:
        md = capstone.Cs(arch, mode)
        instructions: list[dict[str, str]] = []
        remaining_bytes = self.max_disassembly_bytes
        truncated = False
        for section_name, address, content in sections:
            if remaining_bytes <= 0 or len(instructions) >= self.max_disassembly_instructions:
                truncated = True
                break
            if len(content) > remaining_bytes:
                data = content[:remaining_bytes]
                truncated = True
            else:
                data = content
            for instruction in md.disasm(data, address):
                if len(instructions) >= self.max_disassembly_instructions:
                    truncated = True
                    break
                instructions.append({
                    "section": section_name,
                    "address": f"0x{instruction.address:x}",
                    "bytes": instruction.bytes.hex(),
                    "mnemonic": instruction.mnemonic,
                    "operands": instruction.op_str,
                })
            remaining_bytes -= len(data)
        return instructions, truncated

    def _extract_strings(self, raw: bytes, limit: int) -> tuple[list[dict[str, str]], bool]:
        matches: list[dict[str, str]] = []
        truncated = False
        patterns = (
            (re.compile(rb"[\x20-\x7e]{%d,%d}" % (self.min_string_length, self.max_string_length)), "ascii"),
            (
                re.compile(rb"(?:[\x20-\x7e]\x00){%d,%d}" % (self.min_string_length, self.max_string_length)),
                "utf-16le",
            ),
        )
        for pattern, encoding in patterns:
            encoding_matches = 0
            for match in pattern.finditer(raw):
                if encoding_matches >= limit + 1:
                    truncated = True
                    break
                try:
                    value = match.group().decode(encoding, errors="strict")
                except UnicodeDecodeError:
                    continue
                matches.append({"offset": f"0x{match.start():x}", "encoding": encoding, "value": value})
                encoding_matches += 1
        matches.sort(key=lambda item: int(item["offset"], 16))
        return matches[:limit], truncated or len(matches) > limit

    def _pe_metadata(self, binary: lief.PE.Binary) -> dict[str, Any]:
        optional = binary.optional_header
        machine = str(binary.header.machine).split(".")[-1]
        imports = []
        for library in list(binary.imports)[: self.max_libraries]:
            imports.append({
                "name": library.name[:255],
                "symbols": [
                    symbol.name[:255] if symbol.name else f"ordinal:{symbol.ordinal}"
                    for symbol in list(library.entries)[: self.max_symbols_per_library]
                ],
            })
        return {
            "format": "PE",
            "architecture": machine,
            "bits": 64 if "64" in machine else 32,
            "entrypoint_rva": int(optional.addressof_entrypoint),
            "image_base": int(optional.imagebase),
            "subsystem": str(optional.subsystem).split(".")[-1],
            "dll_characteristics": [
                str(getattr(value, "name", "") or str(value).split(".")[-1])
                for value in optional.dll_characteristics_lists
            ],
            "sections": [self._section(section) for section in list(binary.sections)[: self.max_sections]],
            "imports": imports,
            "truncated_sections": len(binary.sections) > self.max_sections,
            "truncated_libraries": len(binary.imports) > self.max_libraries,
        }

    def _elf_metadata(self, binary: lief.ELF.Binary) -> dict[str, Any]:
        libraries = list(binary.libraries)[: self.max_libraries]
        identity_class = str(binary.header.identity_class).split(".")[-1]
        return {
            "format": "ELF",
            "architecture": str(binary.header.machine_type).split(".")[-1],
            "bits": 64 if "64" in identity_class else 32,
            "entrypoint": int(binary.entrypoint),
            "interpreter": binary.interpreter or None,
            "libraries": [str(name)[:255] for name in libraries],
            "sections": [self._section(section) for section in list(binary.sections)[: self.max_sections]],
            "truncated_sections": len(binary.sections) > self.max_sections,
            "truncated_libraries": len(binary.libraries) > self.max_libraries,
        }

    def _macho_metadata(self, binary: lief.MachO.Binary) -> dict[str, Any]:
        libraries = list(binary.libraries)[: self.max_libraries]
        return {
            "format": "Mach-O",
            "architecture": str(binary.header.cpu_type).split(".")[-1],
            "bits": 64 if "64" in str(binary.header.cpu_type) else 32,
            "entrypoint": int(binary.entrypoint),
            "libraries": [str(name)[:255] for name in libraries],
            "sections": [self._section(section) for section in list(binary.sections)[: self.max_sections]],
            "truncated_sections": len(binary.sections) > self.max_sections,
            "truncated_libraries": len(binary.libraries) > self.max_libraries,
        }

    @staticmethod
    def _section(section: Any) -> dict[str, Any]:
        pe_section = isinstance(section, lief.PE.Section)
        raw_bytes = bytes(getattr(section, "content", b""))[:1_000_000]
        writable = (
            any("MEM_WRITE" in str(value) for value in section.characteristics_lists)
            if pe_section
            else None
        )
        return {
            "name": str(section.name)[:255],
            "virtual_size": int(getattr(section, "virtual_size", getattr(section, "size", 0))),
            "file_size": int(getattr(section, "sizeof_raw_data", getattr(section, "size", 0))),
            "entropy": _shannon_entropy(raw_bytes),
            "executable": any("MEM_EXECUTE" in str(value) for value in section.characteristics_lists)
            if pe_section
            else None,
            "writable": writable,
        }
