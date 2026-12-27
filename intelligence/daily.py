"""One date, two local editions. Only the launcher performs external delivery."""
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from uuid import uuid4

from .api import NewsRequest, process_news
from .collect import collect
from .report import report_path, make_report

ROOT = Path(__file__).resolve().parents[1]


def gather(now=None, root=ROOT):
    config = json.loads((root / "sources.json").read_text(encoding="utf-8-sig"))
    tz = ZoneInfo(config["timezone"])
    now = now.astimezone(tz) if now else datetime.now(tz)
    groups, notes, counts, partial = collect(now, config)
    if not any(counts.values()) and partial:
        raise RuntimeError("No usable feed data. Existing reports retained.")
    record = dict(run_id=uuid4().hex, collected_at=now.isoformat(), counts=counts,
                  status="partial" if partial else "ok", reports=[])
    return dict(groups=groups, notes=notes, config=config, now=now, root=root, record=record)


def summarize(job):
    results = {}
    config = job["config"]
    for name, rows in job["groups"].items():
        result = process_news(NewsRequest(articles=rows, summary_lines=config.get("summary_lines", 25))) if rows else {
            "status":"ok", "articles":[], "summary_counts":{}, "errors":[], "warnings":[]
        }
        results[name] = result
    job["results"] = results


def write(job):
    record, config, now, root = (job[k] for k in ("record", "config", "now", "root"))
    for name, result in job["results"].items():
        messages = list(job["notes"])
        if result["errors"]:
            messages.append("Some records failed validation and were excluded.")
        if result["warnings"]:
            messages.append("Local model access was interrupted. Some matching or summary steps were skipped.")
        if result["status"] != "ok":
            record["status"] = "partial"
        path = report_path(root / "reports", name, now.date(), config["first_monday"])
        stories = result["articles"]
        make_report(path, name, now, stories, messages, len(record['counts']))
        record["reports"].append(dict(path=path.relative_to(root).as_posix(),
            stories=len(stories), summary_counts=result["summary_counts"],
            api_run_id=result.get("run_id"), warnings=result["warnings"]))
    return record


def run(now=None, root=ROOT):
    job = gather(now, root)
    summarize(job)
    return write(job)
