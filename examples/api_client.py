"""
api_client.py - Client API
"""

import requests


class APIClient:
    """Client pour une API REST"""

   

    def get(self, endpoint: str) -> dict:
        """Requête GET"""
        response = self.session.get(f"{self.base_url}/{endpoint}")
        self.history.append(f"GET {endpoint}: {response.status_code}")
        return response.json()

    def get_history(self) -> list:
        """Retourne l'historique des requêtes."""
        return self.history

    def set_history(self, entries: list) -> None:
        """Permet de réinitialiser l'historique."""
        self.history = list(entries)

    def __repr__(self) -> str:
        return f"APIClient(base_url={self.base_url!r})"
