"""Manual check of the job sources (T5.4, T5.5): every board in app/data/job_boards.yaml,
plus Adzuna when ADZUNA_APP_ID and ADZUNA_APP_KEY are set. Ranked as GET /jobs will be.

Run, for example:
    uv run python -m scripts.fetch_jobs --keyword engineer --keyword data --location india
    uv run python -m scripts.fetch_jobs --remote --all-levels
"""

import argparse
import asyncio
from collections import Counter

import httpx2

from app.adapters.job_sources import (
    ADZUNA_API_URL,
    GREENHOUSE_API_URL,
    LEVER_API_URL,
    build_sources,
    load_yc,
)
from app.config import get_settings
from app.domain.jobs import FRESHER_LEVELS, JobQuery, merge_and_rank


async def main(args: argparse.Namespace) -> None:
    query = JobQuery(
        keywords=tuple(args.keyword),
        levels=frozenset({"intern", "entry", "unspecified", "senior"})
        if args.all_levels
        else FRESHER_LEVELS,
        remote_only=args.remote,
        locations=tuple(args.location),
    )
    async with (
        httpx2.AsyncClient(base_url=GREENHOUSE_API_URL, timeout=20) as gh,
        httpx2.AsyncClient(base_url=LEVER_API_URL, timeout=20) as lever,
        httpx2.AsyncClient(base_url=ADZUNA_API_URL, timeout=20) as adzuna,
    ):
        sources = build_sources(gh, lever, adzuna, get_settings())
        results = [await source.search(query) for source in sources]
    ranked = merge_and_rank(results, load_yc())
    jobs = [r.job for r in ranked]
    for r in ranked[: args.limit]:
        job = r.job
        posted = job.posted_at.date().isoformat() if job.posted_at else "?"
        tags = f"[{job.level:<11}] [{job.work_mode:<7}] [{job.source:<10}]{' YC' if r.yc else ''}"
        print(f"{posted}  {tags} {job.company}: {job.title} ({job.location})")
    print(f"\nsources: {[s.name for s in sources]}")
    print(f"\n{len(jobs)} jobs  by level: {dict(Counter(j.level for j in jobs))}")
    print(f"by mode: {dict(Counter(j.work_mode for j in jobs))}")
    for failure in (f for r in results for f in r.failures):
        print("FAILED", failure)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keyword", action="append", default=[], help="any of these in the title")
    parser.add_argument("--location", action="append", default=[], help="any of these, or remote")
    parser.add_argument("--remote", action="store_true", help="remote only")
    parser.add_argument("--all-levels", action="store_true", help="include senior roles")
    parser.add_argument("--limit", type=int, default=40)
    asyncio.run(main(parser.parse_args()))
