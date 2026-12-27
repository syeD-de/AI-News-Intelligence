# Workflows

**[live.json](live.json)** is the manual presentation workflow. Double-click **Start Demo.cmd** in the repository on Windows, then choose **Execute** in the Docker editor. The final node returns links after the Windows worker verifies delivery. The launcher imports the workflow once and preserves subsequent editor changes.

**nightly.json** is the scheduled workflow. Windows starts it at 9 PM India time through `run_daily.py`. The manual trigger is intentional. Activating an additional schedule would create duplicate runs. The temporary worker exists only while the launcher runs. The workflow checks readiness, builds both reports and sends the matching run ID to the verification step. The final node reports verified Drive file IDs or a local-only result.

If this workflow changes, reimport it from the repository root with `.\.venv\Scripts\python.exe -B run_daily.py --import-workflow`. It uses the private profile under `state`. Do not import into a shared profile.

**rss-digest.json** is the earlier manual prototype. It reads two feeds and posts up to six items to the standalone API on port 8000. It is not used by the scheduled job or for Drive delivery.

See the [project instructions](../README.md) for sources, output paths and recovery.
