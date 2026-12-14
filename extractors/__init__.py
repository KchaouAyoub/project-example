"""
extractors/__init__.py - Registre de plugins d'extraction multi-langages.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from .base import BaseExtractor
from .cpp_extractor import CppExtractor
from .java_extractor import JavaExtractor
from .models import ApiSurface, ClassSymbol, FunctionSymbol, ParamSymbol
from .python_extractor import PythonExtractor

# Tous les extracteurs disponibles (ajouter un plugin ici pour un nouveau langage)
EXTRACTORS: List[BaseExtractor] = [
    PythonExtractor(),
    JavaExtractor(),
    CppExtractor(),
]

SUPPORTED_EXTENSIONS = {
    extension
    for extractor in EXTRACTORS
    for extension in extractor.supported_extensions()
}


def get_extractor(filename: str) -> Optional[BaseExtractor]:
    """Retourne l'extracteur correspondant à l'extension du fichier."""
    ext = os.path.splitext(filename)[1].lower()
    for extractor in EXTRACTORS:
        if ext in extractor.supported_extensions():
            return extractor
    return None


def extract_surface(code: str, filename: str = "<memory>") -> ApiSurface:
    """Extrait la surface d'API complète (classes + fonctions) selon l'extension."""
    extractor = get_extractor(filename)
    if extractor:
        return extractor.extract_surface(code, filename)
    return ApiSurface(file=filename, language="unknown")


def extract_functions(code: str, filename: str = "<memory>") -> List[Dict[str, Any]]:
    """Extrait les fonctions d'un fichier au format dict historique."""
    extractor = get_extractor(filename)
    if extractor:
        return extractor.extract(code, filename)
    return []


__all__ = [
    "ApiSurface",
    "BaseExtractor",
    "ClassSymbol",
    "CppExtractor",
    "EXTRACTORS",
    "FunctionSymbol",
    "JavaExtractor",
    "ParamSymbol",
    "PythonExtractor",
    "SUPPORTED_EXTENSIONS",
    "extract_functions",
    "extract_surface",
    "get_extractor",
]
