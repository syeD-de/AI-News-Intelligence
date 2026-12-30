# Setup and operations

## Docker presentation

Install Docker Desktop with Linux containers and complete the Python, Phi-3 and Drive setup below. Double-click **Start Demo.cmd** from the local checkout. The launcher starts the worker, imports [the live workflow](workflows/live.json) into a dedicated Docker volume on first use, and opens [the local editor](http://localhost:5682/workflow/AiNewsLiveDemo01). Create a local owner login on the first visit. No license key is needed. The separate Node and Task Scheduler setup is only needed for the nightly workflow.

The editor is bound to 127.0.0.1 on port 5682. Keep this instance private. Docker Desktop uses host.docker.internal to reach the Windows worker on port 8012. Only run trusted containers and workflows on this machine. Leave the editor open during the run. A stopped run may finish its current step before releasing the lock after three idle minutes. Avoid starting a manual run shortly before 9 PM.

If Docker was closed, run the desktop shortcut again. If a source is blocked, inspect the final node's notes. If the connection fails, check the ai-news container in Docker Desktop and the worker log in state. The local demo records demo_generated and demo_completed events in state/runs.jsonl. Delivery is only confirmed when the latter includes verified. To stop the editor, run `docker compose stop n8n` from the project root. The lightweight worker remains available until Windows signs out.

## Nightly service

This private Windows project collects AI and technology stories and produces two linked Word reports. The **Global News** and **Local News** editions share the same calendar. Local News focuses on India. A Windows Task Scheduler job called **AI News Solo Daily** starts the isolated n8n workflow at **21:00 Asia/Kolkata**.

## What a run does

1. Start the local Phi-3 Mini server if needed. Only the server started by this run is closed at the end.
2. Execute the imported [nightly workflow](workflows/nightly.json) on an isolated n8n profile. A temporary Python worker on 127.0.0.1 port 8011 checks the model, collects feeds, processes them, and writes the reports.
3. Select all items in [sources.json](sources.json) with a publication timestamp from local midnight through collection time. Reruns refresh the same dated reports. This is a snapshot, so later publications and items that have already dropped out of feeds cannot be guaranteed. Records missing a publication timestamp are skipped and noted. There is no per-feed item cap.
4. Route India-related stories using keywords and India-focused publications. A story can be misclassified. The two editions are deduplicated independently. YouTube captions are attempted in English or Hindi where available. Missing captions are explicitly marked. No sign-in cookies or access workarounds are used.
5. Generate source-linked reports under `reports/{Global News,Local News}/Week N/Weekday/`. Week 1 starts Monday 21 December 2026. Week numbers continue across years. If no stories qualify, the edition explains this. If every source fails, the run stops without replacing reports.
6. Copy only the generated documents and empty weekday folders to the **AI News Intelligence** folder in Google Drive using rclone. Verify paths, weekday folders, uniqueness, size and SHA-256. Reruns reuse the file paths. Unrelated Drive files are never deleted. No messaging service is configured.

## Detailed summaries

The nightly job targets 25 lines of key points per substantive article. Set `summary_lines` in sources.json to 20, 25 or 30. For manual POST /process calls pass the same field alongside `articles` to request detailed output. When omitted, articles of at least 300 words default to 25 lines. Shorter inputs and standalone videos keep the compact API format.

The collector prefers article text when accessible. It checks Daily AI Brief, The Rundown AI and Staying Ahead alongside the other configured sources. If Staying Ahead blocks the archive, a site-specific Google News feed may still supply public listings. No matching listing does not establish that nothing was published.

The engine ranks distinct sentences, asks Phi-3 Mini to condense them in small groups and checks names, numbers and qualifiers against those sentences. When checks fail it retains source wording. These checks cannot guarantee accuracy. Line counts are estimates for Calibri 12 in Word. Short posts and limited feed excerpts get fewer points. Headings and source links are excluded from the target.

## Run or check

From a PowerShell terminal at the project root:

```powershell
# Local files only, no Drive writes
.\.venv\Scripts\python.exe -B run_daily.py --local-only
# Generate and deliver now
.\.venv\Scripts\python.exe -B run_daily.py
# Check the task and most recent runs
Get-ScheduledTaskInfo -TaskName 'AI News Solo Daily'
Get-Content state/runs.jsonl -Tail 4
# Pause or resume automation
Disable-ScheduledTask -TaskName 'AI News Solo Daily'
Enable-ScheduledTask -TaskName 'AI News Solo Daily'
```

Keep Windows signed in, awake and online at 9 PM. Windows may start late if the laptop is unavailable. The run selects the date at actual start and does not reconstruct missed days. A lock prevents overlapping jobs. Windows retries failed jobs twice at ten-minute intervals. Partial reports disclose missing source text or model failures and can be refreshed manually.

A `generated` event means local output exists. Only a `completed` record with `delivery=verified` confirms both Drive uploads. Check `state/n8n-last.log` and `state/worker-errors.log` for failures. A Python task runner warning from n8n is harmless for this workflow because its Python code runs in the independent FastAPI worker. The local logs and generated documents are excluded from Git.

## Setup on a replacement computer

Use Python 3.14 and Node 24. Run the following in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm install --prefix .n8n-runtime --no-save --no-audit --no-fund n8n@2.50.20
.\.venv\Scripts\python.exe -B run_daily.py --import-workflow
```

Install llama.cpp in `../Phi-3-Mini/runtime` with Microsoft Phi-3 Mini 4K Instruct Q4 saved as `../Phi-3-Mini/phi3-mini.gguf`. Override the model directory with PHI3_HOME or GPU device with PHI3_DEVICE. The launcher selects an NVIDIA Vulkan adapter by name because adapter numbers can change after reboot. Alternatively, start a compatible llama.cpp server on port 8183 with alias phi3-mini.

Place a verified rclone binary in `%LOCALAPPDATA%\AI-News-Solo`. Create a private Google Drive remote with the file-specific scope using the following one-time command, only on an unconfigured machine. Approve access in the browser. Never commit the configuration file.

```powershell
$dir = Join-Path $env:LOCALAPPDATA 'AI-News-Solo'
& "$dir\rclone.exe" --config "$dir\drive.conf" config create solo drive scope drive.file config_is_local true --no-output
.\install-schedule.ps1
```

The uploader retries quota failures during both copying and verification. If the shared rclone Google client becomes rate limited, [configure a dedicated OAuth client](https://rclone.org/drive/#making-your-own-client-id). Keep the same client for future runs and verify that the existing Drive folder is visible before uploading.

## Development

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -v
# For all tests, start the local Phi-3 launcher first
$env:PHI3_LIVE = '1'
.\.venv\Scripts\python.exe -B -m unittest discover -v
# Optional standalone API for manual /process tests
.\.venv\Scripts\python.exe -B -m uvicorn intelligence.api:app --host 127.0.0.1 --port 8000
```

The API validates each source independently and returns the summary status and links. Extraction preserves source wording, but can omit context. Use the linked originals to confirm consequential claims. The test suite covers live model integration, offline failure simulations, calendar rollover, deduplication, document links and Drive verification.

## Updating the public archive

The reports under `news/` are snapshots. The nightly workflow writes to local storage and Drive only. To prepare another date with both local Word reports, run `.\.venv\Scripts\python.exe -B export_archive.py YYYY-MM-DD` with the actual date. Keep the earlier Word reports in place when rebuilding. Review the generated Markdown and links before committing changes to `news/`. Keep the private Drive credentials and raw report directory out of Git.
