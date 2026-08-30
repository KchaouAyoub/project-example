import os
import sys
import ast
import re
import json
import argparse
import subprocess
import smtplib
import getpass
from email.message import EmailMessage
from typing import List, Dict, Any, Set
from datetime import datetime
from extractors import SUPPORTED_EXTENSIONS, extract_functions as extract_source_functions

# Gestion des erreurs (sans UnicodeError)

def error(msg: str):
    try:
        print(f"\033[91m[ERREUR] {msg}\033[0m")
    except:
        print(f"[ERREUR] {msg}")

def warning(msg: str):
    try:
        print(f"\033[93m[AVERTISSEMENT] {msg}\033[0m")
    except:
        print(f"[AVERTISSEMENT] {msg}")

def info(msg: str):
    try:
        print(f"\033[94m[INFO] {msg}\033[0m")
    except:
        print(f"[INFO] {msg}")

def success(msg: str):
    try:
        print(f"\033[92m[SUCCES] {msg}\033[0m")
    except:
        print(f"[SUCCES] {msg}")

# Extraction des fonctions

FUNC_TYPES = (ast.FunctionDef, ast.AsyncFunctionDef)

def extract_functions(code: str, filename: str = "<memory>") -> List[Dict[str, Any]]:
    return extract_source_functions(code, filename)

def compare_apis(v1: List[Dict], v2: List[Dict]) -> Dict:
    changes = {'added': [], 'removed': [], 'modified': []}
    d1 = {f['name']: f for f in v1}
    d2 = {f['name']: f for f in v2}
    for name, func in d2.items():
        if name not in d1:
            changes['added'].append(func)
    for name, func in d1.items():
        if name not in d2:
            changes['removed'].append(func)
    for name, func2 in d2.items():
        if name in d1:
            func1 = d1[name]
            old_params = func1.get('params', [])
            new_params = func2.get('params', [])
            old_param_types = func1.get('param_types', [])
            new_param_types = func2.get('param_types', [])
            old_return = func1.get('return_type', 'Any')
            new_return = func2.get('return_type', 'Any')
            old_async = func1.get('is_async', False)
            new_async = func2.get('is_async', False)
            body_changed = (
                func1.get('body_hash') is not None and
                func2.get('body_hash') is not None and
                func1.get('body_hash') != func2.get('body_hash')
            )
            if (
                old_params != new_params or
                old_param_types != new_param_types or
                old_return != new_return or
                old_async != new_async or
                body_changed
            ):
                changes['modified'].append({
                    'name': name,
                    'file': func2.get('file', ''),
                    'old_params': old_params,
                    'new_params': new_params,
                    'old_param_types': old_param_types,
                    'new_param_types': new_param_types,
                    'old_return': old_return,
                    'new_return': new_return,
                    'old_async': old_async,
                    'new_async': new_async,
                    'params_added': [p for p in new_params if p not in old_params],
                    'params_removed': [p for p in old_params if p not in new_params],
                    'param_types_changed': old_param_types != new_param_types,
                    'old_signature': func1.get('signature', name),
                    'new_signature': func2.get('signature', name),
                    'body_changed': body_changed,
                })
    return changes

# Git

def git_cmd(repo: str, *args) -> str:
    try:
        r = subprocess.run(
            ['git', *args],
            cwd=repo,
            text=True,
            encoding='utf-8',
            errors='replace',
            capture_output=True
        )
        if r.returncode != 0:
            raise RuntimeError(r.stderr.strip() or f"Git failed: {' '.join(args)}")
        return r.stdout.strip()
    except Exception as e:
        raise RuntimeError(str(e))

def is_git_repo(repo: str) -> bool:
    try:
        git_cmd(repo, 'rev-parse', '--is-inside-work-tree')
        return True
    except:
        return False

def list_py_at_ref(repo: str, ref: str) -> List[str]:
    try:
        out = git_cmd(repo, 'ls-tree', '-r', '--name-only', ref)
        return sorted([
            f for f in out.splitlines()
            if os.path.splitext(f)[1].lower() in SUPPORTED_EXTENSIONS
        ])
    except:
        return []

def read_from_git(repo: str, path: str, ref: str) -> str:
    try:
        return git_cmd(repo, 'show', f'{ref}:{path}')
    except:
        return ''

def list_py_local(repo: str) -> List[str]:
    files = []
    for root, dirs, names in os.walk(repo):
        if '.git' in root or '__pycache__' in root:
            continue
        for n in names:
            if os.path.splitext(n)[1].lower() in SUPPORTED_EXTENSIONS:
                rel = os.path.relpath(os.path.join(root, n), repo).replace('\\', '/')
                files.append(rel)
    return sorted(files)

def read_local(repo: str, path: str) -> str:
    full = os.path.join(repo, path)
    if not os.path.exists(full):
        return ''
    with open(full, 'r', encoding='utf-8') as f:
        return f.read()

# Tests impactés

def _language_from_path(file_path: str) -> str | None:
    ext = os.path.splitext(file_path or "")[1].lower()
    mapping = {
        ".py": "PYTHON",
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


def _normalize_test_domain(value: str | None) -> str | None:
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


def find_impacted_tests(test_path: str, changed_funcs: List[str]) -> List[str]:
    impacted = set()
    try:
        with open(test_path, 'r', encoding='utf-8') as f:
            content = f.read()
        tree = ast.parse(content)
        symbol_languages: List[tuple[str, str | None]] = []
        for item in changed_funcs:
            if isinstance(item, dict):
                symbol = str(item.get('name', ''))
                change_lang = _normalize_test_domain(_language_from_path(str(item.get('file', ''))))
            else:
                symbol = str(item)
                change_lang = None
            if symbol:
                symbol_languages.append((symbol.split('.')[-1], change_lang))

        if not symbol_languages:
            return []

        def test_matches(node: ast.AST) -> bool:
            name = getattr(node, 'name', '')
            if not name.startswith('test'):
                return False
            metadata = extract_test_metadata(test_path, name)
            test_domain = _normalize_test_domain(metadata.get('domain'))
            segment = ast.get_source_segment(content, node) or ''
            for symbol, change_lang in symbol_languages:
                if not re.search(rf'(?<![A-Za-z0-9_]){re.escape(symbol)}(?![A-Za-z0-9_])', segment):
                    continue
                if change_lang and test_domain and change_lang != test_domain:
                    continue
                return True
            return False

        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and test_matches(node):
                impacted.add(node.name)

    except Exception:
        pass
    return sorted(impacted)


TEST_OWNER_EMAILS = {
    "ayoubkchaw": "kchawayoub@gmail.com",
    "fawzikchaw": "kchawfawzi@gmail.com",
    "emnakamoun": "kamounemna94@gmail.com",
    "unknown": "team-backend@company.com",
}


def extract_test_metadata(test_file: str, test_name: str) -> Dict[str, Any]:
    """Extract pytest.mark.metadata values without importing the test module."""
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


def find_owner_for_test(repo_path: str, test_name: str) -> str:
    """Find the mapped email of a test author."""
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


def notify_impacted_tests(
    repo_path: str, changes: Dict, impacted_tests: List[str]
) -> None:
    """Send one grouped email per owner of the impacted tests."""
    if not impacted_tests:
        print("Aucun test impacte a notifier")
        return

    owner_tests: Dict[str, List[str]] = {}
    for test in impacted_tests:
        owner = find_owner_for_test(repo_path, test)
        owner_tests.setdefault(owner, []).append(test)

    for owner, tests in owner_tests.items():
        subject = f"[API Change] {len(tests)} test(s) impacte(s)"
        message = build_notification_message(repo_path, changes, tests)
        send_email_notification(owner, subject, message)
        print(f"Email envoye a {owner} pour {len(tests)} test(s)")

def find_test_dirs(repo: str) -> List[str]:
    dirs = set()
    patterns = ['tests', 'test', 'testing', 'unittest']
    for root, _, files in os.walk(repo):
        if '.git' in root:
            continue
        base = os.path.basename(root).lower()
        if any(p in base for p in patterns):
            dirs.add(root)
        for f in files:
            if f.startswith('test_') and f.endswith('.py'):
                dirs.add(root)
                break
    return sorted(dirs)


def _json_safe(value):
    if isinstance(value, set):
        return sorted(value)
    if isinstance(value, list):
        return [_json_safe(item) for item in value]
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    return value


def build_notification_message(repo: str, changes: Dict, impacted_tests: List[str]) -> str:
    payload = {
        "analysis_date": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "repository": repo,
        "repository_path": os.path.abspath(repo),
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


def send_email_notification(recipient: str, subject: str, body: str) -> None:
    host = os.environ.get("API_TRACKER_SMTP_HOST", "smtp.gmail.com")
    port = int(os.environ.get("API_TRACKER_SMTP_PORT", "465"))
    sender = os.environ.get("API_TRACKER_SMTP_USER") or input(
        "Adresse email SMTP expéditrice: "
    ).strip()
    password = os.environ.get("API_TRACKER_SMTP_PASSWORD") or getpass.getpass(
        "Mot de passe SMTP (saisi maintenant, non sauvegarde): "
    )
    if not sender or not password:
        raise ValueError("Adresse et mot de passe SMTP obligatoires")

    message = EmailMessage()
    message["From"] = sender
    message["To"] = recipient
    message["Subject"] = subject
    message.add_attachment(
        body.encode("utf-8"),
        maintype="application",
        subtype="json",
        filename="API_change.json",
    )
    with smtplib.SMTP_SSL(host, port) as smtp:
        smtp.login(sender, password)
        smtp.send_message(message)

# Détection des changements

def detect_changes(repo: str, old_ref: str, new_ref: str, verbose: bool = False) -> Dict:
    changes = {'added': [], 'removed': [], 'modified': []}

    old_dir = os.path.abspath(old_ref) if os.path.isdir(old_ref) else None
    new_dir = os.path.abspath(new_ref) if os.path.isdir(new_ref) else None
    if old_dir or new_dir:
        if not old_dir or not new_dir:
            raise ValueError("old-ref et new-ref doivent être deux dossiers existants")
        old_files = set(list_py_local(old_dir))
        new_files = set(list_py_local(new_dir))
        for path in sorted(old_files | new_files):
            old_src = read_local(old_dir, path) if path in old_files else ''
            new_src = read_local(new_dir, path) if path in new_files else ''
            file_changes = compare_apis(
                extract_functions(old_src, path),
                extract_functions(new_src, path)
            )
            changes['added'].extend(file_changes['added'])
            changes['removed'].extend(file_changes['removed'])
            changes['modified'].extend(file_changes['modified'])
        return changes

    if not is_git_repo(repo):
        raise ValueError(f"{repo} n'est pas un repo Git")
    if old_ref == new_ref:
        old_files = set(list_py_at_ref(repo, old_ref))
        new_files = set(list_py_local(repo))
    else:
        old_files = set(list_py_at_ref(repo, old_ref))
        new_files = set(list_py_at_ref(repo, new_ref))
    all_files = sorted(old_files | new_files)
    for path in all_files:
        old_src = read_from_git(repo, path, old_ref) if path in old_files else ''
        new_src = read_local(repo, path) if path in new_files and old_ref == new_ref else ''
        if old_ref != new_ref and path in new_files:
            new_src = read_from_git(repo, path, new_ref)
        old_funcs = extract_functions(old_src, path)
        new_funcs = extract_functions(new_src, path)
        file_changes = compare_apis(old_funcs, new_funcs)
        changes['added'].extend(file_changes['added'])
        changes['removed'].extend(file_changes['removed'])
        changes['modified'].extend(file_changes['modified'])
    return changes

# Rapport HTML

def generate_html_report(changes: Dict, impacted_tests: List[str], output_path: str = "report.html"):
    html = f"""
<!DOCTYPE html>
<html>
<head><meta charset="UTF-8"><title>API Change Report</title>
<style>
*{{margin:0;padding:0;box-sizing:border-box}}
:root{{--ink:#172033;--muted:#64748b;--line:#d8e0ea;--panel:#f7f9fc;--primary:#1769e0}}
body{{font-family:'Trebuchet MS','Segoe UI',sans-serif;color:var(--ink);background:linear-gradient(135deg,#edf3fb 0%,#f8fafc 52%,#eef2f7 100%);padding:32px 20px;min-height:100vh}}
.container{{max-width:1120px;margin:auto;background:#fff;border:1px solid var(--line);border-radius:18px;padding:34px;box-shadow:0 18px 45px rgba(23,32,51,.1)}}
h1{{color:var(--primary);border-bottom:3px solid var(--primary);padding-bottom:18px;margin-bottom:30px;font-size:clamp(1.8rem,4vw,2.7rem);letter-spacing:-.03em}}
.meta{{background:var(--panel);padding:15px;border:1px solid var(--line);border-radius:8px;margin-bottom:30px;font-size:14px;color:var(--muted)}}
.summary{{display:grid;grid-template-columns:repeat(4,1fr);gap:16px;margin-bottom:40px}}
.card{{padding:20px;border:1px solid var(--line);border-radius:10px;text-align:center;font-weight:bold;font-size:1.2rem}}
.card-added{{background:#e8f6ee;color:#146c43;border-left:5px solid #198754}}
.card-removed{{background:#fbecef;color:#a23146;border-left:5px solid #c24156}}
.card-modified{{background:#fff7df;color:#946c00;border-left:5px solid #d39e00}}
.card-total{{background:#e8f2ff;color:#1456a0;border-left:5px solid #1769e0}}
.section{{margin-bottom:30px}}
.section h2{{color:var(--ink);border-bottom:1px solid var(--line);padding-bottom:10px;margin-bottom:15px}}
.function-item{{padding:12px 15px;border:1px solid var(--line);border-radius:8px;margin:6px 0;font-family:monospace;font-size:14px}}
.function-added{{background:#e8f6ee;border-left:4px solid #198754}}
.function-removed{{background:#fbecef;border-left:4px solid #c24156}}
.function-modified{{background:#fff7df;border-left:4px solid #d39e00}}
.test-item{{background:var(--panel);padding:10px 15px;border:1px solid var(--line);border-radius:8px;margin:5px 0;font-family:monospace;font-size:14px}}
.footer{{margin-top:40px;text-align:center;color:var(--muted);font-size:14px;border-top:1px solid var(--line);padding-top:20px}}
@media (max-width:768px){{.summary{{grid-template-columns:repeat(2,1fr)}}body{{padding:16px 10px}}.container{{padding:22px}}}}
</style>
</head>
<body>
<div class="container">
<h1>API Change Report</h1>
<div class="meta"><strong>Repository:</strong> {os.getcwd()}<br><strong>Date:</strong> {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</div>
<div class="summary">
<div class="card card-added">Added: {len(changes.get('added', []))}</div>
<div class="card card-removed">Removed: {len(changes.get('removed', []))}</div>
<div class="card card-modified">Modified: {len(changes.get('modified', []))}</div>
<div class="card card-total">Total: {len(changes.get('added', [])) + len(changes.get('removed', [])) + len(changes.get('modified', []))}</div>
</div>
"""
    if changes.get('added'):
        html += '<div class="section"><h2>Functions Added</h2>'
        for f in changes['added']:
            html += f'<div class="function-item function-added">{f.get("file","")} :: {f["name"]}({", ".join(f.get("params", []))})</div>'
        html += '</div>'
    if changes.get('removed'):
        html += '<div class="section"><h2>Functions Removed</h2>'
        for f in changes['removed']:
            html += f'<div class="function-item function-removed">{f.get("file","")} :: {f["name"]}({", ".join(f.get("params", []))})</div>'
        html += '</div>'
    if changes.get('modified'):
        html += '<div class="section"><h2>Functions Modified</h2>'
        for f in changes['modified']:
            old = ', '.join(f.get('old_params', []))
            new = ', '.join(f.get('new_params', []))
            html += f'<div class="function-item function-modified">{f.get("file","")} :: {f["name"]}: ({old}) → ({new})</div>'
        html += '</div>'
    if impacted_tests:
        html += f'<div class="section"><h2>Impacted Tests ({len(impacted_tests)})</h2>'
        for t in impacted_tests:
            html += f'<div class="test-item">{t}()</div>'
        html += '</div>'
    html += '<div class="footer">Generated by <strong>API Change Tracker</strong> v1.0</div></div></body></html>'
    with open(output_path, 'w', encoding='utf-8') as f:
        f.write(html)
    return output_path

# Main

def main():
    parser = argparse.ArgumentParser(description="API Change Tracker")
    parser.add_argument('path', nargs='?', default=os.getcwd(), help="Chemin du repo")
    parser.add_argument('--old-ref', default='HEAD', help="Ancienne référence Git ou dossier")
    parser.add_argument('--new-ref', default='HEAD', help="Nouvelle référence Git ou dossier")
    parser.add_argument('--output', '-o', help="Rapport HTML")
    parser.add_argument(
        '--email',
        default=None,
        help="Destinataire unique optionnel, sinon mapping author -> email"
    )
    parser.add_argument('--verbose', '-v', action='store_true', help="Mode détaillé")
    args = parser.parse_args()
    try:
        changes = detect_changes(args.path, args.old_ref, args.new_ref, args.verbose)
        changed_funcs = (
            [{"name": f["name"], "file": f.get("file", "")} for f in changes["modified"]]
            + [{"name": f["name"], "file": f.get("file", "")} for f in changes["added"]]
            + [{"name": f["name"], "file": f.get("file", "")} for f in changes["removed"]]
        )
        impacted = []
        if changed_funcs:
            for d in find_test_dirs(args.path):
                for root, _, files in os.walk(d):
                    for f in files:
                        if f.endswith('.py'):
                            impacted.extend(find_impacted_tests(os.path.join(root, f), changed_funcs))
            impacted = sorted(set(impacted))
        if impacted:
            if args.email:
                for test in impacted:
                    subject = f"[API Change] Test impacte: {test}"
                    body = build_notification_message(args.path, changes, [test])
                    send_email_notification(args.email, subject, body)
            else:
                notify_impacted_tests(args.path, changes, impacted)
        if args.output:
            generate_html_report(changes, impacted, args.output)
            print(f"Rapport généré: {args.output}")
        else:
            print(f"\nRésumé:")
            print(f"  Ajoutées: {len(changes['added'])}")
            print(f"  Supprimées: {len(changes['removed'])}")
            print(f"  Modifiées: {len(changes['modified'])}")
            if impacted:
                print(f"  Tests impactés: {len(impacted)}")
    except Exception as e:
        print(f"Erreur: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()