![AI News Intelligence • Global and India technology briefings](cover.svg)

## [Read the news archive →](news/)

**[🌐 Global News](news/Global%20News/)** &nbsp; · &nbsp; **[🇮🇳 Local News · India](news/Local%20News/)**

Choose a week and date to read the summaries and open the original sources. No installation or Google account is required.

[Sources](sources.json) &nbsp; · &nbsp; [Workflow files](workflows) &nbsp; · &nbsp; [Setup and tests](SETUP.md)

AI News Intelligence checks 14 feeds and channels, groups duplicate stories, and turns the day's reporting into two Word briefings. Each story links back to its publishers. Phi-3 Mini runs locally on Windows.

## Run a live edition on a configured laptop

[![Click here to start](start.svg)](http://localhost:5682/workflow/AiNewsLiveDemo01)

1. **Start the laptop services.** Double-click **AI News - Click here to start** on the Windows desktop, or run **Start Demo.cmd** in the project folder. This opens Docker Desktop, checks the Windows worker and loads the editor. Once the services are running, the green button above opens the same workflow.
2. **Click Execute** at the bottom of the n8n editor. Watch the nodes turn green. Allow several minutes for local inference and the Drive upload. No publishing or cloud n8n account is required.
3. **Show the result.** Double-click **Open reports** and check for `delivery: verified`. Use the two URLs in the output or open your own Google Drive archive. A second run refreshes the same dated documents.

> The start link points to this laptop. On a fresh machine, follow [Setup](SETUP.md) first. A browser may ask you to sign in to the local n8n account.

## Inside the workflow

```mermaid
flowchart LR
    A([Execute]) --> B[Collect today's news]
    B --> C[Group stories and summarize]
    C --> D[Build two Word files]
    D --> E[Upload and verify]
    E --> F([Report links])
    style A fill:#08776a,color:#fff,stroke:#08776a
    style F fill:#08776a,color:#fff,stroke:#08776a
```

| Stage | What to look for in n8n |
| --- | --- |
| Discover | Collection time in India, counts by source and unavailable feeds |
| Understand | Model readiness, story counts after deduplication and a sample headline per edition |
| Deliver | Dated report paths, verified file count and private Drive links |

**Global News** covers international AI and technology. **Local News** focuses on India. Both use the same archive structure, for example `Local News / Week 1 / Sunday / Local News 2026-12-27.docx`. Week numbers advance each Monday.

## What verification means

The uploader checks each file's path, size and SHA-256 digest. A report can have verified delivery and partial coverage at the same time. Check the collection notes for inaccessible pages, missing captions or limited source text.

Long articles target 25 lines of key points. Short dispatches stay shorter. Automated summaries can lose context, so use the original links to check important claims.

## Two ways to run

| Mode | Trigger | Runtime |
| --- | --- | --- |
| [Live demo](workflows/live.json) | Execute in the editor | Self-hosted n8n Community Edition in Docker Desktop |
| [Nightly edition](workflows/nightly.json) | Windows Task Scheduler at 9 PM IST | Local n8n CLI with its own profile |

Both use the [same processing code](intelligence/daily.py) and share a lock to prevent overlapping uploads. Keep Windows awake, signed in and online until delivery finishes. The Docker editor connects to a [Windows worker](demo.py) on port 8012. Model weights, generated reports and Google credentials stay outside Git.
