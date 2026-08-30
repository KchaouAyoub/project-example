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
