"""Run the AI bullet pipeline over the eval set and report what went wrong (T3.9).

Judging prompts by vibes does not work: rerun this after every prompt or model change and
compare the numbers. It uses the real model and the real fact checker, but writes nothing
to the database. Each run is saved to var/evals/ for comparison.

    GITHUB_TOKEN=$(gh auth token) uv run python -m scripts.eval_bullets
    uv run python -m scripts.eval_bullets --only nifty-iv-surface --show
    uv run python -m scripts.eval_bullets --dry-run     # check the cases, no model calls

Needs GROQ_API_KEY in backend/.env. The github cases make ~7 GitHub requests each, so
set GITHUB_TOKEN: without it the 60 requests/hour limit runs out after about 8 cases.
"""

import argparse
import asyncio
import json
import time
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx2
import yaml
from pydantic import TypeAdapter

from app.adapters.db.models import AIGeneration, Resume
from app.adapters.db.repo import AIRepository
from app.adapters.github_client import GitHubClient, GitHubError
from app.adapters.llm_client import GROQ_BASE_URL, LLMError
from app.config import get_settings
from app.domain.ai_inputs import BulletInput, GitHubInput
from app.main import build_github_http, build_llm_client
from app.services.ai_service import BULLETS_PROMPT, AIService
from app.services.template_registry import TemplateRegistry

BACKEND_DIR = Path(__file__).resolve().parent.parent
CASES_PATH = BACKEND_DIR / "evals" / "bullets" / "cases.yaml"
RUNS_DIR = BACKEND_DIR / "var" / "evals"
TEMPLATE_ID = "jake_ats"


class MemoryAIRepository(AIRepository):
    """Keeps generations in memory: eval runs must not touch the database or the cap."""

    def __init__(self) -> None:
        self.generations: list[AIGeneration] = []

    async def create_generation(self, **fields: Any) -> AIGeneration:
        generation = AIGeneration(id=uuid.uuid4(), **fields)
        self.generations.append(generation)
        return generation

    async def calls_since(self, since: datetime) -> int:
        return 0


@dataclass
class CaseResult:
    id: str
    ok: bool
    error: str | None = None
    bullets: list[str] = field(default_factory=list)
    attempts: int = 0
    latency_ms: int = 0
    tokens: int = 0
    retry_reasons: list[str] = field(default_factory=list)
    number_fixes: int = 0
    tech_fixes: list[str] = field(default_factory=list)
    warnings: Counter[str] = field(default_factory=Counter)
    placeholders: int = 0


def load_cases(only: str | None) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = yaml.safe_load(CASES_PATH.read_text(encoding="utf-8"))["cases"]
    ids = [c["id"] for c in cases]
    duplicates = {i for i in ids if ids.count(i) > 1}
    if duplicates:
        raise SystemExit(f"duplicate case ids in {CASES_PATH.name}: {sorted(duplicates)}")
    return [c for c in cases if only is None or c["id"] == only]


def resume_for(case: dict[str, Any]) -> Resume:
    data = {
        "basics": {"name": "Eval", "email": "eval@example.com", "phone": "0", "location": "-"},
        "projects": [{"id": "p1", "title": case["title"]}],
    }
    return Resume(id=uuid.uuid4(), template_id=TEMPLATE_ID, data=data)


async def run_case(
    service: AIService, repo: MemoryAIRepository, case: dict[str, Any], spec: BulletInput
) -> CaseResult:
    try:
        generation = await service.generate_bullets(resume_for(case), "p1", spec)
    except (LLMError, GitHubError) as exc:
        return CaseResult(case["id"], ok=False, error=f"{type(exc).__name__}: {exc}")
    row = repo.generations[-1]
    result = CaseResult(
        case["id"],
        ok=True,
        bullets=[b.text for b in generation.bullets],
        attempts=row.attempts,
        latency_ms=row.latency_ms,
        tokens=row.tokens_in + row.tokens_out,
        retry_reasons=list(row.factcheck.get("retry_reasons", [])),
    )
    for bullet in generation.bullets:
        result.number_fixes += sum(v.kind == "number" for v in bullet.violations_fixed)
        result.tech_fixes += [v.term for v in bullet.violations_fixed if v.kind == "tech"]
        result.warnings.update(bullet.warnings)
        result.placeholders += len(bullet.placeholders)
    return result


def report(results: list[CaseResult], model: str, show: bool) -> dict[str, Any]:
    ok = [r for r in results if r.ok]
    bullets = sum(len(r.bullets) for r in ok)
    print(f"\n{'case':<44} {'try':>3} {'ms':>6} {'num':>4} {'tech':>4} {'long':>4} {'verb':>4}")
    for r in results:
        if not r.ok:
            print(f"{r.id[:44]:<44}  FAILED  {r.error}")
            continue
        print(
            f"{r.id[:44]:<44} {r.attempts:>3} {r.latency_ms:>6} {r.number_fixes:>4} "
            f"{len(r.tech_fixes):>4} {r.warnings['too_long']:>4} {r.warnings['weak_verb']:>4}"
        )
        if show:
            for b in r.bullets:
                print(f"    - {b}")
            for reason in r.retry_reasons:
                print(f"    ! {reason}")
            if r.tech_fixes:
                print(f"    removed: {', '.join(r.tech_fixes)}")

    def share(n: int) -> float:
        return round(n / bullets, 3) if bullets else 0.0

    summary = {
        "model": model,
        "prompt_version": BULLETS_PROMPT,
        "cases": len(results),
        "failed": len(results) - len(ok),
        "bullets": bullets,
        "reprompt_rate": round(sum(r.attempts > 1 for r in ok) / len(ok), 3) if ok else 0.0,
        "bullets_with_number_fix": share(sum(r.number_fixes for r in ok)),
        "tech_terms_removed": share(sum(len(r.tech_fixes) for r in ok)),
        "too_long_after_retry": share(sum(r.warnings["too_long"] for r in ok)),
        "weak_verb_after_retry": share(sum(r.warnings["weak_verb"] for r in ok)),
        "placeholders_per_bullet": share(sum(r.placeholders for r in ok)),
        "avg_latency_ms": round(sum(r.latency_ms for r in ok) / len(ok)) if ok else None,
        "total_tokens": sum(r.tokens for r in ok),
    }
    print("\nsummary (rates are per bullet; lower is better except placeholders):")
    for key, value in summary.items():
        print(f"  {key:<26} {value}")
    return summary


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only", help="run one case by id")
    parser.add_argument("--show", action="store_true", help="print the bullets and reasons")
    parser.add_argument("--dry-run", action="store_true", help="validate cases, no model calls")
    parser.add_argument(
        "--delay",
        type=float,
        default=20.0,
        help="seconds between cases; Groq's free tier allows ~8K tokens/min for gpt-oss-120b",
    )
    args = parser.parse_args()

    cases = load_cases(args.only)
    if not cases:
        raise SystemExit(f"no case with id {args.only!r}")
    adapter: TypeAdapter[BulletInput] = TypeAdapter(BulletInput)
    specs = [adapter.validate_python(c["input"]) for c in cases]

    settings = get_settings()
    async with (
        httpx2.AsyncClient(base_url=GROQ_BASE_URL, timeout=settings.llm_timeout_s) as llm_http,
        build_github_http(settings) as github_http,
    ):
        github = GitHubClient(github_http)
        if args.dry_run:
            for case, spec in zip(cases, specs, strict=True):
                size = "-"
                if isinstance(spec, GitHubInput):
                    size = f"{len((await github.fetch_context(spec.url)).as_text())} chars"
                print(f"ok  {case['id']:<44} {spec.type:<7} {size}")
            return

        llm = build_llm_client(settings, llm_http)
        repo = MemoryAIRepository()
        service = AIService(llm, repo, TemplateRegistry(), github, daily_cap=10**9)
        results: list[CaseResult] = []
        for i, (case, spec) in enumerate(zip(cases, specs, strict=True)):
            if i and args.delay:
                await asyncio.sleep(args.delay)
            print(f"[{i + 1}/{len(cases)}] {case['id']}", flush=True)
            results.append(await run_case(service, repo, case, spec))

    summary = report(results, llm.model, args.show)
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out = RUNS_DIR / f"bullets_{stamp}_{BULLETS_PROMPT}.json"
    out.write_text(
        json.dumps(
            {
                "summary": summary,
                "cases": [{**r.__dict__, "warnings": dict(r.warnings)} for r in results],
                "started": time.strftime("%Y-%m-%d %H:%M:%S"),
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print(f"\nsaved {out.relative_to(BACKEND_DIR)}")


if __name__ == "__main__":
    asyncio.run(main())
