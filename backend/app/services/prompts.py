"""Versioned prompt files (app/prompts/*.yaml), rendered with Jinja2.

Prompts live in files, not in code, so a wording change is a reviewed diff with a new
version name, and every ai_generations row records which version produced it.
"""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from jinja2 import Environment, StrictUndefined, Template

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"

# Plain text out, so no HTML autoescaping. StrictUndefined: a typo in a variable name
# fails loudly instead of silently sending an empty string to the model.
_env = Environment(undefined=StrictUndefined, autoescape=False, keep_trailing_newline=False)


@dataclass(frozen=True)
class Prompt:
    version: str
    system: str
    templates: dict[str, Template]

    def render(self, part: str, **variables: Any) -> str:
        return self.templates[part].render(**variables).strip()


@lru_cache
def load_prompt(name: str) -> Prompt:
    raw = yaml.safe_load((PROMPTS_DIR / f"{name}.yaml").read_text(encoding="utf-8"))
    version = str(raw.pop("version"))
    if version != name:
        raise ValueError(f"prompts/{name}.yaml declares version '{version}'")
    system = str(raw.pop("system")).strip()
    return Prompt(version, system, {k: _env.from_string(str(v)) for k, v in raw.items()})
