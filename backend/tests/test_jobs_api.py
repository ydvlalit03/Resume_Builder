"""Stored jobs (T5.6): fetch runs, closing vanished postings, GET /jobs, scheduler."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.adapters.db.repo import JOB_FETCH_LOCK, JobRepository
from app.adapters.job_sources import Board
from app.api.deps import get_job_sources
from app.domain.jobs import Job, JobQuery, SearchResult
from app.services.job_fetch_service import JobFetchService, run_on_schedule

pytestmark = pytest.mark.integration


def job(external_id: str, **over: Any) -> Job:
    base: dict[str, Any] = {
        "source": "greenhouse",
        "external_id": external_id,
        "company": "Acme",
        "title": "Software Engineer",
        "url": f"https://jobs.test/{external_id}",
        "location": "Bengaluru, India",
        "work_mode": "onsite",
        "level": "unspecified",
        "posted_at": datetime(2026, 11, 1, tzinfo=UTC),
        "description": f"Description of {external_id}",
    }
    return Job(**{**base, **over})


class FakeSource:
    def __init__(self, name: str, *results: SearchResult | Exception) -> None:
        self.name = name
        self.results = list(results)
        self.queries: list[JobQuery] = []

    async def search(self, query: JobQuery) -> SearchResult:
        self.queries.append(query)
        answer = self.results.pop(0) if len(self.results) > 1 else self.results[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def sources(client: TestClient) -> list[FakeSource]:
    listed: list[FakeSource] = []
    client.app.dependency_overrides[get_job_sources] = lambda: listed  # type: ignore[attr-defined]
    return listed


@pytest.fixture(autouse=True)
def boards(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = {
        "greenhouse": (Board("acme", "Acme"), Board("stripe", "Stripe")),
        "lever": (Board("beta", "Beta"),),
    }
    monkeypatch.setattr("app.api.deps.load_boards", lambda: fake)
    monkeypatch.setattr("app.api.deps.load_yc", lambda: frozenset({"stripe"}))


def refresh(client: TestClient) -> Any:
    resp = client.post("/api/v1/jobs/refresh")
    assert resp.status_code == 200, resp.text
    return resp.json()


def titles(client: TestClient, **params: Any) -> list[str]:
    resp = client.get("/api/v1/jobs", params=params)
    assert resp.status_code == 200, resp.text
    return [f"{j['company']}: {j['title']}" for j in resp.json()["items"]]


def test_refresh_stores_and_ranks_jobs(client: TestClient, sources: list[FakeSource]) -> None:
    sources.append(
        FakeSource(
            "greenhouse",
            SearchResult(
                jobs=[
                    job(
                        "1", title="Backend Engineer", posted_at=datetime(2026, 11, 20, tzinfo=UTC)
                    ),
                    job("2", title="SWE Intern", level="intern"),
                    job("3", title="Senior Engineer", level="senior"),
                    job(
                        "4",
                        company="Stripe",
                        title="Data Engineer",
                        work_mode="remote",
                        location="Remote",
                    ),
                ]
            ),
        )
    )

    run = refresh(client)

    assert run["trigger"] == "manual"
    assert (run["found"], run["new"], run["closed"], run["failures"]) == (4, 4, 0, [])
    assert sources[0].queries[0].levels == {"intern", "entry", "unspecified", "senior"}
    # YC first, then intern/entry, then newest; senior hidden by default.
    assert titles(client) == [
        "Stripe: Data Engineer",
        "Acme: SWE Intern",
        "Acme: Backend Engineer",
    ]
    assert titles(client, level=["senior"]) == ["Acme: Senior Engineer"]
    assert titles(client, remote=True) == ["Stripe: Data Engineer"]
    assert titles(client, yc=True) == ["Stripe: Data Engineer"]
    assert titles(client, q="intern") == ["Acme: SWE Intern"]
    assert titles(client, location="berlin") == ["Stripe: Data Engineer"]  # remote passes

    body = client.get("/api/v1/jobs").json()
    assert body["total"] == 3
    assert body["last_run"]["id"] == run["id"]
    first = body["items"][0]
    assert first["yc"] is True and "description" not in first
    detail = client.get(f"/api/v1/jobs/{first['id']}").json()
    assert detail["description"] == "Description of 4"


def test_jobs_a_board_stops_listing_are_closed(
    client: TestClient, sources: list[FakeSource]
) -> None:
    sources.append(
        FakeSource(
            "greenhouse",
            SearchResult(jobs=[job("1"), job("2", title="Data Engineer")]),
            SearchResult(jobs=[job("2", title="Data Engineer II"), job("5", title="ML Engineer")]),
        )
    )
    refresh(client)

    run = refresh(client)

    assert (run["new"], run["closed"]) == (1, 1)
    assert titles(client) == ["Acme: ML Engineer", "Acme: Data Engineer II"] or set(
        titles(client)
    ) == {"Acme: ML Engineer", "Acme: Data Engineer II"}
    assert "Acme: Software Engineer" in titles(client, include_closed=True)


def test_a_failing_board_keeps_its_jobs_open(client: TestClient, sources: list[FakeSource]) -> None:
    sources.append(
        FakeSource(
            "greenhouse",
            SearchResult(
                jobs=[job("1"), job("9", company="Stripe", title="Intern", level="intern")]
            ),
            SearchResult(jobs=[job("1")], failures=["greenhouse/stripe: status 503"]),
        )
    )
    refresh(client)

    run = refresh(client)

    assert run["closed"] == 0
    assert run["failures"] == ["greenhouse/stripe: status 503"]
    assert "Stripe: Intern" in titles(client)


def test_a_crashed_source_closes_nothing(client: TestClient, sources: list[FakeSource]) -> None:
    sources.append(
        FakeSource(
            "lever",
            SearchResult(jobs=[job("b1", source="lever", company="Beta")]),
            RuntimeError("boom"),
        )
    )
    refresh(client)

    run = refresh(client)

    assert run["closed"] == 0
    assert run["failures"] == ["lever: RuntimeError('boom')"]
    assert titles(client) == ["Beta: Software Engineer"]


def test_search_sources_close_only_after_two_weeks(
    client: TestClient, sources: list[FakeSource]
) -> None:
    sources.append(
        FakeSource(
            "adzuna",
            SearchResult(jobs=[job("a1", source="adzuna", description_is_snippet=True)]),
            SearchResult(jobs=[]),
        )
    )
    refresh(client)
    assert refresh(client)["closed"] == 0  # a search not returning it is not a closure
    item = client.get("/api/v1/jobs").json()["items"][0]
    assert item["description_is_snippet"] is True


async def test_refresh_while_another_fetch_runs_is_409(
    client: TestClient, sources: list[FakeSource], db_session: AsyncSession
) -> None:
    sources.append(FakeSource("greenhouse", SearchResult()))
    async with db_session.begin():
        await db_session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": JOB_FETCH_LOCK})
        resp = await asyncio.to_thread(client.post, "/api/v1/jobs/refresh")
    assert resp.status_code == 409
    assert resp.json()["type"] == "job_fetch_busy"


def test_unknown_job_is_404(client: TestClient) -> None:
    resp = client.get("/api/v1/jobs/00000000-0000-4000-8000-000000000000")
    assert resp.status_code == 404
    assert resp.json()["type"] == "job_not_found"


def test_saving_a_job_to_the_tracker_links_it(
    client: TestClient, sources: list[FakeSource]
) -> None:
    sources.append(FakeSource("greenhouse", SearchResult(jobs=[job("1")])))
    refresh(client)
    job_id = client.get("/api/v1/jobs").json()["items"][0]["id"]

    resp = client.post(
        "/api/v1/applications",
        json={"company": "Acme", "title": "Software Engineer", "stage": "saved", "job_id": job_id},
    )

    assert resp.status_code == 201, resp.text
    assert resp.json()["job_id"] == job_id
    missing = client.post(
        "/api/v1/applications",
        json={"company": "A", "title": "B", "job_id": "00000000-0000-4000-8000-000000000000"},
    )
    assert missing.status_code == 404


# ------------------------------------------------------------------ scheduler


async def test_scheduler_runs_when_due_and_not_again(
    engine: AsyncEngine, setup_tables: None
) -> None:
    factory = async_sessionmaker(engine, expire_on_commit=False)
    source = FakeSource("greenhouse", SearchResult(jobs=[job("1")]))

    def make(repo: JobRepository) -> JobFetchService:
        return JobFetchService([source], repo, {}, frozenset(), JobQuery())

    async def tick(times: int) -> None:
        sleeps = 0

        async def fake_sleep(_: float) -> None:
            nonlocal sleeps
            sleeps += 1
            if sleeps > times:
                raise asyncio.CancelledError

        with pytest.raises(asyncio.CancelledError):
            await run_on_schedule(factory, make, timedelta(hours=24), sleep=fake_sleep)

    await tick(3)  # first delay + 2 checks: only the first check is due
    assert len(source.queries) == 1
    async with factory() as session:
        latest = await JobRepository(session).latest_run()
        assert latest is not None and latest.trigger == "schedule" and latest.found == 1
