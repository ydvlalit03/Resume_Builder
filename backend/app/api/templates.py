from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from app.api.deps import TemplateRegistryDep

router = APIRouter(prefix="/templates", tags=["templates"])


class TemplateSummary(BaseModel):
    id: str
    name: str
    ats: Literal["safe", "not_optimised"]
    version: str
    max_bullet_chars: int
    thumbnail: str | None
    description: str | None


@router.get("", response_model=list[TemplateSummary])
async def list_templates(registry: TemplateRegistryDep) -> list[TemplateSummary]:
    """List available templates with their ATS badge (F3)."""
    return [TemplateSummary.model_validate(t.model_dump()) for t in registry.list()]
