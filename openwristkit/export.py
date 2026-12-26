# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Techthropic
"""Turn a workout into files other programs read: GPX 1.1 (Strava, intervals.icu, Wanderer...), GeoJSON and SVG."""

import datetime as dt
import math
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

__all__ = ["has_route", "to_geojson", "to_gpx", "to_svg"]

GPX, TPX = "http://www.topografix.com/GPX/1/1", "http://www.garmin.com/xmlschemas/TrackPointExtension/v1"
XSI = "http://www.w3.org/2001/XMLSchema-instance"
SCHEMAS = (f"{GPX} http://www.topografix.com/GPX/1/1/gpx.xsd "
           f"{TPX} http://www.garmin.com/xmlschemas/TrackPointExtensionv1.xsd")
_ON_FOOT = {"outdoor_running", "treadmill", "walking", "indoor_walking", "hiking", "race_walking"}
_GPX_TYPE = {"outdoor_running": "running", "treadmill": "running", "outdoor_cycling": "cycling", "race_walking": "walking"}


def _iso(ms: int) -> str:
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _tracks(workout: dict) -> list[list[dict]]:
    """Points with a position, one list per stretch. Points recorded during a pause are left out."""
    tracks = ([p for p in s["points"] if "lat" in p] for s in workout["segments"] if not s["paused"])
    return [t for t in tracks if t]


def has_route(workout: dict) -> bool:
    return any(_tracks(workout))


def to_gpx(workout: dict) -> bytes:
    for prefix, uri in (("", GPX), ("gpxtpx", TPX), ("xsi", XSI)):
        ET.register_namespace(prefix, uri)
    root = ET.Element(f"{{{GPX}}}gpx", {"version": "1.1", "creator": "openwristkit", f"{{{XSI}}}schemaLocation": SCHEMAS})

    def add(parent, tag, text=None, ns=GPX):
        e = ET.SubElement(parent, f"{{{ns}}}{tag}")
        if text is not None:
            e.text = str(text)
        return e

    add(add(root, "metadata"), "time", workout["start"])
    trk = add(root, "trk")
    add(trk, "name", workout.get("name") or f"{workout['activity'].replace('_', ' ').capitalize()} {workout['start'][:10]}")
    add(trk, "type", _GPX_TYPE.get(workout["activity"], workout["activity"]))
    # Garmin writes the cadence of one leg for running and walking, and readers double it
    per_leg = 2 if workout["activity"] in _ON_FOOT else 1
    for track in _tracks(workout):
        seg = add(trk, "trkseg")
        for p in track:
            pt = ET.SubElement(seg, f"{{{GPX}}}trkpt", {"lat": f"{p['lat']:.7f}", "lon": f"{p['lon']:.7f}"})
            if "altitude_m" in p:
                add(pt, "ele", f"{p['altitude_m']:.1f}")
            add(pt, "time", _iso(p["t"]))
            hr, cadence = p.get("hr"), round(p.get("cadence_spm", 0) / per_leg)
            if hr or cadence > 0:
                ext = add(add(pt, "extensions"), "TrackPointExtension", ns=TPX)
                if hr:
                    add(ext, "hr", hr, TPX)
                if 0 < cadence <= 254:
                    add(ext, "cad", cadence, TPX)
    ET.indent(root, " ")
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def to_geojson(workout: dict, max_points: int = 0) -> dict:
    """The route as one MultiLineString. `max_points` thins it out, always keeping the ends of each stretch."""
    tracks = _tracks(workout)
    step = max(1, math.ceil(sum(map(len, tracks)) / max_points)) if max_points else 1
    lines = []
    for t in tracks:
        kept = t[::step] + ([t[-1]] if (len(t) - 1) % step else [])
        if len(kept) > 1:
            lines.append([[round(p["lon"], 6), round(p["lat"], 6)] for p in kept])
    return {"type": "Feature", "properties": {"start": workout["start"], "activity": workout["activity"]},
            "geometry": {"type": "MultiLineString", "coordinates": lines}}


_PALETTE = ["#d73027", "#fc8d59", "#fee08b", "#91cf60", "#1a9850"]  # slow to fast


def _colours(points: list[dict]):
    """A function that gives each pace its colour: a fifth of the points in each one."""
    paces = sorted(p["pace_s_km"] for p in points if p.get("pace_s_km"))

    def colour(pace: float | None) -> str:
        if not pace:
            return "#8b949e"
        return _PALETTE[min(4, int(sum(q > pace for q in paces) / len(paces) * 5))]

    return colour


def to_coloured_geojson(workout: dict, max_points: int = 300) -> dict:
    """The route in pieces coloured by pace, with the start and the finish. Styles follow simplestyle-spec."""
    tracks = _tracks(workout)
    points = [p for t in tracks for p in t]
    colour, step = _colours(points), max(1, math.ceil(len(points) / max_points))
    features = []

    def add(kind, coordinates, **style):
        features.append({"type": "Feature", "properties": style, "geometry": {"type": kind, "coordinates": coordinates}})

    def xy(p):
        return [round(p["lon"], 5), round(p["lat"], 5)]

    for t in tracks:
        run, last = [xy(t[0])], None
        for i in range(step, len(t) + step - 1, step):
            piece = [p["pace_s_km"] for p in t[i - step + 1:i + 1] if p.get("pace_s_km")]
            c = colour(sum(piece) / len(piece) if piece else None)
            if last and c != last:
                add("LineString", run, stroke=last)
                run = [run[-1]]
            run.append(xy(t[min(i, len(t) - 1)]))
            last = c
        if len(run) > 1:
            add("LineString", run, stroke=last)
    add("Point", xy(points[0]), **{"marker-icon": "mdi:flag-outline", "marker-color": "#3fb950"})
    add("Point", xy(points[-1]), **{"marker-icon": "mdi:flag-checkered", "marker-color": "#f85149"})
    return {"type": "FeatureCollection", "features": features}


def to_svg(workout: dict, width: int = 900, height: int = 560) -> str:
    """A drawing of the route, coloured by pace. No map tiles, so nothing about where you were leaves the computer."""
    tracks = _tracks(workout)
    pts = [p for t in tracks for p in t]
    if not pts:
        raise ValueError("this workout has no GPS")
    k = math.cos(math.radians(sum(p["lat"] for p in pts) / len(pts)))
    xs, ys = [p["lon"] * k for p in pts], [p["lat"] for p in pts]
    pad, foot = 40, 70
    scale = min((width - 2 * pad) / (max(xs) - min(xs) or 1e-9), (height - pad - foot) / (max(ys) - min(ys) or 1e-9))
    left = (width - (max(xs) - min(xs)) * scale) / 2
    top = pad + (height - pad - foot - (max(ys) - min(ys)) * scale) / 2

    def xy(p):
        return left + (p["lon"] * k - min(xs)) * scale, top + (max(ys) - p["lat"]) * scale

    colour = _colours(pts)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" font-family="sans-serif">',
           f'<rect width="{width}" height="{height}" rx="12" fill="#0d1117"/>',
           '<g fill="none" stroke-width="6" stroke-linecap="round" stroke-linejoin="round">']
    for t in tracks:
        run, last = [], None
        for a, b in zip(t, t[1:], strict=False):
            c = colour(b.get("pace_s_km"))
            if c != last:
                if run:
                    out.append(f'<polyline stroke="{last}" points="{" ".join(run)}"/>')
                run, last = ["%.1f,%.1f" % xy(a)], c
            run.append("%.1f,%.1f" % xy(b))
        if run:
            out.append(f'<polyline stroke="{last}" points="{" ".join(run)}"/>')
    out.append("</g>")
    for p, c in ((tracks[0][0], "#3fb950"), (tracks[-1][-1], "#f85149")):
        out.append('<circle cx="%.1f" cy="%.1f" r="8" fill="%s" stroke="#fff" stroke-width="2"/>' % (*xy(p), c))
    s = workout["summary"]
    facts = [workout["start"][:10], workout["activity"].replace("_", " ")]
    if s["distance_m"]:
        facts.append(f"{s['distance_m'] / 1000:.2f} km")
    if s["duration_s"]:
        facts.append(f"{s['duration_s'] // 60}:{s['duration_s'] % 60:02d} min")
    if s["hr_avg"]:
        facts.append(f"{s['hr_avg']} bpm")
    out.append(f'<text x="{pad}" y="{height - 26}" font-size="20" fill="#e6edf3">{escape("  ·  ".join(facts))}</text>')
    x = width - pad - 5 * 26
    out.append(f'<text x="{x - 10}" y="{height - 26}" font-size="15" fill="#8b949e" text-anchor="end">slow</text>')
    out += [f'<rect x="{x + i * 26}" y="{height - 39}" width="26" height="14" fill="{c}"/>' for i, c in enumerate(_PALETTE)]
    out.append(f'<text x="{width - pad + 8}" y="{height - 26}" font-size="15" fill="#8b949e">fast</text></svg>')
    return "\n".join(out)
