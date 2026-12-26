# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Techthropic
"""Workout templates (strength, running, intervals) written as a small JSON file. Format: docs/templates.md."""

import json
import time

__all__ = ["build_template", "file_name", "serialize", "template_url"]

CUSTOM_NAME = 19999  # exercise id that shows the name exactly as written
STEP = {"warmup": 0, "training": 1, "rest": 2, "recover": 3, "cooldown": 4}
END = {"meters": 0, "seconds": 1, "kcal": 2, "hr_below": 3, "hr_above": 4, "button": 8, "reps": 10}
ALERT = {"pace": 1, "cadence": 2, "hr": 3}
WEIGHT = {"kg": 1, "lb": 2, "rm": 3}
SPORTS = {"running": 1, "jump_rope": 21, "indoor_fitness": 24, "core": 50, "strength": 52}
# Zepp numbers the muscles in left/right pairs. Only the ones seen in templates the app sent; numbers work too.
MUSCLES = {
    "shoulders": (3, 4, 38, 39), "chest": (5, 6), "biceps": (10, 11), "quads": (14, 15), "lats": (19, 20),
    "triceps": (22, 23), "calves": (30, 31), "traps": (34, 35),
}


def _pick(table: dict, name, what: str):
    if name not in table:
        raise ValueError(f"unknown {what} {name!r}; use one of: {', '.join(table)}")
    return table[name]


def _muscles(names: list) -> list[int]:
    return list(dict.fromkeys(n for m in names for n in ((m,) if isinstance(m, int) else _pick(MUSCLES, m, "muscle"))))


def _weight(step: dict) -> str:
    w = step.get("weight")
    if w is None:
        return "0-5" if step["type"] == "training" else "0-0"  # 5 = body weight
    return f"{round(float(w['value']) * 10)}-{_pick(WEIGHT, w['unit'], 'weight unit')}"


def _interval(index: int, step: dict, group: int, loops: int) -> dict:
    ends = [k for k in END if k in step]
    if len(ends) != 1:
        raise ValueError(f"step {index + 1} must say how it ends with exactly one of: {', '.join(END)}")
    alert = step.get("alert")
    exercise = step.get("exercise", "")
    exercise_id = step.get("exercise_id", CUSTOM_NAME if exercise else 0)
    # Same keys, in the same order, as the Zepp app
    return {"index": index, "trainingType": _pick(STEP, step.get("type"), "step type"), "intervalType": END[ends[0]],
            "intervalVal": 0 if ends[0] == "button" else int(step[ends[0]]),
            "remindType": _pick(ALERT, alert["type"], "alert") if alert else 0,
            "remindUpThreshold": int(alert["max"]) if alert else 0,
            "remindDownThreshold": int(alert["min"]) if alert else 0,
            "groupId": group, "loopTimes": loops, "lengthUnit": 0, "intervalDesc": step.get("note", ""),
            "strengthWeight": _weight(step), "actionType": int(exercise_id), "actionName": exercise,
            "selfWeightType": 0, "mainPositions": _muscles(step.get("muscles", [])),
            "subPositions": _muscles(step.get("secondary_muscles", [])), "remindDefault": 0, "intervalGuide": ""}


def build_template(spec: dict, template_id: str | None = None) -> dict:
    """`template_id` replaces the template that has it. Without one, a new template is added."""
    if not isinstance(spec, dict) or not spec.get("name") or not isinstance(spec.get("blocks"), list):
        raise ValueError("a template needs a name and a list of blocks")
    blocks = spec["blocks"]
    steps = [(s, g, int(b.get("loops", 1))) for g, b in enumerate(blocks) for s in b.get("steps", [])]
    if not steps:
        raise ValueError("the template has no steps")
    sport = spec.get("sport", "strength")
    return {"sportType": sport if isinstance(sport, int) else _pick(SPORTS, sport, "sport"),
            "templateId": template_id or str(time.time_ns() // 1000), "templateName": spec["name"],
            "intervals": [_interval(i, s, g, n) for i, (s, g, n) in enumerate(steps)],
            "subTrainingTypeId": None, "duration": None, "round": None, "restingTime": None, "workoutId": "",
            "totalTime": 0, "totalDistance": 0, "totalDistanceDouble": 0.0, "description": "", "workoutSource": "",
            "courseDifficulty": ""}


def serialize(template: dict) -> bytes:
    return json.dumps(template, ensure_ascii=False, separators=(",", ":")).encode()


def file_name(template: dict) -> str:
    return f"training_{template['sportType']}_{template['templateId']}_{template['templateName']}.json"


def template_url(account_id: str) -> str:
    if not account_id.isdigit():
        raise ValueError("templates need the numeric id of your Zepp account (Zepp > Profile), as watch.zepp_user_id")
    return f"sport://file_transfer?appId={account_id}&params={{}}"
