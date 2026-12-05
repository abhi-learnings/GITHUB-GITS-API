"""GitHub Gists API: GET /<user> returns that user's public Gists."""

import logging
import os
import re
import time

import requests
from flask import Flask, jsonify

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
log = logging.getLogger("gists")

app = Flask(__name__)

# GitHub usernames: letters, digits and hyphens, max 39 characters.
USERNAME_PATTERN = re.compile(r"[A-Za-z0-9-]{1,39}")


def github_api_url() -> str:
    return os.getenv("GITHUB_API_URL", "https://api.github.com")


def github_timeout() -> float:
    return float(os.getenv("GITHUB_TIMEOUT", "5"))


def github_headers() -> dict:
    headers = {"Accept": "application/vnd.github+json"}
    token = os.getenv("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def fetch_public_gists(user: str) -> requests.Response:
    """The only function that talks to GitHub. Tests replace this boundary."""
    url = f"{github_api_url()}/users/{user}/gists"
    return requests.get(url, headers=github_headers(), timeout=github_timeout())


def to_contract(gist: dict) -> dict:
    """Keep only the fields we promise to clients."""
    return {
        "id": gist["id"],
        "description": gist.get("description"),
        "url": gist["html_url"],
        "files": list(gist.get("files", {}).keys()),
        "created_at": gist["created_at"],
    }


@app.get("/healthz")
def healthz():
    return "ok", 200


@app.get("/<user>")
def user_gists(user: str):
    if not USERNAME_PATTERN.fullmatch(user):
        return jsonify(error="invalid GitHub username"), 400

    started = time.monotonic()
    try:
        response = fetch_public_gists(user)
    except requests.Timeout:
        log.warning("github timeout user=%s", user)
        return jsonify(error="GitHub request timed out"), 504
    except requests.RequestException as exc:
        log.error("github unreachable user=%s error=%s", user, exc)
        return jsonify(error="GitHub unreachable"), 502

    elapsed_ms = round((time.monotonic() - started) * 1000)
    log.info("user=%s github_status=%s elapsed_ms=%s", user, response.status_code, elapsed_ms)

    if response.status_code == 404:
        return jsonify(error="user not found"), 404
    if response.status_code in (403, 429):
        return jsonify(error="GitHub rate limit reached, try again later"), 429
    if not response.ok:
        return jsonify(error="GitHub returned an unexpected error"), 502

    return jsonify([to_contract(gist) for gist in response.json()]), 200


@app.errorhandler(404)
def not_found(_):
    return jsonify(error="not found"), 404


if __name__ == "__main__":
    # Local development only. In Docker, gunicorn serves the app.
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "8080")))
