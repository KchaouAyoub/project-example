import pytest

from api_tracker import compare_apis, find_impacted_tests
from extractors import extract_functions, get_extractor

def test_selects_python_extractor_and_extracts_async_function():
    extractor = get_extractor("service.py")

    assert extractor is not None
    assert extractor.language_name() == "Python"
    functions = extract_functions(
        "@staticmethod\nasync def load(path: str) -> bytes:\n    return b''\n",
        "service.py",
    )

    assert functions[0]["name"] == "load"
    assert functions[0]["params"] == ["path"]
    assert functions[0]["is_async"] is True
    assert functions[0]["return_type"] == "bytes"

def test_extracts_java_methods_and_constructor():
    code = """
    public class Calculator {
        public Calculator(int initial) { }
        public int add(int left, int right) { return left + right; }
    }
    """

    extractor = get_extractor("Calculator.java")
    functions = extract_functions(code, "Calculator.java")

    assert extractor is not None
    assert extractor.language_name() == "Java"
    assert {function["name"] for function in functions} >= {"add", "Calculator (constructeur)"}


def test_java_extracted_function_is_json_serializable():
    code = """
    public class Calculator {
        public int add(int left, int right) { return left + right; }
    }
    """

    functions = extract_functions(code, "Calculator.java")

    assert functions[0]["decorators"]
    __import__("json").dumps(functions[0])

def test_extracts_cpp_functions_and_methods():
    code = """
    int add(int left, int right) { return left + right; }
    class Box {
    public:
        int size() const { return 1; }
    };
    """

    extractor = get_extractor("math.cpp")
    functions = extract_functions(code, "math.cpp")

    assert extractor is not None
    assert extractor.language_name() == "C++"
    assert [(function["name"], function["params"]) for function in functions] == [
        ("add", ["left", "right"]),
        ("size", []),
    ]



def test_cpp_headers_are_supported():
    assert get_extractor("widget.hpp").language_name() == "C++"


def test_unknown_language_returns_no_extractor():
    assert get_extractor("README.md") is None
    assert extract_functions("fn main() {}", "README.md") == []


@pytest.mark.metadata(
    id="45",
    author="ayoubkchaw",
    domain="JAVA",
    maxSeverity="critical"
)
def test_java_function_addition_parameter_change_and_removal_are_detected():
    old_code = """
    class Calculator {
        public int add(int left, int right) { return left + right; }
        public int subtract(int left, int right) { return left - right; }
    }
    """
    new_code = """
    class Calculator {
        public int add(int left, int right, int offset) { return left + right + offset; }
        public int multiply(int left, int right) { return left * right; }
    }
    """

    changes = compare_apis(
        extract_functions(old_code, "Calculator.java"),
        extract_functions(new_code, "Calculator.java"),
    )

    assert [function["name"] for function in changes["added"]] == ["multiply"]
    assert [function["name"] for function in changes["removed"]] == ["subtract"]
    assert changes["modified"][0]["name"] == "add"
    assert changes["modified"][0]["params_added"] == ["offset"]
    assert changes["modified"][0]["body_changed"] is True


@pytest.mark.metadata(
    id="46",
    author="ayoubkchaw",
    domain="CPP",
    maxSeverity="critical"
)
def test_cpp_function_body_and_parameters_are_detected_as_modified():
    old_code = "int add(int left, int right) { return left + right; }"
    new_code = "int add(int left, int right, int offset) { return left + right + offset; }"

    changes = compare_apis(
        extract_functions(old_code, "math.cpp"),
        extract_functions(new_code, "math.cpp"),
    )

    assert len(changes["modified"]) == 1
    assert changes["modified"][0]["params_added"] == ["offset"]
    assert changes["modified"][0]["body_changed"] is True


@pytest.mark.metadata(
    id="47",
    author="fawzikchaw",
    domain="CPP",
    maxSeverity="major"
)
def test_cpp_parameter_type_change_is_detected():
    old_code = "int add(int a, int b) { return a + b; }"
    new_code = "int add(int a, float b) { return a + b; }"

    changes = compare_apis(
        extract_functions(old_code, "math.cpp"),
        extract_functions(new_code, "math.cpp"),
    )

    assert len(changes["modified"]) == 1
    assert changes["modified"][0]["param_types_changed"] is True


def test_body_only_change_omits_unchanged_signature_details():
    old_code = "def add(a, b):\n    return a + b"
    new_code = "def add(a, b):\n    return a - b"

    changes = compare_apis(
        extract_functions(old_code, "calculator.py"),
        extract_functions(new_code, "calculator.py"),
    )

    modified = changes["modified"][0]
    assert modified["body_changed"] is True
    assert modified["codes"] == ["BEHAVIORAL_SUSPECTED"]
    assert modified["severity"] == "potentially_breaking"
    assert modified["reasons"] == [
        "Signature inchangée mais corps de la fonction modifié."
    ]
    for field in (
        "old_params",
        "new_params",
        "old_param_types",
        "new_param_types",
        "old_signature",
        "new_signature",
    ):
        assert field not in modified


@pytest.mark.parametrize(
    ("filename", "old_code", "new_code"),
    [
        (
            "Calculator.java",
            "class Calculator { public int add(int a, int b) { return a + b; } }",
            "class Calculator { public int add(int a, int b) { return a - b; } }",
        ),
        (
            "calculator.cpp",
            "int add(int a, int b) { return a + b; }",
            "int add(int a, int b) { return a - b; }",
        ),
    ],
)
def test_java_and_cpp_body_only_changes_are_behaviorally_suspected(
    filename, old_code, new_code
):
    changes = compare_apis(
        extract_functions(old_code, filename),
        extract_functions(new_code, filename),
    )

    modified = changes["modified"][0]
    assert modified["body_changed"] is True
    assert modified["codes"] == ["BEHAVIORAL_SUSPECTED"]
    assert modified["severity"] == "potentially_breaking"


@pytest.mark.parametrize(
    ("filename", "old_code", "new_code"),
    [
        (
            "calculator.py",
            'def add(a, b):\n    """Original docs."""\n    return a + b\n',
            'def add(a, b):\n    """Updated docs."""\n    return a + b\n',
        ),
        (
            "Calculator.java",
            "class Calculator { public int add(int a, int b) { return a + b; } }",
            "class Calculator { // comment\n public int add(int a, int b) {\n return a + b;\n } }",
        ),
    ],
)
def test_python_and_java_non_behavioral_body_edits_are_ignored(
    filename, old_code, new_code
):
    changes = compare_apis(
        extract_functions(old_code, filename),
        extract_functions(new_code, filename),
    )

    assert changes["modified"] == []


def test_cpp_body_reformatting_is_reported_by_text_hash():
    old_code = "int add(int a, int b) { return a + b; }"
    new_code = "int add(int a, int b) {\n    return a + b;\n}"

    changes = compare_apis(
        extract_functions(old_code, "calculator.cpp"),
        extract_functions(new_code, "calculator.cpp"),
    )

    modified = changes["modified"][0]
    assert modified["body_changed"] is True
    assert modified["codes"] == ["BEHAVIORAL_SUSPECTED"]
    assert modified["severity"] == "potentially_breaking"


@pytest.mark.metadata(
    id="48",
    author="emnakamoun",
    domain="CPP",
    maxSeverity="major"
)
def test_cpp_function_addition_removal_and_modification_are_detected():
    old_code = """
    int add(int a, int b) { return a + b; }
    int subtract(int a, int b) { return a - b; }
    """
    new_code = """
    int add(int a, int b, int offset) { return a + b + offset; }
    int multiply(int a, int b) { return a * b; }
    """

    changes = compare_apis(
        extract_functions(old_code, "math.cpp"),
        extract_functions(new_code, "math.cpp"),
    )

    assert [function["name"] for function in changes["added"]] == ["multiply"]
    assert [function["name"] for function in changes["removed"]] == ["subtract"]
    assert changes["modified"][0]["name"] == "add"
    assert changes["modified"][0]["params_added"] == ["offset"]
    assert changes["modified"][0]["body_changed"] is True


def test_find_impacted_tests_detects_removed_java_method_name_in_test_source(tmp_path):
    test_file = tmp_path / "test_java_removal.py"
    test_file.write_text(
        "import pytest\n\n"
        "@pytest.mark.metadata(\n"
        "    id='java-removal',\n"
        "    author='ayoubkchaw',\n"
        "    domain='JAVA',\n"
        "    maxSeverity='major'\n"
        ")\n"
        "def test_java_method_removed():\n"
        "    old_code = \"class Calculator { public int subtract(int a, int b) { return a - b; } }\"\n"
        "    assert 'subtract' in old_code\n",
        encoding="utf-8",
    )

    impacted = find_impacted_tests(str(test_file), [{"name": "subtract", "file": "Calculator.java"}])

    assert impacted == ["test_java_method_removed"]


def test_find_impacted_tests_does_not_match_other_language_when_metadata_is_specific(tmp_path):
    test_file = tmp_path / "test_java_only.py"
    test_file.write_text(
        "import pytest\n\n"
        "@pytest.mark.metadata(\n"
        "    id='java-specific',\n"
        "    author='ayoubkchaw',\n"
        "    domain='JAVA',\n"
        "    maxSeverity='major'\n"
        ")\n"
        "def test_java_only():\n"
        "    old_code = \"class Calculator { public int subtract(int a, int b) { return a - b; } }\"\n"
        "    assert 'subtract' in old_code\n",
        encoding="utf-8",
    )

    impacted = find_impacted_tests(str(test_file), [{"name": "subtract", "file": "math.cpp"}])

    assert impacted == []


@pytest.mark.metadata(
    id="49",
    author="ayoubkchaw",
    domain="CPP",
    maxSeverity="major"
)
def test_find_impacted_tests_detects_removed_cpp_method_name_in_test_source(tmp_path):
    test_file = tmp_path / "test_cpp_removal.py"
    test_file.write_text(
        "import pytest\n\n"
        "@pytest.mark.metadata(\n"
        "    id='cpp-removal',\n"
        "    author='ayoubkchaw',\n"
        "    domain='CPP',\n"
        "    maxSeverity='major'\n"
        ")\n"
        "def test_cpp_method_removed():\n"
        "    old_code = \"int subtract(int a, int b) { return a - b; }\"\n"
        "    assert 'subtract' in old_code\n",
        encoding="utf-8",
    )

    impacted = find_impacted_tests(str(test_file), ["subtract"])

    assert impacted == ["test_cpp_method_removed"]
