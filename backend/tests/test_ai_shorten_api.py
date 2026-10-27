"""POST /ai/shorten (T4.1): shorter, fact-checked proposals for an overflowing resume."""

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.fakes import FakeLLMClient
from tests.test_ai_bullets_api import stored
from tests.test_resume_api import load_lalit_fixture

pytestmark = pytest.mark.integration


def _bullet(section: str, bullet_id: str) -> str:
    for item in load_lalit_fixture()[section]:
        for b in item["bullets"]:
            if b["id"] == bullet_id:
                return str(b["text"])
    raise KeyError(bullet_id)


B_PRJ_1 = _bullet("projects", "b_prj_1")
B_PRJ_2 = _bullet("projects", "b_prj_2")
B_INT_1 = _bullet("internships", "b_int_1")


@pytest.fixture
def resume_id(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/resumes",
        json={"title": "ML", "role_label": "ML", "data": load_lalit_fixture()},
    )
    return str(resp.json()["id"])


def shorten(client: TestClient, resume_id: str, ids: list[str]) -> Any:
    return client.post("/api/v1/ai/shorten", json={"resume_id": resume_id, "bullet_ids": ids})


def test_proposals_are_shorter_and_keep_order(
    client: TestClient, resume_id: str, fake_llm: FakeLLMClient
) -> None:
    fake_llm.answer(
        {
            "bullets": [
                "Built a streaming RAG service indexing live sports updates with Pathway.",
                "Built async FastAPI endpoints serving 200+ concurrent websockets.",
            ]
        }
    )

    resp = shorten(client, resume_id, ["b_prj_1", "b_prj_2"])

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert [b["bullet_id"] for b in body["bullets"]] == ["b_prj_1", "b_prj_2"]
    assert [b["original"] for b in body["bullets"]] == [B_PRJ_1, B_PRJ_2]
    for b in body["bullets"]:
        assert len(b["proposal"]["text"]) < len(b["original"])
    assert body["unchanged"] == []
    prompt = fake_llm.calls[0][0]
    assert "Original (93 characters)" in prompt
    assert "Target: at most 79 characters." in prompt


def test_not_shorter_is_reprompted_then_left_unchanged(
    client: TestClient, resume_id: str, fake_llm: FakeLLMClient, engine: AsyncEngine
) -> None:
    answer = {"bullets": ["Built a RAG service with Pathway.", B_PRJ_2 + " Again."]}
    fake_llm.answer(answer, answer)

    body = shorten(client, resume_id, ["b_prj_1", "b_prj_2"]).json()

    assert "Bullet 2: it is" in fake_llm.calls[1][0]
    assert [b["bullet_id"] for b in body["bullets"]] == ["b_prj_1"]
    assert body["unchanged"] == ["b_prj_2"]
    row = stored(engine, body["generation_id"])
    assert (row.kind, row.prompt_version) == ("shorten", "shorten_v1")
    assert row.output["bullets"] == ["Built a RAG service with Pathway."]


def test_nothing_shorter_is_502(
    client: TestClient, resume_id: str, fake_llm: FakeLLMClient
) -> None:
    fake_llm.answer({"bullets": [B_PRJ_1]}, {"bullets": [B_PRJ_1]})

    resp = shorten(client, resume_id, ["b_prj_1"])

    assert resp.status_code == 502


def test_invented_facts_are_removed(
    client: TestClient, resume_id: str, fake_llm: FakeLLMClient
) -> None:
    invented = {"bullets": ["Built a 50k+ paper search on AWS with 99% recall."]}
    fake_llm.answer(invented, invented)

    proposal = shorten(client, resume_id, ["b_int_1"]).json()["bullets"][0]["proposal"]

    assert proposal["text"] == "Built a 50k+ paper search with [X%] recall."
    assert len(proposal["text"]) < len(B_INT_1)


def test_events_work_on_shorten_proposals(
    client: TestClient, resume_id: str, fake_llm: FakeLLMClient
) -> None:
    fake_llm.answer({"bullets": ["Built a streaming RAG service with Pathway."]})
    gen = shorten(client, resume_id, ["b_prj_1"]).json()["generation_id"]

    resp = client.post(
        "/api/v1/ai/events",
        json={"generation_id": gen, "bullet_index": 0, "action": "accepted"},
    )

    assert resp.status_code == 204


def test_unknown_bullet_is_404(client: TestClient, resume_id: str) -> None:
    resp = shorten(client, resume_id, ["nope"])
    assert resp.status_code == 404
    assert resp.json()["type"] == "item_not_found"


def test_duplicate_ids_are_422(client: TestClient, resume_id: str) -> None:
    assert shorten(client, resume_id, ["b_prj_1", "b_prj_1"]).status_code == 422


def test_empty_list_is_422(client: TestClient, resume_id: str) -> None:
    assert shorten(client, resume_id, []).status_code == 422
