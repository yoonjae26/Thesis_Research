"""Report versions, editing and export (spec §3.7, §8 step 9)."""
import re
from pathlib import Path

from sqlalchemy.orm import Session

from app.agents.citation_agent import validate_markdown
from app.core.config import get_settings
from app.core.exceptions import AppError, NotFound
from app.database.models import Report, ResearchProject
from app.database.repositories import projects as repo
from app.database.repositories import sources as source_repo


def current(db: Session, project_id: str) -> Report:
    r = repo.latest_report(db, project_id)
    if r is None:
        raise NotFound("No report for this project yet.")
    return r


def save_edit(db: Session, p: ResearchProject, markdown: str) -> Report:
    """A user edit becomes a new version; citations are re-validated (invalid IDs are reported, not hidden)."""
    last = current(db, p.id)
    by_key = source_repo.by_cite_key(db, p.id)
    check = validate_markdown({"body": markdown}, by_key)
    val = {**last.validation_json, **{k: check[k] for k in ("used_keys", "invalid_keys", "unselected_keys", "unverified_keys")},
           "edited_by_user": True}
    r = Report(project_id=p.id, title=last.title, content_markdown=markdown, validation_json=val, version=last.version + 1)
    db.add(r)
    db.flush()
    return r


def _slug(s: str) -> str:
    return re.sub(r"[^\w-]+", "_", s, flags=re.U).strip("_")[:60] or "report"


def export(db: Session, p: ResearchProject, fmt: str) -> Path:
    r = current(db, p.id)
    out = get_settings().export_dir / p.id
    out.mkdir(parents=True, exist_ok=True)
    base = out / f"{_slug(p.title)}_v{r.version}"
    if fmt == "md":
        path = base.with_suffix(".md")
        path.write_text(r.content_markdown, encoding="utf-8")
    elif fmt == "pdf":
        path = base.with_suffix(".pdf")
        to_pdf(r.content_markdown, path)
    else:
        raise AppError("Export format must be md or pdf.")
    r.export_path = str(path)
    return path


FONTS = [("C:/Windows/Fonts/malgun.ttf", "C:/Windows/Fonts/malgunbd.ttf"),
         ("/usr/share/fonts/truetype/nanum/NanumGothic.ttf", "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf"),
         ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")]


def to_pdf(markdown: str, path: Path) -> None:
    """Markdown -> HTML -> PDF with fpdf2. Needs a Unicode TTF font (Vietnamese/Korean)."""
    from fpdf import FPDF
    from markdown_it import MarkdownIt

    font = next(((r, b) for r, b in FONTS if Path(r).exists()), None)
    if font is None:
        raise AppError("No Unicode font found for PDF export. Use Markdown instead.", status_code=501)
    md = re.sub(r'<a id="[^"]*"></a>', "", markdown)
    html = MarkdownIt("commonmark").enable("table").render(md)
    html = html.replace("<table>", '<table border="1" width="100%">')
    pdf = FPDF(format="A4")
    pdf.set_margins(18, 18, 18)
    pdf.add_font("U", "", font[0])
    pdf.add_font("U", "B", font[1] if Path(font[1]).exists() else font[0])
    pdf.add_font("U", "I", font[0])
    pdf.add_font("U", "BI", font[1] if Path(font[1]).exists() else font[0])
    pdf.set_font("U", size=10)
    pdf.add_page()
    pdf.write_html(html, font_family="U", table_line_separators=True)
    pdf.output(str(path))
