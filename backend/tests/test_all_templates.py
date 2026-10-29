"""Every registered template renders both fixtures safely (T4.3). New templates are picked
up automatically, so adding one without passing these checks fails CI."""

import json
from pathlib import Path
from typing import Any

import pytest

from app.domain.latex_escape import latex_escape
from app.domain.resume_schema import ResumeData
from app.services.render_service import RenderService
from app.services.template_registry import TemplateRegistry

FIXTURES_DIR = Path(__file__).parent / "fixtures"
REGISTRY = TemplateRegistry()
TEMPLATES = [t.id for t in REGISTRY.list()]
ATS_SAFE = [t.id for t in REGISTRY.list() if t.ats == "safe"]


def load(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES_DIR / f"{name}.json").read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def render(template_id: str, raw: dict[str, Any]) -> str:
    return RenderService(REGISTRY).render_tex(template_id, ResumeData.model_validate(raw))


def test_there_are_three_templates_and_one_is_not_optimised() -> None:
    assert set(TEMPLATES) == {"jake_ats", "modern_ats", "campus_classic"}
    assert REGISTRY.get("campus_classic").ats == "not_optimised"


@pytest.mark.parametrize("fixture", ["lalit", "nasty"])
@pytest.mark.parametrize("template_id", TEMPLATES)
def test_renders_a_complete_document(template_id: str, fixture: str) -> None:
    raw = load(fixture)
    tex = render(template_id, raw)

    assert r"\documentclass[a4paper" in tex
    assert tex.rstrip().endswith(r"\end{document}")
    assert tex.count(r"\end{document}") == 1
    assert latex_escape(raw["basics"]["name"]) in tex
    for token in ("(((", ")))", "((*", "*))", "((#", "#))"):
        assert token not in tex
    # ATS keyword matching breaks on fi/ff ligatures (docs/decisions/001-tex-engine.md).
    assert "Ligatures={TeX,NoCommon}" in tex


@pytest.mark.parametrize("template_id", TEMPLATES)
def test_every_bullet_is_escaped(template_id: str) -> None:
    raw = load("nasty")
    tex = render(template_id, raw)
    for item in raw["projects"]:
        for bullet in item["bullets"]:
            assert latex_escape(bullet["text"]) in tex


@pytest.mark.parametrize(
    "attack",
    [r"\write18{rm -rf /}", r"\input{/etc/passwd}", "}\\end{document}", "% rest is a comment"],
)
@pytest.mark.parametrize("template_id", TEMPLATES)
def test_injection_attempts_are_neutralised(template_id: str, attack: str) -> None:
    raw = load("lalit")
    raw["basics"]["name"] = attack
    raw["projects"][0]["bullets"][0]["text"] = attack
    raw["skills"][0]["items"] = [attack]
    tex = render(template_id, raw)

    assert attack not in tex.replace(latex_escape(attack), "")
    assert tex.count(r"\end{document}") == 1


@pytest.mark.parametrize("template_id", TEMPLATES)
def test_layout_order_and_hiding_are_respected(template_id: str) -> None:
    raw = load("lalit")
    raw["layout"] = {"order": ["projects", "education"], "hidden": ["interests"]}
    tex = render(template_id, raw)

    projects = tex.index("Projects}")
    education = max(tex.find("Education}"), tex.find("Academic Details}"))
    assert 0 <= projects < education
    assert "Interest}" not in tex
    assert "Machine Learning, Distributed Systems" not in tex


@pytest.mark.parametrize("template_id", ATS_SAFE)
def test_ats_safe_templates_use_standard_headings_and_no_tables(template_id: str) -> None:
    tex = render(template_id, load("lalit"))
    for heading in ("Education", "Experience", "Projects", "Technical Skills"):
        assert rf"\section{{{heading}}}" in tex
    if template_id != "jake_ats":  # jake_ats aligns dates with tabular*, verified in T1.7
        assert r"\begin{tabular" not in tex
