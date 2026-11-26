"""Job sources (T5.4): normalising Greenhouse and Lever postings, levels, remote, filters."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx2
import pytest
from pydantic import SecretStr

from app.adapters.job_sources import (
    BOARDS_PATH,
    YC_PATH,
    AdzunaSource,
    Board,
    GreenhouseSource,
    LeverSource,
    build_sources,
    load_boards,
    load_yc,
)
from app.config import Settings
from app.domain.jobs import (
    FRESHER_LEVELS,
    Job,
    JobQuery,
    SearchResult,
    classify_level,
    company_key,
    html_to_text,
    matches,
    merge_and_rank,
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
    assert matches(job(title="Engineering Intern"), JobQuery(keywords=("engineer",)))
    assert not matches(job(title="HTML Email Designer"), JobQuery(keywords=("ml",)))
    assert not matches(job(title="Supply Chain Analyst"), JobQuery(keywords=("ai",)))
    assert matches(job(title="AI/ML Engineer"), JobQuery(keywords=("ml",)))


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


# ------------------------------------------------------------------ Adzuna (T5.5)


def adzuna_page(n: int) -> dict[str, Any]:
    """A full page (50 results) so the source asks for the next one."""
    return {
        "results": [
            {
                "id": f"p{n}-{i}",
                "title": f"Software Engineer {n}-{i}",
                "redirect_url": f"https://www.adzuna.in/land/ad/p{n}-{i}",
                "company": {"display_name": f"Co {i}"},
                "location": {"display_name": "Pune"},
            }
            for i in range(AdzunaSource.PER_PAGE)
        ]
    }


async def test_adzuna_normalises_results_and_sends_one_query() -> None:
    client = http(
        {"/v1/api/jobs/in/search/1": httpx2.Response(200, json=fixture("adzuna.json"))},
        "https://api.adzuna.com/v1/api",
    )
    source = AdzunaSource(client, "id1", "key1", "in", max_calls=5)

    result = await source.search(
        JobQuery(keywords=("python developer", "data", "software"), levels=ALL_LEVELS.levels)
    )

    assert source.calls == 1  # a short page is the last page
    url = client.seen[0]  # type: ignore[attr-defined]
    assert "app_id=id1" in url and "app_key=key1" in url
    assert "what_or=data+developer+python+software" in url
    assert "sort_by=date" in url
    junior, remote, grad = result.jobs
    assert junior.title == "Junior Python Developer"  # highlight tags removed
    assert junior.description.endswith("SQL…")
    assert junior.description_is_snippet
    assert junior.level == "entry"
    assert junior.employment == "Full-time"
    assert junior.company == "Acme Technologies Pvt Ltd"
    assert remote.work_mode == "remote"  # from the title
    assert remote.level == "senior"  # 6+ years
    assert grad.url == "https://www.adzuna.in/land/ad/5003"


async def test_adzuna_stays_within_its_call_budget() -> None:
    client = http(
        {
            f"/v1/api/jobs/in/search/{n}": httpx2.Response(200, json=adzuna_page(n))
            for n in (1, 2, 3)
        },
        "https://api.adzuna.com/v1/api",
    )
    source = AdzunaSource(client, "id", "key", max_calls=2)
    result = await source.search(ALL_LEVELS)
    assert source.calls == 2
    assert len(result.jobs) == 2 * AdzunaSource.PER_PAGE


@pytest.mark.parametrize(
    ("status", "message"),
    [
        (401, "adzuna/in: the API key was rejected"),
        (429, "adzuna/in: rate limited: the free plan's call limit is used up"),
    ],
)
async def test_adzuna_errors_are_failures(status: int, message: str) -> None:
    client = http(
        {"/v1/api/jobs/in/search/1": httpx2.Response(status)}, "https://api.adzuna.com/v1/api"
    )
    result = await AdzunaSource(client, "id", "bad").search(ALL_LEVELS)
    assert result.jobs == [] and result.failures == [message]


def test_adzuna_is_only_built_with_a_key() -> None:
    gh = httpx2.AsyncClient()
    names = [s.name for s in build_sources(gh, gh, gh, Settings(adzuna_app_id=None))]
    assert names == ["greenhouse", "lever"]
    keyed = Settings(adzuna_app_id="id", adzuna_app_key=SecretStr("key"))
    assert [s.name for s in build_sources(gh, gh, gh, keyed)] == ["greenhouse", "lever", "adzuna"]


# ------------------------------------------------------------------ ranking (T5.5)


@pytest.mark.parametrize(
    ("a", "b"),
    [("Stripe, Inc.", "stripe"), ("Scale AI", "ScaleAI"), ("Acme Technologies Pvt Ltd", "Acme")],
)
def test_company_key(a: str, b: str) -> None:
    assert company_key(a) == company_key(b)


def test_yc_list_loads() -> None:
    yc = load_yc(YC_PATH)
    assert company_key("Stripe") in yc and company_key("Razorpay") in yc
    assert company_key("Rubrik") not in yc


def at(day: int) -> datetime:
    return datetime(2026, 11, day, tzinfo=UTC)


def test_rank_puts_yc_then_fresher_roles_then_newest() -> None:
    yc = frozenset({company_key("Stripe")})
    results = [
        SearchResult(
            jobs=[
                job(
                    external_id="old-yc",
                    company="Stripe",
                    title="Software Engineer",
                    posted_at=at(1),
                ),
                job(
                    external_id="new", company="Rubrik", title="Software Engineer", posted_at=at(20)
                ),
                job(
                    external_id="intern",
                    company="Rubrik",
                    title="SWE Intern",
                    level="intern",
                    posted_at=at(2),
                ),
                job(
                    external_id="newer", company="Zeta", title="Backend Engineer", posted_at=at(22)
                ),
            ]
        )
    ]
    ranked = merge_and_rank(results, yc)
    assert [r.job.external_id for r in ranked] == ["old-yc", "intern", "newer", "new"]
    assert [r.yc for r in ranked] == [True, False, False, False]


def test_duplicates_keep_the_full_description() -> None:
    snippet = job(
        source="adzuna",
        external_id="a",
        company="Stripe, Inc.",
        location="Bengaluru",
        description="short…",
        description_is_snippet=True,
    )
    full = job(
        external_id="g", company="Stripe", location="Bengaluru, India", description="All of it"
    )
    ranked = merge_and_rank([SearchResult(jobs=[snippet]), SearchResult(jobs=[full])], frozenset())
    assert [r.job.external_id for r in ranked] == ["g"]


def test_same_title_twice_on_one_board_is_two_postings() -> None:
    a = job(external_id="1", title="Software Engineer")
    b = job(external_id="2", title="Software Engineer")
    assert len(merge_and_rank([SearchResult(jobs=[a, b])], frozenset())) == 2
