"""
tracker - Moteur découplé d'analyse d'évolution d'API (diff, classification, impact, owners, reports).
"""

from .classify import SEVERITY_BREAKING, SEVERITY_POTENTIAL, SEVERITY_SAFE, classify_finding
from .diff import compare_api_dicts, compare_surfaces, detect_git_renames
from .impact import analyze_impact
from .owners import load_tracker_config, resolve_owners
from .reports import generate_html_report, generate_markdown_report, build_json_report

__all__ = [
    "SEVERITY_BREAKING",
    "SEVERITY_POTENTIAL",
    "SEVERITY_SAFE",
    "analyze_impact",
    "build_json_report",
    "classify_finding",
    "compare_api_dicts",
    "compare_surfaces",
    "detect_git_renames",
    "generate_html_report",
    "generate_markdown_report",
    "load_tracker_config",
    "resolve_owners",
]
