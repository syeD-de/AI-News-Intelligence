"""Loopback-only Windows worker for the Docker n8n presentation."""
import threading
import time
from contextlib import ExitStack
from fastapi import FastAPI, HTTPException, Request
from starlette.middleware.trustedhost import TrustedHostMiddleware

from run_daily import ROOT, STATE, api, daily, drive, local_model, log, uvicorn

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1","host.docker.internal"])
gate = threading.Lock()
stages = ("collect", "summarize", "write", "deliver", "results")


class Presentation:
    def __init__(self):
        self.stack = ExitStack()
        self.job = None
        self.step = 0
        self.last = 0
        self.output = None

    def close(self):
        self.stack.close()
        self.step = 0
        self.job = None

    def run(self, stage, key):
        if stage == "results" and self.output and key == self.output["run_id"]:
            return self.output
        if self.step and time.monotonic() - self.last > 180:
            self.close()
        if stage != stages[self.step] or (self.step and key != self.job["record"]["run_id"]):
            raise HTTPException(409, "Run the entire workflow once. An unfinished session expires in three minutes.")
        try:
            result = self.advance(stage)
            self.last = time.monotonic()
            if stage == "deliver":
                self.close()
            else:
                self.step += 1
            return result
        except Exception as exc:
            self.close()
            log(event="demo_failed", stage=stage, error=type(exc).__name__)
            raise

    def advance(self, stage):
        if stage == "collect":
            import msvcrt
            lock = self.stack.enter_context((STATE / "run.lock").open("a+b"))
            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                raise HTTPException(409, "The nightly job is already running.")
            self.job = daily.gather()
            return {**self.job["record"], "notes": self.job["notes"]}
        record = self.job["record"]
        key = record["run_id"]
        if stage == "summarize":
            with local_model():
                ready = api.model_ready()
                daily.summarize(self.job)
            editions = {name: dict(stories=len(data["articles"]), warnings=data["warnings"],
                        example=data["articles"][0]["title"] if data["articles"] else None)
                        for name, data in self.job["results"].items()}
            return dict(run_id=key, phi3_ready=ready, editions=editions)
        if stage == "write":
            daily.write(self.job)
            log(event="demo_generated", **record)
            return record
        ids = drive.deliver([ROOT / r["path"] for r in record["reports"]])
        reports = {name: "https://drive.google.com/file/d/" + fid + "/view" for name, fid in ids.items()}
        self.output = dict(run_id=key, delivery="verified", reports=reports,
                           coverage=record["status"], notes=self.job["notes"],
                           stories=sum(r["stories"] for r in record["reports"]))
        log(event="demo_completed", **self.output)
        return dict(run_id=key, verified_files=len(ids))


session = Presentation()


@app.get("/health")
def health():
    return {"service": "AI News Live"}


@app.post("/{stage}")
def advance(stage: str, body: dict, request: Request):
    if stage not in stages or request.headers.get("x-news-demo") != "n8n" or "origin" in request.headers:
        raise HTTPException(403)
    if not gate.acquire(False):
        raise HTTPException(409, "A report is already running.")
    try:
        return session.run(stage, body.get("run_id"))
    finally:
        gate.release()


def expire():
    while True:
        time.sleep(20)
        with gate:
            if session.step and time.monotonic() - session.last > 180:
                session.close()


if __name__ == "__main__":
    STATE.mkdir(exist_ok=True)
    threading.Thread(target=expire, daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=8012, use_colors=False, access_log=False)
