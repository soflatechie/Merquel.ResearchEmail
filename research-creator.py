import argparse
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
import smtplib

from agents import Agent, WebSearchTool, trace, Runner, gen_trace_id, function_tool
from agents.model_settings import ModelSettings
from pydantic import BaseModel, Field
from dotenv import load_dotenv
import asyncio
import os
import yaml
from typing import Dict

from datetime import datetime, date
import re

load_dotenv(override=True)

HOW_MANY_SEARCHES = int(os.getenv("HOW_MANY_SEARCHES", "3"))


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------

class WebSearchItem(BaseModel):
    reason: str = Field(description="Your reasoning for why this search is important to the query.")
    query: str = Field(description="The search term to use for the web search.")

class WebSearchPlan(BaseModel):
    searches: list[WebSearchItem] = Field(description="A list of web searches to perform to best answer the query.")

class ReportData(BaseModel):
    short_summary: str = Field(description="A short 2-3 sentence summary of the findings.")
    markdown_report: str = Field(description="The final report")
    follow_up_questions: list[str] = Field(description="Suggested topics to research further")


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------

@function_tool
def send_email(subject: str, html_body: str) -> Dict[str, str]:
    print(f"Subject: {subject}\n\nContent: {html_body}")
    try:
        gmail_user = os.environ.get('GMAIL_USER')
        gmail_password = os.environ.get('GMAIL_APP_PASSWORD')
        to_email = os.environ.get('EMAIL_RECIPIENT')
        cc_email = os.environ.get('EMAIL_CC_RECIPIENT')

        if not gmail_user or not gmail_password or not to_email:
            raise RuntimeError(
                "Missing required env vars: GMAIL_USER, GMAIL_APP_PASSWORD, EMAIL_RECIPIENT"
            )

        msg = MIMEMultipart('alternative')
        msg['Subject'] = subject
        msg['From'] = gmail_user
        msg['To'] = to_email
        recipients = [to_email]
        if cc_email:
            msg['Cc'] = cc_email
            recipients.append(cc_email)
        msg.attach(MIMEText(html_body, 'html'))
        with smtplib.SMTP_SSL('smtp.gmail.com', 465) as server:
            server.login(gmail_user, gmail_password)
            server.sendmail(gmail_user, recipients, msg.as_string())
        print("Email sent successfully")
        return {"status": "success"}
    except Exception as e:
        print(f"Gmail ERROR: {e}")
        return {"status": "error", "error": str(e)}


# ---------------------------------------------------------------------------
# Agents
# ---------------------------------------------------------------------------

SEARCH_INSTRUCTIONS = ""
with open("search_instructions.txt","r", encoding="UTF-8") as f:
    SEARCH_INSTRUCTIONS = f.read()

search_agent = Agent(
    name="Search agent",
    instructions=SEARCH_INSTRUCTIONS,
    tools=[WebSearchTool(search_context_size="low")],
    model="gpt-4o-mini",
    model_settings=ModelSettings(tool_choice="required"),
)

PLANNER_INSTRUCTIONS = f"You are a helpful research assistant. Given a query, come up with a set of web searches \
to perform to best answer the query. Output {HOW_MANY_SEARCHES} terms to query for."

planner_agent = Agent(
    name="PlannerAgent",
    instructions=PLANNER_INSTRUCTIONS,
    model="gpt-4o-mini",
    output_type=WebSearchPlan,
)

EMAIL_INSTRUCTIONS = ""
with open("email_instructions.txt","r", encoding="UTF-8") as f:
    EMAIL_INSTRUCTIONS = f.read()
    
email_agent = Agent(
    name="Email agent",
    instructions=EMAIL_INSTRUCTIONS,
    tools=[send_email],
    model="gpt-4o-mini",
)

WRITER_INSTRUCTIONS = ""
with open("writer_instructions.txt","r", encoding="UTF-8") as f:
    WRITER_INSTRUCTIONS = f.read()

writer_agent = Agent(
    name="WriterAgent",
    instructions=WRITER_INSTRUCTIONS,
    model="gpt-4o-mini",
    output_type=ReportData,
)


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------
def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Research topics from topics.yaml with web-search agents and email a report."
    )
    parser.add_argument(
        "-n", "--searches",
        type=int,
        default=HOW_MANY_SEARCHES,
        help=f"Number of web searches to plan per topic (default: {HOW_MANY_SEARCHES}).",
    )
    parser.add_argument(
        "--no-email",
        action="store_true",
        help="Skip sending the email; just save the report(s) to disk.",
    )
    parser.add_argument(
        "-f", "--topics-file",
        type=str,
        default="topics.yaml",
        help="Path to the topics YAML file (default: topics.yaml).",
    )
    return parser.parse_args()


class Topic(BaseModel):
    """A single research topic loaded from the topics YAML file."""
    query: str
    recent: bool = False
    window_days: int = 7


def load_topics(path: str = "topics.yaml") -> list[Topic]:
    """Load research topics from a YAML file.

    Each entry may be either a plain string (treated as an evergreen query)
    or a mapping with keys: query (required), recent (bool), window_days (int).
    """
    if not os.path.exists(path):
        raise SystemExit(f"Topics file not found: {path}")
    with open(path, "r", encoding="UTF-8") as f:
        raw = yaml.safe_load(f) or []
    if not isinstance(raw, list):
        raise SystemExit(f"{path} must contain a YAML list of topics.")

    topics: list[Topic] = []
    for entry in raw:
        if isinstance(entry, str):
            topics.append(Topic(query=entry))
        elif isinstance(entry, dict):
            topics.append(Topic(**entry))
        else:
            raise SystemExit(f"Unsupported topic entry: {entry!r}")

    if not topics:
        raise SystemExit(f"No topics found in {path}.")
    return topics


def build_planner_input(topic: Topic) -> str:
    """Wrap a topic's query with date context if it's marked as recent."""
    if not topic.recent:
        return topic.query
    today = date.today().isoformat()
    return (
        f"{topic.query}\n\n"
        f"(Today is {today}. Only consider information from the past "
        f"{topic.window_days} days. Every search query you generate MUST "
        f"include an explicit recent date range — for example "
        f"'past {topic.window_days} days', 'this week', or "
        f"'{date.today().strftime('%B %Y')}' — so the web search returns "
        f"current results.)"
    )

async def plan_searches(query: str):
    """ Use the planner_agent to plan which searches to run for the query """
    print("Planning searches...")
    result = await Runner.run(planner_agent, f"Query: {query}")
    print(f"Will perform {len(result.final_output.searches)} searches")
    return result.final_output

async def search(item: WebSearchItem):
    """ Use the search agent to run a web search for each item in the search plan """
    prompt = f"Search term: {item.query}\nReason for searching: {item.reason}"
    result = await Runner.run(search_agent, prompt)
    return result.final_output

async def perform_searches(search_plan: WebSearchPlan):
    """ Call search() for each item in the search plan """
    print("Searching...")
    tasks = [asyncio.create_task(search(item)) for item in search_plan.searches]
    results = await asyncio.gather(*tasks)
    print("Finished searching")
    return results

async def write_report(query: str, search_results: list[str]):
    """ Use the writer agent to write a report based on the search results"""
    print("Thinking about report...")
    prompt = f"Original query: {query}\nSummarized search results: {search_results}"
    result = await Runner.run(writer_agent, prompt)
    print("Finished writing report")
    return result.final_output

async def send_report_email(report: ReportData):
    """ Use the email agent to send an email with the report """
    print("Writing email...")
    await Runner.run(email_agent, report.markdown_report)
    print("Email sent")
    return report

def save_report_to_file(report: ReportData, query: str):
    # Build a unique report filename: reports/YYYY-MM-DD_HHMMSS_<slug>.md
    timestamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    slug = re.sub(r"[^a-z0-9]+", "-", query.lower()).strip("-")[:50] or "report"
    report_path = f"reports/{timestamp}_{slug}.md"
    os.makedirs("reports", exist_ok=True)
    with open(report_path, "w", encoding="UTF-8") as f:
        f.write(report.markdown_report)
    print(f"Report saved to {report_path}")


async def main():
    args = parse_args()
    topics = load_topics(args.topics_file)
    print(f"Loaded {len(topics)} topic(s) from {args.topics_file}")

    with trace("Research trace"):
        for i, topic in enumerate(topics, start=1):
            tag = " [recent]" if topic.recent else ""
            print(f"\n--- [{i}/{len(topics)}]{tag} {topic.query} ---")
            try:
                planner_input = build_planner_input(topic)
                search_plan = await plan_searches(planner_input)
                search_results = await perform_searches(search_plan)
                report = await write_report(topic.query, search_results)

                save_report_to_file(report, topic.query)

                if args.no_email:
                    print("--no-email set; skipping email.")
                else:
                    await send_report_email(report)
            except Exception as e:
                print(f"ERROR processing topic '{topic.query}': {e}")

        print("\nHooray!")

if __name__ == "__main__":
    asyncio.run(main())
