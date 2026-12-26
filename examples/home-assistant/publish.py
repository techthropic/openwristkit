#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Techthropic
"""Send one workout to Home Assistant over MQTT discovery. No YAML: the device appears by itself.

As a hook, in config.toml:   on_workout = ["python3", "/path/to/examples/home-assistant/publish.py"]
To send the last one again:  owk send
Needs paho-mqtt (`pip install '.[mqtt]'`) and these variables, or a file with them named mqtt.env next to this script:
    MQTT_HOST, MQTT_PORT (1883), MQTT_USER, MQTT_PASSWORD, MQTT_TLS (1 to encrypt), DEVICE_NAME (Watch)
    Another DEVICE_NAME changes the names of the sensors, and the dashboards expect sensor.watch_...
    ROUTE=1 also sends where you were. Leave it out if other people can read your broker or your Home Assistant.
"""

import json
import os
import sys
from pathlib import Path

import paho.mqtt.client as mqtt

from openwristkit.export import has_route, to_coloured_geojson

ID = "openwristkit_watch"
SENSORS = [  # key, name, unit, device class, icon
    ("activity", "Last workout", None, None, "mdi:run"),
    ("start", "Last workout start", None, "timestamp", None),
    ("duration_min", "Duration", "min", "duration", None),
    ("distance_km", "Distance", "km", "distance", None),
    ("pace", "Pace", None, None, "mdi:speedometer"),
    ("hr_avg", "Average heart rate", "bpm", None, "mdi:heart-pulse"),
    ("hr_max", "Maximum heart rate", "bpm", None, "mdi:heart-flash"),
    ("calories_kcal", "Calories", "kcal", None, "mdi:fire"),
    ("elevation_gain_m", "Elevation gain", "m", None, "mdi:elevation-rise"),
    ("steps", "Steps", None, None, "mdi:shoe-print"),
    ("training_effect_aerobic", "Aerobic effect", None, None, "mdi:chart-bell-curve"),
    ("training_effect_anaerobic", "Anaerobic effect", None, None, "mdi:chart-bell-curve-cumulative"),
    ("vo2max", "VO2max", None, None, "mdi:lungs"),
    ("training_load", "Training load", None, None, "mdi:weight-lifter"),
    ("rpe", "Effort (1-10)", None, None, "mdi:gauge"),
]


def settings() -> dict:
    env = dict(os.environ)
    file = Path(__file__).with_name("mqtt.env")
    if file.exists():
        for line in file.read_text().splitlines():
            key, eq, value = line.partition("=")
            if eq and not line.lstrip().startswith("#"):
                env.setdefault(key.strip(), value.strip().strip("\"'"))
    return env


def discovery(name: str, route: bool) -> dict:
    parts = {}
    for key, label, unit, device_class, icon in SENSORS:
        part = {"p": "sensor", "name": label, "unique_id": f"{ID}_{key}", "state_topic": f"{ID}/workout",
                "value_template": f"{{{{ value_json.{key} }}}}"}
        part |= {k: v for k, v in (("unit_of_measurement", unit), ("device_class", device_class), ("icon", icon)) if v}
        parts[key] = part
    for key, label, icon in (("laps", "Laps", "mdi:flag-triangle"), ("zones", "Heart rate zones", "mdi:heart-cog")):
        parts[key] = {"p": "sensor", "name": label, "unique_id": f"{ID}_{key}", "icon": icon, "state_topic": f"{ID}/{key}",
                      "value_template": "{{ value_json.state }}", "json_attributes_topic": f"{ID}/{key}"}
    parts["route"] = {"p": "sensor", "name": "Last route", "unique_id": f"{ID}_route", "icon": "mdi:map-marker-path",
                      "state_topic": f"{ID}/route", "value_template": "{{ value_json.start }}",
                      "json_attributes_topic": f"{ID}/route"} if route else {"p": "sensor"}  # only "p" removes it
    return {"dev": {"ids": [ID], "name": name}, "o": {"name": "openwristkit"}, "cmps": parts}


def clock(seconds: float | None) -> str | None:
    return None if not seconds else f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


def values(w: dict) -> dict:
    s = w["summary"]
    pace = clock(s["pace_avg_s_km"])
    return {**s, "activity": w["activity"].replace("_", " "), "start": w["start"], "rpe": w["rpe"],
            "duration_min": s["duration_s"] and round(s["duration_s"] / 60, 2),
            "distance_km": s["distance_m"] and round(s["distance_m"] / 1000, 2),
            "pace": pace and f"{pace} /km"}


def laps(w: dict) -> dict:
    moved = w["summary"]["distance_m"]  # without it, as in strength, the distance of a lap means nothing
    rows = [{"n": x["number"], "what": (x.get("block") or "").replace("_", " "), "time": clock(x["duration_ms"] / 1000),
             "km": round(x["distance_m"] / 1000, 2) if moved and x["distance_m"] else None,
             "pace": clock(x["pace_s_km"]) if moved and x["distance_m"] else None, "hr": x["hr"] or None} for x in w["laps"]]
    return {"state": len(rows), "rows": rows[:100]}


def zones(w: dict) -> dict:
    """The state is the zone with the most time. `seconds` and `from_bpm` go from zone 1 to 5."""
    z = w.get("hr_zones") or {}
    seconds = (z.get("seconds") or [])[1:6]
    return {"state": seconds.index(max(seconds)) + 1 if any(seconds) else None, "seconds": seconds,
            "from_bpm": (z.get("limits") or [])[:5]}


def route_message(w: dict) -> dict:
    nothing = {"start": None, "route": None}  # so the map of the previous workout does not stay
    if not has_route(w):
        return nothing
    for points in (300, 200, 120, 60):
        shape = to_coloured_geojson(w, points)
        if len(json.dumps(shape)) < 14_000:  # Home Assistant's recorder accepts 16 KB of attributes
            break
    spots = [p for f in shape["features"] if f["geometry"]["type"] == "LineString" for p in f["geometry"]["coordinates"]]
    if not spots:
        return nothing
    lons, lats = zip(*spots, strict=True)
    return {"start": w["start"], "route": shape, "latitude": (min(lats) + max(lats)) / 2,  # a map needs the entity somewhere
            "longitude": (min(lons) + max(lons)) / 2}


def main() -> None:
    folder = Path(sys.argv[1]).resolve()
    w = json.loads((folder / "workout.json").read_text())
    if any(f.name > folder.name and (f / "workout.json").exists() for f in folder.parent.iterdir()):
        return  # not the last workout: a retry, or the first sync
    env = settings()
    if not env.get("MQTT_HOST"):
        sys.exit("set MQTT_HOST")
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    if env.get("MQTT_USER"):
        c.username_pw_set(env["MQTT_USER"], env.get("MQTT_PASSWORD"))
    if env.get("MQTT_TLS") == "1":
        c.tls_set()
    route = env.get("ROUTE") == "1"
    outgoing = [(f"homeassistant/device/{ID}/config", discovery(env.get("DEVICE_NAME", "Watch"), route)),
                (f"{ID}/workout", values(w)), (f"{ID}/laps", laps(w)), (f"{ID}/zones", zones(w))]
    # None is empty and retained: the broker forgets a route sent before
    outgoing.append((f"{ID}/route", route_message(w) if route else None))
    c.connect(env["MQTT_HOST"], int(env.get("MQTT_PORT", 1883)), 30)
    c.loop_start()
    try:
        for topic, payload in outgoing:
            # retained, so the values are still there when Home Assistant restarts
            c.publish(topic, payload and json.dumps(payload), qos=1, retain=True).wait_for_publish(15)
            # wait_for_publish does not raise on a timeout or a rejected login
        if not c.is_connected():
            sys.exit("the broker did not accept the connection: check the user and password")
    finally:
        c.disconnect()
        c.loop_stop()


if __name__ == "__main__":
    main()
