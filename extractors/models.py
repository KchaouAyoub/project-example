"""
extractors/models.py - Représentation intermédiaire (IR) neutre multi-langages.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class ParamSymbol:
    name: str
    type: str = "Any"
    default: Optional[str] = None
    optional: bool = False
    position: int = 0
    kind: str = "positional"  # positional | vararg | kwonly | kwarg

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ClassSymbol:
    name: str
    qualified_name: str
    file: str
    line: int = 1
    language: str = "unknown"
    visibility: str = "public"
    bases: List[str] = field(default_factory=list)
    is_exported_api: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class FunctionSymbol:
    name: str
    qualified_name: str
    file: str
    line: int = 1
    language: str = "unknown"
    visibility: str = "public"
    parent_class: Optional[str] = None
    params: List[ParamSymbol] = field(default_factory=list)
    return_type: str = "Any"
    is_async: bool = False
    is_constructor: bool = False
    decorators: List[str] = field(default_factory=list)
    body_hash: Optional[str] = None
    is_exported_api: bool = True
    signature: str = ""
    return_shape: Optional[Dict[str, Any]] = None

    def to_legacy_dict(self) -> Dict[str, Any]:
        """Convertit vers le format dict historique compatible avec les tests/CLI."""
        return {
            "name": self.name,
            "qualified_name": self.qualified_name,
            "parent_class": self.parent_class,
            "params": [p.name for p in self.params],
            "param_types": [p.type for p in self.params],
            "param_defaults": [p.default for p in self.params],
            "param_details": [p.to_dict() for p in self.params],
            "return_type": self.return_type,
            "is_async": self.is_async,
            "is_constructor": self.is_constructor,
            "visibility": self.visibility,
            "is_exported_api": self.is_exported_api,
            "decorators": list(self.decorators),
            "body_hash": self.body_hash,
            "file": self.file,
            "line": self.line,
            "language": self.language,
            "signature": self.signature,
            "return_shape": self.return_shape,
            "return_keys": (
                sorted(self.return_shape.get("keys", {}).keys())
                if self.return_shape and self.return_shape.get("type") == "dict"
                else []
            ),
        }


@dataclass
class ApiSurface:
    file: str
    language: str = "unknown"
    classes: List[ClassSymbol] = field(default_factory=list)
    functions: List[FunctionSymbol] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "file": self.file,
            "language": self.language,
            "classes": [c.to_dict() for c in self.classes],
            "functions": [f.to_legacy_dict() for f in self.functions],
            "warnings": list(self.warnings),
        }
