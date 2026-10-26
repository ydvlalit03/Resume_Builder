"""POST /ai/bullets (T3.3) with the fake LLM: validation, re-prompt, fact check, storage."""

import asyncio
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.adapters.db.models import AIGeneration
from app.adapters.llm_client import LLMBadOutputError, UnconfiguredLLMClient
from app.api.deps import get_llm
from tests.fakes import FakeLLMClient

pytestmark = pytest.mark.integration

RAG_TEXT = "Built a RAG chatbot for sports queries using LangChain and Pathway"
GOOD = [
    "Built a RAG chatbot answering live sports queries with LangChain and Pathway.",
    "Designed a Pathway pipeline that streams match updates into the RAG index.",
    "Reduced answer latency by [X%] by caching LangChain retrieval results.",
]


def resume_data() -> dict[str, Any]:
    return {
        "basics": {
            "name": "Test User",
            "email": "t@example.com",
            "phone": "1",
            "location": "Delhi",
        },
        "projects": [{"id": "p1", "title": "Sports chatbot"}],
        "internships": [{"id": "i1", "company": "Acme", "role": "ML Intern", "start": "2025-05"}],
    }


@pytest.fixture
def resume_id(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/resumes", json={"title": "ML", "role_label": "ML", "data": resume_data()}
    )
    assert resp.status_code == 201
    return str(resp.json()["id"])


def generate(client: TestClient, resume_id: str, text: str = RAG_TEXT, item_id: str = "p1") -> Any:
    return client.post(
        "/api/v1/ai/bullets",
        json={"resume_id": resume_id, "item_id": item_id, "input": {"type": "text", "text": text}},
    )


def stored(engine: AsyncEngine, generation_id: str) -> AIGeneration:
    async def load() -> AIGeneration:
        async with async_sessionmaker(engine)() as session:
            row = await session.scalar(
                select(AIGeneration).where(AIGeneration.id == uuid.UUID(generation_id))
            )
            assert row is not None
            return row

    return asyncio.run(load())


def test_clean_answer_is_returned_as_is(
    client: TestClient, resume_id: str, fake_llm: FakeLLMClient
) -> None:
    fake_llm.answer({"bullets": GOOD})

    resp = generate(client, resume_id)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert [b["text"] for b in body["bullets"]] == GOOD
    assert all(b["violations_fixed"] == [] and b["warnings"] == [] for b in body["bullets"])
    start = GOOD[2].index("[X%]")
    assert body["bullets"][2]["placeholders"] == [{"start": start, "end": start + 4}]
    assert len(fake_llm.calls) == 1


def test_rag_example_keeps_only_user_numbers_and_tech(
    client: TestClient, resume_id: str, fake_llm: FakeLLMClient
) -> None:
    # The model invents a number, FAISS and AWS on both attempts.
    invented = {
        "bullets": [
            "Built a RAG chatbot with LangChain, FAISS, and Pathway serving 5,000 fans.",
            "Cut answer latency by 45% by streaming match data through Pathway on AWS.",
            "Designed retrieval prompts in LangChain that improved answer accuracy.",
        ]
    }
    fake_llm.answer(invented, invented)

    body = generate(client, resume_id).json()

    texts = [b["text"] for b in body["bullets"]]
    assert texts == [
        "Built a RAG chatbot with LangChain and Pathway serving [X] fans.",
        "Cut answer latency by [X%] by streaming match data through Pathway.",
        "Designed retrieval prompts in LangChain that improved answer accuracy.",
    ]
    assert body["bullets"][0]["violations_fixed"] == [
        {"kind": "number", "term": "5,000", "action": "replaced"},
        {"kind": "tech", "term": "FAISS", "action": "removed"},
    ]
    assert body["bullets"][1]["placeholders"] == [{"start": 22, "end": 26}]


def test_invented_tech_triggers_one_reprompt_with_feedback(
    client: TestClient, resume_id: str, fake_llm: FakeLLMClient, engine: AsyncEngine
) -> None:
    first = {"bullets": [GOOD[0], GOOD[1], "Stored embeddings in Pinecone for fast retrieval."]}
    fake_llm.answer(first, {"bullets": GOOD})

    body = generate(client, resume_id).json()

    assert [b["text"] for b in body["bullets"]] == GOOD
    assert len(fake_llm.calls) == 2
    retry_prompt = fake_llm.calls[1][0]
    assert 'Do not mention "Pinecone"' in retry_prompt
    assert "Stored embeddings in Pinecone" in retry_prompt  # the model sees its answer

    row = stored(engine, body["generation_id"])
    assert row.attempts == 2
    assert row.factcheck["retry_reasons"] == [
        'Bullet 3 mentions "Pinecone", which the user never mentioned. Do not mention "Pinecone".'
    ]


def test_wrong_count_is_reprompted_and_extra_bullets_are_dropped(
    client: TestClient, resume_id: str, fake_llm: FakeLLMClient
) -> None:
    fake_llm.answer({"bullets": GOOD[:2]}, {"bullets": [*GOOD, "Wrote docs for the bot."]})

    body = generate(client, resume_id).json()

    assert "give exactly 3" in fake_llm.calls[1][0]
    assert [b["text"] for b in body["bullets"]] == GOOD


def test_too_few_bullets_after_reprompt_is_502(
    client: TestClient, resume_id: str, fake_llm: FakeLLMClient
) -> None:
    fake_llm.answer({"bullets": GOOD[:1]}, {"bullets": GOOD[:2]})

    resp = generate(client, resume_id)

    assert resp.status_code == 502
    assert resp.json()["type"] == "ai_bad_output"


def test_long_and_weak_bullets_are_reprompted_then_warned(
    client: TestClient, resume_id: str, fake_llm: FakeLLMClient
) -> None:
    long = "Built " + "a very long description of the RAG chatbot " * 4 + "with Pathway."
    weak = "Responsible for the LangChain retrieval layer."
    answer = {"bullets": [long, weak, GOOD[2]]}
    fake_llm.answer(answer, answer)

    body = generate(client, resume_id).json()

    retry_prompt = fake_llm.calls[1][0]
    assert f"Bullet 1 is {len(long)} characters; the limit is 100." in retry_prompt
    assert "Bullet 2 must start with a strong past-tense action verb." in retry_prompt
    assert [b["warnings"] for b in body["bullets"]] == [["too_long"], ["weak_verb"], []]


def test_malformed_answer_is_retried_once(
    client: TestClient, resume_id: str, fake_llm: FakeLLMClient
) -> None:
    fake_llm.answer(LLMBadOutputError("not json"), {"bullets": GOOD})

    assert generate(client, resume_id).status_code == 200
    assert len(fake_llm.calls) == 2


def test_list_markers_are_stripped(
    client: TestClient, resume_id: str, fake_llm: FakeLLMClient
) -> None:
    fake_llm.answer({"bullets": [f"- {GOOD[0]}", f"• {GOOD[1]}", f"3. {GOOD[2]}"]})

    assert [b["text"] for b in generate(client, resume_id).json()["bullets"]] == GOOD


def test_prompt_has_item_limit_and_user_text(
    client: TestClient, resume_id: str, fake_llm: FakeLLMClient
) -> None:
    fake_llm.answer({"bullets": GOOD})

    generate(client, resume_id)

    prompt, schema, system = fake_llm.calls[0]
    assert "Project: Sports chatbot" in prompt
    assert "at most 100 characters" in prompt  # jake_ats max_bullet_chars
    assert RAG_TEXT in prompt
    assert schema["properties"]["bullets"]["maxItems"] == 3
    assert system is not None and "Never invent a number" in system


def test_internship_items_work_too(
    client: TestClient, resume_id: str, fake_llm: FakeLLMClient
) -> None:
    fake_llm.answer({"bullets": GOOD})

    assert generate(client, resume_id, item_id="i1").status_code == 200
    assert "Internship: ML Intern at Acme" in fake_llm.calls[0][0]


def test_generation_is_stored_for_auditing(
    client: TestClient, resume_id: str, fake_llm: FakeLLMClient, engine: AsyncEngine
) -> None:
    fake_llm.answer({"bullets": [GOOD[0], GOOD[1], "Cut latency by 30% with LangChain."]})

    body = generate(client, resume_id).json()

    row = stored(engine, body["generation_id"])
    assert row.kind == "bullets"
    assert row.input_type == "text"
    assert row.input["text"] == RAG_TEXT
    assert row.input["item_id"] == "p1"
    assert row.output["bullets"][2] == "Cut latency by [X%] with LangChain."
    assert row.factcheck["violations"][2] == [
        {"kind": "number", "term": "30%", "action": "replaced"}
    ]
    assert (row.model, row.prompt_version, row.attempts) == ("fake-llm", "bullets_v1", 1)
    assert (row.tokens_in, row.tokens_out) == (100, 50)


def test_unknown_item_is_404(client: TestClient, resume_id: str) -> None:
    resp = generate(client, resume_id, item_id="nope")
    assert resp.status_code == 404
    assert resp.json()["type"] == "item_not_found"


def test_unknown_resume_is_404(client: TestClient) -> None:
    resp = generate(client, str(uuid.uuid4()))
    assert resp.status_code == 404
    assert resp.json()["type"] == "not_found"


def test_too_short_input_is_422(client: TestClient, resume_id: str) -> None:
    assert generate(client, resume_id, text="chatbot").status_code == 422


def test_ai_not_configured_is_503(client: TestClient, resume_id: str) -> None:
    client.app.dependency_overrides[get_llm] = UnconfiguredLLMClient  # type: ignore[attr-defined]

    resp = generate(client, resume_id)

    assert resp.status_code == 503
    assert resp.json()["type"] == "ai_unavailable"


# ------------------------------------------------------------------ T3.5: GitHub and Q&A


def generate_with(client: TestClient, resume_id: str, spec: dict[str, Any]) -> Any:
    return client.post(
        "/api/v1/ai/bullets", json={"resume_id": resume_id, "item_id": "p1", "input": spec}
    )


def test_github_bullets_mention_only_tech_in_the_repo(
    client: TestClient, resume_id: str, fake_llm: FakeLLMClient
) -> None:
    # The fake repo (tests/fakes.py) mentions LangChain, Pathway, Python, TypeScript, Docker.
    invented = {
        "bullets": [
            "Built a RAG chatbot with LangChain and Pathway deployed on Kubernetes.",
            "Streamed live match updates into the index with Pathway and Kafka.",
            "Containerised the Python service with Docker for reproducible deploys.",
        ]
    }
    fake_llm.answer(invented, invented)

    resp = generate_with(
        client, resume_id, {"type": "github", "url": "https://github.com/lalit/sports-bot"}
    )

    assert resp.status_code == 200, resp.text
    texts = [b["text"] for b in resp.json()["bullets"]]
    assert texts == [
        "Built a RAG chatbot with LangChain and Pathway deployed.",
        "Streamed live match updates into the index with Pathway.",
        "Containerised the Python service with Docker for reproducible deploys.",
    ]
    prompt = fake_llm.calls[0][0]
    assert "What the user's GitHub repository shows:" in prompt
    assert "Languages: Python (75%), TypeScript (25%)" in prompt
    assert "- fix: retry LangChain calls" in prompt


def test_github_notes_count_as_facts(
    client: TestClient, resume_id: str, fake_llm: FakeLLMClient, engine: AsyncEngine
) -> None:
    fake_llm.answer({"bullets": [*GOOD[:2], "Served 300 fans during the IPL final."]})

    body = generate_with(
        client,
        resume_id,
        {
            "type": "github",
            "url": "github.com/lalit/sports-bot",
            "notes": "300 fans used it during the IPL final",
        },
    ).json()

    assert body["bullets"][2]["text"] == "Served 300 fans during the IPL final."
    row = stored(engine, body["generation_id"])
    assert row.input_type == "github"
    assert row.input["repo"] == "lalit/sports-bot"
    assert row.input["head_sha"] == "a" * 40
    assert "The user adds: 300 fans" in row.input["context"]


def test_github_missing_repo_is_404_and_costs_no_model_call(
    client: TestClient, resume_id: str, fake_llm: FakeLLMClient
) -> None:
    resp = generate_with(client, resume_id, {"type": "github", "url": "github.com/lalit/nope"})

    assert resp.status_code == 404
    assert resp.json()["type"] == "repo_not_found"
    assert fake_llm.calls == []


def test_github_bad_url_is_422(client: TestClient, resume_id: str) -> None:
    resp = generate_with(client, resume_id, {"type": "github", "url": "gitlab.com/a/b"})
    assert resp.status_code == 422
    assert resp.json()["type"] == "invalid_repo_url"


def test_qa_answers_become_the_facts(
    client: TestClient, resume_id: str, fake_llm: FakeLLMClient
) -> None:
    fake_llm.answer(
        {
            "bullets": [
                "Built a sports chatbot with LangChain serving 120 users.",
                "Cut answer time by 40% by caching retrieval in Redis.",
                "Indexed match reports with Pathway for live answers.",
            ]
        },
        {
            "bullets": [
                "Built a sports chatbot with LangChain serving 120 users.",
                "Cut answer time by 40% by caching retrieval in Redis.",
                "Indexed match reports with Pathway for live answers.",
            ]
        },
    )

    resp = generate_with(
        client,
        resume_id,
        {
            "type": "qa",
            "what": "A chatbot that answers cricket questions",
            "tech": "LangChain, Pathway",
            "result": "Friends used it during the World Cup",
            "numbers": "120 users, answers 40% faster than before",
        },
    )

    assert resp.status_code == 200, resp.text
    texts = [b["text"] for b in resp.json()["bullets"]]
    assert texts[0] == "Built a sports chatbot with LangChain serving 120 users."
    assert texts[1] == "Cut answer time by 40% by caching retrieval."  # Redis was not given
    prompt = fake_llm.calls[0][0]
    assert "What I built: A chatbot that answers cricket questions" in prompt
    assert "Numbers: 120 users, answers 40% faster than before" in prompt


def test_qa_needs_what(client: TestClient, resume_id: str) -> None:
    assert generate_with(client, resume_id, {"type": "qa", "tech": "Go"}).status_code == 422


def test_unknown_input_type_is_422(client: TestClient, resume_id: str) -> None:
    assert generate_with(client, resume_id, {"type": "pdf", "text": "x" * 20}).status_code == 422
