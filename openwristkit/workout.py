# SPDX-License-Identifier: AGPL-3.0-or-later
# Units and activity codes from ZeppOsActivitySummaryParser.java and ZeppOsActivityType.java
# in Gadgetbridge (commit ed37d5f).
# Copyright (C) 2022-2025 José Rebelo, Reiner Herrmann
# Copyright (C) 2026 Techthropic
"""One workout as plain JSON: summary and detail joined, SI-like units, names in the keys.

What the watch does not report is null, never 0. Format: docs/workout-format.md.
"""

import datetime as dt

from .detail import parse_detail
from .protobuf import parse_summary

__all__ = ["ACTIVITIES", "build_workout"]

SCHEMA = 1
ACTIVITIES = {1: "outdoor_running", 2: "treadmill", 3: "walking", 4: "outdoor_cycling", 5: "free_training",
    6: "pool_swim", 7: "swimming_openwater", 8: "indoor_cycling", 9: "elliptical_trainer",
    10: "outdoor_cycling", 15: "hiking", 17: "tennis", 21: "jump_roping", 23: "rowing", 24: "indoor_fitness",
    40: "indoor_walking", 41: "curling", 44: "ice_skating", 45: "indoor_ice_skating", 48: "bmx", 49: "hiit",
    50: "core_training", 51: "aerobic_combo", 52: "strength_training", 53: "stretching", 54: "stair_climber",
    55: "flexibility", 57: "stepper", 59: "gymnastics", 60: "yoga", 61: "pilates", 64: "fishing",
    65: "sailing", 66: "rowing", 67: "skateboarding", 69: "roller_skating", 70: "rock_climbing", 71: "ballet",
    72: "belly_dance", 73: "square_dance", 74: "street_dance", 75: "ballroom_dance", 76: "dance", 77: "zumba",
    78: "cricket", 79: "baseball", 80: "bowling", 81: "squash", 85: "basketball", 86: "softball",
    87: "gateball", 88: "volleyball", 89: "table_tennis", 91: "handball", 92: "badminton", 93: "archery",
    94: "horse_riding", 95: "kendo", 96: "karate", 97: "boxing", 98: "judo", 99: "wrestling", 100: "tai_chi",
    101: "muay_thai", 102: "taekwondo", 103: "martial_arts", 104: "kickboxing", 109: "aerobics",
    111: "mass_gymnastics", 112: "latin_dance", 113: "jazz_dance", 114: "cardio_combat", 115: "hula_hoop",
    116: "frisbee", 117: "darts", 118: "kite_flying", 119: "tug_of_war", 122: "beach_volleyball",
    129: "parkour", 130: "cross_training", 131: "race_walking", 132: "driving", 138: "dragon_boat",
    140: "kayaking", 143: "spinning", 144: "air_walker", 145: "wall_ball", 146: "folk_dance", 147: "jujitsu",
    148: "fencing", 149: "horizontal_bar", 150: "parallel_bars", 151: "billiards", 152: "sepak_takraw",
    153: "dodgeball", 154: "water_polo", 155: "finswimming", 156: "artistic_swimming", 157: "snorkeling",
    158: "ice_hockey", 159: "swing", 160: "shuffleboard", 161: "table_football", 162: "shuttlecock",
    163: "somatosensory_game", 164: "futsal", 165: "hip_hop", 166: "pole_dance", 167: "battle_rope",
    168: "breaking", 169: "hacky_sack", 170: "bocce", 171: "jai_alai", 172: "flowriding", 173: "chess",
    174: "checkers", 175: "weiqi", 176: "bridge", 177: "board_game", 184: "bouldering", 185: "modern_dance",
    188: "floorball", 189: "esports", 191: "soccer", 206: "e_bike"}
# Sports where the watch still fills in distance or pace, and the numbers mean nothing
_NO_DISTANCE = {"strength_training", "core_training", "hiit", "free_training", "muay_thai", "kickboxing",
                "martial_arts", "boxing"}


def _get(d: dict, *path):
    for k in path:
        d = d.get(k) if isinstance(d, dict) else None
    return d if isinstance(d, (int, float)) and not isinstance(d, bool) else None


def _scaled(v, factor: float = 1, digits: int = 0, zero_ok: bool = False):
    if v is None or v < 0 or (v == 0 and not zero_ok):
        return None
    x = round(v * factor, digits)
    return int(x) if digits == 0 else x


def build_workout(start: dt.datetime, summary: bytes, detail: bytes | None) -> dict:
    s = parse_summary(summary)
    d = parse_detail(detail) if detail else {}
    code = _get(s, "type", "type")
    activity = ACTIVITIES.get(code, "unknown")
    moves = activity not in _NO_DISTANCE
    zones = s.get("heartRateZones") if isinstance(s.get("heartRateZones"), dict) else {}
    rpe = _get(s, "trainingEffect", "manualRPE")
    location = s.get("location") if isinstance(s.get("location"), dict) else {}
    return {
        "schema": SCHEMA,
        "start": start.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "activity": activity,
        "activity_code": code,
        "name": (location.get("name") or "").strip() or None,  # of the template, if one was used
        "rpe": rpe if rpe is not None and 1 <= rpe <= 10 else None,  # effort the person gave, 1 to 10
        "external_hr_sensor": "externalSensor" in s,
        "summary": {
            "duration_s": _scaled(_get(s, "time", "totalDuration")),
            "distance_m": _scaled(_get(s, "distance", "distance"), 1, 1) if moves else None,
            "calories_kcal": _scaled(_get(s, "calories", "calories")),
            "hr_avg": _scaled(_get(s, "heartRate", "avg")),
            "hr_max": _scaled(_get(s, "heartRate", "max")),
            "hr_min": _scaled(_get(s, "heartRate", "min")),
            "pace_avg_s_km": _scaled(_get(s, "pace", "avg"), 1000) if moves else None,
            "pace_best_s_km": _scaled(_get(s, "pace", "best"), 1000) if moves else None,
            "steps": _scaled(_get(s, "steps", "steps")),
            "cadence_avg_spm": _scaled(_get(s, "steps", "avgCadence"), 60),
            "cadence_max_spm": _scaled(_get(s, "steps", "maxCadence"), 60),
            "stride_cm": _scaled(_get(s, "steps", "avgStride")),
            "elevation_gain_m": _scaled(_get(s, "altitude", "elevationGain"), 1 / 100, 1, zero_ok=True),
            "elevation_loss_m": _scaled(_get(s, "altitude", "elevationLoss"), 1 / 100, 1, zero_ok=True),
            "altitude_avg_m": _scaled(_get(s, "altitude", "avgAltitude"), 1 / 200, 1),
            "altitude_max_m": _scaled(_get(s, "altitude", "maxAltitude"), 1 / 200, 1),
            "altitude_min_m": _scaled(_get(s, "altitude", "minAltitude"), 1 / 200, 1),
            "training_effect_aerobic": _scaled(_get(s, "trainingEffect", "aerobicTrainingEffect"), 1, 1),
            "training_effect_anaerobic": _scaled(_get(s, "trainingEffect", "anaerobicTrainingEffect"), 1, 1),
            "training_load": _scaled(_get(s, "trainingEffect", "currentWorkoutLoad")),
            "vo2max": _scaled(_get(s, "trainingEffect", "maximumOxygenUptake")),
        },
        # seconds[0] is the time below zone 1; the rest are zones 1 to 5. limits are the borders, in bpm
        "hr_zones": {"limits": zones.get("zoneMax") or [], "seconds": zones.get("zoneTime") or []},
        "segments": d.get("segments", []),
        "events": d.get("events", []),
        "laps": d.get("laps", []),
        "strength_sets": d.get("strength_sets", []),
        "unknown": {"detail": d.get("unknown", {}), "samples": d.get("unknown_samples", {})},
    }
