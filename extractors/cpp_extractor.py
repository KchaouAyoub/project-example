"""
extractors/cpp_extractor.py - Extracteur C/C++ (classes, visibilité, défauts, signatures).
"""

from __future__ import annotations

import hashlib
import re
from typing import Any, Dict, List, Optional, Tuple

from .base import BaseExtractor
from .models import ApiSurface, ClassSymbol, FunctionSymbol, ParamSymbol

_CONTROL_KEYWORDS = {"if", "for", "while", "switch", "catch", "else", "do"}

_CLASS_RE = re.compile(
    r"\b(?P<kind>class|struct)\s+(?P<name>[A-Za-z_]\w*)"
    r"(?:\s*:\s*(?P<bases>[^{;]+))?\s*\{",
    re.MULTILINE,
)

_FUNCTION_RE = re.compile(
    r"(?P<prefix>(?:(?:template\s*<[^;{}]+>\s*)|(?:[\w:<>\~*&]+\s+))+)?"
    r"(?P<name>(?:[\w:]+::)*~?[A-Za-z_]\w*)\s*"
    r"\((?P<params>[^()]*)\)\s*"
    r"(?:const\s*)?(?:noexcept\s*(?:\([^)]*\))?\s*)?(?:override\s*)?(?:final\s*)?\{",
    re.MULTILINE,
)


def _strip_comments(code: str) -> str:
    """Supprime les commentaires en préservant les retours à la ligne (numéros de ligne)."""
    def _repl(match: re.Match) -> str:
        return "\n" * match.group(0).count("\n")

    return re.sub(r"//[^\n]*|/\*.*?\*/", _repl, code, flags=re.DOTALL)


def _line_of(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def _matching_brace(code: str, opening_brace: int) -> int:
    depth = 0
    for idx in range(opening_brace, len(code)):
        if code[idx] == "{":
            depth += 1
        elif code[idx] == "}":
            depth -= 1
            if depth == 0:
                return idx
    return len(code) - 1


def _split_top_level_commas(text: str) -> List[str]:
    parts: List[str] = []
    depth = 0
    start = 0
    for idx, ch in enumerate(text):
        if ch in "<([":
            depth += 1
        elif ch in ">)]":
            depth = max(0, depth - 1)
        elif ch == "," and depth == 0:
            parts.append(text[start:idx].strip())
            start = idx + 1
    tail = text[start:].strip()
    if tail:
        parts.append(tail)
    return parts


def _parse_cpp_params(raw_params: str) -> List[ParamSymbol]:
    stripped = raw_params.strip()
    if not stripped or stripped == "void":
        return []
    result: List[ParamSymbol] = []
    for idx, param in enumerate(_split_top_level_commas(stripped)):
        if "=" in param:
            decl, default_val = param.split("=", 1)
            decl = decl.strip()
            default_val = default_val.strip()
            optional = True
        else:
            decl = param.strip()
            default_val = None
            optional = False

        name_match = re.search(r"([A-Za-z_]\w*)\s*(?:\[.*\])?$", decl)
        p_name = name_match.group(1) if name_match else f"arg{idx}"
        type_match = re.match(r"(.+?)(?:[A-Za-z_]\w*)\s*(?:\[.*\])?$", decl)
        p_type = type_match.group(1).strip() if type_match else decl
        result.append(
            ParamSymbol(
                name=p_name,
                type=p_type,
                default=default_val,
                optional=optional,
                position=idx,
            )
        )
    return result


def _parse_return_type(prefix: str, name: str) -> Tuple[str, bool]:
    cleaned = re.sub(r"\b(?:public|protected|private)\s*:", "", prefix or "")
    cleaned = " ".join(cleaned.split()).strip()
    short = name.split("::")[-1]
    if short.startswith("~"):
        return "destructor", False
    if "::" in name and short == name.split("::")[-2]:
        return "constructor", True
    return (cleaned or "auto"), False


def _visibility_at_offset(class_body: str, offset: int, default_vis: str) -> str:
    vis = default_vis
    for match in re.finditer(r"\b(public|protected|private)\s*:", class_body[:offset]):
        vis = match.group(1)
    return vis


def _parse_bases(raw_bases: Optional[str]) -> List[str]:
    if not raw_bases:
        return []
    bases: List[str] = []
    for item in _split_top_level_commas(raw_bases):
        cleaned = re.sub(r"\b(public|protected|private|virtual)\b", "", item).strip()
        if cleaned:
            bases.append(cleaned)
    return bases


class CppExtractor(BaseExtractor):
    """Extracteur sans dépendance externe pour C/C++ (classes, méthodes, visibilité, défauts)."""

    def extract_surface(self, code: str, filename: str = "<memory>") -> ApiSurface:
        surface = ApiSurface(file=filename, language=self.language_name())
        source = _strip_comments(code)

        # 1. Repérer les classes / structs et leurs plages de positions
        class_spans: List[Tuple[int, int, str, str]] = []  # (start, end, name, default_vis)
        for match in _CLASS_RE.finditer(source):
            cls_name = match.group("name")
            kind = match.group("kind")
            open_idx = match.end() - 1
            close_idx = _matching_brace(source, open_idx)
            default_vis = "public" if kind == "struct" else "private"
            surface.classes.append(
                ClassSymbol(
                    name=cls_name,
                    qualified_name=cls_name,
                    file=filename,
                    line=_line_of(source, match.start()),
                    language=self.language_name(),
                    visibility="public",
                    bases=_parse_bases(match.group("bases")),
                    is_exported_api=True,
                )
            )
            class_spans.append((open_idx, close_idx, cls_name, default_vis))

        # 2. Extraire fonctions et méthodes
        for match in _FUNCTION_RE.finditer(source):
            raw_name = match.group("name")
            short_name = raw_name.split("::")[-1]
            if short_name in _CONTROL_KEYWORDS:
                continue

            open_brace = match.end() - 1
            close_brace = _matching_brace(source, open_brace)
            body_text = source[open_brace : close_brace + 1]
            body_hash = hashlib.sha256(body_text.encode("utf-8")).hexdigest()

            parent_class: Optional[str] = None
            visibility = "public"
            for c_start, c_end, c_name, c_default_vis in class_spans:
                if c_start < match.start("name") < c_end:
                    parent_class = c_name
                    rel_offset = match.start("name") - (c_start + 1)
                    visibility = _visibility_at_offset(
                        source[c_start + 1 : c_end], rel_offset, c_default_vis
                    )
                    break

            if parent_class is None and "::" in raw_name:
                parent_class = raw_name.rsplit("::", 1)[0]

            params = _parse_cpp_params(match.group("params"))
            return_type, is_ctor = _parse_return_type(match.group("prefix") or "", raw_name)
            if parent_class and short_name == parent_class:
                return_type = "constructor"
                is_ctor = True

            # Modificateurs simples (static, virtual, inline, const)
            decorators: List[str] = []
            prefix_tokens = (match.group("prefix") or "").split()
            for mod in ("static", "virtual", "inline", "constexpr", "explicit"):
                if mod in prefix_tokens:
                    decorators.append(mod)
            header_tail = source[match.start() : open_brace]
            if re.search(r"\)\s*const\b", header_tail):
                decorators.append("const")

            qname = (
                raw_name
                if "::" in raw_name
                else (f"{parent_class}::{short_name}" if parent_class else short_name)
            )
            param_names = ", ".join(p.name for p in params)
            sig = f"{raw_name}({param_names})" if is_ctor else f"{return_type} {raw_name}({param_names})"

            surface.functions.append(
                FunctionSymbol(
                    name=raw_name,
                    qualified_name=qname,
                    file=filename,
                    line=_line_of(source, match.start()),
                    language=self.language_name(),
                    visibility=visibility,
                    parent_class=parent_class,
                    params=params,
                    return_type=return_type,
                    is_async=False,
                    is_constructor=is_ctor,
                    decorators=decorators,
                    body_hash=body_hash,
                    is_exported_api=visibility in {"public", "protected"},
                    signature=sig,
                )
            )

        return surface

    def extract(self, code: str, filename: str = "<memory>") -> List[Dict[str, Any]]:
        return [fn.to_legacy_dict() for fn in self.extract_surface(code, filename).functions]

    def supported_extensions(self) -> List[str]:
        return [".c", ".h", ".cc", ".hh", ".cpp", ".cxx", ".hpp"]

    def language_name(self) -> str:
        return "C++"
