"""AI bullets (HLD §7.3): prompt -> model -> validate -> fact check -> store -> proposals.

The AI never writes to a resume. It returns proposals; the frontend saves the ones the
user accepts through the normal `PUT /resumes/{id}/data` (one write path, HLD §6.3).
"""

import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

import structlog

from app.adapters.db.models import Resume
from app.adapters.db.repo import AIRepository
from app.adapters.github_client import GitHubClient
from app.adapters.llm_client import LLMBadOutputError, LLMClient, LLMResult
from app.domain.ai_inputs import BulletInput, GitHubInput
from app.domain.bullet_rules import (
    PROBLEM_TOO_LONG,
    PROBLEM_WEAK_VERB,
    bullet_problems,
    clean_bullet,
)
from app.domain.fact_check import Violation, check, placeholder_spans
from app.domain.resume_items import ResumeItem, find_item
from app.domain.resume_schema import ResumeData
from app.services.prompts import Prompt, load_prompt
from app.services.template_registry import TemplateRegistry

log = structlog.get_logger()

BULLETS_PROMPT = "bullets_v1"
BULLET_COUNT = 3

# Extra rule for one bullet; returns a message for the model, or None if the bullet is fine.
ExtraCheck = Callable[[str], str | None]


@dataclass(frozen=True)
class GeneratedBullet:
    text: str
    placeholders: list[tuple[int, int]]
    violations_fixed: list[Violation]
    warnings: list[str]  # rules still broken after the re-prompt: too_long, weak_verb


@dataclass(frozen=True)
class Generation:
    id: uuid.UUID
    bullets: list[GeneratedBullet]


@dataclass
class _Usage:
    """Model calls behind one generation, summed for ai_generations."""

    results: list[LLMResult] = field(default_factory=list)

    @property
    def model(self) -> str:
        return self.results[-1].model if self.results else "none"

    def totals(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "attempts": len(self.results),
            "latency_ms": sum(r.latency_ms for r in self.results),
            "tokens_in": sum(r.tokens_in for r in self.results),
            "tokens_out": sum(r.tokens_out for r in self.results),
        }


@dataclass(frozen=True)
class _Checked:
    bullets: list[GeneratedBullet]
    raw_outputs: list[dict[str, Any]]
    retry_reasons: list[str]


def bullets_schema(count: int) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "bullets": {
                "type": "array",
                "items": {"type": "string"},
                "minItems": count,
                "maxItems": count,
            }
        },
        "required": ["bullets"],
    }


class AIService:
    def __init__(
        self,
        llm: LLMClient,
        repo: AIRepository,
        registry: TemplateRegistry,
        github: GitHubClient,
    ) -> None:
        self._llm = llm
        self._repo = repo
        self._registry = registry
        self._github = github

    async def generate_bullets(self, resume: Resume, item_id: str, spec: BulletInput) -> Generation:
        data = ResumeData.model_validate(resume.data)
        item = find_item(data, item_id)
        facts, facts_label, input_extra = await self._facts(spec)
        max_chars = self._registry.get(resume.template_id).max_bullet_chars
        prompt = load_prompt(BULLETS_PROMPT)
        user = prompt.render(
            "user",
            count=BULLET_COUNT,
            item=item,
            facts=facts,
            facts_label=facts_label,
            max_chars=max_chars,
        )

        usage = _Usage()
        result = await self._generate_checked(
            prompt,
            user,
            usage,
            count=BULLET_COUNT,
            source=_source(item, facts),
            max_chars=max_chars,
        )
        generation = await self._repo.create_generation(
            resume_id=resume.id,
            kind="bullets",
            input_type=spec.type,
            input={"item_id": item_id, "item": asdict(item), **spec.model_dump(), **input_extra},
            output={"attempts": result.raw_outputs, "bullets": [b.text for b in result.bullets]},
            factcheck=_factcheck_record(result),
            prompt_version=prompt.version,
            **usage.totals(),
        )
        log.info(
            "ai_bullets_generated",
            generation_id=str(generation.id),
            input_type=spec.type,
            violations=sum(len(b.violations_fixed) for b in result.bullets),
            **usage.totals(),
        )
        return Generation(generation.id, result.bullets)

    async def _facts(self, spec: BulletInput) -> tuple[str, str, dict[str, Any]]:
        """(facts for the model and the fact checker, how to label them, extra to store)."""
        if isinstance(spec, GitHubInput):
            context = await self._github.fetch_context(spec.url)
            facts = context.as_text()
            if spec.notes:
                facts += f"\n\nThe user adds: {spec.notes}"
            extra = {
                "repo": f"{context.owner}/{context.repo}",
                "head_sha": context.head_sha,
                "context": facts,
            }
            return facts, "What the user's GitHub repository shows", extra
        return spec.facts(), "What the user told us", {}

    async def _generate_checked(
        self,
        prompt: Prompt,
        user: str,
        usage: _Usage,
        *,
        count: int,
        source: str,
        max_chars: int,
        extra_check: ExtraCheck | None = None,
    ) -> _Checked:
        """Ask the model, check the answer, and re-prompt once with the problems (HLD §7.3).

        Numbers are fixed without a re-prompt ([X%] is a fine answer). Unknown tech, wrong
        count, length and weak verbs get one re-prompt; whatever is still wrong after it is
        fixed by removing the term, or returned with a warning.
        """
        schema = bullets_schema(count)
        raw_outputs: list[dict[str, Any]] = []
        retry_reasons: list[str] = []
        message = user
        bullets: list[str] = []
        for attempt in (1, 2):
            try:
                result = await self._llm.generate_json(message, schema, system=prompt.system)
            except LLMBadOutputError:
                if attempt == 2:
                    raise
                retry_reasons = ["the previous answer was not valid JSON"]
                continue
            usage.results.append(result)
            raw_outputs.append(result.data)
            bullets = _parse_bullets(result.data)
            problems = _problems(bullets, count, source, max_chars, extra_check)
            if not problems or attempt == 2:
                break
            retry_reasons = problems
            message = (
                user
                + "\n\n"
                + prompt.render("retry", previous=bullets, problems=problems, count=count)
            )

        if len(bullets) < count:
            raise LLMBadOutputError(f"model returned {len(bullets)} bullets, expected {count}")
        fixed, report = check(bullets[:count], source)
        checked = [
            GeneratedBullet(
                text=text,
                placeholders=placeholder_spans(text),
                violations_fixed=violations,
                warnings=bullet_problems(text, max_chars),
            )
            for text, violations in zip(fixed, report, strict=True)
        ]
        return _Checked(checked, raw_outputs, retry_reasons)


def _source(item: ResumeItem, facts: str) -> str:
    """Everything the user told us. Bullets may only use numbers and tech found in here."""
    return "\n".join([item.header, *item.existing, facts])


def _parse_bullets(data: dict[str, Any]) -> list[str]:
    raw = data.get("bullets")
    if not isinstance(raw, list) or not all(isinstance(b, str) for b in raw):
        raise LLMBadOutputError("model answer has no 'bullets' list of strings")
    return [text for b in raw if (text := clean_bullet(b))]


def _problems(
    bullets: list[str],
    count: int,
    source: str,
    max_chars: int,
    extra_check: ExtraCheck | None,
) -> list[str]:
    """Rule breaks, phrased as instructions the model can act on in the re-prompt."""
    problems: list[str] = []
    if len(bullets) != count:
        problems.append(f"You gave {len(bullets)} bullets; give exactly {count}.")
    _, report = check(bullets, source, remove_tech=False)
    for i, (bullet, violations) in enumerate(zip(bullets, report, strict=True), start=1):
        for problem in bullet_problems(bullet, max_chars):
            if problem == PROBLEM_TOO_LONG:
                problems.append(
                    f"Bullet {i} is {len(bullet)} characters; the limit is {max_chars}."
                )
            elif problem == PROBLEM_WEAK_VERB:
                problems.append(f"Bullet {i} must start with a strong past-tense action verb.")
        for v in violations:
            if v.kind == "tech":
                problems.append(
                    f'Bullet {i} mentions "{v.term}", which the user never mentioned. '
                    f'Do not mention "{v.term}".'
                )
        if extra_check and (message := extra_check(bullet)):
            problems.append(f"Bullet {i}: {message}")
    return problems


def _factcheck_record(result: _Checked) -> dict[str, Any]:
    return {
        "retry_reasons": result.retry_reasons,
        "violations": [[asdict(v) for v in b.violations_fixed] for b in result.bullets],
        "warnings": [b.warnings for b in result.bullets],
    }
