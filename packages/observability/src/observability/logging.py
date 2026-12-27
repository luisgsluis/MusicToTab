"""Configuración de logging estructurado compartida por API y workers.

Todos los logs salen en JSON por stdout e incluyen `service` y, si está
ligado al contexto, `trace_id`. El trace_id se propaga API → cola → worker
pasándolo como argumento del trabajo y re-ligándolo al inicio de la tarea.
"""

import logging
import sys
import uuid
from typing import Any

import structlog


class _StdoutLogger:
    """Escribe en el sys.stdout vigente en cada llamada (no en el de configuración).

    Así los loggers creados a nivel de módulo siguen funcionando cuando el stream
    se sustituye (p. ej. captura de pytest) o se cierra.
    """

    def msg(self, message: str) -> None:
        print(message, file=sys.stdout, flush=True)

    log = debug = info = warning = warn = error = critical = exception = fatal = msg


def _stdout_logger_factory(*args: Any) -> _StdoutLogger:
    return _StdoutLogger()


def _add_service(service: str) -> structlog.types.Processor:
    def processor(
        logger: Any, method_name: str, event_dict: structlog.types.EventDict
    ) -> structlog.types.EventDict:
        event_dict.setdefault("service", service)
        return event_dict

    return processor


def configure_logging(service: str, level: str = "INFO") -> None:
    """Configura structlog para un servicio. Idempotente por diseño de structlog."""
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(format="%(message)s", stream=sys.stdout, level=numeric_level)
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            _add_service(service),
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(numeric_level),
        logger_factory=_stdout_logger_factory,
        cache_logger_on_first_use=False,
    )


def get_logger(name: str | None = None) -> structlog.types.FilteringBoundLogger:
    return structlog.get_logger(name) if name else structlog.get_logger()


def new_trace_id() -> str:
    return uuid.uuid4().hex


def bind_trace_id(trace_id: str) -> None:
    structlog.contextvars.bind_contextvars(trace_id=trace_id)


def current_trace_id() -> str | None:
    value = structlog.contextvars.get_contextvars().get("trace_id")
    return str(value) if value is not None else None


def clear_context() -> None:
    structlog.contextvars.clear_contextvars()
