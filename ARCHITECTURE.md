# Architecture & Guide d'extension — API Change Tracker

## 1. Architecture en 4 étapes découplées

```text
1. Extraction          2. Diff & Classification       3. Analyse d'impact         4. Responsables & Sorties
extractors/            tracker/diff.py                tracker/impact.py           tracker/owners.py
  - models.py (IR)       tracker/classify.py            - Python (AST + imports)    - CODEOWNERS
  - base.py (Plugin)     - Classes & fonctions          - Java (@Test)              - .api-tracker.json/.yml
  - python_extractor     - Surcharges & renommages      - C++ (TEST / Catch2)       - @pytest.mark.metadata
  - java_extractor       - Sévérité breaking/           - Fichier, ligne, extrait,  - git blame / git log
  - cpp_extractor          potentially_breaking/safe      API, sévérité, raison   tracker/reports.py
                                                                                    - HTML / Markdown / JSON
                                                                                    - E-mail (opt-in --notify)
```

| Module | Responsabilité |
| --- | --- |
| `extractors/models.py` | Représentation intermédiaire (IR) neutre : `ParamSymbol`, `ClassSymbol`, `FunctionSymbol`, `ApiSurface`. |
| `extractors/base.py` | Interface abstraite `BaseExtractor` (contrat plugin pour chaque langage). |
| `extractors/__init__.py` | Registre `EXTRACTORS`, sélection par extension via `get_extractor`. |
| `tracker/diff.py` | Comparaison structurée de deux `ApiSurface` (et wrapper rétrocompatible `compare_api_dicts`), détection des renommages Git (`detect_git_renames`). |
| `tracker/classify.py` | Attribution des niveaux de sévérité (`breaking`, `potentially_breaking`, `non_breaking`) et des justifications (`why`). |
| `tracker/impact.py` | Détection statique multi-langages des cas de test affectés avec réduction des faux positifs (imports Python) et justification. |
| `tracker/owners.py` | Résolution des propriétaires de tests par chaîne de priorité (`CODEOWNERS` → config projet → métadonnées pytest → `git blame`/`git log` → fallback). |
| `tracker/reports.py` | Génération des rapports JSON complet, HTML (échappé contre XSS / génériques C++), Markdown CI/PR et e-mail texte+HTML. |
| `api_tracker.py` | Orchestrateur CLI et façade rétrocompatible. |
| `backend.py` & `interface.html` | API FastAPI et interface web réutilisant directement `tracker/` et `extractors/`. |

---

## 2. Langages pris en charge

- **Python** (`.py`, `.pyw`) : AST standard (`ast`), classes + héritage, méthodes avec noms qualifiés (`Classe.méthode`), types, valeurs par défaut, `*args`/`**kwargs`, `async`, décorateurs, visibilité (`_interne`, `__privé`, `__all__`), `body_hash` sur le corps seul (sans attributs de position ni docstring).
- **Java** (`.java`) : AST `javalang` (avec fallback regex), classes/interfaces/enums, constructeurs, méthodes qualifiées, formatage lisible des types génériques/tableaux (`List<String>`, `int[]`), modificateurs, annotations, visibilité et empreinte du corps de méthode.
- **C / C++** (`.c`, `.h`, `.cc`, `.hh`, `.cpp`, `.cxx`, `.hpp`) : extracteur sans dépendance externe, classes/structs, suivi des sections `public:`/`protected:`/`private:`, valeurs par défaut des paramètres, modificateurs (`static`, `virtual`, `const`, etc.) et empreinte textuelle du corps (les changements de mise en forme peuvent donc être signalés).

Quand la signature ne change pas mais que l'empreinte du corps diffère, le diff émet `BEHAVIORAL_SUSPECTED` avec la sévérité `potentially_breaking`. C'est un signalement statique, pas une preuve d'un changement de résultat : un refactoring peut produire un faux positif. Une empreinte identique n'est pas signalée.

---

## 3. Comment ajouter un nouveau langage (Plugin)

1. Créer un fichier dans `extractors/`, par exemple `extractors/ts_extractor.py`.
2. Implémenter une sous-classe de `BaseExtractor` :

```python
from typing import Any, Dict, List
from .base import BaseExtractor
from .models import ApiSurface, FunctionSymbol

class TypeScriptExtractor(BaseExtractor):
    def extract_surface(self, code: str, filename: str = "<memory>") -> ApiSurface:
        surface = ApiSurface(file=filename, language=self.language_name())
        # Remplir surface.classes et surface.functions (FunctionSymbol)
        return surface

    def extract(self, code: str, filename: str = "<memory>") -> List[Dict[str, Any]]:
        return [fn.to_legacy_dict() for fn in self.extract_surface(code, filename).functions]

    def supported_extensions(self) -> List[str]:
        return [".ts", ".tsx"]

    def language_name(self) -> str:
        return "TypeScript"
```

3. Enregistrer l'instance dans la liste `EXTRACTORS` de `extractors/__init__.py`.
4. Aucune modification n'est nécessaire dans `tracker/diff.py` ou `tracker/classify.py`.

---

## 4. Comment ajouter une nouvelle catégorie de changement

1. Dans `tracker/diff.py`, détecter la condition lors de la comparaison de deux `ClassSymbol` ou `FunctionSymbol` et appeler `_finding("NOUVEAU_CODE", family, ...)`.
2. Dans `tracker/classify.py`, ajouter `"NOUVEAU_CODE"` à `BREAKING_CODES` ou `POTENTIAL_CODES` (ou ajouter une règle dédiée dans `classify_finding`) avec son explication française dans `_breaking_why` / `_potential_why`.
3. Ajouter un test unitaire dans `tests/test_tracker_engine.py`.

---

## 5. Résolution des responsables

Ordre de priorité dans `tracker/owners.py` :
1. **`CODEOWNERS`** (`.github/CODEOWNERS`, `CODEOWNERS`, ou `docs/CODEOWNERS`).
2. **Configuration projet** (`.api-tracker.json`, `.api-tracker.yml`, ou `--config`) :
   ```json
   {
     "owners": {
       "tests/test_calc*": "math-team@company.com"
     },
     "owner_aliases": {
       "@backend-team": "backend@company.com"
     },
     "default_owner": "team-backend@company.com"
   }
   ```
3. **Marqueur pytest** `@pytest.mark.metadata(author="...")`.
4. **Historique Git** (`git blame` sur la ligne impactée, puis `git log -1 --format=%ae`).
5. **Fallback par défaut**.
