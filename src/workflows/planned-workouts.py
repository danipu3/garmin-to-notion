"""Sends the planned running sessions from Notion to the Garmin calendar.

Only sessions with text in the "Garmin" column are sent (see
src/helpers/_workout_builder.py for the format). What was sent is written to the
"Garmin ID" column, so a session is only sent again if it changes in Notion, and
the script never touches workouts that it didn't create itself.
"""

import hashlib
import json
import sys
from datetime import date, timedelta

from dotenv import load_dotenv
from garminconnect import Garmin as GarminClient
from garminconnect.exceptions import GarminConnectConnectionError
from notion_client import Client as NotionClient

from src.helpers import get_garmin_client, get_notion_client
from src.helpers._workout_builder import WorkoutSyntaxError, build_workout

DAYS_AHEAD = 7

TITLE = "Sesión"
DATE = "Fecha"
DETAILS = "Detalle"
DONE = "Hecho"
SPEC = "Garmin"
STATE = "Garmin ID"


def get_sessions(notion_client: NotionClient, database_id: str, today: date) -> list[dict]:
    # Sessions of the next days, plus later ones that were already sent: those
    # have been moved to a later date and must be taken off the calendar for now.
    query = {
        "database_id": database_id,
        "filter": {
            "and": [
                {"property": DATE, "date": {"on_or_after": today.isoformat()}},
                {
                    "or": [
                        {"property": DATE, "date": {"on_or_before": (today + timedelta(days=DAYS_AHEAD)).isoformat()}},
                        {"property": STATE, "rich_text": {"is_not_empty": True}},
                    ]
                },
            ]
        },
        "sorts": [{"property": DATE, "direction": "ascending"}],
    }
    pages = []
    while True:
        response = notion_client.databases.query(**query)
        pages += response["results"]
        if not response.get("has_more"):
            return pages
        query["start_cursor"] = response["next_cursor"]


def read_text(page: dict, name: str) -> str:
    prop = page["properties"][name]
    return "".join(part["plain_text"] for part in prop[prop["type"]]).strip()


def read_day(page: dict) -> str:
    return page["properties"][DATE]["date"]["start"][:10]


def save_state(notion_client: NotionClient, page: dict, state: str) -> None:
    rich_text = [{"text": {"content": state}}] if state else []
    notion_client.pages.update(page_id=page["id"], properties={STATE: {"rich_text": rich_text}})


def create_in_garmin(garmin_client: GarminClient, workout: dict, day: str) -> tuple[str, str]:
    workout_id = str(garmin_client.upload_workout(workout)["workoutId"])
    try:
        schedule = garmin_client.schedule_workout(workout_id, day)
    except Exception:
        garmin_client.delete_workout(workout_id)
        raise
    return workout_id, str(schedule.get("workoutScheduleId") or "")


def remove_from_garmin(garmin_client: GarminClient, workout_id: str, schedule_id: str) -> None:
    for remove, item_id in (
        (garmin_client.unschedule_workout, schedule_id),
        (garmin_client.delete_workout, workout_id),
    ):
        if not item_id:
            continue
        try:
            remove(item_id)
        except GarminConnectConnectionError as error:
            # Already gone, for example because it was deleted by hand in Garmin Connect
            if "API Error 404" not in str(error):
                raise


def sync_session(garmin_client: GarminClient, notion_client: NotionClient, page: dict, today: date) -> None:
    day = read_day(page)
    spec = read_text(page, SPEC)
    state = read_text(page, STATE)
    old_workout_id, old_schedule_id, old_hash = state.split(":") if state else ("", "", "")

    if page["properties"][DONE]["checkbox"]:
        return

    if not spec or date.fromisoformat(day) > today + timedelta(days=DAYS_AHEAD):
        if state:
            remove_from_garmin(garmin_client, old_workout_id, old_schedule_id)
            save_state(notion_client, page, "")
            print(f"Removed from Garmin: session of {day}")
        return

    workout = build_workout(read_text(page, TITLE), read_text(page, DETAILS), spec)
    new_hash = hashlib.sha256(json.dumps([day, workout], sort_keys=True).encode()).hexdigest()[:10]
    if new_hash == old_hash:
        return

    workout_id, schedule_id = create_in_garmin(garmin_client, workout, day)
    try:
        save_state(notion_client, page, f"{workout_id}:{schedule_id}:{new_hash}")
    except Exception:
        # Without the saved state the next run would send the session twice
        remove_from_garmin(garmin_client, workout_id, schedule_id)
        raise
    print(f"Sent to Garmin: session of {day}")

    if state:
        remove_from_garmin(garmin_client, old_workout_id, old_schedule_id)


def main() -> None:
    load_dotenv()

    notion_client, notion_dbs = get_notion_client()
    if not notion_dbs.planned_sessions:
        print("NOTION_SESSIONS_DB_ID is not set, skipping the planned sessions.")
        return

    today = date.today()
    sessions = get_sessions(notion_client, notion_dbs.planned_sessions, today)
    garmin_client, _ = get_garmin_client()

    failed = False
    for page in sessions:
        try:
            sync_session(garmin_client, notion_client, page, today)
        except (WorkoutSyntaxError, GarminConnectConnectionError) as error:
            # One bad session must not stop the others
            print(f"::error::Could not send the session of {read_day(page)}: {error}")
            failed = True
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
