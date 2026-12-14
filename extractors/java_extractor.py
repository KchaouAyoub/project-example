"""
extractors/java_extractor.py - Extracteur Java (AST javalang + fallback regex).
"""

from __future__ import annotations

import hashlib
from typing import Any, Dict, List, Optional

from .base import BaseExtractor
from .models import ApiSurface, ClassSymbol, FunctionSymbol, ParamSymbol

try:
    import javalang
except ImportError:
    javalang = None


def _format_java_type(type_node: Any) -> str:
    """Convertit un noeud type javalang en chaîne lisible (ex. List<String>, int[])."""
    if type_node is None:
        return "void"
    if isinstance(type_node, str):
        return type_node
    name = getattr(type_node, "name", None)
    if not name:
        return str(type_node)
    type_args = getattr(type_node, "arguments", None)
    if type_args:
        rendered_args = []
        for arg in type_args:
            arg_type = getattr(arg, "type", None)
            if arg_type is not None:
                rendered_args.append(_format_java_type(arg_type))
            else:
                rendered_args.append(getattr(arg, "pattern_type", None) or "?")
        name = f"{name}<{', '.join(rendered_args)}>"
    dims = getattr(type_node, "dimensions", None) or []
    if dims:
        name += "[]" * len(dims)
    return name


def _java_visibility(modifiers: Optional[set]) -> str:
    mods = set(str(m) for m in (modifiers or set()))
    if "public" in mods:
        return "public"
    if "protected" in mods:
        return "protected"
    if "private" in mods:
        return "private"
    return "package"


def _java_body_hash(body: Any) -> str:
    return hashlib.sha256(repr(body).encode("utf-8")).hexdigest()


def _java_modifiers_and_annotations(node: Any) -> List[str]:
    decorators: List[str] = []
    if getattr(node, "modifiers", None):
        decorators.extend(sorted(set(str(m) for m in node.modifiers)))
    if getattr(node, "annotations", None):
        for anno in node.annotations:
            decorators.append(f"@{anno.name}")
    return decorators


class JavaExtractor(BaseExtractor):
    """Extracteur Java avec support classes, méthodes, constructeurs, visibilité et types."""

    def extract_surface(self, code: str, filename: str = "<memory>") -> ApiSurface:
        surface = ApiSurface(file=filename, language=self.language_name())
        if javalang is None:
            fallback_funcs = self._extract_without_javalang(code, filename)
            surface.warnings.append("javalang non installé : utilisation du fallback regex pour Java.")
            for f in fallback_funcs:
                params = [
                    ParamSymbol(
                        name=name,
                        type=f["param_types"][i] if i < len(f.get("param_types", [])) else "Object",
                        default=f["param_defaults"][i] if i < len(f.get("param_defaults", [])) else None,
                        optional=(f["param_defaults"][i] is not None) if i < len(f.get("param_defaults", [])) else False,
                        position=i,
                    )
                    for i, name in enumerate(f.get("params", []))
                ]
                surface.functions.append(
                    FunctionSymbol(
                        name=f["name"],
                        qualified_name=f.get("qualified_name", f["name"]),
                        file=filename,
                        line=f.get("line", 1),
                        language=self.language_name(),
                        visibility=f.get("visibility", "public"),
                        parent_class=f.get("parent_class"),
                        params=params,
                        return_type=f.get("return_type", "void"),
                        is_async=False,
                        is_constructor=f.get("is_constructor", False),
                        decorators=f.get("decorators", []),
                        body_hash=f.get("body_hash"),
                        is_exported_api=f.get("visibility", "public") in {"public", "protected"},
                        signature=f.get("signature", f["name"]),
                    )
                )
            return surface

        try:
            tree = javalang.parse.parse(code)
        except Exception as exc:
            surface.warnings.append(f"Erreur parsing Java dans {filename}: {exc}")
            return surface

        type_nodes = (
            javalang.tree.ClassDeclaration,
            javalang.tree.InterfaceDeclaration,
            javalang.tree.EnumDeclaration,
        )

        def visit_type(type_node: Any, outer_class: Optional[str] = None) -> None:
            cls_name = type_node.name
            cls_qname = f"{outer_class}.{cls_name}" if outer_class else cls_name
            cls_vis = _java_visibility(getattr(type_node, "modifiers", None))
            bases: List[str] = []
            extends = getattr(type_node, "extends", None)
            if extends:
                if isinstance(extends, list):
                    bases.extend(_format_java_type(e) for e in extends)
                else:
                    bases.append(_format_java_type(extends))
            implements = getattr(type_node, "implements", None) or []
            bases.extend(_format_java_type(i) for i in implements)

            is_cls_public = cls_vis in {"public", "protected", "package"}
            pos = getattr(type_node, "position", None)
            surface.classes.append(
                ClassSymbol(
                    name=cls_name,
                    qualified_name=cls_qname,
                    file=filename,
                    line=pos.line if pos else 1,
                    language=self.language_name(),
                    visibility=cls_vis,
                    bases=bases,
                    is_exported_api=is_cls_public,
                )
            )

            for member in getattr(type_node, "body", None) or []:
                if isinstance(member, type_nodes):
                    visit_type(member, outer_class=cls_qname)
                elif isinstance(member, javalang.tree.MethodDeclaration):
                    name = member.name
                    params = []
                    for idx, p in enumerate(member.parameters or []):
                        p_type = _format_java_type(p.type) if p.type else "Object"
                        if getattr(p, "varargs", False):
                            p_type += "..."
                        params.append(
                            ParamSymbol(
                                name=p.name,
                                type=p_type,
                                default=None,
                                optional=bool(getattr(p, "varargs", False)),
                                position=idx,
                            )
                        )
                    return_type = _format_java_type(member.return_type) if member.return_type else "void"
                    vis = _java_visibility(member.modifiers)
                    if isinstance(type_node, javalang.tree.InterfaceDeclaration) and vis == "package":
                        vis = "public"
                    decorators = _java_modifiers_and_annotations(member)
                    mpos = getattr(member, "position", None)
                    param_sig = ", ".join(f"{p.type} {p.name}" for p in params)
                    surface.functions.append(
                        FunctionSymbol(
                            name=name,
                            qualified_name=f"{cls_qname}.{name}",
                            file=filename,
                            line=mpos.line if mpos else 1,
                            language=self.language_name(),
                            visibility=vis,
                            parent_class=cls_qname,
                            params=params,
                            return_type=return_type,
                            is_async=False,
                            is_constructor=False,
                            decorators=decorators,
                            body_hash=_java_body_hash(member.body),
                            is_exported_api=is_cls_public and vis in {"public", "protected"},
                            signature=f"{return_type} {cls_qname}.{name}({param_sig})",
                        )
                    )
                elif isinstance(member, javalang.tree.ConstructorDeclaration):
                    name = member.name
                    params = [
                        ParamSymbol(
                            name=p.name,
                            type=_format_java_type(p.type) if p.type else "Object",
                            default=None,
                            optional=bool(getattr(p, "varargs", False)),
                            position=idx,
                        )
                        for idx, p in enumerate(member.parameters or [])
                    ]
                    vis = _java_visibility(member.modifiers)
                    decorators = _java_modifiers_and_annotations(member)
                    cpos = getattr(member, "position", None)
                    param_sig = ", ".join(f"{p.type} {p.name}" for p in params)
                    surface.functions.append(
                        FunctionSymbol(
                            name=f"{name} (constructeur)",
                            qualified_name=f"{cls_qname}.<init>",
                            file=filename,
                            line=cpos.line if cpos else 1,
                            language=self.language_name(),
                            visibility=vis,
                            parent_class=cls_qname,
                            params=params,
                            return_type="constructor",
                            is_async=False,
                            is_constructor=True,
                            decorators=decorators,
                            body_hash=_java_body_hash(member.body),
                            is_exported_api=is_cls_public and vis in {"public", "protected"},
                            signature=f"{name}({param_sig})",
                        )
                    )

        for t in tree.types or []:
            if isinstance(t, type_nodes):
                visit_type(t)

        return surface

    def extract(self, code: str, filename: str = "<memory>") -> List[Dict[str, Any]]:
        return [fn.to_legacy_dict() for fn in self.extract_surface(code, filename).functions]

    def _extract_without_javalang(self, code: str, filename: str) -> List[Dict[str, Any]]:
        """Fallback regex si javalang n'est pas installé."""
        from .cpp_extractor import CppExtractor

        functions = CppExtractor().extract(code, filename)
        for function in functions:
            ret = function["return_type"]
            vis = "package"
            for mod in ("public", "protected", "private"):
                if mod in ret.split():
                    vis = mod
                    ret = " ".join(tok for tok in ret.split() if tok != mod)
            function["visibility"] = vis
            function["return_type"] = ret.strip() or "void"
            function["signature"] = (
                f"{function['return_type']} {function['name']}({', '.join(function['params'])})"
            )
        return functions

    def supported_extensions(self) -> List[str]:
        return [".java"]

    def language_name(self) -> str:
        return "Java"
