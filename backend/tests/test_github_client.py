"""GitHub context fetcher (T3.4) against a fake GitHub: parsing, context, cache, errors."""

import time

import httpx2
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.adapters.github_client import (
    README_MAX_CHARS,
    GitHubClient,
    GitHubRateLimitError,
    GitHubUnavailableError,
    InvalidRepoUrlError,
    RepoNotFoundError,
    parse_repo_url,
)
from tests.fakes import SHA, FakeGitHub


@pytest.fixture
def fake(fake_github: FakeGitHub) -> FakeGitHub:
    return fake_github


# ------------------------------------------------------------------ URL parsing


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/lalit/sports-bot",
        "https://github.com/lalit/sports-bot/",
        "https://github.com/lalit/sports-bot.git",
        "https://www.github.com/lalit/sports-bot/tree/main/src",
        "http://github.com/lalit/sports-bot#readme",
        "github.com/lalit/sports-bot",
        "git@github.com:lalit/sports-bot.git",
        "  https://github.com/lalit/sports-bot  ",
    ],
)
def test_parse_repo_url_accepts_common_forms(url: str) -> None:
    assert parse_repo_url(url) == ("lalit", "sports-bot")


@pytest.mark.parametrize(
    "url",
    [
        "https://gitlab.com/lalit/sports-bot",
        "https://github.com/lalit",
        "https://github.com.evil.com/lalit/sports-bot",
        "https://github.com/../../etc/passwd",
        "not a url",
    ],
)
def test_parse_repo_url_rejects_others(url: str) -> None:
    with pytest.raises(InvalidRepoUrlError):
        parse_repo_url(url)


# ------------------------------------------------------------------ context


async def test_context_has_everything_the_model_needs(github: GitHubClient) -> None:
    context = await github.fetch_context("https://github.com/lalit/sports-bot")

    assert (context.owner, context.repo, context.head_sha) == ("lalit", "sports-bot", SHA)
    assert context.description == "RAG chatbot for live sports"
    assert context.topics == ["rag", "langchain"]
    assert context.languages == {"Python": 75.0, "TypeScript": 25.0}
    assert context.top_level == ["api/", "src/", "Dockerfile", "README.md"]
    assert context.commits == [
        "feat: stream match updates with Pathway",
        "fix: retry LangChain calls",
    ]
    assert context.readme.startswith("# Sports bot")
    text = context.as_text()
    assert "Languages: Python (75%), TypeScript (25%)" in text
    assert "- fix: retry LangChain calls" in text
    assert "Built with LangChain and Pathway." in text


async def test_readme_is_truncated(github: GitHubClient, fake: FakeGitHub) -> None:
    fake.readme = "x" * (README_MAX_CHARS + 500)

    context = await github.fetch_context("https://github.com/lalit/sports-bot")

    assert len(context.readme) == README_MAX_CHARS
    assert context.readme_truncated
    assert "README (truncated):" in context.as_text()


async def test_missing_readme_is_fine(github: GitHubClient, fake: FakeGitHub) -> None:
    fake.override = lambda req: httpx2.Response(404) if req.url.path.endswith("/readme") else None

    context = await github.fetch_context("https://github.com/lalit/sports-bot")

    assert context.readme == ""
    assert "README:" not in context.as_text()


async def test_empty_repo_has_no_commits(github: GitHubClient, fake: FakeGitHub) -> None:
    fake.sha = None
    fake.override = lambda req: httpx2.Response(404) if req.url.path.endswith("/contents") else None

    context = await github.fetch_context("https://github.com/lalit/sports-bot")

    assert context.head_sha is None
    assert context.commits == []
    assert context.top_level == []
    assert not any(p.endswith("/commits") for p in fake.requests)


async def test_private_repo_is_marked(github: GitHubClient, fake: FakeGitHub) -> None:
    fake.private = True
    assert (await github.fetch_context("https://github.com/lalit/sports-bot")).private


# ------------------------------------------------------------------ cache


async def test_same_head_sha_is_served_from_cache(github: GitHubClient, fake: FakeGitHub) -> None:
    first = await github.fetch_context("https://github.com/lalit/sports-bot")
    calls_after_first = len(fake.requests)

    second = await github.fetch_context("https://github.com/Lalit/Sports-Bot")

    assert second is first
    # Only repo metadata + HEAD sha are re-checked.
    assert len(fake.requests) - calls_after_first == 2


async def test_new_push_refreshes_the_context(github: GitHubClient, fake: FakeGitHub) -> None:
    await github.fetch_context("https://github.com/lalit/sports-bot")
    fake.sha = "b" * 40
    fake.readme = "# New README"

    context = await github.fetch_context("https://github.com/lalit/sports-bot")

    assert context.readme == "# New README"


# ------------------------------------------------------------------ errors


async def test_missing_repo_is_not_found(github: GitHubClient) -> None:
    with pytest.raises(RepoNotFoundError, match="private"):
        await github.fetch_context("https://github.com/lalit/nope")


@pytest.mark.parametrize("status", [403, 429])
async def test_rate_limit_reports_when_to_retry(
    github: GitHubClient, fake: FakeGitHub, status: int
) -> None:
    reset = int(time.time()) + 120
    fake.override = lambda req: httpx2.Response(
        status, headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": str(reset)}
    )

    with pytest.raises(GitHubRateLimitError) as info:
        await github.fetch_context("https://github.com/lalit/sports-bot")
    assert 100 <= info.value.retry_after_s <= 120


async def test_secondary_rate_limit_uses_retry_after(
    github: GitHubClient, fake: FakeGitHub
) -> None:
    fake.override = lambda req: httpx2.Response(403, headers={"retry-after": "30"})

    with pytest.raises(GitHubRateLimitError) as info:
        await github.fetch_context("https://github.com/lalit/sports-bot")
    assert info.value.retry_after_s == 30


async def test_other_errors_are_unavailable(github: GitHubClient, fake: FakeGitHub) -> None:
    fake.override = lambda req: httpx2.Response(502)

    with pytest.raises(GitHubUnavailableError):
        await github.fetch_context("https://github.com/lalit/sports-bot")


async def test_network_error_is_unavailable(github: GitHubClient, fake: FakeGitHub) -> None:
    def boom(req: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("down", request=req)

    fake.override = boom

    with pytest.raises(GitHubUnavailableError):
        await github.fetch_context("https://github.com/lalit/sports-bot")


# ------------------------------------------------------------------ endpoint


@pytest.fixture
def api(app: FastAPI) -> TestClient:
    # No `client` fixture: this route needs no database. Lifespan does not run here.
    return TestClient(app)


def test_context_endpoint_returns_prompt_text(api: TestClient) -> None:
    resp = api.get("/api/v1/github/context", params={"url": "github.com/lalit/sports-bot"})

    assert resp.status_code == 200
    body = resp.json()
    assert body["repo"] == "sports-bot"
    assert body["prompt_text"].startswith("Repository: lalit/sports-bot")


@pytest.mark.parametrize(
    ("url", "status", "error_type"),
    [
        ("https://github.com/lalit/nope", 404, "repo_not_found"),
        ("https://gitlab.com/lalit/x", 422, "invalid_repo_url"),
    ],
)
def test_context_endpoint_errors(api: TestClient, url: str, status: int, error_type: str) -> None:
    resp = api.get("/api/v1/github/context", params={"url": url})

    assert resp.status_code == status
    assert resp.json()["type"] == error_type


def test_rate_limit_endpoint_sets_retry_after(api: TestClient, fake: FakeGitHub) -> None:
    fake.override = lambda req: httpx2.Response(429, headers={"retry-after": "42"})

    resp = api.get("/api/v1/github/context", params={"url": "github.com/lalit/sports-bot"})

    assert resp.status_code == 503
    assert resp.headers["retry-after"] == "42"
    assert resp.json()["type"] == "github_rate_limited"
