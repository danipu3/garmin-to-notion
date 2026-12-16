import os
import time
from dataclasses import dataclass

from notion_client import APIErrorCode, APIResponseError, Client

@dataclass(frozen=True)
class NotionDatabases:
    activities: str
    personal_records: str
    sleep: str
    daily_steps: str
    planned_sessions: str | None = None


def get_notion_client() -> tuple[Client, NotionDatabases]:
    print("Initializing Notion client...")

    notion_databases = NotionDatabases(
        activities=os.getenv("NOTION_DB_ID"),
        personal_records=os.getenv("NOTION_PR_DB_ID"),
        sleep=os.getenv("NOTION_SLEEP_DB_ID"),
        daily_steps=os.getenv("NOTION_STEPS_DB_ID"),
        planned_sessions=os.getenv("NOTION_SESSIONS_DB_ID"),
    )

    notion_token = os.getenv("NOTION_TOKEN")
    notion_client = Client(auth=notion_token)
    _add_rate_limit_retry(notion_client)

    print("Notion client initialized.")

    return notion_client, notion_databases


def _add_rate_limit_retry(client: Client, max_retries: int = 8) -> None:
    # Notion allows about 3 requests per second. Pause briefly before each request
    # and, if Notion still answers "rate_limited" (HTTP 429), wait and try again.
    original_request = client.request

    def request_with_retry(*args, **kwargs):
        for attempt in range(max_retries + 1):
            time.sleep(0.35)
            try:
                return original_request(*args, **kwargs)
            except APIResponseError as error:
                if error.code != APIErrorCode.RateLimited or attempt == max_retries:
                    raise
                retry_after = error.headers.get("Retry-After", "")
                wait = int(retry_after) if retry_after.isdigit() else 5 * (attempt + 1)
                print(f"Notion rate limit reached, waiting {wait}s before retrying...")
                time.sleep(wait)

    client.request = request_with_retry
