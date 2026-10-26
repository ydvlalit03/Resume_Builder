"""The frontend's API types are generated from web/openapi.json (HLD §9).

If a route or model changes but the spec file does not, the frontend compiles against an
old contract and breaks in the browser instead of in the build. This test catches that.
"""

from scripts.export_openapi import OPENAPI_PATH, render_openapi


def test_openapi_file_matches_current_api() -> None:
    actual = OPENAPI_PATH.read_text(encoding="utf-8").replace("\r\n", "\n")
    assert actual == render_openapi(), "stale, run: uv run python -m scripts.export_openapi"
