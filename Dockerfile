# Reproducible image: pinned base tag + fully pinned deps installed with --no-deps.
FROM python:3.11.10-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app/src

WORKDIR /app
COPY requirements.txt requirements-dev.txt ./
RUN pip install --no-deps -r requirements.txt -r requirements-dev.txt && pip check

COPY config ./config
COPY src ./src
COPY tests ./tests
COPY pytest.ini ./

# non-root runtime user
RUN useradd --create-home --uid 1000 app && mkdir -p /app/out /app/data /app/artifacts \
    && chown -R app:app /app
USER app

# default: full end-to-end run (train -> generate -> audit -> evaluate -> dashboard)
CMD ["python", "-m", "voiceguard", "run", "--n", "20000"]
