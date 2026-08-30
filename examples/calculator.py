# math_lib/calculator.py - Version 2

def add(a: int, b: int, c: int = 0) -> int: 
    return a + b + c

def multiply(a: float, b: float, c: float = 1) -> float:
    return a * b * c

def divide(a, c, precision=3):
    if c == 0:
        raise ValueError("Division par zéro")
    return round(a / c, precision)

def power(a, c):
    return a ** c

def subtract(a, b):
    return a - b
def divide_by_two(a):
    return a / 2
def test_branch_function(x: float) -> float:
    return x * 10
