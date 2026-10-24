"""Render every template with every fixture into compiler/warmup/.

The compiler image compiles these files during `docker build`, so Tectonic downloads
every package and font the templates need. At runtime it has no network (HLD §8).

Run after changing any template:  uv run python -m scripts.render_warmup
A test (tests/test_compiler_warmup.py) fails if you forget.
"""

import json
from pathlib import Path

from app.domain.resume_schema import ResumeData
from app.services.render_service import RenderService
from app.services.template_registry import TemplateRegistry

BACKEND_DIR = Path(__file__).resolve().parent.parent
FIXTURES_DIR = BACKEND_DIR / "tests" / "fixtures"
WARMUP_DIR = BACKEND_DIR.parent / "compiler" / "warmup"
FIXTURES = ("lalit", "nasty")


def render_warmup_files() -> dict[str, str]:
    """{filename: tex} for every (template, fixture) pair."""
    registry = TemplateRegistry()
    renderer = RenderService(registry)
    files: dict[str, str] = {}
    for meta in registry.list():
        for fixture in FIXTURES:
            raw = json.loads((FIXTURES_DIR / f"{fixture}.json").read_text(encoding="utf-8"))
            data = ResumeData.model_validate(raw)
            files[f"{meta.id}__{fixture}.tex"] = renderer.render_tex(meta.id, data)
    return files


def main() -> None:
    WARMUP_DIR.mkdir(parents=True, exist_ok=True)
    expected = render_warmup_files()
    for stale in WARMUP_DIR.glob("*.tex"):
        if stale.name not in expected:
            stale.unlink()
    for name, tex in expected.items():
        (WARMUP_DIR / name).write_text(tex, encoding="utf-8", newline="\n")
        print(f"wrote {WARMUP_DIR / name}")


if __name__ == "__main__":
    main()
