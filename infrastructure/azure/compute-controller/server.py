"""Servidor HTTP y reconciliador continuo para el controlador de cómputo."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from controller_core import activate_request, reconcile_once

log = logging.getLogger("mtt.compute_controller.server")
MAX_REQUEST_BYTES = 1024 * 1024


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _json(self, status: int, payload: dict[str, object]) -> None:
        encoded = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def do_GET(self) -> None:  # noqa: N802 - interfaz de BaseHTTPRequestHandler
        path = urlsplit(self.path).path
        if path in {"/", "/healthz"}:
            self._json(200, {"status": "ok"})
            return
        self._json(404, {"detail": "Not found"})

    def do_POST(self) -> None:  # noqa: N802 - interfaz de BaseHTTPRequestHandler
        if urlsplit(self.path).path != "/api/activate":
            self._json(404, {"detail": "Not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 0 or length > MAX_REQUEST_BYTES:
                self._json(413, {"detail": "Payload too large"})
                return
            body = json.loads(self.rfile.read(length))
        except (ValueError, json.JSONDecodeError):
            self._json(400, {"detail": "Invalid JSON"})
            return
        try:
            status, response = asyncio.run(
                activate_request(self.headers.get("Authorization"), body)
            )
        except Exception:
            log.exception("activate.unhandled")
            self._json(500, {"detail": "Internal server error"})
            return
        self._json(status, response)

    def log_message(self, format_string: str, *args: object) -> None:
        log.info(
            "http.request",
            extra={"client": self.client_address[0], "request_line": format_string % args},
        )


def _reconcile_loop(stop: threading.Event) -> None:
    interval = max(5, int(os.environ.get("MTT_RECONCILE_INTERVAL_SECONDS", "15")))
    while not stop.wait(interval):
        try:
            asyncio.run(reconcile_once())
        except Exception:
            log.exception("reconcile.unhandled")


def main() -> None:
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    stop = threading.Event()
    server = ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8080"))), Handler)

    def request_stop(signum: int, _frame: object) -> None:
        log.info("shutdown.requested", extra={"signal": signum})
        stop.set()
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    worker = threading.Thread(target=_reconcile_loop, args=(stop,), daemon=True)
    worker.start()
    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        stop.set()
        server.server_close()
        worker.join(timeout=5)


if __name__ == "__main__":
    main()
