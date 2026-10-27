"""GitHub REST client that collects what the model may know about a repo (HLD §7.3, T3.4).

Context = description, topics, languages, top-level files, the last 30 commit messages and
the README (truncated). It is both the prompt input and the fact-check source, so bullets
can only name technologies that show up in the repo.

Cached in memory by (repo, HEAD sha): a new push changes the sha and refreshes the context.
"""

import asyncio
import re
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

import httpx2
import structlog

log = structlog.get_logger()

GITHUB_API_URL = "https://api.github.com"
README_MAX_CHARS = 6000
COMMITS_PER_PAGE = 30

_REPO_URL_RE = re.compile(
    r"^(?:https?://)?(?:www\.)?github\.com[/:]"
    r"(?P<owner>[A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))/"
    r"(?P<repo>[A-Za-z0-9._-]{1,100}?)(?:\.git)?(?:[/#?].*)?$"
)
_SSH_URL_RE = re.compile(r"^git@github\.com:(?P<owner>[A-Za-z0-9-]+)/(?P<repo>[\w.-]+?)(?:\.git)?$")


class GitHubError(Exception):
    """Base class for GitHub failures the API turns into HTTP errors."""


class InvalidRepoUrlError(GitHubError):
    """Not a github.com repository URL."""


class RepoNotFoundError(GitHubError):
    """404: the repo does not exist, or it is private and the token cannot see it."""


class GitHubRateLimitError(GitHubError):
    def __init__(self, retry_after_s: int) -> None:
        super().__init__(f"GitHub rate limit reached; try again in {retry_after_s} s")
        self.retry_after_s = retry_after_s


class GitHubUnavailableError(GitHubError):
    """GitHub is down, unreachable or refused for another reason."""


def parse_repo_url(url: str) -> tuple[str, str]:
    """`https://github.com/o/r`, `github.com/o/r/tree/main`, `git@github.com:o/r.git` -> (o, r)."""
    url = url.strip()
    match = _REPO_URL_RE.match(url) or _SSH_URL_RE.match(url)
    if match is None:
        raise InvalidRepoUrlError(f"Not a GitHub repository URL: {url!r}")
    return match["owner"], match["repo"]


@dataclass(frozen=True)
class RepoContext:
    owner: str
    repo: str
    url: str
    private: bool
    default_branch: str
    head_sha: str | None  # None for an empty repo
    description: str | None
    topics: list[str]
    languages: dict[str, float]  # name -> share of code, 0-100, largest first
    top_level: list[str]  # folders end with "/"
    commits: list[str]  # first line of each message, newest first, merges skipped
    readme: str
    readme_truncated: bool

    def as_text(self) -> str:
        """The block the model reads and the fact checker checks against."""
        lines = [f"Repository: {self.owner}/{self.repo}"]
        if self.description:
            lines.append(f"Description: {self.description}")
        if self.topics:
            lines.append(f"Topics: {', '.join(self.topics)}")
        if self.languages:
            langs = ", ".join(f"{name} ({share:.0f}%)" for name, share in self.languages.items())
            lines.append(f"Languages: {langs}")
        if self.top_level:
            lines.append(f"Top-level files and folders: {', '.join(self.top_level)}")
        if self.commits:
            lines.append("Recent commit messages:")
            lines.extend(f"- {c}" for c in self.commits)
        if self.readme:
            lines.append("README" + (" (truncated)" if self.readme_truncated else "") + ":")
            lines.append(self.readme)
        return "\n".join(lines)


class GitHubClient:
    def __init__(self, http: httpx2.AsyncClient, cache_size: int = 64) -> None:
        self._http = http
        self._cache: OrderedDict[tuple[str, str, str | None], RepoContext] = OrderedDict()
        self._cache_size = cache_size

    async def fetch_context(self, url: str) -> RepoContext:
        owner, repo = parse_repo_url(url)
        base = f"/repos/{owner}/{repo}"
        meta = await self._get_json(base)
        owner, repo = meta["owner"]["login"], meta["name"]  # canonical case
        branch = str(meta["default_branch"])
        head_sha = await self._head_sha(base, branch)

        key = (owner.lower(), repo.lower(), head_sha)
        if head_sha is not None and key in self._cache:
            self._cache.move_to_end(key)
            log.info("github_context", repo=f"{owner}/{repo}", cached=True)
            return self._cache[key]

        started = time.perf_counter()
        readme, languages, contents, commits = await asyncio.gather(
            self._readme(base),
            self._get_json(f"{base}/languages"),
            self._get_json(f"{base}/contents", missing_ok=True),
            self._get_json(f"{base}/commits", params={"per_page": COMMITS_PER_PAGE, "sha": branch})
            if head_sha
            else _none(),
        )
        context = RepoContext(
            owner=owner,
            repo=repo,
            url=str(meta.get("html_url") or f"https://github.com/{owner}/{repo}"),
            private=bool(meta.get("private")),
            default_branch=branch,
            head_sha=head_sha,
            description=meta.get("description") or None,
            topics=[str(t) for t in meta.get("topics") or []],
            languages=_language_shares(languages or {}),
            top_level=_top_level(contents),
            commits=_commit_subjects(commits),
            readme=readme[:README_MAX_CHARS],
            readme_truncated=len(readme) > README_MAX_CHARS,
        )
        self._cache[key] = context
        if len(self._cache) > self._cache_size:
            self._cache.popitem(last=False)
        log.info(
            "github_context",
            repo=f"{owner}/{repo}",
            cached=False,
            fetch_ms=round((time.perf_counter() - started) * 1000),
        )
        return context

    async def _head_sha(self, base: str, branch: str) -> str | None:
        resp = await self._request(
            f"{base}/commits/{branch}",
            headers={"Accept": "application/vnd.github.sha"},
            missing_ok=True,
        )
        if resp is None or resp.status_code == 409:  # 409: empty repository
            return None
        return resp.text.strip()

    async def _readme(self, base: str) -> str:
        resp = await self._request(
            f"{base}/readme", headers={"Accept": "application/vnd.github.raw+json"}, missing_ok=True
        )
        return resp.text if resp is not None else ""

    async def _get_json(
        self, path: str, *, params: dict[str, Any] | None = None, missing_ok: bool = False
    ) -> Any:
        resp = await self._request(path, params=params, missing_ok=missing_ok)
        if resp is None or resp.status_code == 409:
            return None
        return resp.json()

    async def _request(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        missing_ok: bool = False,
    ) -> httpx2.Response | None:
        """GET with GitHub's error semantics. Returns None for a 404 when `missing_ok`."""
        try:
            resp = await self._http.get(path, params=params, headers=headers)
        except httpx2.TransportError as exc:
            raise GitHubUnavailableError(f"GitHub unreachable: {exc!r}") from exc

        if resp.status_code in (200, 409):
            return resp
        if resp.status_code == 404:
            if missing_ok:
                return None
            raise RepoNotFoundError(
                "Repository not found. If it is private, GITHUB_TOKEN must have access to it."
            )
        if resp.status_code in (403, 429) and _is_rate_limited(resp):
            raise GitHubRateLimitError(_retry_after(resp))
        raise GitHubUnavailableError(f"GitHub answered {resp.status_code} for {path}")


async def _none() -> None:
    return None


def _is_rate_limited(resp: httpx2.Response) -> bool:
    return resp.headers.get("x-ratelimit-remaining") == "0" or "retry-after" in resp.headers


def _retry_after(resp: httpx2.Response) -> int:
    if "retry-after" in resp.headers:
        return max(1, int(resp.headers["retry-after"]))
    reset = int(resp.headers.get("x-ratelimit-reset", "0"))
    return max(1, reset - int(time.time())) if reset else 60


def _language_shares(raw: dict[str, int]) -> dict[str, float]:
    total = sum(raw.values())
    if not total:
        return {}
    ranked = sorted(raw.items(), key=lambda kv: kv[1], reverse=True)
    return {name: round(100 * size / total, 1) for name, size in ranked}


def _top_level(contents: Any) -> list[str]:
    if not isinstance(contents, list):
        return []
    entries = [str(e["name"]) + ("/" if e.get("type") == "dir" else "") for e in contents]
    return sorted(entries, key=lambda name: (not name.endswith("/"), name.lower()))


def _commit_subjects(commits: Any) -> list[str]:
    if not isinstance(commits, list):
        return []
    subjects: list[str] = []
    for c in commits:
        subject = str(c["commit"]["message"]).splitlines()[0].strip()
        if subject and not subject.startswith(("Merge pull request", "Merge branch")):
            subjects.append(subject)
    return subjects
