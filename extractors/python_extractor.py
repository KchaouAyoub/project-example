"""
extractors/python_extractor.py - Extracteur Python basé sur l'AST standard.
"""

from __future__ import annotations

import ast
import hashlib
from typing import Any, Dict, List, Optional, Set

from .base import BaseExtractor
from .models import ApiSurface, ClassSymbol, FunctionSymbol, ParamSymbol


def _safe_unparse(node: Optional[ast.AST]) -> Optional[str]:
    if node is None:
        return None
    try:
        return ast.unparse(node)
    except (AttributeError, ValueError):
        return None


def _extract_dunder_all(tree: ast.Module) -> Optional[Set[str]]:
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "__all__":
                    if isinstance(node.value, (ast.List, ast.Tuple, ast.Set)):
                        names = {
                            elt.value
                            for elt in node.value.elts
                            if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
                        }
                        return names
    return None


def _python_visibility(name: str) -> str:
    if name.startswith("__") and name.endswith("__"):
        return "public"
    if name.startswith("__"):
        return "private"
    if name.startswith("_"):
        return "internal"
    return "public"


def _body_hash(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    """Hash uniquement les instructions du corps (sans signature ni docstring)."""
    stmts = list(node.body)
    if (
        stmts
        and isinstance(stmts[0], ast.Expr)
        and isinstance(stmts[0].value, ast.Constant)
        and isinstance(stmts[0].value.value, str)
    ):
        stmts = stmts[1:]
    payload = "|".join(ast.dump(s, include_attributes=False) for s in stmts)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _literal_name(node: ast.AST) -> str:
    if isinstance(node, ast.Dict):
        return "dict"
    if isinstance(node, ast.List):
        return "list"
    if isinstance(node, ast.Tuple):
        return "tuple"
    if isinstance(node, ast.Set):
        return "set"
    if isinstance(node, ast.Constant):
        if node.value is None:
            return "None"
        return type(node.value).__name__
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Call):
        func = _safe_unparse(node.func)
        return f"{func}()" if func else "call"
    return "unknown"


def _return_shape(node: ast.AST) -> Dict[str, Any]:
    if isinstance(node, ast.Dict):
        keys: Dict[str, Dict[str, Any]] = {}
        for key_node, value_node in zip(node.keys, node.values):
            if key_node is None:
                continue
            if isinstance(key_node, ast.Constant) and isinstance(key_node.value, str):
                key = key_node.value
            else:
                key = _safe_unparse(key_node) or "?"
            keys[key] = _return_shape(value_node)
        return {"type": "dict", "keys": keys}
    if isinstance(node, ast.List):
        items = [_return_shape(item) for item in node.elts]
        item_shapes = {repr(item) for item in items}
        return {"type": "list", "item": items[0] if len(item_shapes) == 1 and items else {"type": "unknown"}}
    if isinstance(node, ast.Tuple):
        return {"type": "tuple", "items": [_return_shape(item) for item in node.elts]}
    if isinstance(node, ast.Set):
        return {"type": "set"}
    if isinstance(node, ast.Constant):
        return {"type": "None" if node.value is None else type(node.value).__name__}
    if isinstance(node, ast.Name):
        return {"type": "name", "name": node.id}
    if isinstance(node, ast.Call):
        func = _safe_unparse(node.func)
        return {"type": "call", "name": func or "unknown"}
    if isinstance(node, ast.IfExp):
        true_shape = _return_shape(node.body)
        false_shape = _return_shape(node.orelse)
        return true_shape if true_shape == false_shape else {"type": "union", "items": [true_shape, false_shape]}
    return {"type": _literal_name(node)}


def _extract_return_shape(node: ast.FunctionDef | ast.AsyncFunctionDef) -> Optional[Dict[str, Any]]:
    assignments: Dict[str, ast.AST] = {}
    for stmt in ast.walk(node):
        if isinstance(stmt, ast.Assign):
            for target in stmt.targets:
                if isinstance(target, ast.Name):
                    assignments[target.id] = stmt.value
        elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name) and stmt.value is not None:
            assignments[stmt.target.id] = stmt.value

    def resolve(value: ast.AST) -> Dict[str, Any]:
        if isinstance(value, ast.Name) and value.id in assignments:
            assigned = assignments[value.id]
            if assigned is not value:
                return _return_shape(assigned)
        return _return_shape(value)

    shapes: List[Dict[str, Any]] = []
    for stmt in ast.walk(node):
        if isinstance(stmt, ast.Return) and stmt.value is not None:
            shape = resolve(stmt.value)
            if shape not in shapes:
                shapes.append(shape)
    if not shapes:
        return None
    if len(shapes) == 1:
        return shapes[0]
    return {"type": "union", "items": shapes}


def _extract_params(node: ast.FunctionDef | ast.AsyncFunctionDef) -> List[ParamSymbol]:
    args = node.args
    params: List[ParamSymbol] = []

    positional_args = list(args.posonlyargs) + list(args.args)
    defaults = [None] * (len(positional_args) - len(args.defaults)) + list(args.defaults)
    pos_idx = 0

    for arg, default_node in zip(positional_args, defaults):
        default_str = _safe_unparse(default_node)
        params.append(
            ParamSymbol(
                name=arg.arg,
                type=_safe_unparse(arg.annotation) or "Any",
                default=default_str,
                optional=default_node is not None,
                position=pos_idx,
                kind="positional",
            )
        )
        pos_idx += 1

    if args.vararg is not None:
        params.append(
            ParamSymbol(
                name=f"*{args.vararg.arg}",
                type=_safe_unparse(args.vararg.annotation) or "Any",
                default=None,
                optional=True,
                position=pos_idx,
                kind="vararg",
            )
        )
        pos_idx += 1

    for arg, default_node in zip(args.kwonlyargs, args.kw_defaults):
        default_str = _safe_unparse(default_node)
        params.append(
            ParamSymbol(
                name=arg.arg,
                type=_safe_unparse(arg.annotation) or "Any",
                default=default_str,
                optional=default_node is not None,
                position=pos_idx,
                kind="kwonly",
            )
        )
        pos_idx += 1

    if args.kwarg is not None:
        params.append(
            ParamSymbol(
                name=f"**{args.kwarg.arg}",
                type=_safe_unparse(args.kwarg.annotation) or "Any",
                default=None,
                optional=True,
                position=pos_idx,
                kind="kwarg",
            )
        )

    return params


def _format_signature(
    name: str,
    params: List[ParamSymbol],
    return_type: str,
    is_async: bool,
) -> str:
    prefix = "async " if is_async else ""
    parts = []
    for p in params:
        bit = p.name
        if p.type and p.type != "Any":
            bit += f": {p.type}"
        if p.default is not None:
            bit += f" = {p.default}"
        parts.append(bit)
    return f"{prefix}{name}({', '.join(parts)}) -> {return_type}"


class PythonExtractor(BaseExtractor):
    """Extracteur Python basé sur l'AST standard."""

    def extract_surface(self, code: str, filename: str = "<memory>") -> ApiSurface:
        surface = ApiSurface(file=filename, language=self.language_name())
        try:
            tree = ast.parse(code.lstrip("\ufeff"), filename=filename)
        except (SyntaxError, ValueError, TypeError) as exc:
            surface.warnings.append(f"Erreur de parsing Python dans {filename}: {exc}")
            return surface

        dunder_all = _extract_dunder_all(tree)

        def is_exported(name: str, parent_class: Optional[str], visibility: str) -> bool:
            if parent_class is not None:
                return visibility == "public" and not parent_class.startswith("_")
            if dunder_all is not None:
                return name in dunder_all
            return visibility == "public"

        def visit(node: ast.AST, parent_class: Optional[str] = None) -> None:
            for child in ast.iter_child_nodes(node):
                if isinstance(child, ast.ClassDef):
                    cls_qname = f"{parent_class}.{child.name}" if parent_class else child.name
                    visibility = _python_visibility(child.name)
                    bases = [_safe_unparse(b) or "?" for b in child.bases]
                    exported = (
                        child.name in dunder_all
                        if dunder_all is not None and parent_class is None
                        else visibility == "public"
                    )
                    surface.classes.append(
                        ClassSymbol(
                            name=child.name,
                            qualified_name=cls_qname,
                            file=filename,
                            line=getattr(child, "lineno", 1),
                            language=self.language_name(),
                            visibility=visibility,
                            bases=bases,
                            is_exported_api=exported,
                        )
                    )
                    visit(child, parent_class=cls_qname)

                elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    qname = f"{parent_class}.{child.name}" if parent_class else child.name
                    visibility = _python_visibility(child.name)
                    # Les méthodes spéciales (__init__, etc.) sur une classe publique sont API publique
                    if parent_class is not None and child.name == "__init__":
                        visibility = "public"
                    params = _extract_params(child)
                    return_type = _safe_unparse(child.returns) or "Any"
                    decorators = [_safe_unparse(d) or "..." for d in child.decorator_list]
                    is_async = isinstance(child, ast.AsyncFunctionDef)
                    surface.functions.append(
                        FunctionSymbol(
                            name=child.name,
                            qualified_name=qname,
                            file=filename,
                            line=getattr(child, "lineno", 1),
                            language=self.language_name(),
                            visibility=visibility,
                            parent_class=parent_class,
                            params=params,
                            return_type=return_type,
                            is_async=is_async,
                            is_constructor=(parent_class is not None and child.name == "__init__"),
                            decorators=decorators,
                            body_hash=_body_hash(child),
                            is_exported_api=is_exported(child.name, parent_class, visibility),
                            signature=_format_signature(child.name, params, return_type, is_async),
                            return_shape=_extract_return_shape(child),
                        )
                    )

        visit(tree)
        return surface

    def extract(self, code: str, filename: str = "<memory>") -> List[Dict[str, Any]]:
        return [fn.to_legacy_dict() for fn in self.extract_surface(code, filename).functions]

    def supported_extensions(self) -> List[str]:
        return [".py", ".pyw"]

    def language_name(self) -> str:
        return "Python"
