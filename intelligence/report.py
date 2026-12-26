"""Build locally readable, linked Word editions and group them by week."""
from datetime import date
from pathlib import Path
import re
from zipfile import ZipFile

from docx import Document
from docx.shared import Pt, Mm, RGBColor
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.opc.constants import RELATIONSHIP_TYPE as RT

from .drive import DAYS
from .brief import lines


def report_path(root, category, day, monday):
    start = date.fromisoformat(monday)
    if start.weekday() or day < start:
        raise ValueError("first_monday must be a Monday on or before the report date")
    week = (day - start).days // 7 + 1
    parent = root / category / f"Week {week}"
    for label in DAYS:
        (parent / label).mkdir(parents=True, exist_ok=True)
    return parent / DAYS[day.weekday()] / f"{category} {day.isoformat()}.docx"


def safe(text):
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", str(text))


def link(p, url, caption):
    h = OxmlElement("w:hyperlink")
    h.set(qn("r:id"), p.part.relate_to(url, RT.HYPERLINK, is_external=True))
    run = p.add_run(safe(caption))
    run.font.size = Pt(9.5)
    run.font.color.rgb = RGBColor.from_string("006B74")
    run.underline = True
    h.append(run._r)
    p._p.append(h)


def make_report(path, category, now, stories, notes, sources):
    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Mm(210), Mm(297)
    section.left_margin = section.right_margin = Mm(21)
    section.top_margin, section.bottom_margin = Mm(17), Mm(18)
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)
    normal.font.color.rgb = RGBColor.from_string("24374B")
    normal.paragraph_format.space_after = Pt(4)
    normal.paragraph_format.line_spacing = 1.08
    title = doc.styles["Title"]
    title.font.color.rgb = RGBColor.from_string("000000")
    title.font.size = Pt(27)
    for border in title.element.xpath(".//w:pBdr"):
        border.getparent().remove(border)
    doc.core_properties.title = "AI and Technology News in India" if category == "Local News" else "Global AI and Technology News"
    doc.core_properties.author = "AI News Intelligence"
    doc.add_paragraph(doc.core_properties.title, "Title")
    dateline = doc.add_paragraph()
    dateline.add_run(now.strftime("%A, %d %B %Y   /   %H:%M IST")).bold = True
    dateline.add_run(f"     {len(stories)} " + ("story" if len(stories) == 1 else "stories"))
    dateline.paragraph_format.space_after = Pt(10)
    if not stories:
        doc.add_paragraph("No matching stories were available from the selected feeds at collection time.")
    style = doc.styles.add_style("Key point", 1)
    style.base_style = normal
    style.font.size = Pt(12)
    style.paragraph_format.left_indent = Pt(20)
    style.paragraph_format.first_line_indent = Pt(-20)
    style.paragraph_format.tab_stops.add_tab_stop(Pt(20))
    style.paragraph_format.right_indent = Pt(66)
    style.paragraph_format.line_spacing = Pt(15)
    style.paragraph_format.space_after = Pt(5)
    space = 590
    for index, story in enumerate(stories, 1):
        summary = story.get("ai_summary")
        points = story.get("key_points") or ([summary] if summary else [])
        height = 78 + 20 * (len(story["title"]) // 57) + sum(15 * lines(p) + 5 for p in points)
        head = doc.add_paragraph(style="Heading 2")
        if height > space and index > 1:
            head.paragraph_format.page_break_before = True
            space = 705
        space -= height
        head.paragraph_format.space_before = Pt(10)
        head.paragraph_format.space_after = Pt(3)
        head.paragraph_format.keep_with_next = True
        run = head.add_run(safe(story["title"]))
        run.font.size = Pt(15)
        run.font.color.rgb = RGBColor.from_string("163F64")
        for point in points:
            p = doc.add_paragraph(style="Key point")
            p.add_run("•\t").font.color.rgb = RGBColor.from_string("007A79")
            p.add_run(safe(point))
            p.paragraph_format.keep_together = True
            p.paragraph_format.keep_with_next = True
        refs = doc.add_paragraph()
        for i, ref in enumerate(story["references"]):
            if i:
                refs.add_run("    /    ")
            link(refs, ref["url"], ref["source"] + "   " + ref["date"])
            if ref.get("transcript_available") is False:
                refs.add_run("   Captions unavailable").italic = True
        if not summary and story["summary_status"] != "missing_transcript":
            refs.add_run("   " + {
                "model_unavailable": "Model unavailable", "missing_text": "No article text"
            }.get(story["summary_status"], "Summary unavailable")).italic = True
    h = doc.add_paragraph("Collection notes", "Heading 2")
    h.paragraph_format.keep_with_next = True
    doc.add_paragraph(
        f"Checked {sources} feeds and channels for items published since midnight in India. "
        "Key points combine selected source sentences and automated summaries of articles, feed text and available captions. Short bulletins have fewer points. Select a source to read the original."
    )
    for note in notes:
        doc.add_paragraph(safe(note), "List Bullet")
    foot = section.footer.paragraphs[0]
    foot.add_run(f"AI NEWS INTELLIGENCE     /     {category.upper()}     /     ").font.size = Pt(8)
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), "PAGE")
    foot._p.append(field)
    tmp = path.with_suffix(".tmp")
    doc.save(tmp)
    with ZipFile(tmp) as z:
        if z.testzip() is not None:
            raise ValueError("Report verification failed")
    Document(tmp)
    tmp.replace(path)
