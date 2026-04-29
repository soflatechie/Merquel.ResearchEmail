# Research Email
NOTE:
The base script was part of Udemy Course - The Complete AgentAI and MCP Course by Ed Donner.

IMPORTANT:
Doing web searches through OpenAI can get expensive, YMMV. I would recommend keeping the models I have here which are less
expensive until you know you want to use this for real. Also,
it is also recommended to use the searches parameter and set it
to 3 or less to reduce token usage, at least until you are ready
to go live.

A Python script that researches a topic on the web, writes a detailed
markdown report, converts it to HTML, and emails the result via Gmail.

It uses the [`agents`](https://pypi.org/project/openai-agents/) framework to
coordinate four specialized LLM agents.

---

## Purpose

Given a list of research topics in `topics.yaml`, the script will, for each
topic:

1. Plan a small set of focused web searches.
2. Run those searches in parallel and summarize each result.
3. Synthesize the summaries into a long-form markdown report.
4. Save the report to `reports/` with a unique timestamped filename.
5. Convert the report to HTML and email it to the configured recipients
   (unless `--no-email` is passed).

Useful for generating an automated daily/weekly briefing on any set of topics.

---

## High-level flow

```
   query
     │
     ▼
┌──────────────┐
│ planner_agent│   produces N WebSearchItem(query, reason)
└──────┬───────┘
       │
       ▼
┌──────────────┐   parallel asyncio.gather
│ search_agent │   one run per WebSearchItem  →  short summary
└──────┬───────┘
       │  list[str] of summaries
       ▼
┌──────────────┐
│ writer_agent │   produces ReportData (short_summary, markdown_report, follow_ups)
└──────┬───────┘
       │  markdown_report
       ▼
┌──────────────┐
│ email_agent  │   calls send_email tool → SMTP via Gmail
└──────────────┘
```

---

## Components

### Constants

- `HOW_MANY_SEARCHES` — number of search terms the planner emits. Read from the
  `HOW_MANY_SEARCHES` env var, defaults to `3`.

### Pydantic models (structured agent outputs)

- `WebSearchItem` — one planned search (`query` + `reason`).
- `WebSearchPlan` — list of `WebSearchItem`s, returned by the planner.
- `ReportData` — final report (`short_summary`, `markdown_report`,
  `follow_up_questions`).

### Tool

- `send_email(subject, html_body)` — `@function_tool` exposed to `email_agent`.
  Sends mail via `smtplib` over Gmail SSL (port 465). Requires env vars below.

### Agents

| Agent           | Model       | Output          | Role                                               |
| --------------- | ----------- | --------------- | -------------------------------------------------- |
| `search_agent`  | gpt-4o-mini | plain text      | Runs one web search and summarizes the results.    |
| `planner_agent` | gpt-4o-mini | `WebSearchPlan` | Picks N search terms for a given query.            |
| `writer_agent`  | gpt-4o-mini | `ReportData`    | Synthesizes summaries into a long markdown report. |
| `email_agent`   | gpt-4o-mini | (calls tool)    | Converts the report to HTML and sends the email.   |

### Orchestration functions

- `plan_searches(query)` → calls `planner_agent`.
- `search(item)` → calls `search_agent` for one `WebSearchItem`.
- `perform_searches(plan)` → fans out `search()` over the plan with
  `asyncio.gather`.
- `write_report(query, results)` → calls `writer_agent`.
- `send_report_email(report)` → calls `email_agent`, which in turn invokes the
  `send_email` tool.
- `main()` → wires everything together inside an `agents.trace("Research trace")`
  context.

---

## Configuration

Create a `.env` file (loaded via `python-dotenv`) with:

```
OPENAI_API_KEY=sk-...

# Email (Gmail SMTP)
GMAIL_USER=you@gmail.com
GMAIL_APP_PASSWORD=xxxxxxxxxxxxxxxx   # Gmail App Password, not your login password
EMAIL_RECIPIENT=primary@example.com
EMAIL_CC_RECIPIENT=optional-cc@example.com   # optional

# Optional: override the default of 3
HOW_MANY_SEARCHES=3
```

### Topics file (`topics.yaml`)

The script reads a YAML list of topics. Each entry is either a plain string
(evergreen query) or a mapping with these keys:

| Key           | Type | Default | Description                                                                                 |
| ------------- | ---- | ------- | ------------------------------------------------------------------------------------------- |
| `query`       | str  | —       | The research query (required).                                                              |
| `recent`      | bool | `false` | If true, today's date and a recent-window instruction are injected into the planner prompt. |
| `window_days` | int  | `7`     | Only used when `recent: true`. Limits results to the past N days.                           |

Example:

```yaml
- query: News about the games this week for the Atlanta Braves
  recent: true
  window_days: 7

- query: Major cybersecurity incidents this week
  recent: true
  window_days: 7

# Evergreen (no date injection):
- History of the Saturn V rocket
```

---

## Running

Install dependencies (managed by [uv](https://docs.astral.sh/uv/)):

```powershell
uv sync
```

Run the script. The query list comes from `topics.yaml`; the only CLI options
are how many searches per topic and whether to actually send the email.

```powershell
# Run all topics in topics.yaml, email each report
python research-creator.py

# Skip email, just save reports to disk
python research-creator.py --no-email

# More searches per topic
python research-creator.py -n 5

# Use a different topics file
python research-creator.py -f daily.yaml

# Show built-in help
python research-creator.py -h
```

### CLI arguments

| Flag                  | Default       | Description                                                 |
| --------------------- | ------------- | ----------------------------------------------------------- |
| `-n`, `--searches`    | `3` (or env)  | Number of web searches the planner produces per topic.      |
| `--no-email`          | off           | Skip the email step; reports are still saved to `reports/`. |
| `-f`, `--topics-file` | `topics.yaml` | Path to the topics YAML file.                               |
