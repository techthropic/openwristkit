#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Techthropic
"""Upload one workout with GPS to intervals.icu. As a hook: on_workout = ["python3", "/path/to/intervals_icu.py"]

Needs INTERVALS_API_KEY (intervals.icu > Settings > Developer). It sends the route, heart rate and times to that service.
"""

import base64
import os
import sys
import urllib.request
import uuid
from pathlib import Path


def multipart(name: str, content: bytes) -> tuple[bytes, str]:
    mark = uuid.uuid4().hex
    head = f'--{mark}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\nContent-Type: application/gpx+xml\r\n\r\n'
    return head.encode() + content + f"\r\n--{mark}--\r\n".encode(), f"multipart/form-data; boundary={mark}"


def main() -> None:
    folder = Path(sys.argv[1])
    gpx = folder / "route.gpx"
    if not gpx.exists():
        return  # a workout without GPS: nothing to send, and not a failure
    body, kind = multipart(f"{folder.name}.gpx", gpx.read_bytes())
    login = base64.b64encode(f"API_KEY:{os.environ['INTERVALS_API_KEY']}".encode()).decode()
    # Athlete 0 is the owner of the key
    request = urllib.request.Request("https://intervals.icu/api/v1/athlete/0/activities", body,
                                     {"Content-Type": kind, "Authorization": f"Basic {login}"})
    with urllib.request.urlopen(request, timeout=60) as r:
        print("intervals.icu:", r.status)


if __name__ == "__main__":
    main()
