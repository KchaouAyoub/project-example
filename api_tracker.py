import argparse
import ast
import json
import os
import re
import smtplib
import subprocess
import sys
from datetime import datetime
from email.message import EmailMessage
from typing import Any, Dict, List, Optional

from extractors import (
    SUPPORTED_EXTENSIONS,
    extract_functions as extract_source_functions,
    extract_surface,
)
from tracker import (
    analyze_impact,
    build_json_report,
    compare_api_dicts,
    compare_surfaces,
    detect_git_renames,
    generate_html_report as _render_html_report,
    generate_markdown_report,
    load_tracker_config,
    resolve_owners,
)
from tracker.impact import TEST_EXTENSIONS, iter_test_files as _iter_test_files
from tracker.owners import DEFAULT_OWNER_ALIASES
from tracker.reports import _compute_summary, build_email_content

# Gestion des erreurs

ERROR_CODES = {
    "invalid_repo": "INVALID_GIT_REPO",
    "invalid_ref": "INVALID_REF",
    "missing_path": "MISSING_PATH",
    "mixed_paths": "MIXED_FILE_DIRECTORY",
    "read_file": "FILE_READ_ERROR",
}


class TrackerError(Exception):
    def __init__(self, code: str, message: str, **details):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details


def error_payload(exception: Exception) -> Dict[str, Any]:
    if isinstance(exception, TrackerError):
        return {
            "status": "error",
            "code": exception.code,
            "message": exception.message,
            "details": exception.details,
        }
    return {
        "status": "error",
        "code": "UNEXPECTED_ERROR",
        "message": str(exception),
        "details": {"type": type(exception).__name__},
    }


# Extraction & comparaison (API publique rétrocompatible)

FUNC_TYPES = (ast.FunctionDef, ast.AsyncFunctionDef)


def extract_functions(code: str, filename: str = "<memory>") -> List[Dict[str, Any]]:
    return extract_source_functions(code, filename)


def compare_apis(
    v1: List[Dict[str, Any]],
    v2: List[Dict[str, Any]],
    include_internal: bool = True,
) -> Dict[str, Any]:
    """Compare deux listes de dicts de fonctions (wrapper rétrocompatible)."""
    return compare_api_dicts(v1, v2, include_internal=include_internal)


# Git & lecture locale

def git_cmd(repo: str, *args: str) -> str:
    r = subprocess.run(
        ["git", *args],
        cwd=repo,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
    )
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or f"Git failed: {' '.join(args)}")
    return r.stdout.strip()


def is_git_repo(repo: str) -> bool:
    try:
        git_cmd(repo, "rev-parse", "--is-inside-work-tree")
        return True
    except Exception:
        return False


def list_py_at_ref(repo: str, ref: str) -> List[str]:
    try:
        out = git_cmd(repo, "ls-tree", "-r", "--name-only", ref)
        return sorted(
            f for f in out.splitlines() if os.path.splitext(f)[1].lower() in SUPPORTED_EXTENSIONS
        )
    except Exception:
        return []


def read_from_git(repo: str, path: str, ref: str) -> str:
    try:
        return git_cmd(repo, "show", f"{ref}:{path}")
    except Exception:
        return ""


def list_py_local(repo: str) -> List[str]:
    files: List[str] = []
    for root, dirs, names in os.walk(repo):
        dirs[:] = [
            d for d in dirs if d not in {".git", "__pycache__", ".venv", "venv", "node_modules"}
        ]
        for n in names:
            if os.path.splitext(n)[1].lower() in SUPPORTED_EXTENSIONS:
                rel = os.path.relpath(os.path.join(root, n), repo).replace("\\", "/")
                files.append(rel)
    return sorted(files)


def read_local(repo: str, path: str) -> str:
    full = os.path.join(repo, path)
    if not os.path.exists(full):
        return ""
    with open(full, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def local_reference_files(path: str) -> Dict[str, str]:
    if os.path.isfile(path):
        return {os.path.basename(path): path}
    return {relative: os.path.join(path, relative) for relative in list_py_local(path)}


def resolve_local_references(old_ref: str, new_ref: str):
    old_path = os.path.abspath(old_ref) if os.path.exists(old_ref) else None
    new_path = os.path.abspath(new_ref) if os.path.exists(new_ref) else None
    if not old_path and not new_path:
        return None
    if not old_path or not new_path:
        missing = old_ref if not old_path else new_ref
        raise TrackerError(
            ERROR_CODES["missing_path"],
            f"Le chemin local '{missing}' n'existe pas.",
            old_ref=old_ref,
            new_ref=new_ref,
        )
    if os.path.isfile(old_path) != os.path.isfile(new_path):
        raise TrackerError(
            ERROR_CODES["mixed_paths"],
            "Les références locales doivent être deux fichiers ou deux dossiers.",
            old_ref=old_ref,
            new_ref=new_ref,
        )
    return old_path, new_path


# Tests impactés (API rétrocompatible)

def _language_from_path(file_path: str) -> Optional[str]:
    ext = os.path.splitext(file_path or "")[1].lower()
    mapping = {
        ".py": "PYTHON",
        ".pyw": "PYTHON",
        ".java": "JAVA",
        ".c": "CPP",
        ".cc": "CPP",
        ".cpp": "CPP",
        ".cxx": "CPP",
        ".h": "CPP",
        ".hh": "CPP",
        ".hpp": "CPP",
    }
    return mapping.get(ext)


def _normalize_test_domain(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    domain = value.strip().upper()
    if domain in {"PYTHON", "MATH", "EXCEPTION", "PY"}:
        return "PYTHON"
    if domain in {"JAVA"}:
        return "JAVA"
    if domain in {"CPP", "CPLUSPLUS", "C++"}:
        return "CPP"
    return None


def _infer_test_domain(segment: str) -> Optional[str]:
    if re.search(r"\b(public|private|protected)\s+(?:static\s+)?[\w<>]+\s+\w+\s*\(", segment):
        return "JAVA"
    if re.search(r"(?:#include\s*[<\"]|\b(?:int|float|double|void)\s+\w+\s*\([^)]*\)\s*\{)", segment):
        return "CPP"
    return "PYTHON"


def find_impacted_tests(test_path: str, changed_funcs: List[Any]) -> List[str]:
    """API rétrocompatible retournant les noms de tests impactés dans un fichier."""
    impacted = set()
    try:
        with open(test_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        is_python = os.path.splitext(test_path)[1].lower() == ".py"
        tree = ast.parse(content) if is_python else None
        symbol_languages: List[tuple[str, Optional[str]]] = []
        for item in changed_funcs:
            if isinstance(item, dict):
                symbol = str(item.get("name", ""))
                change_lang = _normalize_test_domain(_language_from_path(str(item.get("file", ""))))
            else:
                symbol = str(item)
                change_lang = None
            if symbol:
                symbol_languages.append((symbol.split(".")[-1].split("::")[-1], change_lang))

        if not symbol_languages:
            return []

        if tree is None:
            inferred_domain = _infer_test_domain(content)
            for symbol, change_lang in symbol_languages:
                if change_lang and inferred_domain and change_lang != inferred_domain:
                    continue
                if re.search(rf"(?<![A-Za-z0-9_]){re.escape(symbol)}(?![A-Za-z0-9_])", content):
                    return [os.path.splitext(os.path.basename(test_path))[0]]
            return []

        def test_matches(node: ast.AST) -> bool:
            name = getattr(node, "name", "")
            if not name.startswith("test"):
                return False
            metadata = extract_test_metadata(test_path, name)
            test_domain = _normalize_test_domain(metadata.get("domain"))
            segment = ast.get_source_segment(content, node) or ""
            inferred_domain = _infer_test_domain(segment)
            python_calls = {
                child.func.id
                for child in ast.walk(node)
                if isinstance(child, ast.Call) and isinstance(child.func, ast.Name)
            }
            python_calls.update(
                child.func.attr
                for child in ast.walk(node)
                if isinstance(child, ast.Call) and isinstance(child.func, ast.Attribute)
            )
            for symbol, change_lang in symbol_languages:
                effective_domain = test_domain or inferred_domain
                if change_lang and effective_domain and change_lang != effective_domain:
                    continue
                if change_lang == "PYTHON":
                    if symbol in python_calls:
                        return True
                elif re.search(rf"(?<![A-Za-z0-9_]){re.escape(symbol)}(?![A-Za-z0-9_])", segment):
                    return True
            return False

        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and test_matches(node):
                impacted.add(node.name)
    except Exception:
        pass
    return sorted(impacted)


TEST_OWNER_EMAILS = dict(DEFAULT_OWNER_ALIASES)


def extract_test_metadata(test_file: str, test_name: str) -> Dict[str, Any]:
    """Extrait les valeurs @pytest.mark.metadata sans importer le module de test."""
    default = {
        "author": "unknown",
        "domain": "unknown",
        "severity": "unknown",
        "id": "unknown",
    }
    try:
        with open(test_file, "r", encoding="utf-8") as file:
            tree = ast.parse(file.read(), filename=test_file)
    except (OSError, SyntaxError):
        return default

    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if node.name != test_name:
            continue
        for decorator in node.decorator_list:
            is_metadata = (
                isinstance(decorator, ast.Call)
                and isinstance(decorator.func, ast.Attribute)
                and decorator.func.attr == "metadata"
                and isinstance(decorator.func.value, ast.Attribute)
                and decorator.func.value.attr == "mark"
            )
            if not is_metadata:
                continue
            values = dict(default)
            names = {"id", "author", "domain", "maxSeverity"}
            for keyword in decorator.keywords:
                if keyword.arg in names and isinstance(keyword.value, ast.Constant):
                    key = "severity" if keyword.arg == "maxSeverity" else keyword.arg
                    values[key] = keyword.value.value
            return values
    return default


def find_test_dirs(repo: str) -> List[str]:
    dirs = set()
    patterns = ("tests", "test", "testing", "unittest")
    for root, _, files in os.walk(repo):
        if ".git" in root:
            continue
        base = os.path.basename(root).lower()
        if any(p in base for p in patterns):
            dirs.add(root)
        for f in files:
            if f.startswith("test_") and f.endswith(".py"):
                dirs.add(root)
                break
    return sorted(dirs)


def iter_test_files(repo: str):
    return _iter_test_files(repo)


def find_owner_for_test(repo_path: str, test_name: str) -> str:
    """Trouve l'e-mail mappé d'un auteur de test."""
    for test_dir in find_test_dirs(repo_path):
        for root, _, files in os.walk(test_dir):
            for filename in files:
                if not filename.endswith(".py"):
                    continue
                test_file = os.path.join(root, filename)
                metadata = extract_test_metadata(test_file, test_name)
                if metadata["author"] != "unknown":
                    return TEST_OWNER_EMAILS.get(
                        metadata["author"], TEST_OWNER_EMAILS["unknown"]
                    )
    return TEST_OWNER_EMAILS["unknown"]


def _json_safe(value: Any) -> Any:
    if isinstance(value, set):
        return sorted(value)
    if isinstance(value, list):
        return [_json_safe(item) for item in value]
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    return value


def build_notification_message(
    repo: str,
    changes: Dict[str, Any],
    impacted_tests: List[Any],
) -> str:
    repository_path = os.path.abspath(os.path.expanduser(repo))
    payload = {
        "analysis_date": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "repository": repo,
        "repository_path": repository_path,
        "summary": {
            "added": len(changes.get("added", [])),
            "removed": len(changes.get("removed", [])),
            "modified": len(changes.get("modified", [])),
        },
        "impacted_tests": impacted_tests,
        "changes": {
            "added": changes.get("added", []),
            "removed": changes.get("removed", []),
            "modified": changes.get("modified", []),
        },
    }
    return json.dumps(_json_safe(payload), ensure_ascii=False, indent=2)


def send_email_notification(
    recipient: str,
    subject: str,
    body: str,
    text_body: Optional[str] = None,
    html_body: Optional[str] = None,
) -> None:
    host = os.environ.get("API_TRACKER_SMTP_HOST", "smtp.gmail.com")
    port = int(os.environ.get("API_TRACKER_SMTP_PORT", "465"))
    sender = os.environ.get("API_TRACKER_SMTP_USER", "api.change.tracker@gmail.com").strip()
    password = os.environ.get("API_TRACKER_SMTP_PASSWORD", "")
    if not sender or not password:
        raise ValueError("Adresse et mot de passe SMTP obligatoires (API_TRACKER_SMTP_USER / API_TRACKER_SMTP_PASSWORD)")

    message = EmailMessage()
    display_name = os.environ.get("API_TRACKER_SMTP_FROM_NAME", "API Change Tracker")
    message["From"] = f"{display_name} <{sender}>"
    message["To"] = recipient
    message["Subject"] = subject
    if text_body:
        message.set_content(text_body)
        if html_body:
            message.add_alternative(html_body, subtype="html")
    message.add_attachment(
        body.encode("utf-8"),
        maintype="application",
        subtype="json",
        filename="API_change.json",
    )
    with smtplib.SMTP_SSL(host, port) as smtp:
        smtp.login(sender, password)
        refused = smtp.send_message(message)
        if refused:
            raise smtplib.SMTPRecipientsRefused(refused)


def notify_impacted_tests(
    repo_path: str,
    changes: Dict[str, Any],
    impacted_tests: List[Any],
    owners: Optional[List[Dict[str, Any]]] = None,
    recipient_override: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Envoie un e-mail groupé par responsable avec résumé lisible + pièce jointe JSON."""
    if not impacted_tests:
        print("Aucun test impacté à notifier.")
        return []

    if recipient_override:
        groups = [{"email": recipient_override, "impacts": impacted_tests}]
    elif owners:
        groups = owners
    else:
        owner_map: Dict[str, List[Any]] = {}
        for test in impacted_tests:
            name = test.get("test_name", "") if isinstance(test, dict) else str(test)
            owner = find_owner_for_test(repo_path, name)
            owner_map.setdefault(owner, []).append(test)
        groups = [{"email": k, "impacts": v} for k, v in owner_map.items()]

    sent_log: List[Dict[str, Any]] = []
    for group in groups:
        recipient = group["email"]
        items = group.get("impacts") or []
        if not items:
            continue
        subject = f"[API Change] {len(items)} test(s) impacté(s)"
        json_body = build_notification_message(repo_path, changes, items)
        text_body, html_body = build_email_content(repo_path, changes, items)
        send_email_notification(recipient, subject, json_body, text_body=text_body, html_body=html_body)
        sent_log.append({"email": recipient, "test_count": len(items), "status": "sent"})
        print(f"E-mail envoyé à {recipient} pour {len(items)} test(s).")
    return sent_log


# Détection des changements (orchestration extraction + diff)

def _merge_changes(target: Dict[str, Any], file_changes: Dict[str, Any]) -> None:
    target["added"].extend(file_changes.get("added", []))
    target["removed"].extend(file_changes.get("removed", []))
    target["modified"].extend(file_changes.get("modified", []))
    target["findings"].extend(file_changes.get("findings", []))
    for kind in ("added", "removed", "modified"):
        target["classes"][kind].extend(file_changes.get("classes", {}).get(kind, []))


def detect_changes(
    repo: str,
    old_ref: str,
    new_ref: str,
    verbose: bool = False,
    include_internal: bool = False,
) -> Dict[str, Any]:
    changes: Dict[str, Any] = {
        "added": [],
        "removed": [],
        "modified": [],
        "classes": {"added": [], "removed": [], "modified": []},
        "findings": [],
        "renames": {},
    }

    local_refs = resolve_local_references(old_ref, new_ref)
    if local_refs:
        old_path, new_path = local_refs
        old_files = local_reference_files(old_path)
        new_files = local_reference_files(new_path)
        for path in sorted(old_files.keys() | new_files.keys()):
            old_src = (
                read_local(os.path.dirname(old_files[path]), os.path.basename(old_files[path]))
                if path in old_files
                else ""
            )
            new_src = (
                read_local(os.path.dirname(new_files[path]), os.path.basename(new_files[path]))
                if path in new_files
                else ""
            )
            old_surface = extract_surface(old_src, path)
            new_surface = extract_surface(new_src, path)
            file_changes = compare_surfaces(old_surface, new_surface, include_internal=include_internal)
            _merge_changes(changes, file_changes)
        return changes

    if not is_git_repo(repo):
        raise TrackerError(
            ERROR_CODES["invalid_repo"],
            f"'{repo}' n'est pas un dépôt Git valide.",
            repository=repo,
        )
    for ref in (old_ref, new_ref):
        try:
            git_cmd(repo, "rev-parse", "--verify", ref)
        except RuntimeError as exc:
            raise TrackerError(
                ERROR_CODES["invalid_ref"],
                f"La référence Git '{ref}' n'existe pas.",
                reference=ref,
                repository=repo,
                reason=str(exc),
            ) from exc

    renames = detect_git_renames(repo, old_ref, new_ref)
    changes["renames"] = renames

    if old_ref == new_ref:
        old_files = set(list_py_at_ref(repo, old_ref))
        new_files = set(list_py_local(repo))
    else:
        old_files = set(list_py_at_ref(repo, old_ref))
        new_files = set(list_py_at_ref(repo, new_ref))

    # Construire les paires (old_file, new_file) en tenant compte des renommages Git
    paired_new = set()
    pairs: List[tuple[Optional[str], Optional[str], str]] = []
    for old_f in sorted(old_files):
        new_f = renames.get(old_f)
        if new_f and new_f in new_files:
            paired_new.add(new_f)
            pairs.append((old_f, new_f, new_f))
        elif old_f in new_files:
            paired_new.add(old_f)
            pairs.append((old_f, old_f, old_f))
        else:
            pairs.append((old_f, None, old_f))
    for new_f in sorted(new_files - paired_new):
        pairs.append((None, new_f, new_f))

    for old_f, new_f, display_path in pairs:
        old_src = read_from_git(repo, old_f, old_ref) if old_f else ""
        if new_f:
            new_src = read_local(repo, new_f) if old_ref == new_ref else read_from_git(repo, new_f, new_ref)
        else:
            new_src = ""
        old_surface = extract_surface(old_src, old_f or display_path)
        new_surface = extract_surface(new_src, new_f or display_path)
        file_changes = compare_surfaces(old_surface, new_surface, include_internal=include_internal)
        _merge_changes(changes, file_changes)

    return changes


def generate_html_report(
    changes: Dict[str, Any],
    impacted_tests: List[Any],
    output_path: str = "report.html",
    repo: Optional[str] = None,
    old_ref: str = "",
    new_ref: str = "",
    owners: Optional[List[Dict[str, Any]]] = None,
) -> str:
    return _render_html_report(
        changes,
        impacted_tests,
        output_path=output_path,
        repo=repo,
        old_ref=old_ref,
        new_ref=new_ref,
        owners=owners,
    )


# CLI

def main() -> None:
    parser = argparse.ArgumentParser(description="API Change Tracker")
    parser.add_argument("path", nargs="?", default=os.getcwd(), help="Chemin du dépôt")
    parser.add_argument("--old-ref", default="HEAD", help="Ancienne référence Git, dossier ou fichier")
    parser.add_argument("--new-ref", default="HEAD", help="Nouvelle référence Git, dossier ou fichier")
    parser.add_argument("--output", "-o", help="Fichier de rapport à générer")
    parser.add_argument(
        "--format",
        choices=["html", "md", "json"],
        default=None,
        help="Format du rapport (html, md ou json)",
    )
    parser.add_argument(
        "--include-internal",
        action="store_true",
        help="Inclure les symboles internes/privés dans l'analyse",
    )
    parser.add_argument(
        "--notify",
        action="store_true",
        help="Envoyer réellement les notifications SMTP aux responsables",
    )
    parser.add_argument(
        "--email",
        default=None,
        help="Destinataire unique optionnel (avec --notify)",
    )
    parser.add_argument(
        "--fail-on-breaking",
        action="store_true",
        help="Retourner le code de sortie 2 si des changements breaking sont détectés (CI)",
    )
    parser.add_argument("--config", default=None, help="Chemin vers .api-tracker.json/.yml")
    parser.add_argument("--verbose", "-v", action="store_true", help="Mode détaillé")
    parser.add_argument("--json", action="store_true", help="Sortie JSON complète sur stdout")
    args = parser.parse_args()

    try:
        repository_path = os.path.abspath(os.path.expanduser(args.path))
        config = load_tracker_config(repository_path, args.config)
        changes = detect_changes(
            repository_path,
            args.old_ref,
            args.new_ref,
            verbose=args.verbose,
            include_internal=args.include_internal,
        )

        # Déterminer où chercher les suites de tests
        test_search_root = repository_path
        if os.path.isdir(args.new_ref):
            test_search_root = os.path.abspath(args.new_ref)

        impacts = analyze_impact(test_search_root, changes)
        owners = resolve_owners(test_search_root, impacts, config=config)

        if args.notify and impacts:
            notify_impacted_tests(
                test_search_root,
                changes,
                impacts,
                owners=owners,
                recipient_override=args.email,
            )

        report_payload = build_json_report(
            repository_path,
            changes,
            impacts,
            owners=owners,
            old_ref=args.old_ref,
            new_ref=args.new_ref,
        )

        if args.output:
            fmt = args.format
            if not fmt:
                ext = os.path.splitext(args.output)[1].lower()
                fmt = "md" if ext == ".md" else ("json" if ext == ".json" else "html")
            if fmt == "md":
                md = generate_markdown_report(
                    changes, impacts, repo=repository_path, old_ref=args.old_ref, new_ref=args.new_ref
                )
                with open(args.output, "w", encoding="utf-8") as f:
                    f.write(md)
            elif fmt == "json":
                with open(args.output, "w", encoding="utf-8") as f:
                    json.dump(report_payload, f, ensure_ascii=False, indent=2)
            else:
                generate_html_report(
                    changes,
                    impacts,
                    output_path=args.output,
                    repo=repository_path,
                    old_ref=args.old_ref,
                    new_ref=args.new_ref,
                    owners=owners,
                )
            if not args.json:
                print(f"Rapport généré ({fmt}): {args.output}")

        if args.json:
            print(json.dumps(report_payload, ensure_ascii=False, indent=2))
        elif not args.output:
            summary = report_payload["summary"]
            if args.format == "md":
                print(
                    generate_markdown_report(
                        changes, impacts, repo=repository_path, old_ref=args.old_ref, new_ref=args.new_ref
                    )
                )
            else:
                print("\nRésumé :")
                print(f"  Breaking : {summary['breaking']}")
                print(f"  Potentiels : {summary['potentially_breaking']}")
                print(f"  Ajoutées : {summary['added']}")
                print(f"  Supprimées : {summary['removed']}")
                print(f"  Modifiées : {summary['modified']}")
                print(f"  Classes impactées : {summary['classes_changed']}")
                print(f"  Tests impactés : {summary['impacted_tests']}")
                if owners:
                    print("  Responsables :")
                    for owner in owners:
                        print(f"    - {owner['email']} ({owner['test_count']} test(s))")

        if args.fail_on_breaking and report_payload["summary"]["breaking"] > 0:
            sys.exit(2)

    except Exception as exc:
        payload = error_payload(exc)
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(f"Erreur [{payload['code']}]: {payload['message']}")
            for key, value in payload.get("details", {}).items():
                print(f"  {key}: {value}")
        sys.exit(1)


if __name__ == "__main__":
    main()
