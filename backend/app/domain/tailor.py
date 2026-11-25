"""Tailoring a resume to one job (T5.2, HLD §10): edits addressed by stable-id paths.

An edit says *where* (a path such as `projects[prj_1].bullets[b_prj_2].text`), what is
there now (`before`) and what to put there (`after`). Paths use the stable ids from
HLD §5.1, so an edit still points at the right bullet after the user reorders things.

What can be edited, and what an edit may draw on (the fact checker's source):
- a visible bullet: only its own entry (title, stack, the entry's other bullets);
- the summary: anything the resume prints;
- a skill category's order: the same items, JD skills first (no model involved).

Pure functions; the model call lives in services/tailor_service.py.
"""

import copy
import re
from dataclasses import dataclass
from typing import Any, Literal

from app.domain.jd_match import JDSkill, mentions_name
from app.domain.layout import strip_hidden_bullets, visible_sections
from app.domain.resume_items import find_item
from app.domain.resume_schema import ResumeData

EditKind = Literal["bullet", "summary", "skills_order"]
Value = str | list[str]

SUMMARY_TARGET = "summary"
_ENTRY_SECTIONS = {
    "projects": "Projects",
    "internships": "Experience",
    "positions": "Positions",
}

_PATH = re.compile(
    r"^(?:(?P<summary>summary)"
    r"|(?P<section>projects|internships|positions)\[(?P<entry>[^\]]+)\]"
    r"\.bullets\[(?P<bullet>[^\]]+)\]\.text"
    r"|skills\[(?P<category>[^\]]+)\]\.items)$"
)


class EditPathError(Exception):
    """The path does not point at anything in this resume (it was deleted or is malformed)."""


@dataclass(frozen=True)
class Target:
    """Something the model may rewrite, keyed by bullet id or "summary"."""

    key: str
    path: str
    kind: EditKind
    where: str  # for people: "Projects · Pathway RAG Chatbot"
    before: str
    source: str  # the only facts an edit of it may use


def targets(data: ResumeData) -> dict[str, Target]:
    """Every visible bullet, and the summary if it is printed, in resume order."""
    visible = strip_hidden_bullets(data)
    sections = set(visible_sections(visible))
    out: dict[str, Target] = {}
    if visible.summary and "summary" not in visible.layout.hidden:
        out[SUMMARY_TARGET] = Target(
            SUMMARY_TARGET,
            SUMMARY_TARGET,
            "summary",
            "Summary",
            visible.summary,
            printed_text(data),
        )
    for section, label in _ENTRY_SECTIONS.items():
        if section not in sections:
            continue
        for entry in getattr(visible, section):
            item = find_item(visible, entry.id)
            source = "\n".join([item.header, *item.existing])
            where = f"{label} · {_entry_name(section, entry)}"
            for bullet in entry.bullets:
                out[bullet.id] = Target(
                    bullet.id,
                    f"{section}[{entry.id}].bullets[{bullet.id}].text",
                    "bullet",
                    where,
                    bullet.text,
                    source,
                )
    return out


def _entry_name(section: str, entry: Any) -> str:
    if section == "projects":
        return str(entry.title)
    if section == "internships":
        return f"{entry.role}, {entry.company}"
    return f"{entry.role}, {entry.org}"


def printed_text(data: ResumeData) -> str:
    """All text the PDF prints that a summary may draw on."""
    visible = strip_hidden_bullets(data)
    sections = set(visible_sections(visible))
    parts: list[str] = [visible.summary or ""]
    for section in _ENTRY_SECTIONS:
        if section in sections:
            for entry in getattr(visible, section):
                item = find_item(visible, entry.id)
                parts += [item.header, *item.existing]
    if "skills" in sections:
        parts += [f"{c.category}: {', '.join(c.items)}" for c in visible.skills]
    if "achievements" in sections:
        parts += [a.text for a in visible.achievements]
    return "\n".join(p for p in parts if p)


@dataclass(frozen=True)
class SkillsReorder:
    path: str
    where: str
    before: list[str]
    after: list[str]
    moved_up: list[str]  # the JD skills now listed first


def skills_reorders(data: ResumeData, jd_skills: list[JDSkill]) -> list[SkillsReorder]:
    """Per printed skill category: the items this job asks for first (required before
    preferred), everything else after, otherwise in the user's order. Same items, so
    nothing can be invented."""
    if "skills" not in visible_sections(data):
        return []
    out: list[SkillsReorder] = []
    for cat in data.skills:

        def rank(item: str) -> int:
            asked = [s for s in jd_skills if any(mentions_name(o, item) for o in s.options)]
            if any(s.importance == "required" for s in asked):
                return 0
            return 1 if asked else 2

        ranks = {item: rank(item) for item in cat.items}
        after = sorted(cat.items, key=lambda item: ranks[item])  # stable
        if after != cat.items:
            moved = [i for i in after if ranks[i] < 2]
            out.append(
                SkillsReorder(
                    f"skills[{cat.id}].items",
                    f"Skills · {cat.category}",
                    list(cat.items),
                    after,
                    moved,
                )
            )
    return out


# ------------------------------------------------------------------ reading and writing


def _locate(data: dict[str, Any], path: str) -> tuple[dict[str, Any], str]:
    """(the dict holding the value, its key) for `path` in raw resume data."""
    m = _PATH.match(path)
    if m is None:
        raise EditPathError(f"Not an editable path: {path}")
    if m["summary"]:
        return data, "summary"
    if m["category"]:
        for cat in data.get("skills", []):
            if cat.get("id") == m["category"]:
                return cat, "items"
        raise EditPathError(f"No skill category '{m['category']}'")
    for entry in data.get(m["section"], []):
        if entry.get("id") == m["entry"]:
            for bullet in entry.get("bullets", []):
                if bullet.get("id") == m["bullet"]:
                    return bullet, "text"
            raise EditPathError(f"No bullet '{m['bullet']}' in {m['section']}[{m['entry']}]")
    raise EditPathError(f"No entry '{m['entry']}' in {m['section']}")


def value_at(data: dict[str, Any], path: str) -> Value | None:
    holder, key = _locate(data, path)
    value = holder.get(key)
    return list(value) if isinstance(value, list) else value


def with_edits(data: dict[str, Any], edits: list[tuple[str, Value]]) -> dict[str, Any]:
    """A copy of raw resume data with each (path, value) written. Never mutates `data`."""
    out = copy.deepcopy(data)
    for path, value in edits:
        holder, key = _locate(out, path)
        holder[key] = list(value) if isinstance(value, list) else value
    return out


# ------------------------------------------------------------------ applying (T5.3)


@dataclass(frozen=True)
class Skipped:
    edit_id: str
    reason: str


class TailorConflictError(Exception):
    """The proposal was already applied, or none of the accepted edits still fit."""


class UnknownEditError(Exception):
    """An accepted or edited id that is not in the proposal."""


def apply_edits(
    raw_data: dict[str, Any],
    edits: list[dict[str, Any]],
    accepted: list[str],
    edited: dict[str, str],
) -> tuple[dict[str, Any], list[str], list[Skipped]]:
    """(new data, applied ids, skipped) for the accepted edits of a proposal.

    An edit applies only if its path still holds `before`: if the user changed or deleted
    that line after the proposal was made, the edit is skipped rather than overwriting
    their newer text. `edited` replaces an edit's `after` with the user's own wording
    (text edits only; skill orders are taken as proposed).
    """
    by_id = {e["edit_id"]: e for e in edits}
    unknown = [i for i in [*accepted, *edited] if i not in by_id]
    if unknown:
        raise UnknownEditError(f"Unknown edit ids: {', '.join(sorted(set(unknown)))}")
    changes: list[tuple[str, Value]] = []
    applied: list[str] = []
    skipped: list[Skipped] = []
    for edit_id in dict.fromkeys(accepted):  # keep order, drop repeats
        edit = by_id[edit_id]
        try:
            current = value_at(raw_data, edit["path"])
        except EditPathError:
            skipped.append(Skipped(edit_id, "That line was deleted after the suggestion."))
            continue
        if current != edit["before"]:
            skipped.append(Skipped(edit_id, "That line changed after the suggestion."))
            continue
        after: Value = edit["after"]
        if edit_id in edited and isinstance(after, str):
            after = " ".join(edited[edit_id].split())
            if not after:
                skipped.append(Skipped(edit_id, "Your edited text is empty."))
                continue
        changes.append((edit["path"], after))
        applied.append(edit_id)
    return with_edits(raw_data, changes), applied, skipped
