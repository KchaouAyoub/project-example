"""
tracker/owners.py - Résolution des responsables (CODEOWNERS, config JSON/YAML, metadata pytest, git log/blame).
"""

from __future__ import annotations

import ast
import fnmatch
import json
import os
import subprocess
from typing import Any, Dict, List, Optional, Tuple

try:
    import yaml
except ImportError:
    yaml = None

DEFAULT_OWNER_EMAIL = "api.change.tracker@gmail.com"

DEFAULT_OWNER_ALIASES = {
    "ayoubkchaw": "kchawayoub@gmail.com",
    "emnakamoun": "kchawayoub@gmail.com",
    "fawzikchaw": "kchawfawzi@gmail.com",
    "unknown": DEFAULT_OWNER_EMAIL,
}


def load_tracker_config(repo: str, config_path: Optional[str] = None) -> Dict[str, Any]:
    """Charge la configuration `.api-tracker.json` ou `.api-tracker.yml` si présente."""
    candidates: List[str] = []
    if config_path:
        candidates.append(config_path)
    if repo:
        candidates.extend(
            [
                os.path.join(repo, ".api-tracker.json"),
                os.path.join(repo, ".api-tracker.yml"),
                os.path.join(repo, ".api-tracker.yaml"),
            ]
        )

    for path in candidates:
        if not path or not os.path.isfile(path):
            continue
        try:
            with open(path, "r", encoding="utf-8") as f:
                if path.endswith(".json"):
                    data = json.load(f)
                    if isinstance(data, dict):
                        return data
                elif yaml is not None:
                    data = yaml.safe_load(f)
                    if isinstance(data, dict):
                        return data
        except Exception:
            continue
    return {}


def _load_codeowners_rules(repo: str) -> List[Tuple[str, List[str]]]:
    """Lit un fichier CODEOWNERS et retourne [(pattern, [owners...])]."""
    candidates = [
        os.path.join(repo, ".github", "CODEOWNERS"),
        os.path.join(repo, "CODEOWNERS"),
        os.path.join(repo, "docs", "CODEOWNERS"),
    ]
    for path in candidates:
        if not os.path.isfile(path):
            continue
        rules: List[Tuple[str, List[str]]] = []
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                for raw in f:
                    line = raw.strip()
                    if not line or line.startswith("#"):
                        continue
                    parts = line.split()
                    if len(parts) >= 2:
                        rules.append((parts[0], parts[1:]))
        except OSError:
            continue
        return rules
    return []


def _match_codeowners(rel_path: str, rules: List[Tuple[str, List[str]]]) -> Optional[str]:
    normalized = rel_path.replace("\\", "/").lstrip("/")
    matched_owner: Optional[str] = None
    # En syntaxe CODEOWNERS, la dernière règle qui correspond gagne
    for pattern, owners in rules:
        pat = pattern.lstrip("/")
        if pat.endswith("/"):
            if normalized.startswith(pat):
                matched_owner = owners[0]
        elif fnmatch.fnmatch(normalized, pat) or fnmatch.fnmatch(
            os.path.basename(normalized), pat
        ):
            matched_owner = owners[0]
        elif normalized.startswith(pat + "/"):
            matched_owner = owners[0]
    return matched_owner


def _resolve_alias(owner: str, aliases: Dict[str, str]) -> str:
    cleaned = owner.strip()
    if "@" in cleaned and not cleaned.startswith("@"):
        return cleaned
    key = cleaned.lstrip("@")
    return aliases.get(key, aliases.get(cleaned, cleaned))


def _extract_pytest_author(test_file: str, test_name: str) -> Optional[str]:
    if not test_file.endswith(".py") or not os.path.isfile(test_file):
        return None
    try:
        with open(test_file, "r", encoding="utf-8", errors="replace") as f:
            tree = ast.parse(f.read(), filename=test_file)
    except (OSError, SyntaxError):
        return None

    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if node.name != test_name:
            continue
        for decorator in node.decorator_list:
            is_meta = (
                isinstance(decorator, ast.Call)
                and isinstance(decorator.func, ast.Attribute)
                and decorator.func.attr == "metadata"
                and isinstance(decorator.func.value, ast.Attribute)
                and decorator.func.value.attr == "mark"
            )
            if not is_meta:
                continue
            for kw in decorator.keywords:
                if kw.arg == "author" and isinstance(kw.value, ast.Constant) and kw.value.value:
                    return str(kw.value.value)
    return None


def _git_author_email(repo: str, rel_path: str, line: Optional[int] = None) -> Optional[str]:
    """Tente git blame sur la ligne (si fournie) sinon git log -1 sur le fichier."""
    if not repo or not os.path.isdir(repo):
        return None
    if line and line > 0:
        try:
            proc = subprocess.run(
                ["git", "blame", "-L", f"{line},{line}", "--line-porcelain", "--", rel_path],
                cwd=repo,
                text=True,
                encoding="utf-8",
                errors="replace",
                capture_output=True,
            )
            if proc.returncode == 0:
                for row in proc.stdout.splitlines():
                    if row.startswith("author-mail "):
                        mail = row.split(" ", 1)[1].strip().strip("<>")
                        if mail and mail != "not.committed.yet":
                            return mail
        except OSError:
            pass
    try:
        proc = subprocess.run(
            ["git", "log", "-1", "--format=%ae", "--", rel_path],
            cwd=repo,
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
        )
        if proc.returncode == 0:
            mail = proc.stdout.strip()
            if mail:
                return mail
    except OSError:
        pass
    return None


def resolve_owners(
    repo: str,
    impacts: List[Dict[str, Any]],
    config: Optional[Dict[str, Any]] = None,
    aliases_override: Optional[Dict[str, str]] = None,
) -> List[Dict[str, Any]]:
    """Résout le propriétaire de chaque impact et retourne le résumé groupé par propriétaire.

    Ordre de priorité :
    1. CODEOWNERS
    2. Config projet (`.api-tracker.json` / `.yml` section `owners`)
    3. `@pytest.mark.metadata(author=...)`
    4. `git blame` / `git log`
    5. Fallback par défaut
    """
    cfg = config if config is not None else load_tracker_config(repo)
    aliases: Dict[str, str] = dict(DEFAULT_OWNER_ALIASES)
    if isinstance(cfg.get("owner_aliases"), dict):
        aliases.update({str(k): str(v) for k, v in cfg["owner_aliases"].items()})
    if aliases_override:
        aliases.update(aliases_override)

    default_owner = str(cfg.get("default_owner") or aliases.get("unknown") or DEFAULT_OWNER_EMAIL)
    codeowners_rules = _load_codeowners_rules(repo)
    cfg_owners_rules: List[Tuple[str, List[str]]] = []
    if isinstance(cfg.get("owners"), dict):
        for pat, val in cfg["owners"].items():
            if isinstance(val, list):
                cfg_owners_rules.append((str(pat), [str(x) for x in val]))
            else:
                cfg_owners_rules.append((str(pat), [str(val)]))

    grouped: Dict[str, Dict[str, Any]] = {}

    for impact in impacts:
        rel_file = str(impact.get("test_file", "")).replace("\\", "/")
        abs_file = os.path.join(repo, rel_file) if repo else rel_file
        test_name = str(impact.get("test_name", ""))
        line = impact.get("line")

        owner_email: Optional[str] = None
        source = "default"

        # 1. CODEOWNERS
        co = _match_codeowners(rel_file, codeowners_rules)
        if co:
            owner_email = _resolve_alias(co, aliases)
            source = "CODEOWNERS"

        # 2. Config projet
        if not owner_email:
            co_cfg = _match_codeowners(rel_file, cfg_owners_rules)
            if co_cfg:
                owner_email = _resolve_alias(co_cfg, aliases)
                source = "config"

        # 3. @pytest.mark.metadata(author=...)
        if not owner_email:
            author = _extract_pytest_author(abs_file, test_name)
            if author:
                owner_email = _resolve_alias(author, aliases)
                source = "pytest-metadata"

        # 4. git blame / git log
        if not owner_email:
            git_mail = _git_author_email(repo, rel_file, line if isinstance(line, int) else None)
            if git_mail:
                owner_email = _resolve_alias(git_mail, aliases)
                source = "git"

        # 5. Fallback
        if not owner_email:
            owner_email = default_owner
            source = "default"

        impact["owner"] = owner_email
        impact["owner_source"] = source

        bucket = grouped.setdefault(
            owner_email,
            {"email": owner_email, "sources": set(), "impacts": []},
        )
        bucket["sources"].add(source)
        bucket["impacts"].append(impact)

    return [
        {
            "email": data["email"],
            "sources": sorted(data["sources"]),
            "test_count": len(data["impacts"]),
            "impacts": data["impacts"],
        }
        for data in sorted(grouped.values(), key=lambda x: x["email"])
    ]
