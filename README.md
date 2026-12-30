# API Change Tracker

API Change Tracker analyse les changements d'API entre deux versions d'un projet. Il peut comparer des branches Git, des dossiers locaux ou deux fichiers précis. Il identifie les fonctions ajoutées, supprimées ou modifiées, puis recherche les tests concernés.

## Fonctionnalités

- Comparaison entre deux branches, tags ou commits Git.
- Comparaison entre deux dossiers locaux.
- Comparaison entre deux fichiers locaux précis.
- Extraction des fonctions, méthodes et classes Python, Java et C/C++ (noms qualifiés, visibilité, valeurs par défaut).
- Classification par sévérité (`breaking`, `potentially_breaking`, `non_breaking`) et filtrage des symboles privés (`--include-internal`).
- Détection des paramètres ajoutés/supprimés/réordonnés, types, valeurs par défaut, type de retour, mode asynchrone, décorateurs, corps de fonction et format de retour (clés ajoutées/supprimées/modifiées).
- Détection des tests impactés multi-langages (AST + imports Python, `@Test` Java, `TEST(...)` C++) avec ligne et justification.
- Résolution des responsables (`CODEOWNERS` → `.api-tracker.json`/`.yml` → `@pytest.mark.metadata` → `git blame`/`git log`).
- Notifications email opt-in (`--notify`) groupées par propriétaire (corps texte/HTML + pièce jointe JSON).
- Rapports HTML (échappé), Markdown (`--format md`) et JSON complet (`--json`).
- Option CI `--fail-on-breaking` (code de sortie `2` en cas de changement cassant) et workflow GitHub Actions d'exemple.
- Voir [ARCHITECTURE.md](ARCHITECTURE.md) pour les détails d'architecture et le guide d'extension.

## Structure

```text
project-example/
|-- api_tracker.py          # CLI et moteur de comparaison
|-- backend.py              # API/backend du projet
|-- extractors/             # Extracteurs Python, Java et C/C++
|-- examples/               # Fichiers exemples à analyser
|-- tests/                  # Tests pytest
|-- interface.html          # Interface HTML
|-- pytest.ini              # Configuration pytest
`-- README.md
```

Les dossiers `__pycache__`, `.pytest_cache` et les rapports générés ne doivent pas être ajoutés aux commits.

## Prérequis

- Python 3.10 ou supérieur recommandé.
- Git pour les comparaisons entre références Git.
- `pytest` pour lancer les tests.

Installer pytest :

```powershell
python -m pip install pytest
```

Le module `extractors` est local au projet. Aucune installation de bibliothèque externe n'est nécessaire pour exécuter le tracker.

## Installation depuis GitHub

```powershell
cd E:\summer-internship
git clone https://github.com/KchaouAyoub/project-example.git project-example
cd project-example
```

Vérifier le dépôt :

```powershell
git status
git branch -a
git log -3 --oneline
```

## Utilisation de base

La forme générale est :

```powershell
python api_tracker.py [repository] --old-ref ANCIENNE_VERSION --new-ref NOUVELLE_VERSION
```

`old-ref` représente l'ancienne version et `new-ref` la nouvelle version.

### Comparer deux branches

```powershell
python api_tracker.py . `
  --old-ref master `
  --new-ref test-branch
```

La branche `test-branch` doit exister localement ou être récupérée depuis le dépôt distant :

```powershell
git fetch origin
git switch -c test-branch origin/test-branch
```

Pour créer une nouvelle branche depuis l'état courant :

```powershell
git switch -c test-branch
git add api_tracker.py examples\calculator.py
git commit -m "Update calculator API"
git push -u origin test-branch
```

### Comparer HEAD avec le working tree

Pour comparer le dernier commit avec les fichiers actuellement présents :

```powershell
python api_tracker.py . `
  --old-ref HEAD `
  --new-ref HEAD
```

Quand `old-ref` et `new-ref` valent `HEAD`, l'ancienne version est lue dans Git et la nouvelle version est lue sur le disque.

### Comparer deux dossiers

```powershell
python api_tracker.py . `
  --old-ref C:\projets\version-1 `
  --new-ref C:\projets\version-2
```

Tous les fichiers supportés présents dans les deux dossiers sont analysés.

### Comparer deux fichiers précis

```powershell
python api_tracker.py . `
  --old-ref examples\calculator.py `
  --new-ref C:\projets\ancienne-version\calculator.py
```

Seuls les deux fichiers indiqués sont analysés.

Les deux références locales doivent être toutes les deux des fichiers ou toutes les deux des dossiers. Un fichier et un dossier mélangés produisent une erreur `MIXED_FILE_DIRECTORY`.

## Options CLI

```text
--old-ref REF       Ancienne branche, tag, commit, fichier ou dossier
--new-ref REF       Nouvelle branche, tag, commit, fichier ou dossier
--output, -o FILE   Génère un rapport (html, md ou json)
--format FMT        Format du rapport : html, md ou json
--include-internal  Inclut les symboles internes/privés dans l'analyse
--notify            Envoie réellement les notifications SMTP aux responsables
--email EMAIL       Envoie les notifications à une adresse unique (avec --notify)
--fail-on-breaking  Retourne le code 2 si des changements breaking sont détectés (CI)
--config FILE       Chemin vers un fichier .api-tracker.json ou .api-tracker.yml
--verbose, -v       Affiche les informations détaillées pendant l'analyse
--json              Affiche le rapport JSON complet sur stdout
--help              Affiche l'aide
```

Afficher l'aide complète :

```powershell
python api_tracker.py --help
```

## Tests impactés

Les tests Python sont reconnus comme impactés lorsqu'ils contiennent un véritable appel de fonction, par exemple :

```python
result = add(2, 3)
```

Le simple texte `add` dans une chaîne, un dictionnaire, un commentaire ou du code Java/C++ ne suffit pas pour marquer un test Python comme impacté.

Les tests doivent idéalement déclarer leur langage avec le marqueur pytest :

```python
import pytest

@pytest.mark.metadata(
    id="1",
    author="alice",
    domain="PYTHON",
    maxSeverity="major",
)
def test_add():
    assert add(2, 3) == 5
```

Domaines reconnus :

- `PYTHON`, `PY`, `MATH`, `EXCEPTION`
- `JAVA`
- `CPP`, `CPLUSPLUS`, `C++`

Le tracker utilise le domaine déclaré pour éviter de notifier un test Java ou C++ lorsqu'une API Python est modifiée.

Lancer tous les tests :

```powershell
python -m pytest tests
```

Lancer un fichier de tests :

```powershell
python -m pytest tests\test_calculator.py -v
```

## Notifications email

Sans `--email`, les destinataires sont déterminés par `TEST_OWNER_EMAILS` dans `api_tracker.py` :

```python
TEST_OWNER_EMAILS = {
    "alice": "alice@example.com",
    "unknown": "team@example.com",
}
```

Avec une adresse précise :

```powershell
python api_tracker.py . `
  --old-ref master `
  --new-ref test-branch `
  --email destinataire@example.com
```

Configuration SMTP par variables d'environnement PowerShell :

```powershell
$env:API_TRACKER_SMTP_HOST = "smtp.gmail.com"
$env:API_TRACKER_SMTP_PORT = "465"
$env:API_TRACKER_SMTP_USER = "expediteur@example.com"
$env:API_TRACKER_SMTP_PASSWORD = "mot-de-passe-ou-mot-de-passe-application"
$env:API_TRACKER_SMTP_FROM_NAME = "API Change Tracker"
```

Ces variables sont lues automatiquement à chaque envoi : le programme ne demande donc plus l'adresse ni le mot de passe dans le terminal. Le nom d'expéditeur est `API Change Tracker` par défaut. Pour Gmail, un mot de passe d'application peut être nécessaire. Ne placez jamais un mot de passe réel dans Git.

## Rapports

Générer un rapport HTML :

```powershell
python api_tracker.py . `
  --old-ref master `
  --new-ref test-branch `
  --output report.html
```

Le rapport contient le résumé des fonctions ajoutées, supprimées ou modifiées ainsi que les tests impactés.

## Sortie JSON

Utiliser `--json` pour recevoir une sortie exploitable par un autre programme :

```powershell
python api_tracker.py . `
  --old-ref master `
  --new-ref test-branch `
  --json
```

Exemple de résultat réussi :

```json
{
  "status": "success",
  "summary": {
    "added": 1,
    "removed": 0,
    "modified": 1,
    "impacted_tests": 1
  }
}
```

Exemple d'erreur :

```json
{
  "status": "error",
  "code": "INVALID_REF",
  "message": "La référence Git 'unknown-branch' n'existe pas.",
  "details": {
    "reference": "unknown-branch"
  }
}
```

Sans `--json`, le programme affiche un résumé console lisible.

## Codes d'erreur

| Code | Signification |
| --- | --- |
| `INVALID_GIT_REPO` | Le chemin du repository n'est pas un dépôt Git valide. |
| `INVALID_REF` | Une branche, un tag ou un commit demandé n'existe pas. |
| `MISSING_PATH` | Un fichier ou un dossier local demandé n'existe pas. |
| `MIXED_FILE_DIRECTORY` | Une référence est un fichier et l'autre est un dossier. |
| `FILE_READ_ERROR` | Un fichier local ne peut pas être lu. |
| `UNEXPECTED_ERROR` | Une erreur non prévue s'est produite. |

## Dépannage

### `ImportError: cannot import name 'SUPPORTED_EXTENSIONS'`

Vérifier que le dossier `extractors` contient bien ses fichiers source :

```text
extractors/__init__.py
extractors/base.py
extractors/python_extractor.py
extractors/java_extractor.py
extractors/cpp_extractor.py
```

Ne pas utiliser uniquement un dossier `__pycache__` : les fichiers `.py` sont nécessaires.

### `INVALID_REF`

Afficher les branches disponibles :

```powershell
git branch -a
```

Récupérer les branches distantes :

```powershell
git fetch origin
git branch -r
```

### Conflit Git après `git stash pop`

Vérifier l'état :

```powershell
git status
```

Résoudre les conflits avant de changer de branche ou de faire un commit. Ne pas utiliser `git add .` si des rapports ou des caches non désirés sont présents.

## Commit propre

Voir les modifications :

```powershell
git diff
```

Ajouter uniquement les sources nécessaires :

```powershell
git add api_tracker.py examples\calculator.py extractors\*.py README.md
```

Vérifier ce qui sera commit :

```powershell
git diff --cached --name-status
```

Créer le commit :

```powershell
git commit -m "Improve API change tracking"
```

Puis envoyer la branche :

```powershell
git push
```
