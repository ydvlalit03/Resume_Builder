"""Display formatting used by templates. Returns plain text; LaTeX escaping happens later."""

import re

from app.domain.resume_schema import CGPAGrade, PercentageGrade

_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
_YEAR_MONTH = re.compile(r"^(\d{4})-(\d{2})$")


def month_year(value: str | None) -> str:
    """'2025-05' -> 'May 2025'. Anything else ('2025', 'Present') is returned unchanged."""
    if not value:
        return ""
    match = _YEAR_MONTH.match(value)
    if match is None:
        return value
    year, month = match.groups()
    index = int(month) - 1
    if not 0 <= index < 12:
        return value
    return f"{_MONTHS[index]} {year}"


def date_range(start: str | None, end: str | None) -> str:
    """('2025-01', None) -> 'Jan 2025 -- Present'. '--' becomes an en dash in TeX."""
    if start:
        return f"{month_year(start)} -- {month_year(end) if end else 'Present'}"
    return month_year(end)


def _number(value: float) -> str:
    # 8.10 -> '8.1', 10.0 -> '10'
    return f"{value:g}"


def format_grade(grade: CGPAGrade | PercentageGrade | None) -> str:
    """CGPA and percentage stay distinct (HLD §5.1): 'CGPA: 8.1/10' vs '87%'."""
    if grade is None:
        return ""
    if isinstance(grade, CGPAGrade):
        return f"CGPA: {_number(grade.value)}/{_number(grade.scale)}"
    return f"{_number(grade.value)}%"


def display_url(value: object) -> str:
    """Short, human-readable URL text: 'https://www.github.com/x/' -> 'github.com/x'."""
    s = str(value or "")
    s = re.sub(r"^https?://", "", s)
    s = re.sub(r"^www\.", "", s)
    return s.rstrip("/")
