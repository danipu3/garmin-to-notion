"""Turns the text of the Notion "Garmin" column into a Garmin running workout.

Steps are separated by ";". Each step is a length plus, optionally, a target and
a kind, in any order:

    length   9km | 400m | 30min | 20s | vuelta (ends when the lap button is pressed)
    target   120-150 (heart rate range, bpm) | 4:10-4:20 (pace range, min/km)
    kind     cal (warm-up) | rec (recovery) | enf (cool-down); run if omitted

Steps are repeated with "Nx(...)". Example:

    3km cal; 4x(20s; 90s rec); 3x(8min 160-170; 2min rec); 2km enf

The ids below are Garmin's own. Do not replace them with the constants in
garminconnect.workout: in version 0.3.5 those have the wrong end condition ids
(distance is 1 there, which Garmin reads as "press lap").
"""

import re

RUNNING = {"sportTypeId": 1, "sportTypeKey": "running", "displayOrder": 1}

STEP_TYPES = {
    "cal": {"stepTypeId": 1, "stepTypeKey": "warmup", "displayOrder": 1},
    "enf": {"stepTypeId": 2, "stepTypeKey": "cooldown", "displayOrder": 2},
    "run": {"stepTypeId": 3, "stepTypeKey": "interval", "displayOrder": 3},
    "rec": {"stepTypeId": 4, "stepTypeKey": "recovery", "displayOrder": 4},
}
REPEAT = {"stepTypeId": 6, "stepTypeKey": "repeat", "displayOrder": 6}

LAP_BUTTON = {"conditionTypeId": 1, "conditionTypeKey": "lap.button", "displayOrder": 1, "displayable": True}
TIME = {"conditionTypeId": 2, "conditionTypeKey": "time", "displayOrder": 2, "displayable": True}
DISTANCE = {"conditionTypeId": 3, "conditionTypeKey": "distance", "displayOrder": 3, "displayable": True}
ITERATIONS = {"conditionTypeId": 7, "conditionTypeKey": "iterations", "displayOrder": 7, "displayable": False}

NO_TARGET = {"workoutTargetTypeId": 1, "workoutTargetTypeKey": "no.target", "displayOrder": 1}
HEART_RATE = {"workoutTargetTypeId": 4, "workoutTargetTypeKey": "heart.rate.zone", "displayOrder": 4}
PACE = {"workoutTargetTypeId": 6, "workoutTargetTypeKey": "pace.zone", "displayOrder": 6}

# Only used for the estimated duration shown in Garmin, for steps set by distance without a pace
DEFAULT_PACE_S_PER_KM = 315

UNITS = {"km": (DISTANCE, 1000), "m": (DISTANCE, 1), "min": (TIME, 60), "s": (TIME, 1)}


class WorkoutSyntaxError(ValueError):
    """The text in the "Garmin" column can't be turned into a workout."""


def build_workout(name: str, description: str, spec: str) -> dict:
    steps, seconds = _Builder().build(_parse(spec))
    return {
        "workoutName": name,
        "description": description,
        "sportType": RUNNING,
        "estimatedDurationInSecs": round(seconds),
        "workoutSegments": [{"segmentOrder": 1, "sportType": RUNNING, "workoutSteps": steps}],
    }


def _parse(spec: str) -> list[dict]:
    items = []
    # A repeat is matched as a whole so the ";" inside its brackets don't split it
    for part in re.findall(r"[^;()]*\([^()]*\)[^;]*|[^;]+", spec):
        part = part.strip()
        if not part:
            continue
        repeat = re.fullmatch(r"(\d+)\s*[x×]\s*\(([^()]*)\)", part)
        if repeat:
            times = int(repeat[1])
            children = [_parse_step(s) for s in repeat[2].split(";") if s.strip()]
            if not 2 <= times <= 50 or not children:
                raise WorkoutSyntaxError(f"invalid repeat: '{part}'")
            items.append({"times": times, "steps": children})
        else:
            items.append(_parse_step(part))
    if not items:
        raise WorkoutSyntaxError("no steps found")
    return items


def _parse_step(text: str) -> dict:
    length, *rest = text.split()
    step = {"kind": "run", "target": None}

    amount = re.fullmatch(r"(\d+(?:[.,]\d+)?)(km|min|m|s)", length)
    if length == "vuelta":
        step["end"] = LAP_BUTTON
        step["value"] = None
    elif amount and float(amount[1].replace(",", ".")) > 0:
        step["end"], factor = UNITS[amount[2]]
        step["value"] = float(amount[1].replace(",", ".")) * factor
    else:
        raise WorkoutSyntaxError(f"can't read the length '{length}' in '{text.strip()}'")

    for word in rest:
        if word in ("cal", "rec", "enf") and step["kind"] == "run":
            step["kind"] = word
        elif step["target"] is None and (target := _parse_target(word)):
            step["target"] = target
        else:
            raise WorkoutSyntaxError(f"can't read '{word}' in '{text.strip()}'")
    return step


def _parse_target(word: str) -> tuple[dict, float, float] | None:
    if match := re.fullmatch(r"(\d{2,3})-(\d{2,3})", word):
        low, high = int(match[1]), int(match[2])
        if 60 <= low < high <= 220:
            return HEART_RATE, low, high
    elif match := re.fullmatch(r"(\d{1,2}):([0-5]\d)-(\d{1,2}):([0-5]\d)", word):
        fast, slow = int(match[1]) * 60 + int(match[2]), int(match[3]) * 60 + int(match[4])
        if 120 <= fast < slow <= 900:
            # Garmin stores pace as speed in m/s, lowest value first
            return PACE, 1000 / slow, 1000 / fast
    return None


class _Builder:
    def __init__(self):
        self.order = 0
        self.group = 0

    def build(self, items: list[dict], group: int | None = None) -> tuple[list[dict], float]:
        steps, seconds = [], 0
        for item in items:
            self.order += 1
            if "times" in item:
                step = {
                    "type": "RepeatGroupDTO",
                    "stepOrder": self.order,
                    "stepType": REPEAT,
                    "numberOfIterations": item["times"],
                    "endCondition": ITERATIONS,
                    "endConditionValue": float(item["times"]),
                    "smartRepeat": False,
                }
                self.group += 1
                step["childStepId"] = self.group
                step["workoutSteps"], child_seconds = self.build(item["steps"], self.group)
                seconds += child_seconds * item["times"]
            else:
                step = self._executable_step(item, group)
                seconds += _estimate_seconds(item)
            steps.append(step)
        return steps, seconds

    def _executable_step(self, item: dict, group: int | None) -> dict:
        step = {
            "type": "ExecutableStepDTO",
            "stepOrder": self.order,
            "stepType": STEP_TYPES[item["kind"]],
            "endCondition": item["end"],
            "targetType": NO_TARGET,
        }
        if item["value"] is not None:
            step["endConditionValue"] = item["value"]
        if item["target"]:
            # The values go next to targetType: Garmin ignores them if they are inside it
            step["targetType"], step["targetValueOne"], step["targetValueTwo"] = item["target"]
        if group:
            step["childStepId"] = group
        return step


def _estimate_seconds(item: dict) -> float:
    if item["end"] is TIME:
        return item["value"]
    if item["end"] is LAP_BUTTON:
        return 0
    if item["target"] and item["target"][0] is PACE:
        return item["value"] / ((item["target"][1] + item["target"][2]) / 2)
    return item["value"] / 1000 * DEFAULT_PACE_S_PER_KM
