import json
from pathlib import Path
from typing import Any

import pytest

from app.adapters.compiler_client import TexCompileError
from app.adapters.pdf_cache import PdfCache
from app.domain.overflow import longest_bullets
from app.domain.resume_schema import ResumeData
from app.services.compile_service import CompileService
from app.services.render_service import RenderService
from app.services.template_registry import TemplateRegistry
from tests.fakes import FakeCompiler

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def lalit(**changes: Any) -> ResumeData:
    raw = json.loads((FIXTURES_DIR / "lalit.json").read_text(encoding="utf-8"))
    raw.update(changes)
    return ResumeData.model_validate(raw)


@pytest.fixture
def compiler() -> FakeCompiler:
    return FakeCompiler()


@pytest.fixture
def service(tmp_path: Path, compiler: FakeCompiler) -> CompileService:
    return CompileService(RenderService(TemplateRegistry()), PdfCache(tmp_path), compiler)


async def test_first_compile_misses_second_hits(
    service: CompileService, compiler: FakeCompiler
) -> None:
    first = await service.compile("jake_ats", lalit())
    second = await service.compile("jake_ats", lalit())

    assert first.cached is False
    assert second.cached is True
    assert first.pdf_id == second.pdf_id
    assert first.page_count == second.page_count == 1
    assert len(compiler.compiled) == 1  # the hit never called the compiler
    assert first.longest_bullets is None


async def test_changed_data_is_a_new_pdf(service: CompileService, compiler: FakeCompiler) -> None:
    first = await service.compile("jake_ats", lalit())
    changed = await service.compile("jake_ats", lalit(interests=["Robotics"]))

    assert changed.pdf_id != first.pdf_id
    assert changed.cached is False
    assert len(compiler.compiled) == 2


async def test_compiler_version_is_part_of_the_key(tmp_path: Path) -> None:
    cache = PdfCache(tmp_path)
    renderer = RenderService(TemplateRegistry())
    old = await CompileService(renderer, cache, FakeCompiler(version="tectonic 0.15.0")).compile(
        "jake_ats", lalit()
    )
    new = await CompileService(renderer, cache, FakeCompiler(version="tectonic 0.16.0")).compile(
        "jake_ats", lalit()
    )

    assert new.pdf_id != old.pdf_id
    assert new.cached is False


async def test_page_count_comes_from_the_pdf(tmp_path: Path) -> None:
    service = CompileService(
        RenderService(TemplateRegistry()), PdfCache(tmp_path), FakeCompiler(pages=2)
    )

    outcome = await service.compile("jake_ats", lalit())

    assert outcome.page_count == 2
    # Overflowing resumes carry the three longest visible bullets (HLD §7.4).
    assert outcome.longest_bullets == longest_bullets(lalit())
    assert outcome.longest_bullets is not None
    assert len(outcome.longest_bullets) == 3


async def test_tex_errors_are_not_cached(service: CompileService, compiler: FakeCompiler) -> None:
    compiler.error = TexCompileError("! bad")
    with pytest.raises(TexCompileError):
        await service.compile("jake_ats", lalit())

    compiler.error = None
    outcome = await service.compile("jake_ats", lalit())
    assert outcome.cached is False


def test_longest_bullets_skip_hidden_bullets_and_sections() -> None:
    data = lalit()
    top = [b.id for b in longest_bullets(data)]
    assert len(top) == 3

    raw = data.model_dump(mode="json")
    raw["projects"][0]["bullets"][0]["hidden"] = True
    raw["layout"]["hidden"] = ["internships"]
    filtered = longest_bullets(ResumeData.model_validate(raw))

    ids = {b.id for b in filtered}
    assert "b_prj_1" not in ids
    assert not ids & {"b_int_1", "b_int_2"}
    assert all(b.length == len(b.text) for b in filtered)
    assert [b.length for b in filtered] == sorted((b.length for b in filtered), reverse=True)
