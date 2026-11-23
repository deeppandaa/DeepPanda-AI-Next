from __future__ import annotations

import ast
import base64
import binascii
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

import capstone
import lief
from app.plugins.contracts import PluginManifest

_SAFE_TARGET_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
_WINDOWS_RESERVED = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}


class BinaryAnalysisApprovalRequired(Exception):
    pass


class BinaryAnalysisPlugin:
    manifest = PluginManifest(
        plugin_id="binary_analysis",
        display_name="Static Binary Analysis & Re-Engineering",
        description="Onaylı yerel PE/ELF/Mach-O dosyalarından metadata çıkarır ve temiz oda (clean-room) tersine mühendislikle modern klonunu sentezler.",
        actions=("inspect", "reengineer_spec", "clone_software"),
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

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action == "inspect":
            return self._inspect(payload)
        if action == "reengineer_spec":
            return self._reengineer_spec(payload)
        if action == "clone_software":
            return self._clone_software(payload)
        raise ValueError(f"Unsupported binary analysis action: {action}")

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

    def _reengineer_spec(self, payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("approved") is not True:
            raise BinaryAnalysisApprovalRequired("Re-engineering specification requires approved=true.")
        raw_meta = payload.get("metadata")
        if raw_meta is not None and not isinstance(raw_meta, dict):
            raise ValueError("metadata bir nesne (dict) olmalıdır.")
        meta = raw_meta if raw_meta is not None else self._inspect(payload)["metadata"]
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
            *(
                str(imp["name"])
                for imp in raw_imports
                if isinstance(imp, dict) and imp.get("name")
            ),
        ]

        # 1. Subsystem / UI tespiti
        subsystem = str(meta.get("subsystem", "console")).lower()
        is_gui = (
            "gui" in subsystem
            or any(lib.lower().startswith("user32") for lib in libraries)
            or any("windows.forms" in s.lower() or "pyside" in s.lower() for s in strings)
        )

        # 2. Yetenek tespiti
        caps: list[str] = []
        if any(lib.lower().startswith(("ws2_32", "wininet", "winhttp", "libcurl")) for lib in libraries):
            caps.append("network_communication")
        if any(lib.lower().startswith(("gdi32", "d3d", "opengl")) for lib in libraries):
            caps.append("graphics_rendering")
        if any(lib.lower().startswith(("advapi32", "crypt32", "libcrypto")) for lib in libraries):
            caps.append("cryptography_or_security")
        if any(lib.lower().startswith("mscoree") for lib in libraries):
            caps.append("dotnet_managed_assembly")
        if not caps:
            caps.append("file_or_data_processing")

        # 3. Anlamlı string ve parametre tespiti
        flags = [s for s in strings if s.startswith(("-", "/")) and 2 <= len(s) < 30][:10]
        prompts = [s for s in strings if any(k in s.lower() for k in ("error", "success", "usage", "help", "press"))][:10]

        raw_filename = payload.get("filename")
        stem = Path(raw_filename).stem if isinstance(raw_filename, str) and raw_filename.strip() else "reengineered_app"
        cleaned = re.sub(r"[^a-z0-9_]+", "_", stem.lower()).strip("_")
        if cleaned and cleaned[0].isdigit():
            cleaned = f"app_{cleaned}"
        cleaned = cleaned[:63].rstrip("_")
        if not _SAFE_TARGET_RE.fullmatch(cleaned) or cleaned in _WINDOWS_RESERVED:
            target_name = "reengineered_app"
        else:
            target_name = cleaned

        spec = {
            "target_name": target_name,
            "subsystem": "gui" if is_gui else "console",
            "format": str(meta.get("format", "PE")),
            "detected_capabilities": caps,
            "cli_flags_detected": flags,
            "sample_strings": prompts,
            "suggested_python_stack": ["PySide6"] if is_gui else ["argparse", "rich"],
        }
        return {"status": "specified", "spec": spec}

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
        base_projects = (Path(os.getenv("AI_DATA_DIR", "/data")) / "projects").resolve()
        projects_dir = (base_projects / target_name).resolve()
        if not projects_dir.is_relative_to(base_projects) or projects_dir == base_projects:
            raise ValueError("Geçersiz klon hedef dizini.")
        projects_dir.mkdir(parents=True, exist_ok=True)

        is_gui = spec.get("subsystem") == "gui"
        caps = [str(c) for c in spec.get("detected_capabilities", []) if isinstance(c, str)]
        raw_flags = [str(f) for f in spec.get("cli_flags_detected", []) if isinstance(f, str)]
        safe_flags: list[str] = []
        seen_dests = {"help", "version"}
        for flg in raw_flags:
            m = re.fullmatch(r"--?([a-zA-Z][a-zA-Z0-9_-]{1,24})", flg.strip())
            if m:
                dest = m.group(1).lower().replace("-", "_")
                if dest not in seen_dests:
                    seen_dests.add(dest)
                    safe_flags.append(f"--{m.group(1).lower()}")

        caps_literal = json.dumps(caps, ensure_ascii=False)
        title_str = json.dumps(f"{target_name.replace('_', ' ').title()} (Modern Clean Clone)", ensure_ascii=False)

        if is_gui:
            app_code = (
                f'"""Modern Clean-Room Clone of {target_name} (PySide6 GUI)"""\n'
                f"from __future__ import annotations\n\n"
                f"import sys\n"
                f"from PySide6.QtWidgets import QApplication, QLabel, QMainWindow, QVBoxLayout, QWidget\n\n"
                f"CAPABILITIES: list[str] = {caps_literal}\n\n"
                f"def describe_capabilities() -> str:\n"
                f'    return ", ".join(CAPABILITIES) if CAPABILITIES else "standard"\n\n'
                f"class MainWindow(QMainWindow):\n"
                f"    def __init__(self) -> None:\n"
                f"        super().__init__()\n"
                f"        self.setWindowTitle({title_str})\n"
                f"        self.resize(640, 420)\n"
                f"        widget = QWidget()\n"
                f"        layout = QVBoxLayout(widget)\n"
                f'        layout.addWidget(QLabel("Temiz oda (Clean-Room) yöntemiyle yeniden üretilmiş modern arayüz."))\n'
                f'        layout.addWidget(QLabel(f"Algılanan yetenekler: {{describe_capabilities()}}"))\n'
                f"        self.setCentralWidget(widget)\n\n"
                f'if __name__ == "__main__":\n'
                f"    app = QApplication(sys.argv)\n"
                f"    window = MainWindow()\n"
                f"    window.show()\n"
                f"    sys.exit(app.exec())\n"
            )
            test_code = (
                "import unittest\n"
                "import app\n\n"
                "class TestClone(unittest.TestCase):\n"
                "    def test_capabilities_metadata(self) -> None:\n"
                "        self.assertIsInstance(app.CAPABILITIES, list)\n"
                "        self.assertTrue(len(app.describe_capabilities()) > 0)\n\n"
                'if __name__ == "__main__":\n'
                "    unittest.main()\n"
            )
        else:
            flag_lines = "".join(
                f"    parser.add_argument({json.dumps(flag)}, action='store_true', help='Re-engineered flag {flag}')\n"
                for flag in safe_flags[:8]
            )
            app_code = (
                f'"""Modern Clean-Room Clone of {target_name} (CLI)"""\n'
                f"from __future__ import annotations\n\n"
                f"import argparse\n\n"
                f"CAPABILITIES: list[str] = {caps_literal}\n\n"
                f"def build_parser() -> argparse.ArgumentParser:\n"
                f'    parser = argparse.ArgumentParser(description="Clean-room re-engineered clone of {target_name}")\n'
                f'    parser.add_argument("--version", action="version", version="{target_name} 1.0.0 (Clean-Room)")\n'
                f"{flag_lines}"
                f"    return parser\n\n"
                f"def main(argv: list[str] | None = None) -> int:\n"
                f"    parser = build_parser()\n"
                f"    _args = parser.parse_args(argv)\n"
                f'    print("=== {target_name} Clean Clone Calisiyor ===")\n'
                f"    return 0\n\n"
                f'if __name__ == "__main__":\n'
                f"    raise SystemExit(main())\n"
            )
            test_code = (
                "import unittest\n"
                "import app\n\n"
                "class TestClone(unittest.TestCase):\n"
                "    def test_cli_runs_cleanly(self) -> None:\n"
                "        self.assertEqual(app.main([]), 0)\n"
                "        self.assertIsInstance(app.CAPABILITIES, list)\n\n"
                'if __name__ == "__main__":\n'
                "    unittest.main()\n"
            )

        ast.parse(app_code)
        ast.parse(test_code)

        (projects_dir / "app.py").write_text(app_code, encoding="utf-8")
        (projects_dir / "test_app.py").write_text(test_code, encoding="utf-8")
        (projects_dir / "README.md").write_text(f"# {target_name} Clean-Room Re-engineered Clone\n\nBu proje DeepPanda Binary Analysis & Re-Engineering motoru tarafından temiz oda yöntemiyle üretilmiştir.\n", encoding="utf-8")

        return {
            "status": "cloned",
            "project_name": target_name,
            "path": str(projects_dir),
            "files": ["app.py", "test_app.py", "README.md"],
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
            "functions_truncated": functions_truncated,
            "exports": exports,
            "exports_truncated": exports_truncated,
        }
        if "AMD64" in machine or "X86_64" in machine:
            architecture, mode, architecture_name = capstone.CS_ARCH_X86, capstone.CS_MODE_64, "x86_64"
        elif any(name in machine for name in ("I386", "I486", "I586", "I686", "X86")):
            architecture, mode, architecture_name = capstone.CS_ARCH_X86, capstone.CS_MODE_32, "x86"
        elif "ARM64" in machine or "AARCH64" in machine:
            architecture, mode, architecture_name = capstone.CS_ARCH_ARM64, capstone.CS_MODE_LITTLE_ENDIAN, "arm64"
        else:
            return {
                "supported": False,
                "architecture": machine or "unknown",
                "reason": "Instruction decoding is unavailable for this architecture.",
                "instructions": [],
                "strings": strings,
                "strings_truncated": strings_truncated,
                **symbols,
            }

        sections = self._entrypoint_first(self._executable_sections(binary), entrypoint)
        instructions, disassembly_truncated = self._disassemble_code(sections, architecture, mode)
        return {
            "supported": True,
            "architecture": architecture_name,
            "instructions": instructions,
            "disassembly_truncated": disassembly_truncated,
            "strings": strings,
            "strings_truncated": strings_truncated,
            **symbols,
        }

    def _function_records(self, functions: Any) -> tuple[list[dict[str, Any]], bool]:
        records = []
        truncated = False
        for index, function in enumerate(functions):
            if index >= self.max_function_records:
                truncated = True
                break
            name = getattr(function, "name", None)
            records.append({
                "name": name[:255] if isinstance(name, str) and name else None,
                "address": f"0x{int(function.address):x}",
                "size": int(function.size),
            })
        return records, truncated

    @staticmethod
    def _entrypoint_first(
        sections: list[tuple[str, int, bytes]], entrypoint: int
    ) -> list[tuple[str, int, bytes]]:
        for index, (name, address, content) in enumerate(sections):
            offset = entrypoint - address
            if 0 <= offset < len(content):
                return [(name, entrypoint, content[offset:]), *sections[:index], *sections[index + 1 :]]
        return sections

    @staticmethod
    def _machine_name(binary: Any) -> str:
        if isinstance(binary, lief.PE.Binary):
            value = binary.header.machine
        elif isinstance(binary, lief.ELF.Binary):
            value = binary.header.machine_type
        elif isinstance(binary, lief.MachO.Binary):
            value = binary.header.cpu_type
        else:
            return ""
        return str(value).split(".")[-1].upper()

    @staticmethod
    def _executable_sections(binary: Any) -> list[tuple[str, int, bytes]]:
        sections = []
        for section in binary.sections:
            if isinstance(binary, lief.PE.Binary):
                executable = any("MEM_EXECUTE" in str(value) for value in section.characteristics_lists)
                address = int(binary.optional_header.imagebase) + int(section.virtual_address)
            elif isinstance(binary, lief.ELF.Binary):
                executable = section.has(lief.ELF.Section.FLAGS.EXECINSTR)
                address = int(section.virtual_address)
            else:
                executable = section.has(lief.MachO.Section.FLAGS.PURE_INSTRUCTIONS) or section.has(
                    lief.MachO.Section.FLAGS.SOME_INSTRUCTIONS
                )
                address = int(section.virtual_address)
            content = bytes(section.content)
            if executable and content:
                sections.append((str(section.name)[:255], address, content))
        return sections

    def _disassemble_code(
        self,
        sections: list[tuple[str, int, bytes]],
        architecture: int,
        mode: int,
    ) -> tuple[list[dict[str, str]], bool]:
        decoder = capstone.Cs(architecture, mode)
        instructions: list[dict[str, str]] = []
        remaining_bytes = self.max_disassembly_bytes
        truncated = sum(len(content) for _, _, content in sections) > remaining_bytes
        for section_name, address, content in sections:
            if remaining_bytes <= 0 or len(instructions) >= self.max_disassembly_instructions:
                truncated = True
                break
            data = content[:remaining_bytes]
            for instruction in decoder.disasm(data, address):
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
                "symbols": [symbol.name[:255] if symbol.name else f"ordinal:{symbol.ordinal}" for symbol in list(library.entries)[: self.max_symbols_per_library]],
            })
        return {
            "format": "PE",
            "architecture": machine,
            "bits": 64 if "64" in machine else 32,
            "entrypoint_rva": int(optional.addressof_entrypoint),
            "image_base": int(optional.imagebase),
            "subsystem": str(optional.subsystem).split(".")[-1],
            "dll_characteristics": [str(value).split(".")[-1] for value in optional.dll_characteristics_lists],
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
        return {
            "name": str(section.name)[:255],
            "virtual_size": int(getattr(section, "virtual_size", getattr(section, "size", 0))),
            "file_size": int(getattr(section, "sizeof_raw_data", getattr(section, "size", 0))),
            "executable": any("MEM_EXECUTE" in str(value) for value in section.characteristics_lists)
            if pe_section
            else None,
        }