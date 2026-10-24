"""Template registry: templates are files in the repo, not DB rows (HLD §5.2, §12).

Each template lives in `app/templates/<id>/` with:
  - meta.yaml         name, ATS badge, max bullet chars, version
  - template.tex.j2   the Jinja2 LaTeX template
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
META_FILENAME = "meta.yaml"
TEMPLATE_FILENAME = "template.tex.j2"


class TemplateNotFoundError(Exception):
    """Raised when a template id is not in the registry."""


class TemplateConfigError(Exception):
    """Raised at startup when a template folder is malformed."""


class TemplateMeta(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(..., pattern=r"^[a-z0-9_]+$")
    name: str = Field(..., min_length=1)
    ats: Literal["safe", "not_optimised"]
    version: str = Field(..., min_length=1)
    max_bullet_chars: int = Field(..., gt=0)
    thumbnail: str | None = None
    description: str | None = None


class TemplateRegistry:
    def __init__(self, root: Path = TEMPLATES_DIR) -> None:
        self.root = root
        self._templates = self._load(root)

    @staticmethod
    def _load(root: Path) -> dict[str, TemplateMeta]:
        templates: dict[str, TemplateMeta] = {}
        for meta_path in sorted(root.glob(f"*/{META_FILENAME}")):
            folder = meta_path.parent
            raw = yaml.safe_load(meta_path.read_text(encoding="utf-8"))
            try:
                meta = TemplateMeta.model_validate(raw)
            except ValueError as exc:
                raise TemplateConfigError(f"Invalid {meta_path}: {exc}") from exc
            if meta.id != folder.name:
                raise TemplateConfigError(
                    f"{meta_path}: id '{meta.id}' must match folder name '{folder.name}'"
                )
            if not (folder / TEMPLATE_FILENAME).is_file():
                raise TemplateConfigError(f"{folder} is missing {TEMPLATE_FILENAME}")
            templates[meta.id] = meta
        return templates

    def list(self) -> list[TemplateMeta]:
        return list(self._templates.values())

    def exists(self, template_id: str) -> bool:
        return template_id in self._templates

    def get(self, template_id: str) -> TemplateMeta:
        try:
            return self._templates[template_id]
        except KeyError:
            raise TemplateNotFoundError(f"Template '{template_id}' not found") from None

    def template_path(self, template_id: str) -> str:
        """Loader-relative path of the template file (Jinja2 always uses '/')."""
        return f"{self.get(template_id).id}/{TEMPLATE_FILENAME}"


@lru_cache
def get_template_registry() -> TemplateRegistry:
    return TemplateRegistry()
