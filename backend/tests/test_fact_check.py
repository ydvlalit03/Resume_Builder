"""Fact checker (T3.2): invented numbers, invented tech, aliases, and what must be kept."""

import pytest

from app.domain.fact_check import (
    Violation,
    check,
    fix_numbers,
    fix_tech,
    load_lexicon,
    placeholder_spans,
    unsupported_terms,
)

SOURCE = (
    "Built a RAG chatbot for sports queries using LangChain and Pathway. "
    "Cut answer time by 40% for 1,000 beta users. Indexed 2.5 GB of match reports."
)


def fixed(bullet: str, source: str = SOURCE) -> str:
    return check([bullet], source)[0][0]


def violations(bullet: str, source: str = SOURCE) -> list[Violation]:
    return check([bullet], source)[1][0]


# ---------------------------------------------------------------- numbers: invented


@pytest.mark.parametrize(
    ("bullet", "expected"),
    [
        ("Cut latency by 35%.", "Cut latency by [X%]."),
        ("Cut latency by 35 %.", "Cut latency by [X%]."),
        ("Served 500 users.", "Served [X] users."),
        ("Served 12,000 users.", "Served [X] users."),
        ("Served 20k users.", "Served [X] users."),
        ("Made search 3x faster.", "Made search [X]x faster."),
        ("Cut p95 latency to 120ms.", "Cut p95 latency to [X]ms."),
        ("Handled 200+ concurrent sockets.", "Handled [X]+ concurrent sockets."),
        ("Indexed 3.5 GB of reports.", "Indexed [X] GB of reports."),
        ("Shipped in 2024.", "Shipped in [X]."),
    ],
)
def test_invented_numbers_become_placeholders(bullet: str, expected: str) -> None:
    assert fixed(bullet) == expected


def test_invented_number_is_reported_with_its_text() -> None:
    assert violations("Cut latency by 35%.") == [Violation("number", "35%", "replaced")]


def test_every_invented_number_is_replaced() -> None:
    assert fixed("Cut latency by 35% for 300 users.") == "Cut latency by [X%] for [X] users."


# ---------------------------------------------------------------- numbers: kept


@pytest.mark.parametrize(
    "bullet",
    [
        "Cut answer time by 40% for beta users.",
        "Cut answer time by 40 % for beta users.",  # spacing differs from the source
        "Served 1,000 beta users.",
        "Served 1000 beta users.",  # comma differs
        "Served 1k beta users.",  # same value, k suffix
        "Indexed 2.5 GB of match reports.",
        "Indexed 2.50 GB of match reports.",  # same value
    ],
)
def test_numbers_from_the_source_are_kept(bullet: str) -> None:
    assert fixed(bullet) == bullet
    assert violations(bullet) == []


@pytest.mark.parametrize(
    "bullet",
    [
        "Stored files on Amazon S3 for the RAG chatbot.",
        "Compared GPT-4 answers for the RAG chatbot.",
        "Upgraded the API to v2 for the chatbot.",
        "Ranked 1st among 40% of teams.",
        "Kept the chatbot up 24/7.",
    ],
)
def test_digits_inside_names_versions_and_ordinals_are_not_numbers(bullet: str) -> None:
    text, found = fix_numbers(bullet, SOURCE)
    assert text == bullet
    assert found == []


def test_number_words_in_the_source_allow_digits() -> None:
    assert fixed("Led 3 engineers.", "Led a team of three engineers.") == "Led 3 engineers."


def test_existing_placeholders_are_left_alone() -> None:
    assert fixed("Improved recall by [X%] across [X] queries.") == (
        "Improved recall by [X%] across [X] queries."
    )


# ---------------------------------------------------------------- tech: invented


@pytest.mark.parametrize(
    ("bullet", "expected"),
    [
        (
            "Built a RAG chatbot using LangChain, FAISS, and Pathway.",
            "Built a RAG chatbot using LangChain and Pathway.",
        ),
        (
            "Built a RAG chatbot using FAISS, LangChain, and Pathway.",
            "Built a RAG chatbot using LangChain and Pathway.",
        ),
        (
            "Built a RAG chatbot using LangChain, Pathway, and FAISS.",
            "Built a RAG chatbot using LangChain and Pathway.",
        ),
        (
            "Built a RAG chatbot using LangChain, Redis, FAISS, and Pathway.",
            "Built a RAG chatbot using LangChain and Pathway.",
        ),
        ("Built a RAG chatbot using LangChain and FAISS.", "Built a RAG chatbot using LangChain."),
        ("Built a RAG chatbot using FAISS and LangChain.", "Built a RAG chatbot using LangChain."),
        ("Built a RAG chatbot deployed on AWS.", "Built a RAG chatbot deployed."),
        ("Built a FAISS-backed RAG chatbot with Pathway.", "Built a RAG chatbot with Pathway."),
        ("Built a Pathway chatbot (Docker) for sports.", "Built a Pathway chatbot for sports."),
    ],
)
def test_invented_tech_is_removed_cleanly(bullet: str, expected: str) -> None:
    assert fixed(bullet) == expected


def test_invented_tech_is_reported() -> None:
    assert violations("Built a RAG chatbot using LangChain and FAISS.") == [
        Violation("tech", "FAISS", "removed")
    ]


def test_lowercase_lexicon_terms_are_caught() -> None:
    assert fixed("Built a RAG chatbot backed by postgres.") == "Built a RAG chatbot backed by."
    assert violations("Built a RAG chatbot backed by postgres.")[0].term == "postgres"


def test_unknown_camelcase_tool_is_caught() -> None:
    # Not in the lexicon, but CamelCase and absent from the source.
    assert unsupported_terms("Orchestrated agents with LangGraph and Pathway.", SOURCE)[0].text == (
        "LangGraph"
    )


def test_invented_proper_noun_is_removed_as_one_term() -> None:
    bullet = "Built a RAG chatbot for Indian Premier League fans using Pathway."
    assert fixed(bullet) == "Built a RAG chatbot for fans using Pathway."
    assert [v.term for v in violations(bullet)] == ["Indian Premier League"]


# ---------------------------------------------------------------- tech: kept


@pytest.mark.parametrize(
    ("bullet", "source"),
    [
        ("Migrated storage to PostgreSQL.", "moved our data to postgres"),
        ("Migrated storage to Postgres.", "used PostgreSQL 16"),
        ("Deployed on Kubernetes.", "k8s cluster on my laptop"),
        ("Wrote the service in Go.", "a golang service"),
        ("Trained a model in PyTorch.", "torch model for digits"),
        ("Built the UI in React.", "react frontend"),
        ("Added a Next.js frontend.", "nextjs app"),
        ("Tuned a scikit-learn pipeline.", "sklearn pipeline"),
        ("Containerised the app with Docker.", "wrote a Dockerfile"),
        ("Shipped a Node.js API.", "node backend"),
    ],
)
def test_aliases_in_the_source_allow_the_canonical_name(bullet: str, source: str) -> None:
    assert fix_tech(bullet, source) == (bullet, [])


def test_words_that_are_also_tech_names_are_not_tech_in_lowercase() -> None:
    bullet = "Built alerts to react to spikes and go live with Pathway."
    assert fixed(bullet) == bullet


def test_generic_acronyms_are_not_flagged() -> None:
    bullet = "Exposed REST APIs and a CLI for the RAG chatbot with Pathway."
    assert violations(bullet) == []


def test_inflected_source_words_are_known() -> None:
    assert fix_tech("Dockerized the Pathway service.", "deployed with Docker")[1] == [
        Violation("tech", "Pathway", "removed")
    ]
    assert fix_tech("Dockerized the service.", "docker compose setup")[1] == []


def test_first_word_is_never_flagged() -> None:
    assert violations("Architected a RAG chatbot with Pathway.") == []


# ---------------------------------------------------------------- check()


def test_flag_mode_reports_tech_but_keeps_it() -> None:
    bullets, report = check(["Built it with FAISS in 35% less time."], SOURCE, remove_tech=False)
    assert bullets == ["Built it with FAISS in [X%] less time."]
    assert report == [
        [Violation("number", "35%", "replaced"), Violation("tech", "FAISS", "flagged")]
    ]


def test_check_keeps_order_and_reports_per_bullet() -> None:
    bullets, report = check(
        ["Built a RAG chatbot with LangChain.", "Cut latency by 90% with Redis."], SOURCE
    )
    assert bullets == ["Built a RAG chatbot with LangChain.", "Cut latency by [X%]."]
    assert report[0] == []
    assert {v.kind for v in report[1]} == {"number", "tech"}


def test_removing_a_one_letter_term_leaves_other_words_alone() -> None:
    text, found = fix_tech("Cut latency with C and Go code.", "cut latency")
    assert text == "Cut latency code."
    assert [v.term for v in found] == ["C", "Go"]


def test_repeated_term_is_removed_everywhere_and_reported_once() -> None:
    bullet = "Built FAISS indexes and tuned FAISS recall for the chatbot."
    text, found = fix_tech(bullet, SOURCE)
    assert "FAISS" not in text
    assert found == [Violation("tech", "FAISS", "removed")]


def test_non_breaking_hyphens_match_the_source() -> None:
    # Seen in the first Groq eval run: "U\u2011Net" was flagged as "U" and "Net".
    bullet = "Built a FastAPI service running U\u2011Net and sentence\u2011transformers models."
    source = "U-Net segmentation, sentence-transformers embeddings, FastAPI"
    bullets, report = check([bullet], source)
    assert report == [[]]
    assert bullets == ["Built a FastAPI service running U-Net and sentence-transformers models."]


def test_placeholder_spans() -> None:
    text = "Cut latency by [X%] for [X] users."
    assert [text[s:e] for s, e in placeholder_spans(text)] == ["[X%]", "[X]"]


# ---------------------------------------------------------------- lexicon


def test_lexicon_is_big_enough_and_consistent() -> None:
    lexicon = load_lexicon()
    assert len(set(lexicon.canonical.values())) >= 400
    assert lexicon.canonical["postgres"] == "PostgreSQL"
    assert lexicon.canonical["k8s"] == "Kubernetes"
