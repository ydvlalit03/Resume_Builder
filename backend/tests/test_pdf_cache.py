from pathlib import Path

import pytest

from app.adapters.pdf_cache import InvalidPdfIdError, PdfCache
from app.domain.pdf_id import pdf_id_for

PDF_ID = "a" * 64


def test_miss_then_hit(tmp_path: Path) -> None:
    cache = PdfCache(tmp_path)
    assert cache.get(PDF_ID) is None

    cache.put(PDF_ID, b"%PDF-1.7 fake", page_count=2)
    entry = cache.get(PDF_ID)

    assert entry is not None
    assert entry.page_count == 2
    assert entry.path.read_bytes() == b"%PDF-1.7 fake"
    # Fan-out folder keeps directories small.
    assert entry.path.parent.name == "aa"


def test_entry_without_metadata_counts_as_missing(tmp_path: Path) -> None:
    # The metadata file is written last; a PDF alone is an interrupted write.
    cache = PdfCache(tmp_path)
    (tmp_path / "aa").mkdir()
    (tmp_path / "aa" / f"{PDF_ID}.pdf").write_bytes(b"partial")

    assert cache.get(PDF_ID) is None


def test_put_leaves_no_temp_files(tmp_path: Path) -> None:
    cache = PdfCache(tmp_path)
    cache.put(PDF_ID, b"x", page_count=1)

    names = sorted(p.name for p in (tmp_path / "aa").iterdir())
    assert names == [f"{PDF_ID}.json", f"{PDF_ID}.pdf"]


@pytest.mark.parametrize(
    "bad",
    ["../../etc/passwd", "A" * 64, "a" * 63, "a" * 65, "g" * 64, "", "aa/" + "a" * 61],
)
def test_invalid_ids_are_rejected(tmp_path: Path, bad: str) -> None:
    cache = PdfCache(tmp_path)
    with pytest.raises(InvalidPdfIdError):
        cache.get(bad)
    with pytest.raises(InvalidPdfIdError):
        cache.put(bad, b"x", page_count=1)


def test_pdf_id_depends_on_every_input() -> None:
    base = pdf_id_for("tex", "1.0.0", "tectonic 0.15.0")

    assert base == pdf_id_for("tex", "1.0.0", "tectonic 0.15.0")
    assert len(base) == 64
    assert base != pdf_id_for("tex2", "1.0.0", "tectonic 0.15.0")
    assert base != pdf_id_for("tex", "1.0.1", "tectonic 0.15.0")
    assert base != pdf_id_for("tex", "1.0.0", "tectonic 0.16.0")
    # Field boundaries matter: moving text between fields gives a different id.
    assert pdf_id_for("ab", "c", "v") != pdf_id_for("a", "bc", "v")
