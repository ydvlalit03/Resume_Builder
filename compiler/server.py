"""Compiler service: POST /compile {"tex": "..."} -> PDF (HLD §8).

Runs Tectonic on untrusted input, so every layer assumes the TeX may be hostile:
  - Tectonic --untrusted (no shell-escape) and --only-cached (never touches the network)
  - a fresh temp dir per job on a size-limited tmpfs
  - hard wall-clock timeout; the whole process group is SIGKILLed
  - prlimit caps output file size and CPU seconds per job
  - a semaphore caps concurrent compiles; extra requests get 503
  - the container adds: non-root, read-only FS, no internet, memory/CPU/pids limits

Stdlib only, so the image carries no third-party Python code.

Responses:
  GET /health -> {"status": "ok", "version": "tectonic 0.15.0"}
  200 application/pdf, X-Page-Count, X-Compile-Ms
  400 bad request body, 404 unknown path, 413 body too large
  422 {"error": "tex_error", "log": "..."}  TeX failed
  503 {"error": "busy"}                     too many concurrent compiles
  504 {"error": "timeout"}                  killed after COMPILE_TIMEOUT_S
"""

import json
import logging
import os
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

HOST = os.environ.get("COMPILER_HOST", "0.0.0.0")
PORT = int(os.environ.get("COMPILER_PORT", "8080"))
TIMEOUT_S = float(os.environ.get("COMPILE_TIMEOUT_S", "10"))
MAX_CONCURRENT = int(os.environ.get("MAX_CONCURRENT_COMPILES", "2"))
QUEUE_WAIT_S = float(os.environ.get("QUEUE_WAIT_S", "2"))
MAX_TEX_BYTES = int(os.environ.get("MAX_TEX_BYTES", str(1024 * 1024)))
MAX_OUTPUT_BYTES = int(os.environ.get("MAX_OUTPUT_BYTES", str(20 * 1024 * 1024)))
TECTONIC_BIN = os.environ.get("TECTONIC_BIN", "tectonic")
LOG_TAIL_CHARS = 8000

# XeTeX logs "Output written on main.xdv (1 page, 1234 bytes)."
_PAGES_RE = re.compile(r"Output written on \S+ \((\d+) pages?")

logger = logging.getLogger("compiler")
_slots = threading.BoundedSemaphore(MAX_CONCURRENT)


def engine_version() -> str:
    """e.g. "tectonic 0.15.0". The API puts this in the PDF cache key (HLD §6.2, §13.7),
    so upgrading Tectonic can never serve PDFs built by the old engine."""
    try:
        out = subprocess.run(
            [TECTONIC_BIN, "--version"], capture_output=True, text=True, timeout=10, check=True
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    # Tectonic 0.15 prints its banner twice with no newline ("Tectonic 0.15.0Tectonic 0.15.0"),
    # so take the first version number instead of the first line.
    match = re.search(r"\d+\.\d+\.\d+", out)
    return f"tectonic {match.group(0)}" if match else "unknown"


VERSION = engine_version()


class TexError(Exception):
    def __init__(self, log: str) -> None:
        super().__init__("TeX compilation failed")
        self.log = log


class CompileTimeout(Exception):
    pass


def _tail(text: str) -> str:
    return text[-LOG_TAIL_CHARS:]


def _command(workdir: Path, src: Path) -> list[str]:
    cmd = [
        TECTONIC_BIN,
        "--untrusted",
        "--only-cached",
        "--keep-logs",
        "--chatter",
        "minimal",
        "--outdir",
        str(workdir),
        str(src),
    ]
    prlimit = shutil.which("prlimit")
    if prlimit is None:  # local dev outside the container
        return cmd
    # --fsize: no single output file (PDF, log) may exceed MAX_OUTPUT_BYTES.
    # --cpu:   CPU-seconds backstop in case the wall-clock kill ever fails.
    cpu = int(TIMEOUT_S) + 2
    return [prlimit, f"--fsize={MAX_OUTPUT_BYTES}", f"--cpu={cpu}", "--", *cmd]


def compile_tex(tex: str) -> tuple[bytes, int]:
    """Return (pdf_bytes, page_count). Raises TexError or CompileTimeout."""
    with tempfile.TemporaryDirectory(prefix="job-") as tmp:
        workdir = Path(tmp)
        src = workdir / "main.tex"
        src.write_text(tex, encoding="utf-8")

        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": os.environ.get("HOME", "/tmp"),
            "XDG_CACHE_HOME": os.environ.get("XDG_CACHE_HOME", ""),
        }
        proc = subprocess.Popen(
            _command(workdir, src),
            cwd=workdir,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            process_group=0,  # own group, so a timeout kills every child too
        )
        try:
            output, _ = proc.communicate(timeout=TIMEOUT_S)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.communicate()
            raise CompileTimeout from None

        log_path = workdir / "main.log"
        log = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
        console = output.decode("utf-8", errors="replace")
        pdf_path = workdir / "main.pdf"

        if proc.returncode != 0 or not pdf_path.exists():
            raise TexError(_tail(f"{console}\n{log}"))

        match = _PAGES_RE.search(log)
        page_count = int(match.group(1)) if match else 0
        return pdf_path.read_bytes(), page_count


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "resume-compiler"
    sys_version = ""

    def log_message(self, format: str, *args: Any) -> None:
        pass  # replaced by one structured line per request in _log

    def _log(self, status: int, started: float, **fields: Any) -> None:
        record = {
            "path": self.path,
            "status": status,
            "ms": round((time.monotonic() - started) * 1000),
            **fields,
        }
        logger.info(json.dumps(record))

    def _send_json(self, status: HTTPStatus, body: dict[str, Any]) -> None:
        payload = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self) -> None:
        if self.path == "/health":
            self._send_json(HTTPStatus.OK, {"status": "ok", "version": VERSION})
        else:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})

    def do_POST(self) -> None:
        started = time.monotonic()
        if self.path != "/compile":
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
            return

        tex = self._read_tex()
        if tex is None:
            return

        if not _slots.acquire(timeout=QUEUE_WAIT_S):
            self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "busy"})
            self._log(503, started)
            return
        try:
            compile_started = time.monotonic()
            pdf, page_count = compile_tex(tex)
        except CompileTimeout:
            self._send_json(HTTPStatus.GATEWAY_TIMEOUT, {"error": "timeout"})
            self._log(504, started)
            return
        except TexError as exc:
            self._send_json(HTTPStatus.UNPROCESSABLE_ENTITY, {"error": "tex_error", "log": exc.log})
            self._log(422, started)
            return
        finally:
            _slots.release()

        compile_ms = round((time.monotonic() - compile_started) * 1000)
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/pdf")
        self.send_header("Content-Length", str(len(pdf)))
        self.send_header("X-Page-Count", str(page_count))
        self.send_header("X-Compile-Ms", str(compile_ms))
        self.end_headers()
        self.wfile.write(pdf)
        self._log(200, started, page_count=page_count, compile_ms=compile_ms, bytes=len(pdf))

    def _read_tex(self) -> str | None:
        """Parse and validate the body. Sends the error response and returns None on failure."""
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            self._send_json(HTTPStatus.LENGTH_REQUIRED, {"error": "content_length_required"})
            return None
        if length > MAX_TEX_BYTES:
            self.close_connection = True  # do not read a huge body we will not use
            self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "too_large"})
            return None
        try:
            body = json.loads(self.rfile.read(length))
        except (ValueError, UnicodeDecodeError):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid_json"})
            return None
        tex = body.get("tex") if isinstance(body, dict) else None
        if not isinstance(tex, str) or not tex.strip():
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "tex_required"})
            return None
        return tex


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    server.daemon_threads = True

    # Docker sends SIGTERM on stop; shut down cleanly instead of waiting to be killed.
    signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=server.shutdown).start())
    logger.info(
        json.dumps(
            {
                "event": "listening",
                "port": PORT,
                "max_concurrent": MAX_CONCURRENT,
                "version": VERSION,
            }
        )
    )
    server.serve_forever()
    server.server_close()


if __name__ == "__main__":
    main()
