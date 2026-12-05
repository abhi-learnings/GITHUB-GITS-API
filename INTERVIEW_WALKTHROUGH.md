# Interview walkthrough: what each line does and why

Read this before the review. Each section explains the code, the reason for it, and the likely question.

---

## 1. `app.py`

### Imports and setup

| Line | What it does | Why |
|---|---|---|
| `import logging` | Standard library logging | Operability: you can see what happened in production |
| `import os` | Reads environment variables | Config comes from the environment, not the code (12-factor style) |
| `import re` | Regular expressions | Validates the username format |
| `import time` | Measures how long GitHub took | Logged as `elapsed_ms` so you can spot slow upstream calls |
| `import requests` | HTTP client for calling GitHub | The de facto standard for Python HTTP. Simple and readable |
| `from flask import Flask, jsonify` | Web framework and JSON helper | Small framework, easy to explain. `jsonify` sets the JSON content type |

### Logging

```python
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format=...)
```
Sets the log level from an env var (default `INFO`) and a readable timestamp format. It runs at import time, so logs work under gunicorn in Docker too.

```python
log = logging.getLogger("gists")
```
A named logger, so log lines show where they came from.

```python
app = Flask(__name__)
```
Creates the web application. `__name__` tells Flask where the module is.

### Username validation

```python
USERNAME_PATTERN = re.compile(r"[A-Za-z0-9-]{1,39}")
```
GitHub usernames are letters, digits and hyphens, up to 39 characters. Rejecting anything else with a 400 means we never send junk to GitHub. The compiled pattern is created once and reused.

### Config helpers

```python
def github_api_url(): return os.getenv("GITHUB_API_URL", "https://api.github.com")
```
Reads the base URL from the environment and falls back to the real GitHub API. Useful for pointing tests or a fake server at it.

```python
def github_timeout(): return float(os.getenv("GITHUB_TIMEOUT", "5"))
```
Timeout in seconds. The env var is a string, so `float()` converts it. **Why a timeout:** without one, a stuck GitHub call can hang your service and its workers forever.

```python
def github_headers():
    headers = {"Accept": "application/vnd.github+json"}
    token = os.getenv("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers
```
- `Accept` asks GitHub for its recommended JSON format.
- The token is optional. If it is set, it is added as a Bearer header. **Why:** it raises the rate limit from 60 to 5000 requests per hour.

### The GitHub boundary

```python
def fetch_public_gists(user):
    url = f"{github_api_url()}/users/{user}/gists"
    return requests.get(url, headers=github_headers(), timeout=github_timeout())
```
The only function that talks to GitHub. The interviewer will look for this boundary. It returns the raw response so the route can decide how to map each status. Tests replace this one function, which is why the tests are fast and reliable.

### Response contract

```python
def to_contract(gist):
    return {
        "id": gist["id"],
        "description": gist.get("description"),
        "url": gist["html_url"],
        "files": list(gist.get("files", {}).keys()),
        "created_at": gist["created_at"],
    }
```
Picks only the fields we promise to clients. GitHub returns a lot more data, and passing it all through would leak changes in GitHub's format to our users.
- `gist["id"]` (square brackets) fails loudly if a required field is missing.
- `gist.get("description")` (`.get`) returns `None` if missing, because a description is optional.
- `files` is a dict of filename to details. We keep only the names, so the response is a simple list.

### Health endpoint

```python
@app.get("/healthz")
def healthz(): return "ok", 200
```
A cheap endpoint for Docker or Kubernetes to check the service is alive. It does not call GitHub, so a GitHub outage does not make the container look dead.

### Main route

```python
@app.get("/<user>")
```
Matches `/anything` and passes it as `user`. Flask checks fixed routes such as `/healthz` before this one, so health checks are not captured by it.

```python
if not USERNAME_PATTERN.fullmatch(user):
    return jsonify(error="invalid GitHub username"), 400
```
Validates input before any network call. `fullmatch` means the whole string must match, not just part of it.

```python
started = time.monotonic()
```
Starts a timer. `monotonic` never goes backwards, unlike the wall clock, so it is the right clock for measuring durations.

```python
try:
    response = fetch_public_gists(user)
except requests.Timeout:
    ...  return 504
except requests.RequestException as exc:
    ...  return 502
```
- `try/except` catches network problems. Without it, a timeout would become an unhandled 500 with a stack trace.
- The order matters: `Timeout` is more specific, so it is checked first. `RequestException` is the parent of all `requests` errors, so it catches everything else.
- **Why 504 vs 502:** 504 = "the gateway timed out", 502 = "the gateway got a bad response or none at all". These are the standard HTTP meanings.

```python
elapsed_ms = round((time.monotonic() - started) * 1000)
log.info("user=%s github_status=%s elapsed_ms=%s", ...)
```
Logs the outcome in one line: which user, GitHub's status and the duration. Operations teams use this to debug and to set alerts. `%s` placeholders are used instead of f-strings so the message is only built if the log level allows it.

```python
if response.status_code == 404: return ... 404
if response.status_code in (403, 429): return ... 429
if not response.ok: return ... 502
```
The error mapping:
- **404** from GitHub means the user does not exist, so we return 404.
- **403 or 429** means we hit the rate limit, so we return 429 ("slow down"). GitHub uses 403 for some rate limits.
- **Any other non-2xx** is GitHub's fault, so we return 502.
- `response.ok` is `True` for any 2xx code.

```python
return jsonify([to_contract(gist) for gist in response.json()]), 200
```
A list comprehension converts each gist to our contract. A user with no Gists gets `[]`, which is a valid success.

### Error for unknown paths

```python
@app.errorhandler(404)
def not_found(_): return jsonify(error="not found"), 404
```
Flask's default 404 is an HTML page. This keeps every error in JSON. The `_` means the argument is unused.

### Local run

```python
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "8080")))
```
Runs only when you execute `python app.py`, not when the module is imported (for example by tests or gunicorn).
- `host="0.0.0.0"` listens on all network interfaces. Inside Docker, `127.0.0.1` would be unreachable from outside the container.
- Flask's built-in server is for development. Docker uses gunicorn.

---

## 2. `test_app.py`

| Test | What it proves |
|---|---|
| `test_happy_path_...` | The `octocat` response has the right fields and values, not just a 200. This is the meaningful check the brief asks for. |
| `test_user_with_no_gists_...` | An empty list is a success (200 with `[]`), not an error. |
| `test_unknown_user_returns_404` | A missing user gives a clear 404. |
| `test_github_rate_limit_maps_to_429` | Both 403 and 429 from GitHub become our 429. It is parametrized, so one test runs twice. |
| `test_github_server_error_maps_to_502` | A GitHub 500 does not leak out as our 500. |
| `test_github_timeout_maps_to_504` | A timeout returns 504 instead of hanging or crashing. |
| `test_github_unreachable_maps_to_502` | A network failure returns 502. |
| `test_invalid_username_...` | Bad input is rejected **and GitHub is never called**. `responses.calls` checks this. |
| `test_token_is_sent_...` | The optional token is really sent as a Bearer header. |
| `test_health_endpoint_is_ok` | The health check works. |

**Key tool:** `responses` intercepts the `requests` library at the HTTP layer. Our real code runs, but no real network call is made.
**Key fixture:** `monkeypatch.delenv("GITHUB_TOKEN")` clears the token, so a token in your shell cannot change the results.

---

## 3. `Dockerfile`

### Stage 1: `builder`

```dockerfile
FROM python:3.12-slim AS builder
```
Starts from a small official Python image and names this stage `builder`. `slim` is smaller than the full image because it has fewer system packages.

```dockerfile
ENV PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
```
- `PYTHONDONTWRITEBYTECODE`: no `.pyc` cache files in the image.
- `PIP_NO_CACHE_DIR`: pip does not keep downloaded packages, which keeps the layer smaller.
- `PIP_DISABLE_PIP_VERSION_CHECK`: quieter build output.

```dockerfile
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
```
Creates an isolated virtualenv at `/opt/venv`, then puts it first on `PATH`, so `pip` and `python` use it. **Why a venv in a multi-stage build:** it is one self-contained folder we can copy to the final image.

```dockerfile
WORKDIR /build
COPY requirements.txt .
RUN pip install -r requirements.txt
```
- `WORKDIR` sets the working folder.
- `COPY requirements.txt` comes **before** the app code. Docker caches each layer. If only `app.py` changes, the slow `pip install` layer is reused. This is the main build-speed trick.

### Stage 2: `test` (optional)

```dockerfile
FROM builder AS test
```
Starts from the builder, so it already has the runtime dependencies.
```dockerfile
COPY requirements-dev.txt . ; RUN pip install -r requirements-dev.txt
COPY app.py test_app.py ./ ; RUN pytest -q
```
Adds pytest and responses, copies the code and tests, and runs the suite. **Why:** it proves the tests pass in the same environment as the container. If a test fails, the build fails. The test stage is **not** part of the final image, and it only runs with `--target test`.

### Stage 3: `runtime` (what ships)

```dockerfile
FROM python:3.12-slim AS runtime
```
A **fresh** base image. Nothing from stage 1 or 2 comes along by default. This is the core of a multi-stage build: the final image has no pip cache, no build tools, and no test files.

```dockerfile
ENV PYTHONUNBUFFERED=1 PATH="/opt/venv/bin:$PATH"
```
`PYTHONUNBUFFERED=1` makes logs appear immediately in `docker logs`, not after a buffer fills.

```dockerfile
RUN useradd --create-home --uid 10001 appuser
```
Creates a non-root user. **Why:** if an attacker found a bug in the app, they would have fewer rights inside the container. The fixed UID makes it easy to apply Kubernetes security policies.

```dockerfile
COPY --from=builder /opt/venv /opt/venv
```
**The key multi-stage line.** It copies only the finished virtualenv from the builder stage. The compilers and caches left behind in stage 1 do not come with it.

```dockerfile
WORKDIR /app
COPY app.py .
```
Only the application file is copied. Tests and docs stay out of the image.

```dockerfile
USER appuser
```
From this line on, commands run as `appuser`, not root.

```dockerfile
EXPOSE 8080
```
Documents that the container listens on 8080. It does **not** publish the port. You still need `-p 8080:8080` when you run it.

```dockerfile
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 CMD python -c "..."
```
Docker runs the check every 30 seconds. It calls `/healthz`. After 3 failures the container shows `unhealthy`. `--start-period` gives the app 5 seconds to start before failures count.

```dockerfile
CMD ["gunicorn", "--bind", "0.0.0.0:8080", "--workers", "2", "--access-logfile", "-", "app:app"]
```
- `gunicorn` is a production WSGI server. It runs several worker processes, so one slow request does not block the rest.
- `--bind 0.0.0.0:8080` listens on all interfaces on port 8080.
- `--workers 2` runs two worker processes.
- `--access-logfile -` writes request logs to stdout, where `docker logs` shows them.
- `app:app` means "the `app` object inside the `app.py` module".
- The JSON array form (`["...", "..."]`) runs the process directly, so it receives shutdown signals (SIGTERM) and stops cleanly.

### `.dockerignore`
Keeps `.git`, caches, the local `.venv` and the docs out of the build context. This makes builds faster and stops a local virtualenv from being copied in by mistake.

---

## 4. Likely interview questions

**Why Python?** Readable, short to write, and easy to explain. Flask and requests are standard tools.

**Why multi-stage?** The builder has what is needed to install packages. The final image has only what is needed to run. That makes it smaller and reduces the attack surface.

**Why copy `requirements.txt` before `app.py`?** Docker caches layers in order. Dependencies change less often than code, so the slow install step is reused on most builds.

**Why gunicorn instead of `flask run`?** Flask's server is for development. Gunicorn handles multiple requests and shuts down cleanly.

**What happens if GitHub is down?** The request fails fast at the timeout. The caller gets a 502 or 504 with a clear message. The service stays up and the health check still passes.

**How do you handle rate limits?** GitHub's limit is 60 requests per hour without a token and 5000 with one. We return 429 when GitHub says we are over the limit. Next steps: cache responses and retry with backoff.

**How would you test it?** Unit and API tests with GitHub mocked, so they are deterministic. Plus an optional live test against the real API, which is flaky and rate-limited, so it is not run by default.

**What would you change for production?** Structured JSON logs, metrics (request count and latency), a short TTL cache, retries with backoff, pagination, and a readiness probe separate from liveness.
