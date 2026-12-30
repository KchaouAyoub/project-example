# math_lib/calculator.py - Version 2

def add(a: int, b: int,c: int) -> int:
    return a + b + c

def multiply(d: float, b: float, c: float = 1) -> float:
    return d * b * c

def divide(a: int, b: float, precision: int = 2) -> float:
    if b == 0:
        raise ValueError("Division par zéro")
    return round(a / b, precision)
def square(a: float) -> float:
    return a ** 2   


async def divide_by_two(a, b= 1):
    if a == 0:
        raise ValueError("Division par zéro")
    else:   
        if b == 1:
            return a / 2
        return a / b
def test_branch_function(x: float) -> float:
    return x * 10
def complex(a: float, b: int, c: int = 1) -> float:
    result = (a + b) * c
    return result / 2
def modulo(a: int, b: int) -> float:
    if b == 0:
        raise ValueError("Division par zéro")   
    return a % b 
