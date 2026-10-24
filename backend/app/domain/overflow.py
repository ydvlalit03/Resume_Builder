"""Overflow hints for resumes longer than one page (F6, HLD §7.4)."""

from dataclasses import dataclass

from app.domain.layout import strip_hidden_bullets, visible_sections
from app.domain.resume_schema import ResumeData

BULLET_SECTIONS = ("internships", "projects", "positions")


@dataclass(frozen=True)
class LongBullet:
    id: str
    text: str
    length: int


def longest_bullets(data: ResumeData, n: int = 3) -> list[LongBullet]:
    """The n longest bullets that are actually rendered: hidden bullets and bullets in
    hidden sections are skipped, since shortening them would not change the page count.
    Ties keep document order."""
    visible = strip_hidden_bullets(data)
    sections = set(visible_sections(visible))
    bullets = [
        LongBullet(id=b.id, text=b.text, length=len(b.text))
        for section in BULLET_SECTIONS
        if section in sections
        for item in getattr(visible, section)
        for b in item.bullets
    ]
    return sorted(bullets, key=lambda b: b.length, reverse=True)[:n]
