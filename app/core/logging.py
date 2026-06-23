"""Structured logging configuration with correlation IDs."""

import logging
import sys
import uuid
from contextvars import ContextVar
from datetime import datetime, timezone

correlation_id: ContextVar[str] = ContextVar("correlation_id", default="")


class CorrelationIDFilter(logging.Filter):
    """Add correlation_id to every log record."""
    def filter(self, record):
        record.correlation_id = correlation_id.get()[:8]
        return True


class StructuredFormatter(logging.Formatter):
    """JSON-like structured log formatter."""

    def format(self, record):
        timestamp = datetime.now(timezone.utc).isoformat()
        return (
            f"[{timestamp}] {record.levelname:7s} "
            f"[{record.correlation_id or '--------'}] "
            f"{record.getMessage()}"
        )


def setup_logging(debug: bool = False) -> None:
    """Configure structured logging for the application."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(StructuredFormatter())
    handler.addFilter(CorrelationIDFilter())

    root_logger = logging.getLogger()
    root_logger.addHandler(handler)
    root_logger.setLevel(logging.DEBUG if debug else logging.INFO)

    # Silence noisy libraries
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
    logging.getLogger("asyncpg").setLevel(logging.WARNING)
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    """Get a structured logger for a module."""
    logger = logging.getLogger(name)
    return logger
