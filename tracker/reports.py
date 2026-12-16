"""
tracker/reports.py - Génération de rapports exploitables (JSON, HTML sécurisé, Markdown CI/PR, e-mail).
"""

from __future__ import annotations

import html
import json
import os
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple


def _json_safe(value: Any) -> Any:
    if isinstance(value, set):
        return sorted(value)
    if isinstance(value, list):
        return [_json_safe(item) for item in value]
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    return value


def _compute_summary(changes: Dict[str, Any], impacted_tests: List[Any]) -> Dict[str, int]:
    added = changes.get("added") or []
    removed = changes.get("removed") or []
    modified = changes.get("modified") or []
    classes = changes.get("classes") or {}
    findings = changes.get("findings") or []

    breaking = sum(1 for f in findings if f.get("severity") == "breaking")
    potential = sum(1 for f in findings if f.get("severity") == "potentially_breaking")
    if not findings:
        breaking = len(removed) + sum(1 for f in modified if f.get("is_breaking"))
        potential = sum(1 for f in modified if f.get("severity") == "potentially_breaking")

    return {
        "added": len(added),
        "removed": len(removed),
        "modified": len(modified),
        "classes_changed": (
            len(classes.get("added") or [])
            + len(classes.get("removed") or [])
            + len(classes.get("modified") or [])
        ),
        "breaking": breaking,
        "potentially_breaking": potential,
        "total": len(added) + len(removed) + len(modified),
        "impacted_tests": len(impacted_tests),
    }


def _normalize_impact_entry(item: Any) -> Dict[str, Any]:
    if isinstance(item, dict):
        return item
    return {
        "test_file": "",
        "test_name": str(item),
        "line": "",
        "symbol": "",
        "severity": "",
        "reason": "",
        "owner": "",
    }


def build_json_report(
    repo: str,
    changes: Dict[str, Any],
    impacted_tests: List[Any],
    owners: Optional[List[Dict[str, Any]]] = None,
    old_ref: str = "",
    new_ref: str = "",
) -> Dict[str, Any]:
    summary = _compute_summary(changes, impacted_tests)
    payload = {
        "status": "success",
        "analysis_date": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "repository": repo,
        "repository_path": os.path.abspath(os.path.expanduser(repo)) if repo else "",
        "old_ref": old_ref,
        "new_ref": new_ref,
        "summary": summary,
        "changes": {
            "added": changes.get("added") or [],
            "removed": changes.get("removed") or [],
            "modified": changes.get("modified") or [],
        },
        "classes": changes.get("classes") or {"added": [], "removed": [], "modified": []},
        "findings": changes.get("findings") or [],
        "impacted_tests": [_normalize_impact_entry(i) for i in impacted_tests],
        "owners": owners or [],
    }
    return _json_safe(payload)


def _severity_badge_html(severity: str) -> str:
    label_map = {
        "breaking": ("BREAKING", "badge-breaking"),
        "potentially_breaking": ("POTENTIAL", "badge-potential"),
        "non_breaking": ("SAFE", "badge-safe"),
    }
    label, cls = label_map.get(severity, (severity.upper() or "INFO", "badge-safe"))
    return f'<span class="badge {cls}">{html.escape(label)}</span>'


def generate_html_report(
    changes: Dict[str, Any],
    impacted_tests: List[Any],
    output_path: str = "report.html",
    repo: Optional[str] = None,
    old_ref: str = "",
    new_ref: str = "",
    owners: Optional[List[Dict[str, Any]]] = None,
) -> str:
    summary = _compute_summary(changes, impacted_tests)
    repo_display = html.escape(repo or os.getcwd())
    refs_line = (
        f"<br><strong>Références :</strong> {html.escape(old_ref)} → {html.escape(new_ref)}"
        if old_ref or new_ref
        else ""
    )

    parts: List[str] = [
        f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="UTF-8">
<title>API Change Report</title>
<style>
*{{margin:0;padding:0;box-sizing:border-box}}
:root{{--ink:#172033;--muted:#64748b;--line:#d8e0ea;--panel:#f7f9fc;--primary:#1769e0}}
body{{font-family:'Segoe UI',system-ui,sans-serif;color:var(--ink);background:#eef2f7;padding:28px 18px}}
.container{{max-width:1160px;margin:auto;background:#fff;border:1px solid var(--line);border-radius:14px;padding:30px;box-shadow:0 12px 35px rgba(23,32,51,.08)}}
h1{{color:var(--primary);border-bottom:3px solid var(--primary);padding-bottom:14px;margin-bottom:22px}}
h2{{color:var(--ink);border-bottom:1px solid var(--line);padding-bottom:8px;margin-bottom:14px;font-size:1.2rem}}
.meta{{background:var(--panel);padding:12px 16px;border:1px solid var(--line);border-radius:8px;margin-bottom:22px;font-size:14px;color:var(--muted)}}
.summary{{display:grid;grid-template-columns:repeat(auto-fit,minmax(155px,1fr));gap:14px;margin:18px 0 28px}}
.card{{padding:17px;border:1px solid var(--line);border-radius:10px;text-align:center;background:#fff;box-shadow:0 3px 10px rgba(23,32,51,.04)}}
.card span{{display:block;font-size:1.7rem;line-height:1.2;margin-bottom:5px}}
.card-label{{color:var(--muted);font-size:13px;font-weight:600}}
.card-added{{background:#e8f6ee;color:#146c43;border-left:5px solid #198754}}
.card-removed{{background:#fbecef;color:#a23146;border-left:5px solid #c24156}}
.card-modified{{background:#fff7df;color:#946c00;border-left:5px solid #d39e00}}
.card-total{{background:#e8f2ff;color:#1456a0;border-left:5px solid #1769e0}}
.section{{margin-bottom:22px;padding:18px;border:1px solid var(--line);border-radius:12px;background:#fff}}
.section h2{{display:flex;align-items:center;justify-content:space-between;gap:12px}}
.section-count{{display:inline-flex;min-width:28px;height:28px;align-items:center;justify-content:center;padding:0 8px;border-radius:999px;background:#eef2f7;color:var(--ink);font-size:13px}}
.item{{padding:12px 14px;border:1px solid var(--line);border-radius:8px;margin:8px 0;font-family:Consolas,monospace;font-size:13px;overflow-wrap:anywhere}}
.item-added{{background:#f0faf4;border-left:4px solid #198754}}
.item-removed{{background:#fdf2f4;border-left:4px solid #c24156}}
.item-modified{{background:#fffaf0;border-left:4px solid #d39e00}}
.detail{{font-family:'Segoe UI',sans-serif;font-size:13px;color:#334155;margin-top:4px}}
.table-wrap{{overflow-x:auto;border:1px solid var(--line);border-radius:10px;background:#fff}}
.badge{{display:inline-block;padding:2px 8px;border-radius:999px;font-family:'Segoe UI',sans-serif;font-size:11px;font-weight:700;margin-left:8px}}
.badge-breaking{{background:#fee2e2;color:#991b1b}}
.badge-potential{{background:#fef3c7;color:#92400e}}
.badge-safe{{background:#dcfce7;color:#166534}}
table{{width:100%;min-width:720px;border-collapse:collapse;font-size:13px}}
th,td{{text-align:left;padding:10px 12px;border-bottom:1px solid var(--line);vertical-align:top}}
th{{background:#eef3f9;color:#334155;font-size:12px;white-space:nowrap}}
tbody tr:nth-child(even){{background:#f8fafc}}
tbody tr:last-child td{{border-bottom:0}}
code{{background:#f1f5f9;padding:1px 5px;border-radius:4px;font-family:Consolas,monospace}}
.footer{{margin-top:32px;text-align:center;color:var(--muted);font-size:13px;border-top:1px solid var(--line);padding-top:16px}}
@media(max-width:640px){{body{{padding:12px}}.container{{padding:18px}}.section{{padding:14px}}}}
</style>
</head>
<body>
<div class="container">
<h1>API Change Report</h1>
<div class="meta"><strong>Dépôt :</strong> {repo_display}{refs_line}<br><strong>Date :</strong> {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</div>
<div class="summary">
<div class="card card-added"><span>{summary['added']}</span><div class="card-label">Fonctions ajoutées</div></div>
<div class="card card-removed"><span>{summary['removed']}</span><div class="card-label">Fonctions supprimées</div></div>
<div class="card card-modified"><span>{summary['modified']}</span><div class="card-label">Fonctions modifiées</div></div>
<div class="card card-total"><span>{summary['classes_changed']}</span><div class="card-label">Changements de classes</div></div>
<div class="card card-total"><span>{summary['impacted_tests']}</span><div class="card-label">Tests impactés</div></div>
</div>"""
    ]

    classes = changes.get("classes") or {}
    for kind, title, css in (
        ("added", "Classes ajoutées", "item-added"),
        ("removed", "Classes supprimées", "item-removed"),
        ("modified", "Classes modifiées", "item-modified"),
    ):
        class_items = classes.get(kind) or []
        if not class_items:
            continue
        parts.append(
            f'<div class="section"><h2>{title}<span class="section-count">{len(class_items)}</span></h2>'
        )
        for c in class_items:
            badge = _severity_badge_html(c.get("severity", "non_breaking"))
            extra = ""
            if c.get("changes"):
                extra = f'<div class="detail">{html.escape("; ".join(c["changes"]))}</div>'
            parts.append(
                f'<div class="item {css}">[{kind.upper()}] {html.escape(str(c.get("file", "")))} :: '
                f'{html.escape(str(c.get("qualified_name") or c.get("name", "")))}{badge}{extra}</div>'
            )
        parts.append("</div>")

    if changes.get("added"):
        parts.append(f'<div class="section"><h2>Fonctions ajoutées<span class="section-count">{len(changes["added"])}</span></h2>')
        for f in changes["added"]:
            sig = f.get("signature") or f"{f['name']}({', '.join(f.get('params', []))})"
            parts.append(
                f'<div class="item item-added">{html.escape(str(f.get("file", "")))} :: '
                f'{html.escape(str(sig))}{_severity_badge_html(f.get("severity", "non_breaking"))}</div>'
            )
        parts.append("</div>")

    if changes.get("removed"):
        parts.append(f'<div class="section"><h2>Fonctions supprimées<span class="section-count">{len(changes["removed"])}</span></h2>')
        for f in changes["removed"]:
            sig = f.get("signature") or f"{f['name']}({', '.join(f.get('params', []))})"
            parts.append(
                f'<div class="item item-removed">{html.escape(str(f.get("file", "")))} :: '
                f'{html.escape(str(sig))}{_severity_badge_html(f.get("severity", "breaking"))}</div>'
            )
        parts.append("</div>")

    if changes.get("modified"):
        parts.append(f'<div class="section"><h2>Fonctions modifiées<span class="section-count">{len(changes["modified"])}</span></h2>')
        for f in changes["modified"]:
            qname = f.get("qualified_name") or f.get("name", "")
            badge = _severity_badge_html(f.get("severity", "potentially_breaking"))
            details: List[str] = []
            if "old_params" in f or "new_params" in f:
                details.append(
                    f"Paramètres : ({', '.join(f.get('old_params', []))}) → ({', '.join(f.get('new_params', []))})"
                )
            if f.get("params_reordered"):
                details.append("Paramètres réordonnés")
            if f.get("param_types_changed"):
                details.append(
                    f"Types : ({', '.join(f.get('old_param_types', []))}) → ({', '.join(f.get('new_param_types', []))})"
                )
            if f.get("defaults_changed"):
                dc = ", ".join(f"{d['param']}: {d['old']} → {d['new']}" for d in f["defaults_changed"])
                details.append(f"Valeurs par défaut : {dc}")
            if "old_return" in f or "new_return" in f:
                details.append(f"Retour : {f.get('old_return')} → {f.get('new_return')}")
            if "old_async" in f or "new_async" in f:
                details.append(f"Async : {f.get('old_async')} → {f.get('new_async')}")
            if "old_visibility" in f or "new_visibility" in f:
                details.append(f"Visibilité : {f.get('old_visibility')} → {f.get('new_visibility')}")
            if "old_decorators" in f or "new_decorators" in f:
                details.append(
                    f"Décorateurs/Modificateurs : {f.get('old_decorators')} → {f.get('new_decorators')}"
                )
            if f.get("body_changed"):
                details.append("Corps de la fonction modifié")
            detail_html = "".join(f'<div class="detail">• {html.escape(d)}</div>' for d in details)
            parts.append(
                f'<div class="item item-modified"><strong>{html.escape(str(f.get("file", "")))} :: '
                f'{html.escape(str(qname))}</strong>{badge}{detail_html}</div>'
            )
        parts.append("</div>")

    if impacted_tests:
        parts.append(f'<div class="section"><h2>Tests impactés<span class="section-count">{len(impacted_tests)}</span></h2>')
        parts.append(
            '<div class="table-wrap"><table><thead><tr><th>Fichier / Test</th><th>Ligne</th><th>API impactée</th>'
            "<th>Sévérité</th><th>Raison</th><th>Responsable</th></tr></thead><tbody>"
        )
        for raw in impacted_tests:
            imp = _normalize_impact_entry(raw)
            loc = f"{imp.get('test_file', '')} :: {imp.get('test_name', '')}".strip(" :")
            parts.append(
                "<tr>"
                f"<td><code>{html.escape(loc)}</code></td>"
                f"<td>{html.escape(str(imp.get('line', '')))}</td>"
                f"<td><code>{html.escape(str(imp.get('symbol', '')))}</code></td>"
                f"<td>{_severity_badge_html(str(imp.get('severity', '')))}</td>"
                f"<td>{html.escape(str(imp.get('reason', '')))}</td>"
                f"<td>{html.escape(str(imp.get('owner') or ''))}</td>"
                "</tr>"
            )
        parts.append("</tbody></table></div></div>")

    parts.append('<div class="footer">Généré par <strong>API Change Tracker</strong></div></div></body></html>')
    content = "\n".join(parts)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(content)
    return output_path


def generate_markdown_report(
    changes: Dict[str, Any],
    impacted_tests: List[Any],
    repo: str = "",
    old_ref: str = "",
    new_ref: str = "",
) -> str:
    """Produit un rapport Markdown exploitable en commentaire PR / CI."""
    summary = _compute_summary(changes, impacted_tests)
    lines: List[str] = [
        "# API Change Tracker — Rapport",
        "",
    ]
    if repo:
        lines.append(f"- **Dépôt** : `{repo}`")
    if old_ref or new_ref:
        lines.append(f"- **Références** : `{old_ref}` → `{new_ref}`")
    lines.extend(
        [
            f"- **Breaking** : {summary['breaking']} | **Potentiels** : {summary['potentially_breaking']} "
            f"| **Ajoutées** : {summary['added']} | **Supprimées** : {summary['removed']} "
            f"| **Modifiées** : {summary['modified']} | **Tests impactés** : {summary['impacted_tests']}",
            "",
        ]
    )

    if changes.get("removed"):
        lines.append("## Fonctions supprimées")
        for f in changes["removed"]:
            lines.append(f"- `[{f.get('severity', 'breaking')}]` `{f.get('file', '')}` :: `{f.get('qualified_name') or f['name']}`")
        lines.append("")

    if changes.get("modified"):
        lines.append("## Fonctions modifiées")
        for f in changes["modified"]:
            qname = f.get("qualified_name") or f.get("name", "")
            reasons = "; ".join(f.get("reasons") or [])
            lines.append(
                f"- `[{f.get('severity', 'potentially_breaking')}]` `{f.get('file', '')}` :: `{qname}`"
                + (f" — {reasons}" if reasons else "")
            )
        lines.append("")

    if changes.get("added"):
        lines.append("## Fonctions ajoutées")
        for f in changes["added"]:
            lines.append(f"- `[{f.get('severity', 'non_breaking')}]` `{f.get('file', '')}` :: `{f.get('qualified_name') or f['name']}`")
        lines.append("")

    if impacted_tests:
        lines.append("## Tests impactés")
        lines.append("| Test | Ligne | API | Sévérité | Responsable |")
        lines.append("| --- | --- | --- | --- | --- |")
        for raw in impacted_tests:
            imp = _normalize_impact_entry(raw)
            loc = f"`{imp.get('test_file', '')}::{imp.get('test_name', '')}`"
            lines.append(
                f"| {loc} | {imp.get('line', '')} | `{imp.get('symbol', '')}` "
                f"| {imp.get('severity', '')} | {imp.get('owner', '')} |"
            )
        lines.append("")

    return "\n".join(lines).strip() + "\n"


def build_email_content(
    repo: str,
    changes: Dict[str, Any],
    impacts: List[Any],
) -> Tuple[str, str]:
    """Retourne (corps_texte, corps_html) lisibles pour la notification e-mail."""
    summary = _compute_summary(changes, impacts)
    text_lines = [
        f"Rapport API Change Tracker — {repo}",
        f"Breaking: {summary['breaking']} | Potentiels: {summary['potentially_breaking']} | "
        f"Ajoutées: {summary['added']} | Supprimées: {summary['removed']} | Modifiées: {summary['modified']}",
        "",
        f"Vos tests impactés ({len(impacts)}) :",
    ]
    html_items: List[str] = []
    for raw in impacts:
        imp = _normalize_impact_entry(raw)
        loc = f"{imp.get('test_file', '')}::{imp.get('test_name', '')}".strip(":")
        line = imp.get("line", "")
        sym = imp.get("symbol", "")
        reason = imp.get("reason", "")
        text_lines.append(f"- {loc} (ligne {line}) ← {sym} : {reason}")
        html_items.append(
            f"<li><code>{html.escape(loc)}</code> (ligne {html.escape(str(line))}) "
            f"← <strong>{html.escape(str(sym))}</strong> : {html.escape(str(reason))}</li>"
        )
    text_body = "\n".join(text_lines)
    html_body = (
        f"<h3>API Change Tracker — {html.escape(repo)}</h3>"
        f"<p><strong>Breaking :</strong> {summary['breaking']} | "
        f"<strong>Potentiels :</strong> {summary['potentially_breaking']} | "
        f"<strong>Tests impactés :</strong> {len(impacts)}</p>"
        f"<ul>{''.join(html_items)}</ul>"
        "<p>Le détail complet est joint au format <code>API_change.json</code>.</p>"
    )
    return text_body, html_body
