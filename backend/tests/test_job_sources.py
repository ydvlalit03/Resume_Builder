"""Job sources (T5.4): normalising Greenhouse and Lever postings, levels, remote, filters."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx2
import pytest

from app.adapters.job_sources import (
    BOARDS_PATH,
    Board,
    GreenhouseSource,
    LeverSource,
    load_boards,
)
from app.domain.jobs import (
    FRESHER_LEVELS,
    Job,
    JobQuery,
    classify_level,
    html_to_text,
    matches,
    min_years,
    remote_anywhere,
    work_mode,
)

FIXTURES = Path(__file__).parent / "fixtures" / "jobs"


def fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def http(routes: dict[str, httpx2.Response | Exception], base: str) -> httpx2.AsyncClient:
    seen: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(str(request.url))
        answer = routes.get(request.url.path)
        if isinstance(answer, Exception):
            raise answer
        return answer or httpx2.Response(404, json={"ok": False})

    client = httpx2.AsyncClient(base_url=base, transport=httpx2.MockTransport(handler))
    client.seen = seen  # type: ignore[attr-defined]
    return client


ALL_LEVELS = JobQuery(levels=frozenset({"intern", "entry", "unspecified", "senior"}))

# ------------------------------------------------------------------ pure rules


@pytest.mark.parametrize(
    ("title", "level"),
    [
        ("Software Engineer, Intern", "intern"),
        ("Software Engineer (CPD) - Winter Intern", "intern"),
        ("Intern, Staff Infrastructure team", "intern"),
        ("Summer Analyst 2027", "intern"),
        ("Software Engineer, New Grad", "entry"),
        ("Junior Data Analyst", "entry"),
        ("Software Engineer I", "entry"),
        ("Associate Software Engineer", "entry"),
        ("Senior Backend Engineer", "senior"),
        ("Staff ML Engineer", "senior"),
        ("Engineering Manager", "senior"),
        ("University Recruiting Manager", "senior"),  # a weak hint never beats "manager"
        ("Software Engineer III", "senior"),
        ("Strategic Account Executive 4", "senior"),
        ("Intermediate Security Engineer", "senior"),
        ("Product Management - Data Product | Experience : 5-8 yrs", "senior"),
        ("Software Engineer", "unspecified"),
        ("Machine Learning Engineer", "unspecified"),
    ],
)
def test_level_from_title(title: str, level: str) -> None:
    assert classify_level(title) == level


def test_level_from_employment_and_description() -> None:
    assert classify_level("Engineering", employment="Internship") == "intern"
    assert classify_level("Data Engineer", description="You have 3+ years of experience") == (
        "senior"
    )
    assert classify_level("Data Engineer", description="0-2 years of experience") == ("unspecified")


@pytest.mark.parametrize(
    ("text", "years"),
    [
        ("5+ years of experience in Go", 5),
        ("3-5 years of professional experience", 3),
        ("Experience : 5-8 yrs", 5),
        ("2+ years experience, or 4 years of experience without a degree", 2),
        ("A 4-year degree in CS", None),  # not about experience
        ("We have been around for 10 years.", None),
    ],
)
def test_min_years(text: str, years: int | None) -> None:
    assert min_years(text) == years


@pytest.mark.parametrize(
    ("location", "declared", "mode"),
    [
        ("Remote - US", None, "remote"),
        ("Bengaluru, India", None, "onsite"),
        ("Hybrid - Pune", None, "hybrid"),
        ("Bangalore", "hybrid", "hybrid"),  # the source's own field wins
        ("Remote", "on-site", "onsite"),
        ("", None, "unknown"),
    ],
)
def test_work_mode(location: str, declared: str | None, mode: str) -> None:
    assert work_mode(location, declared) == mode


@pytest.mark.parametrize(
    ("location", "anywhere"),
    [
        ("Remote", True),
        ("Remote (Anywhere)", True),
        ("Fully Remote", True),
        ("Worldwide", True),
        ("Remote - US", False),
        ("Remote, India", False),
    ],
)
def test_remote_anywhere(location: str, anywhere: bool) -> None:
    assert remote_anywhere(location) is anywhere


def test_html_to_text_unescapes_and_keeps_structure() -> None:
    raw = (
        "&lt;h2&gt;Role&lt;/h2&gt;&lt;p&gt;Python &amp;amp; Go&lt;/p&gt;"
        "&lt;ul&gt;&lt;li&gt;APIs&lt;/li&gt;&lt;li&gt;SQL&lt;/li&gt;&lt;/ul&gt;&lt;p&gt;Apply.&lt;/p&gt;"
    )
    assert html_to_text(raw) == "Role\nPython & Go\n\n- APIs\n- SQL\nApply."


def job(**over: Any) -> Job:
    base: dict[str, Any] = {
        "source": "greenhouse",
        "external_id": "1",
        "company": "Acme",
        "title": "Software Engineer",
        "url": "https://x",
        "location": "Bengaluru, India",
        "work_mode": "onsite",
        "level": "unspecified",
        "posted_at": None,
        "description": "",
    }
    return Job(**{**base, **over})


def test_query_filters() -> None:
    india = JobQuery(locations=("india", "bengaluru"))
    assert matches(job(), india)
    assert not matches(job(location="Berlin"), india)
    assert matches(job(location="Remote", work_mode="remote"), india)  # remote anywhere
    assert not matches(job(location="Remote - US", work_mode="remote"), india)
    assert matches(job(location="Remote, India", work_mode="remote"), india)

    assert not matches(job(level="senior"), JobQuery())  # freshers by default
    assert matches(job(level="senior"), ALL_LEVELS)
    assert not matches(job(), JobQuery(remote_only=True))
    assert matches(job(title="Data Engineer"), JobQuery(keywords=("data", "ml")))
    assert not matches(job(title="Recruiter"), JobQuery(keywords=("engineer",)))


def test_starter_board_list_loads() -> None:
    boards = load_boards(BOARDS_PATH)
    assert Board("stripe", "Stripe") in boards["greenhouse"]
    assert Board("palantir", "Palantir") in boards["lever"]


# ------------------------------------------------------------------ sources


async def test_greenhouse_normalises_postings() -> None:
    client = http(
        {"/v1/boards/acme/jobs": httpx2.Response(200, json=fixture("greenhouse.json"))},
        "https://boards-api.greenhouse.io/v1",
    )
    source = GreenhouseSource(client, [Board("acme", "Acme")])

    result = await source.search(ALL_LEVELS)

    assert result.failures == []
    assert "content=true" in client.seen[0]  # type: ignore[attr-defined]
    by_id = {j.external_id: j for j in result.jobs}
    assert set(by_id) == {"101", "102", "103", "104"}  # 105 has no title: skipped
    grad = by_id["101"]
    assert grad.company == "Acme"
    assert grad.level == "entry"
    assert grad.work_mode == "onsite"
    assert grad.team == "Engineering"
    assert grad.posted_at == datetime(2026, 11, 20, 15, 0, tzinfo=UTC)
    assert (
        grad.description == "About the role\nBuild APIs in Python & Go.\n\n- FastAPI\n- PostgreSQL"
    )
    assert by_id["103"].level == "senior"  # 5+ years in the description
    assert by_id["104"].level == "unspecified"  # 0-2 years
    # Newest first.
    assert [j.external_id for j in result.jobs] == ["104", "103", "102", "101"]


async def test_lever_normalises_postings() -> None:
    client = http(
        {"/v0/postings/beta": httpx2.Response(200, json=fixture("lever.json"))},
        "https://api.lever.co/v0",
    )
    result = await LeverSource(client, [Board("beta", "Beta")]).search(ALL_LEVELS)

    intern, designer = result.jobs
    assert intern.level == "intern"
    assert intern.employment == "Internship"
    assert intern.work_mode == "hybrid"
    assert intern.location == "Bangalore, Karnataka"
    assert intern.url == "https://jobs.lever.co/beta/aaa-111"
    assert intern.posted_at == datetime.fromtimestamp(1795000000, UTC)
    assert intern.description == (
        "Join our payments team.\n\nWhat you'll do\n- Write Python services\n- Ship features"
        "\n\nWe hire freshers."
    )
    assert designer.work_mode == "remote"
    assert designer.location == "Remote"


async def test_a_failing_board_is_reported_not_fatal() -> None:
    client = http(
        {
            "/v0/postings/beta": httpx2.Response(200, json=fixture("lever.json")),
            "/v0/postings/down": httpx2.Response(503),
            "/v0/postings/slow": httpx2.ConnectTimeout("timeout"),
            "/v0/postings/odd": httpx2.Response(200, json={"ok": False}),
        },
        "https://api.lever.co/v0",
    )
    boards = [Board(t, t) for t in ("beta", "down", "slow", "gone", "odd")]

    result = await LeverSource(client, boards).search(ALL_LEVELS)

    assert len(result.jobs) == 2
    assert sorted(result.failures) == [
        "lever/down: status 503",
        "lever/gone: not found: check the board token",
        "lever/odd: unexpected answer",
        "lever/slow: unreachable (ConnectTimeout)",
    ]


async def test_search_applies_the_query() -> None:
    client = http(
        {"/v1/boards/acme/jobs": httpx2.Response(200, json=fixture("greenhouse.json"))},
        "https://boards-api.greenhouse.io/v1",
    )
    query = JobQuery(keywords=("engineer",), levels=FRESHER_LEVELS, locations=("india",))
    result = await GreenhouseSource(client, [Board("acme", "Acme")]).search(query)
    # 102 senior, 103 senior and US-only remote; 104 is remote anywhere.
    assert [j.external_id for j in result.jobs] == ["104", "101"]
