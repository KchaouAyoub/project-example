# math_lib/calculator.py - Version 2

def add(a: int, b: int,c: int) -> int:
    return a + b + c

def multiply(a: float, b: float, c: float = 1) -> float:
    return a * b * c

def divide(a: int, b: float, precision: int = 2) -> float:
    if b == 0:
        raise ValueError("Division par zéro")
    return round(a / b, precision)
def square(a: float) -> float:
    return a ** 2   
def power(a, c,flag=False   ):
    return a ** c

def subtract(b, a):
    return a - b
async def divide_by_two(a, b=2):
    if a == 0:
        raise ValueError("Division par zéro")
    return a / b
def test_branch_function(x: float) -> float:
    return x * 10
def complex(a: float, b: int, c: int = 1) -> float:
    result = (a + b) * c
    return result / 2
def _modulo(a: int, b: int) -> int:
    return a % b
