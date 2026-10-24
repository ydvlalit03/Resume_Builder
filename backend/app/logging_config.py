"""Structured logging with structlog.

Every log line is a set of key/value pairs, not a free-form sentence. Values bound
with `structlog.contextvars.bind_contextvars` (like request_id) are added to every
line logged during that request, without passing them around by hand.
"""

import logging
import sys
from typing import TextIO

import structlog

from app.config import Settings


def _never_raising(stream: TextIO) -> TextIO:
    """A log line must never crash a request.

    On a Windows console (cp1252), printing a Hindi name raised UnicodeEncodeError inside
    the export request and turned it into a 500. Characters the stream cannot encode are
    written as \\uXXXX escapes instead.
    """
    reconfigure = getattr(stream, "reconfigure", None)
    if reconfigure is not None:
        reconfigure(errors="backslashreplace")
    return stream


def configure_logging(settings: Settings) -> None:
    renderer: structlog.typing.Processor = (
        structlog.processors.JSONRenderer()
        if settings.log_format == "json"
        else structlog.dev.ConsoleRenderer()
    )
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            logging.getLevelNamesMapping()[settings.log_level.upper()]
        ),
        logger_factory=structlog.PrintLoggerFactory(file=_never_raising(sys.stdout)),
        cache_logger_on_first_use=True,
    )
