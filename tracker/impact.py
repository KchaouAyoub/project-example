"""
tracker/impact.py - Analyse d'impact statique multi-langages (Python, Java, C++).
"""

from __future__ import annotations

import ast
import os
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from extractors import SUPPORTED_EXTENSIONS

TEST_EXTENSIONS = SUPPORTED_EXTENSIONS | {".py"}

_COMMON_NAMES = {
    "get", "set", "init", "test", "setup", "teardown", "main", "run",
    "print", "len", "str", "int", "list", "dict", "add", "remove",
    "update", "create", "delete", "close", "open", "write", "read",
    "format", "parse", "load", "save", "reset", "clear", "copy",
}

_EXT_LANG = {
    ".py": "PYTHON",
    ".pyw": "PYTHON",
    ".java": "JAVA",
    ".c": "CPP",
    ".cc": "CPP",
    ".cpp": "CPP",
    ".cxx": "CPP",
    ".h": "CPP",
    ".hh": "CPP",
    ".hpp": "CPP",
}

_JAVA_TEST_RE = re.compile(
    r"(?:@Test\b[^{;]*?)?(?:public\s+|protected\s+|private\s+)?void\s+(?P<name>\w+)\s*\([^)]*\)\s*(?:throws\s+[^{]+)?\{",
    re.MULTILINE | re.DOTALL,
)

_CPP_TEST_RE = re.compile(
    r"(?:(?P<gtest>TEST(?:_F|_P)?\s*\(\s*[^,]+,\s*[^)]+\))|"
    r"(?P<catch>TEST_CASE\s*\(\s*\"[^\"]+\"[^)]*\))|"
    r"(?:void\s+(?P<fn>test_\w+|Test\w+|\w+_test)\s*\([^)]*\)))\s*\{",
    re.MULTILINE,
)


def _language_from_path(file_path: str,) -> Optional[str]:
    ext = os.path.splitext(file_path or "")[1].lower()
    return _EXT_LANG.get(ext)


def _matching_brace(code: str, opening: int) -> int:
    depth = 0
    for idx in range(opening, len(code)):
        if code[idx] == "{":
            depth += 1
        elif code[idx] == "}":
            depth -= 1
            if depth == 0:
                return idx
    return len(code) - 1


def _collect_python_imports(tree: ast.AST) -> Tuple[Set[str], Dict[str, str]]:
    """Retourne (modules_importés, alias -> nom_complet)."""
    modules: Set[str] = set()
    aliases: Dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules.add(alias.name)
                key = alias.asname or alias.name.split(".")[0]
                aliases[key] = alias.name
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if mod:
                modules.add(mod)
            for alias in node.names:
                key = alias.asname or alias.name
                aliases[key] = f"{mod}.{alias.name}" if mod else alias.name
    return modules, aliases


def _target_matches_imports(target: Dict[str, Any], modules: Set[str], aliases: Dict[str, str]) -> bool:
    file_path = str(target.get("file", "")).replace("\\", "/")
    stem = os.path.splitext(os.path.basename(file_path))[0] if file_path else ""
    short = target["short_name"]
    parent = target.get("parent_class") or ""

    if not stem and not parent:
        return True
    # L'import direct du symbole ou de la classe parente correspond-il ?
    if short in aliases:
        mapped = aliases[short]
        if not stem or stem in mapped.split("."):
            return True
    if parent and parent.split(".")[0] in aliases:
        mapped = aliases[parent.split(".")[0]]
        if not stem or stem in mapped.split("."):
            return True
    for mod in modules:
        if stem and stem in mod.split("."):
            return True
    return False


def _normalize_targets(changes: Dict[str, Any]) -> List[Dict[str, Any]]:
    targets: List[Dict[str, Any]] = []
    buckets = (
        ("modified", changes.get("modified") or []),
        ("removed", changes.get("removed") or []),
        ("added", changes.get("added") or []),
    )
    for kind, items in buckets:
        for item in items:
            raw_name = str(item.get("name", ""))
            qname = str(item.get("qualified_name") or raw_name)
            file_path = str(item.get("file", ""))
            short = raw_name.replace(" (constructeur)", "").split(".")[-1].split("::")[-1]
            if not short:
                continue
            reasons = item.get("reasons") or []
            if not reasons:
                reasons = [
                    "Fonction supprimée." if kind == "removed"
                    else ("Fonction ajoutée." if kind == "added" else "API modifiée.")
                ]
            targets.append(
                {
                    "name": raw_name,
                    "short_name": short,
                    "qualified_name": qname,
                    "parent_class": item.get("parent_class"),
                    "file": file_path,
                    "language": _language_from_path(file_path) or str(item.get("language", "")).upper() or None,
                    "change_kind": kind,
                    "severity": str(item.get("severity", "non_breaking")),
                    "reason": "; ".join(reasons),
                }
            )
    return targets


def iter_test_files(repo: str) -> List[str]:
    """Liste les fichiers de tests selon les conventions courantes."""
    found: List[str] = []
    for root, dirs, files in os.walk(repo):
        dirs[:] = [
            d for d in dirs
            if d not in {".git", "__pycache__", ".venv", "venv", "node_modules", ".pytest_cache"}
        ]
        directory = os.path.basename(root).lower()
        is_test_dir = any(part in directory for part in ("test", "testing", "unittest"))
        for filename in sorted(files):
            ext = os.path.splitext(filename)[1].lower()
            if ext not in TEST_EXTENSIONS:
                continue
            stem = os.path.splitext(filename)[0].lower()
            is_test_name = (
                stem.startswith("test_")
                or stem.startswith("test-")
                or stem.startswith("test")
                or stem.endswith("_test")
                or stem.endswith("-test")
                or stem.endswith("test")
            )
            if is_test_dir or is_test_name:
                found.append(os.path.join(root, filename))
    return sorted(found)


def _analyze_python_test_file(
    repo: str,
    test_path: str,
    content: str,
    targets: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    try:
        tree = ast.parse(content, filename=test_path)
    except SyntaxError:
        return []

    rel_file = os.path.relpath(test_path, repo).replace("\\", "/") if repo else test_path
    lines = content.splitlines()
    modules, aliases = _collect_python_imports(tree)
    has_any_imports = bool(modules or aliases)

    impacts: List[Dict[str, Any]] = []
    seen: Set[Tuple[str, str]] = set()

    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if not node.name.startswith("test"):
            continue

        calls: List[Tuple[str, int, str]] = []
        for child in ast.walk(node):
            if isinstance(child, ast.Call):
                call_name = None
                if isinstance(child.func, ast.Name):
                    call_name = child.func.id
                elif isinstance(child.func, ast.Attribute):
                    call_name = child.func.attr
                if call_name:
                    lineno = getattr(child, "lineno", node.lineno)
                    snippet = lines[lineno - 1].strip() if 0 < lineno <= len(lines) else call_name
                    calls.append((call_name, lineno, snippet))

        for target in targets:
            if target["language"] and target["language"] != "PYTHON":
                continue
            short = target["short_name"]
            matching_calls = [c for c in calls if c[0] == short]
            if not matching_calls:
                continue

            # Réduire les faux positifs : si le fichier importe des modules et que le module
            # cible n'est pas importé, ignorer les noms génériques (ou si un autre module homonyme existe)
            matched_import = _target_matches_imports(target, modules, aliases)
            if has_any_imports and not matched_import and (short.lower() in _COMMON_NAMES or target["file"]):
                continue

            key = (node.name, target["qualified_name"])
            if key in seen:
                continue
            seen.add(key)
            _, lineno, snippet = matching_calls[0]
            impacts.append(
                {
                    "test_file": rel_file,
                    "test_name": node.name,
                    "line": lineno,
                    "evidence": snippet[:200],
                    "symbol": target["qualified_name"],
                    "symbol_name": target["short_name"],
                    "api_file": target["file"],
                    "language": "PYTHON",
                    "change_kind": target["change_kind"],
                    "severity": target["severity"],
                    "reason": target["reason"],
                }
            )

    return impacts


def _analyze_java_test_file(
    repo: str,
    test_path: str,
    content: str,
    targets: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    rel_file = os.path.relpath(test_path, repo).replace("\\", "/") if repo else test_path
    lines = content.splitlines()
    impacts: List[Dict[str, Any]] = []
    seen: Set[Tuple[str, str]] = set()

    for match in _JAVA_TEST_RE.finditer(content):
        method_name = match.group("name")
        preceding = content[max(0, match.start() - 120) : match.start() + 30]
        if "@Test" not in preceding and not method_name.lower().startswith("test"):
            continue
        open_idx = match.end() - 1
        close_idx = _matching_brace(content, open_idx)
        body = content[open_idx : close_idx + 1]
        base_line = content.count("\n", 0, match.start()) + 1

        for target in targets:
            if target["language"] and target["language"] != "JAVA":
                continue
            short = target["short_name"]
            m_call = re.search(rf"(?<![A-Za-z0-9_]){re.escape(short)}\s*\(", body)
            if not m_call:
                continue
            key = (method_name, target["qualified_name"])
            if key in seen:
                continue
            seen.add(key)
            lineno = base_line + body.count("\n", 0, m_call.start())
            snippet = lines[lineno - 1].strip() if 0 < lineno <= len(lines) else short
            impacts.append(
                {
                    "test_file": rel_file,
                    "test_name": method_name,
                    "line": lineno,
                    "evidence": snippet[:200],
                    "symbol": target["qualified_name"],
                    "symbol_name": target["short_name"],
                    "api_file": target["file"],
                    "language": "JAVA",
                    "change_kind": target["change_kind"],
                    "severity": target["severity"],
                    "reason": target["reason"],
                }
            )
    return impacts


def _analyze_cpp_test_file(
    repo: str,
    test_path: str,
    content: str,
    targets: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    rel_file = os.path.relpath(test_path, repo).replace("\\", "/") if repo else test_path
    lines = content.splitlines()
    impacts: List[Dict[str, Any]] = []
    seen: Set[Tuple[str, str]] = set()

    for match in _CPP_TEST_RE.finditer(content):
        test_name = (match.group("gtest") or match.group("catch") or match.group("fn") or "").strip()
        if not test_name:
            continue
        open_idx = match.end() - 1
        close_idx = _matching_brace(content, open_idx)
        body = content[open_idx : close_idx + 1]
        base_line = content.count("\n", 0, match.start()) + 1

        for target in targets:
            if target["language"] and target["language"] != "CPP":
                continue
            short = target["short_name"]
            m_call = re.search(rf"(?<![A-Za-z0-9_]){re.escape(short)}\s*\(", body)
            if not m_call:
                continue
            key = (test_name, target["qualified_name"])
            if key in seen:
                continue
            seen.add(key)
            lineno = base_line + body.count("\n", 0, m_call.start())
            snippet = lines[lineno - 1].strip() if 0 < lineno <= len(lines) else short
            impacts.append(
                {
                    "test_file": rel_file,
                    "test_name": test_name,
                    "line": lineno,
                    "evidence": snippet[:200],
                    "symbol": target["qualified_name"],
                    "symbol_name": target["short_name"],
                    "api_file": target["file"],
                    "language": "CPP",
                    "change_kind": target["change_kind"],
                    "severity": target["severity"],
                    "reason": target["reason"],
                }
            )
    return impacts


def analyze_impact(repo: str, changes: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Retourne la liste structurée des tests impactés avec fichier, ligne et raison."""
    targets = _normalize_targets(changes)
    if not targets or not os.path.isdir(repo):
        return []

    impacts: List[Dict[str, Any]] = []
    for test_path in iter_test_files(repo):
        try:
            with open(test_path, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()
        except OSError:
            continue
        ext = os.path.splitext(test_path)[1].lower()
        if ext in {".py", ".pyw"}:
            impacts.extend(_analyze_python_test_file(repo, test_path, content, targets))
        elif ext == ".java":
            impacts.extend(_analyze_java_test_file(repo, test_path, content, targets))
        elif ext in {".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp"}:
            impacts.extend(_analyze_cpp_test_file(repo, test_path, content, targets))

    impacts.sort(key=lambda i: (i["test_file"], i["line"], i["test_name"], i["symbol"]))
    return impacts
