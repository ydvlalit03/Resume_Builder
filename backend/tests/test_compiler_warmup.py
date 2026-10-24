"""The compiler image pre-downloads TeX packages by compiling compiler/warmup/*.tex.

If a template changes but the warmup files do not, the image may lack a package and
fail at runtime (it has no network). This test catches that in CI.
"""

from scripts.render_warmup import WARMUP_DIR, render_warmup_files


def test_warmup_files_match_current_templates() -> None:
    expected = render_warmup_files()
    actual = {
        p.name: p.read_text(encoding="utf-8").replace("\r\n", "\n")
        for p in WARMUP_DIR.glob("*.tex")
    }

    assert set(actual) == set(expected), "run: uv run python -m scripts.render_warmup"
    for name, tex in expected.items():
        assert actual[name] == tex, f"{name} is stale, run: uv run python -m scripts.render_warmup"
