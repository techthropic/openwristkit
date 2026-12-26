# The protocol, as far as we know it

How a Zepp OS watch talks over Bluetooth Low Energy. Unless it says otherwise, everything here was seen working on **one Amazfit Active 3 Premium** (firmware 3.24.0.1, 6.6.14.5 and 6.6.23.1).

Where each fact comes from:

| Mark | Meaning |
|---|---|
| **G** | Read in [Gadgetbridge](https://codeberg.org/Freeyourgadget/Gadgetbridge) (commit `ed37d5f`), then checked on the watch. Most of this document is their work |
| **C** | Seen in a Bluetooth capture of the Zepp app talking to the watch |
| **Z** | Format learned by decompiling the Zepp app (10.9), **published here only because it was then checked on the watch**. No code of the app is included |

All numbers are little-endian. Texts end in a zero byte (`\0`).

## Link

- Service `FEE0`. Characteristics `0000XXXX-0000-3512-2118-0009af100700`, where `XXXX` is: `0016` messages to the watch, `0017` messages from the watch, `0005` bulk data, `0023` files to the watch, `0024` files from the watch. **G**
- The watch accepts **one client at a time**. With the phone connected, nobody else gets in.
- It needs an encrypted link with a bond. A pairing without a bond, which is what BlueZ tries by itself, is refused with *Invalid parameters*. It takes numeric comparison, and also *Just Works* if there is a bond. It keeps several bonds, so the phone does not lose its own.
- The watch is dual mode. BlueZ 5.72 tries Bluetooth Classic first and times out: see [setup](setup.md#bluetooth).
- While connected, or held by BlueZ, the watch does not advertise.

## Messages (`0016` and `0017`) · G

Each write is a chunk:

| Field | Bytes | Value |
|---|---|---|
| type | 1 | `03` |
| flags | 1 | `01` first, `02` last, `04` wants an ack, `08` encrypted |
| extended | 1 | `00` |
| handle | 1 | message counter |
| count | 1 | chunk number. It wraps after 255 |
| length | 4 | first chunk only: length before encryption |
| endpoint | 2 | first chunk only |
| data | rest | |

The ack, `04 00 <handle> 01 <count>`, is written to `0017`, the characteristic the message came from.

**Encryption:** the plain text is payload + sequence (u32, goes up with each message) + CRC32 of both, padded with zeros to 16 bytes, in AES-128-ECB. The key is the session key with every byte XORed with the handle.

## Session · G

1. Endpoint `0082`: send `04 02 00 02` + public key (48 bytes, ECDH on curve B-163).
2. The watch answers `10 04 01` + random (16) + its public key (48).
3. `shared = ECDH(...)`. First sequence number = `shared[0:4]`. Session key = `shared[8:24] XOR auth key`.
4. Send `05` + AES(auth key, random) + AES(session key, random).
5. `10 05 01` is OK. `10 05 25` is a wrong auth key.
6. Endpoint `0000`, `03`: list of services, `04 <n u16>` and n times `<endpoint u16> <encrypted u8>`. Each endpoint has to be used the way this list says.

Endpoints used here: `0000` services, `000d` files, `003e` storage, `004b` stored data, `004f` music library, `0082` authentication, `00a0` apps. The watch lists 69 with firmware 6.6.23.1; `owk info` prints yours. Endpoint `0001` carries requests the watch makes through the phone, **with the token of your Zepp session in clear**: this library never shows it.

## Stored data (`004b`) · G

| Send | Answer |
|---|---|
| `01 <kind> <date>` | `10 01 01 <length u32> <start date>` |
| `02` | packets on `0005` (a counter byte, then data), and at the end `10 02 01 <crc32>` |
| `03 09` | `10 03 …` |

- 🔴 **`03 09` confirms and keeps the data. `03 01` confirms and DELETES it**: the phone app never receives that workout. This library cannot send `03 01`.
- Date: year u16, month, day, hour, minute, seconds (0), UTC offset in quarters of an hour. Asking with minute precision means a short workout would come back forever, so the client moves at least one minute.
- During a workout, the start date comes as zeros. There is nothing to download yet.
- Kinds used here: `05` workout summary, `06` second-by-second detail.
- Others Gadgetbridge knows, **not tried here**, and a good place to start: `01` steps and heart rate by minute, `0d` PAI, `12` and `13` stress, `25` and `26` blood oxygen, `2c` statistics, `2e` temperature, `38` breathing during sleep, `3a` resting and `3d` maximum heart rate, `48` sleep, `49` heart rate variability.

### Summary (kind `05`) · G

Two bytes of version and a protobuf. Field names are in [`protobuf.py`](../openwristkit/protobuf.py). Two additions:

- Field 21.16 is the effort (RPE) you give at the end, 1 to 10. **Z**
- Compared with Zepp's screen, on a short walk: duration, distance, speeds, average heart rate, calories and steps match.
- Seen and not understood: `location` 2, 3 and 13; `trainingEffect` 14 and 15; field 40 (1, 3, 4, 14, 15); field 44 (1 to 6). Not looked at: 6, 8, 12, 14, 15, 17 and 24 to 41.
- Field 54 is present when an external heart rate sensor was used. It holds part of its Bluetooth address: do not share raw summaries without looking.

### Detail (kind `06`) · G

Records: tag, BER length, body. Tags: 1 time, 2 GPS position, 3 GPS step, 4 event (1 start, 4 pause, 5 resume, 6 end), 5 cadence, stride and pace, 7 altitude, 8 heart rate, 11 lap, 13 temperature, 15 strength set, 20 swimming, `1f09` distance in cm. Coordinates are degrees × 3,000,000.

This watch sends the long forms: position in 28 bytes, step in 16, altitude in 7. The 8 extra bytes of a step are two floats; they look like direction and accuracy, but that is a guess.

**Laps on Zepp OS 6 have 103 bytes instead of 99.** The fields, with the new ones for strength templates:

| Offset | Bytes | Field | Source |
|---|---|---|---|
| 0, 2 | 2 each | time, lap number | G |
| 4, 5 | 1 each | kind of lap (4 in templates), average heart rate | G |
| 6, 8, 10 | 2 each | pace, kcal, distance | G |
| 16 | 4 | duration in ms | G |
| 40 | 2 | weight × 10, **in the unit of the template** (5 lb arrives as 50). The unit is not in the record | Z |
| 42 | 2 | repetitions the watch counted. Often wrong | Z |
| 51 | 1 | block: 1 warm-up, 2 training, 4 cool-down, 5 recover | Z |
| 71 | 2 | exercise id, 0 if none | Z |

## Files (`000d`, version 3) · G

1. `01` → `02 <version> <block size u16> <…u32> <n u16> <n texts>`. Kinds seen: `terminal agps notification jsapp sticky_notification nfc sport music httpproxy voicememo screenshot`, and also `sportlive` with firmware 6.6.23.1.
2. `03 <session> <address>\0 <name>\0 <length u32> <crc32 u32> 00 00` → `04 <session> <status> <offset u32>`. Status 0 is OK. **The offset lets you resume**: it is what the watch already has of a file with that length and checksum.
3. Blocks on `0023`: `12 <flags> <index> <length u16> <data>` (flags: 1 first, 2 last), split to the MTU. The watch answers each one with `13 <status> <index> …`.
4. If an answer is missing, reconnect and ask again. A second request on the same connection is refused.

The watch sends files the same way, on `0024`, and expects `13 00 <index> 01 00 00 00` for each block.

| File | Address | Source |
|---|---|---|
| Song (MP3) | `music://file?songName=<title>&singer=<artist>&end=1` | G |
| Podcast episode (Opus in Ogg) | `jsapp://file_transfer?appId=1105350&v=2&params=<JSON>` | C |
| Workout template (JSON) | `sport://file_transfer?appId=<Zepp account number>&params={}` | C |

A 321 KB song took 8.9 seconds (about 35 KB/s) next to the computer. Wi-Fi hotspot and FTP, which other models have, did not answer on this one.

### Workout templates · C

File name: `training_<sport>_<template id>_<name>.json`. The same template id replaces the template. Sports: 1 running, 21 jump rope, 24 indoor fitness, 49 HIIT, 50 core, 52 strength.

| Key of an interval | Values |
|---|---|
| `trainingType` | 0 warm-up, 1 training, 2 rest, 3 recover, 4 cool-down. ⚠ Not the numbers of the lap record |
| `intervalType`, `intervalVal` | how it ends: 0 meters, 1 seconds, 2 kcal, 3 heart rate below, 4 heart rate above, 8 button, 10 repetitions |
| `remindType` | 1 pace (s/km), 2 cadence, 3 heart rate, with `remindUpThreshold` and `remindDownThreshold` |
| `groupId`, `loopTimes` | consecutive intervals of one group repeat that many times |
| `actionType`, `actionName` | exercise. 19999 shows your own text as written, accents included |
| `strengthWeight` | `<weight × 10>-<mode>`: 1 kg, 2 lb, 3 RM, 5 body weight (`0-5`) |
| `mainPositions`, `subPositions` | muscles, numbered in left/right pairs |

The watch adds a cool-down of its own at the end, and it shows up as one more lap. The target repetitions do not come back in the workout.

**HIIT** templates (sport 49), captured and not uploaded by us: they carry `subTrainingTypeId`, 1 AMRAP (`duration` 900, no intervals), 2 Tabata (`duration` 240, `restingTime` 60, 8 intervals) or 3 EMOM (`duration` 600, `restingTime` 60, 10 intervals), and the file is named `training_49_<id>_1_<subtype>_<name>.json`. Running, jump rope, indoor fitness and core use no exercise ids: `actionType` 0.

## Storage and music (`003e`, `004f`, encrypted) · Z

| Send | Answer |
|---|---|
| `003e`: `01` | `02 <version>` |
| `003e`: `03` | `04 01 <status> <free u32> <n u16>` and n times `<kind>\0 <bytes u32>` |
| `004f`: `07 <list u32> <last id u32> <count u16>` | `08 01 <list> <last> <total u32> <n u16>` and n songs: `<id u32> <17 bytes> <title>\0 <artist>\0 <album>\0 <file>\0`. List `1000` (hex) is all the music |
| `004f`: `15 <n u16> <n ids u32>` | `16 …`. Deletes songs. The answer came without detail: read the list again |

⚠ `003e` `05` erases a **whole kind** of data. We have not sent it, and it is not implemented.

After deleting large files the watch stays silent for up to a minute.

## Apps (`00a0`, not encrypted)

- **Screenshot** · G: `03 01 01 00` + 16 zeros. The image arrives as a file (BMP).
- **Messages to an app** · C: 16 bytes, `01 01 <type u16> <watch port u16> <phone port u16> <app id u32> <0 u32>`. Types: 1 opened, 2 closed, 4 data. Data carries 66 bytes of envelope and a JSON-RPC message. The envelope: `traceId`, `parentId`, `spanId`, `seqId`, length, length again (u32 each), type (3, no answer expected), 1 (last piece), 7 times u32, content type (2, JSON), data type (0) and 10 zeros.
- **Disk** · C: when the Podcast app opens, the watch says `{"jsonrpc":"hmrpcv1","method":"device.diskInfo","params":{"free":…,"total":3554639872}}`. That total, 3.3 GiB, is what is usable of the 4 GB announced.
- **Delete a podcast episode** · C: `{"jsonrpc":"hmrpcv1","method":"deleteTask","params":{"guid":"…"}}` to app 1105350. It needs all three:
  1. ask for the app list (`02 01 01 00` + 12 zeros) and the API level (`02 01 05` + 13 zeros) after connecting; without them the watch does not say that an app was opened;
  2. wait for the person to open the Podcast app, and answer the "opened" message;
  3. then send it. There is no confirmation, but the free space goes up.

## The 69 services of this watch

Firmware 6.6.23.1; `0055`, `0056`, `0057` and `005a` were not there in 3.24.0.1, the rest did not change. `*` is encrypted. Names from Gadgetbridge, except the two in bold.

`0000` services · `0001`* requests through the phone · `0003`* Wi-Fi · `0007` calendar · `0008`* world clocks · `0009`* shortcut cards · `000a`* settings · `000b`* phone · `000d` files · `000e` weather · `000f` alarms · `0013` canned messages · `0014`* contacts · `0015` connection · `0016` steps · `0017`* user data · `0018`* vibration · `001a`* find device · `001b` music control · `001d` heart rate · `001e`* notifications · `0023`* watch faces · `0026`* menus · `0029` battery · `0033`* voice memos · `003a` logs · `003c` loyalty cards · `003e`* **storage** · `003f` morning update · `0042` GPS assistance · `0043` device data · `0046`* maps · `0047` time · `004b` stored data · `004f`* **music library** · `0082` authentication · `00a0` apps

**Nobody knows what these are**, as far as we have found: `0005` `000c`* `0011`* `0012` `001c` `001f`* `0022` `0025` `0028` `0030`* `0031` `0032` `0034` `0036`* `0037`* `0041`* `0044` `0048` `0049` `004a`* `004d`* `0050` `0051` `0052`* `0053`* `0054`* `0055` `0056` `0057`* `005a`* `0081`* `0084`*.

## Not known yet

Things we tried and did not work: the Wi-Fi hotspot (`0003`) and FTP (`0006`) of other models, no answer; opening the Podcast app from the computer, no answer, and the storage stayed silent for a minute.

Running dynamics, heart rate recovery, heart rate variability, sleep, how to delete a template, how many intervals fit in one. [How to find out](adding-features.md).
