import json
from pathlib import Path
from typing import Any

import pytest

from app.domain.formatting import date_range, display_url, format_grade, month_year
from app.domain.layout import strip_hidden_bullets, visible_sections
from app.domain.resume_schema import CGPAGrade, PercentageGrade, ResumeData

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def load(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES_DIR / f"{name}.json").read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def lalit(**layout: Any) -> ResumeData:
    raw = load("lalit")
    raw["layout"] = {**raw["layout"], **layout}
    return ResumeData.model_validate(raw)


# ---------- visible_sections ----------


def test_default_order_for_lalit() -> None:
    assert visible_sections(lalit()) == [
        "education",
        "internships",
        "projects",
        "skills",
        "positions",
        "achievements",
        "interests",
    ]


def test_custom_order_is_respected() -> None:
    data = lalit(order=["projects", "education", "skills"])
    sections = visible_sections(data)
    assert sections[:3] == ["projects", "education", "skills"]


def test_sections_missing_from_order_are_appended_not_dropped() -> None:
    data = lalit(order=["projects"])
    sections = visible_sections(data)
    assert sections[0] == "projects"
    assert set(sections) == {
        "education",
        "internships",
        "projects",
        "skills",
        "positions",
        "achievements",
        "interests",
    }


def test_unknown_and_duplicate_names_are_ignored() -> None:
    data = lalit(order=["projects", "hobbies", "projects", "education"])
    sections = visible_sections(data)
    assert "hobbies" not in sections
    assert sections.count("projects") == 1


def test_hidden_sections_are_skipped() -> None:
    data = lalit(hidden=["internships", "interests"])
    sections = visible_sections(data)
    assert "internships" not in sections
    assert "interests" not in sections


def test_empty_sections_are_skipped() -> None:
    raw = load("lalit")
    raw["achievements"] = []
    raw["interests"] = []
    sections = visible_sections(ResumeData.model_validate(raw))
    assert "achievements" not in sections
    assert "interests" not in sections


def test_education_shown_when_only_schooling_exists() -> None:
    raw = load("lalit")
    raw["education"] = []
    assert "education" in visible_sections(ResumeData.model_validate(raw))


# ---------- strip_hidden_bullets ----------


def test_hidden_bullets_removed_and_input_not_mutated() -> None:
    raw = load("lalit")
    raw["projects"][0]["bullets"][0]["hidden"] = True
    raw["internships"][0]["bullets"][1]["hidden"] = True
    data = ResumeData.model_validate(raw)

    visible = strip_hidden_bullets(data)

    assert [b.id for b in visible.projects[0].bullets] == ["b_prj_2"]
    assert [b.id for b in visible.internships[0].bullets] == ["b_int_1"]
    # Hidden bullets are still stored on the original document (HLD §5.1).
    assert len(data.projects[0].bullets) == 2
    assert len(data.internships[0].bullets) == 2


# ---------- formatting ----------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2025-05", "May 2025"),
        ("2024-12", "Dec 2024"),
        ("2025", "2025"),
        ("Present", "Present"),
        ("2025-13", "2025-13"),
        (None, ""),
        ("", ""),
    ],
)
def test_month_year(value: str | None, expected: str) -> None:
    assert month_year(value) == expected


def test_date_range() -> None:
    assert date_range("2025-01", "2025-03") == "Jan 2025 -- Mar 2025"
    assert date_range("2025-01", None) == "Jan 2025 -- Present"
    assert date_range("2024-08", "Present") == "Aug 2024 -- Present"
    assert date_range(None, "2025-03") == "Mar 2025"
    assert date_range(None, None) == ""


def test_format_grade_keeps_cgpa_and_percentage_distinct() -> None:
    assert format_grade(CGPAGrade(value=8.1, scale=10)) == "CGPA: 8.1/10"
    assert format_grade(CGPAGrade(value=3.75, scale=4)) == "CGPA: 3.75/4"
    assert format_grade(PercentageGrade(value=87)) == "87%"
    assert format_grade(None) == ""


def test_display_url() -> None:
    assert display_url("https://github.com/ydvlalit03") == "github.com/ydvlalit03"
    assert display_url("http://www.example.com/x/") == "example.com/x"
    assert display_url(None) == ""
