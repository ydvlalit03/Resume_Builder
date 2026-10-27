"""Acceptance-rate arithmetic (T3.7), without a database."""

from typing import Any

from app.domain.ai_metrics import FinalAction, GenerationRow, similarity, summarise


def gen(
    kind: str = "bullets",
    bullets: int = 3,
    attempts: int = 1,
    factcheck: dict[str, Any] | None = None,
) -> GenerationRow:
    return GenerationRow(kind, bullets, attempts, 1000, 100, 50, factcheck or {})


def test_similarity_of_unchanged_and_lightly_edited_text() -> None:
    assert similarity("Cut latency by [X%].", "Cut latency by [X%].") == 1.0
    assert (
        similarity("Cut latency by [X%] with caching.", "Cut latency by 35% with caching.") > 0.85
    )
    assert similarity("Cut latency by [X%].", "Wrote the onboarding docs for interns.") < 0.5


def test_acceptance_rate_counts_light_edits_and_ignores_pending() -> None:
    m = summarise(
        [gen(), gen()],  # 6 bullets
        [
            FinalAction("accepted", 1.0),
            FinalAction("accepted", None),  # accepted without sending text = as generated
            FinalAction("edited", 0.92),  # light
            FinalAction("edited", 0.31),  # rewrite
            FinalAction("discarded", None),
        ],
    )
    assert (m.accepted_as_is, m.accepted_light_edit, m.accepted_heavy_edit) == (2, 1, 1)
    assert (m.discarded, m.pending) == (1, 1)
    assert m.acceptance_rate == 0.6  # 3 of 5 decided


def test_regenerated_counts_against_the_rate() -> None:
    m = summarise([gen()], [FinalAction("regenerated", None), FinalAction("accepted", 1.0)])
    assert m.regenerated == 1
    assert m.acceptance_rate == 0.5


def test_no_events_means_no_rate() -> None:
    m = summarise([gen()], [])
    assert m.acceptance_rate is None
    assert m.pending == 3


def test_usage_and_factcheck_totals() -> None:
    m = summarise(
        [
            gen(
                attempts=2,
                factcheck={
                    "retry_reasons": ["Bullet 1 mentions X"],
                    "violations": [
                        [{"kind": "number"}, {"kind": "tech"}],
                        [],
                        [{"kind": "number"}],
                    ],
                },
            ),
            gen(kind="transform", bullets=1),
        ],
        [],
    )
    assert m.generations == {"bullets": 1, "transform": 1}
    assert (m.llm_calls, m.tokens_in, m.tokens_out, m.avg_latency_ms) == (3, 200, 100, 1000)
    assert (m.number_violations, m.tech_violations) == (2, 1)
    assert (m.generations_with_violations, m.reprompted) == (1, 1)
    assert m.bullets_generated == 4
