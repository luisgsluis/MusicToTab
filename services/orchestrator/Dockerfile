# Worker único de la canalización. Contexto de build: raíz del repositorio.
FROM python:3.12-slim@sha256:2c941e860699f878900b0edc2403613c234d4b32eda3cc9fa7036991a2a63c4a

RUN apt-get update && apt-get install -y --no-install-recommends libsndfile1 && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:latest@sha256:e85be844203885286c60ffad8a858d48afb6c5a5c237ca0e67f12e74b8f174b1 /uv /uvx /bin/

WORKDIR /app

COPY pyproject.toml uv.lock ./
COPY packages ./packages
COPY apps/api ./apps/api
COPY services/orchestrator ./services/orchestrator
COPY infrastructure/migrations ./infrastructure/migrations

RUN uv sync --frozen --no-dev

ENV PATH="/app/.venv/bin:$PATH" \
    NUMBA_CACHE_DIR=/tmp/numba

RUN useradd --create-home --uid 10001 mtt \
    && chown -R mtt:mtt /app
USER mtt

HEALTHCHECK --interval=15s --timeout=3s --retries=5 \
  CMD python -c "import os, redis; worker=os.environ.get('MTT_WORKER_ID', 'worker-fast'); client=redis.Redis.from_url(os.environ['MTT_REDIS_URL']); raise SystemExit(0 if client.exists('mtt:worker-capabilities:'+worker) else 1)"

CMD ["arq", "mtt_orchestrator.worker.WorkerSettings"]
