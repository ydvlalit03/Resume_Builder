"""POST /ai/bullets/transform (T3.6): regenerate, shorter, more_technical."""

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.fakes import FakeLLMClient
from tests.test_ai_bullets_api import GOOD, RAG_TEXT, generate, resume_data, stored

pytestmark = pytest.mark.integration

ORIGINAL = "Built a RAG chatbot answering live sports queries with LangChain and Pathway."


@pytest.fixture
def resume_id(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/resumes", json={"title": "ML", "role_label": "ML", "data": resume_data()}
    )
    return str(resp.json()["id"])


def transform(
    client: TestClient,
    resume_id: str,
    action: str,
    bullet: str = ORIGINAL,
    generation_id: str | None = None,
) -> Any:
    return client.post(
        "/api/v1/ai/bullets/transform",
        json={
            "resume_id": resume_id,
            "item_id": "p1",
            "bullet_text": bullet,
            "action": action,
            "generation_id": generation_id,
        },
    )


def one(text: str) -> dict[str, Any]:
    return {"bullets": [text]}


# ------------------------------------------------------------------ shorter


def test_shorter_returns_fewer_characters(
    client: TestClient, resume_id: str, fake_llm: FakeLLMClient
) -> None:
    fake_llm.answer(one("Built a live sports RAG chatbot with LangChain and Pathway."))

    resp = transform(client, resume_id, "shorter")

    assert resp.status_code == 200, resp.text
    assert len(resp.json()["bullet"]["text"]) < len(ORIGINAL)
    assert f"at most {len(ORIGINAL) - 1} characters" in fake_llm.calls[0][0]


def test_shorter_reprompts_when_not_shorter(
    client: TestClient, resume_id: str, fake_llm: FakeLLMClient
) -> None:
    longer = ORIGINAL.replace("Built", "Designed and built")
    fake_llm.answer(one(longer), one("Built a sports RAG chatbot with LangChain."))

    resp = transform(client, resume_id, "shorter")

    assert resp.json()["bullet"]["text"] == "Built a sports RAG chatbot with LangChain."
    assert "it must be shorter than the original" in fake_llm.calls[1][0]


@pytest.mark.parametrize(
    "answers",
    [
        [ORIGINAL, ORIGINAL],  # same length twice
        [ORIGINAL + " Again.", ORIGINAL + " Twice."],  # longer twice
        [ORIGINAL, "Built a chatbot."],  # second try works
        ["Built a sports chatbot with Pathway.", "unused"],  # first try works
    ],
)
def test_shorter_never_returns_a_bullet_that_is_not_shorter(
    client: TestClient, resume_id: str, fake_llm: FakeLLMClient, answers: list[str]
) -> None:
    fake_llm.answer(*(one(a) for a in answers))

    resp = transform(client, resume_id, "shorter")

    if resp.status_code == 200:
        assert len(resp.json()["bullet"]["text"]) < len(ORIGINAL)
    else:
        assert resp.status_code == 502
        assert "could not make this bullet shorter" in resp.json()["detail"]


# ------------------------------------------------------------------ more_technical


def test_more_technical_keeps_the_fact_check(
    client: TestClient, resume_id: str, fake_llm: FakeLLMClient
) -> None:
    invented = one(
        "Built a RAG chatbot with LangChain and Pathway using HNSW indexes in Milvus "
        "to cut latency 60%."
    )
    fake_llm.answer(invented, invented)

    bullet = transform(client, resume_id, "more_technical").json()["bullet"]

    assert "Milvus" not in bullet["text"]
    assert "[X%]" in bullet["text"]
    assert {v["term"] for v in bullet["violations_fixed"]} >= {"Milvus", "60%"}


def test_facts_from_the_parent_generation_are_allowed(
    client: TestClient, resume_id: str, fake_llm: FakeLLMClient
) -> None:
    fake_llm.answer({"bullets": GOOD})
    parent = generate(client, resume_id, text=RAG_TEXT + ". Served 250 fans.").json()
    technical = "Built a LangChain retrieval chain over a Pathway index serving 250 fans."
    fake_llm.answer(one(technical))

    resp = transform(
        client, resume_id, "more_technical", GOOD[2], generation_id=parent["generation_id"]
    )

    assert resp.json()["bullet"]["text"] == technical
    assert "Served 250 fans." in fake_llm.calls[-1][0]


# ------------------------------------------------------------------ regenerate


def test_regenerate_must_differ_from_the_original(
    client: TestClient, resume_id: str, fake_llm: FakeLLMClient
) -> None:
    fake_llm.answer(one(ORIGINAL), one(GOOD[1]))

    resp = transform(client, resume_id, "regenerate")

    assert resp.json()["bullet"]["text"] == GOOD[1]
    assert "repeats the original bullet" in fake_llm.calls[1][0]


def test_transform_is_stored_with_its_parent(
    client: TestClient, resume_id: str, fake_llm: FakeLLMClient, engine: AsyncEngine
) -> None:
    fake_llm.answer({"bullets": GOOD})
    parent_id = generate(client, resume_id).json()["generation_id"]
    fake_llm.answer(one(GOOD[1]))

    body = transform(client, resume_id, "regenerate", generation_id=parent_id).json()

    row = stored(engine, body["generation_id"])
    assert (row.kind, row.input_type, row.prompt_version) == (
        "transform",
        "regenerate",
        "transform_v1",
    )
    assert row.input["parent_generation_id"] == parent_id
    assert row.input["bullet_text"] == ORIGINAL
    assert row.output["bullets"] == [GOOD[1]]


# ------------------------------------------------------------------ errors


def test_unknown_generation_is_404(client: TestClient, resume_id: str) -> None:
    resp = transform(client, resume_id, "shorter", generation_id=str(uuid.uuid4()))
    assert resp.status_code == 404
    assert resp.json()["type"] == "generation_not_found"


def test_generation_from_another_resume_is_404(
    client: TestClient, resume_id: str, fake_llm: FakeLLMClient
) -> None:
    fake_llm.answer({"bullets": GOOD})
    parent_id = generate(client, resume_id).json()["generation_id"]
    other = client.post(
        "/api/v1/resumes", json={"title": "B", "role_label": "B", "data": resume_data()}
    ).json()["id"]

    resp = transform(client, other, "shorter", generation_id=parent_id)

    assert resp.status_code == 404


def test_unknown_action_is_422(client: TestClient, resume_id: str) -> None:
    assert transform(client, resume_id, "funnier").status_code == 422
