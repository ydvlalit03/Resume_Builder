"""Content-addressed PDF cache on disk (HLD §6.2, §12).

Key = pdf_id = sha256 of everything that determines the PDF. The same key always means the
same bytes, so entries never need invalidating and can be cached by browsers forever.

Layout:  <root>/<pdf_id[:2]>/<pdf_id>.pdf   and   .../<pdf_id>.json  ({"page_count": n})
The two-character fan-out keeps any one directory small.

Methods are synchronous (plain file I/O); async callers wrap them in asyncio.to_thread.
"""

import json
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

PDF_ID_RE = re.compile(r"^[0-9a-f]{64}$")


class InvalidPdfIdError(ValueError):
    """Raised for ids that are not 64 lowercase hex chars (also blocks path traversal)."""


@dataclass(frozen=True)
class CachedPdf:
    pdf_id: str
    path: Path
    page_count: int


class PdfCache:
    def __init__(self, root: Path) -> None:
        self.root = root

    def _paths(self, pdf_id: str) -> tuple[Path, Path]:
        if not PDF_ID_RE.fullmatch(pdf_id):
            raise InvalidPdfIdError(pdf_id)
        folder = self.root / pdf_id[:2]
        return folder / f"{pdf_id}.pdf", folder / f"{pdf_id}.json"

    def get(self, pdf_id: str) -> CachedPdf | None:
        pdf_path, meta_path = self._paths(pdf_id)
        # The metadata file is written last, so its presence means the entry is complete.
        if not meta_path.is_file() or not pdf_path.is_file():
            return None
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        return CachedPdf(pdf_id=pdf_id, path=pdf_path, page_count=int(meta["page_count"]))

    def put(self, pdf_id: str, pdf: bytes, page_count: int) -> CachedPdf:
        pdf_path, meta_path = self._paths(pdf_id)
        pdf_path.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write(pdf_path, pdf)
        _atomic_write(meta_path, json.dumps({"page_count": page_count}).encode())
        return CachedPdf(pdf_id=pdf_id, path=pdf_path, page_count=page_count)


def _atomic_write(path: Path, data: bytes) -> None:
    """Write to a temp file in the same folder, then rename over the target.

    A reader sees either the old file or the complete new one, never a half-written PDF,
    even if two requests compile the same resume at once.
    """
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
