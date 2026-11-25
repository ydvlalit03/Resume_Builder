"""AI bullets (HLD §7.3): prompt -> model -> validate -> fact check -> store -> proposals.

The AI never writes to a resume. It returns proposals; the frontend saves the ones the
user accepts through the normal `PUT /resumes/{id}/data` (one write path, HLD §6.3).
"""

import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import structlog

from app.adapters.db.models import Resume
from app.adapters.db.repo import AIRepository, GenerationNotFoundError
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
from app.domain.resume_items import ResumeItem, find_bullet, find_item
from app.domain.resume_schema import ResumeData
from app.services.prompts import Prompt, load_prompt
from app.services.template_registry import TemplateRegistry

log = structlog.get_logger()

BULLETS_PROMPT = "bullets_v1"
TRANSFORM_PROMPT = "transform_v1"
SHORTEN_PROMPT = "shorten_v1"
BULLET_COUNT = 3

TransformAction = Literal["regenerate", "shorter", "more_technical"]

# Extra rule for the bullet at a 0-based index; returns a message for the model, or None.
ExtraCheck = Callable[[int, str], str | None]


class AIDailyCapError(Exception):
    """The daily model-call budget is used up (T3.7)."""

    def __init__(self, cap: int, retry_after_s: int) -> None:
        super().__init__(f"Daily AI limit of {cap} calls reached. It resets at 00:00 UTC.")
        self.retry_after_s = retry_after_s


async def ensure_under_daily_cap(repo: AIRepository, cap: int) -> None:
    """Raise AIDailyCapError when today's model calls (UTC) reached `cap` (T3.7)."""
    now = datetime.now(UTC)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    used = await repo.calls_since(midnight)
    if used >= cap:
        reset_in = (midnight + timedelta(days=1) - now).total_seconds()
        log.warning("ai_daily_cap_reached", used=used, cap=cap)
        raise AIDailyCapError(cap, max(1, int(reset_in)))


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


@dataclass(frozen=True)
class ShortenedBullet:
    bullet_id: str
    original: str
    proposal: GeneratedBullet


@dataclass(frozen=True)
class Shortening:
    id: uuid.UUID
    bullets: list[ShortenedBullet]  # index in this list = bullet_index for /ai/events
    unchanged: list[str]  # ids the model could not make shorter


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
        daily_cap: int,
    ) -> None:
        self._llm = llm
        self._repo = repo
        self._registry = registry
        self._github = github
        self._daily_cap = daily_cap

    async def generate_bullets(self, resume: Resume, item_id: str, spec: BulletInput) -> Generation:
        data = ResumeData.model_validate(resume.data)
        item = find_item(data, item_id)
        await self._ensure_under_daily_cap()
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
            input={
                "item_id": item_id,
                "item": asdict(item),
                **spec.model_dump(),
                **input_extra,
                "facts": facts,  # what transforms of these bullets are checked against
            },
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

    async def transform(
        self,
        resume: Resume,
        item_id: str,
        bullet_text: str,
        action: TransformAction,
        generation_id: uuid.UUID | None = None,
    ) -> Generation:
        """One rewritten bullet (T3.6), checked against the same facts as the original.

        `shorter` always returns fewer characters than `bullet_text`, or fails with 502.
        """
        data = ResumeData.model_validate(resume.data)
        item = find_item(data, item_id)
        await self._ensure_under_daily_cap()
        facts = ""
        if generation_id is not None:
            parent = await self._repo.get_generation(generation_id)
            if parent.resume_id != resume.id:
                raise GenerationNotFoundError(f"AI generation {generation_id} not found")
            facts = str(parent.input.get("facts", ""))

        max_chars = self._registry.get(resume.template_id).max_bullet_chars
        limit = min(max_chars, len(bullet_text) - 1) if action == "shorter" else max_chars
        prompt = load_prompt(TRANSFORM_PROMPT)
        user = prompt.render(
            "user", action=action, item=item, bullet=bullet_text, facts=facts, max_chars=limit
        )

        usage = _Usage()
        result = await self._generate_checked(
            prompt,
            user,
            usage,
            count=1,
            source="\n".join([_source(item, facts), bullet_text]),
            max_chars=max_chars,
            extra_check=_transform_check(action, bullet_text),
        )
        bullet = result.bullets[0]
        if action == "shorter" and len(bullet.text) >= len(bullet_text):
            raise LLMBadOutputError(
                "The model could not make this bullet shorter. Try again or edit it by hand."
            )
        generation = await self._repo.create_generation(
            resume_id=resume.id,
            kind="transform",
            input_type=action,
            input={
                "item_id": item_id,
                "item": asdict(item),
                "parent_generation_id": str(generation_id) if generation_id else None,
                "bullet_text": bullet_text,
                "facts": facts,
            },
            output={"attempts": result.raw_outputs, "bullets": [bullet.text]},
            factcheck=_factcheck_record(result),
            prompt_version=prompt.version,
            **usage.totals(),
        )
        log.info("ai_bullet_transformed", generation_id=str(generation.id), action=action)
        return Generation(generation.id, [bullet])

    async def shorten(self, resume: Resume, bullet_ids: list[str]) -> Shortening:
        """Shorter versions of the given bullets, so an overflowing resume fits (F6, HLD §7.4).

        One model call for all of them. A proposal is only returned when it is shorter than
        its original; the rest are listed in `unchanged`.
        """
        data = ResumeData.model_validate(resume.data)
        found = [find_bullet(data, bullet_id) for bullet_id in bullet_ids]
        await self._ensure_under_daily_cap()
        originals = [bullet.text for _, bullet in found]
        # Aim for ~15 % shorter; the hard rule is only "shorter than before".
        targets = [max(20, int(len(text) * 0.85)) for text in originals]
        prompt = load_prompt(SHORTEN_PROMPT)
        user = prompt.render(
            "user",
            bullets=[
                {"text": text, "target": target, "item": item}
                for (item, _), text, target in zip(found, originals, targets, strict=True)
            ],
        )
        items = {item.id: item for item, _ in found}
        source = "\n".join([*(_source(item, "") for item in items.values()), *originals])

        def must_be_shorter(index: int, bullet: str) -> str | None:
            if index < len(originals) and len(bullet) >= len(originals[index]):
                return (
                    f"it is {len(bullet)} characters; it must be shorter than the original "
                    f"({len(originals[index])} characters)."
                )
            return None

        usage = _Usage()
        max_chars = self._registry.get(resume.template_id).max_bullet_chars
        result = await self._generate_checked(
            prompt,
            user,
            usage,
            count=len(originals),
            source=source,
            max_chars=max_chars,
            extra_check=must_be_shorter,
        )
        shortened: list[ShortenedBullet] = []
        unchanged: list[str] = []
        for bullet_id, original, proposal in zip(
            bullet_ids, originals, result.bullets, strict=True
        ):
            if len(proposal.text) < len(original):
                shortened.append(ShortenedBullet(bullet_id, original, proposal))
            else:
                unchanged.append(bullet_id)
        if not shortened:
            raise LLMBadOutputError(
                "The model could not make these bullets shorter. Try again or edit them by hand."
            )
        generation = await self._repo.create_generation(
            resume_id=resume.id,
            kind="shorten",
            input_type="overflow",
            input={"bullet_ids": bullet_ids, "originals": originals, "facts": source},
            output={
                "attempts": result.raw_outputs,
                # Only returned proposals, so bullet_index in /ai/events lines up.
                "bullets": [b.proposal.text for b in shortened],
                "bullet_ids": [b.bullet_id for b in shortened],
                "unchanged": unchanged,
            },
            factcheck=_factcheck_record(result),
            prompt_version=prompt.version,
            **usage.totals(),
        )
        log.info(
            "ai_bullets_shortened",
            generation_id=str(generation.id),
            shortened=len(shortened),
            unchanged=len(unchanged),
            chars_saved=sum(len(b.original) - len(b.proposal.text) for b in shortened),
        )
        return Shortening(generation.id, shortened, unchanged)

    async def _ensure_under_daily_cap(self) -> None:
        await ensure_under_daily_cap(self._repo, self._daily_cap)

    async def _facts(self, spec: BulletInput) -> tuple[str, str, dict[str, Any]]:
        """(facts for the model and the fact checker, how to label them, extra to store)."""
        if isinstance(spec, GitHubInput):
            context = await self._github.fetch_context(spec.url)
            facts = context.as_text()
            if spec.notes:
                facts += f"\n\nThe user adds: {spec.notes}"
            extra = {"repo": f"{context.owner}/{context.repo}", "head_sha": context.head_sha}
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


def _transform_check(action: TransformAction, original: str) -> ExtraCheck:
    def check_bullet(index: int, bullet: str) -> str | None:
        if action == "shorter" and len(bullet) >= len(original):
            return (
                f"it is {len(bullet)} characters; it must be shorter than the original "
                f"({len(original)} characters)."
            )
        if action == "regenerate" and _normalise(bullet) == _normalise(original):
            return "it repeats the original bullet; write a different one."
        return None

    return check_bullet


def _normalise(text: str) -> str:
    return " ".join(text.lower().split()).rstrip(".")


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
        if extra_check and (message := extra_check(i - 1, bullet)):
            problems.append(f"Bullet {i}: {message}")
    return problems


def _factcheck_record(result: _Checked) -> dict[str, Any]:
    return {
        "retry_reasons": result.retry_reasons,
        "violations": [[asdict(v) for v in b.violations_fixed] for b in result.bullets],
        "warnings": [b.warnings for b in result.bullets],
    }
