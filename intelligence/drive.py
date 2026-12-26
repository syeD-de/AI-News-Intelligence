"""Copy only the generated DOCX files. Google credentials stay outside the repository."""
import hashlib
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import subprocess
import time

BIN = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "AI-News-Solo"
REMOTE = "solo:AI News Intelligence"
DAYS = "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()


def rclone(*args):
    command = [str(BIN / "rclone.exe"), "--config", str(BIN / "drive.conf"),
               "--retries", "1", "--low-level-retries", "3",
               "--tpslimit", "2", "--tpslimit-burst", "2", *args]
    # Retry the whole command, including Drive discovery and read-only verification.
    # Both can fail before rclone's own transfer retry loop starts.
    deadline = time.monotonic() + 270
    for delay in (35, 64, 71, 0):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True,
                                timeout=remaining,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode == 0:
            return result.stdout
        message = result.stderr.decode(errors="replace").lower()
        quota = any(x in message for x in ("ratelimitexceeded", "quota exceeded", "error 429"))
        if not quota:
            raise RuntimeError(f"Drive {args[0]} failed with exit {result.returncode}")
        if delay and time.monotonic() + delay < deadline:
            time.sleep(delay)
        else:
            break
    raise RuntimeError(f"Drive {args[0]} quota exhausted after retries")


def deliver(paths):
    # Copy a clean projection. Never sync or delete unrelated destination files.
    expected = {}
    folders = set()
    with TemporaryDirectory() as temp:
        for path in paths:
            category, week, day, name = path.parts[-4:]
            for weekday in DAYS:
                folder = Path(category, week, weekday)
                folders.add(folder.as_posix())
                (Path(temp) / folder).mkdir(parents=True, exist_ok=True)
            rel = Path(category, week, day, name)
            shutil.copyfile(path, Path(temp) / rel)
            expected[rel.as_posix()] = path
        rclone("copy", temp, REMOTE, "--checksum", "--create-empty-src-dirs",
               "--transfers", "1", "--fast-list")
    listing = json.loads(rclone("lsjson", REMOTE, "--recursive", "--fast-list", "--hash"))
    if folders - {e["Path"] for e in listing if e["IsDir"]}:
        raise RuntimeError("Drive weekday folders missing")
    ids = {}
    for key, path in expected.items():
        matches = [e for e in listing if e["Path"] == key and not e["IsDir"]]
        if len(matches) != 1:
            raise RuntimeError("Missing or duplicate Drive report")
        metadata = matches[0]
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if (metadata.get("Size") != path.stat().st_size
                or metadata.get("Hashes", {}).get("sha256") != digest):
            raise RuntimeError("Drive file verification failed")
        ids[path.name] = metadata["ID"]
    return ids
