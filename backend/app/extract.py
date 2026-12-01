from __future__ import annotations

import io
from pathlib import Path

ALLOWED_EXTENSIONS = {".txt", ".md", ".pdf", ".docx"}


class ExtractionError(ValueError):
    pass


def extract_text(filename: str, content: bytes) -> str:
    suffix = Path(filename or "").suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise ExtractionError(f"Unsupported file type '{suffix or 'unknown'}'. Use TXT, PDF or DOCX.")
    if suffix in {".txt", ".md"}:
        return content.decode("utf-8", errors="replace")
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError as exc:  # pragma: no cover
            raise ExtractionError("PDF support requires pypdf.") from exc
        reader = PdfReader(io.BytesIO(content))
        return "\n".join((page.extract_text() or "") for page in reader.pages)
    try:
        import docx
    except ImportError as exc:  # pragma: no cover
        raise ExtractionError("DOCX support requires python-docx.") from exc
    document = docx.Document(io.BytesIO(content))
    return "\n".join(p.text for p in document.paragraphs)
