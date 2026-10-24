from pathlib import Path

import pytest

from app.services.template_registry import (
    TemplateConfigError,
    TemplateNotFoundError,
    TemplateRegistry,
)

VALID_META = """\
id: demo
name: Demo
ats: safe
version: "1.0.0"
max_bullet_chars: 100
"""


def make_template(root: Path, folder: str, meta: str, with_template: bool = True) -> None:
    (root / folder).mkdir(parents=True)
    (root / folder / "meta.yaml").write_text(meta, encoding="utf-8")
    if with_template:
        (root / folder / "template.tex.j2").write_text("x", encoding="utf-8")


def test_repo_registry_has_jake_ats() -> None:
    registry = TemplateRegistry()
    meta = registry.get("jake_ats")
    assert meta.ats == "safe"
    assert meta.max_bullet_chars == 100
    assert meta.version
    assert registry.template_path("jake_ats") == "jake_ats/template.tex.j2"


def test_unknown_template_raises() -> None:
    registry = TemplateRegistry()
    assert not registry.exists("nope")
    with pytest.raises(TemplateNotFoundError):
        registry.get("nope")


def test_loads_templates_from_custom_root(tmp_path: Path) -> None:
    make_template(tmp_path, "demo", VALID_META)
    registry = TemplateRegistry(tmp_path)
    assert [t.id for t in registry.list()] == ["demo"]


def test_folder_name_must_match_id(tmp_path: Path) -> None:
    make_template(tmp_path, "other", VALID_META)
    with pytest.raises(TemplateConfigError, match="must match folder"):
        TemplateRegistry(tmp_path)


def test_missing_template_file_is_rejected(tmp_path: Path) -> None:
    make_template(tmp_path, "demo", VALID_META, with_template=False)
    with pytest.raises(TemplateConfigError, match="missing"):
        TemplateRegistry(tmp_path)


def test_invalid_ats_badge_is_rejected(tmp_path: Path) -> None:
    make_template(tmp_path, "demo", VALID_META.replace("ats: safe", "ats: maybe"))
    with pytest.raises(TemplateConfigError):
        TemplateRegistry(tmp_path)
