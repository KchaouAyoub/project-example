import json

import pytest

from extractors import extract_surface
from tracker import (
    analyze_impact,
    build_json_report,
    compare_surfaces,
    generate_html_report,
    generate_markdown_report,
    resolve_owners,
)
from tracker.reports import build_email_content


def test_python_extractor_classes_defaults_and_visibility():
    code = """
class Service(BaseService):
    def __init__(self, timeout: int = 30):
        self.timeout = timeout

    def fetch(self, url: str, retries: int = 3) -> dict:
        return {"url": url}

    def _helper(self):
        return 1
"""
    surface = extract_surface(code, "service.py")
    assert [c.name for c in surface.classes] == ["Service"]
    assert surface.classes[0].bases == ["BaseService"]

    by_qname = {f.qualified_name: f for f in surface.functions}
    assert "Service.__init__" in by_qname
    assert "Service.fetch" in by_qname
    assert by_qname["Service.fetch"].params[2].default == "3"
    assert by_qname["Service.fetch"].params[2].optional is True
    assert by_qname["Service._helper"].visibility == "internal"
    assert by_qname["Service._helper"].is_exported_api is False


def test_class_inheritance_change_is_reported_as_breaking():
    old_surface = extract_surface(
        "class Animal:\n    pass\n\nclass Chien:\n    pass\n",
        "classes.py",
    )
    new_surface = extract_surface(
        "class Animal:\n    pass\n\nclass Chien(Animal):\n    pass\n",
        "classes.py",
    )

    changes = compare_surfaces(old_surface, new_surface)

    inheritance_finding = next(
        finding
        for finding in changes["findings"]
        if finding["code"] == "CLASS_BASES_CHANGED"
    )
    assert inheritance_finding["qualified_name"] == "Chien"
    assert inheritance_finding["severity"] == "breaking"
    assert inheritance_finding["why"] == "Hiérarchie d'héritage de la classe modifiée."


def test_java_extractor_formats_types_and_visibility():
    code = """
public class Repo extends BaseRepo {
    public List<String> find(String[] ids) {
        return null;
    }
    private void secret() {}
}
"""
    surface = extract_surface(code, "Repo.java")
    assert len(surface.classes) == 1
    assert surface.classes[0].bases == ["BaseRepo"]

    by_qname = {f.qualified_name: f for f in surface.functions}
    assert by_qname["Repo.find"].return_type == "List<String>"
    assert by_qname["Repo.find"].params[0].type == "String[]"
    assert by_qname["Repo.find"].is_exported_api is True
    assert by_qname["Repo.secret"].visibility == "private"
    assert by_qname["Repo.secret"].is_exported_api is False


def test_cpp_extractor_tracks_visibility_and_defaults():
    code = """
class Widget {
    int hidden() { return 0; }
public:
    int resize(int width, int height = 10) const { return width * height; }
};
"""
    surface = extract_surface(code, "widget.hpp")
    assert [c.name for c in surface.classes] == ["Widget"]
    by_qname = {f.qualified_name: f for f in surface.functions}
    assert by_qname["Widget::hidden"].visibility == "private"
    assert by_qname["Widget::hidden"].is_exported_api is False
    assert by_qname["Widget::resize"].visibility == "public"
    assert by_qname["Widget::resize"].params[1].default == "10"
    assert by_qname["Widget::resize"].params[1].optional is True


def test_diff_classifies_breaking_potential_safe_and_filters_internal():
    old_code = """
def reorder(a: int, b: int) -> int:
    return a - b

def defaults(x: int = 1) -> int:
    return x

def optional_end(x: int) -> int:
    return x

def _internal_fn():
    return 1
"""
    new_code = """
def reorder(b: int, a: int) -> int:
    return a - b

def defaults(x: int = 2) -> int:
    return x

def optional_end(x: int, flag: bool = False) -> int:
    return x

def _internal_fn(extra):
    return extra
"""
    diff = compare_surfaces(
        extract_surface(old_code, "api.py"),
        extract_surface(new_code, "api.py"),
        include_internal=False,
    )
    by_name = {m["name"]: m for m in diff["modified"]}
    assert "_internal_fn" not in by_name
    assert by_name["reorder"]["params_reordered"] is True
    assert by_name["reorder"]["severity"] == "breaking"
    assert by_name["defaults"]["severity"] == "potentially_breaking"
    assert by_name["defaults"]["defaults_changed"] == [{"param": "x", "old": "1", "new": "2"}]
    assert by_name["optional_end"]["severity"] == "non_breaking"


def test_return_dict_key_changes_are_named_precisely():
    old_surface = extract_surface(
        """
def fetch() -> dict:
    return {"id": 1, "name": "Ada"}
""",
        "api.py",
    )
    new_surface = extract_surface(
        """
def fetch() -> dict:
    return {"id": 1, "email": "ada@example.com"}
""",
        "api.py",
    )

    diff = compare_surfaces(old_surface, new_surface)
    finding_codes = {finding["code"] for finding in diff["findings"]}

    assert "RETURN_KEYS_ADDED" in finding_codes
    assert "RETURN_KEYS_REMOVED" in finding_codes
    modified = diff["modified"][0]
    assert modified["return_keys_added"] == ["email"]
    assert modified["return_keys_removed"] == ["name"]
    assert "BEHAVIORAL_SUSPECTED" not in modified["codes"]


def test_impact_analysis_python_imports_java_and_cpp(tmp_path):
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()

    # Test Python qui importe calc -> doit être impacté
    (tests_dir / "test_calc.py").write_text(
        "from calc import compute\n\ndef test_compute():\n    assert compute(2) == 4\n",
        encoding="utf-8",
    )
    # Test Python qui importe un autre module avec le même nom -> faux positif évité
    (tests_dir / "test_other.py").write_text(
        "from other import compute\n\ndef test_other_compute():\n    assert compute(2) == 3\n",
        encoding="utf-8",
    )
    # Test Java JUnit
    (tests_dir / "CalcTest.java").write_text(
        "public class CalcTest {\n    @Test\n    public void testSum() {\n        calc.sum(1, 2);\n    }\n}\n",
        encoding="utf-8",
    )
    # Test C++ GoogleTest
    (tests_dir / "math_test.cpp").write_text(
        "TEST(MathSuite, AddsNumbers) {\n    EXPECT_EQ(mul(2, 3), 6);\n}\n",
        encoding="utf-8",
    )

    changes = {
        "added": [],
        "removed": [],
        "modified": [
            {
                "name": "compute",
                "qualified_name": "compute",
                "file": "calc.py",
                "severity": "breaking",
                "reasons": ["Paramètre obligatoire ajouté."],
            },
            {
                "name": "sum",
                "qualified_name": "Calc.sum",
                "file": "Calc.java",
                "severity": "breaking",
                "reasons": ["Type de retour modifié."],
            },
            {
                "name": "mul",
                "qualified_name": "mul",
                "file": "math.cpp",
                "severity": "potentially_breaking",
                "reasons": ["Valeur par défaut modifiée."],
            },
        ],
    }

    impacts = analyze_impact(str(tmp_path), changes)
    names = {(i["test_file"], i["test_name"]) for i in impacts}
    assert ("tests/test_calc.py", "test_compute") in names
    assert ("tests/test_other.py", "test_other_compute") not in names
    assert ("tests/CalcTest.java", "testSum") in names
    assert ("tests/math_test.cpp", "TEST(MathSuite, AddsNumbers)") in names


def test_owner_resolution_priority_codeowners_and_config(tmp_path):
    gh = tmp_path / ".github"
    gh.mkdir()
    (gh / "CODEOWNERS").write_text("tests/test_a.py @qa-lead\n", encoding="utf-8")
    (tmp_path / ".api-tracker.json").write_text(
        json.dumps(
            {
                "owner_aliases": {"qa-lead": "qa@example.com"},
                "owners": {"tests/test_b.py": "dev@example.com"},
                "default_owner": "fallback@example.com",
            }
        ),
        encoding="utf-8",
    )
    impacts = [
        {"test_file": "tests/test_a.py", "test_name": "test_a", "line": 1, "symbol": "f"},
        {"test_file": "tests/test_b.py", "test_name": "test_b", "line": 1, "symbol": "g"},
        {"test_file": "tests/test_c.py", "test_name": "test_c", "line": 1, "symbol": "h"},
    ]
    owners = resolve_owners(str(tmp_path), impacts)
    by_test = {i["test_name"]: (i["owner"], i["owner_source"]) for i in impacts}
    assert by_test["test_a"] == ("qa@example.com", "CODEOWNERS")
    assert by_test["test_b"] == ("dev@example.com", "config")
    assert by_test["test_c"] == ("fallback@example.com", "default")
    assert len(owners) == 3


def test_reports_escape_html_and_render_markdown_and_email(tmp_path):
    changes = {
        "added": [{"name": "vec", "signature": "vector<int> vec()", "file": "m.hpp", "severity": "non_breaking"}],
        "removed": [],
        "modified": [
            {
                "name": "add",
                "qualified_name": "Calc.add",
                "file": "calc.py",
                "severity": "breaking",
                "reasons": ["Paramètre obligatoire ajouté."],
            }
        ],
        "classes": {"added": [], "removed": [], "modified": []},
        "findings": [{"severity": "breaking"}],
    }
    impacts = [
        {
            "test_file": "tests/test_calc.py",
            "test_name": "test_add",
            "line": 12,
            "symbol": "Calc.add",
            "severity": "breaking",
            "reason": "Paramètre obligatoire ajouté.",
            "owner": "qa@example.com",
            "owner_source": "CODEOWNERS",
        }
    ]
    out_html = tmp_path / "report.html"
    generate_html_report(changes, impacts, output_path=str(out_html), repo="demo", old_ref="v1", new_ref="v2")
    html_text = out_html.read_text(encoding="utf-8")
    assert "vector&lt;int&gt;" in html_text
    assert 'class="card card-breaking"' not in html_text
    assert "BREAKING" in html_text
    assert "Responsable" in html_text
    assert "qa@example.com" in html_text
    assert "CODEOWNERS" not in html_text

    md_text = generate_markdown_report(changes, impacts, repo="demo", old_ref="v1", new_ref="v2")
    assert "## Tests impactés" in md_text
    assert "`tests/test_calc.py::test_add`" in md_text
    assert "Responsable" in md_text
    assert "qa@example.com" in md_text

    payload = build_json_report("demo", changes, impacts, old_ref="v1", new_ref="v2")
    assert payload["summary"]["breaking"] == 1
    assert payload["impacted_tests"][0]["owner"] == "qa@example.com"

    txt_body, html_body = build_email_content("demo", changes, impacts)
    assert "test_add" in txt_body
    assert "<strong>Calc.add</strong>" in html_body


def test_html_report_groups_class_changes_and_shows_class_summary(tmp_path):
    changes = {
        "added": [],
        "removed": [],
        "modified": [],
        "classes": {
            "added": [
                {"name": "NewService", "file": "service.py", "severity": "non_breaking"}
            ],
            "removed": [],
            "modified": [
                {
                    "name": "Service",
                    "file": "service.py",
                    "severity": "breaking",
                    "changes": ["Hiérarchie d'héritage modifiée."],
                }
            ],
        },
        "findings": [],
    }
    output = tmp_path / "class-report.html"

    generate_html_report(changes, [], output_path=str(output), repo="demo")

    html_text = output.read_text(encoding="utf-8")
    assert '<span>2</span><div class="card-label">Changements de classes</div>' in html_text
    assert '<h2>Classes ajoutées<span class="section-count">1</span></h2>' in html_text
    assert '<h2>Classes modifiées<span class="section-count">1</span></h2>' in html_text
    assert "Hiérarchie d&#x27;héritage modifiée." in html_text


def test_param_rename_at_same_position_is_detected():
    old_surface = extract_surface("def compute(amount: int) -> int:\n    return amount\n", "calc.py")
    new_surface = extract_surface("def compute(value: int) -> int:\n    return value\n", "calc.py")
    diff = compare_surfaces(old_surface, new_surface)

    codes = [f["code"] for f in diff["findings"]]
    assert "PARAM_RENAMED" in codes
    assert "PARAM_ADDED" not in codes
    assert "PARAM_REMOVED" not in codes
    renamed_finding = next(f for f in diff["findings"] if f["code"] == "PARAM_RENAMED")
    assert renamed_finding["severity"] == "potentially_breaking"
    assert renamed_finding["old_value"] == "amount"
    assert renamed_finding["new_value"] == "value"
    assert diff["modified"][0]["params_renamed"] == [{"old": "amount", "new": "value", "position": 0}]
