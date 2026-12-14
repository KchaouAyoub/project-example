"""
extractors/base.py - Classe de base (interface plugin) pour tous les extracteurs.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, List

from .models import ApiSurface


class BaseExtractor(ABC):
    """Interface commune à implémenter pour ajouter un nouveau langage."""

    @abstractmethod
    def extract(self, code: str, filename: str = "<memory>") -> List[Dict[str, Any]]:
        """Extrait les fonctions/méthodes d'un code source."""
        raise NotImplementedError

    def extract_surface(self, code: str, filename: str = "<memory>") -> ApiSurface:
        """Extrait la surface d'API complète (classes + fonctions).

        Les extracteurs historiques n'implémentant que ``extract`` restent
        compatibles via ce comportement par défaut.
        """
        return ApiSurface(file=filename, language=self.language_name())

    @abstractmethod
    def supported_extensions(self) -> List[str]:
        """Retourne les extensions de fichiers supportées."""
        raise NotImplementedError

    @abstractmethod
    def language_name(self) -> str:
        """Retourne le nom du langage."""
        raise NotImplementedError
    def _fonction_interne():
        return 1