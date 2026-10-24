"""Apply a resume's `layout` (section order, hidden sections, hidden bullets) before rendering.

Pure functions: they take validated ResumeData and return new objects, never mutating the input.
"""

from app.domain.resume_schema import DEFAULT_SECTION_ORDER, Bullet, ResumeData


def _visible_bullets(bullets: list[Bullet]) -> list[Bullet]:
    return [b for b in bullets if not b.hidden]


def strip_hidden_bullets(data: ResumeData) -> ResumeData:
    """Return a copy of `data` with every hidden bullet removed (they stay stored, HLD §5.1)."""
    return data.model_copy(
        update={
            "internships": [
                i.model_copy(update={"bullets": _visible_bullets(i.bullets)})
                for i in data.internships
            ],
            "projects": [
                p.model_copy(update={"bullets": _visible_bullets(p.bullets)}) for p in data.projects
            ],
            "positions": [
                p.model_copy(update={"bullets": _visible_bullets(p.bullets)})
                for p in data.positions
            ],
        }
    )


def _has_content(data: ResumeData, section: str) -> bool:
    if section == "education":
        # Schooling (X / XII) is rendered inside the education section.
        return bool(data.education or data.schooling)
    return bool(getattr(data, section))


def visible_sections(data: ResumeData) -> list[str]:
    """Section names to render, in order.

    - Follows `layout.order`; unknown names and duplicates are ignored.
    - Known sections missing from `layout.order` are appended in default order, so a partial
      order never silently drops data. Hiding is done only through `layout.hidden`.
    - Sections with no content are skipped, so templates never print an empty heading.
    """
    ordered: list[str] = []
    for name in [*data.layout.order, *DEFAULT_SECTION_ORDER]:
        if name in DEFAULT_SECTION_ORDER and name not in ordered:
            ordered.append(name)

    hidden = set(data.layout.hidden)
    return [s for s in ordered if s not in hidden and _has_content(data, s)]
