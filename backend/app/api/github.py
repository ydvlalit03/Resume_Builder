"""GET /github/context: exactly what the model is fed for a repo (HLD §6.3, T3.4)."""

from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.api.deps import GitHubDep
from app.api.errors import ErrorResponse

router = APIRouter(prefix="/github", tags=["github"])

GITHUB_ERRORS: dict[int | str, dict[str, Any]] = {
    404: {"model": ErrorResponse, "description": "Repo not found, or private without access"},
    422: {"model": ErrorResponse, "description": "Not a GitHub repository URL"},
    503: {"model": ErrorResponse, "description": "GitHub rate limit reached or unavailable"},
}


class GitHubContextResponse(BaseModel):
    owner: str
    repo: str
    url: str
    private: bool
    default_branch: str
    head_sha: str | None
    description: str | None
    topics: list[str]
    languages: dict[str, float]
    top_level: list[str]
    commits: list[str]
    readme: str
    readme_truncated: bool
    prompt_text: str


@router.get("/context", response_model=GitHubContextResponse, responses=GITHUB_ERRORS)
async def github_context(
    github: GitHubDep,
    url: str = Query(..., min_length=1, examples=["https://github.com/owner/repo"]),
) -> GitHubContextResponse:
    """Debug view of a repo's context. `prompt_text` is the exact block sent to the model."""
    context = await github.fetch_context(url)
    return GitHubContextResponse(
        owner=context.owner,
        repo=context.repo,
        url=context.url,
        private=context.private,
        default_branch=context.default_branch,
        head_sha=context.head_sha,
        description=context.description,
        topics=context.topics,
        languages=context.languages,
        top_level=context.top_level,
        commits=context.commits,
        readme=context.readme,
        readme_truncated=context.readme_truncated,
        prompt_text=context.as_text(),
    )
