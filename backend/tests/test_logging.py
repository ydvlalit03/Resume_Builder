import io
import sys

import pytest
import structlog

from app.config import Settings
from app.logging_config import configure_logging


def test_logging_never_raises_on_unencodable_characters(monkeypatch: pytest.MonkeyPatch) -> None:
    # A Windows console is cp1252: it cannot encode Devanagari. Found in the M1 audit, where
    # exporting a resume for "राहुल शर्मा" failed with a 500 from inside the log call.
    console = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", console)
    try:
        configure_logging(Settings(env="test"))
        structlog.get_logger().info("pdf_exported", filename="राहुल_शर्मा_SDE_Resume.pdf")
        console.flush()
        output = console.buffer.getvalue()
        assert b"pdf_exported" in output
        assert b"\\u0930" in output  # "र" written as an escape instead of raising
    finally:
        monkeypatch.undo()
        configure_logging(Settings(env="test"))
