"""Write the API's OpenAPI spec to web/openapi.json.

The frontend generates its TypeScript types from this file (`pnpm gen:api` in web/), so
the schema lives in exactly one place: the Pydantic models (HLD §5.1, §9). Building the
spec needs no database or compiler: lifespan hooks never run.

Run after changing any route or model:  uv run python -m scripts.export_openapi
A test (tests/test_openapi_export.py) fails if you forget.
"""

import json
from pathlib import Path
from typing import Any

from app.config import Settings
from app.main import create_app

BACKEND_DIR = Path(__file__).resolve().parent.parent
OPENAPI_PATH = BACKEND_DIR.parent / "web" / "openapi.json"


def build_openapi() -> dict[str, Any]:
    return create_app(Settings(env="test")).openapi()


def render_openapi() -> str:
    # Sorted keys and a trailing newline keep diffs stable and pre-commit happy.
    return json.dumps(build_openapi(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main() -> None:
    OPENAPI_PATH.write_text(render_openapi(), encoding="utf-8", newline="\n")
    print(f"wrote {OPENAPI_PATH}")


if __name__ == "__main__":
    main()
