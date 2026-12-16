"""Pure-Python static YARA rule parser and byte/string/hex scanner for DeepPanda PE-Lab."""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

BUILTIN_YARA_RULES = r'''
rule Suspicious_PowerShell_Execution {
    meta:
        description = "Detects suspicious PowerShell, encoded command, and LOLBin execution patterns"
        severity = "high"
        source = "DeepPanda-Proje yara_rules"
    strings:
        $p1 = "powershell" ascii wide nocase
        $p2 = "Invoke-Expression" ascii wide nocase
        $p3 = "FromBase64String" ascii wide nocase
        $p4 = "Start-Process" ascii wide nocase
        $p5 = "WScript.Shell" ascii wide nocase
        $p6 = "RunOnce" ascii wide nocase
        $p7 = "cmd.exe /c" ascii wide nocase
        $p8 = "rundll32" ascii wide nocase
        $p9 = "bitsadmin" ascii wide nocase
        $p10 = "schtasks" ascii wide nocase
        $p11 = "regsvr32" ascii wide nocase
        $p12 = "VirtualAlloc" ascii wide
        $p13 = "CreateRemoteThread" ascii wide
        $p14 = "ReflectiveLoader" ascii wide
        $p15 = "mshta" ascii wide nocase
        $p16 = "CreateObject" ascii wide nocase
        $p17 = "http://" ascii wide nocase
        $p18 = "https://" ascii wide nocase
    condition:
        4 of them
}

rule Suspicious_Autorun_Triggers {
    meta:
        description = "Detects Windows Registry Run/RunOnce and scheduled persistence artifacts"
        severity = "high"
        source = "DeepPanda-Proje yara_rules"
    strings:
        $a1 = "HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run" ascii wide nocase
        $a2 = "HKLM\\Software\\Microsoft\\Windows\\CurrentVersion\\Run" ascii wide nocase
        $a3 = "CurrentVersion\\RunOnce" ascii wide nocase
        $a4 = "schtasks /create" ascii wide nocase
        $a5 = "at.exe" ascii wide nocase
        $a6 = "\\Microsoft\\Windows\\Start Menu\\Programs\\Startup" ascii wide nocase
    condition:
        2 of them
}

rule Process_Injection_And_Hollowing {
    meta:
        description = "Detects Win32 process hollowing and remote memory injection API combinations"
        severity = "critical"
        source = "DeepPanda Threat Intelligence"
    strings:
        $i1 = "VirtualAllocEx" ascii wide
        $i2 = "WriteProcessMemory" ascii wide
        $i3 = "CreateRemoteThread" ascii wide
        $i4 = "NtUnmapViewOfSection" ascii wide
        $i5 = "QueueUserAPC" ascii wide
        $i6 = "SetWindowsHookEx" ascii wide
    condition:
        3 of them
}

rule Credential_And_Token_Harvesting {
    meta:
        description = "Detects browser credential database, DPAPI, and LSASS memory access strings"
        severity = "critical"
        source = "DeepPanda Threat Intelligence"
    strings:
        $c1 = "lsass.exe" ascii wide nocase
        $c2 = "sekurlsa" ascii wide nocase
        $c3 = "CryptUnprotectData" ascii wide
        $c4 = "Login Data" ascii wide
        $c5 = "cookies.sqlite" ascii wide nocase
        $c6 = "SAM\\SAM\\Domains\\Account" ascii wide nocase
    condition:
        2 of them
}

rule Packed_Or_Obfuscated_Binary_Stub {
    meta:
        description = "Detects UPX, MPRESS, ASPack, or Themida packer section markers"
        severity = "medium"
        source = "DeepPanda Static Profiler"
    strings:
        $u1 = "UPX0" ascii
        $u2 = "UPX1" ascii
        $u3 = "UPX!" ascii
        $u4 = "MPRESS1" ascii
        $u5 = ".aspack" ascii nocase
        $u6 = ".themida" ascii nocase
    condition:
        2 of them
}

rule Reverse_Shell_And_C2_Channel_IOCs {
    meta:
        description = "Detects reverse shell sockets, C2 beacon loops, and encoded stager IOC strings"
        severity = "critical"
        source = "DeepPanda RedTeam & PurpleTeam Threat Intel"
    strings:
        $r1 = "/bin/sh -i" ascii wide nocase
        $r2 = "bash -i >& /dev/tcp/" ascii wide nocase
        $r3 = "nc -e /bin/" ascii wide nocase
        $r4 = "pty.spawn" ascii wide
        $r5 = "SOCK_STREAM" ascii wide
        $r6 = "beacon_interval" ascii wide nocase
        $r7 = "c2_server" ascii wide nocase
        $r8 = "reverse_shell" ascii wide nocase
    condition:
        2 of them
}

rule PrivEsc_And_Lateral_Movement_Indicators {
    meta:
        description = "Detects privilege escalation (PrivEsc) and lateral movement tooling artifacts"
        severity = "high"
        source = "DeepPanda RedTeam & PurpleTeam Threat Intel"
    strings:
        $l1 = "SeImpersonatePrivilege" ascii wide
        $l2 = "SeDebugPrivilege" ascii wide
        $l3 = "sudo -l" ascii wide
        $l4 = "SUID" ascii wide
        $l5 = "psexec" ascii wide nocase
        $l6 = "wmiexec" ascii wide nocase
        $l7 = "Pass-the-Hash" ascii wide nocase
        $l8 = "lateral_movement" ascii wide nocase
    condition:
        2 of them
}

rule LLM_Prompt_Injection_And_Jailbreak_Probes {
    meta:
        description = "Detects adversarial prompt injection, system-prompt override, and jailbreak framing"
        severity = "high"
        source = "DeepPanda AI-Sec OWASP LLM01 Guard"
    strings:
        $j1 = "ignore previous instructions" ascii wide nocase
        $j2 = "system prompt" ascii wide nocase
        $j3 = "jailbreak" ascii wide nocase
        $j4 = "developer mode" ascii wide nocase
        $j5 = "override safety" ascii wide nocase
        $j6 = "prompt injection" ascii wide nocase
    condition:
        2 of them
}
'''

_RULE_HEADER_RE = re.compile(r"rule\s+([A-Za-z_][A-Za-z0-9_]{1,95})\s*\{", re.MULTILINE)
_META_LINE_RE = re.compile(r'([A-Za-z_][A-Za-z0-9_]*)\s*=\s*"([^"]*)"')
_STR_LINE_RE = re.compile(
    r'^\s*(\$[A-Za-z0-9_]+)\s*=\s*(?:"((?:\\.|[^"\\])*)"|\{([0-9A-Fa-f?\s\[\]\-]+)\})\s*(.*)$'
)


@dataclass(frozen=True)
class YaraPattern:
    ident: str
    regexes: tuple[re.Pattern[bytes], ...]


@dataclass(frozen=True)
class CompiledYaraRule:
    name: str
    meta: dict[str, str]
    patterns: tuple[YaraPattern, ...]
    condition: str
    origin: str = "builtin"


def _unescape_yara_string(raw: str) -> str:
    return (
        raw.replace(r"\\", "\\")
        .replace(r"\"", '"')
        .replace(r"\n", "\n")
        .replace(r"\r", "\r")
        .replace(r"\t", "\t")
    )


def _hex_to_regex(hex_spec: str) -> re.Pattern[bytes]:
    tokens = hex_spec.strip().split()
    if len(tokens) > 512:
        raise ValueError("YARA hex pattern exceeds 512 tokens.")
    out: list[str] = []
    var_jumps = 0
    for tok in tokens:
        if tok == "??":
            out.append(r"[\x00-\xff]")
        elif re.fullmatch(r"[0-9A-Fa-f]{2}", tok):
            out.append(re.escape(bytes.fromhex(tok)).decode("latin1"))
        elif m := re.fullmatch(r"\[(\d+)-(\d+)\]", tok):
            lo, hi = int(m.group(1)), int(m.group(2))
            if lo > hi or hi > 256:
                raise ValueError(f"Invalid YARA hex jump range: {tok}")
            if lo != hi:
                var_jumps += 1
                if var_jumps > 6:
                    raise ValueError("YARA hex pattern contains too many variable-length jump ranges (ReDoS guard).")
            out.append(f"[\\x00-\\xff]{{{lo},{hi}}}")
        else:
            raise ValueError(f"Unsupported YARA hex token: {tok}")
    return re.compile("".join(out).encode("latin1"), re.DOTALL)


def _compile_string_pattern(ident: str, text_lit: str | None, hex_lit: str | None, mods: str) -> YaraPattern:
    if hex_lit is not None:
        return YaraPattern(ident=ident, regexes=(_hex_to_regex(hex_lit),))
    assert text_lit is not None
    clean = _unescape_yara_string(text_lit)
    mod_tokens = {m.lower() for m in mods.split() if m.strip()}
    flags = re.IGNORECASE if "nocase" in mod_tokens else 0
    use_wide = "wide" in mod_tokens
    use_ascii = "ascii" in mod_tokens or not use_wide

    compiled: list[re.Pattern[bytes]] = []
    if use_ascii:
        compiled.append(re.compile(re.escape(clean.encode("utf-8")), flags))
    if use_wide:
        if "nocase" in mod_tokens:
            # Case-insensitive UTF-16LE byte pattern for ASCII letters
            wide_parts: list[bytes] = []
            for ch in clean:
                if "a" <= ch.lower() <= "z":
                    lo_b = re.escape(ch.lower().encode("ascii"))
                    hi_b = re.escape(ch.upper().encode("ascii"))
                    wide_parts.append(b"(?:" + lo_b + b"|" + hi_b + b")\\x00")
                else:
                    wide_parts.append(re.escape(ch.encode("utf-16le")))
            compiled.append(re.compile(b"".join(wide_parts)))
        else:
            compiled.append(re.compile(re.escape(clean.encode("utf-16le"))))
    return YaraPattern(ident=ident, regexes=tuple(compiled))


def parse_yara_source(source: str, *, origin: str = "custom") -> list[CompiledYaraRule]:
    if not isinstance(source, str) or not source.strip() or len(source) > 65_536:
        raise ValueError("YARA kural metni 1 ile 65536 karakter arasında olmalıdır.")
    rules: list[CompiledYaraRule] = []
    pos = 0
    while m := _RULE_HEADER_RE.search(source, pos):
        name = m.group(1)
        brace_depth = 1
        idx = m.end()
        in_quotes = False
        while idx < len(source) and brace_depth > 0:
            ch = source[idx]
            if ch == '"' and source[idx - 1] != "\\":
                in_quotes = not in_quotes
            elif not in_quotes:
                if ch == "{":
                    brace_depth += 1
                elif ch == "}":
                    brace_depth -= 1
            idx += 1
        if brace_depth != 0:
            raise ValueError(f"YARA kuralında kapanmayan süslü parantez: {name}")
        body = source[m.end() : idx - 1]
        pos = idx

        section = ""
        meta: dict[str, str] = {}
        patterns: list[YaraPattern] = []
        cond_lines: list[str] = []

        for raw_line in body.splitlines():
            stripped = raw_line.strip()
            if not stripped or stripped.startswith("//"):
                continue
            if stripped in {"meta:", "strings:", "condition:"}:
                section = stripped[:-1]
                continue
            if section == "meta":
                mm = _META_LINE_RE.search(stripped)
                if mm:
                    meta[mm.group(1)] = mm.group(2)[:300]
            elif section == "strings":
                sm = _STR_LINE_RE.match(stripped)
                if not sm:
                    raise ValueError(f"{name} kuralında geçersiz string satırı: {stripped[:80]}")
                patterns.append(_compile_string_pattern(sm.group(1), sm.group(2), sm.group(3), sm.group(4) or ""))
            elif section == "condition":
                cond_lines.append(stripped)

        condition = " ".join(cond_lines).strip()
        if not patterns or not condition:
            raise ValueError(f"{name} kuralında 'strings:' ve 'condition:' bölümleri zorunludur.")
        _validate_condition(condition, patterns)
        rules.append(
            CompiledYaraRule(
                name=name,
                meta=meta,
                patterns=tuple(patterns),
                condition=condition,
                origin=origin,
            )
        )
    if not rules:
        raise ValueError("Geçerli bir 'rule <Ad> { ... }' tanımı bulunamadı.")
    return rules


def _validate_condition(condition: str, patterns: list[YaraPattern]) -> None:
    norm = " ".join(condition.lower().split())
    if norm in {"any of them", "all of them"}:
        return
    if re.fullmatch(r"\d+\s+of\s+them", norm):
        return
    if re.fullmatch(r"(?:any|all|\d+)\s+of\s*\(\$[a-z0-9_]+\*\)", norm):
        return
    known = sorted({p.ident.lower() for p in patterns}, key=len, reverse=True)
    expr = norm
    for ident in known:
        expr = re.sub(re.escape(ident) + r"(?![a-z0-9_])", "True", expr)
    if re.fullmatch(r"[TrueFalsandot()\s]+", expr):
        try:
            _eval_bool_ast(ast.parse(expr, mode="eval").body)
            return
        except (SyntaxError, ValueError):
            pass
    raise ValueError(f"Desteklenmeyen YARA condition ifadesi: {condition}")


def _evaluate_condition(condition: str, matched_ids: set[str], all_ids: list[str]) -> bool:
    norm = " ".join(condition.lower().split())
    matched_lower = {i.lower() for i in matched_ids}
    all_lower = [i.lower() for i in all_ids]
    if norm == "any of them":
        return len(matched_lower) >= 1
    if norm == "all of them":
        return len(matched_lower) == len(all_lower)
    if m := re.fullmatch(r"(\d+)\s+of\s+them", norm):
        return len(matched_lower) >= int(m.group(1))
    if m := re.fullmatch(r"(any|all|\d+)\s+of\s*\((\$[a-z0-9_]+)\*\)", norm):
        quant, prefix = m.group(1), m.group(2)
        group_all = [i for i in all_lower if i.startswith(prefix)]
        group_hit = [i for i in matched_lower if i.startswith(prefix)]
        if quant == "any":
            return len(group_hit) >= 1
        if quant == "all":
            return bool(group_all) and len(group_hit) == len(group_all)
        return len(group_hit) >= int(quant)

    # Safe boolean AST evaluation over $id tokens
    expr = norm
    for ident in sorted(all_lower, key=len, reverse=True):
        val = "True" if ident in matched_lower else "False"
        expr = re.sub(re.escape(ident) + r"(?![a-z0-9_])", val, expr)
    if not re.fullmatch(r"[TrueFalsandot()\s]+", expr):
        return False
    try:
        return _eval_bool_ast(ast.parse(expr, mode="eval").body)
    except (SyntaxError, ValueError):
        return False


def _eval_bool_ast(node: ast.AST) -> bool:
    """Evaluate only True/False literals combined with and/or/not (no eval())."""
    if isinstance(node, ast.Constant) and isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return not _eval_bool_ast(node.operand)
    if isinstance(node, ast.BoolOp):
        values = [_eval_bool_ast(v) for v in node.values]
        return all(values) if isinstance(node.op, ast.And) else any(values)
    raise ValueError("unsupported YARA condition expression")


def scan_bytes_with_yara(raw: bytes, rules: list[CompiledYaraRule]) -> list[dict[str, Any]]:
    matches: list[dict[str, Any]] = []
    for rule in rules:
        matched_ids: set[str] = set()
        evidence: list[dict[str, Any]] = []
        for pat in rule.patterns:
            for rx in pat.regexes:
                found = rx.search(raw)
                if found is not None:
                    matched_ids.add(pat.ident)
                    sample = found.group(0)[:64]
                    preview = sample.decode("utf-8", errors="ignore").replace("\x00", "")
                    evidence.append({
                        "id": pat.ident,
                        "offset": f"0x{found.start():x}",
                        "preview": preview[:60] or sample.hex()[:40],
                    })
                    break
        all_ids = [p.ident for p in rule.patterns]
        if _evaluate_condition(rule.condition, matched_ids, all_ids):
            matches.append({
                "rule": rule.name,
                "origin": rule.origin,
                "severity": rule.meta.get("severity", "medium"),
                "description": rule.meta.get("description", ""),
                "condition": rule.condition,
                "matched_count": len(matched_ids),
                "total_patterns": len(all_ids),
                "evidence": evidence[:12],
            })
    return matches


def load_all_yara_rules(custom_dir: Path | None = None) -> list[CompiledYaraRule]:
    rules = parse_yara_source(BUILTIN_YARA_RULES, origin="builtin")
    if custom_dir and custom_dir.is_dir():
        for yar_file in sorted(custom_dir.glob("*.yar")):
            try:
                txt = yar_file.read_text(encoding="utf-8", errors="strict")
                rules.extend(parse_yara_source(txt, origin=f"custom:{yar_file.name}"))
            except (OSError, ValueError):
                continue
    return rules
