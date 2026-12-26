# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Techthropic
"""Tests without a watch: python -m unittest"""

import asyncio
import contextlib
import datetime as dt
import io
import json
import logging
import os
import struct
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path
from unittest import mock

from openwristkit import apps, btsnoop, cli, client, config, export, podcasts, templates, transfer, zepp_key
from openwristkit.auth import parse_key
from openwristkit.chunks import Decoder, Encoder
from openwristkit.detail import parse_detail
from openwristkit.ecdh_b163 import public_key, shared_secret
from openwristkit.protobuf import parse_summary
from openwristkit.workout import build_workout

from .fake_watch import KEY, MAC, FakeWatch
from .make_sample import START, field, message, sample, tlv, varint

HERE = Path(__file__).parent
VECTORS = json.loads((HERE / "gadgetbridge-vectors.json").read_text())
real_sleep = asyncio.sleep


class Vectors(unittest.TestCase):
    """The bytes must be exactly those of Gadgetbridge's own classes."""

    def test_ecdh(self):
        for c in VECTORS["ecdh"]:
            a, b = bytes.fromhex(c["priv_a"]), bytes.fromhex(c["priv_b"])
            self.assertEqual(public_key(a).hex(), c["pub_a"])
            self.assertEqual(public_key(b).hex(), c["pub_b"])
            self.assertEqual(shared_secret(a, bytes.fromhex(c["pub_b"])).hex(), c["shared"])
            self.assertEqual(shared_secret(b, bytes.fromhex(c["pub_a"])).hex(), c["shared"])
        self.assertIsNone(shared_secret(a, bytes(48)))

    def test_chunks_and_back(self):
        for t in VECTORS["chunks"]:
            enc, dec = Encoder(t["mtu"]), Decoder()
            enc.set_encryption(t["seq"], bytes.fromhex(t["key"]))
            dec.session_key = bytes.fromhex(t["key"])
            for m in t["messages"]:
                chunks = enc.chunks(t["endpoint"], bytes.fromhex(m["payload"]), t["encrypt"])
                self.assertEqual([c.hex() for c in chunks], m["chunks"])
                done = [r for c in chunks if (r := dec.feed(c)[1])]
                self.assertEqual(done, [(t["endpoint"], bytes.fromhex(m["payload"]))])


class Chunks(unittest.TestCase):
    def test_a_lost_chunk_does_not_deafen_the_decoder(self):
        enc, dec = Encoder(247), Decoder()
        long, short = enc.chunks(1, bytes(582), False), enc.chunks(2, b"ok", False)
        self.assertEqual(len(long), 3)
        dec.feed(long[0])
        with self.assertRaises(ValueError):
            dec.feed(long[2])
        self.assertEqual(dec.feed(short[0]), (True, (2, b"ok")))

    def test_more_than_256(self):
        chunks, dec = Encoder(23).chunks(1, bytes(5000), False), Decoder()
        self.assertGreater(len(chunks), 256)
        self.assertEqual([r for c in chunks if (r := dec.feed(c)[1])], [(1, bytes(5000))])

    def test_key(self):
        self.assertEqual(parse_key(" 0x" + KEY.hex() + "\n"), KEY)
        for bad in ("", "0x12", "zz" * 16):
            with self.assertRaises(ValueError):
                parse_key(bad)


class Decoding(unittest.TestCase):
    def test_sample(self):
        summary, detail, facts = sample()
        w = build_workout(START, summary, detail)
        self.assertEqual((w["activity"], w["name"], w["rpe"]), ("outdoor_running", "Easy 5 km (sample)", 5))
        self.assertEqual(w["summary"]["duration_s"], facts["seconds"])
        points = [p for s in w["segments"] for p in s["points"]]
        self.assertAlmostEqual(points[-1]["distance_m"], w["summary"]["distance_m"], delta=5)
        self.assertEqual([e["event"] for e in w["events"]], ["start", "pause", "resume", "end"])
        self.assertEqual(len(w["laps"]), 4)
        for s in w["segments"]:
            times = [p["t"] for p in s["points"]]
            self.assertEqual(times, sorted(set(times)))

    def test_cumulative_distance(self):
        # decodesCumulativeDistanceInCentimetres, from Gadgetbridge
        raw = tlv(1, struct.pack("<iq", 0, 1700000000000))
        for n, d in enumerate([0, 118, 1045, 2719, 2719]):
            raw += tlv(0x1F09, struct.pack("<hI", n * 1000, d)) + tlv(8, struct.pack("<hB", n * 1000, 87))
        points = parse_detail(raw)["segments"][0]["points"]
        self.assertEqual([p.get("distance_m") for p in points], [0, 1.18, 10.45, 27.19, 27.19])

    def test_strength_lap(self):
        def lap(block, weight, length=103):
            b = bytearray(length)
            struct.pack_into("<H", b, 2, 1)
            b[5] = 130
            struct.pack_into("<i", b, 16, 30000)
            if length == 103:
                b[51] = block
                struct.pack_into("<HH", b, 40, weight, 6)
                struct.pack_into("<H", b, 71, 64)
            return tlv(11, bytes(b))
        one, two, three, old = parse_detail(lap(2, 50) + lap(5, 50) + lap(9, 0) + lap(0, 0, 99))["laps"]
        self.assertEqual((one["block"], one["exercise_id"], one["watch_reps"], one["weight_in_template_unit"]), ("training", 64, 6, 5))
        self.assertEqual((two["block"], "weight_in_template_unit" in two), ("recover", False))
        self.assertEqual((three["block"], three["block_type"]), (None, 9))
        self.assertNotIn("block", old)

    def test_unknown_records_are_kept(self):
        d = parse_detail(tlv(8, b"\0") + tlv(29, b"\x01\x02"))
        self.assertEqual(d["unknown_samples"], {"tag 0x8, 1 bytes": ["00"], "tag 0x1d, 2 bytes": ["0102"]})

    def test_zone_times_that_look_like_a_message(self):
        zones = [361, 1, 2, 3, 4, 5, 6, 7, 8]
        raw = b"\0\0" + message(22, {3: b"".join(map(varint, zones))})
        self.assertEqual(parse_summary(raw)["heartRateZones"]["zoneTime"], zones)

    def test_missing_is_null_not_zero(self):
        w = build_workout(START, b"\0\0" + field(1, b"2.1"), None)
        self.assertEqual((w["activity"], w["summary"]["hr_avg"], w["segments"]), ("unknown", None, []))


class Exports(unittest.TestCase):
    def setUp(self):
        self.w = build_workout(START, *sample()[:2])

    def test_gpx(self):
        ns = {"g": export.GPX, "t": export.TPX}
        root = ET.fromstring(export.to_gpx(self.w))
        points = root.findall(".//g:trkpt", ns)
        self.assertEqual(root.find(".//g:type", ns).text, "running")
        self.assertEqual(len(root.findall(".//g:trkseg", ns)), 2)
        self.assertTrue(all(p.find("g:time", ns) is not None for p in points))
        self.assertAlmostEqual(float(points[0].get("lat")), 40.7874, places=3)
        self.assertEqual({int(p.find(".//t:cad", ns).text) for p in points} & set(range(100, 255)), set())

    def test_points_during_a_pause_stay_out(self):
        self.w["segments"][0]["paused"] = True
        n = len(ET.fromstring(export.to_gpx(self.w)).findall(".//g:trkseg", {"g": export.GPX}))
        self.assertEqual(n, 1)

    def test_geojson_is_thinned_and_keeps_the_ends(self):
        full, thin = export.to_geojson(self.w), export.to_geojson(self.w, 200)
        for a, b in zip(full["geometry"]["coordinates"], thin["geometry"]["coordinates"], strict=True):
            self.assertEqual((a[0], a[-1]), (b[0], b[-1]))
        self.assertLess(sum(map(len, thin["geometry"]["coordinates"])), 205)

    def test_coloured_geojson(self):
        shape = export.to_coloured_geojson(self.w, 300)
        lines = [f for f in shape["features"] if f["geometry"]["type"] == "LineString"]
        self.assertLess(len(json.dumps(shape)), 14_000)
        self.assertGreater(len({f["properties"]["stroke"] for f in lines}), 2)
        for a, b in zip(lines, lines[1:], strict=False):  # no gaps, except the pause
            self.assertLess(abs(a["geometry"]["coordinates"][-1][0] - b["geometry"]["coordinates"][0][0]), 0.0005)

    def test_svg(self):
        self.w["name"] = "<&>"
        ET.fromstring(export.to_svg(self.w))

    def test_without_gps(self):
        w = build_workout(START, sample()[0], None)
        self.assertFalse(export.has_route(w))
        with self.assertRaises(ValueError):
            export.to_svg(w)


class Conversation(unittest.TestCase):
    """Whole commands against the pretend watch."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir, self.watch = Path(self.tmp.name), FakeWatch()
        config.write_private(self.dir / "auth-key", "0x" + KEY.hex())
        self.configure()
        for p in (mock.patch.object(client, "BleakClient", self.watch.client),
                  mock.patch.object(asyncio, "sleep", lambda _s: real_sleep(0))):
            p.start()
            self.addCleanup(p.stop)
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)

    def configure(self, extra=""):
        (self.dir / "config.toml").write_text(f'[watch]\nmac = "{MAC}"\nzepp_user_id = "1234567890"\n[data]\ndir = "data"\n{extra}')

    def owk(self, *args, code=0):
        out, err = io.StringIO(), io.StringIO()
        got = 0
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                cli.main(["--config", str(self.dir / "config.toml"), *map(str, args)])
            except SystemExit as e:
                got = e.code
        self.assertEqual(got, code, out.getvalue() + err.getvalue())
        return out.getvalue() + err.getvalue()

    def test_info(self):
        out = self.owk("info")
        self.assertIn("003e*", out)
        self.assertIn("files it accepts: sport music jsapp screenshot", out)

    def test_wrong_key(self):
        self.watch.key = bytes(16)
        self.assertIn("auth key", self.owk("info", code=1))
        self.assertEqual(self.watch.connections, 1)  # it does not insist

    def test_away(self):
        self.watch.fail_connections = 99
        self.assertIn("could not connect", self.owk("sync", code=75))
        self.watch.fail_connections = 1
        self.owk("info")

    def test_repeated_notifications(self):
        self.watch.repeat = 3
        self.test_info()

    def test_sync_keeps_the_data_and_does_not_repeat(self):
        summary, detail, _ = sample()
        now = dt.datetime.now(dt.timezone.utc).replace(second=12, microsecond=0)
        self.watch.workouts = [(now - dt.timedelta(hours=5), summary, detail), (now - dt.timedelta(hours=2), summary, detail)]
        hook = self.dir / "hook.sh"
        hook.write_text('#!/bin/sh\ntest -f "$1/route.gpx" && echo "$1" >> "$(dirname "$0")/seen"\n')
        self.configure(f'[sync]\non_workout = ["sh", "{hook}"]\n')
        self.assertIn("2 new", self.owk("sync"))
        self.assertIn("0 new", self.owk("sync"))
        self.assertEqual(len((self.dir / "seen").read_text().split()), 2)
        self.assertEqual(set(self.watch.fetch_acks), {b"\x03\x09"})
        folder = next((self.dir / "data/workouts").iterdir())
        self.assertEqual((folder / "detail.bin").read_bytes(), detail)
        self.assertIn("<gpx", self.owk("export", folder))
        self.assertIn("<svg", self.owk("export", folder, "--format", "svg"))
        self.assertIn("2 songs", self.owk("music", "list"))

    def test_a_failed_hook_is_tried_again(self):
        self.watch.workouts = [(dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=5), *sample()[:2])]
        self.configure('[sync]\non_workout = ["false"]\n')
        self.owk("sync")
        self.assertEqual(len(json.loads((self.dir / "data/state.json").read_text())["pending_hooks"]), 1)
        self.configure('[sync]\non_workout = ["python3", "-c", "import bleak"]\n')
        self.watch.fail_connections = 99
        self.owk("sync", code=75)  # also with the watch away
        self.assertEqual(json.loads((self.dir / "data/state.json").read_text())["pending_hooks"], [])

    def test_send_again(self):
        self.watch.workouts = [(dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=5), *sample()[:2])]
        self.assertIn("no on_workout", self.owk("send", code=1))
        self.configure('[sync]\non_workout = ["test", "-d"]\n')
        self.assertIn("no workouts yet", self.owk("send", code=1))
        self.owk("sync")
        connections = self.watch.connections
        self.assertIn("ran for", self.owk("send"))
        self.assertEqual(self.watch.connections, connections)

    def test_a_workout_that_cannot_be_decoded_is_saved(self):
        self.watch.workouts = [(dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=5), sample()[0], b"\x01")]
        self.owk("sync")
        self.assertEqual((next((self.dir / "data/workouts").iterdir()) / "detail.bin").read_bytes(), b"\x01")

    def test_a_missing_detail_is_asked_for_again(self):
        now = dt.datetime.now(dt.timezone.utc).replace(second=0, microsecond=0)
        first, later = now - dt.timedelta(hours=5), now - dt.timedelta(hours=2)
        summary, detail, _ = sample()
        self.watch.workouts = [(first, summary, None), (later, summary, detail)]
        self.owk("sync")
        folder = self.dir / "data/workouts" / first.strftime("%Y-%m-%dT%H%M%SZ")
        self.assertFalse((folder / "detail.bin").exists())  # not the one of the later workout
        self.watch.workouts[0] = (first, summary, detail)
        self.owk("sync")
        self.assertTrue((folder / "route.gpx").exists())
        self.assertEqual(json.loads((self.dir / "data/state.json").read_text())["missing_detail"], {})

    def test_a_lost_last_chunk_does_not_block_the_next_message(self):
        enc, dec = Encoder(23), Decoder()
        lost, good = enc.chunks(1, bytes(100), False), enc.chunks(2, b"hello" * 9, False)
        got = [m for c in lost[:-1] + good if (m := dec.feed(c)[1])]
        self.assertEqual(got, [(2, b"hello" * 9)])

    def test_storage_and_music(self):
        self.assertIn("1,000.0 MB", self.owk("storage"))
        self.assertIn("nothing was deleted", self.owk("music", "delete", 7))
        self.assertEqual(len(self.watch.songs), 2)
        self.assertIn("deleted 1 of 1", self.owk("music", "delete", 7, "--yes"))
        self.assertEqual(list(self.watch.songs), [9])
        self.owk("music", "delete", 99, "--yes", code=1)

    def test_upload_resumes(self):
        song = self.dir / "a.mp3"
        song.write_bytes(os.urandom(40_000))
        self.watch.drop_block = 2
        real = asyncio.wait_for
        with mock.patch.object(asyncio, "wait_for", lambda f, t: real(f, 0.2)):
            self.owk("music", "upload", song, "--title", "T", "--artist", "A")
        self.assertEqual(self.watch.files["a.mp3"], ("music://file?songName=T&singer=A&end=1", song.read_bytes()))
        self.assertEqual(self.watch.connections, 2)

    def test_template(self):
        spec = HERE.parent / "examples/templates/strength.json"
        self.assertIn("nothing was uploaded", self.owk("template", spec))
        self.assertEqual(self.watch.connections, 0)
        self.owk("template", spec, "--upload", "--replace", "17")
        (name, (url, data)), = self.watch.files.items()
        self.assertTrue(name.startswith("training_52_17_"))
        self.assertEqual(url, "sport://file_transfer?appId=1234567890&params={}")
        self.assertEqual(json.loads(data)["templateId"], "17")

    def test_podcast_delete(self):
        self.assertIn("nothing", self.owk("podcast", "delete", "g1"))
        self.owk("podcast", "delete", "g1", "g2", "--yes")
        self.assertEqual(self.watch.deleted, ["g1", "g2"])

    def test_podcast_delete_after_the_link_breaks(self):
        """Seen on a real watch: the link broke while waiting, and nobody noticed the app being opened."""
        self.watch.break_waiting = 1
        self.owk("podcast", "delete", "g1", "--yes")
        self.assertEqual((self.watch.deleted, self.watch.connections), (["g1"], 2))

    def test_screenshot(self):
        self.owk("screenshot", "-o", self.dir / "s.bmp")
        self.assertEqual((self.dir / "s.bmp").read_bytes()[:2], b"BM")

    def test_bridge(self):
        pod = {"id": "p", "media": {"metadata": {"title": "Pod"}, "episodes": [
            {"id": "1", "guid": "g1", "title": "One", "publishedAt": 1e12, "audioFile": {"ino": "5", "duration": 9}}]}}
        self.configure('[audiobookshelf]\nurl = "http://localhost:1"\ntoken_file = "auth-key"\n')
        with mock.patch.multiple(podcasts.Audiobookshelf, podcasts=lambda *_: [pod], finished=lambda *_: set(),
                                 download=lambda _s, _p, f: f.write_bytes(b"x")), \
                mock.patch.object(podcasts, "convert", lambda *_: b"OggS" + bytes(100)):
            self.assertIn("0 episodes", self.owk("podcast", "bridge", "--dry-run"))
            self.assertIn("1 episodes", self.owk("podcast", "bridge"))
            self.assertIn("0 episodes", self.owk("podcast", "bridge"))
            self.watch.free = 10_000_000
            self.assertEqual(len(self.watch.files), 1)

    def test_one_at_a_time(self):
        with config.Lock(self.dir / "data/watch.lock", 0), self.assertRaises(config.Busy), \
                config.Lock(self.dir / "data/watch.lock", 0):
            pass


class Choices(unittest.TestCase):
    def test_uploads_and_deletions(self):
        def ep(i, t):
            return {"id": i, "guid": "g-" + i, "publishedAt": t, "audioFile": {"ino": "1"}}
        pods = [{"id": "A", "media": {"episodes": [ep("a1", 1), ep("a2", 2), ep("a3", 3), ep("a4", 4)]}},
                {"id": "B", "media": {"episodes": [ep("b1", 5), {"id": "b2", "publishedAt": 9}]}}]
        chosen = podcasts.choose_uploads(pods, {("A", "a4")}, {"g-a3": {}}, 2, 10)
        self.assertEqual([podcasts.guid_of(x["episode"]) for x in chosen], ["g-b1", "g-a2"])
        self.assertEqual(podcasts.choose_deletions(pods, {("A", "a1"), ("A", "a2"), ("A", "a3")}, {"g-a1": {}, "g-a2": {"deleted": "x"}}),
                         ["g-a1"])  # never what the bridge did not upload

    def test_template_errors(self):
        for steps in ([{"type": "training"}], [{"type": "training", "reps": 1, "seconds": 1}], [{"type": "x", "reps": 1}], []):
            with self.assertRaises(ValueError):
                templates.build_template({"name": "x", "blocks": [{"steps": steps}]})
        with self.assertRaises(ValueError):
            templates.build_template({"name": "x"})

    def test_example_templates(self):
        for f in (HERE.parent / "examples/templates").glob("*.json"):
            self.assertTrue(templates.build_template(json.loads(f.read_text()))["intervals"], f)


class ZeppKey(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log = Path(self.tmp.name) / "log.txt"
        self.log.write_text('curl -H "apptoken: OLD" x\ncurl -H "apptoken: NEW" -H "lang: en" y\n')

    def test_key(self):
        reply = {"items": [{"macAddress": "11:22:33:44:55:66", "additionalInfo": json.dumps({"auth_key": KEY.hex()})}]}
        asked = []

        def urlopen(request, timeout):
            asked.append(request)
            return contextlib.nullcontext(io.BytesIO(json.dumps(reply).encode()))
        with mock.patch("urllib.request.urlopen", urlopen):
            self.assertEqual(zepp_key.get_key(self.log, "12", MAC), "0x" + KEY.hex())
            with self.assertRaises(RuntimeError) as e:
                zepp_key.get_key(self.log, "12", "AA:BB:CC:DD:EE:FF")
        self.assertEqual(asked[0].headers["Apptoken"], "NEW")
        self.assertNotIn("NEW", str(e.exception))
        self.assertTrue(all(r.host.endswith(".zepp.com") for r in asked))

    def test_region_cannot_redirect_the_token(self):
        with self.assertRaises(ValueError):
            zepp_key.servers("evil.example/")

    def test_private_file(self):
        path = Path(self.tmp.name) / "k"
        config.write_private(path, "x")
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)


class Capture(unittest.TestCase):
    def test_messages_and_files(self):
        def rfcomm(data):
            body = b"\x09\xef" + struct.pack("<H", len(data) << 1) + data + b"\0"
            return struct.pack("<HH", len(body), 0x41) + body

        def command(channel, data):
            p = b"\0" + struct.pack("<H", channel) + b"\0" + data
            return b"\x55\x07\0" + struct.pack("<H", len(p)) + p + b"\0\0\xaa"
        content = b'{"a":1}'
        request = transfer.upload_request(0, "sport://file_transfer?appId=1234567890&params={}", "t.json", len(content),
                                          zlib.crc32(content))
        enc = Encoder(247)
        sent = [command(0x16, c) for c in enc.chunks(0x0D, request, False)]
        sent.append(command(0x23, b"\x12\x03\0" + struct.pack("<H", len(content)) + content))
        sent += [command(0x16, c) for c in enc.chunks(0x0001, b"secret", False)]
        log = b"btsnoop\0" + bytes(8)
        for n, data in enumerate(sent):
            frame = rfcomm(data)
            packet = b"\x02" + struct.pack("<HH", 0x2001, len(frame)) + frame
            log += struct.pack(">IIIIq", len(packet), len(packet), 0, 0, btsnoop._EPOCH + n) + packet
        first, second = btsnoop.messages(log)
        self.assertEqual((first.endpoint, first.data), (0x0D, request))
        self.assertIn("hidden", second.show(full=True))
        self.assertNotIn(b"secret".hex(), second.show(full=True))
        self.assertEqual(list(btsnoop.files(log)), [("sport://file_transfer?appId=<account>&params={}", "t.json", content)])


class Messages(unittest.TestCase):
    def test_apps(self):
        opened = apps.AppMessage.parse(bytes.fromhex("0101010014000000c6dd100000000000c6"))  # seen on a real watch
        self.assertEqual((opened.kind, opened.watch_port, opened.app), (apps.OPEN, 20, transfer.APP_PODCAST))
        self.assertEqual(apps.open_reply(opened).hex(), "010101001400ea03c6dd10000000000001")
        self.assertEqual(apps.AppMessage.parse(apps.podcast_delete("g")).json()["params"], {"guid": "g"})
        self.assertIsNone(apps.AppMessage.parse(bytes.fromhex("0200010000")))


if __name__ == "__main__":
    unittest.main()
