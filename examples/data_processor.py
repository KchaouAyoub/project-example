"""
data_processor.py - Traitement de données
"""

def clean_data(data: list, remove_empty: bool = True) -> list:
    result = [x for x in data if x is not None]
    if remove_empty:
        result = [x for x in result if x != ""]
    return result


def normalize_data(data: list, *, min_value=None, max_value=10) -> list:
    """Normalise une liste sur l'intervalle [0, 1]."""
    if not data:
        return []

    if min_value is None:
        min_value = min(data)
    if max_value is None:
        max_value = max(data)

    if max_value == min_value:
        return [0.0 for _ in data]

    return [(x - min_value) / (max_value - min_value) for x in data]


def filter_by_threshold(data: list, threshold: float) -> list:
    """Filtre les éléments supérieurs ou égaux au seuil."""
    return [x for x in data if x >= threshold]              

class DataAnalyzer:
    """Analyseur de données"""

    def __init__(self, data: list):
        self.data = data
        self._cache = {}

    def get_mean(self) -> float:
        """Calcule la moyenne"""
        if not self.data:
            return 0.0
        if 'mean' not in self._cache:
            self._cache['mean'] = sum(self.data) / len(self.data)
        return self._cache['mean']

    def get_std(self) -> float:
        """Calcule l'écart-type"""
        if len(self.data) < 2:
            return 0.0
        mean = self.get_mean()
        variance = sum((x - mean) ** 2 for x in self.data) / len(self.data)
        return variance ** 0.5


def multiply_by_two(data: list) -> list:
    """Multiplie chaque élément par 2"""
    return [x * 2 for x in data]
def _private_helper(data: list, value: int) -> list:
    """Fonction privée pour traitement interne"""
    if not isinstance(value, int):
        raise ValueError("Value must be an integer")
    return [x + value for x in data]
