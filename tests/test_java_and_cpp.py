import pytest

from api_tracker import compare_apis, find_impacted_tests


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
        __import__("extractors", fromlist=["extract_functions"]).extract_functions(old_code, "Calculator.java"),
        __import__("extractors", fromlist=["extract_functions"]).extract_functions(new_code, "Calculator.java"),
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
        __import__("extractors", fromlist=["extract_functions"]).extract_functions(old_code, "math.cpp"),
        __import__("extractors", fromlist=["extract_functions"]).extract_functions(new_code, "math.cpp"),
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
        __import__("extractors", fromlist=["extract_functions"]).extract_functions(old_code, "math.cpp"),
        __import__("extractors", fromlist=["extract_functions"]).extract_functions(new_code, "math.cpp"),
    )

    assert len(changes["modified"]) == 1
    assert changes["modified"][0]["param_types_changed"] is True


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
        __import__("extractors", fromlist=["extract_functions"]).extract_functions(old_code, "math.cpp"),
        __import__("extractors", fromlist=["extract_functions"]).extract_functions(new_code, "math.cpp"),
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
