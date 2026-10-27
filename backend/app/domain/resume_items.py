"""Find the resume entry (project, internship, position) a bullet belongs to."""

from dataclasses import dataclass
from typing import Literal

from app.domain.resume_schema import Bullet, ResumeData

ItemKind = Literal["project", "internship", "position"]


@dataclass(frozen=True)
class ResumeItem:
    kind: ItemKind
    id: str
    header: str  # one line the model reads, e.g. "Pathway RAG Chatbot (hackathon). Stack: ..."
    existing: list[str]  # visible bullets already on the resume


class ItemNotFoundError(Exception):
    """No project, internship or position with this id in the resume."""


def find_item(data: ResumeData, item_id: str) -> ResumeItem:
    for project in data.projects:
        if project.id == item_id:
            context = ", ".join(p for p in (project.context, project.contextDetail) if p)
            header = project.title + (f" ({context})" if context else "")
            if project.stack:
                header += f". Stack: {', '.join(project.stack)}"
            return ResumeItem("project", item_id, header, _visible(project.bullets))
    for internship in data.internships:
        if internship.id == item_id:
            header = f"{internship.role} at {internship.company}"
            return ResumeItem("internship", item_id, header, _visible(internship.bullets))
    for position in data.positions:
        if position.id == item_id:
            header = f"{position.role}, {position.org}"
            return ResumeItem("position", item_id, header, _visible(position.bullets))
    raise ItemNotFoundError(f"No project, internship or position with id '{item_id}'")


def _visible(bullets: list[Bullet]) -> list[str]:
    return [b.text for b in bullets if not b.hidden]


def find_bullet(data: ResumeData, bullet_id: str) -> tuple[ResumeItem, Bullet]:
    """The bullet with this id and the item it belongs to."""
    for section in (data.projects, data.internships, data.positions):
        for entry in section:
            for bullet in entry.bullets:
                if bullet.id == bullet_id:
                    return find_item(data, entry.id), bullet
    raise ItemNotFoundError(f"No bullet with id '{bullet_id}'")
