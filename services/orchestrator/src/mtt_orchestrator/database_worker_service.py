"""Contenedor HTTP ligero que aloja el coordinador PostgreSQL.

Azure App Service exige un puerto HTTP, mientras que el coordinador real es un bucle asíncrono.
El lifespan los une sin convertir la cola durable en una cola en memoria. Un reinicio vuelve a
observar las mismas filas y reanuda el trabajo por sus claves idempotentes.
"""

from __future__ import annotations

import asyncio
import contextlib
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from mtt_orchestrator.database_worker import run


@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(run(), name="mtt-database-coordinator")
    app.state.worker_task = task
    try:
        yield
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


app = FastAPI(title="MusicToTab remote GPU coordinator", lifespan=lifespan)


@app.get("/healthz")
async def health() -> JSONResponse:
    task: asyncio.Task = app.state.worker_task
    if task.done():
        error = task.exception()
        return JSONResponse(
            {"status": "failed", "error": str(error) if error else "worker stopped"},
            status_code=503,
        )
    return JSONResponse({"status": "ok", "worker": "database-coordinator"})
