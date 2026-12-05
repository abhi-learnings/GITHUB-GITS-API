"""Automated tests. GitHub is mocked with `responses`, so every run is deterministic."""

import pytest
import requests
import responses

from app import app

GITHUB_GISTS_URL = "https://api.github.com/users/{user}/gists"

OCTOCAT_GISTS = [
    {
        "id": "aa5a315d61ae9438b18d",
        "description": "Hello world gist",
        "html_url": "https://gist.github.com/octocat/aa5a315d61ae9438b18d",
        "files": {"hello.py": {}, "notes.md": {}},
        "created_at": "2026-01-10T09:00:00Z",
    },
    {
        "id": "bb6b426e72bf0549c29e",
        "description": None,
        "html_url": "https://gist.github.com/octocat/bb6b426e72bf0549c29e",
        "files": {"script.sh": {}},
        "created_at": "2026-02-14T12:30:00Z",
    },
]


@pytest.fixture
def client(monkeypatch):
    # Start every test with no token set, so the test environment is predictable.
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    app.config["TESTING"] = True
    with app.test_client() as test_client:
        yield test_client


@responses.activate
def test_happy_path_returns_gists_in_contract_shape(client):
    responses.add(responses.GET, GITHUB_GISTS_URL.format(user="octocat"),
                  json=OCTOCAT_GISTS, status=200)

    response = client.get("/octocat")

    assert response.status_code == 200
    body = response.get_json()
    assert len(body) == 2
    assert body[0] == {
        "id": "aa5a315d61ae9438b18d",
        "description": "Hello world gist",
        "url": "https://gist.github.com/octocat/aa5a315d61ae9438b18d",
        "files": ["hello.py", "notes.md"],
        "created_at": "2026-01-10T09:00:00Z",
    }
    # A gist without a description keeps the field, with null as its value.
    assert body[1]["description"] is None


@responses.activate
def test_user_with_no_gists_returns_empty_list(client):
    responses.add(responses.GET, GITHUB_GISTS_URL.format(user="quiet-user"),
                  json=[], status=200)

    response = client.get("/quiet-user")

    assert response.status_code == 200
    assert response.get_json() == []


@responses.activate
def test_unknown_user_returns_404(client):
    responses.add(responses.GET, GITHUB_GISTS_URL.format(user="nobody-xyz"),
                  json={"message": "Not Found"}, status=404)

    response = client.get("/nobody-xyz")

    assert response.status_code == 404
    assert response.get_json() == {"error": "user not found"}


@pytest.mark.parametrize("github_status", [403, 429])
@responses.activate
def test_github_rate_limit_maps_to_429(client, github_status):
    responses.add(responses.GET, GITHUB_GISTS_URL.format(user="octocat"),
                  json={"message": "API rate limit exceeded"}, status=github_status)

    response = client.get("/octocat")

    assert response.status_code == 429
    assert "rate limit" in response.get_json()["error"]


@responses.activate
def test_github_server_error_maps_to_502(client):
    responses.add(responses.GET, GITHUB_GISTS_URL.format(user="octocat"),
                  json={"message": "Server Error"}, status=500)

    response = client.get("/octocat")

    assert response.status_code == 502
    assert response.get_json() == {"error": "GitHub returned an unexpected error"}


@responses.activate
def test_github_timeout_maps_to_504(client):
    responses.add(responses.GET, GITHUB_GISTS_URL.format(user="octocat"),
                  body=requests.Timeout("simulated timeout"))

    response = client.get("/octocat")

    assert response.status_code == 504
    assert response.get_json() == {"error": "GitHub request timed out"}


@responses.activate
def test_github_unreachable_maps_to_502(client):
    responses.add(responses.GET, GITHUB_GISTS_URL.format(user="octocat"),
                  body=requests.ConnectionError("simulated network failure"))

    response = client.get("/octocat")

    assert response.status_code == 502
    assert response.get_json() == {"error": "GitHub unreachable"}


@responses.activate
def test_invalid_username_is_rejected_before_calling_github(client):
    # No responses are registered, so any call to GitHub would fail the test.
    response = client.get("/bad_user!")

    assert response.status_code == 400
    assert response.get_json() == {"error": "invalid GitHub username"}
    assert len(responses.calls) == 0


@responses.activate
def test_token_is_sent_to_github_when_configured(client, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    responses.add(responses.GET, GITHUB_GISTS_URL.format(user="octocat"),
                  json=[], status=200)

    client.get("/octocat")

    sent_headers = responses.calls[0].request.headers
    assert sent_headers["Authorization"] == "Bearer test-token"


def test_health_endpoint_is_ok(client):
    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.get_data(as_text=True) == "ok"
