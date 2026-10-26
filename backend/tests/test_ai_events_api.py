"""POST /ai/events, the daily AI cap and GET /metrics/ai (T3.7)."""

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from tests.fakes import FakeLLMClient
from tests.test_ai_bullets_api import GOOD, generate, resume_data

pytestmark = pytest.mark.integration


@pytest.fixture
def resume_id(client: TestClient) -> str:
    resp = client.post(
        "/api/v1/resumes", json={"title": "ML", "role_label": "ML", "data": resume_data()}
    )
    return str(resp.json()["id"])


@pytest.fixture
def generation_id(client: TestClient, resume_id: str, fake_llm: FakeLLMClient) -> str:
    fake_llm.answer({"bullets": GOOD})
    return str(generate(client, resume_id).json()["generation_id"])


def event(client: TestClient, generation_id: str, index: int, action: str, **extra: Any) -> Any:
    return client.post(
        "/api/v1/ai/events",
        json={"generation_id": generation_id, "bullet_index": index, "action": action, **extra},
    )


def metrics(client: TestClient) -> dict[str, Any]:
    resp = client.get("/api/v1/metrics/ai")
    assert resp.status_code == 200
    return resp.json()  # type: ignore[no-any-return]


# ------------------------------------------------------------------ events


def test_event_is_recorded(client: TestClient, generation_id: str) -> None:
    assert event(client, generation_id, 0, "accepted").status_code == 204


def test_unknown_generation_is_404(client: TestClient) -> None:
    resp = event(client, str(uuid.uuid4()), 0, "accepted")
    assert resp.status_code == 404
    assert resp.json()["type"] == "generation_not_found"


def test_bullet_index_out_of_range_is_422(client: TestClient, generation_id: str) -> None:
    resp = event(client, generation_id, 3, "accepted")
    assert resp.status_code == 422
    assert resp.json()["errors"][0]["loc"] == ["body", "bullet_index"]


def test_edited_needs_final_text(client: TestClient, generation_id: str) -> None:
    resp = event(client, generation_id, 0, "edited")
    assert resp.status_code == 422
    assert resp.json()["errors"][0]["loc"] == ["body", "final_text"]


def test_unknown_action_is_422(client: TestClient, generation_id: str) -> None:
    assert event(client, generation_id, 0, "liked").status_code == 422


# ------------------------------------------------------------------ metrics from real events


def test_acceptance_rate_is_computed_from_real_events(
    client: TestClient, resume_id: str, generation_id: str, fake_llm: FakeLLMClient
) -> None:
    filled = GOOD[2].replace("[X%]", "35%")
    event(client, generation_id, 0, "accepted")
    event(client, generation_id, 1, "edited", final_text="Wrote docs nobody read, twice.")
    event(client, generation_id, 2, "edited", final_text=filled)
    fake_llm.answer({"bullets": GOOD})
    second = generate(client, resume_id).json()["generation_id"]
    event(client, second, 0, "regenerated")
    event(client, second, 1, "discarded")
    event(client, second, 1, "accepted")  # changed their mind: the last event counts

    m = metrics(client)

    assert m["generations"] == {"bullets": 2}
    assert m["bullets_generated"] == 6
    assert (m["accepted_as_is"], m["accepted_light_edit"], m["accepted_heavy_edit"]) == (2, 1, 1)
    assert (m["regenerated"], m["discarded"], m["pending"]) == (1, 0, 1)
    assert m["acceptance_rate"] == 0.6  # 3 of 5 decided bullets
    assert m["llm_calls"] == 2


def test_metrics_with_no_data(client: TestClient) -> None:
    m = metrics(client)
    assert m["acceptance_rate"] is None
    assert m["bullets_generated"] == 0


# ------------------------------------------------------------------ daily cap


def test_daily_cap_returns_429_without_calling_the_model(
    client: TestClient, resume_id: str, fake_llm: FakeLLMClient
) -> None:
    client.app.dependency_overrides[get_settings] = lambda: Settings(ai_daily_call_cap=2)  # type: ignore[attr-defined]
    fake_llm.answer(
        {"bullets": GOOD[:1]}, {"bullets": GOOD}, {"bullets": GOOD}
    )  # first request: 2 calls (re-prompt)
    assert generate(client, resume_id).status_code == 200

    resp = generate(client, resume_id)

    assert resp.status_code == 429
    assert resp.json()["type"] == "ai_daily_cap"
    assert 0 < int(resp.headers["retry-after"]) <= 86400
    assert len(fake_llm.calls) == 2


def test_transforms_count_against_the_cap(
    client: TestClient, resume_id: str, fake_llm: FakeLLMClient
) -> None:
    client.app.dependency_overrides[get_settings] = lambda: Settings(ai_daily_call_cap=1)  # type: ignore[attr-defined]
    fake_llm.answer({"bullets": GOOD})
    generate(client, resume_id)

    resp = client.post(
        "/api/v1/ai/bullets/transform",
        json={"resume_id": resume_id, "item_id": "p1", "bullet_text": GOOD[0], "action": "shorter"},
    )

    assert resp.status_code == 429
