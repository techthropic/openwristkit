# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Techthropic
"""Get the auth key of YOUR watch, using the session your own Zepp app already has open.

Zepp for Android writes its requests to the system log, session token included. This reads the token from a log you
saved with adb and asks Zepp for the list of devices of that account, as the app does. It never asks for a password.
"""

import json
import re
import secrets
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

__all__ = ["find_token", "get_key"]

APP = "151983_10.9-play"


def find_token(log: Path) -> str:
    """The last session token in a saved log. Treat it, and the log, like a password."""
    files = sorted(log.glob("*.txt")) if log.is_dir() else [log]
    tokens = [t for f in files for t in re.findall(r'-H "apptoken: ([^"\s]+)"', f.read_text(errors="replace"))]
    if not tokens:
        raise RuntimeError("no Zepp session in that log: open Zepp, pull down to sync, and save the log again")
    return tokens[-1]


def servers(region: str) -> list[str]:
    if region and not re.fullmatch(r"[a-z]{2}\d?", region):
        raise ValueError("a region looks like us2 or de2")
    return [f"api-mifit-{r}.zepp.com" if r else "api-mifit.zepp.com" for r in ([region] if region else ["", "us2", "us3", "de2"])]


def _devices(server: str, user_id: str, token: str) -> list[dict]:
    query = urllib.parse.urlencode([
        ("r", str(uuid.uuid4())), ("userid", user_id), ("appid", str(secrets.randbits(64))), ("channel", "play"),
        ("country", "US"), ("device", "android_32"), ("device_type", "android_phone"), ("enableMultiDevice", "true"),
        ("enableMultiDeviceOnMultiType", "true"), ("lang", "en_US"), ("v", "2.0"), ("cv", APP)])
    request = urllib.request.Request(f"https://{server}/users/{user_id}/devices?{query}", headers={
        "apptoken": token, "appplatform": "android_phone", "appname": "com.huami.midong", "v": "2.0",
        "x-request-id": str(uuid.uuid4()), "channel": "play", "cv": APP, "lang": "en_US",
        "user-agent": "Zepp/10.9 (Android)"})
    with urllib.request.urlopen(request, timeout=20) as r:
        return json.load(r).get("items", [])


def get_key(log: Path, user_id: str, mac: str, region: str = "") -> str:
    """The key as 0x + 32 hex digits. Never prints the token, the key or the account."""
    if not user_id.isdigit():
        raise ValueError("the user id is the number shown in Zepp > Profile")
    token, problems = find_token(log), []
    for server in servers(region):
        try:
            devices = _devices(server, user_id, token)
        except urllib.error.HTTPError as e:
            problems.append(f"{server} answered {e.code}")
            continue
        except OSError as e:
            problems.append(f"{server}: {type(e).__name__}")
            continue
        for d in devices:
            if str(d.get("macAddress", "")).upper() != mac.upper():
                continue
            info = d.get("additionalInfo") or {}
            key = str((json.loads(info) if isinstance(info, str) else info).get("auth_key", "")).removeprefix("0x")
            if re.fullmatch(r"[0-9a-fA-F]{32}", key):
                return "0x" + key.lower()
            problems.append(f"{server} lists the watch, without a usable key")
            break
        else:
            problems.append(f"{server} answered, but that watch is not among its {len(devices)} devices")
    raise RuntimeError("; ".join(problems) + ". An old session answers 401: sync in Zepp and save the log again. "
                       "If the account lives in another region, try --region")
