# How a new feature is found and added

This project grows one feature at a time: something the Zepp app does, understood, checked on a real watch and written down. This is the path the podcast, template and storage features followed.

## 1. See what the app sends

You need an Android phone with Zepp and USB debugging.

1. Developer options → **Enable Bluetooth HCI snoop log**. Turn Bluetooth off and on.
2. Do **one** thing in Zepp. Write down the time, to the second, and what you did.
3. `adb bugreport report.zip`, and take `btsnoop_hci.log` out of it (usually `FS/data/log/bt/`).
4. Look:

```bash
owk capture btsnoop_hci.log                    # every message: time, direction, endpoint, size, bytes
owk capture btsnoop_hci.log --endpoint 00a0 --full
owk capture btsnoop_hci.log --files out/       # the files the phone uploaded, checksum verified
```

`->` goes to the watch, `<-` comes from it. Encrypted messages cannot be read, since the key never leaves the phone, but the endpoint, size and time still narrow it down.

🔴 **A bug report and its Bluetooth log are private**: notifications, places, health data, and possibly the token of your Zepp session. Turn the log off when you finish. Never attach one to an issue; paste only the lines you have read.

## 2. Check whether somebody already did it

[Gadgetbridge](https://codeberg.org/Freeyourgadget/Gadgetbridge) knows many endpoints. If the feature is there, port it and keep its copyright lines.

## 3. Try it, reading first

- Start with commands that only read. Before the first one that writes, know how to undo it.
- **Do not send unknown bytes to see what happens.** Some commands erase, and look a lot like the harmless ones.
- "The watch answered OK" is not "it worked". Check it another way: look at the watch, `owk screenshot`, `owk storage`, or read the list again.

## 4. Write it down

| Piece | What goes in |
|---|---|
| The module | One module per area. Building and reading bytes in plain functions, without Bluetooth, so they can be tested |
| `tests/` | The exact bytes, with invented values, and the answer in `tests/fake_watch.py` |
| `docs/protocol.md` | The format, and where it came from: **G**, **C** or **Z** |
| `README.md` and `README.es.md` | One row in the feature table, saying on which model and firmware it was checked |

From a decompiled app, only facts about the format can go in, and only after seeing them on a watch. Never code, images, exercise catalogs or texts of the app.

## 5. Send it

`python -m unittest` and `ruff check .` must pass. In the pull request, say what you checked on a real watch, on which model and firmware, and whether an AI tool helped. No serial numbers, Bluetooth addresses, account numbers or real health data, not even as an example.
