# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Techthropic
"""owk: the command line of openwristkit."""

import argparse
import asyncio
import datetime as dt
import json
import logging
import sys
import time
from pathlib import Path

from bleak.exc import BleakError

from . import __version__, apps, btsnoop, export, podcasts, templates
from .auth import WrongKey
from .client import WatchUnavailable
from .config import Busy, Config, ConfigError, write_private
from .library import Library
from .pairing import pair
from .sync import decode_folder, send_again, sync
from .transfer import Transfer, podcast_url, send_file
from .zepp_key import get_key


def mb(n: float) -> str:
    return f"{n / 1e6:,.1f} MB"


def progress():
    last = [0.0]

    def show(done: int, total: int) -> None:
        if time.monotonic() - last[0] > 3 or done == total:
            last[0] = time.monotonic()
            print(f"  {100 * done // total}% of {mb(total)}", file=sys.stderr)
    return show


# Commands that do not touch the watch --------------------------------------------------------------------------------

def cmd_key(cfg: Config, a) -> None:
    key = get_key(a.log, a.user_id or cfg.zepp_user_id, cfg.mac, a.region)
    write_private(cfg.key_file, key + "\n")
    print(f"key saved in {cfg.key_file}. Now delete the log: it holds your Zepp session")


def cmd_pair(cfg: Config, a) -> None:
    with cfg.lock(5):
        pair(cfg.mac, numeric=not a.no_number, again=a.again)


def cmd_export(_cfg, a) -> None:
    folder = a.workout if a.workout.is_dir() else a.workout.parent
    w = decode_folder(folder)
    if a.format == "json":
        out = json.dumps(w, ensure_ascii=False, indent=1).encode()
    elif not export.has_route(w):
        raise RuntimeError("this workout has no GPS")
    else:
        out = {"gpx": lambda: export.to_gpx(w), "svg": lambda: export.to_svg(w).encode(),
               "geojson": lambda: json.dumps(export.to_geojson(w)).encode()}[a.format]()
    if a.output:
        a.output.write_bytes(out)
        print(a.output)
    else:
        print(out.decode())


def cmd_template(cfg, a) -> None:
    t = templates.build_template(json.loads(a.spec.read_text()), a.replace)
    data = templates.serialize(t)
    if not a.upload:
        print(json.dumps(t, ensure_ascii=False, indent=1))
        print(f"\nnothing was uploaded ({len(t['intervals'])} steps). Add --upload to send it", file=sys.stderr)
        return
    cfg = cfg or Config.load(a.config)
    url = templates.template_url(cfg.zepp_user_id)
    with cfg.lock():
        asyncio.run(send_file(cfg.watch, url, templates.file_name(t), data))
    print(f"uploaded {t['templateName']!r}. Its id is {t['templateId']}: use --replace with it to change this template")


def cmd_capture(_cfg, a) -> None:
    log = a.log.read_bytes()
    if a.files is None:
        for m in btsnoop.messages(log):
            if a.endpoint is None or m.endpoint == a.endpoint:
                print(m.show(a.full))
        return
    a.files.mkdir(parents=True, exist_ok=True)
    for address, name, data in btsnoop.files(log):
        print(f"{address}\n  {name}: {'incomplete in this log' if data is None else f'{len(data)} bytes, checksum OK'}")
        if data is not None:
            (a.files / Path(name).name).write_bytes(data)


# Commands that do ----------------------------------------------------------------------------------------------------

async def cmd_info(cfg: Config, _a) -> None:
    async with cfg.watch() as w:
        print(f"connected and authenticated. The watch offers {len(w.services)} endpoints:")
        print("  " + " ".join(f"{e:04x}{'*' if enc else ''}" for e, enc in sorted(w.services.items())))
        print("  (* encrypted)")
        files = Transfer(w)
        try:
            await files.prepare()
            print("files it accepts: " + " ".join(files.kinds))
        except (RuntimeError, TimeoutError) as e:
            print(f"files it accepts: unknown ({e or 'no answer'})")


async def cmd_sync(cfg: Config, a) -> None:
    since = dt.datetime.fromisoformat(a.since).astimezone() if a.since else None
    new = await sync(cfg, since)
    print(f"{len(new)} new workouts in {cfg.data / 'workouts'}")


def cmd_send(cfg: Config, a) -> None:
    print(f"on_workout ran for {send_again(cfg, a.workout).name}")


async def cmd_storage(cfg: Config, _a) -> None:
    async with cfg.watch() as w:
        free, kinds = await Library(w).storage()
    print(f"free: {mb(free)}")
    for k, v in kinds.items():
        print(f"  {k}: {mb(v)}")


async def cmd_music_list(cfg: Config, _a) -> None:
    async with cfg.watch() as w:
        songs = await Library(w).songs()
    for s in songs:
        print(f"{s.id:6d}  {s.title}  |  {s.artist}")
    print(f"{len(songs)} songs")


async def cmd_music_upload(cfg: Config, a) -> None:
    if any(c in a.title + a.artist for c in "&=?#"):
        raise ValueError("the watch takes the title and artist inside an address: leave out & = ? #")
    url = f"music://file?songName={a.title}&singer={a.artist}&end=1"
    await send_file(cfg.watch, url, a.file.name, a.file.read_bytes(), progress())
    print("uploaded: look in Music > All")


async def cmd_music_delete(cfg: Config, a) -> None:
    async with cfg.watch() as w:
        library = Library(w)
        songs = {s.id: s for s in await library.songs()}
        if missing := [i for i in a.ids if i not in songs]:
            raise RuntimeError(f"not on the watch: {missing}")
        for i in a.ids:
            print(f"{i}: {songs[i].title}  |  {songs[i].artist}")
        if not a.yes:
            print("nothing was deleted. Songs cannot be copied back from the watch: add --yes if you have them elsewhere")
            return
        await library.delete(a.ids)
        for wait in (5, 15, 30):  # while it deletes large files the watch does not answer
            await asyncio.sleep(wait)
            try:
                left = {s.id for s in await library.songs()}
                break
            except TimeoutError:
                continue
        else:
            raise WatchUnavailable("the watch did not answer after deleting; check with: owk music list")
    print(f"deleted {len(set(a.ids) - left)} of {len(set(a.ids))}")


async def cmd_podcast_upload(cfg: Config, a) -> None:
    opus = podcasts.convert(a.audio, a.title, a.author, a.podcast, a.kbps)
    date = dt.datetime.fromisoformat(a.date) if a.date else None
    url = podcast_url(a.guid, a.podcast, a.title, a.author, podcasts.duration(a.audio), podcasts.zepp_date(date))
    await podcasts.upload_episode(cfg, opus, url, progress())
    print("uploaded: look in the Podcast app. Keep the --guid, it is needed to delete it")


async def cmd_podcast_delete(cfg: Config, a) -> None:
    if not a.yes:
        print("nothing was deleted: add --yes to confirm")
        return
    result = await podcasts.delete_waiting(cfg, a.guids, a.wait)
    if result is None:
        raise RuntimeError("the Podcast app was not opened: nothing was deleted")
    print(f"asked to delete {len(result[0])}; {mb(result[1])} freed. Leave the list and enter again to see it")


async def cmd_podcast_bridge(cfg: Config, a) -> None:
    print(f"{await podcasts.bridge(cfg, a.dry_run)} episodes uploaded")


async def cmd_podcast_tidy(cfg: Config, _a) -> None:
    await podcasts.tidy(cfg)


async def cmd_screenshot(cfg: Config, a) -> None:
    async with cfg.watch() as w:
        name, data = await apps.screenshot(w)
    path = a.output or Path(Path(name).name)
    if path.suffix.lower() == ".png":
        import io
        try:
            from PIL import Image
        except ImportError:
            path = path.with_suffix(".bmp")
            print("saving as BMP: for PNG, install Pillow", file=sys.stderr)
        else:
            Image.open(io.BytesIO(data)).save(path)
            data = None
    if data is not None:
        path.write_bytes(data)
    print(path)


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="owk", description="Talk to a Zepp OS watch from Linux, without the phone app.")
    ap.add_argument("--config", type=Path, help="default: ~/.config/openwristkit/config.toml, or $OWK_CONFIG")
    ap.add_argument("-v", "--verbose", action="store_true", help="show every message (health data included)")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="command", required=True, metavar="COMMAND")

    def add(where, name, fn, help_, own_config=False, own_lock=False):
        p = where.add_parser(name, help=help_, description=help_)
        p.set_defaults(fn=fn, own_config=own_config, own_lock=own_lock)
        return p

    p = add(sub, "get-key", cmd_key, "get the auth key of your watch from a log of your own Zepp app")
    p.add_argument("log", type=Path, help="saved with: adb logcat -d > zepp-log.txt")
    p.add_argument("--user-id", default="", help="Zepp > Profile (default: watch.zepp_user_id)")
    p.add_argument("--region", default="", help="server of the account, like us2 or de2")
    p = add(sub, "pair", cmd_pair, "pair this computer with the watch")
    p.add_argument("--no-number", action="store_true", help="for a computer without a screen: no number to compare")
    p.add_argument("--again", action="store_true", help="forget the pairing it has and make a new one")
    add(sub, "info", cmd_info, "connect, authenticate and list what the watch offers")
    p = add(sub, "sync", cmd_sync, "download new workouts, keeping them on the watch")
    p.add_argument("--since", help="download again from this date, like 2026-01-31")
    p = add(sub, "send", cmd_send, "run on_workout again for a downloaded workout, without the watch")
    p.add_argument("workout", type=Path, nargs="?", help="its folder (default: the last one)")
    p = add(sub, "export", cmd_export, "turn a downloaded workout into another format", own_config=True)
    p.add_argument("workout", type=Path, help="its folder")
    p.add_argument("--format", choices=["gpx", "geojson", "svg", "json"], default="gpx")
    p.add_argument("-o", "--output", type=Path)
    add(sub, "storage", cmd_storage, "free space")

    music = sub.add_parser("music", help="list, upload and delete songs").add_subparsers(required=True, metavar="ACTION")
    add(music, "list", cmd_music_list, "songs on the watch, with their ids")
    p = add(music, "upload", cmd_music_upload, "upload an MP3")
    p.add_argument("file", type=Path)
    p.add_argument("--title", required=True)
    p.add_argument("--artist", required=True)
    p = add(music, "delete", cmd_music_delete, "delete songs by id")
    p.add_argument("ids", type=int, nargs="+")
    p.add_argument("--yes", action="store_true")

    pod = sub.add_parser("podcast", help="episodes for the Podcast app").add_subparsers(required=True, metavar="ACTION")
    p = add(pod, "upload", cmd_podcast_upload, "convert an episode with ffmpeg and upload it")
    p.add_argument("audio", type=Path)
    p.add_argument("--guid", required=True, help="any unique text; deleting it needs the same one")
    for x in ("podcast", "title", "author"):
        p.add_argument(f"--{x}", required=True)
    p.add_argument("--date", help="ISO date (default: now)")
    p.add_argument("--kbps", type=int, default=24)
    p = add(pod, "delete", cmd_podcast_delete, "delete episodes; you have to open the Podcast app on the watch")
    p.add_argument("guids", nargs="+", metavar="guid")
    p.add_argument("--yes", action="store_true")
    p.add_argument("--wait", type=int, default=180, help="seconds to wait for the app")
    p = add(pod, "bridge", cmd_podcast_bridge, "upload new episodes from Audiobookshelf")
    p.add_argument("--dry-run", action="store_true", help="only say what it would upload")
    add(pod, "tidy", cmd_podcast_tidy, "stay connected; delete finished episodes when the Podcast app opens", own_lock=True)

    p = add(sub, "template", cmd_template, "build a workout template, and upload it with --upload", own_config=True)
    p.add_argument("spec", type=Path, help="see docs/templates.md")
    p.add_argument("--upload", action="store_true")
    p.add_argument("--replace", metavar="ID", help="id of the template to replace")
    p = add(sub, "screenshot", cmd_screenshot, "save what is on the screen of the watch")
    p.add_argument("-o", "--output", type=Path, help=".png needs Pillow; otherwise BMP")
    p = add(sub, "capture", cmd_capture, "read a Bluetooth log of the phone, to study the protocol", own_config=True)
    p.add_argument("log", type=Path, help="btsnoop_hci.log")
    p.add_argument("--endpoint", type=lambda x: int(x, 16), help="only this one, like 00a0")
    p.add_argument("--full", action="store_true", help="every byte, not the first 48")
    p.add_argument("--files", type=Path, metavar="FOLDER", help="instead, save the files the phone uploaded")
    return ap


def main(argv: list[str] | None = None) -> None:
    a = parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO, format="%(message)s")
    logging.getLogger("bleak").setLevel(logging.WARNING)
    try:
        cfg = None if a.own_config else Config.load(a.config)
        if not asyncio.iscoroutinefunction(a.fn):
            a.fn(cfg, a)
        elif a.own_lock:
            asyncio.run(a.fn(cfg, a))
        else:
            with cfg.lock():
                asyncio.run(a.fn(cfg, a))
    except (WatchUnavailable, Busy) as e:
        print(f"owk: {e}", file=sys.stderr)
        sys.exit(75)  # EX_TEMPFAIL: not a fault, try later. The systemd units count it as success
    except (TimeoutError, BleakError) as e:
        print(f"owk: the link with the watch broke ({type(e).__name__}). Try again closer to it", file=sys.stderr)
        sys.exit(75)
    except (ConfigError, WrongKey, RuntimeError, ValueError, OSError) as e:
        print(f"owk: {e}", file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        sys.exit(130)
