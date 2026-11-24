"""Explainable resume-to-job match (T5.1, HLD §10).

Every point in the score traces back to a quote in the job description and a place in
the resume. Nothing is a black box:

- A JD skill is `required` (weight 2) or `preferred` (weight 1).
- The resume either *demonstrates* it (a bullet, project, internship or position names
  it: full weight), only *lists* it (skills section: 0.75 of the weight), or misses it.
- score = points earned / points possible, as 0-100.

Pure functions: the LLM pass (services/match_service.py) only adds skills, each grounded
in a JD quote; this module decides everything else.
"""

import re
from dataclasses import dataclass, field
from typing import Literal

from app.domain.fact_check import load_lexicon, normalise_typography
from app.domain.layout import strip_hidden_bullets, visible_sections
from app.domain.resume_schema import ResumeData

Importance = Literal["required", "preferred"]
Status = Literal["demonstrated", "listed", "missing"]

IMPORTANCE_WEIGHT: dict[Importance, float] = {"required": 2.0, "preferred": 1.0}
STATUS_CREDIT: dict[Status, float] = {"demonstrated": 1.0, "listed": 0.75, "missing": 0.0}

# A heading or lead-in after which skills are nice-to-have, until the next heading.
_PREFERRED_HEADING = re.compile(
    r"(nice[- ]to[- ]have|good[- ]to[- ]have|preferred|bonus|a plus|plus points|desirable)",
    re.IGNORECASE,
)
_REQUIRED_HEADING = re.compile(
    r"(requirements|required|must[- ]have|qualifications|what you.ll need|you have|"
    r"responsibilities|what you.ll do|skills)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class JDSkill:
    name: str  # canonical name for lexicon terms, the JD's wording otherwise
    importance: Importance
    jd_evidence: str  # the JD line it came from
    source: Literal["lexicon", "llm"]
    # "PyTorch or TensorFlow": any one of these satisfies the skill.
    alternatives: tuple[str, ...] = ()

    @property
    def options(self) -> tuple[str, ...]:
        return self.alternatives or (self.name,)


@dataclass(frozen=True)
class Evidence:
    where: str  # e.g. "Projects · Pathway RAG Chatbot", "Skills · Languages"
    text: str


@dataclass(frozen=True)
class SkillMatch:
    skill: JDSkill
    status: Status
    evidence: list[Evidence]
    weight: float
    points: float


@dataclass
class MatchResult:
    score: int
    skills: list[SkillMatch] = field(default_factory=list)
    points: float = 0.0
    possible: float = 0.0


# ------------------------------------------------------------------ JD side


_BULLET = re.compile(r"^\s*(?:[-*•·]|\d+[.)])\s+")


def _lines(jd: str) -> list[tuple[str, bool]]:
    """(text, is_heading) per non-empty line. A heading is a short line that is not a
    list item and does not end like a sentence: "Requirements", "Nice to have:"."""
    out: list[tuple[str, bool]] = []
    for raw in normalise_typography(jd).splitlines():
        if not raw.strip():
            continue
        bullet = bool(_BULLET.match(raw))
        text = _BULLET.sub("", raw).strip()
        heading = not bullet and len(text) <= 50 and not text.endswith((".", ","))
        out.append((text, heading))
    return out


def lexicon_skills(jd: str) -> list[JDSkill]:
    """Tech-lexicon terms in the JD, in order of first mention, with their importance
    taken from the section they appear in ("Nice to have" makes them preferred)."""
    found: dict[str, JDSkill] = {}
    importance: Importance = "required"
    for line, heading in _lines(jd):
        if heading:
            if _PREFERRED_HEADING.search(line):
                importance = "preferred"
            elif _REQUIRED_HEADING.search(line):
                importance = "required"
        # Inline lead-ins: "Bonus: Kubernetes", "Kafka is a plus".
        line_importance: Importance = "preferred" if _PREFERRED_HEADING.search(line) else importance
        for names in _groups(line):
            key = " or ".join(names)
            existing = found.get(key)
            if existing is None or (
                existing.importance == "preferred" and line_importance == "required"
            ):
                found[key] = JDSkill(
                    key, line_importance, line[:300], "lexicon", names if len(names) > 1 else ()
                )
    # A term asked for on its own also covers it inside an "A or B" group.
    singles = {k for k, v in found.items() if not v.alternatives}
    return [v for v in found.values() if not (v.alternatives and singles & set(v.alternatives))]


_OR = re.compile(r"^\s*(?:,?\s*or|/)\s*$", re.IGNORECASE)


def _groups(line: str) -> list[tuple[str, ...]]:
    """Lexicon terms in a line; "PyTorch or TensorFlow" and "AWS/GCP" become one group."""
    lexicon = load_lexicon()
    groups: list[list[str]] = []
    last_end = -1
    for m in lexicon.strict_re.finditer(line):
        name = lexicon.canonical[m[0].lower()]
        if groups and last_end >= 0 and _OR.match(line[last_end : m.start()]):
            if name not in groups[-1]:
                groups[-1].append(name)
        else:
            groups.append([name])
        last_end = m.end()
    return [tuple(g) for g in groups]


def grounded(quote: str, jd: str) -> bool:
    """True if `quote` really appears in the JD (ignoring case, spacing and hyphen style)."""

    def norm(s: str) -> str:
        return " ".join(normalise_typography(s).lower().split())

    q = norm(quote)
    return len(q) >= 3 and q in norm(jd)


def merge_skills(lexicon: list[JDSkill], extra: list[JDSkill]) -> list[JDSkill]:
    """Lexicon skills first. An LLM skill that is a lexicon term (or alias) only upgrades
    importance; others are added under the JD's own wording."""
    canon = load_lexicon().canonical
    merged: dict[str, JDSkill] = {s.name.lower(): s for s in lexicon}
    known = {o.lower() for s in lexicon for o in s.options}
    for s in extra:
        name = canon.get(s.name.lower(), s.name)
        key = name.lower()
        words = set(re.findall(r"[a-z0-9+#./]+", key))
        if key in known or any(set(k.split()) <= words for k in known):
            # Same skill as one already found ("Kaggle competitions" vs "Kaggle").
            for k, cur in merged.items():
                if (key in {o.lower() for o in cur.options} or set(k.split()) <= words) and (
                    cur.importance == "preferred" and s.importance == "required"
                ):
                    merged[k] = JDSkill(
                        cur.name, "required", cur.jd_evidence, cur.source, cur.alternatives
                    )
            continue
        current = merged.get(key)
        if current is None:
            merged[key] = JDSkill(name, s.importance, s.jd_evidence, s.source)
        elif current.importance == "preferred" and s.importance == "required":
            merged[key] = JDSkill(
                current.name, "required", current.jd_evidence, current.source, current.alternatives
            )
    return list(merged.values())


# ------------------------------------------------------------------ resume side


def _resume_places(data: ResumeData) -> tuple[list[Evidence], list[Evidence]]:
    """(demonstrated places, listed places) from what is actually printed."""
    visible = strip_hidden_bullets(data)
    sections = set(visible_sections(visible))
    shown: list[Evidence] = []
    listed: list[Evidence] = []
    if visible.summary and "summary" not in visible.layout.hidden:
        shown.append(Evidence("Summary", visible.summary))
    if "internships" in sections:
        for job in visible.internships:
            where = f"Experience · {job.role}, {job.company}"
            shown += [Evidence(where, b.text) for b in job.bullets]
    if "projects" in sections:
        for prj in visible.projects:
            where = f"Projects · {prj.title}"
            shown.append(Evidence(where, prj.title))
            if prj.stack:
                shown.append(Evidence(where, "Stack: " + ", ".join(prj.stack)))
            shown += [Evidence(where, b.text) for b in prj.bullets]
    if "positions" in sections:
        for pos in visible.positions:
            where = f"Positions · {pos.role}, {pos.org}"
            shown += [Evidence(where, b.text) for b in pos.bullets]
    if "achievements" in sections:
        shown += [Evidence("Achievements", a.text) for a in visible.achievements]
    if "skills" in sections:
        listed += [
            Evidence(f"Skills · {cat.category}", ", ".join(cat.items)) for cat in visible.skills
        ]
    return shown, listed


def _mentions(skill: JDSkill, text: str) -> bool:
    return any(_mentions_name(name, text) for name in skill.options)


def _mentions_name(name: str, text: str) -> bool:
    lexicon = load_lexicon()
    if name.lower() in lexicon.canonical:
        names = {lexicon.canonical[m[0].lower()] for m in lexicon.loose_re.finditer(text)}
        return name in names
    # Free-text skill from the LLM: every word of it, as whole words, in the text.
    words = re.findall(r"[a-z0-9+#.]+", name.lower())
    haystack = normalise_typography(text).lower()
    return bool(words) and all(
        re.search(rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])", haystack) for w in words
    )


def match(data: ResumeData, skills: list[JDSkill]) -> MatchResult:
    shown, listed = _resume_places(data)
    result = MatchResult(score=0)
    for skill in skills:
        demonstrated = [e for e in shown if _mentions(skill, e.text)]
        claimed = [e for e in listed if _mentions(skill, e.text)]
        status: Status = "demonstrated" if demonstrated else "listed" if claimed else "missing"
        weight = IMPORTANCE_WEIGHT[skill.importance]
        points = round(weight * STATUS_CREDIT[status], 2)
        evidence = (demonstrated or claimed)[:3]
        result.skills.append(SkillMatch(skill, status, evidence, weight, points))
        result.points += points
        result.possible += weight
    result.points = round(result.points, 2)
    result.score = round(100 * result.points / result.possible) if result.possible else 0
    # Missing required skills first: they cost the most and are what to fix.
    order = {"missing": 0, "listed": 1, "demonstrated": 2}
    result.skills.sort(key=lambda m: (order[m.status], -m.weight, m.skill.name.lower()))
    return result
