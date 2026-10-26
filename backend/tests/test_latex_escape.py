from hypothesis import given, settings
from hypothesis import strategies as st

from app.domain.latex_escape import latex_escape, latex_url

# Valid escape sequences that may contain backslashes in the output
VALID_ESCAPE_SEQUENCES = [
    r"\textbackslash{}",
    r"\&",
    r"\%",
    r"\$",
    r"\#",
    r"\_",
    r"\{",
    r"\}",
    r"\textasciitilde{}",
    r"\textasciicircum{}",
    r"\textless{}",
    r"\textgreater{}",
    r"\ldots{}",
    r"\textquotedbl{}",
    r"\textasciigrave{}",
]


def test_basic_special_chars() -> None:
    assert latex_escape("&") == r"\&"
    assert latex_escape("%") == r"\%"
    assert latex_escape("$") == r"\$"
    assert latex_escape("#") == r"\#"
    assert latex_escape("_") == r"\_"
    assert latex_escape("{") == r"\{"
    assert latex_escape("}") == r"\}"
    assert latex_escape("~") == r"\textasciitilde{}"
    assert latex_escape("^") == r"\textasciicircum{}"
    assert latex_escape("\\") == r"\textbackslash{}"
    assert latex_escape("<") == r"\textless{}"
    assert latex_escape(">") == r"\textgreater{}"
    assert latex_escape('"') == r"\textquotedbl{}"
    assert latex_escape("`") == r"\textasciigrave{}"


def test_typography_normalisation() -> None:
    assert latex_escape("\u201csmart quotes\u201d") == "''smart quotes''"
    assert latex_escape("\u2018single quote\u2019") == "'single quote'"
    assert latex_escape("em\u2014dash") == "em---dash"
    assert latex_escape("en\u2013dash") == "en--dash"
    assert latex_escape("dots\u2026") == r"dots\ldots{}"


def test_non_string_types() -> None:
    assert latex_escape(None) == ""
    assert latex_escape(123) == "123"
    assert latex_escape(9.8) == "9.8"
    assert latex_escape(True) == "True"


def test_nasty_injection_attacks() -> None:
    # Code execution / arbitrary shell command injection attempt
    attack1 = r"\write18{rm -rf /}"
    escaped1 = latex_escape(attack1)
    assert escaped1 == r"\textbackslash{}write18\{rm -rf /\}"
    assert not escaped1.startswith(r"\write18")

    # Local file read attempt
    attack2 = r"\input{/etc/passwd}"
    escaped2 = latex_escape(attack2)
    assert escaped2 == r"\textbackslash{}input\{/etc/passwd\}"
    assert not escaped2.startswith(r"\input")

    # XSS-like payload
    attack3 = '<script>alert("XSS")</script>'
    escaped3 = latex_escape(attack3)
    assert (
        escaped3 == r"\textless{}script\textgreater{}alert(\textquotedbl{}XSS\textquotedbl{})"
        r"\textless{}/script\textgreater{}"
    )

    # All reserved chars together
    combo = r"100% & $5_000 #1 {x} ~^\ <CH>"
    escaped_combo = latex_escape(combo)
    expected = (
        r"100\% \& \$5\_000 \#1 \{x\} "
        r"\textasciitilde{}\textasciicircum{}\textbackslash{} "
        r"\textless{}CH\textgreater{}"
    )
    assert escaped_combo == expected


def test_unicode_and_multilingual_preservation() -> None:
    # Emojis and non-ASCII scripts should not be corrupted or stripped
    text = "नमस्ते 🚀 Built with ❤️ in Zürich: naïve café résumé (ñ)"
    escaped = latex_escape(text)
    assert "नमस्ते" in escaped
    assert "🚀" in escaped
    assert "❤️" in escaped
    assert "Zürich" in escaped
    assert "naïve café résumé (ñ)" in escaped


def test_latex_url_escaping() -> None:
    assert latex_url(None) == ""
    # Standard URL with query params
    url = "https://github.com/user/repo?query=1&sort=asc"
    assert latex_url(url) == "https://github.com/user/repo?query=1&sort=asc"

    # URL with hash anchor and percent sign
    url_hash = "https://example.com/search?q=100%#results"
    assert latex_url(url_hash) == r"https://example.com/search?q=100\%\#results"

    # URL with space and braces
    url_tricky = "https://example.com/path with spaces/{id}"
    assert latex_url(url_tricky) == "https://example.com/path%20with%20spaces/%7Bid%7D"

    # ^^5c is \ to TeX, so ^ must never reach \href raw
    url_caret = "https://e.com/^^7d^^5cinput^^7b/etc/passwd^^7d"
    assert "^" not in latex_url(url_caret)
    assert latex_url(url_caret) == "https://e.com/%5E%5E7d%5E%5E5cinput%5E%5E7b/etc/passwd%5E%5E7d"


# Hypothesis Property-Based Testing
@given(st.text())
@settings(max_examples=500)
def test_hypothesis_no_unescaped_special_chars(s: str) -> None:
    escaped = latex_escape(s)

    # 1. Neither <, >, ~, nor ^ should ever appear unescaped in the output
    assert "<" not in escaped
    assert ">" not in escaped
    assert "~" not in escaped
    assert "^" not in escaped

    # 2. When we remove all legitimate known escape sequences,
    # none of the reserved characters (%, $, &, #, _, {, }, \) should remain!
    sanitized = escaped
    for seq in VALID_ESCAPE_SEQUENCES:
        sanitized = sanitized.replace(seq, "")

    # Now verify no leftover reserved characters exist
    forbidden_leftovers = {"\\", "%", "$", "&", "#", "_", "{", "}"}
    for char in forbidden_leftovers:
        assert char not in sanitized, f"Found unescaped '{char}' in escaped output of {s!r}"
