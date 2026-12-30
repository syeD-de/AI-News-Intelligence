"""Export selected Word editions as a browsable GitHub archive. No network or Git operations."""
import argparse
import html
import re
from datetime import date
from pathlib import Path
from urllib.parse import quote, urlsplit

from docx import Document

ROOT = Path(__file__).resolve().parent
ARCHIVE = ROOT / "news"
EDITION = ("Global News", "Local News")
START = date(2026, 12, 21)


def clean(value):
    return re.sub(r"([\\\[\]_*|~\x60])", r"\\\1", html.escape(" ".join(value.split()), quote=False))


def save(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.strip() + "\n", encoding="utf-8")


def export(day, label):
    week = (day - START).days // 7 + 1
    folder = f"Week {week}"
    source = ROOT / "reports" / label / folder / day.strftime("%A") / f"{label} {day}.docx"
    doc = Document(source)
    title = day.strftime("%A, %d %B %Y")
    assert doc.paragraphs[1].text.startswith(title)
    count = sum(p.style.name == "Heading 2" and p.text != "Collection notes" for p in doc.paragraphs)
    lines = [f"[All editions](../../../README.md) / [{label}](../../README.md) / [{folder}](../README.md)",
             f"# {label} · {title}", clean(doc.paragraphs[1].text.split("/", 1)[1]).replace("IST ", "IST · "),
             "These automated summaries may omit context. Follow the publisher links to check the original reporting."]
    number = 0
    for p in doc.paragraphs[2:]:
        if p.style.name == "Heading 2":
            if p.text == "Collection notes":
                lines.append("## Collection notes")
            else:
                number += 1
                lines.append(f"## {number}. {clean(p.text)}")
        elif p.hyperlinks:
            refs = []
            for link in p.hyperlinks:
                url = urlsplit(link.url)
                if url.scheme != "https" or url.username or url.query or not url.hostname:
                    raise ValueError("Review unexpected publisher link")
                refs.append(f"[{clean(link.text)}]({quote(link.url, safe=':/%-._~')})")
            lines.append(" · ".join(refs))
        elif p.style.name == "Key point":
            point = "- " + clean(p.text.lstrip("• \t"))
            if lines[-1].startswith("- "):
                lines[-1] += "\n" + point
            else:
                lines.append(point)
        elif p.text:
            lines.append(clean(p.text))
    lines.append("[Back to this week](../README.md) · [All editions](../../../README.md)")
    save(ARCHIVE / label / folder / f"{day} {day:%A}" / "README.md", "\n\n".join(lines))
    return count


def link(text, path):
    return f"[{text}]({quote(path, safe='/')}/)"


def build(days):
    rows = {}
    for day in sorted(days, reverse=True):
        week = (day - START).days // 7 + 1
        if week < 1:
            raise ValueError(day)
        counts = {label: export(day, label) for label in EDITION}
        rows.setdefault(f"Week {week}", []).append((day, counts))
    home = ["# AI News Intelligence · Archive",
            "[Global News](Global%20News/) &nbsp; · &nbsp; [Local News · India](Local%20News/) &nbsp; · &nbsp; [Project](../README.md)",
            "Choose a date below to read either edition. Each report shows its collection time in India and links to the original publishers. Only available dates are listed."]
    for week, items in rows.items():
        table = ["| Date | Global News | Local News · India |", "|---|---|---|"]
        for day, counts in items:
            links = [link(f"{n} stories", f"{label}/{week}/{day} {day:%A}") for label,n in counts.items()]
            table.append(f"| {day:%a, %d %b %Y} | " + " | ".join(links) + " |")
        home.extend([f"## {week}", "\n".join(table)])
    save(ARCHIVE / "README.md", "\n\n".join(home))
    for label in EDITION:
        index = [f"# {label}" + (" · India" if label == "Local News" else ""), "[All editions](../README.md)"]
        for week, items in rows.items():
            dates = []
            for day, counts in items:
                dates.append((f"{day:%A, %d %B %Y} · {counts[label]} stories", f"{day} {day:%A}"))
            index.extend(["## " + link(week, week), "\n".join("- " + link(t, week+"/"+p) for t,p in dates)])
            weekly = [f"# {label} · {week}", "[All weeks](../README.md) · [Both editions](../../README.md)",
                      "\n".join("- " + link(t,p) for t,p in dates)]
            save(ARCHIVE / label / week / "README.md", "\n\n".join(weekly))
        save(ARCHIVE / label / "README.md", "\n\n".join(index))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dates", nargs="+", type=date.fromisoformat)
    args = parser.parse_args()
    existing = {date.fromisoformat(p.parent.name[:10]) for p in ARCHIVE.glob("*/*/*/README.md")}
    build(existing | set(args.dates))
