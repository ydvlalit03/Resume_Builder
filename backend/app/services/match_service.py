"""POST /match (T5.1): which skills a job asks for, and where the resume shows them.

The tech lexicon always runs. The model adds skills the lexicon does not know, but only
those whose quote is really in the JD. If the model is unavailable or the daily cap is
reached, the match still works on the lexicon alone and says so.
"""

import uuid
from dataclasses import dataclass
from typing import Any

import structlog

from app.adapters.db.models import Resume
from app.adapters.db.repo import AIRepository
from app.adapters.llm_client import LLMClient, LLMError
from app.domain.fact_check import load_lexicon
from app.domain.jd_match import (
    Importance,
    JDSkill,
    MatchResult,
    grounded,
    lexicon_skills,
    match,
    merge_skills,
)
from app.domain.resume_schema import ResumeData
from app.services.ai_service import AIDailyCapError, ensure_under_daily_cap
from app.services.prompts import load_prompt

log = structlog.get_logger()

MATCH_PROMPT = "match_v1"
SKILLS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "skills": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "importance": {"type": "string", "enum": ["required", "preferred"]},
                    "evidence": {"type": "string"},
                },
            },
        }
    },
}


@dataclass(frozen=True)
class MatchOutcome:
    result: MatchResult
    llm_used: bool
    note: str | None  # why the model was not used, if it was not
    dropped: list[str]  # model skills discarded because their quote is not in the JD
    generation_id: uuid.UUID | None


class MatchService:
    def __init__(self, llm: LLMClient, repo: AIRepository, daily_cap: int) -> None:
        self._llm = llm
        self._repo = repo
        self._daily_cap = daily_cap

    async def match(self, resume: Resume, jd: str, *, use_llm: bool = True) -> MatchOutcome:
        data = ResumeData.model_validate(resume.data)
        from_lexicon = lexicon_skills(jd)
        extra: list[JDSkill] = []
        dropped: list[str] = []
        note: str | None = None
        generation_id: uuid.UUID | None = None

        if use_llm:
            try:
                await ensure_under_daily_cap(self._repo, self._daily_cap)
                prompt = load_prompt(MATCH_PROMPT)
                answer = await self._llm.generate_json(
                    prompt.render("user", jd=jd), SKILLS_SCHEMA, system=prompt.system
                )
                extra, dropped = _grounded_skills(answer.data, jd)
                generation = await self._repo.create_generation(
                    resume_id=resume.id,
                    kind="match",
                    input_type="jd",
                    input={"jd": jd},
                    output=answer.data,
                    factcheck={"dropped_ungrounded": dropped},
                    model=answer.model,
                    prompt_version=prompt.version,
                    attempts=1,
                    latency_ms=answer.latency_ms,
                    tokens_in=answer.tokens_in,
                    tokens_out=answer.tokens_out,
                )
                generation_id = generation.id
            except AIDailyCapError:
                note = "Daily AI limit reached: matched with the tech lexicon only."
            except LLMError as exc:
                log.warning("match_llm_failed", error=str(exc))
                note = "AI unavailable: matched with the tech lexicon only."
        else:
            note = "Matched with the tech lexicon only."

        skills = merge_skills(from_lexicon, extra)
        covered = {o.lower() for sk in skills for o in sk.options}
        canon = load_lexicon().canonical
        dropped = [d for d in dropped if canon.get(d.lower(), d).lower() not in covered]
        result = match(data, skills)
        log.info(
            "jd_matched",
            resume_id=str(resume.id),
            score=result.score,
            skills=len(result.skills),
            llm_used=generation_id is not None,
            dropped=len(dropped),
        )
        return MatchOutcome(result, generation_id is not None, note, dropped, generation_id)


def _grounded_skills(data: dict[str, Any], jd: str) -> tuple[list[JDSkill], list[str]]:
    kept: list[JDSkill] = []
    dropped: list[str] = []
    for raw in data.get("skills") or []:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name", "")).strip()
        evidence = str(raw.get("evidence", "")).strip()
        importance: Importance = "preferred" if raw.get("importance") == "preferred" else "required"
        if not name or len(name) > 60:
            continue
        if not grounded(evidence, jd):
            dropped.append(name)
            continue
        kept.append(JDSkill(name, importance, evidence, "llm"))
    return kept, dropped
