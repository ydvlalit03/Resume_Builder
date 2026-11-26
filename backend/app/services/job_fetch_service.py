"""Scheduled job fetch (T5.6, HLD §10): search every source, store, close what vanished.

One run: search each source with the configured query, de-duplicate and rank
(domain.jobs.merge_and_rank), upsert into `jobs`, and close postings a board stopped
listing. Only boards that answered this run close their jobs, so a board that is down
for a day does not wipe its postings. Adzuna is a search, not a full listing, so its
postings close only after 14 days unseen.

A Postgres advisory lock keeps runs from overlapping (scheduler and the Refresh button).
"""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.db.models import JobFetchRun
from app.adapters.db.repo import JobRepository
from app.adapters.job_sources import Board, JobSource
from app.domain.jobs import JobQuery, SearchResult, merge_and_rank

log = structlog.get_logger()

SEARCH_SOURCE_STALE_AFTER = timedelta(days=14)


class JobFetchBusyError(Exception):
    """Another job fetch is running."""


class JobFetchService:
    def __init__(
        self,
        sources: list[JobSource],
        repo: JobRepository,
        boards: dict[str, tuple[Board, ...]],
        yc: frozenset[str],
        query: JobQuery,
    ) -> None:
        self._sources = sources
        self._repo = repo
        self._boards = boards
        self._yc = yc
        self._query = query

    async def run(self, trigger: str) -> JobFetchRun:
        if not await self._repo.try_lock():
            raise JobFetchBusyError("A job fetch is already running. Try again in a minute.")
        started = datetime.now(UTC)
        run = await self._repo.start_run(trigger, started)
        results: list[tuple[str, SearchResult]] = []
        crashed: set[str] = set()
        for source in self._sources:
            try:
                results.append((source.name, await source.search(self._query)))
            except Exception as exc:
                log.exception("job_source_crashed", source=source.name)
                crashed.add(source.name)
                results.append((source.name, SearchResult(failures=[f"{source.name}: {exc!r}"])))

        ranked = merge_and_rank((r for _, r in results), self._yc)
        run.new = await self._repo.upsert([(r.job, r.yc) for r in ranked], started)
        closed = 0
        for name, result in results:
            if name in crashed:
                continue  # it returned nothing: closing would wipe every posting
            if name in self._boards:
                failed = {f.split(":", 1)[0].split("/", 1)[-1] for f in result.failures}
                answered = [b.company for b in self._boards[name] if b.token not in failed]
                closed += await self._repo.close_unseen(name, answered, started, started)
            elif not result.failures:
                stale_before = started - SEARCH_SOURCE_STALE_AFTER
                closed += await self._repo.close_unseen(name, None, stale_before, started)

        run.sources = [name for name, _ in results]
        run.found = len(ranked)
        run.closed = closed
        run.failures = [f for _, r in results for f in r.failures]
        run.finished_at = datetime.now(UTC)
        log.info(
            "job_fetch_done",
            trigger=trigger,
            found=run.found,
            new=run.new,
            closed=run.closed,
            failures=len(run.failures),
            seconds=round((run.finished_at - started).total_seconds(), 1),
        )
        return run


async def run_on_schedule(
    session_factory: async_sessionmaker[AsyncSession],
    make_service: Callable[[JobRepository], JobFetchService],
    interval: timedelta,
    check_every_s: float = 600,
    first_check_after_s: float = 5,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Forever: every `check_every_s`, run a fetch if the last one started `interval` ago.

    Checking against the last run in the database (not a timer) means restarts, reloads
    and several API processes never fetch more often than `interval`.
    """
    await sleep(first_check_after_s)
    while True:
        try:
            async with session_factory() as session, session.begin():
                repo = JobRepository(session)
                latest = await repo.latest_run()
                due = latest is None or datetime.now(UTC) - latest.started_at >= interval
                if due:
                    await make_service(repo).run("schedule")
        except JobFetchBusyError:
            pass
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("job_fetch_failed")
        await sleep(check_every_s)
