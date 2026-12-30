"""
tracker/classify.py - Classification des changements par sévérité (breaking / potentially_breaking / non_breaking).
"""

from __future__ import annotations

from typing import Any, Dict

SEVERITY_BREAKING = "breaking"
SEVERITY_POTENTIAL = "potentially_breaking"
SEVERITY_SAFE = "non_breaking"

_SEVERITY_RANK = {
    SEVERITY_SAFE: 0,
    SEVERITY_POTENTIAL: 1,
    SEVERITY_BREAKING: 2,
}

BREAKING_CODES = {
    "CLASS_REMOVED",
    "CLASS_BASES_CHANGED",
    "FN_REMOVED",
    "PARAM_REMOVED",
    "PARAM_REORDERED",
    "PARAM_TYPE_CHANGED",
    "RETURN_TYPE_CHANGED",
    "ASYNC_CHANGED",
    "VISIBILITY_DOWN",
    "RETURN_KEYS_REMOVED",
    "RETURN_KEY_FORMAT_CHANGED",
    "RETURN_FORMAT_CHANGED",
}

POTENTIAL_CODES = {
    "PARAM_DEFAULT_CHANGED",
    "PARAM_OPTIONAL_INSERTED",
    "PARAM_RENAMED",
    "DECORATORS_CHANGED",
    "BEHAVIORAL_SUSPECTED",
    "RETURN_KEYS_ADDED",
}


def max_severity(severities: list[str]) -> str:
    if not severities:
        return SEVERITY_SAFE
    return max(severities, key=lambda s: _SEVERITY_RANK.get(s, 0))

def classify_finding(finding: Dict[str, Any]) -> Dict[str, Any]:
    """Enrichit un finding avec `severity`, `is_breaking` et `why`."""
    code = str(finding.get("code", ""))
    is_api = bool(finding.get("is_api", True))
    extra = finding.get("extra") or {}

    if not is_api:
        finding["severity"] = SEVERITY_SAFE
        finding["is_breaking"] = False
        finding["why"] = "Symbole interne/privé (hors surface d'API publique)."
        return finding

    if code == "PARAM_ADDED":
        if extra.get("optional") and extra.get("at_end"):
            finding["severity"] = SEVERITY_SAFE
            finding["is_breaking"] = False
            finding["why"] = "Paramètre optionnel ajouté en fin de signature."
            return finding
        if extra.get("optional") and not extra.get("at_end"):
            finding["severity"] = SEVERITY_POTENTIAL
            finding["is_breaking"] = False
            finding["why"] = "Paramètre optionnel inséré avant la fin : les appels positionnels peuvent casser."
            return finding
        finding["severity"] = SEVERITY_BREAKING
        finding["is_breaking"] = True
        finding["why"] = "Paramètre obligatoire ajouté à une API publique."
        return finding

    if code in {"FN_ADDED", "CLASS_ADDED"}:
        finding["severity"] = SEVERITY_SAFE
        finding["is_breaking"] = False
        finding["why"] = "Ajout rétrocompatible."
        return finding

    if code in BREAKING_CODES:
        finding["severity"] = SEVERITY_BREAKING
        finding["is_breaking"] = True
        finding["why"] = _breaking_why(code)
        return finding

    if code in POTENTIAL_CODES:
        finding["severity"] = SEVERITY_POTENTIAL
        finding["is_breaking"] = False
        finding["why"] = _potential_why(code)
        return finding

    finding["severity"] = SEVERITY_SAFE
    finding["is_breaking"] = False
    finding["why"] = "Changement non cassant."
    return finding


def _breaking_why(code: str) -> str:
    return {
        "CLASS_REMOVED": "Classe publique supprimée.",
        "CLASS_BASES_CHANGED": "Hiérarchie d'héritage de la classe modifiée.",
        "FN_REMOVED": "Fonction ou méthode publique supprimée.",
        "PARAM_REMOVED": "Paramètre supprimé d'une signature publique.",
        "PARAM_REORDERED": "Paramètres réordonnés : les appels positionnels sont cassés.",
        "PARAM_TYPE_CHANGED": "Type d'un paramètre modifié.",
        "RETURN_TYPE_CHANGED": "Type de retour modifié.",
        "ASYNC_CHANGED": "Mode synchrone/asynchrone modifié.",
        "VISIBILITY_DOWN": "Visibilité réduite (ex. public → private).",
        "RETURN_KEYS_REMOVED": "Clés supprimées du format de retour.",
        "RETURN_KEY_FORMAT_CHANGED": "Format ou type modifié pour une clé du retour.",
        "RETURN_FORMAT_CHANGED": "Format de retour modifié.",
    }.get(code, "Contrat d'API publique modifié.")


def _potential_why(code: str) -> str:
    return {
        "PARAM_DEFAULT_CHANGED": "Valeur par défaut modifiée : le comportement peut changer pour les appelants existants.",
        "PARAM_OPTIONAL_INSERTED": "Paramètre optionnel inséré au milieu de la liste.",
        "PARAM_RENAMED": "Paramètre renommé à la même position : les appels par mot-clé peuvent casser.",
        "DECORATORS_CHANGED": "Décorateurs ou modificateurs modifiés.",
        "BEHAVIORAL_SUSPECTED": "Signature inchangée mais corps de la fonction modifié.",
        "RETURN_KEYS_ADDED": "Clés ajoutées au format de retour.",
    }.get(code, "Changement potentiellement cassant.")
