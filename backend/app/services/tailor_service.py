"""POST /tailor (T5.2, HLD §10): proposed edits that fit one resume to one job.

prompt -> model -> check every edit -> re-prompt once with the problems -> fix what is
left -> store a proposal. Nothing is written to the resume here; T5.3 applies the edits
the user accepts as a new version.

The fact checker's source for a bullet is only that bullet's own entry, never the JD and
never another project, so tailoring cannot hand a project a tool it did not use or add a
skill the resume does not show. Skill reordering needs no model at all.
"""

import re
import uuid
from dataclasses import asdict, dataclass
from typing import Any

import structlog
from pydantic import ValidationError

from app.adapters.db.models import Resume, TailorProposal
from app.adapters.db.repo import AIRepository, TailorRepository
from app.adapters.llm_client import LLMBadOutputError, LLMClient
from app.domain.bullet_rules import (
    PROBLEM_TOO_LONG,
    PROBLEM_WEAK_VERB,
    bullet_problems,
    clean_bullet,
)
from app.domain.fact_check import check, numbers_in, placeholder_spans
from app.domain.jd_match import JDSkill, MatchResult, lexicon_skills, match
from app.domain.resume_schema import ResumeData
from app.domain.tailor import Target, Value, skills_reorders, targets, with_edits
from app.services.ai_service import _Usage, ensure_under_daily_cap
from app.services.prompts import Prompt, load_prompt
from app.services.template_registry import TemplateRegistry

log = structlog.get_logger()

TAILOR_PROMPT = "tailor_v1"
MAX_EDITS = 8
SUMMARY_MAX_CHARS = 400  # ResumeData.summary max_length
JD_PROMPT_CHARS = 8000  # keeps one call inside the free tier's tokens-per-minute limit
PROBLEM_DROPPED_NUMBER = "dropped_number"

EDITS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "edits": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "target": {"type": "string"},
                    "after": {"type": "string"},
                    "reason": {"type": "string"},
                },
            },
        }
    },
}

_STATUS_RANK = {"missing": 0, "listed": 1, "demonstrated": 2}


_ECHOED_PREFIX = re.compile(r"^\s*(?:[-*•]\s*)?\[[\w-]+\]\s*")


@dataclass(frozen=True)
class _Raw:
    target: str
    after: str
    reason: str


class TailorService:
    def __init__(
        self,
        llm: LLMClient,
        ai_repo: AIRepository,
        repo: TailorRepository,
        registry: TemplateRegistry,
        daily_cap: int,
    ) -> None:
        self._llm = llm
        self._ai_repo = ai_repo
        self._repo = repo
        self._registry = registry
        self._daily_cap = daily_cap

    async def propose(self, resume: Resume, jd: str) -> TailorProposal:
        data = ResumeData.model_validate(resume.data)
        editable = targets(data)
        jd_skills = lexicon_skills(jd)
        before = match(data, jd_skills)
        max_chars = self._registry.get(resume.template_id).max_bullet_chars

        edits: list[dict[str, Any]] = []
        generation_id: uuid.UUID | None = None
        note: str | None = None
        if editable:
            await ensure_under_daily_cap(self._ai_repo, self._daily_cap)
            prompt = load_prompt(TAILOR_PROMPT)
            user = prompt.render(
                "user",
                jd=jd[:JD_PROMPT_CHARS],
                shown=[m.skill.name for m in before.skills if m.status != "missing"],
                missing=[m.skill.name for m in before.skills if m.status == "missing"],
                groups=_prompt_groups(editable),
                max_chars=max_chars,
                max_edits=MAX_EDITS,
            )
            usage = _Usage()
            raws, raw_outputs, retry_reasons = await self._ask(
                prompt, user, usage, editable, max_chars
            )
            edits = [
                e for raw in raws if (e := _checked_edit(raw, editable[raw.target], max_chars))
            ]
            generation = await self._ai_repo.create_generation(
                resume_id=resume.id,
                kind="tailor",
                input_type="jd",
                input={"jd": jd, "base_version": resume.version},
                output={"attempts": raw_outputs, "edits": [e["after"] for e in edits]},
                factcheck={
                    "retry_reasons": retry_reasons,
                    "violations": [e["violations_fixed"] for e in edits],
                    "warnings": [e["warnings"] for e in edits],
                },
                prompt_version=prompt.version,
                **usage.totals(),
            )
            generation_id = generation.id
            if not edits:
                note = "The model found no line worth changing for this job."
        else:
            note = "This resume has no visible bullets or summary to rewrite."

        for r in skills_reorders(data, jd_skills):
            edits.append(
                {
                    "kind": "skills_order",
                    "path": r.path,
                    "where": r.where,
                    "before": r.before,
                    "after": r.after,
                    "reason": f"Lists {', '.join(r.moved_up[:4])} first: this job asks for "
                    + ("them." if len(r.moved_up) > 1 else "it."),
                    "violations_fixed": [],
                    "placeholders": [],
                    "warnings": [],
                }
            )

        edits = _with_gains(resume.data, edits, jd_skills, before)
        for i, edit in enumerate(edits, start=1):
            edit["edit_id"] = f"e{i}"
        after_all = _score(resume.data, [(e["path"], e["after"]) for e in edits], jd_skills)

        proposal = await self._repo.create(
            resume_id=resume.id,
            generation_id=generation_id,
            jd_text=jd,
            base_version=resume.version,
            edits=edits,
            score_before=before.score,
            score_after=after_all if after_all is not None else before.score,
            note=note,
            status="pending",
        )
        log.info(
            "tailor_proposed",
            proposal_id=str(proposal.id),
            resume_id=str(resume.id),
            edits=len(edits),
            score_before=before.score,
            score_after=proposal.score_after,
        )
        return proposal

    async def _ask(
        self, prompt: Prompt, user: str, usage: _Usage, editable: dict[str, Target], max_chars: int
    ) -> tuple[list[_Raw], list[dict[str, Any]], list[str]]:
        """Ask, check, and re-prompt once with the problems (as for bullets, HLD §7.3).

        The re-prompt only asks for the broken edits again. Edits that were fine stand,
        so a re-prompt answered with fewer edits (or none) never loses good ones.
        """
        raw_outputs: list[dict[str, Any]] = []
        retry_reasons: list[str] = []
        message = user
        first: list[_Raw] | None = None
        final: list[_Raw] = []
        for attempt in (1, 2):
            try:
                result = await self._llm.generate_json(message, EDITS_SCHEMA, system=prompt.system)
            except LLMBadOutputError:
                if attempt == 1:
                    retry_reasons = ["the previous answer was not valid JSON"]
                    continue
                if first is None:
                    raise
                # The re-prompt broke; the first answer is still checked and fixed later.
                log.warning("tailor_retry_unusable", kept=len(first))
                final = first
                break
            usage.results.append(result)
            raw_outputs.append(result.data)
            parsed = _parse(result.data)
            if first is not None:
                resent = {r.target for r in parsed}
                fine = [
                    r
                    for r in first
                    if r.target not in resent and not _problems([r], editable, max_chars)
                ]
                final = parsed + fine
                break
            problems = _problems(parsed, editable, max_chars)
            final = parsed
            if not problems or attempt == 2:
                break
            first = parsed
            retry_reasons = problems
            message = user + "\n\n" + prompt.render("retry", problems=problems)
        order = {key: i for i, key in enumerate(editable)}
        kept = [r for r in final if r.target in editable]
        return sorted(kept, key=lambda r: order[r.target]), raw_outputs, retry_reasons


# ------------------------------------------------------------------ checking


def _prompt_groups(editable: dict[str, Target]) -> list[dict[str, Any]]:
    """Targets grouped by entry, headed by what the model may draw on for them."""
    groups: dict[str, dict[str, Any]] = {}
    for t in editable.values():
        # A bullet's entry header ("Pathway RAG Chatbot (hackathon). Stack: ...") is part
        # of its source; the summary may use the whole resume, which is listed below it.
        heading = t.source.split("\n", 1)[0] if t.kind == "bullet" else t.where
        groups.setdefault(t.where, {"heading": heading, "targets": []})["targets"].append(t)
    return list(groups.values())


def _parse(data: dict[str, Any]) -> list[_Raw]:
    raws = data.get("edits")
    if not isinstance(raws, list):
        raise LLMBadOutputError("model answer has no 'edits' list")
    out: dict[str, _Raw] = {}
    for raw in raws:
        if not isinstance(raw, dict):
            continue
        target = str(raw.get("target", "")).strip().strip("[]")
        # Models sometimes echo the prompt's "- [b_prj_1] " line prefix.
        after = _ECHOED_PREFIX.sub("", str(raw.get("after", ""))).strip()
        if target and after and target not in out:  # first edit per line wins
            out[target] = _Raw(target, after, str(raw.get("reason", "")).strip()[:300])
    return list(out.values())[:MAX_EDITS]


def _clean(target: Target, after: str) -> str:
    return clean_bullet(after) if target.kind == "bullet" else " ".join(after.split())


def _same(a: str, b: str) -> bool:
    def norm(s: str) -> str:
        return " ".join(s.lower().split()).rstrip(".")

    return norm(a) == norm(b)


def _dropped_numbers(before: str, after: str) -> bool:
    return bool(numbers_in(before) - numbers_in(after))


def _problems(raws: list[_Raw], editable: dict[str, Target], max_chars: int) -> list[str]:
    """Rule breaks, phrased as instructions the model can act on in the re-prompt."""
    problems: list[str] = []
    for raw in raws:
        target = editable.get(raw.target)
        if target is None:
            problems.append(
                f'"{raw.target}" is not a target id. Use only the ids shown in brackets.'
            )
            continue
        text = _clean(target, raw.after)
        label = f"The edit for [{raw.target}]"
        _, (violations,) = check([text], target.source, remove_tech=False)
        for v in violations:
            if v.kind == "tech":
                problems.append(
                    f'{label} mentions "{v.term}", which that entry never mentions. '
                    f'Do not mention "{v.term}".'
                )
            else:
                problems.append(
                    f'{label} adds the number "{v.term}", which that entry does not have. '
                    "Do not add numbers."
                )
        if _dropped_numbers(target.before, text):
            problems.append(f"{label} drops a number. Keep every number from the original line.")
        if target.kind == "bullet":
            for problem in bullet_problems(text, max_chars):
                if problem == PROBLEM_TOO_LONG:
                    problems.append(f"{label} is {len(text)} characters; the limit is {max_chars}.")
                elif problem == PROBLEM_WEAK_VERB:
                    problems.append(f"{label} must start with a strong past-tense action verb.")
        elif len(text) > SUMMARY_MAX_CHARS:
            problems.append(f"{label} is {len(text)} characters; the limit is {SUMMARY_MAX_CHARS}.")
    return problems


def _checked_edit(raw: _Raw, target: Target, max_chars: int) -> dict[str, Any] | None:
    """The edit after the fact checker fixed what the re-prompt did not, or None when
    nothing useful is left."""
    fixed, (violations,) = check([_clean(target, raw.after)], target.source)
    text = fixed[0]
    if not text or _same(text, target.before):
        return None
    if target.kind == "bullet":
        warnings = bullet_problems(text, max_chars)
    elif len(text) > SUMMARY_MAX_CHARS:
        return None  # would not even save
    else:
        warnings = []
    if _dropped_numbers(target.before, text):
        warnings.append(PROBLEM_DROPPED_NUMBER)
    return {
        "kind": target.kind,
        "path": target.path,
        "where": target.where,
        "before": target.before,
        "after": text,
        "reason": raw.reason,
        "violations_fixed": [asdict(v) for v in violations],
        "placeholders": [list(span) for span in placeholder_spans(text)],
        "warnings": warnings,
    }


# ------------------------------------------------------------------ explaining


def _match_after(
    raw_data: dict[str, Any], changes: list[tuple[str, Value]], jd_skills: list[JDSkill]
) -> MatchResult | None:
    try:
        return match(ResumeData.model_validate(with_edits(raw_data, changes)), jd_skills)
    except ValidationError:
        return None


def _score(
    raw_data: dict[str, Any], changes: list[tuple[str, Value]], jd_skills: list[JDSkill]
) -> int | None:
    result = _match_after(raw_data, changes, jd_skills)
    return result.score if result else None


def _with_gains(
    raw_data: dict[str, Any],
    edits: list[dict[str, Any]],
    jd_skills: list[JDSkill],
    before: MatchResult,
) -> list[dict[str, Any]]:
    """Each edit with `skills_gained` / `skills_lost`: JD skills it alone moves up (listed
    -> demonstrated) or down. Edits that would make the resume invalid are dropped."""
    was = {m.skill.name: _STATUS_RANK[m.status] for m in before.skills}
    kept: list[dict[str, Any]] = []
    for edit in edits:
        result = _match_after(raw_data, [(edit["path"], edit["after"])], jd_skills)
        if result is None:
            log.warning("tailor_edit_invalid", path=edit["path"])
            continue
        now = {m.skill.name: _STATUS_RANK[m.status] for m in result.skills}
        edit["skills_gained"] = [name for name, rank in now.items() if rank > was[name]]
        # A rewrite that stops showing a JD skill is worth saying out loud.
        edit["skills_lost"] = [name for name, rank in now.items() if rank < was[name]]
        kept.append(edit)
    return kept
