import json
import os
import subprocess
import sys
import tempfile
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from api_tracker import (
    detect_changes,
    generate_html_report,
    is_git_repo,
    notify_impacted_tests,
)
from extractors import SUPPORTED_EXTENSIONS, extract_functions as extract_source_functions, extract_surface
from tracker import (
    analyze_impact,
    build_json_report,
    compare_surfaces,
    generate_markdown_report,
    load_tracker_config,
    resolve_owners,
)

app = FastAPI(title="API Change Tracker")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class AnalysisRequest(BaseModel):
    repo_path: str
    old_ref: str = "HEAD"
    new_ref: str = "HEAD"
    include_internal: bool = False
    notify: bool = False
    notify_to: Optional[str] = None


class SnapshotRequest(BaseModel):
    repo_path: str
    include_internal: bool = False
    notify: bool = False
    notify_to: Optional[str] = None


def extract_all_functions(code: str, filename: str = "<memory>") -> List[Dict[str, Any]]:
    return extract_source_functions(code, filename)


def scan_source_files(repo_path: str) -> Dict[str, str]:
    snapshot: Dict[str, str] = {}
    for root, dirs, files in os.walk(repo_path):
        dirs[:] = [
            d for d in dirs
            if d not in {".git", "__pycache__", ".api_snapshot", "node_modules", ".venv", "venv"}
        ]
        for file in files:
            if os.path.splitext(file)[1].lower() in SUPPORTED_EXTENSIONS:
                full_path = os.path.join(root, file)
                rel_path = os.path.relpath(full_path, repo_path).replace("\\", "/")
                try:
                    with open(full_path, "r", encoding="utf-8", errors="replace") as f:
                        snapshot[rel_path] = f.read()
                except OSError:
                    pass
    return snapshot


scan_all_python_files = scan_source_files


def _compare_snapshot(repo_path: str, include_internal: bool = False) -> Dict[str, Any]:
    snapshot_path = os.path.join(repo_path, ".api_snapshot.json")
    with open(snapshot_path, "r", encoding="utf-8") as f:
        old_snapshot = json.load(f)

    new_snapshot = scan_source_files(repo_path)
    all_files = sorted(set(old_snapshot.keys()) | set(new_snapshot.keys()))

    combined: Dict[str, Any] = {
        "added": [],
        "removed": [],
        "modified": [],
        "classes": {"added": [], "removed": [], "modified": []},
        "findings": [],
        "renames": {},
    }
    for file in all_files:
        old_surface = extract_surface(old_snapshot.get(file, ""), file)
        new_surface = extract_surface(new_snapshot.get(file, ""), file)
        diff = compare_surfaces(old_surface, new_surface, include_internal=include_internal)
        combined["added"].extend(diff["added"])
        combined["removed"].extend(diff["removed"])
        combined["modified"].extend(diff["modified"])
        combined["findings"].extend(diff["findings"])
        for kind in ("added", "removed", "modified"):
            combined["classes"][kind].extend(diff["classes"][kind])
    return combined


def _format_api_response(
    repo_path: str,
    changes: Dict[str, Any],
    old_ref: str = "",
    new_ref: str = "",
    is_git: bool = True,
    notify: bool = False,
    notify_to: Optional[str] = None,
) -> Dict[str, Any]:
    config = load_tracker_config(repo_path)
    impacts = analyze_impact(repo_path, changes)
    owners = resolve_owners(repo_path, impacts, config=config)

    notifications: Optional[Dict[str, Any]] = None
    if notify:
        if not impacts:
            notifications = {"sent": [], "message": "Aucun test impacté à notifier."}
        else:
            try:
                override = (notify_to or "").strip() or None
                sent = notify_impacted_tests(
                    repo_path,
                    changes,
                    impacts,
                    owners=owners,
                    recipient_override=override,
                )
                notifications = {"sent": sent, "error": None}
            except Exception as exc:
                notifications = {"sent": [], "error": str(exc)}

    payload = build_json_report(
        repo_path,
        changes,
        impacts,
        owners=owners,
        old_ref=old_ref,
        new_ref=new_ref,
    )
    summary = payload["summary"]
    return {
        "repo_path": repo_path,
        "total": summary["total"],
        "added": summary["added"],
        "removed": summary["removed"],
        "modified": summary["modified"],
        "breaking": summary["breaking"],
        "potentially_breaking": summary["potentially_breaking"],
        "classes_changed": summary["classes_changed"],
        "is_git": is_git,
        "analysis_type": "git" if is_git else "snapshot",
        "notifications": notifications,
        "details": {
            "changes": payload["changes"],
            "classes": payload["classes"],
            "findings": payload["findings"],
            "impacted_tests": [i["test_name"] for i in impacts],
            "impacts": impacts,
            "owners": owners,
        },
        "summary": summary,
    }


@app.get("/")
def root():
    return {"message": "API Change Tracker", "status": "running"}


@app.get("/branches")
def list_branches(repo_path: str):
    try:
        r = subprocess.run(
            ["git", "branch", "--format=%(refname:short)"],
            cwd=repo_path,
            text=True,
            capture_output=True,
        )
        return {"branches": [b.strip() for b in r.stdout.splitlines() if b.strip()]}
    except Exception:
        return {"branches": []}


@app.get("/commits")
def list_commits(repo_path: str, limit: int = 10):
    try:
        r = subprocess.run(
            ["git", "log", f"-{limit}", "--format=%h||%s||%an||%ar"],
            cwd=repo_path,
            text=True,
            capture_output=True,
        )
        commits = []
        for line in r.stdout.splitlines():
            if "||" in line:
                parts = line.split("||")
                commits.append(
                    {
                        "hash": parts[0],
                        "message": parts[1] if len(parts) > 1 else "",
                        "author": parts[2] if len(parts) > 2 else "",
                        "date": parts[3] if len(parts) > 3 else "",
                    }
                )
        return {"commits": commits}
    except Exception:
        return {"commits": []}


@app.get("/check-git")
def check_git(repo_path: str):
    try:
        return {"is_git": is_git_repo(repo_path)}
    except Exception:
        return {"is_git": False}


@app.post("/analyze")
def analyze(request: AnalysisRequest):
    try:
        changes = detect_changes(
            request.repo_path,
            request.old_ref,
            request.new_ref,
            include_internal=request.include_internal,
        )
        return _format_api_response(
            request.repo_path,
            changes,
            old_ref=request.old_ref,
            new_ref=request.new_ref,
            is_git=True,
            notify=request.notify,
            notify_to=request.notify_to,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/save-snapshot")
def save_snapshot(request: SnapshotRequest):
    try:
        if not os.path.exists(request.repo_path):
            return {"success": False, "error": "Repository not found"}
        snapshot = scan_source_files(request.repo_path)
        snapshot_path = os.path.join(request.repo_path, ".api_snapshot.json")
        with open(snapshot_path, "w", encoding="utf-8") as f:
            json.dump(snapshot, f, indent=2)
        return {
            "success": True,
            "message": f"Snapshot sauvegardé : {len(snapshot)} fichiers",
            "files_count": len(snapshot),
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.post("/analyze-no-git")
def analyze_no_git(request: SnapshotRequest):
    try:
        if not os.path.exists(request.repo_path):
            return {"error": "Repository not found", "need_snapshot": True}
        try:
            changes = _compare_snapshot(request.repo_path, include_internal=request.include_internal)
        except FileNotFoundError:
            return {
                "error": "Aucun snapshot trouvé. Veuillez d'abord sauvegarder l'état.",
                "need_snapshot": True,
            }
        return _format_api_response(
            request.repo_path,
            changes,
            old_ref="snapshot",
            new_ref="working-tree",
            is_git=False,
            notify=request.notify,
            notify_to=request.notify_to,
        )
    except Exception as e:
        return {"error": str(e), "need_snapshot": True}


@app.post("/generate-report")
def generate_report(request: AnalysisRequest):
    try:
        is_git = is_git_repo(request.repo_path)
        if is_git:
            changes = detect_changes(
                request.repo_path,
                request.old_ref,
                request.new_ref,
                include_internal=request.include_internal,
            )
            old_ref, new_ref = request.old_ref, request.new_ref
        else:
            try:
                changes = _compare_snapshot(request.repo_path, include_internal=request.include_internal)
            except FileNotFoundError:
                return {
                    "success": False,
                    "error": "Aucun snapshot trouvé pour ce dossier non-Git. Veuillez d'abord sauvegarder l'état.",
                }
            old_ref, new_ref = "snapshot", "working-tree"

        config = load_tracker_config(request.repo_path)
        impacts = analyze_impact(request.repo_path, changes)
        owners = resolve_owners(request.repo_path, impacts, config=config)

        with tempfile.NamedTemporaryFile(suffix=".html", delete=False, mode="w", encoding="utf-8") as f:
            output_path = f.name
        try:
            generate_html_report(
                changes,
                impacts,
                output_path=output_path,
                repo=request.repo_path,
                old_ref=old_ref,
                new_ref=new_ref,
                owners=owners,
            )
            with open(output_path, "r", encoding="utf-8") as f:
                html_content = f.read()
        finally:
            if os.path.exists(output_path):
                os.unlink(output_path)

        return {"success": True, "html": html_content}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.post("/generate-markdown")
def generate_markdown(request: AnalysisRequest):
    try:
        is_git = is_git_repo(request.repo_path)
        if is_git:
            changes = detect_changes(
                request.repo_path,
                request.old_ref,
                request.new_ref,
                include_internal=request.include_internal,
            )
            old_ref, new_ref = request.old_ref, request.new_ref
        else:
            changes = _compare_snapshot(request.repo_path, include_internal=request.include_internal)
            old_ref, new_ref = "snapshot", "working-tree"
        impacts = analyze_impact(request.repo_path, changes)
        resolve_owners(request.repo_path, impacts, config=load_tracker_config(request.repo_path))
        md = generate_markdown_report(
            changes, impacts, repo=request.repo_path, old_ref=old_ref, new_ref=new_ref
        )
        return {"success": True, "markdown": md}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.post("/generate-json")
def generate_json(request: AnalysisRequest):
    try:
        is_git = is_git_repo(request.repo_path)
        if is_git:
            changes = detect_changes(
                request.repo_path,
                request.old_ref,
                request.new_ref,
                include_internal=request.include_internal,
            )
            old_ref, new_ref = request.old_ref, request.new_ref
        else:
            changes = _compare_snapshot(
                request.repo_path,
                include_internal=request.include_internal,
            )
            old_ref, new_ref = "snapshot", "working-tree"

        config = load_tracker_config(request.repo_path)
        impacts = analyze_impact(request.repo_path, changes)
        owners = resolve_owners(request.repo_path, impacts, config=config)
        payload = build_json_report(
            request.repo_path,
            changes,
            impacts,
            owners=owners,
            old_ref=old_ref,
            new_ref=new_ref,
        )
        return {"success": True, "json": payload}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.get("/interface")
def interface():
    html_path = os.path.join(os.path.dirname(__file__), "interface.html")
    if os.path.exists(html_path):
        with open(html_path, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read())
    return {"error": "interface.html not found"}


@app.get("/check-path")
def check_path(path: str):
    try:
        return {"exists": os.path.exists(path)}
    except Exception as e:
        return {"exists": False, "error": str(e)}


@app.get("/select-folder")
def select_folder():
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        selected = filedialog.askdirectory(title="Sélectionner un projet")
        root.destroy()
        return {"selected": bool(selected), "path": selected}
    except Exception as e:
        return {"selected": False, "path": "", "error": str(e)}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
