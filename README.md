# openwristkit

**English** · [Español](README.es.md)

**One place for what a Zepp OS watch can do without its phone app, growing one feature at a time.**

Your workouts with their full route, music, podcasts, workout templates and screenshots, from Linux over Bluetooth, for Amazfit watches. Everything stays on your computer.

![Terminal downloading a run from the watch and uploading a song, while the route appears on a Home Assistant map](docs/demo.gif)

<sub>Real commands with the simulated watch of the tests and an invented run. Map card: [ha-map-card](https://github.com/nathan-gs/ha-map-card); map © OpenStreetMap contributors.</sub>

> **Status: 0.1, beta, checked on one watch.** This package is a rewrite of a private client that has used an Amazfit Active 3 Premium since October 2026. This version was run on that watch on 2026-12-26: it connected, downloaded 27 workouts with the same result as the earlier client, uploaded and deleted a song, sent a strength template, uploaded and deleted a podcast episode, and took a screenshot. Outdoor runs and long routes are unverified. Not affiliated with Zepp Health or Amazfit.

## How it works

![Diagram. Once: get the key and pair. Every day: workouts go from the watch to files on your Linux computer, and from there to Home Assistant, intervals.icu, Endurain or a folder; music, podcasts and templates go to the watch. How it grows: see, understand, check, share](docs/how-it-works-en.png)

## What it can do

✅ seen working on an Active 3 Premium with this version or the client it comes from · ❓ not checked yet

| Feature | Command | |
|---|---|---|
| Workouts: summary, heart rate, laps, sets, effort | `owk sync` | ✅ strength, a class without GPS, a short walk |
| Full GPS route of a **walk**: position, altitude, pace, heart rate | `owk sync` | ✅ one of 107 seconds |
| Full GPS route of a **run**, and long routes | `owk sync` | ❓ no real run downloaded yet |
| Route as GPX, GeoJSON or a drawing | `owk export` | ✅ files are valid; ❓ not compared with Strava or Garmin |
| Upload, list and delete music | `owk music` | ✅ |
| Free space, by kind | `owk storage` | ✅ |
| Upload podcast episodes | `owk podcast upload` | ✅ |
| Fill the watch from [Audiobookshelf](https://www.audiobookshelf.org/) | `owk podcast bridge` | ✅ |
| Delete episodes | `owk podcast delete` | ✅ you open the Podcast app on the watch |
| Delete finished episodes when you open the Podcast app | `owk podcast tidy` | ❓ |
| Your own strength templates | `owk template` | ✅ |
| Your own running templates | `owk template` | ❓ format seen in Zepp's traffic |
| Screenshot of the watch | `owk screenshot` | ✅ |
| Get your auth key without typing your password | `owk get-key` | ✅ the method; ❓ this script |
| Read a Bluetooth capture, to find new features | `owk capture` | ✅ |

## Which watches

**Tested on one: the Amazfit Active 3 Premium**, firmware 3.24.0.1, 6.6.14.5 and 6.6.23.1.

**Likely on other Zepp OS watches**, because Gadgetbridge talks to them with the same protocol: the Active, Balance, Bip 5 and 6, Cheetah, Falcon, GTR 3 and 4, GTS 3 and 4, T-Rex 2 and 3 and T-Rex Ultra families, Band 7 and Xiaomi Smart Band 7. Nobody has tried them with this project. [The full list, and what to expect](docs/watches.md).

**Do you have one? [Send a device report](https://github.com/techthropic/openwristkit/issues/new?template=device-report.md)**, whether it works or not. It takes five minutes, and it is the only way to know. Each report joins the list.

## Is this for you?

- **You want to stop using Zepp on Android**: use [Gadgetbridge](https://gadgetbridge.org/). It is mature, supports many more watches, and much of what is known here comes from it.
- **You want your data and files on a computer or home server, without a phone in between**: this is for you.
- It does not do notifications, calls, sleep, steps or watch faces.
- Linux only. It does not start on Windows, and nobody has tried macOS.

## Start

Linux with BlueZ, Python 3.11 or newer, and a watch already set up with Zepp.

```bash
git clone https://github.com/techthropic/openwristkit && cd openwristkit
python3 -m venv .venv && . .venv/bin/activate
pip install '.[mqtt,png]'
```

Try it without a watch, with the invented run:

```bash
owk export examples/sample-workout/2026-01-10T120000Z --format svg -o route.svg
```

For your own watch, follow **[docs/setup.md](docs/setup.md)**: the auth key, Bluetooth, pairing, and leaving it running. Then:

```bash
owk info
owk sync
owk music upload song.mp3 --title "Song" --artist "Artist"
owk template examples/templates/strength.json      # shows it; --upload sends it
```

<img src="docs/route.svg" width="560" alt="Drawing of the invented run, colored by pace">

## More things it does, without a picture

**Make your workouts on the computer and send them to the watch.** A template is a small text file: exercises with your own names, repetitions or time, weight, sets, rests, and heart rate alerts. A rest can also end when your heart slows down.

```bash
owk template examples/templates/leg-day.json             # look at it first
owk template examples/templates/leg-day.json --upload    # it appears on the watch
```

Five to copy: [pull day, leg day, core, push-ups by heart rate and running intervals](examples/templates) · [how to write one](docs/templates.md) · [exercise ids, in English and Spanish](docs/exercises.md). When you finish, each lap comes back with its exercise, its part of the workout and its heart rate.

**Take podcasts without the phone.** From a file, or from your own Audiobookshelf: `owk podcast bridge` converts the newest unfinished episodes to a small format and uploads them, and stops before the watch fills up.

**See and clean the storage.** `owk storage` says how much is free and what uses it; `owk music list` and `owk music delete` handle the songs one by one.

**See the watch from the computer.** `owk screenshot` saves what is on its screen, useful for documentation and for checking that something arrived.

**Keep everything the watch recorded.** Second by second: position, altitude, heart rate, cadence, stride, pace, temperature; also zones, laps, training effect, load, VO2max and the effort you gave. [Every field](docs/workout-format.md). The original records stay too: when somebody understands a new field, your old workouts gain it.

**Look inside.** `owk capture` reads the Bluetooth log of an Android phone: which messages the app sends, and the files it uploads. This is how the features above were found.

## Connect it to other things

`owk sync` can run your own command for each new workout, with its folder.

| Destination | Example | |
|---|---|---|
| Home Assistant, by MQTT, with map | [`examples/home-assistant`](examples/home-assistant) | ✅ Home Assistant 2026.11.3, map-card 2.3.1, Mushroom 5.5.1 |
| intervals.icu | [`intervals_icu.py`](examples/uploaders/intervals_icu.py) | ❓ written from their API documentation |
| Endurain | [`endurain.py`](examples/uploaders/endurain.py) | ❓ same |
| A folder watched by Wanderer, Dawarich… | [`copy_gpx.sh`](examples/uploaders/copy_gpx.sh) | ✅ the copy; ❓ those programs |
| Every 15 minutes, by itself | [`examples/systemd`](examples/systemd) | ❓ |

⚠ A route shows where you live. The Home Assistant example leaves it out unless you ask for it.

## The Home Assistant dashboard

The example sends the last workout by MQTT and brings two dashboards. No YAML in your configuration: the sensors appear by themselves.

**[`dashboard.yaml`](examples/home-assistant/dashboard.yaml)**, complete. The route is green where you were fast and red where you were slow. It needs the Mushroom and map-card cards.

![Dashboard of a run: distance, duration, pace, heart rate, steps, climb, training effect, map colored by pace, heart rate zones and laps](docs/dashboard-run.png)

What a workout does not have hides by itself. In strength, the parts of your template take the place of the kilometers:

![Dashboard of a strength workout, without map or pace, with warm-up, training and recovery laps](docs/dashboard-strength.png)

| Light theme | [`dashboard-simple.yaml`](examples/home-assistant/dashboard-simple.yaml), on a phone |
|---|---|
| <img src="docs/dashboard-run-light.png" width="480" alt="The same dashboard of a run in the light theme"> | <img src="docs/dashboard-simple.png" width="260" alt="Small dashboard with the map and eight figures"> |

<sub>All the workouts are invented. Map © OpenStreetMap contributors.</sub>

## Build your app on it, or use ours

**Yours:** `openwristkit` is also a Python library, and each workout is a documented JSON file. It can be the base of a training diary, a coach, a dashboard or a mobile app with its own server. Mind the license: if you distribute it or offer it over a network, you share your source code too.

```python
import asyncio

from openwristkit.config import Config
from openwristkit.sync import sync

folders = asyncio.run(sync(Config.load()))   # new workouts, already decoded
```

**Ours: Bitácora Health**, an open platform for your health data that runs on your own server, without third-party services. It brings together several devices, such as this watch, a smart scale and a glucose meter, with your workouts and goals. It is under construction and will be online soon.

## What can go wrong

- **One client at a time.** While the computer has the watch, the phone does not, and the reverse.
- **Your workouts stay on the watch**: downloads are always confirmed with "keep", so Zepp can still get them. There is no way to make this tool do otherwise.
- **`owk music delete` and `owk podcast delete` cannot be undone.** They do nothing without `--yes`. `owk podcast tidy` does not ask: deleting is its job.
- **The auth key is a password.** Resetting the watch, or unpairing it in Zepp, changes it.
- **Bluetooth setup may turn off Bluetooth Classic** on that adapter: headphones, keyboards. [Details](docs/setup.md#bluetooth).
- A firmware update can break any of this.

## What comes next

- Check real runs and long routes.
- For 0.2: sending a GPX route to the watch, battery, steps, resting heart rate and heart rate variability.
- Looked at and not possible on this model so far: faster uploads over Wi-Fi, which did not answer.

This is a personal project, without deadlines. Reports are welcome; answers may take a while.

New features come from watching what the app does, or from reading it, and keep a ❓ until somebody sees them on a watch. **[How to find and add one](docs/adding-features.md)** · [the protocol](docs/protocol.md) · [workout files](docs/workout-format.md) · [templates](docs/templates.md) · [changes](CHANGELOG.md)

## Who made this

> The watch measures your heart on your own wrist. To see it, you ask a cloud for permission.

Who keeps the record of your own body? That's one of the questions behind **Techthropic**, a documentary channel, in Spanish, about how technology changes culture, power, the economy and daily life. The first films are on the way: **[subscribe on YouTube to catch the first one](https://www.youtube.com/@Techthropic)**.

Also on [Instagram](https://www.instagram.com/techthropic) · [TikTok](https://www.tiktok.com/@techthropic) · [X](https://x.com/techthropic)

## License

Code: [AGPL-3.0-or-later](LICENSE). The protocol code is a partial port of [Gadgetbridge](https://codeberg.org/Freeyourgadget/Gadgetbridge), whose authors are named in each file; the elliptic curve comes from [tiny-ECDH-c](https://github.com/kokke/tiny-ECDH-c) (Unlicense). Documents in `docs/`: [CC BY-SA 4.0](docs/LICENSE).

Part of the format was learned by decompiling the Zepp app. No code, image or catalog of the app is included.

Made with the help of an AI assistant (Claude).
