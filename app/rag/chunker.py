"""Paragraph-aware chunking that keeps the page number (spec §3.5). Size and overlap come from config."""
import re
from dataclasses import dataclass


@dataclass
class Chunk:
    index: int
    text: str
    page: int | None


def _split_long(par: str, size: int) -> list[str]:
    if len(par) <= size:
        return [par]
    sents = re.split(r"(?<=[.!?])\s+", par)
    out, cur = [], ""
    for s in sents:
        while len(s) > size:                     # a single huge "sentence" (tables, references)
            out.append(s[:size])
            s = s[size:]
        if len(cur) + len(s) + 1 > size and cur:
            out.append(cur)
            cur = s
        else:
            cur = f"{cur} {s}".strip()
    if cur:
        out.append(cur)
    return out


def chunk_pages(pages: list[tuple[int | None, str]], size: int, overlap: int) -> list[Chunk]:
    """pages: [(page_number, cleaned_text)]. Chunks never span pages, so each keeps one page number."""
    chunks: list[Chunk] = []
    for page, text in pages:
        pars = [p.strip().replace("\n", " ") for p in re.split(r"\n\s*\n", text) if p.strip()]
        pieces = [x for p in pars for x in _split_long(p, size)]
        cur = ""
        for piece in pieces:
            if cur and len(cur) + len(piece) + 1 > size:
                chunks.append(Chunk(len(chunks), cur, page))
                tail = cur[-overlap:] if overlap else ""
                cur = f"{tail} {piece}".strip()
            else:
                cur = f"{cur} {piece}".strip()
        if cur:
            chunks.append(Chunk(len(chunks), cur, page))
    return [c for c in chunks if len(c.text) >= 40]
