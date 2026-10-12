"""
=============================================================================
AEGIS VISION — Logging estructurado con structlog
=============================================================================
Configuración centralizada de logging:
- Consola: formato legible con colores (desarrollo)
- JSON: para producción/ELK/Loki (cuando log_json=True)
- Contexto automático: módulo, función, línea, request_id, etc.
=============================================================================
"""

from __future__ import annotations

import logging
import sys
from typing import Any

import structlog
from structlog.types import EventDict, WrappedLogger

from .ajustes import get_settings


def _add_service_name(logger: WrappedLogger, method_name: str, event_dict: EventDict) -> EventDict:
    """Añade nombre del servicio a todos los logs."""
    event_dict["service"] = "aegis-vision"
    return event_dict


def _add_module_context(logger: WrappedLogger, method_name: str, event_dict: EventDict) -> EventDict:
    """Añade contexto del módulo llamador."""
    import inspect
    frame = inspect.currentframe()
    try:
        # Subir frames hasta salir de structlog/logging
        for _ in range(8):
            if frame is None:
                break
            frame = frame.f_back
        if frame:
            module = frame.f_globals.get("__name__", "unknown")
            func = frame.f_code.co_name
            line = frame.f_lineno
            event_dict["module"] = module
            event_dict["function"] = func
            event_dict["line"] = line
    finally:
        del frame
    return event_dict


def configurar_logging(json_mode: bool | None = None, level: str | None = None) -> None:
    """
    Configura structlog globalmente.

    Args:
        json_mode: True = JSON lines para producción, False = consola pretty.
                   Si None, usa settings.log_json.
        level: Nivel de log (DEBUG, INFO, WARNING, ERROR). Si None, usa settings.log_level.
    """
    s = get_settings()
    json_mode = json_mode if json_mode is not None else s.log_json
    level = (level or s.log_level).upper()

    # Configurar logging stdlib
    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=getattr(logging, level),
    )

    # Procesadores compartidos
    shared_processors = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.StackInfoRenderer(),
        _add_service_name,
        _add_module_context,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
    ]

    if json_mode:
        # Producción: JSON lines
        processors = shared_processors + [
            structlog.processors.dict_tracebacks,
            structlog.processors.JSONRenderer(),
        ]
    else:
        # Desarrollo: consola bonita con colores
        processors = shared_processors + [
            structlog.dev.ConsoleRenderer(colors=True),
        ]

    structlog.configure(
        processors=processors,
        wrapper_class=structlog.make_filtering_bound_logger(getattr(logging, level)),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(file=sys.stdout),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str | None = None) -> structlog.BoundLogger:
    """
    Obtiene un logger estructurado.

    Uso:
        log = get_logger(__name__)
        log.info("iniciando motor", camera_type="usb", fps=30)
        log.warning("reconectando cámara", attempts=3)
        log.error("fallo crítico", exc_info=e)
    """
    return structlog.get_logger(name)


# Funciones de conveniencia para compatibilidad con prints existentes
def log_info(msg: str, **kwargs: Any) -> None:
    get_logger().info(msg, **kwargs)


def log_warning(msg: str, **kwargs: Any) -> None:
    get_logger().warning(msg, **kwargs)


def log_error(msg: str, **kwargs: Any) -> None:
    get_logger().error(msg, **kwargs)


def log_debug(msg: str, **kwargs: Any) -> None:
    get_logger().debug(msg, **kwargs)


# Inicialización perezosa: se configura al primer uso
_logging_inicializado = False


def _asegurar_logging() -> None:
    global _logging_inicializado
    if not _logging_inicializado:
        configurar_logging()
        _logging_inicializado = True


# Patch para que print() en código legacy use structlog (opcional)
class _PrintToLog:
    """Redirige print() a structlog (solo si se activa explícitamente)."""
    def write(self, msg: str) -> None:
        if msg.strip():
            get_logger("print").info(msg.strip())

    def flush(self) -> None:
        pass


def activar_print_a_log() -> None:
    """Redirige sys.stdout/stderr a structlog (útil para migración)."""
    _asegurar_logging()
    sys.stdout = _PrintToLog()  # type: ignore
    sys.stderr = _PrintToLog()  # type: ignore