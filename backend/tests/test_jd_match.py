"""Explainable JD match (T5.1): extraction, grounding, matching, scoring, API."""

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.adapters.llm_client import LLMUnavailableError
from app.config import Settings, get_settings
from app.domain.jd_match import JDSkill, grounded, lexicon_skills, match, merge_skills
from app.domain.resume_schema import ResumeData
from tests.fakes import FakeLLMClient

FIXTURES = Path(__file__).parent / "fixtures"

JD = """Machine Learning Engineer Intern

What you'll do:
- Build retrieval-augmented generation (RAG) services in Python with LangChain
- Deploy APIs with FastAPI and Docker on AWS
- Run A/B testing on ranking changes

Requirements:
- Strong Python and SQL
- Experience with PyTorch

Nice to have:
- Kubernetes, Kafka
- React for internal dashboards
"""


def lalit() -> dict[str, Any]:
    return json.loads((FIXTURES / "lalit.json").read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def by_name(skills: list[JDSkill]) -> dict[str, str]:
    return {s.name: s.importance for s in skills}


# ------------------------------------------------------------------ extraction


def test_lexicon_skills_take_importance_from_their_section() -> None:
    skills = by_name(lexicon_skills(JD))
    assert skills["Python"] == "required"
    assert skills["PyTorch"] == "required"
    assert skills["RAG"] == "required"  # found through the long-form alias
    assert skills["Kubernetes"] == "preferred"
    assert skills["Apache Kafka"] == "preferred"
    assert skills["React"] == "preferred"


def test_headings_without_colons_are_recognised() -> None:
    # Seen in the first live run: "Nice to have" (no colon, not Title Case) was ignored.
    jd = "Requirements\n- Python\n\nNice to have\n- Kubernetes, Airflow\n"
    assert by_name(lexicon_skills(jd)) == {
        "Python": "required",
        "Kubernetes": "preferred",
        "Apache Airflow": "preferred",
    }


def test_a_sentence_is_not_a_heading() -> None:
    jd = "Requirements\nIt is nice to have fun at work, but you need Docker.\n"
    assert by_name(lexicon_skills(jd)) == {"Docker": "preferred"}  # inline cue only


def test_either_or_is_one_skill_satisfied_by_any_option() -> None:
    skills = lexicon_skills("Requirements\n- Hands-on PyTorch or TensorFlow\n- AWS/GCP\n")
    assert [(s.name, s.alternatives) for s in skills] == [
        ("PyTorch or TensorFlow", ("PyTorch", "TensorFlow")),
        ("AWS or Google Cloud", ("AWS", "Google Cloud")),
    ]
    statuses = {
        m.skill.name: m.status for m in match(ResumeData.model_validate(lalit()), skills).skills
    }
    assert statuses["PyTorch or TensorFlow"] == "listed"  # PyTorch is in the skills section
    assert statuses["AWS or Google Cloud"] == "missing"


def test_a_term_asked_for_alone_replaces_its_group() -> None:
    skills = lexicon_skills("Requirements\n- PyTorch or TensorFlow\n- Production PyTorch\n")
    assert [s.name for s in skills] == ["PyTorch"]


def test_inline_plus_marks_one_line_preferred() -> None:
    skills = by_name(lexicon_skills("Requirements:\n- Python\n- Docker is a plus\n"))
    assert skills == {"Python": "required", "Docker": "preferred"}


def test_required_mention_wins_over_a_preferred_one() -> None:
    jd = "Nice to have:\n- Docker\nRequirements:\n- Docker and Linux\n"
    assert by_name(lexicon_skills(jd))["Docker"] == "required"


def test_english_words_are_not_tech() -> None:
    jd = "You will react quickly to incidents and go the extra mile.\nRequirements:\n- Python"
    assert by_name(lexicon_skills(jd)) == {"Python": "required"}


def test_jd_evidence_is_the_line() -> None:
    skill = next(s for s in lexicon_skills(JD) if s.name == "PyTorch")
    assert skill.jd_evidence == "Experience with PyTorch"


@pytest.mark.parametrize(
    ("quote", "ok"),
    [
        ("Run A/B testing on ranking changes", True),
        ("run a/b   TESTING on ranking", True),  # case and spacing do not matter
        ("Build retrieval\u2011augmented generation", True),  # non-breaking hyphen
        ("Experience with Spark", False),  # invented
        ("ok", False),  # too short to mean anything
    ],
)
def test_grounding(quote: str, ok: bool) -> None:
    assert grounded(quote, JD) is ok


def test_llm_skill_repeating_a_known_one_is_skipped() -> None:
    lex = lexicon_skills("Requirements\n- Kaggle\n- PyTorch or TensorFlow\n")
    extra = [
        JDSkill("Kaggle competitions", "preferred", "x", "llm"),
        JDSkill("TensorFlow", "required", "x", "llm"),
    ]
    assert [s.name for s in merge_skills(lex, extra)] == ["Kaggle", "PyTorch or TensorFlow"]


def test_merge_maps_llm_names_to_lexicon_and_adds_new_ones() -> None:
    lex = lexicon_skills(JD)
    extra = [
        JDSkill("postgres", "required", "x", "llm"),  # alias of a lexicon term not in the JD
        JDSkill("kubernetes", "required", "x", "llm"),  # upgrades preferred -> required
        JDSkill("A/B testing", "required", "Run A/B testing", "llm"),
    ]
    merged = by_name(merge_skills(lex, extra))
    assert merged["PostgreSQL"] == "required"
    assert merged["Kubernetes"] == "required"
    assert merged["A/B testing"] == "required"
    assert len(merged) == len(lex) + 2


# ------------------------------------------------------------------ matching


def test_statuses_points_and_score_are_explainable() -> None:
    data = ResumeData.model_validate(lalit())
    result = match(data, lexicon_skills(JD))
    status = {m.skill.name: m for m in result.skills}

    assert status["LangChain"].status == "demonstrated"
    assert status["LangChain"].evidence[0].where == "Projects · Pathway RAG Chatbot"
    assert status["PyTorch"].status == "listed"  # only in the skills section
    assert status["PyTorch"].points == 1.5  # required (2) x listed (0.75)
    assert status["AWS"].status == "missing"
    assert status["AWS"].points == 0
    assert status["Kubernetes"].weight == 1.0  # preferred
    assert result.points == sum(m.points for m in result.skills)
    assert result.possible == sum(m.weight for m in result.skills)
    assert result.score == round(100 * result.points / result.possible)
    # Missing first, most important first: the things to fix.
    assert result.skills[0].status == "missing" and result.skills[0].skill.name == "AWS"


def test_hidden_bullets_and_sections_do_not_count() -> None:
    raw = lalit()
    for b in raw["projects"][0]["bullets"]:
        b["hidden"] = True
    raw["projects"][0]["stack"] = []
    raw["projects"][0]["title"] = "Sports chatbot"
    raw["layout"]["hidden"] = ["skills"]
    skills = [JDSkill("LangChain", "required", "x", "lexicon")]

    result = match(ResumeData.model_validate(raw), skills)

    assert result.skills[0].status == "missing"


def test_free_text_skill_matches_whole_words_in_bullets() -> None:
    raw = lalit()
    raw["projects"][0]["bullets"][0]["text"] = "Ran A/B testing on retrieval ranking."
    skills = [
        JDSkill("A/B testing", "required", "Run A/B testing", "llm"),
        JDSkill("time-series forecasting", "preferred", "x", "llm"),
    ]
    statuses = {
        m.skill.name: m.status for m in match(ResumeData.model_validate(raw), skills).skills
    }
    assert statuses == {"A/B testing": "demonstrated", "time-series forecasting": "missing"}


def test_empty_jd_scores_zero() -> None:
    assert match(ResumeData.model_validate(lalit()), []).score == 0


# ------------------------------------------------------------------ API


@pytest.fixture
def resume_id(client: TestClient) -> str:
    resp = client.post("/api/v1/resumes", json={"title": "ML", "role_label": "ML", "data": lalit()})
    return str(resp.json()["id"])


def post_match(client: TestClient, resume_id: str, **extra: Any) -> Any:
    return client.post("/api/v1/match", json={"resume_id": resume_id, "jd_text": JD, **extra})


@pytest.mark.integration
def test_api_adds_grounded_llm_skills_and_drops_invented_ones(
    client: TestClient, resume_id: str, fake_llm: FakeLLMClient
) -> None:
    fake_llm.answer(
        {
            "skills": [
                {
                    "name": "A/B testing",
                    "importance": "required",
                    "evidence": "Run A/B testing on ranking changes",
                },
                {"name": "Spark", "importance": "required", "evidence": "Experience with Spark"},
                {
                    "name": "PyTorch",
                    "importance": "required",
                    "evidence": "Experience with PyTorch",
                },
            ]
        }
    )

    resp = post_match(client, resume_id)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    names = {s["name"]: s for s in body["skills"]}
    assert names["A/B testing"]["source"] == "llm"
    assert names["A/B testing"]["status"] == "missing"
    assert "Spark" not in names
    assert body["dropped"] == ["Spark"]
    assert body["llm_used"] is True
    assert body["generation_id"] is not None
    assert body["counts"]["missing"] == sum(s["status"] == "missing" for s in body["skills"])
    assert 0 < body["score"] < 100
    assert "Job description" in fake_llm.calls[0][0]


@pytest.mark.integration
def test_api_falls_back_to_the_lexicon_when_ai_fails(
    client: TestClient, resume_id: str, fake_llm: FakeLLMClient
) -> None:
    fake_llm.answer(LLMUnavailableError("down"))

    body = post_match(client, resume_id).json()

    assert body["llm_used"] is False
    assert body["note"].startswith("AI unavailable")
    assert {s["name"] for s in body["skills"]} >= {"Python", "LangChain", "AWS"}


@pytest.mark.integration
def test_api_lexicon_only_makes_no_ai_call(
    client: TestClient, resume_id: str, fake_llm: FakeLLMClient
) -> None:
    body = post_match(client, resume_id, use_llm=False).json()
    assert fake_llm.calls == []
    assert body["llm_used"] is False


@pytest.mark.integration
def test_api_respects_the_daily_cap(
    client: TestClient, resume_id: str, fake_llm: FakeLLMClient
) -> None:
    client.app.dependency_overrides[get_settings] = lambda: Settings(ai_daily_call_cap=0)  # type: ignore[attr-defined]

    body = post_match(client, resume_id).json()

    assert fake_llm.calls == []
    assert body["note"].startswith("Daily AI limit")


@pytest.mark.integration
def test_api_unknown_resume_is_404(client: TestClient) -> None:
    resp = post_match(client, "00000000-0000-4000-8000-000000000000")
    assert resp.status_code == 404


@pytest.mark.integration
def test_api_short_jd_is_422(client: TestClient, resume_id: str) -> None:
    resp = client.post("/api/v1/match", json={"resume_id": resume_id, "jd_text": "Python dev"})
    assert resp.status_code == 422
