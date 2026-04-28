# Research Email

A small Python script that researches a topic on the web, writes a detailed
markdown report, converts it to HTML, and emails the result via Gmail.

It uses the [`agents`](https://pypi.org/project/openai-agents/) framework to
coordinate four specialized LLM agents.

---

## Purpose

Given a single research query, the script will:

1. Plan a small set of focused web searches.
2. Run those searches in parallel and summarize each result.
3. Synthesize the summaries into a long-form markdown report.
4. Convert the report to HTML and email it to the configured recipients.

Useful for generating an automated daily/weekly briefing on any topic.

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

---

## Running

```powershell
# Install deps (uses pyproject.toml)
pip install -e .

# Run
# Interactive (prompts for query)
python research-creator.py

# One-shot query (quote it if it has spaces)
python research-creator.py "Latest AI agent frameworks 2026"

# More searches, skip email
python research-creator.py "Latest LLM releases" -n 5 --no-email

# Also save to a custom path (in addition to the auto-saved reports/ file)
python research-creator.py "Cybersecurity news" -o my-report.md

# Show built-in help
python research-creator.py -h
