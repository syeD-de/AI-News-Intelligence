"""Run the private n8n workflow once. No external server needs to stay running."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from uuid import uuid4

# pythonw.exe has no console. Uvicorn's formatter and the scheduler still need streams.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w")
if sys.stderr is None:
    folder = Path(__file__).resolve().parent / "state"
    folder.mkdir(exist_ok=True)
    sys.stderr = (folder / "worker-errors.log").open("a", encoding="utf8")

import uvicorn
from fastapi import FastAPI, HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from intelligence import api, daily, drive

ROOT = Path(__file__).resolve().parent
STATE = ROOT / "state"
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def log(**event):
    with (STATE / "runs.jsonl").open("a", encoding="utf8") as output:
        output.write(json.dumps(dict(time=datetime.now().astimezone().isoformat(), **event)) + "\n")


def choose_device(executable):
    """Respect an override and match the NVIDIA adapter even after Vulkan renumbering."""
    if os.environ.get("PHI3_DEVICE"):
        return os.environ["PHI3_DEVICE"]
    try:
        result = subprocess.run(
            [str(executable), "--list-devices"], cwd=executable.parent, timeout=15,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=HIDDEN,
            text=True, errors="replace", check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return "Vulkan0"
    adapters = []
    for line in result.stdout.splitlines():
        name, _, description = line.strip().partition(":")
        if name.startswith("Vulkan") and name[6:].isdigit():
            adapters.append(name)
            if "nvidia" in description.lower():
                return name
    return adapters[0] if adapters else "Vulkan0"


@contextmanager
def local_model():
    folder = Path(os.getenv("PHI3_HOME", str(ROOT.parent / "Phi-3-Mini")))
    executable = folder / "runtime" / "llama-server.exe"
    proc = None
    try:
        if not api.model_ready() and executable.exists():
            proc = subprocess.Popen([
                str(executable), "-m", "phi3-mini.gguf", "--alias", "phi3-mini",
                "--host", "127.0.0.1", "--port", "8183", "--device",
                choose_device(executable), "-ngl", "99", "-c", "4096",
                "-np", "1", "--no-jinja", "--chat-template", "phi3", "--temp", "0",
                "--cors-origins", "localhost", "--offline", "--no-ui-mcp-proxy",
            ], cwd=folder, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
               creationflags=HIDDEN)
            for _ in range(60):
                if proc.poll() is not None or api.model_ready():
                    break
                time.sleep(1)
        yield
    finally:
        if proc and proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=15)


def n8n(args, timeout):
    runtime = ROOT / ".n8n-runtime" / "node_modules" / "n8n" / "bin" / "n8n"
    env = dict(os.environ, N8N_USER_FOLDER=str(STATE), N8N_LISTEN_ADDRESS="127.0.0.1",
               N8N_PORT="5697", N8N_RUNNERS_BROKER_PORT="5698", N8N_DIAGNOSTICS_ENABLED="false",
               N8N_VERSION_NOTIFICATIONS_ENABLED="false", N8N_TEMPLATES_ENABLED="false",
               N8N_PERSONALIZATION_ENABLED="false", GENERIC_TIMEZONE="Asia/Kolkata")
    node = shutil.which("node") or os.environ.get("SOLO_NODE")
    if not node and (STATE / "node-path.txt").exists():
        node = (STATE / "node-path.txt").read_text(encoding="utf-8-sig").strip()
    if not (node and runtime.exists()):
        raise FileNotFoundError("Install Node and the local n8n runtime")
    with (STATE / "n8n-last.log").open("w", encoding="utf8") as out:
        subprocess.run([node, str(runtime), *args], cwd=ROOT, env=env, timeout=timeout,
                       check=True, stdout=out, stderr=subprocess.STDOUT, creationflags=HIDDEN)


def execute(local_only=False):
    state = {}
    gate = threading.Lock()
    worker = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    worker.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1"])

    @worker.get("/health")
    def health():
        return api.health()

    @worker.post("/daily")
    def build():
        with gate:
            if "report" not in state:
                state["report"] = daily.run()
                log(event="generated", **state["report"])
            return state["report"]

    @worker.post("/deliver")
    def deliver(body: dict):
        with gate:
            report = state.get("report")
            if not report or body.get("run_id") != report["run_id"]:
                raise HTTPException(409, "Run ID mismatch")
            if "done" not in state:
                paths = [ROOT / item["path"] for item in report["reports"]]
                if local_only:
                    result = {"delivery": "local_only"}
                else:
                    ids = drive.deliver(paths)
                    result = {"delivery": "verified", "ids": ids}
                state["done"] = dict(report, **result)
                log(event="completed", **state["done"])
            return state["done"]

    server = uvicorn.Server(uvicorn.Config(worker, host="127.0.0.1", port=8011,
                             log_level="warning", use_colors=False, access_log=False, lifespan="off"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.1)
        if not server.started:
            raise RuntimeError("Solo worker port 8011 unavailable")
        n8n(["execute", "--id=soloDailyReport1", "--rawOutput"], 3200)
        if "done" not in state:
            raise RuntimeError("Workflow did not finish. Check state/n8n-last.log")
        return state["done"]
    finally:
        server.should_exit = True
        thread.join(timeout=15)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--local-only", action="store_true")
    parser.add_argument("--import-workflow", action="store_true")
    args = parser.parse_args()
    STATE.mkdir(exist_ok=True)
    if args.import_workflow:
        n8n(["import:workflow", "--input=workflows/nightly.json"], 600)
        return
    with (STATE / "run.lock").open("a+b") as lock:
        if sys.platform == "win32":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        attempt = uuid4().hex
        log(event="started", attempt=attempt)
        try:
            with local_model():
                report = execute(args.local_only)
                print(json.dumps(report))
        except Exception as exc:
            log(event="failed", attempt=attempt, error=type(exc).__name__)
            raise


if __name__ == "__main__":
    main()
