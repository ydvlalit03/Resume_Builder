"""Resume JSON -> .tex string (HLD §7.2, the security-critical path).

  validated ResumeData
    -> apply layout (order, hidden sections, hidden bullets)
    -> Jinja2 render, every ((( value ))) escaped through finalize
    -> .tex string

Safe by default: a template author cannot forget to escape, because escaping is not
opt-in. The only way to skip it is a value of type LatexSafe, which only our own filters
(e.g. `latex_url`) produce.
"""

from functools import lru_cache
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from app.domain.formatting import date_range, display_url, format_grade, month_year
from app.domain.latex_escape import latex_escape, latex_url
from app.domain.layout import strip_hidden_bullets, visible_sections
from app.domain.resume_schema import ResumeData
from app.services.template_registry import TemplateRegistry, get_template_registry


class LatexSafe(str):
    """A string that is already valid LaTeX and must not be escaped again.

    Any str operation (concatenation, `~`, slicing) returns a plain str, which finalize
    escapes again. So mixing safe and unsafe text fails closed, not open.
    """


def _finalize(value: Any) -> str:
    if isinstance(value, LatexSafe):
        return value
    return latex_escape(value)


def _latex_url_filter(value: Any) -> LatexSafe:
    # URLs inside \href{} need their own escaping (HLD §7.2); plain latex_escape would
    # turn '_' into '\_' and break the link.
    return LatexSafe(latex_url(value))


def create_jinja_env(registry: TemplateRegistry) -> Environment:
    env = Environment(
        loader=FileSystemLoader(registry.root),
        # LaTeX is full of { } and %, so use delimiters that never clash with it.
        block_start_string="((*",
        block_end_string="*))",
        variable_start_string="(((",
        variable_end_string=")))",
        comment_start_string="((#",
        comment_end_string="#))",
        finalize=_finalize,
        autoescape=False,  # HTML escaping is wrong for LaTeX; finalize does our escaping.
        undefined=StrictUndefined,  # a typo in a template is an error, not an empty string
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
    )
    env.filters["latex_url"] = _latex_url_filter
    env.filters["month_year"] = month_year
    env.filters["date_range"] = date_range
    env.filters["grade"] = format_grade
    env.filters["display_url"] = display_url
    return env


def build_context(data: ResumeData) -> dict[str, Any]:
    visible = strip_hidden_bullets(data)
    return {"resume": visible, "sections": visible_sections(visible)}


class RenderService:
    def __init__(self, registry: TemplateRegistry) -> None:
        self.registry = registry
        self.env = create_jinja_env(registry)

    def render_tex(self, template_id: str, data: ResumeData) -> str:
        """Raises TemplateNotFoundError if the template id is unknown."""
        template = self.env.get_template(self.registry.template_path(template_id))
        return template.render(build_context(data))


@lru_cache
def get_render_service() -> RenderService:
    return RenderService(get_template_registry())
