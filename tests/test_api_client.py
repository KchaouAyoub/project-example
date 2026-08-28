import pytest

from api_client import APIClient


@pytest.mark.metadata(
    id="10",
    author="ayoubkchaw",
    domain="API",
    maxSeverity="major"
)
def test_api_client_init():
    client = APIClient("https://api.example.com")
    assert client.base_url == "https://api.example.com"
    assert client.history == []


@pytest.mark.metadata(
    id="11",
    author="fawzikchaw",
    domain="API",
    maxSeverity="minor"
)
def test_api_client_get_history():
    client = APIClient("https://api.example.com")
    assert client.get_history() == []