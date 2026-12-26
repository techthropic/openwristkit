# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Techthropic
"""Podcast episodes for the Podcast app of the watch, and a bridge from Audiobookshelf.

The app wants Opus in Ogg. ffmpeg converts, with the settings Zepp uses for "High Compression (Best for Voice)":
mono, 48 kHz, about 24 kbps.
"""

import asyncio
import datetime as dt
import json
import logging
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

from bleak.exc import BleakError

from . import apps
from .client import WatchUnavailable
from .config import Config, ConfigError, read_secret
from .library import Library
from .sync import write
from .transfer import APP_PODCAST, podcast_url, send_file

__all__ = ["Audiobookshelf", "bridge", "convert", "delete_waiting", "delete_when_open", "upload_episode"]

log = logging.getLogger(__name__)

DEFAULTS = {"library": "", "podcasts": [], "per_podcast": 2, "listener": "", "max_per_run": 12, "kbps": 24,
            "min_free_mb": 500}


def _run(*command: str) -> bytes:
    try:
        return subprocess.run(command, check=True, capture_output=True).stdout
    except FileNotFoundError:
        raise RuntimeError(f"{command[0]} is not installed (it comes with ffmpeg)") from None
    except subprocess.CalledProcessError as e:
        raise RuntimeError(f"{command[0]} failed: {e.stderr.decode(errors='replace').strip()[-300:]}") from None


def convert(audio: Path, title: str, author: str, podcast: str, kbps: int = 24) -> bytes:
    return _run("ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(audio), "-vn", "-map_metadata", "-1", "-ac", "1",
                "-ar", "48000", "-c:a", "libopus", "-b:a", f"{kbps}k", "-vbr", "constrained", "-metadata", f"title={title}",
                "-metadata", f"artist={author}", "-metadata", f"album={podcast}", "-metadata", "genre=Podcast", "-f", "ogg",
                "pipe:1")


def duration(audio: Path) -> int:
    out = _run("ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(audio))
    return round(float(json.loads(out)["format"]["duration"]))


def zepp_date(when: dt.datetime | None = None) -> str:
    return (when or dt.datetime.now(dt.UTC)).astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")


async def upload_episode(cfg: Config, opus: bytes, url: str, progress=None) -> None:
    if not opus.startswith(b"OggS"):
        raise ValueError("the Podcast app takes Opus in Ogg")
    await send_file(cfg.watch, url, f"download-{int(time.time() * 1000)}_converted.opus", opus, progress)


# --- Deleting -----------------------------------------------------------------------------------------------------

async def _delete(watch, guids: list[str], port: int) -> int:
    """Returns the bytes freed. The watch does not confirm each episode."""
    library = Library(watch)
    before = (await library.storage())[0]
    for n, guid in enumerate(guids):
        await watch.send(apps.EP_APPS, apps.podcast_delete(guid, n, port))
        await asyncio.sleep(1)
    for wait in (5, 15, 30):  # while it deletes, the watch does not answer
        await asyncio.sleep(wait)
        try:
            return (await library.storage())[0] - before
        except TimeoutError:
            continue
    raise TimeoutError("the watch did not answer after deleting; look at the list on the watch")


async def delete_when_open(watch, choose, timeout: float) -> tuple[list[str], int] | None:
    """Wait until the person opens the Podcast app, then delete the guids `choose()` returns.
    None if the app was not opened in time."""
    await apps.subscribe(watch)
    end = time.monotonic() + timeout
    while (left := end - time.monotonic()) > 0:
        try:
            m = apps.AppMessage.parse(await watch.receive(apps.EP_APPS, left))
        except TimeoutError:
            return None
        if m and m.app == APP_PODCAST and m.kind == apps.OPEN:
            await watch.send(apps.EP_APPS, apps.open_reply(m))
            guids = await asyncio.to_thread(choose)
            return guids, (await _delete(watch, guids, m.watch_port) if guids else 0)
    return None


async def delete_waiting(cfg: Config, guids: list[str], wait: float) -> tuple[list[str], int] | None:
    """`delete_when_open`, connecting again if the link breaks before the app is opened."""
    end, opened, connected = time.monotonic() + wait, False, False

    def choose() -> list[str]:
        nonlocal opened
        opened = True
        return guids

    while (left := end - time.monotonic()) > 0:
        try:
            async with cfg.watch() as w:
                connected = True
                log.info("now open the Podcast app on the watch (%d s). If it was open, close it and open it again", left)
                return await delete_when_open(w, choose, end - time.monotonic())
        except (BleakError, TimeoutError, WatchUnavailable) as e:
            if opened or (not connected and time.monotonic() + 2 >= end):
                raise
            log.info("the link broke (%s); connecting again", e or type(e).__name__)
            await asyncio.sleep(2)
    return None


# --- Audiobookshelf -----------------------------------------------------------------------------------------------

class Audiobookshelf:
    def __init__(self, url: str, token: str):
        self.url, self._token = url.rstrip("/"), token

    def _open(self, path: str):
        request = urllib.request.Request(self.url + path, headers={"Authorization": f"Bearer {self._token}"})
        return urllib.request.urlopen(request, timeout=60)

    def get(self, path: str):
        with self._open(path) as r:
            return json.load(r)

    def download(self, path: str, target: Path) -> None:
        with self._open(path) as r, open(target, "wb") as f:
            while block := r.read(1 << 20):
                f.write(block)

    def podcasts(self, library: str, only: list[str]) -> list[dict]:
        out = []
        for lib in self.get("/api/libraries")["libraries"]:
            if lib["mediaType"] != "podcast" or (library and library not in (lib["id"], lib["name"])):
                continue
            for item in self.get(f"/api/libraries/{lib['id']}/items?limit=0")["results"]:
                if not only or item["id"] in only:
                    out.append(self.get(f"/api/items/{item['id']}?expanded=1"))
        return out

    def finished(self, listener: str) -> set[tuple[str, str]]:
        """(podcast id, episode id) of what was listened to: by `listener`, or by the owner of the token."""
        if listener:
            user = next((u for u in self.get("/api/users")["users"] if u["username"] == listener), None)
            if user is None:
                raise ConfigError(f"Audiobookshelf has no user {listener!r}")
            progress = self.get(f"/api/users/{user['id']}").get("mediaProgress", [])
        else:
            progress = self.get("/api/me").get("mediaProgress", [])
        return {(p["libraryItemId"], p.get("episodeId")) for p in progress if p.get("isFinished")}


def guid_of(episode: dict) -> str:
    return episode.get("guid") or episode["id"]


def choose_uploads(podcasts: list[dict], finished: set, uploaded: dict, per_podcast: int, limit: int) -> list[dict]:
    """The newest `per_podcast` unfinished episodes of each podcast, minus what was already uploaded, newest first."""
    chosen = []
    for p in podcasts:
        episodes = [e for e in p["media"].get("episodes", []) if e.get("audioFile") and (p["id"], e["id"]) not in finished]
        episodes.sort(key=lambda e: e.get("publishedAt") or 0, reverse=True)
        chosen += [{"podcast": p, "episode": e} for e in episodes[:per_podcast] if guid_of(e) not in uploaded]
    chosen.sort(key=lambda x: x["episode"].get("publishedAt") or 0, reverse=True)
    return chosen[:limit]


def choose_deletions(podcasts: list[dict], finished: set, uploaded: dict) -> list[str]:
    """Only what this bridge uploaded, was finished in Audiobookshelf and was not deleted yet."""
    done = {guid_of(e) for p in podcasts for e in p["media"].get("episodes", []) if (p["id"], e["id"]) in finished}
    return [g for g, x in uploaded.items() if g in done and not x.get("deleted")]


class Bridge:
    def __init__(self, cfg: Config):
        if not cfg.audiobookshelf.get("url") or "token_file" not in cfg.audiobookshelf:
            raise ConfigError(f"{cfg.path}: fill in url and token_file in [audiobookshelf]")
        self.cfg, self.options = cfg, {**DEFAULTS, **cfg.audiobookshelf}
        self.server = Audiobookshelf(self.options["url"], read_secret(self.options["token_file"]))
        self.path = cfg.data / "podcasts.json"

    def uploaded(self) -> dict:
        return json.loads(self.path.read_text()) if self.path.exists() else {}

    def mark(self, guid: str, **values) -> None:
        all_ = self.uploaded()
        all_.setdefault(guid, {}).update(values)
        write(self.path, json.dumps(all_, ensure_ascii=False, indent=1))

    def look(self) -> tuple[list[dict], set]:
        return (self.server.podcasts(self.options["library"], self.options["podcasts"]),
                self.server.finished(self.options["listener"]))

    def pending_uploads(self) -> list[dict]:
        return choose_uploads(*self.look(), self.uploaded(), self.options["per_podcast"], self.options["max_per_run"])

    def pending_deletions(self) -> list[str]:
        return choose_deletions(*self.look(), self.uploaded())

    async def upload(self, x: dict, folder: Path) -> bool | None:
        """False if the watch is too full, None if this episode could not be downloaded or converted."""
        p, e = x["podcast"], x["episode"]
        meta, file = p["media"]["metadata"], e["audioFile"]
        podcast, author, title = meta.get("title") or "", meta.get("author") or "", e.get("title") or ""
        audio = folder / "episode"
        try:
            self.server.download(f"/api/items/{p['id']}/file/{file['ino']}/download", audio)
            opus = convert(audio, title, author, podcast, self.options["kbps"])
        except Exception as err:  # noqa: BLE001  (one bad episode must not stop the others)
            log.warning("skipping %r: %s: %s", title, type(err).__name__, err)
            return None
        async with self.cfg.watch() as w:
            free = (await Library(w).storage())[0]
        if free - len(opus) < self.options["min_free_mb"] * 1e6:
            log.info("stopping: %.0f MB free, and %r needs %.1f MB", free / 1e6, title, len(opus) / 1e6)
            return False
        enclosure, published = e.get("enclosure") or {}, e.get("publishedAt")
        url = podcast_url(guid_of(e), podcast, title, author, round(file.get("duration") or 0),
                          zepp_date(dt.datetime.fromtimestamp(published / 1000, dt.UTC) if published else None),
                          enclosure.get("url", ""), int(enclosure.get("length") or 0), enclosure.get("type") or "audio/mpeg",
                          meta.get("imageUrl") or "")
        log.info("uploading %r (%s), %.1f MB", title, podcast, len(opus) / 1e6)
        await upload_episode(self.cfg, opus, url)
        self.mark(guid_of(e), uploaded=zepp_date(), podcast=podcast, title=title)
        return True


async def bridge(cfg: Config, dry_run: bool = False) -> int:
    b = Bridge(cfg)
    pending, n = b.pending_uploads(), 0
    for x in pending:
        log.info("to upload: %s | %s", x["podcast"]["media"]["metadata"].get("title"), x["episode"].get("title"))
    if dry_run:
        return 0
    with tempfile.TemporaryDirectory() as tmp:
        for x in pending:
            done = await b.upload(x, Path(tmp))
            if done is False:
                break
            n += bool(done)
    return n


async def tidy(cfg: Config, window: float = 180, rest: float = 15, away: float = 60) -> None:
    """Stay connected and, when the Podcast app is opened, delete what was finished in Audiobookshelf.
    It lets go of the watch between windows, so other commands get their turn. Runs until stopped."""
    b = Bridge(cfg)

    def choose() -> list[str]:
        try:
            return b.pending_deletions()
        except Exception as e:  # noqa: BLE001  (server down: delete nothing this time)
            log.warning("Audiobookshelf did not answer (%s): nothing deleted", type(e).__name__)
            return []

    near = None
    while True:
        try:
            with cfg.lock(None):
                async with cfg.watch(attempts=1) as w:
                    if near is not True:
                        log.info("watch in range")
                    near = True
                    if result := await delete_when_open(w, choose, window):
                        for guid in result[0]:
                            b.mark(guid, deleted=zepp_date())
                        log.info("Podcast app opened: %d episodes deleted, %.1f MB freed", len(result[0]), result[1] / 1e6)
        except WatchUnavailable:
            if near is not False:
                log.info("watch out of range")
            near = False
        except Exception as e:  # noqa: BLE001  (the link broke half way: carry on)
            log.warning("connection cut: %s: %s", type(e).__name__, e)
        await asyncio.sleep(rest if near else away)
