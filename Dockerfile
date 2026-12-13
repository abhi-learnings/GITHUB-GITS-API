# ============================================================================
# Stage 1: builder - install dependencies into a virtualenv
# Nothing from this stage ships, except the /opt/venv folder we copy later.
# ============================================================================
FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

WORKDIR /build

# Copy only the requirements file first. Docker caches this layer, so the
# dependencies are reinstalled only when requirements.txt changes.
COPY requirements.txt .
RUN pip install -r requirements.txt


# ============================================================================
# Stage 2: test (optional) - run the test suite inside the image
# Build with: docker build --target test -t gists-test .
# ============================================================================
FROM builder AS test

COPY requirements-dev.txt .
RUN pip install -r requirements-dev.txt

COPY app.py test_app.py ./
RUN pytest -q


# ============================================================================
# Stage 3: runtime - the image we ship. Only the venv and the app code.
# ============================================================================
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH"

# Apply OS security patches from the base image. Trivy found fixable HIGH
# vulnerabilities in Debian packages (glibc, openssl, libzstd).
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*

# Run as a non-root user. If the app is compromised, it has fewer rights.
RUN useradd --create-home --uid 10001 appuser

# Take the ready-made virtualenv from the builder stage. No pip, no compilers,
# no build cache in the final image.
COPY --from=builder /opt/venv /opt/venv

WORKDIR /app
COPY app.py .

USER appuser

EXPOSE 8080

# Docker asks the container every 30s whether /healthz answers.
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=2)" || exit 1

# gunicorn is a production WSGI server. Flask's built-in server is not for production.
CMD ["gunicorn", "--bind", "0.0.0.0:8080", "--workers", "2", "--access-logfile", "-", "app:app"]
