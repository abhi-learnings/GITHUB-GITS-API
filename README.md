# GitHub Gists API

A small HTTP service that looks up one GitHub user's public Gists and returns them as a short JSON list. The username is the path: `GET /octocat` asks for the public Gists of the `octocat` account. The service calls GitHub, keeps only `id`, `description`, `url`, file names, and `created_at`, and turns GitHub failures into clear status codes.

## Example

With the service running on port 8080:

```bash
curl http://localhost:8080/octocat
```

That calls `https://api.github.com/users/octocat/gists` and returns a list like this (one item shown):

```json
[
  {
    "id": "6cad326836d38bd3a7ae",
    "description": "Hello world!",
    "url": "https://gist.github.com/octocat/6cad326836d38bd3a7ae",
    "files": ["hello_world.rb"],
    "created_at": "2014-10-01T16:19:34Z"
  }
]
```

Any other GitHub username works the same way. `GET /someuser` returns that user's public Gists, or `[]` when the user has none.

## Endpoints

| Route | Result |
|---|---|
| `GET /<user>` | 200 with a JSON list of Gists (`[]` if the user has none) |
| `GET /healthz` | 200 `ok` |

### Response shape (one item)

```json
{
  "id": "aa5a315d61ae9438b18d",
  "description": "Hello world gist",
  "url": "https://gist.github.com/octocat/aa5a315d61ae9438b18d",
  "files": ["hello.py", "notes.md"],
  "created_at": "2026-01-10T09:00:00Z"
}
```

### Error mapping

| Situation | HTTP status | Body |
|---|---|---|
| Username has invalid characters | 400 | `{"error": "invalid GitHub username"}` |
| GitHub says user not found | 404 | `{"error": "user not found"}` |
| GitHub rate limit (403 or 429) | 429 | `{"error": "GitHub rate limit reached, try again later"}` |
| GitHub returns another error | 502 | `{"error": "GitHub returned an unexpected error"}` |
| GitHub does not answer in time | 504 | `{"error": "GitHub request timed out"}` |
| Network failure reaching GitHub | 502 | `{"error": "GitHub unreachable"}` |

## Configuration (environment variables)

| Variable | Default | Purpose |
|---|---|---|
| `PORT` | `8080` | Port for local `python app.py` only. Docker always uses 8080. |
| `GITHUB_API_URL` | `https://api.github.com` | GitHub base URL (can point at a fake server) |
| `GITHUB_TIMEOUT` | `5` | Seconds to wait for GitHub before returning 504 |
| `GITHUB_TOKEN` | unset | Optional. Raises the GitHub rate limit from 60 to 5000 requests/hour |
| `LOG_LEVEL` | `INFO` | Logging level |

## Run the tests

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows (Linux/macOS: source .venv/bin/activate)
pip install -r requirements-dev.txt
pytest -v
```

The tests mock GitHub, so they run offline and always give the same result.

## Run locally (without Docker)

```bash
pip install -r requirements.txt
python app.py                   # serves on http://localhost:8080
```

## Docker

Build the image (three stages: builder, test, runtime):

```bash
docker build -t gists-api .
```

Run the tests inside the image (stops the build if a test fails):

```bash
docker build --target test -t gists-test .
```

Run the service:

```bash
docker run --rm -p 8080:8080 gists-api
curl http://localhost:8080/octocat
```

With a GitHub token:

```bash
docker run --rm -p 8080:8080 -e GITHUB_TOKEN=your_token gists-api
```

Check the container health status:

```bash
docker ps        # the STATUS column shows "(healthy)" after a few seconds
```

## Design choices

- **Python + Flask**: small, readable, and easy to explain line by line.
- **Thin GitHub boundary**: only `fetch_public_gists()` talks to GitHub. Tests replace it, and the timeout and URL can be configured.
- **Explicit error mapping**: each failure gets a clear status code rather than a generic 500.
- **Multi-stage Docker build**: dependencies are installed in a builder stage. The final image contains only the virtualenv and `app.py`, runs as a non-root user, and uses `gunicorn` instead of Flask's development server.
