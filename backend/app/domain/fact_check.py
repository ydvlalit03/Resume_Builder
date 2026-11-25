"""Fact checker: deterministic guard rails around AI bullets (HLD §7.3).

The model may only use numbers and technologies the user gave us. Everything here is a
pure function, so it can be tested exhaustively and reasoned about without the model.

- Numbers in a bullet must appear (by value) in the source text. Others become `[X%]` for
  percentages and `[X]` otherwise, so the user fills in the real figure.
- Technologies from the lexicon must appear in the source (aliases count: `postgres` in
  the source allows `PostgreSQL` in the bullet).
- Capitalised or CamelCase words that are not in the source, the lexicon or a short list of
  generic acronyms are flagged too: that catches invented tools and proper nouns the
  lexicon does not know.

Known gaps: numbers written as words in a bullet ("three services") are not checked.
"""

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml

LEXICON_PATH = Path(__file__).with_name("tech_lexicon.yaml")

# Models often write U+2011 (non-breaking hyphen) in "multi-tenant" or "U-Net". It breaks
# term matching and some ATS parsers, so hyphens and odd spaces become plain ASCII.
_TYPOGRAPHY = str.maketrans({"\u2010": "-", "\u2011": "-", "\u00a0": " ", "\u202f": " "})


def normalise_typography(text: str) -> str:
    return text.translate(_TYPOGRAPHY)


PLACEHOLDER_RE = re.compile(r"\[X%?\]")

# A number not glued to a word ("S3", "GPT-4", "v2"), not an ordinal ("1st"), not "24/7".
NUMBER_RE = re.compile(
    r"(?<![\w.\-/\[])"
    # Atomic, so "24/7" cannot backtrack into matching just the "2".
    r"(?P<num>(?>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?))"
    r"(?P<k>[kK](?![a-zA-Z]))?"
    r"(?P<pct>\s?%)?"
    r"(?!st\b|nd\b|rd\b|th\b|/\d)"
)
NUMBER_WORDS = {
    word: value
    for value, word in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve".split()  # noqa: SIM905
    )
}

# Words written in capitals in ordinary resume English. Not technologies, so not checked.
GENERIC_TERMS = frozenset(
    w.lower()
    for w in """
    I A API APIs REST RESTful UI UX ML AI CRUD JSON CSV PDF XML YAML HTTP HTTPS URL URLs
    SDK SDKs CLI IDE OS CPU GPU GPUs RAM ETL KPI KPIs SLA QA OOP MVP PoC CI CD DB SEO B2B
    B2C SaaS OTP SMS ID IDs UPI E2E P95 P99 IoT AR VR ER DS DSA DBMS MCQ FAQ TPU
    """.split()  # noqa: SIM905
)

Kind = Literal["number", "tech"]
Action = Literal["replaced", "removed", "flagged"]


@dataclass(frozen=True)
class Violation:
    kind: Kind
    term: str
    action: Action


# ---------------------------------------------------------------------------- lexicon


@dataclass(frozen=True)
class Lexicon:
    # surface form (lowercase) -> canonical name
    canonical: dict[str, str]
    # surface forms that only count in a bullet when written exactly like this
    exact_case: frozenset[str]
    loose_re: re.Pattern[str]  # every surface form, any case
    strict_re: re.Pattern[str]  # exact_case forms as written, the rest in any case


def _term_pattern(forms: list[str]) -> str:
    # Longest first, so "React Native" wins over "React" and "C++" over "C".
    alternation = "|".join(re.escape(f) for f in sorted(forms, key=len, reverse=True))
    # "/" separates terms ("AWS/GCP"); terms containing one ("CI/CD") still match whole,
    # because the alternation tries longer forms first.
    return rf"(?<![\w.\-@])(?:{alternation})(?![\w+#&]|\.\w)"


@lru_cache
def load_lexicon(path: Path = LEXICON_PATH) -> Lexicon:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    canonical: dict[str, str] = {}
    for group in raw["terms"].values():
        for name, aliases in group.items():
            for form in [str(name), *(str(a) for a in aliases or [])]:
                canonical[form.lower()] = str(name)
    exact = frozenset(str(f) for f in raw.get("exact_case", []))
    unknown = [f for f in exact if f.lower() not in canonical]
    if unknown:
        raise ValueError(f"exact_case entries not in terms: {unknown}")

    exact_lower = {f.lower() for f in exact}
    loose_forms = list(canonical)
    any_case_forms = [f for f in canonical if f not in exact_lower]
    strict = (
        f"(?:{_term_pattern(sorted(exact))})|(?i:{_term_pattern(any_case_forms)})"
        if exact
        else f"(?i:{_term_pattern(any_case_forms)})"
    )
    return Lexicon(
        canonical=canonical,
        exact_case=exact,
        loose_re=re.compile(_term_pattern(loose_forms), re.IGNORECASE),
        strict_re=re.compile(strict),
    )


# ---------------------------------------------------------------------------- numbers


def _value(match: re.Match[str]) -> Decimal | None:
    try:
        value = Decimal(match["num"].replace(",", ""))
    except InvalidOperation:
        return None
    return value * 1000 if match["k"] else value


def _source_numbers(source: str) -> set[Decimal]:
    values = {v for m in NUMBER_RE.finditer(source) if (v := _value(m)) is not None}
    for word in re.findall(r"[a-z]+", source.lower()):
        if word in NUMBER_WORDS:
            values.add(Decimal(NUMBER_WORDS[word]))
    return values


def numbers_in(text: str) -> set[Decimal]:
    """Every figure in `text` ("50k+" is 50000, "three" is 3)."""
    return _source_numbers(text)


def fix_numbers(bullet: str, source: str) -> tuple[str, list[Violation]]:
    """Replace numbers that are not in the source with `[X%]` / `[X]`."""
    allowed = _source_numbers(source)
    violations: list[Violation] = []

    def replace(m: re.Match[str]) -> str:
        if _value(m) in allowed:
            return m[0]
        violations.append(Violation("number", m[0].strip(), "replaced"))
        return "[X%]" if m["pct"] else "[X]"

    return NUMBER_RE.sub(replace, bullet), violations


# ---------------------------------------------------------------------------- tech


@dataclass(frozen=True)
class _Term:
    text: str  # as written in the bullet
    start: int
    end: int


def _blank_placeholders(text: str) -> str:
    return PLACEHOLDER_RE.sub(lambda m: " " * len(m[0]), text)


def _source_tech(source: str, lexicon: Lexicon) -> set[str]:
    return {lexicon.canonical[m[0].lower()] for m in lexicon.loose_re.finditer(source)}


def _source_words(source: str) -> set[str]:
    return {w.lower() for w in re.findall(r"[\w][\w.+#-]*[\w+#]|\w", source)}


def _known_word(token: str, words: set[str]) -> bool:
    low = token.lower()
    if low in words or low in GENERIC_TERMS or low.rstrip("s") in GENERIC_TERMS:
        return True
    # "Dockerized" when the source says "docker"; "Kubernetes" when it says "kubernetes-based".
    return any(
        len(w) >= 4 and (low.startswith(w) or w.startswith(low)) and len(low) >= 4 for w in words
    )


def unsupported_terms(bullet: str, source: str) -> list[_Term]:
    """Technologies and proper nouns in `bullet` that the source never mentions."""
    lexicon = load_lexicon()
    text = _blank_placeholders(bullet)
    in_source = _source_tech(source, lexicon)
    words = _source_words(source)

    found: list[_Term] = []
    covered: list[tuple[int, int]] = []
    for m in lexicon.strict_re.finditer(text):
        covered.append(m.span())
        if lexicon.canonical[m[0].lower()] not in in_source:
            found.append(_Term(m[0], m.start(), m.end()))

    # Capitalised / CamelCase / ACRONYM tokens after the first word (which is the verb).
    tokens = list(re.finditer(r"[A-Za-z][\w.+#]*[\w+#]|[A-Za-z]", text))
    group: list[re.Match[str]] = []

    def flush() -> None:
        if group:
            start, end = group[0].start(), group[-1].end()
            found.append(_Term(bullet[start:end], start, end))
            group.clear()

    for i, tok in enumerate(tokens):
        suspicious = (
            i > 0
            and any(c.isupper() for c in tok[0])
            and not any(s <= tok.start() < e for s, e in covered)
            and not _known_word(tok[0], words)
        )
        if suspicious and (not group or text[group[-1].end() : tok.start()].strip() == ""):
            group.append(tok)
        else:
            flush()
            if suspicious:
                group.append(tok)
    flush()
    return sorted(found, key=lambda t: t.start)


CONNECTOR = r"(?:using|with|via|in|on|through|leveraging|powered by|including)"
ITEM = r"[^,.;]+?"


def _word(term: str) -> str:
    """`term` as a whole word, with the same boundaries the lexicon uses ("C" is not in "Cut")."""
    return rf"(?<![\w.\-/@]){re.escape(term)}(?![\w+#&/]|\.\w)"


def _remove_term(bullet: str, term: str) -> str:
    """Remove `term` and the list glue around it, keeping the sentence readable."""
    t = _word(term) + r"(?:'s)?(?:-\w+)?"
    # (pattern, replacement), most specific first. A three-item list that loses one item
    # becomes a two-item list without the Oxford comma: "A, X, and B" -> "A and B".
    rules = [
        (rf"({CONNECTOR}\s+{ITEM}), {t},? (and|or|&) ", r"\1 \2 "),
        (rf"({CONNECTOR}\s+){t}, ({ITEM}),? (and|or|&) ", r"\1\2 \3 "),
        (rf"({CONNECTOR}\s+{ITEM}), ({ITEM}),? (?:and|or|&) {t}", r"\1 and \2"),
        (rf",\s*{t}(?=\s*,)", ""),  # middle of a longer list
        (rf"(?<=\w)\s*,?\s+(?:and|or|&)\s+{t}", ""),  # last item: "A and X"
        (rf"{t}\s*(?:,|\s(?:and|or|&))\s*", ""),  # first item: "X and A"
        (rf"\s+{CONNECTOR}\s+{t}", ""),  # the only item: "built with X"
        (t, ""),
    ]
    for pattern, replacement in rules:
        new, n = re.subn(pattern, replacement, bullet, count=1)
        if n:
            bullet = new
            break
    return _tidy(bullet)


def _tidy(text: str) -> str:
    text = re.sub(r"\s+([,.;:])", r"\1", text)
    text = re.sub(r",\s*,", ",", text)
    text = re.sub(r"\(\s*\)", "", text)
    text = re.sub(r"\b(and|or)\s+(?:and|or)\b", r"\1", text)
    text = re.sub(r"\s+(?:and|or|&|with|using|via|of|for|in|on)\s*([.;]|$)", r"\1", text)
    text = re.sub(r"\s{2,}", " ", text).strip()
    return text


def fix_tech(bullet: str, source: str) -> tuple[str, list[Violation]]:
    """Remove technologies and proper nouns that are not in the source."""
    violations: list[Violation] = []
    seen: set[str] = set()
    for term in unsupported_terms(bullet, source):
        if term.text in seen:
            continue
        seen.add(term.text)
        for _ in range(10):  # every pass removes one occurrence; 10 is far more than enough
            if not re.search(_word(term.text), bullet):
                break
            bullet = _remove_term(bullet, term.text)
        violations.append(Violation("tech", term.text, "removed"))
    return bullet, violations


# ---------------------------------------------------------------------------- entry point


def check(
    bullets: list[str], source: str, *, remove_tech: bool = True
) -> tuple[list[str], list[list[Violation]]]:
    """Fix every bullet against `source`. Returns the fixed bullets and, per bullet, what changed.

    With `remove_tech=False`, unsupported terms are only reported (action "flagged") and left
    in, so the caller can re-prompt the model first (HLD §7.3: retry once, then remove).
    """
    source = normalise_typography(source)
    fixed: list[str] = []
    report: list[list[Violation]] = []
    for bullet in map(normalise_typography, bullets):
        text, violations = fix_numbers(bullet, source)
        if remove_tech:
            text, tech = fix_tech(text, source)
        else:
            seen: set[str] = set()
            tech = []
            for term in unsupported_terms(text, source):
                if term.text not in seen:
                    seen.add(term.text)
                    tech.append(Violation("tech", term.text, "flagged"))
        fixed.append(text)
        report.append(violations + tech)
    return fixed, report


def placeholder_spans(text: str) -> list[tuple[int, int]]:
    """Where the user still has to type a real figure."""
    return [m.span() for m in PLACEHOLDER_RE.finditer(text)]
