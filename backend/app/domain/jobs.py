"""Job postings from any source, in one shape (T5.4, HLD §10).

Pure functions: what level a title is, whether a job is remote, turning posting HTML
into the plain text that /match and /tailor read, and filtering by a query. Fetching
lives in adapters/job_sources.py.
"""

import html
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

WorkMode = Literal["remote", "hybrid", "onsite", "unknown"]
# What a fresher cares about: can I apply? "unspecified" titles ("Software Engineer")
# are often open to new grads, so they are not filtered out by default.
Level = Literal["intern", "entry", "unspecified", "senior"]
FRESHER_LEVELS: frozenset[Level] = frozenset({"intern", "entry", "unspecified"})

DESCRIPTION_MAX_CHARS = 20000  # the /match and /tailor JD limit


@dataclass(frozen=True)
class Job:
    source: str  # "greenhouse", "lever"
    external_id: str  # the source's id, unique per (source, company)
    company: str
    title: str
    url: str
    location: str
    work_mode: WorkMode
    level: Level
    posted_at: datetime | None
    description: str  # plain text, ready to paste into /match or /tailor
    team: str | None = None
    employment: str | None = None  # "Full-time", "Internship", ... when the source says
    # Aggregators return a ~500-character snippet; the full posting is behind `url`.
    description_is_snippet: bool = False


@dataclass(frozen=True)
class JobQuery:
    keywords: tuple[str, ...] = ()  # any of them in the title (empty: all titles)
    levels: frozenset[Level] = FRESHER_LEVELS
    remote_only: bool = False
    locations: tuple[str, ...] = ()  # any of them in the location, or remote (empty: all)


# ------------------------------------------------------------------ level

_INTERN = re.compile(
    r"\b(intern|internship|co-?op|apprentice(ship)?|trainee|summer analyst)\b", re.I
)
_ENTRY = re.compile(
    r"\b(new grad(uate)?|entry[- ]level|junior|jr\.?|fresher|early career|"
    r"(engineer|developer|analyst|scientist)\s+(i|1)\b)",
    re.I,
)
_SENIOR = re.compile(
    r"\b(senior|sr\.?|staff|principal|lead|manager|director|head|vp|vice president|"
    r"architect|distinguished|fellow|chief|intermediate|mid[- ]level|"
    r"(engineer|developer|scientist)\s+(ii|iii|iv|[2-5])\b)"
    # A trailing grade: "Account Executive 4", "Data Scientist III".
    r"|\b(ii|iii|iv|[2-5])\s*$",
    re.I,
)
# Weak hints, only when nothing says senior: "University Recruiting Manager" is not entry.
_ENTRY_HINT = re.compile(r"\b(graduate|university|campus|associate)\b", re.I)


# "3+ years of experience", "5-8 yrs experience", "Experience : 5-8 yrs".
_YEARS = re.compile(
    r"(?:experience\W{0,4})?\b(\d{1,2})\s*\+?\s*(?:(?:-|\u2013|to)\s*\d{1,2}\s*\+?\s*)?"
    r"(?:years?|yrs?)\b(?:[^.\n]{0,40}\bexperience)?",
    re.I,
)
SENIOR_MIN_YEARS = 3


def min_years(text: str) -> int | None:
    """The smallest experience requirement stated, e.g. 3 for "3+ years of experience".
    Only counts numbers tied to the word "experience", so "a 4-year degree" is ignored."""
    years = [
        int(m[1]) for m in _YEARS.finditer(text) if "experience" in m[0].lower() and int(m[1]) <= 30
    ]
    return min(years) if years else None


def classify_level(title: str, employment: str | None = None, description: str = "") -> Level:
    """Intern first: "Intern, Staff Infrastructure team" is an internship. Then clear
    entry-level words, then senior words, then weak entry hints."""
    if _INTERN.search(title) or (employment or "").lower() == "internship":
        return "intern"
    if _ENTRY.search(title):
        return "entry"
    if _SENIOR.search(title):
        return "senior"
    years = min_years(f"{title}\n{description}")
    if years is not None and years >= SENIOR_MIN_YEARS:
        return "senior"
    if _ENTRY_HINT.search(title):
        return "entry"
    return "unspecified"


# ------------------------------------------------------------------ work mode


def work_mode(location: str, declared: str | None = None) -> WorkMode:
    """The source's own field when it has one (Lever's workplaceType), else the location."""
    declared = (declared or "").lower().replace("-", "")
    if declared in {"remote", "hybrid", "onsite"}:
        return declared  # type: ignore[return-value]
    text = location.lower()
    if "remote" in text or "anywhere" in text:
        return "remote"
    if "hybrid" in text:
        return "hybrid"
    return "onsite" if text.strip() else "unknown"


# ------------------------------------------------------------------ text

_BLOCK = re.compile(r"<\s*(br|/p|/div|/h[1-6]|/tr|/ul|/ol)\b[^>]*>", re.I)
_LI = re.compile(r"<\s*li\b[^>]*>", re.I)
_TAG = re.compile(r"<[^>]+>")


def html_to_text(raw: str) -> str:
    """Posting HTML (Greenhouse sends it entity-escaped) as readable plain text."""
    text = html.unescape(raw)
    if "&lt;" in raw or "&gt;" in raw:
        text = html.unescape(text)  # escaped twice is common in feeds; once more is harmless
    text = _LI.sub("\n- ", text)
    text = _BLOCK.sub("\n", text)
    text = _TAG.sub("", text)
    text = html.unescape(text).replace("\u00a0", " ")
    lines = [" ".join(line.split()) for line in text.splitlines()]
    out: list[str] = []
    for line in lines:
        if line or (out and out[-1]):  # collapse runs of blank lines
            out.append(line)
    return "\n".join(out).strip()[:DESCRIPTION_MAX_CHARS]


def plain(parts: Iterable[str | None]) -> str:
    """Join plain-text pieces (Lever's description, lists, closing) the same way."""
    text = "\n\n".join(p.strip() for p in parts if p and p.strip())
    if "<" in text:
        return html_to_text(text)
    return text.replace("\u00a0", " ")[:DESCRIPTION_MAX_CHARS]


# ------------------------------------------------------------------ query


def keyword_in(keyword: str, title: str) -> bool:
    """At a word start: "engineer" finds "Engineering", "ml" does not find "HTML"."""
    pattern = r"(?<![a-z0-9])" + re.escape(keyword.lower())
    return re.search(pattern, title.lower()) is not None


def matches(job: Job, query: JobQuery) -> bool:
    if job.level not in query.levels:
        return False
    if query.remote_only and job.work_mode != "remote":
        return False
    if query.keywords and not any(keyword_in(k, job.title) for k in query.keywords):
        return False
    if query.locations:
        place = job.location.lower()
        named = any(loc.lower() in place for loc in query.locations)
        # "Remote - US" is remote for people in the US only; "Remote" or "Anywhere" is not.
        if not named and not (job.work_mode == "remote" and remote_anywhere(job.location)):
            return False
    return True


_ANYWHERE = re.compile(r"\b(anywhere|worldwide|global|international)\b", re.I)
_REMOTE_WORDS = re.compile(r"\b(remote|first|friendly|fully|100%|work from home|wfh)\b", re.I)


def remote_anywhere(location: str) -> bool:
    """True for "Remote", "Remote (Anywhere)", "Worldwide"; false for "Remote - US"."""
    if _ANYWHERE.search(location):
        return True
    rest = _REMOTE_WORDS.sub("", location)
    return not re.sub(r"[\s,;:/()\-\u2013]+", "", rest)


@dataclass
class SearchResult:
    jobs: list[Job] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)  # "greenhouse/acme: not found"


# ------------------------------------------------------------------ merging and ranking (T5.5)

_COMPANY_SUFFIX = re.compile(
    r"\b(inc|llc|ltd|limited|pvt|private|corp|corporation|co|gmbh|plc|technologies|"
    r"technology|labs|india|software|hq)\b\.?",
    re.I,
)


def company_key(name: str) -> str:
    """ "Stripe, Inc." and "stripe" are the same company; "Scale AI" and "ScaleAI" too."""
    return re.sub(r"[^a-z0-9]", "", _COMPANY_SUFFIX.sub("", name.lower()))


def _title_key(title: str) -> str:
    return re.sub(r"[^a-z0-9]", "", title.lower())


@dataclass(frozen=True)
class RankedJob:
    job: Job
    yc: bool  # the company went through Y Combinator


_FRESHER_FIRST: dict[Level, int] = {"intern": 0, "entry": 0, "unspecified": 1, "senior": 2}


def merge_and_rank(results: Iterable[SearchResult], yc: frozenset[str]) -> list[RankedJob]:
    """All sources' jobs, each posting once, best first (HLD §10).

    Duplicates across sources (same company, title and place, e.g. a Stripe job from
    Greenhouse and again via Adzuna) keep the copy with the full description. Within one
    source every posting is kept. Order: YC companies, then roles
    that say intern or entry level, then newest.
    """
    best: dict[tuple[str, ...], Job] = {}
    for result in results:
        for job in result.jobs:
            key: tuple[str, ...] = (
                company_key(job.company),
                _title_key(job.title),
                company_key(job.location),
            )
            kept = best.get(key)
            if kept is not None and kept.source == job.source:
                # Same title twice on one board (two teams): two real postings.
                key = (*key, job.source, job.external_id)
                kept = None
            if kept is None or (kept.description_is_snippet and not job.description_is_snippet):
                best[key] = job
    ranked = [RankedJob(j, company_key(j.company) in yc) for j in best.values()]
    ranked.sort(key=lambda r: r.job.posted_at.timestamp() if r.job.posted_at else 0, reverse=True)
    ranked.sort(key=lambda r: (not r.yc, _FRESHER_FIRST[r.job.level]))  # stable: newest within
    return ranked
