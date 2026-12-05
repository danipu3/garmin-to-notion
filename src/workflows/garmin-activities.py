import os
from datetime import datetime, UTC, timedelta

import pytz
from dotenv import load_dotenv
from garminconnect import Garmin as GarminClient
from notion_client import APIResponseError, Client as NotionClient

from src.helpers import get_garmin_client, get_notion_client

# Your local time zone, replace with the appropriate one if needed
local_tz = pytz.timezone('America/Toronto')

# Extra number columns in the Notion "Activities" database. The script creates any that are missing.
AVG_HR = "Avg HR"
MAX_HR = "Max HR"
AVG_CADENCE = "Avg Cadence (spm)"
ELEVATION_GAIN = "Elevation Gain (m)"
ELEVATION_LOSS = "Elevation Loss (m)"
DECOUPLING = "Decoupling (%)"
EXTRA_NUMBER_PROPERTIES = [AVG_HR, MAX_HR, AVG_CADENCE, ELEVATION_GAIN, ELEVATION_LOSS, DECOUPLING]

# Decoupling is only computed for running/walking/hiking/cycling activities with heart rate of at least this length
MIN_DECOUPLING_DURATION_S = 20 * 60
# Samples slower than this (m/s) count as stopped and are left out of the decoupling calculation
MIN_MOVING_SPEED = 0.5

ACTIVITY_ICONS = {
    "Barre": "https://img.icons8.com/?size=100&id=66924&format=png&color=000000",
    "Breathwork": "https://img.icons8.com/?size=100&id=9798&format=png&color=000000",
    "Cardio": "https://img.icons8.com/?size=100&id=71221&format=png&color=000000",
    "Cycling": "https://img.icons8.com/?size=100&id=47443&format=png&color=000000",
    "Hiking": "https://img.icons8.com/?size=100&id=9844&format=png&color=000000",
    "Indoor Cardio": "https://img.icons8.com/?size=100&id=62779&format=png&color=000000",
    "Indoor Cycling": "https://img.icons8.com/?size=100&id=47443&format=png&color=000000",
    "Indoor Rowing": "https://img.icons8.com/?size=100&id=71098&format=png&color=000000",
    "Pilates": "https://img.icons8.com/?size=100&id=9774&format=png&color=000000",
    "Meditation": "https://img.icons8.com/?size=100&id=9798&format=png&color=000000",
    "Rowing": "https://img.icons8.com/?size=100&id=71491&format=png&color=000000",
    "Running": "https://img.icons8.com/?size=100&id=k1l1XFkME39t&format=png&color=000000",
    "Strength Training": "https://img.icons8.com/?size=100&id=107640&format=png&color=000000",
    "Stretching": "https://img.icons8.com/?size=100&id=djfOcRn1m_kh&format=png&color=000000",
    "Swimming": "https://img.icons8.com/?size=100&id=9777&format=png&color=000000",
    "Treadmill Running": "https://img.icons8.com/?size=100&id=9794&format=png&color=000000",
    "Walking": "https://img.icons8.com/?size=100&id=9807&format=png&color=000000",
    "Yoga": "https://img.icons8.com/?size=100&id=9783&format=png&color=000000",
    # Add more mappings as needed
}


def get_all_activities(garmin_client: GarminClient, limit: int = 1000) -> list[dict]:
    # If GARMIN_ACTIVITIES_START_DATE (YYYY-MM-DD) is set, fetch every activity since that date.
    start_date = os.getenv("GARMIN_ACTIVITIES_START_DATE", "").strip()
    if start_date:
        return garmin_client.get_activities_by_date(start_date)
    return garmin_client.get_activities(0, limit)


def format_activity_type(activity_type: str, activity_name: str = "") -> tuple[str, str]:
    # First format the activity type as before
    formatted_type = activity_type.replace('_', ' ').title() if activity_type else "Unknown"

    # Initialize subtype as the same as the main type
    activity_subtype = formatted_type
    activity_type = formatted_type

    # Map of specific subtypes to their main types
    activity_mapping = {
        "Barre": "Strength",
        "Indoor Cardio": "Cardio",
        "Indoor Cycling": "Cycling",
        "Indoor Rowing": "Rowing",
        "Speed Walking": "Walking",
        "Strength Training": "Strength",
        "Treadmill Running": "Running"
    }

    # Special replacement for Rowing V2
    if formatted_type == "Rowing V2":
        activity_type = "Rowing"

    # Special case for Yoga and Pilates
    elif formatted_type in ["Yoga", "Pilates"]:
        activity_type = "Yoga/Pilates"
        activity_subtype = formatted_type

    # If the formatted type is in our mapping, update both main type and subtype
    if formatted_type in activity_mapping:
        activity_type = activity_mapping[formatted_type]
        activity_subtype = formatted_type

    # Special cases for activity names
    if activity_name and "meditation" in activity_name.lower():
        return "Meditation", "Meditation"
    if activity_name and "barre" in activity_name.lower():
        return "Strength", "Barre"
    if activity_name and "stretch" in activity_name.lower():
        return "Stretching", "Stretching"

    return activity_type, activity_subtype


def format_entertainment(activity_name: str) -> str:
    return activity_name.replace('ENTERTAINMENT', 'Netflix')


def format_training_message(message: str) -> str:
    messages = {
        'NO_': 'No Benefit',
        'MINOR_': 'Some Benefit',
        'RECOVERY_': 'Recovery',
        'MAINTAINING_': 'Maintaining',
        'IMPROVING_': 'Impacting',
        'IMPACTING_': 'Impacting',
        'HIGHLY_': 'Highly Impacting',
        'OVERREACHING_': 'Overreaching'
    }
    for key, value in messages.items():
        if message.startswith(key):
            return value
    return message


def format_training_effect(training_effect_label: str) -> str:
    return training_effect_label.replace('_', ' ').title()


def format_pace(average_speed: float) -> str:
    if average_speed > 0:
        pace_min_km = 1000 / (average_speed * 60)  # Convert to min/km
        minutes = int(pace_min_km)
        seconds = int((pace_min_km - minutes) * 60)
        return f"{minutes}:{seconds:02d} min/km"
    else:
        return ""


def _to_number(value, digits: int = 0, zero_is_missing: bool = False):
    # Round a Garmin value for Notion; return None when Garmin has no value.
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if zero_is_missing and number <= 0:
        return None
    return round(number) if digits == 0 else round(number, digits)


def _activity_kind(activity: dict) -> str | None:
    # "cycling" or "foot" for activities where decoupling makes sense, None otherwise.
    type_key = ((activity.get('activityType') or {}).get('typeKey') or '').lower()
    if any(word in type_key for word in ('cycling', 'biking', 'ride')):
        return "cycling"
    if any(word in type_key for word in ('running', 'walking', 'hiking')):
        return "foot"
    return None


def should_compute_decoupling(activity: dict) -> bool:
    duration = activity.get('movingDuration') or activity.get('duration') or 0
    return (
        _activity_kind(activity) is not None
        and bool(activity.get('activityId'))
        and bool(activity.get('averageHR'))
        and duration >= MIN_DECOUPLING_DURATION_S
    )


def parse_detail_samples(details: dict) -> list[dict]:
    # Garmin returns the time series in columns: metricDescriptors names each position in every sample's "metrics".
    index_to_key = {}
    for descriptor in details.get('metricDescriptors') or []:
        key = descriptor.get('key')
        index = descriptor.get('metricsIndex')
        if isinstance(key, str) and isinstance(index, int) and not isinstance(index, bool) and index >= 0:
            index_to_key[index] = key

    samples = []
    for sample in details.get('activityDetailMetrics') or []:
        metrics = sample.get('metrics') or []
        samples.append({key: metrics[index] for index, key in index_to_key.items() if index < len(metrics)})
    return samples


def _has_values(samples: list[dict], key: str) -> bool:
    return any(isinstance(s.get(key), (int, float)) and s.get(key) > 0 for s in samples)


def compute_decoupling(samples: list[dict], kind: str) -> float | None:
    # Aerobic decoupling (Pa:HR, or Pw:HR on the bike): how much the output/heart-rate ratio drops from the first
    # half of the activity to the second. EF = mean output / mean HR; decoupling % = (EF1 - EF2) / EF1 * 100.
    # Positive = heart rate drifted up for the same pace (or power).
    if kind == "cycling" and _has_values(samples, 'directPower'):
        output_key = 'directPower'
    elif kind == "foot" and _has_values(samples, 'directGradeAdjustedSpeed'):
        output_key = 'directGradeAdjustedSpeed'  # grade-adjusted speed, when Garmin provides it
    else:
        output_key = 'directSpeed'

    time_key = next(
        (k for k in ('sumMovingDuration', 'sumDuration', 'sumElapsedDuration')
         if any(isinstance(s.get(k), (int, float)) for s in samples)),
        None,
    )

    valid = []
    for position, sample in enumerate(samples):
        heart_rate = sample.get('directHeartRate')
        output = sample.get(output_key)
        speed = sample.get('directSpeed')
        moment = sample.get(time_key) if time_key else position
        if not isinstance(heart_rate, (int, float)) or heart_rate <= 0:
            continue
        if not isinstance(output, (int, float)) or not isinstance(moment, (int, float)):
            continue
        if output_key == 'directPower':
            if isinstance(speed, (int, float)) and speed < MIN_MOVING_SPEED:
                continue  # stopped
        elif output < MIN_MOVING_SPEED:
            continue  # stopped
        valid.append((float(moment), float(heart_rate), float(output)))

    if len(valid) < 20:
        return None

    middle = (valid[0][0] + valid[-1][0]) / 2
    first_half = [v for v in valid if v[0] <= middle]
    second_half = [v for v in valid if v[0] > middle]
    if len(first_half) < 10 or len(second_half) < 10:
        return None

    def efficiency(part):
        mean_hr = sum(v[1] for v in part) / len(part)
        mean_output = sum(v[2] for v in part) / len(part)
        return mean_output / mean_hr

    first_ef = efficiency(first_half)
    second_ef = efficiency(second_half)
    if first_ef <= 0:
        return None
    return round((first_ef - second_ef) / first_ef * 100, 1)


def get_decoupling(garmin_client: GarminClient, activity: dict) -> float | None:
    if not should_compute_decoupling(activity):
        return None
    try:
        details = garmin_client.get_activity_details(str(activity['activityId']))
    except Exception as error:  # keep syncing the rest even if Garmin refuses this request
        print(f"Could not get details for activity {activity.get('activityId')}: {error}")
        return None
    return compute_decoupling(parse_detail_samples(details or {}), _activity_kind(activity))


def build_extra_properties(activity: dict, decoupling: float | None, available: set[str]) -> dict:
    # Number values for the extra columns, limited to the columns that exist in Notion.
    values = {
        AVG_HR: _to_number(activity.get('averageHR'), zero_is_missing=True),
        MAX_HR: _to_number(activity.get('maxHR'), zero_is_missing=True),
        AVG_CADENCE: _to_number(activity.get('averageRunningCadenceInStepsPerMinute'), zero_is_missing=True),
        ELEVATION_GAIN: _to_number(activity.get('elevationGain')),
        ELEVATION_LOSS: _to_number(activity.get('elevationLoss')),
        DECOUPLING: decoupling,
    }
    return {name: value for name, value in values.items() if name in available}


def _existing_number(existing_props: dict, name: str):
    prop = existing_props.get(name)
    return prop.get('number') if prop else None


def ensure_database_properties(notion_client: NotionClient, database_id: str) -> set[str]:
    # Add any missing extra columns to the Notion database. Returns the extra columns that can be written.
    try:
        database = notion_client.databases.retrieve(database_id=database_id)
    except APIResponseError as error:
        print(f"Could not read the Notion database columns: {error}")
        return set()

    existing = set(database.get('properties', {}))
    missing = [name for name in EXTRA_NUMBER_PROPERTIES if name not in existing]
    if not missing:
        return set(EXTRA_NUMBER_PROPERTIES)

    try:
        notion_client.databases.update(
            database_id=database_id,
            properties={name: {"number": {"format": "number"}} for name in missing},
        )
        print(f"Added Notion columns: {', '.join(missing)}")
        return set(EXTRA_NUMBER_PROPERTIES)
    except APIResponseError as error:
        print(
            f"Could not add the Notion columns {', '.join(missing)}: {error}. "
            "Create them by hand as Number columns; until then they are skipped."
        )
        return existing & set(EXTRA_NUMBER_PROPERTIES)


def activity_exists(
    notion_client: NotionClient,
    database_id: str,
    activity_date: datetime,
    activity_type: str,
    activity_name: str,
) -> dict | None:
    # Check if an activity already exists in the Notion database and return it if found.

    # Determine the correct activity type for the lookup
    lookup_type = "Stretching" if "stretch" in activity_name.lower() else activity_type

    # Create a time window to search for the activity. Notion has been observed to truncate datetimes to the minutes in
    # some instances, causing the lookup using exact datetime to fail.
    # TODO: We should store the activity ID in the Notion page to avoid this complexity.
    lookup_min_date = activity_date - timedelta(minutes=5)
    lookup_max_date = activity_date + timedelta(minutes=5)

    query = notion_client.databases.query(
        database_id=database_id,
        filter={
            "and": [
                {"property": "Date", "date": {"on_or_after": lookup_min_date.isoformat()}},
                {"property": "Date", "date": {"on_or_before": lookup_max_date.isoformat()}},
                # Further refine the search by activity type and name
                {"property": "Activity Name", "title": {"equals": activity_name}}
            ]
        }
    )
    results = query['results']
    return results[0] if results else None


def activity_needs_update(existing_activity: dict, new_activity: dict, extra_properties: dict) -> bool:
    existing_props = existing_activity['properties']

    if any(_existing_number(existing_props, name) != value for name, value in extra_properties.items()):
        return True

    activity_name = new_activity.get('activityName', '').lower()
    activity_type, activity_subtype = format_activity_type(
        new_activity.get('activityType', {}).get('typeKey', 'Unknown'),
        activity_name
    )

    # Check if 'Subactivity Type' property exists
    has_subactivity = (
        'Subactivity Type' in existing_props and
        existing_props['Subactivity Type'] is not None and
        existing_props['Subactivity Type'].get('select') is not None
    )

    return (
        existing_props['Distance (km)']['number'] != round(new_activity.get('distance', 0) / 1000, 2) or
        existing_props['Duration (min)']['number'] != round(new_activity.get('duration', 0) / 60, 2) or
        existing_props['Calories']['number'] != round(new_activity.get('calories', 0)) or
        existing_props['Avg Pace']['rich_text'][0]['text']['content'] != format_pace(
        new_activity.get('averageSpeed', 0)
    ) or
        existing_props['Avg Power']['number'] != round(new_activity.get('avgPower', 0), 1) or
        existing_props['Max Power']['number'] != round(new_activity.get('maxPower', 0), 1) or
        existing_props['Training Effect']['select']['name'] != format_training_effect(
        new_activity.get('trainingEffectLabel', 'Unknown')
    ) or
        existing_props['Aerobic']['number'] != round(new_activity.get('aerobicTrainingEffect', 0), 1) or
        existing_props['Aerobic Effect']['select']['name'] != format_training_message(
        new_activity.get('aerobicTrainingEffectMessage', 'Unknown')
    ) or
        existing_props['Anaerobic']['number'] != round(new_activity.get('anaerobicTrainingEffect', 0), 1) or
        existing_props['Anaerobic Effect']['select']['name'] != format_training_message(
        new_activity.get('anaerobicTrainingEffectMessage', 'Unknown')
    ) or
        existing_props['PR']['checkbox'] != new_activity.get('pr', False) or
        existing_props['Fav']['checkbox'] != new_activity.get('favorite', False) or
        existing_props['Activity Type']['select']['name'] != activity_type or
        (has_subactivity and existing_props['Subactivity Type']['select']['name'] != activity_subtype) or
        (not has_subactivity)  # If the property doesn't exist, we need an update
    )


def create_activity(notion_client: NotionClient, database_id: str, activity: dict, extra_properties: dict) -> None:
    # Create a new activity in the Notion database
    activity_date = activity.get('startTimeGMT')
    activity_name = format_entertainment(activity.get('activityName', 'Unnamed Activity'))
    activity_type, activity_subtype = format_activity_type(
        activity.get('activityType', {}).get('typeKey', 'Unknown'),
        activity_name
    )

    # Get icon for the activity type
    icon_url = ACTIVITY_ICONS.get(activity_subtype if activity_subtype != activity_type else activity_type)

    properties = {
        "Date": {"date": {"start": activity_date}},
        "Activity Type": {"select": {"name": activity_type}},
        "Subactivity Type": {"select": {"name": activity_subtype}},
        "Activity Name": {"title": [{"text": {"content": activity_name}}]},
        "Distance (km)": {"number": round(activity.get('distance', 0) / 1000, 2)},
        "Duration (min)": {"number": round(activity.get('duration', 0) / 60, 2)},
        "Calories": {"number": round(activity.get('calories', 0))},
        "Avg Pace": {"rich_text": [{"text": {"content": format_pace(activity.get('averageSpeed', 0))}}]},
        "Avg Power": {"number": round(activity.get('avgPower', 0), 1)},
        "Max Power": {"number": round(activity.get('maxPower', 0), 1)},
        "Training Effect": {"select": {"name": format_training_effect(activity.get('trainingEffectLabel', 'Unknown'))}},
        "Aerobic": {"number": round(activity.get('aerobicTrainingEffect', 0), 1)},
        "Aerobic Effect": {
            "select": {"name": format_training_message(activity.get('aerobicTrainingEffectMessage', 'Unknown'))}
        },
        "Anaerobic": {"number": round(activity.get('anaerobicTrainingEffect', 0), 1)},
        "Anaerobic Effect": {
            "select": {"name": format_training_message(activity.get('anaerobicTrainingEffectMessage', 'Unknown'))}
        },
        "PR": {"checkbox": activity.get('pr', False)},
        "Fav": {"checkbox": activity.get('favorite', False)}
    }
    properties.update({name: {"number": value} for name, value in extra_properties.items()})

    page = {
        "parent": {"database_id": database_id},
        "properties": properties,
    }

    if icon_url:
        page["icon"] = {"type": "external", "external": {"url": icon_url}}

    notion_client.pages.create(**page)


def update_activity(
    notion_client: NotionClient, existing_activity: dict, new_activity: dict, extra_properties: dict
) -> None:
    # Update an existing activity in the Notion database with new data
    activity_name = new_activity.get('activityName', 'Unnamed Activity')
    activity_type, activity_subtype = format_activity_type(
        new_activity.get('activityType', {}).get('typeKey', 'Unknown'),
        activity_name
    )

    # Get icon for the activity type
    icon_url = ACTIVITY_ICONS.get(activity_subtype if activity_subtype != activity_type else activity_type)

    properties = {
        "Activity Type": {"select": {"name": activity_type}},
        "Subactivity Type": {"select": {"name": activity_subtype}},
        "Distance (km)": {"number": round(new_activity.get('distance', 0) / 1000, 2)},
        "Duration (min)": {"number": round(new_activity.get('duration', 0) / 60, 2)},
        "Calories": {"number": round(new_activity.get('calories', 0))},
        "Avg Pace": {"rich_text": [{"text": {"content": format_pace(new_activity.get('averageSpeed', 0))}}]},
        "Avg Power": {"number": round(new_activity.get('avgPower', 0), 1)},
        "Max Power": {"number": round(new_activity.get('maxPower', 0), 1)},
        "Training Effect": {
            "select": {"name": format_training_effect(new_activity.get('trainingEffectLabel', 'Unknown'))}
        },
        "Aerobic": {"number": round(new_activity.get('aerobicTrainingEffect', 0), 1)},
        "Aerobic Effect": {
            "select": {"name": format_training_message(new_activity.get('aerobicTrainingEffectMessage', 'Unknown'))}
        },
        "Anaerobic": {"number": round(new_activity.get('anaerobicTrainingEffect', 0), 1)},
        "Anaerobic Effect": {
            "select": {"name": format_training_message(new_activity.get('anaerobicTrainingEffectMessage', 'Unknown'))}
        },
        "PR": {"checkbox": new_activity.get('pr', False)},
        "Fav": {"checkbox": new_activity.get('favorite', False)}
    }
    properties.update({name: {"number": value} for name, value in extra_properties.items()})

    update = {
        "page_id": existing_activity['id'],
        "properties": properties,
    }

    if icon_url:
        update["icon"] = {"type": "external", "external": {"url": icon_url}}

    notion_client.pages.update(**update)


def main():
    load_dotenv()

    # Initialize Garmin and Notion clients using environment variables
    garmin_client, garmin_configuration = get_garmin_client()
    notion_client, notion_dbs = get_notion_client()

    database_id = notion_dbs.activities

    # Make sure the extra columns (HR, cadence, elevation, decoupling) exist in Notion
    available_extra = ensure_database_properties(notion_client, database_id)

    # Get all activities
    activities = get_all_activities(garmin_client, garmin_configuration.activity_fetch_limit)

    # Process all activities
    for activity in activities:
        activity_date_raw: str = activity.get('startTimeGMT')
        activity_date: datetime = (
            datetime
            .strptime(activity_date_raw, '%Y-%m-%d %H:%M:%S')  # Parse as format received from Garmin
            .replace(tzinfo=UTC)  # Set timezone to UTC, as Garmin times are in GMT/UTC. Close enough.
        )

        activity_name = format_entertainment(activity.get('activityName', 'Unnamed Activity'))
        activity_type, activity_subtype = format_activity_type(
            activity.get('activityType', {}).get('typeKey', 'Unknown'),
            activity_name
        )

        # Check if activity already exists in Notion
        existing_activity = activity_exists(notion_client, database_id, activity_date, activity_type, activity_name)

        if existing_activity:
            # Decoupling needs an extra Garmin request per activity, so only compute it when Notion has no value yet
            decoupling = _existing_number(existing_activity['properties'], DECOUPLING)
            if decoupling is None and DECOUPLING in available_extra:
                decoupling = get_decoupling(garmin_client, activity)
            extra_properties = build_extra_properties(activity, decoupling, available_extra)

            if activity_needs_update(existing_activity, activity, extra_properties):
                update_activity(notion_client, existing_activity, activity, extra_properties)
                # print(f"Updated: {activity_type} - {activity_name}")
        else:
            decoupling = get_decoupling(garmin_client, activity) if DECOUPLING in available_extra else None
            extra_properties = build_extra_properties(activity, decoupling, available_extra)
            create_activity(notion_client, database_id, activity, extra_properties)
            # print(f"Created: {activity_type} - {activity_name}")


if __name__ == '__main__':
    main()
