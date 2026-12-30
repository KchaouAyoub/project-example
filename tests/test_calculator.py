import pytest

from examples.calculator import add, divide, divide_by_two, multiply, power, square, modulo, subtract

@pytest.mark.metadata(
    id="1", author="ayoubkchaw", domain="MATH", maxSeverity="major"
)
def test_add():
    assert add(2, 3,4) == 9

@pytest.mark.metadata(
    id="2", author="fawzikchaw", domain="MATH", maxSeverity="minor"
)
def test_multiply():
    assert multiply(2, 3) == 6

@pytest.mark.metadata(
    id="3", author="emnakamoun", domain="MATH", maxSeverity="critical"
)
def test_divide():
    assert divide(10, 2) == 5

@pytest.mark.metadata(
    id="4", author="ayoubkchaw", domain="EXCEPTION", maxSeverity="major"
)
def test_divide_by_zero():
    try:
        divide(10, 0)
    except ValueError:
        pass
@pytest.mark.metadata(
    id="5", author="ayoubkchaw", domain="MATH", maxSeverity="minor"
)
def test_square():
    assert square(4) == 16

@pytest.mark.metadata(
    id="6", author="ayoubkchaw", domain="MATH", maxSeverity="minor"
)
def test_power():
    assert power(2, 3) == 8


def test_modulo():
    assert modulo(10, 3) == 1
    assert modulo(10, 5) == 0
@pytest.mark.metadata(
    id="8", author="ayoubkchaw", domain="MATH", maxSeverity="minor"
)  
def test_subtract():
    assert subtract(5, 3) == -2
@pytest.mark.metadata(
    id="9", author="unknown", domain="MATH", maxSeverity="minor"
)
def test_divide_by_two():
    import asyncio
    result = asyncio.run(divide_by_two(10))
    assert result == 2.5
    assert asyncio.run(divide_by_two(10, 5)) == 2