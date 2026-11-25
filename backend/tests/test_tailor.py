"""Tailor proposals (T5.2): paths, skill reordering, fact-checked edits, API."""

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.adapters.llm_client import LLMBadOutputError, LLMUnavailableError
from app.config import Settings, get_settings
from app.domain.jd_match import JDSkill
from app.domain.resume_schema import ResumeData
from app.domain.tailor import EditPathError, skills_reorders, targets, value_at, with_edits
from tests.fakes import FakeLLMClient

FIXTURES = Path(__file__).parent / "fixtures"

JD = """Machine Learning Engineer Intern

Requirements:
- Python and PyTorch
- Retrieval-augmented generation with LangChain
- Docker and PostgreSQL

Nice to have:
- Git
"""


def lalit() -> dict[str, Any]:
    return json.loads((FIXTURES / "lalit.json").read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def data(raw: dict[str, Any] | None = None) -> ResumeData:
    return ResumeData.model_validate(raw or lalit())


# ------------------------------------------------------------------ domain


def test_targets_are_visible_bullets_with_stable_id_paths() -> None:
    raw = lalit()
    raw["internships"][0]["bullets"][1]["hidden"] = True
    found = targets(data(raw))

    assert found["b_prj_2"].path == "projects[prj_1].bullets[b_prj_2].text"
    assert found["b_int_1"].path == "internships[intern_1].bullets[b_int_1].text"
    assert (
        found["b_pos_1"].where
        == "Positions · Technical Coordinator, Software Development Club, IIT Roorkee"
    )
    assert "b_int_2" not in found  # hidden: not printed, not tailored
    assert "summary" not in found  # the fixture has none


def test_a_bullet_may_only_use_its_own_entry() -> None:
    source = targets(data())["b_int_1"].source
    assert "Machine Learning Intern at Acme AI Labs" in source
    assert "LangChain" not in source  # that is the project's stack, not the internship's


def test_summary_is_a_target_unless_hidden() -> None:
    raw = lalit()
    raw["summary"] = "ML engineer building retrieval systems."
    assert targets(data(raw))["summary"].path == "summary"
    assert "LangChain" in targets(data(raw))["summary"].source  # anything printed
    raw["layout"]["hidden"] = ["summary"]
    assert "summary" not in targets(data(raw))


def test_with_edits_writes_paths_without_mutating() -> None:
    raw = lalit()
    original = copy.deepcopy(raw)
    out = with_edits(
        raw,
        [
            ("projects[prj_1].bullets[b_prj_1].text", "Shipped a RAG service."),
            ("skills[sk_tools].items", ["PostgreSQL", "Docker"]),
            ("summary", "Hi."),
        ],
    )
    assert raw == original
    assert value_at(out, "projects[prj_1].bullets[b_prj_1].text") == "Shipped a RAG service."
    assert value_at(out, "skills[sk_tools].items") == ["PostgreSQL", "Docker"]
    assert out["summary"] == "Hi."


@pytest.mark.parametrize(
    "path",
    [
        "projects[prj_9].bullets[b_prj_1].text",
        "projects[prj_1].bullets[b_nope].text",
        "skills[sk_nope].items",
        "basics.email",  # not editable
    ],
)
def test_bad_paths_are_rejected(path: str) -> None:
    with pytest.raises(EditPathError):
        with_edits(lalit(), [(path, "x")])


def test_skills_reorder_puts_required_then_preferred_first() -> None:
    skills = [
        JDSkill("PostgreSQL", "required", "x", "lexicon"),
        JDSkill("Git", "preferred", "x", "lexicon"),
        JDSkill("PyTorch", "required", "x", "lexicon"),
    ]
    by_path = {r.path: r for r in skills_reorders(data(), skills)}

    tools = by_path["skills[sk_tools].items"]
    assert tools.before == ["Docker", "PostgreSQL", "Git", "Linux", "Tectonic"]
    assert tools.after == ["PostgreSQL", "Git", "Docker", "Linux", "Tectonic"]
    assert sorted(tools.after) == sorted(tools.before)  # same items, nothing invented
    assert by_path["skills[sk_frameworks].items"].after[0] == "PyTorch"
    assert "skills[sk_lang].items" not in by_path  # no JD skill there: unchanged


def test_skills_already_in_order_need_no_edit() -> None:
    assert skills_reorders(data(), [JDSkill("Docker", "required", "x", "lexicon")]) == []


# ------------------------------------------------------------------ API


@pytest.fixture
def make_resume(client: TestClient) -> Any:
    def make(raw: dict[str, Any] | None = None) -> str:
        resp = client.post(
            "/api/v1/resumes", json={"title": "ML", "role_label": "ML", "data": raw or lalit()}
        )
        return str(resp.json()["id"])

    return make


def post_tailor(client: TestClient, resume_id: str) -> Any:
    return client.post("/api/v1/tailor", json={"resume_id": resume_id, "jd_text": JD})


def edits_by_path(body: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {e["path"]: e for e in body["edits"]}


B_PRJ_1 = "projects[prj_1].bullets[b_prj_1].text"
B_PRJ_2 = "projects[prj_1].bullets[b_prj_2].text"
B_INT_1 = "internships[intern_1].bullets[b_int_1].text"

GOOD_PRJ_1 = (
    "Built a real-time retrieval-augmented generation (RAG) service "
    "with Pathway for live sports updates."
)


@pytest.mark.integration
def test_proposal_has_paths_before_after_and_scores(
    client: TestClient, make_resume: Any, fake_llm: FakeLLMClient
) -> None:
    fake_llm.answer(
        {
            "edits": [
                {"target": "b_prj_1", "after": GOOD_PRJ_1, "reason": "JD asks for RAG."},
                {"target": "b_nope", "after": "Built things.", "reason": "?"},  # unknown id
                {"target": "b_prj_1", "after": "Second edit of the same line.", "reason": ""},
            ]
        },
        {
            "edits": [
                {"target": "b_prj_1", "after": GOOD_PRJ_1, "reason": "JD asks for RAG."},
                # Same as before (modulo case and the full stop): not an edit.
                {
                    "target": "b_pos_1",
                    "after": "mentored 40+ freshers on Git workflows, Python backend "
                    "development, and containerization",
                    "reason": "",
                },
            ]
        },
    )
    resume_id = make_resume()

    resp = post_tailor(client, resume_id)

    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert len(fake_llm.calls) == 2  # the unknown id triggered one re-prompt
    assert '"b_nope" is not a target id' in fake_llm.calls[1][0]
    edits = edits_by_path(body)
    bullet = edits[B_PRJ_1]
    assert bullet["kind"] == "bullet"
    assert bullet["where"] == "Projects · Pathway RAG Chatbot"
    assert bullet["before"].startswith("Developed a real-time streaming RAG service")
    assert bullet["after"] == GOOD_PRJ_1
    assert bullet["violations_fixed"] == [] and bullet["warnings"] == []
    assert "internships[intern_1].bullets" not in " ".join(edits)
    assert "positions[pos_1].bullets[b_pos_1].text" not in edits  # unchanged: dropped
    # Skill reorder edits come with every proposal; no model involved.
    assert edits["skills[sk_frameworks].items"]["after"][:2] == ["PyTorch", "LangChain"]
    assert [e["edit_id"] for e in body["edits"]] == [f"e{i}" for i in range(1, len(edits) + 1)]
    assert body["status"] == "pending"
    assert body["base_version"] == 1
    assert body["score_after"] >= body["score_before"] > 0

    again = client.get(f"/api/v1/tailor/{body['id']}")
    assert again.status_code == 200
    assert again.json() == body
    # The resume itself is untouched.
    assert client.get(f"/api/v1/resumes/{resume_id}").json()["version"] == 1


@pytest.mark.integration
def test_tech_from_another_entry_is_reprompted_then_removed(
    client: TestClient, make_resume: Any, fake_llm: FakeLLMClient
) -> None:
    # LangChain is the project's stack; the internship never mentions it.
    sneaky = (
        "Built an automated retrieval-augmented document pipeline with LangChain indexing 50k+ "
        "papers with sub-second search latency."
    )
    fake_llm.answer(
        {"edits": [{"target": "b_int_1", "after": sneaky, "reason": "JD asks for LangChain."}]},
        {"edits": [{"target": "b_int_1", "after": sneaky, "reason": "JD asks for LangChain."}]},
    )

    body = post_tailor(client, make_resume()).json()

    assert 'mentions "LangChain", which that entry never mentions' in fake_llm.calls[1][0]
    edit = edits_by_path(body)[B_INT_1]
    assert "LangChain" not in edit["after"]
    assert edit["violations_fixed"] == [{"kind": "tech", "term": "LangChain", "action": "removed"}]


@pytest.mark.integration
def test_invented_numbers_become_placeholders_and_dropped_numbers_warn(
    client: TestClient, make_resume: Any, fake_llm: FakeLLMClient
) -> None:
    invented = (
        "Architected async REST APIs in FastAPI handling 500+ concurrent websocket connections."
    )
    dropped = "Built a document retrieval pipeline over research papers with fast search."
    answer = {
        "edits": [
            {"target": "b_prj_2", "after": invented, "reason": "REST APIs"},
            {"target": "b_int_1", "after": dropped, "reason": "retrieval"},
        ]
    }
    fake_llm.answer(answer, answer)

    body = post_tailor(client, make_resume()).json()

    retry = fake_llm.calls[1][0]
    assert 'adds the number "500"' in retry
    assert "[b_int_1] drops a number" in retry
    edits = edits_by_path(body)
    assert "[X]" in edits[B_PRJ_2]["after"]
    start, end = edits[B_PRJ_2]["placeholders"][0]
    assert edits[B_PRJ_2]["after"][start:end] == "[X]"
    assert "dropped_number" in edits[B_INT_1]["warnings"]


@pytest.mark.integration
def test_summary_edit_explains_skills_gained_and_lost(
    client: TestClient, make_resume: Any, fake_llm: FakeLLMClient
) -> None:
    raw = lalit()
    raw["summary"] = "ML engineer who writes SQL and builds retrieval systems."
    fake_llm.answer(
        {
            "edits": [
                {
                    "target": "summary",
                    "after": "ML engineer building retrieval systems with PyTorch and LangChain.",
                    "reason": "JD asks for PyTorch.",
                }
            ]
        }
    )

    body = post_tailor(client, make_resume(raw)).json()

    edit = edits_by_path(body)["summary"]
    assert edit["kind"] == "summary"
    assert edit["skills_gained"] == ["PyTorch"]  # was only in the skills section
    assert edit["skills_lost"] == []  # SQL is not in this JD
    assert len(fake_llm.calls) == 1  # PyTorch is printed in skills: allowed in a summary


@pytest.mark.integration
def test_no_edits_still_returns_a_proposal_with_a_note(
    client: TestClient, make_resume: Any, fake_llm: FakeLLMClient
) -> None:
    fake_llm.answer({"edits": []})
    body = post_tailor(client, make_resume()).json()
    assert body["note"] == "The model found no line worth changing for this job."
    assert {e["kind"] for e in body["edits"]} == {"skills_order"}


@pytest.mark.integration
def test_daily_cap_is_429_and_stores_nothing(
    client: TestClient, make_resume: Any, fake_llm: FakeLLMClient
) -> None:
    client.app.dependency_overrides[get_settings] = lambda: Settings(ai_daily_call_cap=0)  # type: ignore[attr-defined]
    resp = post_tailor(client, make_resume())
    assert resp.status_code == 429
    assert fake_llm.calls == []


@pytest.mark.integration
def test_model_down_is_503(client: TestClient, make_resume: Any, fake_llm: FakeLLMClient) -> None:
    fake_llm.answer(LLMUnavailableError("down"))
    assert post_tailor(client, make_resume()).status_code == 503


@pytest.mark.integration
def test_unknown_ids_are_404_and_short_jd_is_422(client: TestClient, make_resume: Any) -> None:
    missing = "00000000-0000-4000-8000-000000000000"
    assert post_tailor(client, missing).status_code == 404
    resp = client.get(f"/api/v1/tailor/{missing}")
    assert resp.status_code == 404
    assert resp.json()["type"] == "tailor_proposal_not_found"
    short = client.post("/api/v1/tailor", json={"resume_id": make_resume(), "jd_text": "ML"})
    assert short.status_code == 422


@pytest.mark.integration
def test_echoed_line_prefix_is_stripped(
    client: TestClient, make_resume: Any, fake_llm: FakeLLMClient
) -> None:
    # Seen live: the model copied the prompt's "- [b_prj_1] " into "after".
    fake_llm.answer({"edits": [{"target": "[b_prj_1]", "after": f"- [b_prj_1] {GOOD_PRJ_1}"}]})
    body = post_tailor(client, make_resume()).json()
    assert edits_by_path(body)[B_PRJ_1]["after"] == GOOD_PRJ_1
    assert len(fake_llm.calls) == 1


@pytest.mark.integration
def test_unusable_reprompt_keeps_the_checked_first_answer(
    client: TestClient, make_resume: Any, fake_llm: FakeLLMClient
) -> None:
    # Seen live: Groq's schema validation sometimes fails on the second call.
    too_long = GOOD_PRJ_1 + " Indexed live sports event updates in real time with low latency."
    fake_llm.answer(
        {"edits": [{"target": "b_prj_1", "after": too_long, "reason": "RAG"}]},
        LLMBadOutputError("groq answer did not match the schema"),
    )
    resp = post_tailor(client, make_resume())
    assert resp.status_code == 201
    assert edits_by_path(resp.json())[B_PRJ_1]["warnings"] == ["too_long"]


@pytest.mark.integration
def test_reprompt_only_replaces_the_broken_edits(
    client: TestClient, make_resume: Any, fake_llm: FakeLLMClient
) -> None:
    # Seen live: the re-prompt came back with no edits at all, losing the good ones.
    fine = "Optimized quantized sentence-transformer models, boosting recall@5 by [X%]."
    with_docker = "Mentored 40+ freshers on Git, Python backend development and Docker."
    fake_llm.answer(
        {
            "edits": [
                {"target": "b_pos_1", "after": with_docker, "reason": "Docker"},
                {"target": "b_int_2", "after": fine, "reason": "recall"},
            ]
        },
        {"edits": []},  # the broken one is left out, as the retry prompt allows
    )

    body = post_tailor(client, make_resume()).json()

    assert "Answer with fixed versions of only those edits" in fake_llm.calls[1][0]
    edits = edits_by_path(body)
    assert edits["internships[intern_1].bullets[b_int_2].text"]["after"] == fine
    assert "positions[pos_1].bullets[b_pos_1].text" not in edits


# ------------------------------------------------------------------ apply (T5.3)

FINE_INT_2 = "Optimized quantized sentence-transformer models, boosting recall@5 by [X%]."
B_INT_2 = "internships[intern_1].bullets[b_int_2].text"


@pytest.fixture
def proposal(client: TestClient, make_resume: Any, fake_llm: FakeLLMClient) -> dict[str, Any]:
    fake_llm.answer(
        {
            "edits": [
                {"target": "b_prj_1", "after": GOOD_PRJ_1, "reason": "RAG"},
                {"target": "b_int_2", "after": FINE_INT_2, "reason": "recall"},
            ]
        }
    )
    body: dict[str, Any] = post_tailor(client, make_resume()).json()
    return body


def ids(body: dict[str, Any]) -> dict[str, str]:
    return {e["path"]: e["edit_id"] for e in body["edits"]}


def apply(client: TestClient, proposal_id: str, **body: Any) -> Any:
    return client.post(f"/api/v1/tailor/{proposal_id}/apply", json=body)


@pytest.mark.integration
def test_apply_creates_a_new_version_and_leaves_the_original(
    client: TestClient, proposal: dict[str, Any]
) -> None:
    e = ids(proposal)
    accepted = [e[B_PRJ_1], e["skills[sk_frameworks].items"]]

    resp = apply(client, proposal["id"], accepted_edit_ids=accepted)

    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["applied"] == accepted and body["skipped"] == []
    new = client.get(f"/api/v1/resumes/{body['resume']['id']}").json()
    assert new["title"] == "ML (tailored)"
    assert new["duplicated_from"] == proposal["resume_id"]
    assert new["data"]["projects"][0]["bullets"][0]["text"] == GOOD_PRJ_1
    assert new["data"]["skills"][1]["items"][:2] == ["PyTorch", "LangChain"]
    assert new["data"]["internships"][0]["bullets"][1]["text"].startswith("Tuned")  # rejected
    old = client.get(f"/api/v1/resumes/{proposal['resume_id']}").json()
    assert old["data"]["projects"][0]["bullets"][0]["text"].startswith("Developed")
    assert body["proposal"]["status"] == "applied"
    assert body["proposal"]["applied_resume_id"] == new["id"]

    again = apply(client, proposal["id"], accepted_edit_ids=accepted)
    assert again.status_code == 409


@pytest.mark.integration
def test_apply_uses_the_users_own_wording(client: TestClient, proposal: dict[str, Any]) -> None:
    e = ids(proposal)
    mine = "Optimized   quantized models, lifting recall@5 by [X%]."
    body = apply(
        client,
        proposal["id"],
        accepted_edit_ids=[e[B_INT_2]],
        edited={e[B_INT_2]: mine},
        title="ML for Acme",
    ).json()
    new = client.get(f"/api/v1/resumes/{body['resume']['id']}").json()
    assert new["title"] == "ML for Acme"
    assert new["data"]["internships"][0]["bullets"][1]["text"] == (
        "Optimized quantized models, lifting recall@5 by [X%]."
    )


@pytest.mark.integration
def test_lines_changed_since_the_proposal_are_skipped(
    client: TestClient, proposal: dict[str, Any]
) -> None:
    e = ids(proposal)
    resume = client.get(f"/api/v1/resumes/{proposal['resume_id']}").json()
    resume["data"]["projects"][0]["bullets"][0]["text"] = "Rewrote this myself."
    saved = client.put(
        f"/api/v1/resumes/{resume['id']}/data",
        json={"version": resume["version"], "data": resume["data"]},
    )
    assert saved.status_code == 200

    body = apply(client, proposal["id"], accepted_edit_ids=[e[B_PRJ_1], e[B_INT_2]]).json()

    assert body["applied"] == [e[B_INT_2]]
    assert body["skipped"] == [
        {"edit_id": e[B_PRJ_1], "reason": "That line changed after the suggestion."}
    ]
    new = client.get(f"/api/v1/resumes/{body['resume']['id']}").json()
    assert new["data"]["projects"][0]["bullets"][0]["text"] == "Rewrote this myself."

    # A proposal is applied once.
    assert apply(client, proposal["id"], accepted_edit_ids=[e[B_INT_2]]).status_code == 409


@pytest.mark.integration
def test_all_stale_is_409_and_unknown_ids_422(client: TestClient, proposal: dict[str, Any]) -> None:
    e = ids(proposal)
    resume = client.get(f"/api/v1/resumes/{proposal['resume_id']}").json()
    resume["data"]["projects"][0]["bullets"] = resume["data"]["projects"][0]["bullets"][1:]
    client.put(
        f"/api/v1/resumes/{resume['id']}/data",
        json={"version": resume["version"], "data": resume["data"]},
    )

    stale = apply(client, proposal["id"], accepted_edit_ids=[e[B_PRJ_1]])
    assert stale.status_code == 409
    assert stale.json()["type"] == "tailor_conflict"
    assert client.get(f"/api/v1/tailor/{proposal['id']}").json()["status"] == "pending"

    unknown = apply(client, proposal["id"], accepted_edit_ids=["e99"])
    assert unknown.status_code == 422
    assert apply(client, proposal["id"], accepted_edit_ids=[]).status_code == 422


@pytest.mark.integration
def test_apply_records_metrics(client: TestClient, proposal: dict[str, Any]) -> None:
    e = ids(proposal)
    body = apply(client, proposal["id"], accepted_edit_ids=[e[B_INT_2]]).json()
    times = client.get("/api/v1/metrics/time-to-export").json()
    # A tailored version counts as a duplicate: it starts the time-to-export clock (M4).
    assert [v["title"] for v in times["versions"]] == [body["resume"]["title"]]
