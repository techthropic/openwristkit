#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Techthropic
"""Upload one workout with GPS to your own Endurain. As a hook: on_workout = ["python3", "/path/to/endurain.py"]

Needs ENDURAIN_URL (like https://endurain.example.org) and ENDURAIN_API_KEY, from your user settings.
"""

import os
import sys
import urllib.request
from pathlib import Path

from intervals_icu import multipart


def main() -> None:
    folder = Path(sys.argv[1])
    gpx = folder / "route.gpx"
    if not gpx.exists():
        return
    body, kind = multipart(f"{folder.name}.gpx", gpx.read_bytes())
    request = urllib.request.Request(os.environ["ENDURAIN_URL"].rstrip("/") + "/api/v1/activities/upload", body,
                                     {"Content-Type": kind, "X-API-Key": os.environ["ENDURAIN_API_KEY"]})
    with urllib.request.urlopen(request, timeout=60) as r:
        print("Endurain:", r.status)


if __name__ == "__main__":
    main()
