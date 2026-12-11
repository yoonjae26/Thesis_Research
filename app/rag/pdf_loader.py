"""PDF validation and text extraction with PyMuPDF (spec §3.4). The file is only parsed, never executed."""
from dataclasses import dataclass

import pymupdf

from app.core.exceptions import UploadError

PDF_MAGIC = b"%PDF-"


@dataclass
class PageText:
    page: int          # 1-based
    text: str


def validate_upload(filename: str, content_type: str | None, data: bytes, max_mb: int) -> None:
    if not filename.lower().endswith(".pdf"):
        raise UploadError("Only .pdf files are accepted.")
    if content_type and content_type not in ("application/pdf", "application/x-pdf", "application/octet-stream"):
        raise UploadError(f"Invalid file type ({content_type}).")
    if len(data) > max_mb * 1024 * 1024:
        raise UploadError(f"File exceeds the {max_mb} MB limit.")
    if not data.startswith(PDF_MAGIC):
        raise UploadError("File content is not a PDF.")


def extract_pages(path: str) -> list[PageText]:
    try:
        doc = pymupdf.open(path)
    except Exception as e:  # corrupt or encrypted file
        raise UploadError(f"Could not open PDF: {type(e).__name__}.")
    with doc:
        if doc.needs_pass:
            raise UploadError("PDF is password-protected.")
        pages = [PageText(i + 1, p.get_text("text")) for i, p in enumerate(doc)]
    if sum(len(p.text.strip()) for p in pages) < 50 * max(1, len(pages)) // 4:
        raise UploadError("PDF has no text layer (it may be a scan). OCR is not supported yet.")
    return pages
