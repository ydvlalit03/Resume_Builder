"""Local ATS parse check for every ATS-safe template (T4.4).

Compiles lalit.json with each template through the real compiler, extracts the text the
way a parser would (pdftotext), and checks that every section heading, contact field and
bullet comes out intact and in order, with no ligature code points. It does not replace
real ATS checkers (record those in docs/ats-results.md); it catches regressions early.

    docker compose --profile dev up -d compiler-proxy
    uv run python -m scripts.ats_check
"""

import asyncio
import json
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

import httpx2

from app.adapters.compiler_client import HttpCompilerClient
from app.config import get_settings
from app.domain.formatting import display_url
from app.domain.resume_schema import ResumeData
from app.services.render_service import RenderService
from app.services.template_registry import TemplateRegistry

BACKEND_DIR = Path(__file__).resolve().parent.parent
FIXTURE = BACKEND_DIR / "tests" / "fixtures" / "lalit.json"
HEADINGS = ["EDUCATION", "EXPERIENCE", "PROJECTS", "TECHNICAL SKILLS"]
LIGATURES = "ﬀﬁﬂﬃﬄ"


@dataclass
class Report:
    template_id: str
    pages: int = 0
    found: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.missing and not self.problems


def extract_text(pdf: bytes) -> str:
    if shutil.which("pdftotext") is None:
        sys.exit("pdftotext not found (brew install poppler / apt install poppler-utils)")
    out = subprocess.run(["pdftotext", "-", "-"], input=pdf, capture_output=True, check=True).stdout
    return out.decode("utf-8")


def expected_fields(data: ResumeData) -> list[str]:
    b = data.basics
    fields = [b.name, b.email, b.phone, b.location]
    fields += [display_url(link.url) for link in b.links]
    for job in data.internships:
        fields += [job.role, job.company, *(x.text for x in job.bullets if not x.hidden)]
    for prj in data.projects:
        fields += [prj.title, *(x.text for x in prj.bullets if not x.hidden)]
    for edu in data.education:
        fields += [edu.institution, edu.degree]
    for skill in data.skills:
        fields += skill.items
    return fields


def check(template_id: str, text: str, data: ResumeData, pages: int) -> Report:
    report = Report(template_id, pages)
    flat = " ".join(text.split())
    upper = flat.upper()
    for fld in expected_fields(data):
        (report.found if " ".join(fld.split()) in flat else report.missing).append(fld)
    positions = [upper.find(h) for h in HEADINGS]
    for heading, pos in zip(HEADINGS, positions, strict=True):
        if pos == -1:
            report.missing.append(f"heading {heading}")
    present = [p for p in positions if p != -1]
    if present != sorted(present):
        report.problems.append("section headings extracted out of order")
    if any(ch in text for ch in LIGATURES):
        report.problems.append("ligature code points in the text")
    if pages != 1:
        report.problems.append(f"{pages} pages")
    return report


async def main() -> int:
    settings = get_settings()
    registry = TemplateRegistry()
    renderer = RenderService(registry)
    data = ResumeData.model_validate(json.loads(FIXTURE.read_text(encoding="utf-8")))
    reports = []
    async with httpx2.AsyncClient(base_url=settings.compiler_url, timeout=30) as http:
        compiler = HttpCompilerClient(http)
        for meta in registry.list():
            if meta.ats != "safe":
                continue
            pdf = await compiler.compile(renderer.render_tex(meta.id, data))
            import io

            from pypdf import PdfReader

            pages = len(PdfReader(io.BytesIO(pdf)).pages)
            reports.append(check(meta.id, extract_text(pdf), data, pages))

    for r in reports:
        status = "PASS" if r.ok else "FAIL"
        print(
            f"{status}  {r.template_id} {meta_version(registry, r.template_id)}: "
            f"{len(r.found)}/{len(r.found) + len(r.missing)} fields, {r.pages} page(s)"
        )
        for m in r.missing:
            print(f"      missing: {m}")
        for p in r.problems:
            print(f"      problem: {p}")
    return 0 if all(r.ok for r in reports) else 1


def meta_version(registry: TemplateRegistry, template_id: str) -> str:
    return registry.get(template_id).version


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
