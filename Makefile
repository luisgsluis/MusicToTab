# Tareas de desarrollo. En Windows sin make, usar los comandos equivalentes del README.

.PHONY: infra infra-down sync migrate seed api worker web test test-fast lint fmt typecheck up

infra:          ## Levanta PostgreSQL, Redis y MinIO
	docker compose up -d --wait db redis minio

infra-down:
	docker compose down

sync:           ## Instala dependencias Python del workspace
	uv sync

migrate:
	uv run alembic -c infrastructure/migrations/alembic.ini upgrade head

seed:
	uv run python infrastructure/migrations/seed_dev.py

api:            ## API en local con recarga
	uv run uvicorn api.main:app --reload --port 8000

worker:         ## Worker único de la canalización (todas las etapas)
	uv run arq mtt_orchestrator.worker.WorkerSettings

web:
	cd apps/web && npm run dev

test:           ## Toda la suite, incluido el E2E con audio sintético
	uv run pytest

test-fast:      ## Sin los tests de audio (más rápidos)
	uv run pytest --ignore=packages/model-adapters/tests --ignore=tests/integration

lint:
	uv run ruff check .

fmt:
	uv run ruff format .

typecheck:
	uv run mypy apps/api/src packages/*/src services/orchestrator/src

up:             ## Todo en contenedores (API + worker incluidos)
	docker compose up --build
