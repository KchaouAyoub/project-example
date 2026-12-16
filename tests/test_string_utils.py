"""
tests/test_string_utils.py - Tests pour string_utils
"""

import pytest

from string_utils import reverse_string, count_vowels, capitalize_words, slow_reverse


@pytest.mark.metadata(
    id="30",
    author="ayoubkchaw",
    domain="STRING",
    maxSeverity="minor"
)
def test_reverse_string():
    assert reverse_string("hello", 4) == "olleh"
    assert reverse_string("", 0) == ""


@pytest.mark.metadata(
    id="31",
    author="fawzikchaw",
    domain="STRING",
    maxSeverity="major"
)
def test_count_vowels():
    assert count_vowels("hello") == 2
    assert count_vowels("Python") == 1


@pytest.mark.metadata(
    id="32",
    author="ayoubkchaw",
    domain="STRING",
    maxSeverity="minor"
)
def test_capitalize_words():
    assert capitalize_words("hello world") == "Hello World"
    assert capitalize_words("") == ""