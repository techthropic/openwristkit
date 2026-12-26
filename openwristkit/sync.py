# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Techthropic
"""Download new workouts, keeping them on the watch.

    <data>/state.json                              how far it got
    <data>/workouts/<start in UTC>/summary.bin     exactly what the watch sent
                                  /detail.bin
                                  /workout.json    decoded (docs/workout-format.md)
                                  /route.gpx       if there was GPS
"""

import datetime as dt
import json
import logging
import os
import subprocess
import sys
from pathlib import Path

from .client import Watch
from .config import Config, ConfigError
from .export import has_route, to_gpx
from .fetch import DETAIL, SUMMARY, Fetch
from .workout import build_workout

__all__ = ["decode_folder", "run_hooks", "sync"]

log = logging.getLogger(__name__)


def write(path: Path, content: bytes | str) -> None:
    tmp = path.with_name(path.name + ".partial")
    tmp.write_bytes(content if isinstance(content, bytes) else content.encode())
    tmp.replace(path)


def read_state(path: Path, first_days: int) -> dict:
    try:
        state = json.loads(path.read_text())
    except FileNotFoundError:
        state = {}
    state.setdefault("since", (dt.datetime.now().astimezone() - dt.timedelta(days=first_days)).isoformat())
    state.setdefault("pending_hooks", [])
    state.setdefault("missing_detail", {})  # folder: times asked
    return state


def folder_start(folder: Path) -> dt.datetime:
    try:
        return dt.datetime.strptime(folder.resolve().name, "%Y-%m-%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc)
    except ValueError:
        raise ConfigError(f"{folder} is not a workout folder: its name must be the start, like 2026-01-10T120000Z") from None


def decode_folder(folder: Path) -> dict:
    """(Re)build workout.json and route.gpx from the raw files."""
    detail = folder / "detail.bin"
    w = build_workout(folder_start(folder), (folder / "summary.bin").read_bytes(),
                      detail.read_bytes() if detail.exists() else None)
    write(folder / "workout.json", json.dumps(w, ensure_ascii=False))
    if has_route(w):
        write(folder / "route.gpx", to_gpx(w))
    return w


async def get_detail(fetch: Fetch, start: dt.datetime, folder: Path) -> bool:
    """Save the detail of the workout that began at `start`. False if the watch did not give it."""
    detail = await fetch.get(DETAIL, start, timeout=600)
    if detail is None:
        return False
    # The watch answers with the next detail it has, which could be the one of a later workout
    if abs(detail[0] - start) > dt.timedelta(minutes=2):
        log.warning("%s: the watch sent the detail of %s instead; not used", folder.name, detail[0].isoformat())
        return False
    write(folder / "detail.bin", detail[1])
    return True


async def retry_details(fetch: Fetch, data: Path, state: dict, save) -> None:
    for name, times in list(state["missing_detail"].items()):
        folder = data / "workouts" / name
        found = folder.exists() and await get_detail(fetch, folder_start(folder), folder)
        if found or times >= 5 or not folder.exists():
            del state["missing_detail"][name]
        else:
            state["missing_detail"][name] = times + 1
        if found:
            try:
                decode_folder(folder)
            except Exception:  # noqa: BLE001
                log.exception("%s was saved but could not be decoded; please report it", name)
            if name not in state["pending_hooks"]:
                state["pending_hooks"].append(name)
        save()


async def download(watch: Watch, data: Path, state: dict, save, since: dt.datetime | None = None) -> list[Path]:
    fetch, new = Fetch(watch), []
    await fetch.prepare()
    await retry_details(fetch, data, state, save)
    position = since or dt.datetime.fromisoformat(state["since"])
    for _ in range(100):
        item = await fetch.get(SUMMARY, position)
        if item is None:
            break
        start, summary = item
        folder = data / "workouts" / start.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H%M%SZ")
        known = (folder / "summary.bin").exists()
        folder.mkdir(parents=True, exist_ok=True)
        if not await get_detail(fetch, start, folder) and not (folder / "detail.bin").exists():
            log.warning("%s: no detail; it will be asked for again", folder.name)
            state["missing_detail"].setdefault(folder.name, 0)
        write(folder / "summary.bin", summary)
        # The raw files are safe from here on: a decoding problem must not stop the download
        duration = 0
        try:
            w = decode_folder(folder)
            duration = w["summary"]["duration_s"] or 0
            log.info("%s  %s, %d min%s", w["start"], w["activity"], duration // 60, ", with route" if has_route(w) else "")
        except Exception:  # noqa: BLE001
            log.exception("%s was saved but could not be decoded; please report it", folder.name)
        end = start + dt.timedelta(seconds=duration)
        # Requests have minute precision: without this step a short workout comes back forever
        position = max(end, start + dt.timedelta(minutes=1))
        if not known:
            new.append(folder)
            state["pending_hooks"].append(folder.name)
        if position > dt.datetime.fromisoformat(state["since"]):
            state["since"] = position.isoformat()
        save()
    return new


def run_hooks(cfg: Config, state: dict, save) -> int:
    """Run `sync.on_workout` once per new workout, with its folder as the last argument. A command that fails is
    tried again on the next sync. Returns how many are still pending."""
    if not cfg.on_workout:
        state["pending_hooks"] = []
        save()
        return 0
    for name in list(state["pending_hooks"]):
        try:
            run_hook(cfg, cfg.data / "workouts" / name)
        except (OSError, subprocess.SubprocessError) as e:
            log.warning("on_workout failed for %s and will be tried again: %s", name, e)
            continue
        state["pending_hooks"].remove(name)
        save()
    return len(state["pending_hooks"])


def run_hook(cfg: Config, folder: Path) -> None:
    # "python3" in the command is the Python openwristkit is installed in, so a hook can import it
    env = {**os.environ, "PATH": os.pathsep.join([str(Path(sys.executable).parent), os.environ.get("PATH", os.defpath)])}
    subprocess.run([*cfg.on_workout, str(folder)], check=True, timeout=300, env=env)


def send_again(cfg: Config, folder: Path | None = None) -> Path:
    """Run `sync.on_workout` for one downloaded workout, the last one if none is given."""
    if not cfg.on_workout:
        raise ConfigError("there is no on_workout in config.toml")
    if folder is None:
        done = sorted((cfg.data / "workouts").glob("*/summary.bin"))
        if not done:
            raise ConfigError("there are no workouts yet: run `owk sync` first")
        folder = done[-1].parent
    folder = folder.resolve()
    decode_folder(folder)
    try:
        run_hook(cfg, folder)
    except (OSError, subprocess.SubprocessError) as e:
        raise ConfigError(f"on_workout failed: {e}") from None
    return folder


async def sync(cfg: Config, since: dt.datetime | None = None) -> list[Path]:
    path = cfg.data / "state.json"
    (cfg.data / "workouts").mkdir(parents=True, exist_ok=True)
    cfg.data.chmod(0o700)  # heart rate and places
    state = read_state(path, cfg.first_days)

    def save():
        write(path, json.dumps(state, indent=1))

    try:
        async with cfg.watch() as watch:
            return await download(watch, cfg.data, state, save, since)
    finally:
        run_hooks(cfg, state, save)  # with the watch already released, and also if it was out of range
