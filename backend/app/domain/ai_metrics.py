"""AI product metrics (T3.7). Gate M3: >= 70 % of AI bullets accepted with light or no edits.

A bullet's outcome is the user's *last* action on it. "Accepted" means kept as generated, or
kept after an edit that left it at least LIGHT_EDIT_MIN_SIMILARITY similar. Bullets nobody
has acted on yet are "pending" and left out of the rate.
"""

import difflib
from dataclasses import dataclass, field
from typing import Any, Literal

BulletAction = Literal["accepted", "edited", "regenerated", "discarded"]

LIGHT_EDIT_MIN_SIMILARITY = 0.7


def similarity(generated: str, final: str) -> float:
    """1.0 = unchanged. Filling a placeholder ("[X%]" -> "35%") still scores about 0.9."""
    return round(difflib.SequenceMatcher(None, generated, final).ratio(), 3)


@dataclass(frozen=True)
class GenerationRow:
    kind: str
    bullet_count: int
    attempts: int
    latency_ms: int
    tokens_in: int
    tokens_out: int
    factcheck: dict[str, Any]


@dataclass(frozen=True)
class FinalAction:
    action: str
    similarity: float | None


@dataclass
class AIMetrics:
    generations: dict[str, int] = field(default_factory=dict)
    llm_calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    avg_latency_ms: int | None = None
    bullets_generated: int = 0
    accepted_as_is: int = 0
    accepted_light_edit: int = 0
    accepted_heavy_edit: int = 0
    regenerated: int = 0
    discarded: int = 0
    pending: int = 0
    acceptance_rate: float | None = None
    generations_with_violations: int = 0
    number_violations: int = 0
    tech_violations: int = 0
    reprompted: int = 0


def summarise(generations: list[GenerationRow], finals: list[FinalAction]) -> AIMetrics:
    m = AIMetrics()
    for g in generations:
        m.generations[g.kind] = m.generations.get(g.kind, 0) + 1
        m.llm_calls += g.attempts
        m.tokens_in += g.tokens_in
        m.tokens_out += g.tokens_out
        m.bullets_generated += g.bullet_count
        kinds = [v["kind"] for bullet in g.factcheck.get("violations", []) for v in bullet]
        m.number_violations += kinds.count("number")
        m.tech_violations += kinds.count("tech")
        m.generations_with_violations += bool(kinds)
        m.reprompted += bool(g.factcheck.get("retry_reasons"))
    if generations:
        m.avg_latency_ms = round(sum(g.latency_ms for g in generations) / len(generations))

    for f in finals:
        if f.action == "accepted" and (f.similarity is None or f.similarity == 1.0):
            m.accepted_as_is += 1
        elif f.action in ("accepted", "edited"):
            light = (f.similarity or 0.0) >= LIGHT_EDIT_MIN_SIMILARITY
            if light:
                m.accepted_light_edit += 1
            else:
                m.accepted_heavy_edit += 1
        elif f.action == "regenerated":
            m.regenerated += 1
        elif f.action == "discarded":
            m.discarded += 1

    decided = len(finals)
    m.pending = max(0, m.bullets_generated - decided)
    if decided:
        m.acceptance_rate = round((m.accepted_as_is + m.accepted_light_edit) / decided, 3)
    return m
