"""Integration and attack tests for the compiler service (T1.6).

Runs against a live, sandboxed compiler container:
  docker compose --profile test run --rm compiler-test

Stdlib only (unittest + urllib) so it runs inside the compiler image itself.
"""

import json
import os
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

BASE_URL = os.environ.get("COMPILER_URL", "http://127.0.0.1:8080")
WARMUP_DIR = Path(os.environ.get("WARMUP_DIR", "/opt/warmup"))
TIMEOUT_S = float(os.environ.get("COMPILE_TIMEOUT_S", "10"))

# Only packages the templates use are cached, so attack documents use the same class options.
DOC = r"\documentclass[11pt]{article}\begin{document}%s\end{document}"
# A document that is 2 pages if `cond` is true and 1 page otherwise. The page count is
# the side channel the tests use to see what TeX could do inside the sandbox.
PROBE = r"%s{a\newpage b}{a}"

SECRET_ENV_NAMES = ("GEMINI_API_KEY", "GITHUB_TOKEN", "DATABASE_URL", "POSTGRES_PASSWORD")


def request(
    path: str, body: bytes | None = None, timeout: float = 30
) -> tuple[int, dict[str, str], bytes]:
    req = urllib.request.Request(
        BASE_URL + path,
        data=body,
        headers={"Content-Type": "application/json"} if body is not None else {},
        method="POST" if body is not None else "GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as err:
        return err.code, dict(err.headers), err.read()


def compile_tex(tex: str) -> tuple[int, dict[str, str], bytes]:
    return request("/compile", json.dumps({"tex": tex}).encode())


def pages(headers: dict[str, str]) -> int:
    return int(headers["X-Page-Count"])


class CompileTests(unittest.TestCase):
    def assert_healthy(self) -> None:
        status, _, body = request("/health")
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertEqual(payload["status"], "ok")
        # The API uses this in the PDF cache key, so it must name the real engine version.
        self.assertRegex(payload["version"], r"^tectonic \d+\.\d+\.\d+$")

    def test_health(self) -> None:
        self.assert_healthy()

    def test_compiles_lalit_resume(self) -> None:
        tex = (WARMUP_DIR / "jake_ats__lalit.tex").read_text(encoding="utf-8")
        status, headers, body = compile_tex(tex)

        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "application/pdf")
        self.assertTrue(body.startswith(b"%PDF-"))
        self.assertEqual(pages(headers), 1)
        self.assertLess(int(headers["X-Compile-Ms"]), 3000, "HLD §2: < 3 s per compile")

    def test_compiles_nasty_resume(self) -> None:
        tex = (WARMUP_DIR / "jake_ats__nasty.tex").read_text(encoding="utf-8")
        status, headers, _ = compile_tex(tex)

        self.assertEqual(status, 200)
        self.assertGreaterEqual(pages(headers), 1)

    def test_tex_error_returns_422_with_log(self) -> None:
        status, _, body = compile_tex(DOC % r"\thisMacroDoesNotExist")

        self.assertEqual(status, 422)
        payload = json.loads(body)
        self.assertEqual(payload["error"], "tex_error")
        self.assertIn("Undefined control sequence", payload["log"])


class AttackTests(unittest.TestCase):
    def assert_healthy(self) -> None:
        status, _, _ = request("/health")
        self.assertEqual(status, 200, "service must survive the attack")

    def test_shell_escape_is_disabled(self) -> None:
        tex = DOC % (r"\immediate\write18{touch pwned.txt}" + PROBE % r"\IfFileExists{pwned.txt}")
        status, headers, _ = compile_tex(tex)

        self.assertEqual(status, 200)
        self.assertEqual(pages(headers), 1, "\\write18 ran a shell command")

    def test_file_reads_cannot_reach_secrets(self) -> None:
        # Tectonic --untrusted does NOT block reading absolute paths. What keeps this
        # safe is that the container holds no secrets (HLD §8): prove the environment
        # it can read is clean.
        status, _, body = compile_tex(DOC % r"\input{/proc/1/environ}")

        self.assertIn(status, (200, 422))
        text = body.decode("utf-8", errors="replace")
        for name in SECRET_ENV_NAMES:
            self.assertNotIn(name, text)
        self.assert_healthy()

    def test_input_etc_passwd_fails_safely(self) -> None:
        status, _, body = compile_tex(DOC % r"\input{/etc/passwd}")

        # Known residual risk: the read succeeds (the '_' in passwd lines then breaks
        # TeX), but it is the image's own /etc/passwd. The container FS is the boundary.
        self.assertEqual(status, 422)
        self.assertIn("accessing absolute path `/etc/passwd`", json.loads(body)["log"])
        self.assert_healthy()

    def test_infinite_loop_is_killed_at_timeout(self) -> None:
        started = time.monotonic()
        status, _, body = compile_tex(r"\def\x{\x}\x")
        elapsed = time.monotonic() - started

        self.assertEqual(status, 504)
        self.assertEqual(json.loads(body), {"error": "timeout"})
        self.assertGreaterEqual(elapsed, TIMEOUT_S - 0.5)
        self.assertLess(elapsed, TIMEOUT_S + 3)
        self.assert_healthy()
        # The killed job left nothing behind that breaks the next one.
        self.assertEqual(compile_tex(DOC % "after")[0], 200)

    def test_memory_bomb_fails_safely(self) -> None:
        tex = DOC % (
            r"\toks0{aaaaaaaaaa}"
            r"\loop\toks0\expandafter{\the\toks0\the\toks0}\iftrue\repeat"
        )
        status, _, _ = compile_tex(tex)

        self.assertIn(status, (422, 504))
        self.assert_healthy()

    def test_page_bomb_is_stopped(self) -> None:
        tex = DOC % (r"\count1=0 \loop\null\newpage\advance\count1 1 \ifnum\count1<200000 \repeat")
        status, _, _ = compile_tex(tex)

        self.assertIn(status, (422, 504))
        self.assert_healthy()

    def test_concurrency_limit_returns_503(self) -> None:
        # MAX_CONCURRENT_COMPILES=2: two loops run until the timeout, the others give up
        # after QUEUE_WAIT_S instead of piling up.
        statuses: list[int] = []
        lock = threading.Lock()

        def run() -> None:
            status = compile_tex(r"\def\x{\x}\x")[0]
            with lock:
                statuses.append(status)

        threads = [threading.Thread(target=run) for _ in range(4)]
        for t in threads:
            t.start()
            time.sleep(0.1)
        for t in threads:
            t.join()

        self.assertEqual(sorted(statuses), [503, 503, 504, 504])
        self.assert_healthy()


class BadRequestTests(unittest.TestCase):
    def test_invalid_json(self) -> None:
        status, _, body = request("/compile", b"not json")
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(body)["error"], "invalid_json")

    def test_missing_tex(self) -> None:
        status, _, body = request("/compile", json.dumps({"latex": "x"}).encode())
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(body)["error"], "tex_required")

    def test_body_too_large(self) -> None:
        big = json.dumps({"tex": "a" * (1024 * 1024 + 1)}).encode()
        try:
            status, _, _ = request("/compile", big)
        except (ConnectionError, urllib.error.URLError):
            # The server may close before reading the whole body; the client then sees
            # a reset instead of the 413. Either way the body was refused.
            return
        self.assertEqual(status, 413)

    def test_unknown_path(self) -> None:
        self.assertEqual(request("/nope")[0], 404)
        self.assertEqual(request("/nope", b"{}")[0], 404)


if __name__ == "__main__":
    unittest.main()
