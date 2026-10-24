"""Cache key for compiled PDFs (HLD §6.2, §13.7)."""

import hashlib


def pdf_id_for(tex: str, template_version: str, compiler_version: str) -> str:
    """sha256 over everything that decides the PDF bytes.

    Same inputs -> same id, so the cache never needs invalidating. The template and
    compiler versions are part of the key: fixing a template or upgrading Tectonic must
    produce new ids, never serve a PDF built by the old code. Fields are separated by a
    NUL byte so ("ab", "c") and ("a", "bc") cannot collide.
    """
    h = hashlib.sha256()
    for part in (tex, template_version, compiler_version):
        h.update(part.encode("utf-8"))
        h.update(b"\0")
    return h.hexdigest()
