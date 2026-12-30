"""
tracker/diff.py - Moteur de différentiel structuré (classes, fonctions, surcharges, renommages).
"""

from __future__ import annotations

import subprocess
from typing import Any, Dict, List, Optional, Tuple

from extractors.models import ApiSurface, ClassSymbol, FunctionSymbol, ParamSymbol

from .classify import SEVERITY_SAFE, classify_finding, max_severity

_VIS_RANK = {"private": 0, "internal": 1, "package": 2, "protected": 3, "public": 4}


def _vis_rank(vis: str) -> int:
    return _VIS_RANK.get(vis, 4)


def detect_git_renames(repo: str, old_ref: str, new_ref: str) -> Dict[str, str]:
    """Détecte les fichiers renommés entre deux références Git (ancien -> nouveau)."""
    if old_ref == new_ref:
        cmd = ["git", "diff", "--find-renames", "--name-status", old_ref]
    else:
        cmd = ["git", "diff", "--find-renames", "--name-status", old_ref, new_ref]
    try:
        proc = subprocess.run(
            cmd, cwd=repo, text=True, encoding="utf-8", errors="replace", capture_output=True
        )
        if proc.returncode != 0:
            return {}
    except OSError:
        return {}

    renames: Dict[str, str] = {}
    for line in proc.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) >= 3 and parts[0].startswith("R"):
            old_path, new_path = parts[1].strip(), parts[2].strip()
            renames[old_path] = new_path
    return renames


def _fn_key(fn: FunctionSymbol, has_overload: bool) -> str:
    if has_overload:
        types = ",".join(p.type for p in fn.params)
        return f"{fn.qualified_name}({types})"
    return fn.qualified_name


def _index_functions(fns: List[FunctionSymbol]) -> Dict[str, FunctionSymbol]:
    counts: Dict[str, int] = {}
    for fn in fns:
        counts[fn.qualified_name] = counts.get(fn.qualified_name, 0) + 1
    result: Dict[str, FunctionSymbol] = {}
    for fn in fns:
        key = _fn_key(fn, counts[fn.qualified_name] > 1)
        result[key] = fn
    return result


def _finding(
    code: str,
    family: str,
    name: str,
    qualified_name: str,
    file: str,
    language: str,
    is_api: bool,
    old_value: Any = None,
    new_value: Any = None,
    extra: Optional[Dict[str, Any]] = None,
    line: int = 1,
) -> Dict[str, Any]:
    return classify_finding(
        {
            "code": code,
            "family": family,
            "name": name,
            "qualified_name": qualified_name,
            "file": file,
            "line": line,
            "language": language,
            "is_api": is_api,
            "old_value": old_value,
            "new_value": new_value,
            "extra": extra or {},
        }
    )


def _compare_params(
    old_fn: FunctionSymbol,
    new_fn: FunctionSymbol,
    is_api: bool,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    findings: List[Dict[str, Any]] = []
    old_params = old_fn.params
    new_params = new_fn.params
    old_by_name = {p.name: p for p in old_params}
    new_by_name = {p.name: p for p in new_params}
    last_new_idx = len(new_params) - 1

    params_added: List[str] = []
    params_removed: List[str] = []
    params_renamed: List[Dict[str, Any]] = []
    defaults_changed: List[Dict[str, Any]] = []
    reordered = False

    # Détection des paramètres renommés à la même position
    old_by_pos = {p.position: p for p in old_params}
    new_by_pos = {p.position: p for p in new_params}
    renamed_old_names = set()
    renamed_new_names = set()
    for pos, op in old_by_pos.items():
        np = new_by_pos.get(pos)
        if np and op.name not in new_by_name and np.name not in old_by_name:
            renamed_old_names.add(op.name)
            renamed_new_names.add(np.name)
            params_renamed.append({"old": op.name, "new": np.name, "position": pos})
            findings.append(
                _finding(
                    "PARAM_RENAMED",
                    "signature",
                    new_fn.name,
                    new_fn.qualified_name,
                    new_fn.file,
                    new_fn.language,
                    is_api,
                    old_value=op.name,
                    new_value=np.name,
                    extra={"position": pos},
                    line=new_fn.line,
                )
            )

    for p in new_params:
        if p.name not in old_by_name and p.name not in renamed_new_names:
            params_added.append(p.name)
            at_end = p.position == last_new_idx or all(
                np.name not in old_by_name for np in new_params[p.position + 1 :]
            )
            findings.append(
                _finding(
                    "PARAM_ADDED",
                    "signature",
                    new_fn.name,
                    new_fn.qualified_name,
                    new_fn.file,
                    new_fn.language,
                    is_api,
                    old_value=None,
                    new_value=p.name,
                    extra={"optional": p.optional, "at_end": at_end, "default": p.default},
                    line=new_fn.line,
                )
            )

    for p in old_params:
        if p.name not in new_by_name and p.name not in renamed_old_names:
            params_removed.append(p.name)
            findings.append(
                _finding(
                    "PARAM_REMOVED",
                    "signature",
                    new_fn.name,
                    new_fn.qualified_name,
                    new_fn.file,
                    new_fn.language,
                    is_api,
                    old_value=p.name,
                    new_value=None,
                    line=new_fn.line,
                )
            )

    # Réordonnancement sur les paramètres communs
    common_old = [p.name for p in old_params if p.name in new_by_name]
    common_new = [p.name for p in new_params if p.name in old_by_name]
    if common_old != common_new:
        reordered = True
        findings.append(
            _finding(
                "PARAM_REORDERED",
                "signature",
                new_fn.name,
                new_fn.qualified_name,
                new_fn.file,
                new_fn.language,
                is_api,
                old_value=common_old,
                new_value=common_new,
                line=new_fn.line,
            )
        )

    # Types et valeurs par défaut des paramètres communs et renommés
    type_changed = False
    comparable_pairs = [(old_by_name[name], new_by_name[name], name) for name in common_old]
    for r in params_renamed:
        comparable_pairs.append((old_by_name[r["old"]], new_by_name[r["new"]], f"{r['old']}->{r['new']}"))

    for op, np, label in comparable_pairs:
        if op.type != np.type:
            type_changed = True
            findings.append(
                _finding(
                    "PARAM_TYPE_CHANGED",
                    "signature",
                    new_fn.name,
                    new_fn.qualified_name,
                    new_fn.file,
                    new_fn.language,
                    is_api,
                    old_value=f"{label}: {op.type}",
                    new_value=f"{label}: {np.type}",
                    line=new_fn.line,
                )
            )
        if op.default != np.default:
            defaults_changed.append({"param": label, "old": op.default, "new": np.default})
            findings.append(
                _finding(
                    "PARAM_DEFAULT_CHANGED",
                    "signature",
                    new_fn.name,
                    new_fn.qualified_name,
                    new_fn.file,
                    new_fn.language,
                    is_api,
                    old_value=f"{label}={op.default}",
                    new_value=f"{label}={np.default}",
                    line=new_fn.line,
                )
            )

    details = {
        "params_added": params_added,
        "params_removed": params_removed,
        "params_renamed": params_renamed,
        "params_reordered": reordered,
        "param_types_changed": type_changed
        or ([p.type for p in old_params] != [p.type for p in new_params]),
        "defaults_changed": defaults_changed,
    }
    return findings, details


def _shape_dict_keys(shape: Optional[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    if not isinstance(shape, dict):
        return {}
    if shape.get("type") != "dict":
        return {}
    keys = shape.get("keys")
    return keys if isinstance(keys, dict) else {}


def _compare_return_shape(
    old_fn: FunctionSymbol,
    new_fn: FunctionSymbol,
    is_api: bool,
) -> List[Dict[str, Any]]:
    old_shape = old_fn.return_shape
    new_shape = new_fn.return_shape
    if not old_shape and not new_shape:
        return []
    if old_shape == new_shape:
        return []

    findings: List[Dict[str, Any]] = []
    old_keys = _shape_dict_keys(old_shape)
    new_keys = _shape_dict_keys(new_shape)

    if old_keys or new_keys:
        old_names = set(old_keys)
        new_names = set(new_keys)
        added = sorted(new_names - old_names)
        removed = sorted(old_names - new_names)
        if added:
            findings.append(
                _finding(
                    "RETURN_KEYS_ADDED",
                    "behavior",
                    new_fn.name,
                    new_fn.qualified_name,
                    new_fn.file,
                    new_fn.language,
                    is_api,
                    old_value=[],
                    new_value=added,
                    extra={"keys": added},
                    line=new_fn.line,
                )
            )
        if removed:
            findings.append(
                _finding(
                    "RETURN_KEYS_REMOVED",
                    "behavior",
                    new_fn.name,
                    new_fn.qualified_name,
                    new_fn.file,
                    new_fn.language,
                    is_api,
                    old_value=removed,
                    new_value=[],
                    extra={"keys": removed},
                    line=new_fn.line,
                )
            )

        for key in sorted(old_names & new_names):
            if old_keys[key] != new_keys[key]:
                findings.append(
                    _finding(
                        "RETURN_KEY_FORMAT_CHANGED",
                        "behavior",
                        new_fn.name,
                        new_fn.qualified_name,
                        new_fn.file,
                        new_fn.language,
                        is_api,
                        old_value=old_keys[key],
                        new_value=new_keys[key],
                        extra={"key": key},
                        line=new_fn.line,
                    )
                )
        if not findings:
            findings.append(
                _finding(
                    "RETURN_FORMAT_CHANGED",
                    "behavior",
                    new_fn.name,
                    new_fn.qualified_name,
                    new_fn.file,
                    new_fn.language,
                    is_api,
                    old_value=old_shape,
                    new_value=new_shape,
                    line=new_fn.line,
                )
            )
        return findings

    old_type = old_shape.get("type") if isinstance(old_shape, dict) else None
    new_type = new_shape.get("type") if isinstance(new_shape, dict) else None
    if old_type != new_type:
        findings.append(
            _finding(
                "RETURN_FORMAT_CHANGED",
                "behavior",
                new_fn.name,
                new_fn.qualified_name,
                new_fn.file,
                new_fn.language,
                is_api,
                old_value=old_shape,
                new_value=new_shape,
                line=new_fn.line,
            )
        )
    return findings


def compare_surfaces(
    old_surface: ApiSurface,
    new_surface: ApiSurface,
    include_internal: bool = False,
) -> Dict[str, Any]:
    """Compare deux surfaces d'API (classes + fonctions) et produit un diff classifié."""
    changes: Dict[str, Any] = {
        "added": [],
        "removed": [],
        "modified": [],
        "classes": {"added": [], "removed": [], "modified": []},
        "findings": [],
    }

    # --- 1. Classes ---
    old_classes = {c.qualified_name: c for c in old_surface.classes}
    new_classes = {c.qualified_name: c for c in new_surface.classes}

    for qname, cls in new_classes.items():
        if qname not in old_classes:
            if not include_internal and not cls.is_exported_api:
                continue
            finding = _finding(
                "CLASS_ADDED",
                "class",
                cls.name,
                cls.qualified_name,
                cls.file,
                cls.language,
                cls.is_exported_api,
                line=cls.line,
            )
            changes["findings"].append(finding)
            entry = cls.to_dict()
            entry["severity"] = finding["severity"]
            changes["classes"]["added"].append(entry)

    for qname, cls in old_classes.items():
        if qname not in new_classes:
            if not include_internal and not cls.is_exported_api:
                continue
            finding = _finding(
                "CLASS_REMOVED",
                "class",
                cls.name,
                cls.qualified_name,
                cls.file,
                cls.language,
                cls.is_exported_api,
                line=cls.line,
            )
            changes["findings"].append(finding)
            entry = cls.to_dict()
            entry["severity"] = finding["severity"]
            changes["classes"]["removed"].append(entry)

    for qname, ncls in new_classes.items():
        if qname not in old_classes:
            continue
        ocls = old_classes[qname]
        is_api = ocls.is_exported_api or ncls.is_exported_api
        if not include_internal and not is_api:
            continue
        cls_findings: List[Dict[str, Any]] = []
        if _vis_rank(ncls.visibility) < _vis_rank(ocls.visibility):
            cls_findings.append(
                _finding(
                    "VISIBILITY_DOWN",
                    "class",
                    ncls.name,
                    qname,
                    ncls.file,
                    ncls.language,
                    is_api,
                    old_value=ocls.visibility,
                    new_value=ncls.visibility,
                    line=ncls.line,
                )
            )
        if ocls.bases != ncls.bases:
            cls_findings.append(
                _finding(
                    "CLASS_BASES_CHANGED",
                    "class",
                    ncls.name,
                    qname,
                    ncls.file,
                    ncls.language,
                    is_api,
                    old_value=ocls.bases,
                    new_value=ncls.bases,
                    line=ncls.line,
                )
            )
        if cls_findings:
            changes["findings"].extend(cls_findings)
            changes["classes"]["modified"].append(
                {
                    "name": ncls.name,
                    "qualified_name": qname,
                    "file": ncls.file,
                    "line": ncls.line,
                    "severity": max_severity([f["severity"] for f in cls_findings]),
                    "changes": [f["why"] for f in cls_findings],
                }
            )

    # --- 2. Fonctions & Méthodes ---
    old_fns = _index_functions(old_surface.functions)
    new_fns = _index_functions(new_surface.functions)

    for key, fn in new_fns.items():
        if key not in old_fns:
            if not include_internal and not fn.is_exported_api:
                continue
            finding = _finding(
                "FN_ADDED",
                "function",
                fn.name,
                fn.qualified_name,
                fn.file,
                fn.language,
                fn.is_exported_api,
                new_value=fn.signature,
                line=fn.line,
            )
            changes["findings"].append(finding)
            entry = fn.to_legacy_dict()
            entry["severity"] = finding["severity"]
            entry["is_breaking"] = finding["is_breaking"]
            changes["added"].append(entry)

    for key, fn in old_fns.items():
        if key not in new_fns:
            if not include_internal and not fn.is_exported_api:
                continue
            finding = _finding(
                "FN_REMOVED",
                "function",
                fn.name,
                fn.qualified_name,
                fn.file,
                fn.language,
                fn.is_exported_api,
                old_value=fn.signature,
                line=fn.line,
            )
            changes["findings"].append(finding)
            entry = fn.to_legacy_dict()
            entry["severity"] = finding["severity"]
            entry["is_breaking"] = finding["is_breaking"]
            changes["removed"].append(entry)

    for key, nfn in new_fns.items():
        if key not in old_fns:
            continue
        ofn = old_fns[key]
        is_api = ofn.is_exported_api or nfn.is_exported_api
        if not include_internal and not is_api:
            continue

        fn_findings, p_details = _compare_params(ofn, nfn, is_api)
        old_param_names = [p.name for p in ofn.params]
        new_param_names = [p.name for p in nfn.params]
        old_param_types = [p.type for p in ofn.params]
        new_param_types = [p.type for p in nfn.params]
        old_defaults = [p.default for p in ofn.params]
        new_defaults = [p.default for p in nfn.params]

        return_changed = ofn.return_type != nfn.return_type
        if return_changed:
            fn_findings.append(
                _finding(
                    "RETURN_TYPE_CHANGED",
                    "signature",
                    nfn.name,
                    nfn.qualified_name,
                    nfn.file,
                    nfn.language,
                    is_api,
                    old_value=ofn.return_type,
                    new_value=nfn.return_type,
                    line=nfn.line,
                )
            )

        async_changed = ofn.is_async != nfn.is_async
        if async_changed:
            fn_findings.append(
                _finding(
                    "ASYNC_CHANGED",
                    "signature",
                    nfn.name,
                    nfn.qualified_name,
                    nfn.file,
                    nfn.language,
                    is_api,
                    old_value=ofn.is_async,
                    new_value=nfn.is_async,
                    line=nfn.line,
                )
            )

        vis_down = _vis_rank(nfn.visibility) < _vis_rank(ofn.visibility)
        if vis_down:
            fn_findings.append(
                _finding(
                    "VISIBILITY_DOWN",
                    "function",
                    nfn.name,
                    nfn.qualified_name,
                    nfn.file,
                    nfn.language,
                    is_api,
                    old_value=ofn.visibility,
                    new_value=nfn.visibility,
                    line=nfn.line,
                )
            )

        decorators_changed = ofn.decorators != nfn.decorators
        if decorators_changed:
            fn_findings.append(
                _finding(
                    "DECORATORS_CHANGED",
                    "signature",
                    nfn.name,
                    nfn.qualified_name,
                    nfn.file,
                    nfn.language,
                    is_api,
                    old_value=ofn.decorators,
                    new_value=nfn.decorators,
                    line=nfn.line,
                )
            )

        body_changed = (
            ofn.body_hash is not None
            and nfn.body_hash is not None
            and ofn.body_hash != nfn.body_hash
        )
        return_shape_findings = _compare_return_shape(ofn, nfn, is_api)
        if return_shape_findings:
            fn_findings.extend(return_shape_findings)
        if body_changed and not fn_findings:
            fn_findings.append(
                _finding(
                    "BEHAVIORAL_SUSPECTED",
                    "behavior",
                    nfn.name,
                    nfn.qualified_name,
                    nfn.file,
                    nfn.language,
                    is_api,
                    old_value=ofn.body_hash[:10],
                    new_value=nfn.body_hash[:10],
                    line=nfn.line,
                )
            )

        if not fn_findings:
            continue

        changes["findings"].extend(fn_findings)
        severity = max_severity([f["severity"] for f in fn_findings])
        modified: Dict[str, Any] = {
            "name": nfn.name,
            "qualified_name": nfn.qualified_name,
            "file": nfn.file,
            "line": nfn.line,
            "language": nfn.language,
            "severity": severity,
            "is_breaking": any(f["is_breaking"] for f in fn_findings),
            "reasons": [f["why"] for f in fn_findings],
            "codes": [f["code"] for f in fn_findings],
            "params_added": p_details["params_added"],
            "params_removed": p_details["params_removed"],
            "params_renamed": p_details["params_renamed"],
            "params_reordered": p_details["params_reordered"],
            "param_types_changed": p_details["param_types_changed"],
            "defaults_changed": p_details["defaults_changed"],
            "body_changed": body_changed,
        }
        if old_param_names != new_param_names:
            modified["old_params"] = old_param_names
            modified["new_params"] = new_param_names
        if old_param_types != new_param_types:
            modified["old_param_types"] = old_param_types
            modified["new_param_types"] = new_param_types
        if old_defaults != new_defaults:
            modified["old_param_defaults"] = old_defaults
            modified["new_param_defaults"] = new_defaults
        if return_changed:
            modified["old_return"] = ofn.return_type
            modified["new_return"] = nfn.return_type
        if async_changed:
            modified["old_async"] = ofn.is_async
            modified["new_async"] = nfn.is_async
        if decorators_changed:
            modified["old_decorators"] = ofn.decorators
            modified["new_decorators"] = nfn.decorators
        if vis_down:
            modified["old_visibility"] = ofn.visibility
            modified["new_visibility"] = nfn.visibility
        if ofn.signature != nfn.signature:
            modified["old_signature"] = ofn.signature
            modified["new_signature"] = nfn.signature
        if ofn.return_shape != nfn.return_shape:
            modified["old_return_shape"] = ofn.return_shape
            modified["new_return_shape"] = nfn.return_shape
            old_keys = sorted(_shape_dict_keys(ofn.return_shape))
            new_keys = sorted(_shape_dict_keys(nfn.return_shape))
            modified["return_keys_added"] = sorted(set(new_keys) - set(old_keys))
            modified["return_keys_removed"] = sorted(set(old_keys) - set(new_keys))

        changes["modified"].append(modified)

    return changes


def _dict_to_fn_symbol(d: Dict[str, Any]) -> FunctionSymbol:
    param_names = list(d.get("params") or [])
    param_types = list(d.get("param_types") or [])
    param_defaults = list(d.get("param_defaults") or [])
    raw_details = d.get("param_details") or []

    if raw_details:
        params = [
            ParamSymbol(
                name=p.get("name", ""),
                type=p.get("type", "Any"),
                default=p.get("default"),
                optional=bool(p.get("optional", False)),
                position=int(p.get("position", idx)),
                kind=p.get("kind", "positional"),
            )
            for idx, p in enumerate(raw_details)
        ]
    else:
        params = [
            ParamSymbol(
                name=name,
                type=param_types[idx] if idx < len(param_types) else "Any",
                default=param_defaults[idx] if idx < len(param_defaults) else None,
                optional=(param_defaults[idx] is not None) if idx < len(param_defaults) else False,
                position=idx,
            )
            for idx, name in enumerate(param_names)
        ]

    name = str(d.get("name", ""))
    parent = d.get("parent_class")
    qname = str(d.get("qualified_name") or (f"{parent}.{name}" if parent else name))
    return FunctionSymbol(
        name=name,
        qualified_name=qname,
        file=str(d.get("file", "")),
        line=int(d.get("line", 1)),
        language=str(d.get("language", "unknown")),
        visibility=str(d.get("visibility", "public")),
        parent_class=parent,
        params=params,
        return_type=str(d.get("return_type", "Any")),
        is_async=bool(d.get("is_async", False)),
        is_constructor=bool(d.get("is_constructor", False)),
        decorators=list(d.get("decorators") or []),
        body_hash=d.get("body_hash"),
        is_exported_api=bool(d.get("is_exported_api", True)),
        signature=str(d.get("signature", name)),
        return_shape=d.get("return_shape") if isinstance(d.get("return_shape"), dict) else None,
    )


def compare_api_dicts(
    v1: List[Dict[str, Any]],
    v2: List[Dict[str, Any]],
    include_internal: bool = True,
) -> Dict[str, Any]:
    """Wrapper rétrocompatible acceptant deux listes de dicts de fonctions."""
    s1 = ApiSurface(file="", functions=[_dict_to_fn_symbol(d) for d in v1])
    s2 = ApiSurface(file="", functions=[_dict_to_fn_symbol(d) for d in v2])
    return compare_surfaces(s1, s2, include_internal=include_internal)
