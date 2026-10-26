import re
from typing import Any

LATEX_ESCAPE_MAP: dict[str, str] = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
    "<": r"\textless{}",
    ">": r"\textgreater{}",
    # TeX turns a straight " into a closing curly quote and ` into an opening one, which
    # changes the text (found by compiling nasty.json in T1.5). Print them literally.
    '"': r"\textquotedbl{}",
    "`": r"\textasciigrave{}",
    # Typography normalisation (Unicode curly quotes, dashes, ellipsis)
    "\u201c": "''",  # left double quote
    "\u201d": "''",  # right double quote
    "\u2018": "'",  # left single quote
    "\u2019": "'",  # right single quote
    "\u2014": "---",  # em dash
    "\u2013": "--",  # en dash
    "\u2026": r"\ldots{}",  # ellipsis
}

_ESCAPE_REGEX = re.compile("|".join(re.escape(key) for key in LATEX_ESCAPE_MAP))

_URL_ESCAPE_MAP: dict[str, str] = {
    "%": r"\%",
    "#": r"\#",
    "{": "%7B",
    "}": "%7D",
    "\\": "%5C",
    " ": "%20",
    # TeX reads ^^5c as \, ^^7b as { and so on, so a raw ^ lets a URL inject commands.
    "^": "%5E",
}

_URL_ESCAPE_REGEX = re.compile("|".join(re.escape(key) for key in _URL_ESCAPE_MAP))


def latex_escape(value: Any) -> str:
    """Safely escape a value for inclusion in LaTeX documents.

    Uses single-pass regex replacement to prevent double-escaping vulnerabilities.
    """
    if value is None:
        return ""
    s = str(value)
    return _ESCAPE_REGEX.sub(lambda match: LATEX_ESCAPE_MAP[match.group(0)], s)


def latex_url(value: Any) -> str:
    """Escape a URL for use inside \\href{url}{...} or \\url{url}.

    In hyperref, characters like _, &, ~ are accepted literally, but %, #, {, }, \\, ^
    and spaces must be escaped to prevent terminating macros or starting TeX comments.
    """
    if value is None:
        return ""
    s = str(value)
    return _URL_ESCAPE_REGEX.sub(lambda match: _URL_ESCAPE_MAP[match.group(0)], s)
