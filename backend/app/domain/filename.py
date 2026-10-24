"""Export filename: Name_Role_Resume.pdf (F5, HLD §6.2).

The name and role come from user input and end up in an HTTP header, so they are reduced
to a safe alphabet: no quotes, slashes, control characters or newlines can survive (that
would allow header injection or a path in the saved filename).
"""

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import quote

MAX_STEM_CHARS = 100
SUFFIX = "Resume"

_SEPARATORS = re.compile(r"[\s._/\\]+")  # spaces, dots, slashes -> one underscore
_ASCII_UNSAFE = re.compile(r"[^A-Za-z0-9_-]")
_RUNS = re.compile(r"_{2,}")


@dataclass(frozen=True)
class ExportFilename:
    unicode: str  # e.g. "Lalit_Yadav_ML_Engineer_Resume.pdf" or "राहुल_..._Resume.pdf"
    ascii: str  # fallback for clients that ignore filename*

    def content_disposition(self) -> str:
        """RFC 6266: an ASCII filename= for old clients, plus filename*= in UTF-8."""
        header = f'attachment; filename="{self.ascii}"'
        if self.unicode != self.ascii:
            header += f"; filename*=UTF-8''{quote(self.unicode, safe='')}"
        return header


def _keep_unicode(c: str) -> bool:
    # Letters, combining marks and digits in any script, plus _ and -. Marks matter:
    # Devanagari vowel signs (the "ा" in "राहुल") are category M, and a plain \w regex
    # would drop them and mangle the name.
    return c in "_-" or unicodedata.category(c)[0] in "LMN"


def _keep_ascii(c: str) -> bool:
    return _ASCII_UNSAFE.fullmatch(c) is None


def _clean(part: str, keep: Callable[[str], bool]) -> str:
    part = _SEPARATORS.sub("_", part)
    part = "".join(c for c in part if keep(c))
    return _RUNS.sub("_", part).strip("_-")


def _to_ascii(part: str) -> str:
    # "Zürich" -> "Zurich": decompose accents, then drop anything still non-ASCII.
    decomposed = unicodedata.normalize("NFKD", part)
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def _join(parts: list[str]) -> str:
    stem = "_".join(p for p in parts if p)[:MAX_STEM_CHARS].strip("_-")
    return f"{stem}_{SUFFIX}" if stem else SUFFIX


def export_filename(name: str, role_label: str) -> ExportFilename:
    """("Lalit Yadav", "ML Engineer") -> Lalit_Yadav_ML_Engineer_Resume.pdf"""
    parts = [unicodedata.normalize("NFKC", p) for p in (name, role_label)]
    unicode_stem = _join([_clean(p, _keep_unicode) for p in parts])
    ascii_stem = _join([_clean(_to_ascii(p), _keep_ascii) for p in parts])
    return ExportFilename(unicode=f"{unicode_stem}.pdf", ascii=f"{ascii_stem}.pdf")
