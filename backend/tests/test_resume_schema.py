import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.domain.resume_schema import (
    Basics,
    Bullet,
    CGPAGrade,
    Education,
    PercentageGrade,
    Project,
    ResumeData,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def test_lalit_fixture_validates() -> None:
    fixture_path = FIXTURES_DIR / "lalit.json"
    data = json.loads(fixture_path.read_text(encoding="utf-8"))
    resume = ResumeData.model_validate(data)

    assert resume.basics.name == "Lalit Yadav"
    assert resume.education[0].institution == "IIT Roorkee"
    assert isinstance(resume.education[0].grade, CGPAGrade)
    assert resume.education[0].grade.value == 8.1
    assert resume.projects[0].stack == ["LangChain", "Pathway", "FastAPI", "Docker"]
    assert len(resume.skills) == 3


def test_nasty_fixture_validates() -> None:
    fixture_path = FIXTURES_DIR / "nasty.json"
    data = json.loads(fixture_path.read_text(encoding="utf-8"))
    resume = ResumeData.model_validate(data)

    assert "$" in resume.basics.name
    assert isinstance(resume.education[0].grade, PercentageGrade)
    assert resume.education[0].grade.value == 98.75
    assert len(resume.projects[0].bullets) == 2


def test_summary_is_optional_and_length_limited() -> None:
    data = json.loads((FIXTURES_DIR / "lalit.json").read_text(encoding="utf-8"))
    assert ResumeData.model_validate(data).summary is None

    data["summary"] = "  Engineer who ships.  "
    assert ResumeData.model_validate(data).summary == "Engineer who ships."

    data["summary"] = "x" * 401
    with pytest.raises(ValidationError):
        ResumeData.model_validate(data)


def test_cgpa_cannot_exceed_scale() -> None:
    # 11 on a 10-point scale must fail
    with pytest.raises(ValidationError) as exc:
        CGPAGrade(value=11.0, scale=10.0)
    assert "CGPA value (11.0) cannot exceed scale (10.0)" in str(exc.value)

    # 4.5 on a 4-point scale must fail
    with pytest.raises(ValidationError) as exc:
        CGPAGrade(value=4.5, scale=4.0)
    assert "CGPA value (4.5) cannot exceed scale (4.0)" in str(exc.value)


def test_cgpa_scale_must_be_positive() -> None:
    with pytest.raises(ValidationError):
        CGPAGrade(value=8.0, scale=0.0)


def test_cgpa_cannot_be_negative() -> None:
    with pytest.raises(ValidationError):
        CGPAGrade(value=-1.0, scale=10.0)


def test_percentage_range_validation() -> None:
    # Valid percentage
    grade = PercentageGrade(value=87.5)
    assert grade.value == 87.5

    # > 100 must fail
    with pytest.raises(ValidationError):
        PercentageGrade(value=101.0)

    # < 0 must fail
    with pytest.raises(ValidationError):
        PercentageGrade(value=-0.5)


def test_grade_tagged_union_resolution() -> None:
    # Discriminated union parses 'cgpa'
    edu_cgpa = Education.model_validate(
        {
            "id": "e1",
            "institution": "Univ",
            "degree": "B.Tech",
            "grade": {"type": "cgpa", "value": 9.2, "scale": 10.0},
            "startYear": 2021,
            "endYear": 2025,
        }
    )
    assert isinstance(edu_cgpa.grade, CGPAGrade)
    assert edu_cgpa.grade.value == 9.2

    # Discriminated union parses 'percentage'
    edu_pct = Education.model_validate(
        {
            "id": "e2",
            "institution": "Univ",
            "degree": "B.Tech",
            "grade": {"type": "percentage", "value": 85.0},
            "startYear": 2021,
            "endYear": 2025,
        }
    )
    assert isinstance(edu_pct.grade, PercentageGrade)
    assert edu_pct.grade.value == 85.0

    # Missing discriminator 'type' or unknown type fails
    with pytest.raises(ValidationError):
        Education.model_validate(
            {
                "id": "e3",
                "institution": "Univ",
                "degree": "B.Tech",
                "grade": {"type": "letter", "value": "A+"},
                "startYear": 2021,
            }
        )


def test_missing_name_fails() -> None:
    with pytest.raises(ValidationError):
        Basics.model_validate(
            {
                "name": "",
                "email": "test@example.com",
                "phone": "1234567890",
                "location": "Delhi",
            }
        )

    with pytest.raises(ValidationError):
        Basics.model_validate(
            {
                "email": "test@example.com",
                "phone": "1234567890",
                "location": "Delhi",
            }
        )


def test_bad_email_fails() -> None:
    with pytest.raises(ValidationError):
        Basics.model_validate(
            {
                "name": "Lalit",
                "email": "not-an-email",
                "phone": "1234567890",
                "location": "Delhi",
            }
        )


def test_bad_url_fails() -> None:
    with pytest.raises(ValidationError):
        Basics.model_validate(
            {
                "name": "Lalit",
                "email": "lalit@example.com",
                "phone": "1234567890",
                "location": "Delhi",
                "links": [{"label": "GitHub", "url": "not-a-valid-url"}],
            }
        )


def test_project_optional_urls() -> None:
    # Empty string should normalize to None
    proj = Project.model_validate(
        {
            "id": "p1",
            "title": "My Project",
            "repo": "",
            "liveUrl": None,
        }
    )
    assert proj.repo is None
    assert proj.liveUrl is None

    # Invalid repo URL string should raise validation error
    with pytest.raises(ValidationError):
        Project.model_validate(
            {
                "id": "p2",
                "title": "Bad URL Project",
                "repo": "ftp:///invalid-url-path",
            }
        )


def test_bullet_source_literal() -> None:
    # Valid sources
    b_ai = Bullet(id="b1", text="Did something", source="ai")
    assert b_ai.source == "ai"

    b_man = Bullet(id="b2", text="Did something else", source="manual")
    assert b_man.source == "manual"

    # Invalid source
    with pytest.raises(ValidationError):
        Bullet.model_validate({"id": "b3", "text": "Something", "source": "other"})


def test_education_year_order() -> None:
    with pytest.raises(ValidationError) as exc:
        Education.model_validate(
            {
                "id": "edu_err",
                "institution": "IIT",
                "degree": "B.Tech",
                "startYear": 2025,
                "endYear": 2021,
            }
        )
    assert "cannot be earlier than startYear" in str(exc.value)


def test_json_schema_export() -> None:
    schema = ResumeData.export_schema()
    assert isinstance(schema, dict)
    assert schema["title"] == "ResumeData"
    assert "basics" in schema["properties"]
    assert "education" in schema["properties"]
    assert "$defs" in schema
    assert "CGPAGrade" in schema["$defs"]
    assert "PercentageGrade" in schema["$defs"]
