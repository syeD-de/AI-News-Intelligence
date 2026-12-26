import json
import logging
from collections import Counter
from http.client import HTTPException as HTTPExceptionBase
from urllib.request import urlopen
from uuid import uuid4
from pydantic import SkipValidation, ValidationError
from typing import Literal

from fastapi import FastAPI, HTTPException
from pydantic import (
    AliasChoices,
    AnyHttpUrl,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
)

from intelligence.engine import process_articles


app = FastAPI(title="AI News Intelligence API")


# Individual news article or YouTube video
class NewsItem(BaseModel):

    model_config = ConfigDict(
        str_strip_whitespace=True
    )

    title: str = Field(min_length=1)

    url: AnyHttpUrl = Field(
        validation_alias=AliasChoices("url", "link")
    )

    source: str | None = None

    date: str | None = None

    published_at: str | None = None

    summary: str | None = None

    description: str | None = None

    content_type: Literal[
        "article",
        "news",
        "youtube",
        "video"
    ] | None = None

    transcript: str | None = None

    transcript_available: StrictBool | None = None


# Incoming batch of articles
class NewsRequest(BaseModel):
    summary_lines: Literal[20, 25, 30] | None = None
    articles: list[SkipValidation[NewsItem]] = Field(min_length=1)


log = logging.getLogger("uvicorn.error")


def model_ready():
    try:
        with urlopen("http://127.0.0.1:8183/v1/models", timeout=2) as response:
            return any(m["id"] == "phi3-mini" for m in json.load(response)["data"])
    except (OSError, HTTPExceptionBase, ValueError, KeyError, TypeError):
        return False


@app.get("/")
def home():
    return {"message": "AI News Intelligence API is running"}


@app.get("/health")
def health():
    ready = model_ready()
    return {"status": "ok" if ready else "degraded", "model_ready": ready}


@app.post("/process")
def process_news(request: NewsRequest):
    run_id = uuid4().hex
    valid, errors = [], []

    for index, raw in enumerate(request.articles):
        try:
            item = NewsItem.model_validate(raw)
            valid.append(item.model_dump(mode="json", exclude_none=True))
        except ValidationError as exc:
            for issue in exc.errors(include_input=False):
                errors.append({
                    "loc": ["body", "articles", index, *issue["loc"]],
                    "msg": issue["msg"],
                    "type": issue["type"],
                })

    if not valid:
        log.warning(json.dumps({"run_id": run_id, "status": "rejected",
                                "rejected": len(request.articles)}))
        raise HTTPException(status_code=422, detail=errors)

    warnings = set()
    if not model_ready():
        warnings.add("model_unavailable")

    try:
        results = process_articles(valid, warnings, request.summary_lines)
    except Exception as exc:
        log.error(json.dumps({"run_id": run_id, "error": type(exc).__name__}))
        raise HTTPException(500, f"Processing failed. Run {run_id}") from exc

    counts = Counter(row["summary_status"] for row in results)
    status = "ok"
    if errors or warnings or counts["ok"] != len(results):
        status = "partial" if counts["ok"] else "incomplete"

    report = {
        "run_id": run_id,
        "status": status,
        "received": len(request.articles),
        "rejected": len(request.articles) - len(valid),
        "total_articles": len(results),
        "summary_counts": dict(counts),
        "warnings": sorted(warnings),
    }
    log.info(json.dumps(report))
    return {**report, "errors": errors, "articles": results}
