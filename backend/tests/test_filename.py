import re

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.domain.filename import MAX_STEM_CHARS, export_filename


@pytest.mark.parametrize(
    ("name", "role", "expected"),
    [
        ("Lalit", "ML Engineer", "Lalit_ML_Engineer_Resume.pdf"),  # TASKS T1.9 example
        ("Lalit Yadav", "ML_Engineer", "Lalit_Yadav_ML_Engineer_Resume.pdf"),
        ("  Lalit   Yadav ", " Data  Analyst ", "Lalit_Yadav_Data_Analyst_Resume.pdf"),
        ("Anne O'Brien-Lee", "SDE", "Anne_OBrien-Lee_SDE_Resume.pdf"),
        ("Lalit", "Data/Analyst", "Lalit_Data_Analyst_Resume.pdf"),
        ("Lalit", "", "Lalit_Resume.pdf"),
        ("", "", "Resume.pdf"),
        ("../../etc", "passwd", "etc_passwd_Resume.pdf"),
    ],
)
def test_ascii_names(name: str, role: str, expected: str) -> None:
    fn = export_filename(name, role)
    assert fn.unicode == fn.ascii == expected
    assert fn.content_disposition() == f'attachment; filename="{expected}"'


def test_accents_get_an_ascii_fallback_and_utf8_name() -> None:
    fn = export_filename("José Ñúñez", "Backend Dev")

    assert fn.unicode == "José_Ñúñez_Backend_Dev_Resume.pdf"
    assert fn.ascii == "Jose_Nunez_Backend_Dev_Resume.pdf"
    assert fn.content_disposition() == (
        'attachment; filename="Jose_Nunez_Backend_Dev_Resume.pdf"; '
        "filename*=UTF-8''Jos%C3%A9_%C3%91%C3%BA%C3%B1ez_Backend_Dev_Resume.pdf"
    )


def test_hindi_name_keeps_its_vowel_signs() -> None:
    # Devanagari vowel signs are Unicode "marks"; a plain \w filter would drop them.
    fn = export_filename("राहुल शर्मा", "SDE")

    assert fn.unicode == "राहुल_शर्मा_SDE_Resume.pdf"
    assert fn.ascii == "SDE_Resume.pdf"


def test_header_injection_is_neutralised() -> None:
    fn = export_filename('a"\r\nSet-Cookie: x=1', '"; filename="evil.exe')

    header = fn.content_disposition()
    assert "\r" not in header and "\n" not in header
    assert header.count('"') == 2  # only the quotes around the ascii filename
    assert fn.ascii.endswith("_Resume.pdf")


def test_long_names_are_truncated() -> None:
    fn = export_filename("A" * 300, "B" * 300)
    assert len(fn.unicode) <= MAX_STEM_CHARS + len("_Resume.pdf")


SAFE_ASCII = re.compile(r"^[A-Za-z0-9_-]+\.pdf$")


@given(st.text(), st.text())
@settings(max_examples=300)
def test_any_input_gives_a_safe_filename(name: str, role: str) -> None:
    fn = export_filename(name, role)
    header = fn.content_disposition()

    assert SAFE_ASCII.fullmatch(fn.ascii)
    assert fn.ascii.endswith("Resume.pdf")
    assert fn.unicode.endswith("Resume.pdf")
    assert not any(c in fn.unicode for c in '/\\"\r\n\0:*?<>|')
    assert header.isascii()  # filename* is percent-encoded
    assert "\r" not in header and "\n" not in header
