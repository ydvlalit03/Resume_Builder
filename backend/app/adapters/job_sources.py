"""Job sources (T5.4, HLD §10): `search(query) -> SearchResult`, one class per API.

Greenhouse and Lever publish every company's open jobs as public JSON, no key needed, so
each source reads the boards listed in app/data/job_boards.yaml and filters locally.
One board failing (renamed, down) never fails the search: it is reported in `failures`.
"""

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol

import httpx2
import structlog
import yaml

from app.domain.jobs import Job, JobQuery, SearchResult, classify_level, html_to_text, matches
from app.domain.jobs import plain as plain_text
from app.domain.jobs import work_mode as detect_work_mode

log = structlog.get_logger()

GREENHOUSE_API_URL = "https://boards-api.greenhouse.io/v1"
LEVER_API_URL = "https://api.lever.co/v0"
BOARDS_PATH = Path(__file__).resolve().parent.parent / "data" / "job_boards.yaml"
CONCURRENT_BOARDS = 4  # polite to public APIs, still quick for ~30 boards


@dataclass(frozen=True)
class Board:
    token: str  # the company's slug in the source's URLs: boards.greenhouse.io/<token>
    company: str  # display name


class JobSource(Protocol):
    name: str

    async def search(self, query: JobQuery) -> SearchResult: ...


class BoardError(Exception):
    """One board could not be read."""


class _BoardSource:
    """Shared fetch-every-board-then-filter logic."""

    name = "board"

    def __init__(self, http: httpx2.AsyncClient, boards: list[Board]) -> None:
        self._http = http
        self._boards = boards

    async def search(self, query: JobQuery) -> SearchResult:
        result = SearchResult()
        limit = asyncio.Semaphore(CONCURRENT_BOARDS)

        async def one(board: Board) -> None:
            async with limit:
                try:
                    jobs = await self.fetch(board)
                except BoardError as exc:
                    log.warning(
                        "job_board_failed", source=self.name, board=board.token, error=str(exc)
                    )
                    result.failures.append(f"{self.name}/{board.token}: {exc}")
                    return
            result.jobs += [j for j in jobs if matches(j, query)]

        await asyncio.gather(*(one(b) for b in self._boards))
        result.jobs.sort(
            key=lambda j: j.posted_at or datetime.min.replace(tzinfo=UTC), reverse=True
        )
        log.info(
            "job_search",
            source=self.name,
            boards=len(self._boards),
            jobs=len(result.jobs),
            failures=len(result.failures),
        )
        return result

    async def fetch(self, board: Board) -> list[Job]:
        raise NotImplementedError

    async def _get_json(self, url: str, params: dict[str, str]) -> Any:
        try:
            resp = await self._http.get(url, params=params)
        except httpx2.TransportError as exc:
            raise BoardError(f"unreachable ({type(exc).__name__})") from exc
        if resp.status_code == 404:
            raise BoardError("not found: check the board token")
        if resp.status_code != 200:
            raise BoardError(f"status {resp.status_code}")
        try:
            return resp.json()
        except ValueError as exc:
            raise BoardError("not JSON") from exc


class GreenhouseSource(_BoardSource):
    name = "greenhouse"

    async def fetch(self, board: Board) -> list[Job]:
        data = await self._get_json(f"/boards/{board.token}/jobs", {"content": "true"})
        raw_jobs = data.get("jobs") if isinstance(data, dict) else None
        if not isinstance(raw_jobs, list):
            raise BoardError("unexpected answer")
        return [job for raw in raw_jobs if (job := self._job(board, raw)) is not None]

    def _job(self, board: Board, raw: dict[str, Any]) -> Job | None:
        try:
            title = str(raw["title"]).strip()
            location = str((raw.get("location") or {}).get("name") or "").strip()
            departments = raw.get("departments") or []
            description = html_to_text(str(raw.get("content") or ""))
            return Job(
                source=self.name,
                external_id=str(raw["id"]),
                company=board.company,
                title=title,
                url=str(raw["absolute_url"]),
                location=location,
                work_mode=detect_work_mode(location),
                level=classify_level(title, description=description),
                posted_at=_iso(raw.get("first_published") or raw.get("updated_at")),
                description=description,
                team=str(departments[0]["name"]) if departments else None,
            )
        except (KeyError, TypeError) as exc:
            log.warning("job_skipped", source=self.name, board=board.token, error=repr(exc))
            return None


class LeverSource(_BoardSource):
    name = "lever"

    async def fetch(self, board: Board) -> list[Job]:
        data = await self._get_json(f"/postings/{board.token}", {"mode": "json"})
        if not isinstance(data, list):
            raise BoardError("unexpected answer")  # e.g. {"ok": false} for unknown boards
        return [job for raw in data if (job := self._job(board, raw)) is not None]

    def _job(self, board: Board, raw: dict[str, Any]) -> Job | None:
        try:
            title = str(raw["text"]).strip()
            cats = raw.get("categories") or {}
            location = str(cats.get("location") or ", ".join(cats.get("allLocations") or []))
            employment = cats.get("commitment")
            lists = [
                f"{item.get('text', '')}\n{html_to_text(str(item.get('content', '')))}"
                for item in raw.get("lists") or []
            ]
            created = raw.get("createdAt")
            description = plain_text(
                [raw.get("descriptionPlain"), *lists, raw.get("additionalPlain")]
            )
            return Job(
                source=self.name,
                external_id=str(raw["id"]),
                company=board.company,
                title=title,
                url=str(raw["hostedUrl"]),
                location=location.strip(),
                work_mode=detect_work_mode(location, raw.get("workplaceType")),
                level=classify_level(title, employment, description),
                posted_at=datetime.fromtimestamp(created / 1000, UTC)
                if isinstance(created, int | float)
                else None,
                description=description,
                team=cats.get("team"),
                employment=employment,
            )
        except (KeyError, TypeError) as exc:
            log.warning("job_skipped", source=self.name, board=board.token, error=repr(exc))
            return None


def _iso(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value).astimezone(UTC)
    except ValueError:
        return None


@lru_cache
def load_boards(path: Path = BOARDS_PATH) -> dict[str, tuple[Board, ...]]:
    """{source name: boards} from the YAML list of companies to follow."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {
        source: tuple(Board(str(b["token"]), str(b.get("company") or b["token"])) for b in boards)
        for source, boards in raw.items()
        if isinstance(boards, list)
    }


def build_sources(
    greenhouse_http: httpx2.AsyncClient, lever_http: httpx2.AsyncClient
) -> list[JobSource]:
    boards = load_boards()
    return [
        GreenhouseSource(greenhouse_http, list(boards.get("greenhouse", ()))),
        LeverSource(lever_http, list(boards.get("lever", ()))),
    ]
