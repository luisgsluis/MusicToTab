"""Adaptadores opcionales de Azure Functions para la lógica del controlador."""

from __future__ import annotations

import json

import azure.functions as func
from controller_core import activate_request, reconcile_once

app = func.FunctionApp()


@app.route(route="activate", methods=["POST"], auth_level=func.AuthLevel.ANONYMOUS)
async def activate(request: func.HttpRequest) -> func.HttpResponse:
    try:
        body = request.get_json()
    except ValueError:
        body = None
    status, payload = await activate_request(request.headers.get("Authorization"), body)
    return func.HttpResponse(
        json.dumps(payload),
        status_code=status,
        mimetype="application/json",
    )


@app.timer_trigger(
    schedule="*/15 * * * * *",
    arg_name="timer",
    run_on_startup=False,
    use_monitor=True,
)
async def reconcile(timer: func.TimerRequest) -> None:
    del timer
    await reconcile_once()
