"""Write tailored CV / cover letter as .docx + .md, and the Excel tracker."""
import json
import re
from datetime import date
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.shared import Pt, RGBColor, Inches
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "output"
ACCENT = RGBColor(0x1F, 0x38, 0x64)


def slug(text: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]+", "-", text or "").strip("-")[:40] or "job"


def _doc(body_size=9.5, margin=0.55):
    d = Document()
    st = d.styles["Normal"]
    st.font.name = "Calibri"
    st.element.rPr.rFonts.set(qn("w:eastAsia"), "Calibri")
    st.font.size = Pt(body_size)
    st.paragraph_format.space_before = Pt(0)
    st.paragraph_format.space_after = Pt(0)
    st.paragraph_format.line_spacing = 1.0
    for section in d.sections:
        section.page_width, section.page_height = Inches(8.27), Inches(11.69)  # A4, like the template
        section.left_margin = section.right_margin = Inches(margin)
        section.top_margin = section.bottom_margin = Inches(margin)
    return d


def _text_width(d):
    s = d.sections[0]
    return s.page_width - s.left_margin - s.right_margin


def _heading(d, text, gap):
    p = d.add_paragraph()
    p.paragraph_format.space_before = Pt(gap + 2)
    p.paragraph_format.space_after = Pt(gap / 2 + 1)
    p.paragraph_format.keep_with_next = True
    r = p.add_run(text.upper())
    r.bold, r.font.size, r.font.color.rgb = True, Pt(10.5), ACCENT
    borders = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    for k, v in (("val", "single"), ("sz", "6"), ("space", "1"), ("color", "1F3864")):
        bottom.set(qn("w:" + k), v)
    borders.append(bottom)
    p._p.get_or_add_pPr().append(borders)


def _entries(d, entries, gap, body_size):
    small = Pt(body_size - 0.5)
    for i, e in enumerate(entries):
        p = d.add_paragraph()
        p.paragraph_format.space_before = Pt(gap if i else 0)
        p.paragraph_format.keep_with_next = True
        p.paragraph_format.tab_stops.add_tab_stop(_text_width(d), WD_TAB_ALIGNMENT.RIGHT)
        p.add_run(" | ".join(x for x in (e.title, e.organization, e.location) if x)).bold = True
        if e.link:
            p.add_run(" | ").bold = True
            r = p.add_run(e.link)
            r.bold, r.font.color.rgb = True, ACCENT
        if e.dates:
            p.add_run("\t" + e.dates).italic = True
        if e.subtitle:
            d.add_paragraph().add_run(e.subtitle).italic = True
        for b in e.bullets:
            q = d.add_paragraph()
            pf = q.paragraph_format
            pf.left_indent, pf.first_line_indent = Inches(0.3), Inches(-0.15)
            pf.tab_stops.add_tab_stop(Inches(0.3))
            q.add_run("\u2022\t" + b)
        if e.technologies:
            q = d.add_paragraph()
            r = q.add_run("Technologies: ")
            r.italic, r.font.size = True, small
            q.add_run(e.technologies).font.size = small


SECTION_LABELS = {
    "en": {"Profile": "PROFESSIONAL SUMMARY", "Education": "EDUCATION",
           "Experience": "PROFESSIONAL EXPERIENCE", "Projects": "PERSONAL PROJECTS",
           "Skills": "TECHNICAL SKILLS", "Languages": "LANGUAGES"},
    "fr": {"Profile": "PROFIL", "Education": "FORMATION",
           "Experience": "EXPÉRIENCE PROFESSIONNELLE", "Projects": "PROJETS PERSONNELS",
           "Skills": "COMPÉTENCES TECHNIQUES", "Languages": "LANGUES"},
}
MONTHS_FR = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
             "septembre", "octobre", "novembre", "décembre"]


def _lang(language: str) -> str:
    return "fr" if (language or "").lower().startswith(("fr", "fran")) else "en"


def _label(text: str, lang: str) -> str:
    return SECTION_LABELS.get(lang, SECTION_LABELS["en"]).get(text, text)


def _today(lang: str) -> str:
    t = date.today()
    return f"{t.day} {MONTHS_FR[t.month - 1]} {t.year}" if lang == "fr" else t.strftime("%d %B %Y")


def _clean_location(location: str) -> str:
    parts = [p.strip() for p in (location or "").split(",")]
    return ", ".join(p for p in parts if p and not re.fullmatch(r"[A-Z]{1,2}\d{1,2}", p))


# Layout steps tried in order until the CV fits on one page: (body pt, gap pt, margin in).
FIT_STEPS = [(10, 4, 0.6), (9.75, 3.5, 0.55), (9.5, 3, 0.55), (9.25, 2.5, 0.5),
             (9, 2, 0.5), (8.75, 1.5, 0.45), (8.5, 1, 0.45)]


def write_cv(cv, path: Path, lang: str = "en", body_size=10, gap=4, margin=0.6):
    """The user's own CV template (resume3): keep this layout for every offer."""
    d = _doc(body_size, margin)
    p = d.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(cv.full_name.upper())
    r.bold, r.font.size, r.font.color.rgb = True, Pt(16), ACCENT
    grey = RGBColor(0x55, 0x55, 0x55)
    for n, line in enumerate(l for l in (cv.contact_line, getattr(cv, "contact_line_2", None)) if l):
        p = d.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        parts = line.split(" | ")
        for i, part in enumerate(parts):
            r = p.add_run(part + (" | " if i < len(parts) - 1 else ""))
            r.font.size, r.font.color.rgb = Pt(9), grey
            r.bold = n == 1 and i == 0          # website in bold, as in the template
    if cv.summary:
        _heading(d, _label("Profile", lang), gap)
        d.add_paragraph(cv.summary)
    for title, items in (("Education", cv.education), ("Experience", cv.experience),
                         ("Projects", cv.projects)):
        if items:
            _heading(d, _label(title, lang), gap)
            _entries(d, items, gap, body_size)
    if cv.skills:
        _heading(d, _label("Skills", lang), gap)
        for g in cv.skills:
            p = d.add_paragraph()
            p.add_run(f"{g.category}: ").bold = True
            p.add_run(", ".join(g.items))
    languages = []
    for sec in cv.extras:
        if sec.heading.strip().lower() in ("languages", "langues"):
            languages = sec.items
        elif sec.items:
            _heading(d, sec.heading, gap)
            for item in sec.items:
                q = d.add_paragraph()
                q.paragraph_format.left_indent, q.paragraph_format.first_line_indent = Inches(0.3), Inches(-0.15)
                q.paragraph_format.tab_stops.add_tab_stop(Inches(0.3))
                q.add_run("\u2022\t" + item)
    if languages:
        _heading(d, _label("Languages", lang), gap)
        d.add_paragraph("  |  ".join(languages))
    d.save(path)


def _word_export(src: Path, out: Path):
    """Export with a private, hidden Word instance (DispatchEx), so a Word window the user
    has open (possibly read-only or unlicensed) is never reused or disturbed."""
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()
    word = win32com.client.DispatchEx("Word.Application")
    word.Visible = False
    word.DisplayAlerts = 0
    try:
        doc = word.Documents.Open(str(src), ReadOnly=True, AddToRecentFiles=False)
        try:
            doc.ExportAsFixedFormat(str(out), 17)  # 17 = wdExportFormatPDF
        finally:
            doc.Close(0)
    finally:
        word.Quit()
        pythoncom.CoUninitialize()


def _to_pdf(docx_path: Path):
    """DOCX -> PDF with Word. Returns the page count, or None if Word is unavailable."""
    try:
        from pypdf import PdfReader
        import shutil, tempfile
        pdf = docx_path.with_suffix(".pdf")
        # Word cannot open paths longer than ~218 characters: convert in a short temp folder.
        with tempfile.TemporaryDirectory() as tmp:
            src, out = Path(tmp) / "doc.docx", Path(tmp) / "doc.pdf"
            shutil.copyfile(docx_path, src)
            _word_export(src, out)
            shutil.copyfile(out, pdf)
        return len(PdfReader(str(pdf)).pages)
    except Exception as exc:  # no Word, COM error...
        print(f"Warning: PDF export failed for {docx_path.name}: {exc}")
        return None


def write_cv_one_page(cv, path: Path, lang: str = "en"):
    """Write the CV, tightening the layout step by step until it fits on one page."""
    pages = None
    for body, gap, margin in FIT_STEPS:
        write_cv(cv, path, lang, body, gap, margin)
        pages = _to_pdf(path)
        print(f"CV layout body={body}pt gap={gap}pt margin={margin}in -> pages={pages}")
        if pages is None or pages <= 1:
            break
    if pages and pages > 1:
        print(f"WARNING: CV is {pages} pages: shorten content")
    return pages


def _letter_doc():
    # The cover letter keeps its approved look: python-docx default page, Calibri 10.5, 0.69 in side margins.
    d = Document()
    st = d.styles["Normal"]
    st.font.name = "Calibri"
    st.font.size = Pt(10.5)
    for section in d.sections:
        section.left_margin = section.right_margin = Inches(0.6944)
        section.top_margin = section.bottom_margin = Inches(0.5556)
    return d


def write_letter(letter, job, path: Path, lang: str = "en"):
    d = _letter_doc()
    d.add_paragraph(_today(lang))
    d.add_paragraph(f"{job['company']}\n{_clean_location(job['location'])}")
    p = d.add_paragraph()
    p.add_run(letter.subject).bold = True
    d.add_paragraph(letter.greeting)
    for para in letter.paragraphs:
        d.add_paragraph(para).paragraph_format.space_after = Pt(8)
    d.add_paragraph(letter.closing)
    d.add_paragraph(letter.signature)
    d.save(path)


def write_markdown(docs, job, path: Path):
    cv, cl = docs.cv, docs.cover_letter
    lines = [f"# {cv.full_name}", cv.headline, cv.contact_line, "", "## Profile", cv.summary, "", "## Skills"]
    lines += [f"- **{g.category}:** {', '.join(g.items)}" for g in cv.skills]
    for title, items in (("Experience", cv.experience), ("Projects", cv.projects), ("Education", cv.education)):
        if items:
            lines += ["", f"## {title}"]
            for e in items:
                lines.append(f"**{e.title}** — {e.organization} {e.location} *{e.dates}*")
                lines += [f"- {b}" for b in e.bullets]
    for sec in cv.extras:
        lines += ["", f"## {sec.heading}"] + [f"- {i}" for i in sec.items]
    lines += ["", "---", "", "# Cover letter", "", f"**{cl.subject}**", "", cl.greeting, ""]
    lines += [p + "\n" for p in cl.paragraphs] + [cl.closing, cl.signature]
    lines += ["", "---", "", "## What was tailored"] + [f"- {c}" for c in docs.changes_made]
    lines += ["", "## Requirements you do NOT meet (check before applying)"]
    lines += [f"- {w}" for w in docs.honesty_warnings] or ["- none"]
    lines += ["", f"Offer: {job['url']}"]
    path.write_text("\n".join(lines), encoding="utf-8")


def save_application(docs, job) -> Path:
    folder = OUT / "applications" / f"{job['id']}_{slug(job['company'])}_{slug(job['title'])}"
    folder.mkdir(parents=True, exist_ok=True)
    name = slug(docs.cv.full_name) or "CV"
    lang = _lang(docs.language)
    cvpath = folder / f"CV_{name}_{slug(job['company'])}.docx"
    write_cv_one_page(docs.cv, cvpath, lang)
    letterpath = folder / f"Cover_Letter_{name}_{slug(job['company'])}.docx"
    write_letter(docs.cover_letter, job, letterpath, lang)
    _to_pdf(letterpath)
    write_markdown(docs, job, folder / "review.md")
    (folder / "job_posting.md").write_text(
        f"# {job['title']} — {job['company']}\n{job['location']}\n{job['url']}\n\n{job['description']}",
        encoding="utf-8")
    return folder


# ---------------------------------------------------------------- Excel tracker

COLUMNS = [
    ("ID", 11), ("Score", 7), ("Status", 11), ("Title", 42), ("Company", 24), ("Location", 22),
    ("Duration", 10), ("Start", 16), ("Research", 9), ("Why", 60), ("Gaps", 45),
    ("Visa", 12), ("Languages", 16), ("Posted", 11), ("Source", 9), ("Link", 50),
]


def export_tracker(conn, min_score: int) -> Path:
    OUT.mkdir(exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "Matches"
    rej = wb.create_sheet("Filtered out")

    for sheet in (ws, rej):
        sheet.append([c for c, _ in COLUMNS])
        for i, (_, w) in enumerate(COLUMNS, 1):
            sheet.column_dimensions[get_column_letter(i)].width = w
            cell = sheet.cell(row=1, column=i)
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="1F4E79")
        sheet.freeze_panes = "A2"

    rows = conn.execute("SELECT * FROM jobs ORDER BY score IS NULL, score DESC, found_at DESC").fetchall()
    for r in rows:
        ai = json.loads(r["ai_json"]) if r["ai_json"] else {}
        dur = ai.get("duration_months") or r["duration_hint"] or ""
        line = [
            r["id"], r["score"], r["status"], r["title"], r["company"], r["location"],
            f"{dur} mo" if isinstance(dur, int) else dur,
            ai.get("start_period") or r["start_hint"] or "",
            "yes" if ai.get("research_oriented") else "",
            ai.get("summary") or r["rule_notes"] or "",
            "; ".join(ai.get("gaps", [])),
            (ai.get("visa_sponsorship") or "").replace("_", " "),
            ", ".join(ai.get("required_languages", [])),
            (r["date_posted"] or "")[:10], r["site"], r["url"],
        ]
        good = r["rule_status"] == "keep" and (r["score"] is None or r["score"] >= min_score) \
            and r["status"] != "ignored"
        target = ws if good else rej
        target.append(line)
        link = target.cell(row=target.max_row, column=len(COLUMNS))
        if r["url"]:
            link.hyperlink, link.style = r["url"], "Hyperlink"
        score_cell = target.cell(row=target.max_row, column=2)
        if r["score"] is not None:
            color = "C6EFCE" if r["score"] >= 75 else "FFEB9C" if r["score"] >= 55 else "FFC7CE"
            score_cell.fill = PatternFill("solid", fgColor=color)

    path = OUT / "internships.xlsx"
    try:
        wb.save(path)
    except PermissionError:  # file is open in Excel
        path = OUT / f"internships_{date.today():%Y%m%d}.xlsx"
        wb.save(path)
    return path
