"""Shape rules every AI bullet must meet (HLD §7.3): length per template, strong opening verb."""

import re

from app.domain.fact_check import normalise_typography

# Past-tense verbs recruiters read as "did something". Regular "-ed" verbs not listed here
# are accepted by rule; this list is mainly for irregular ones and to document intent.
ACTION_VERBS = frozenset(
    """
    accelerated achieved analysed analyzed architected automated benchmarked boosted built
    championed collaborated compiled configured consolidated constructed containerised
    containerized coordinated created cut debugged decreased delivered deployed designed
    developed devised diagnosed directed doubled drove eliminated enabled engineered
    established evaluated expanded extended fine-tuned fixed formulated founded grew halved
    handled implemented improved increased indexed initiated instrumented integrated
    introduced launched led maintained managed mentored migrated modelled modeled monitored
    optimised optimized orchestrated organised organized overhauled parallelised parallelized
    pioneered profiled prototyped published ran rebuilt redesigned reduced refactored
    researched resolved restructured revamped scaled secured set shipped simplified slashed
    spearheaded sped standardised standardized streamlined strengthened taught tested
    trained transformed tuned unified upgraded validated visualised visualized won wrote
    """.split()  # noqa: SIM905
)

# "-ed" words that are not actions a bullet should open with.
WEAK_ED = frozenset({"responsible", "involved", "tasked", "assisted", "helped", "worked", "used"})

PROBLEM_TOO_LONG = "too_long"
PROBLEM_WEAK_VERB = "weak_verb"


def first_word(bullet: str) -> str:
    match = re.match(r"\s*([A-Za-z][A-Za-z-]*)", bullet)
    return match[1].lower() if match else ""


def starts_with_action_verb(bullet: str) -> bool:
    word = first_word(bullet)
    if word in ACTION_VERBS:
        return True
    return len(word) > 4 and word.endswith("ed") and word not in WEAK_ED


def clean_bullet(raw: str) -> str:
    """Strip list markers ("- ", "• ", "1. "), odd hyphens and extra whitespace."""
    text = re.sub(r"^\s*(?:[-*•·]|\d+[.)])\s*", "", normalise_typography(raw))
    return re.sub(r"\s+", " ", text).strip()


def bullet_problems(bullet: str, max_chars: int) -> list[str]:
    problems: list[str] = []
    if len(bullet) > max_chars:
        problems.append(PROBLEM_TOO_LONG)
    if not starts_with_action_verb(bullet):
        problems.append(PROBLEM_WEAK_VERB)
    return problems
