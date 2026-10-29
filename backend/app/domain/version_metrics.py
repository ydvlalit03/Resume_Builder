"""Time to a tailored resume (T4.7). Gate M4: under 15 minutes per tailored version.

Measured per version from its `version_created` event to its first `pdf_exported` event.
Versions never exported are counted as "not exported yet", not as slow.
"""

import statistics
import uuid
from dataclasses import dataclass, field
from datetime import datetime

TARGET_MINUTES = 15.0


@dataclass(frozen=True)
class Event:
    name: str
    resume_id: uuid.UUID
    created_at: datetime
    props: dict[str, object]


@dataclass(frozen=True)
class VersionTiming:
    resume_id: uuid.UUID
    created_at: datetime
    duplicated: bool
    minutes_to_export: float | None  # None: not exported yet


@dataclass
class TimeToExport:
    versions: list[VersionTiming] = field(default_factory=list)
    exported: int = 0
    not_exported: int = 0
    median_minutes: float | None = None
    p90_minutes: float | None = None
    under_target: int = 0
    target_minutes: float = TARGET_MINUTES


def time_to_export(events: list[Event], *, duplicates_only: bool = False) -> TimeToExport:
    created: dict[uuid.UUID, Event] = {}
    first_export: dict[uuid.UUID, datetime] = {}
    for e in sorted(events, key=lambda e: e.created_at):
        if e.name == "version_created":
            created.setdefault(e.resume_id, e)
        elif e.name == "pdf_exported" and e.resume_id in created:
            first_export.setdefault(e.resume_id, e.created_at)

    result = TimeToExport()
    for resume_id, start in created.items():
        duplicated = start.props.get("duplicated_from") is not None
        if duplicates_only and not duplicated:
            continue
        end = first_export.get(resume_id)
        minutes = round((end - start.created_at).total_seconds() / 60, 1) if end else None
        result.versions.append(VersionTiming(resume_id, start.created_at, duplicated, minutes))

    durations = sorted(
        v.minutes_to_export for v in result.versions if v.minutes_to_export is not None
    )
    result.exported = len(durations)
    result.not_exported = len(result.versions) - len(durations)
    result.under_target = sum(d < TARGET_MINUTES for d in durations)
    if durations:
        result.median_minutes = round(statistics.median(durations), 1)
        index = max(0, -(-len(durations) * 9 // 10) - 1)  # nearest-rank p90
        result.p90_minutes = durations[index]
    return result
