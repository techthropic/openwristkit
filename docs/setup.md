# Setting it up

Linux with BlueZ, Python 3.11 or newer, Bluetooth, `ffmpeg` if you want podcasts, and the watch already working with the Zepp app.

## Install

```bash
git clone https://github.com/techthropic/openwristkit && cd openwristkit
pipx install '.[mqtt,png]'
mkdir -p ~/.config/openwristkit && cp config.example.toml ~/.config/openwristkit/config.toml
```

Without pipx, install it in `.venv` as the README says, and make it reachable: `mkdir -p ~/.local/bin && ln -s "$PWD/.venv/bin/owk" ~/.local/bin/owk`.

Put the Bluetooth address of your watch in `config.toml` (Zepp → Profile → your watch).

## The auth key

The watch only talks to who knows its key. The Zepp servers create it when you pair the watch with the app, and there are two ways to get yours:

**a) With this tool, without giving your password to anybody.** Needs an Android phone with USB debugging. Zepp for Android (seen in 10.9) writes its requests to the system log, session token included.

1. Open Zepp and pull down to sync.
2. `(umask 077; adb logcat -d > zepp-log.txt)`
3. `owk get-key zepp-log.txt --user-id NUMBER`, where NUMBER is in Zepp → Profile. If it does not find the account, try `--region`, like `us2` or `de2`.
4. **Delete `zepp-log.txt`**: whoever has it can use your Zepp account until that session expires.

It asks Zepp's own servers, one after another until one knows your account, for the list of your devices. It is an unofficial use of their service, with your own account.

**b) With [huami-token](https://codeberg.org/argrento/huami-token)**, which asks for your e-mail and password. Read what it writes to its log before sharing it.

Save the key in `~/.config/openwristkit/auth-key` if you used b). **Unpairing the watch in Zepp or resetting it changes the key.**

## Bluetooth

BlueZ 5.72 tries Bluetooth Classic with this watch and times out. If `owk pair`, below, cannot pair:

1. In `/etc/bluetooth/main.conf`, under `[General]`, set `ControllerMode = le` (keep a copy of the file).
2. `sudo systemctl restart bluetooth`

⚠ With that setting, that Bluetooth adapter stops working with **Classic devices: headphones, keyboards, speakers**. A separate USB adapter, or a small server, avoids the problem. To undo it, restore the file and restart the service.

## Pair

Turn Bluetooth **off on the phone**, put the watch next to the computer and run:

```bash
owk pair      # accept the number on the watch
owk info      # connected and authenticated
```

If it fails, check that the phone's Bluetooth is really off, and see [Bluetooth](#bluetooth). `owk pair --again` starts over.

The phone keeps its own pairing. After this, BlueZ connects to the watch by itself whenever it can, and **while it does, the phone cannot**. To give the watch back to the phone: `bluetoothctl disconnect AA:BB:CC:DD:EE:FF`, or `bluetoothctl remove` with the same address to forget it.

## Send each workout somewhere

`on_workout` in `config.toml` is a command that runs once per new workout. For Home Assistant, with an MQTT broker and its MQTT integration already working:

1. `on_workout = ["python3", "/full/path/openwristkit/examples/home-assistant/publish.py"]`
2. Its settings, in `~/.config/openwristkit/hooks.env`, one `NAME=value` per line: `MQTT_HOST`, `MQTT_USER`, `MQTT_PASSWORD`. Then `chmod 600` that file.
3. Try it with the last workout you downloaded: `(set -a; . ~/.config/openwristkit/hooks.env; owk send)`. Repeat it after changing a setting. In a normal sync, a command that fails is tried again the next time.
4. Add [`dashboard.yaml`](../examples/home-assistant/dashboard.yaml), or the small [`dashboard-simple.yaml`](../examples/home-assistant/dashboard-simple.yaml), to a dashboard; the first lines of each say how and which cards it needs. The map needs `ROUTE=1`.

The [uploaders](../examples/uploaders) work the same way; each one says at the top which names it needs. The timer below reads the same file.

## Podcasts from Audiobookshelf

Create an API key in Audiobookshelf, save it in `~/.config/openwristkit/audiobookshelf-token` with `chmod 600`, and fill in `[audiobookshelf]` in `config.toml`. `owk podcast bridge --dry-run` says what it would upload.

## Leave it running

```bash
mkdir -p ~/.config/systemd/user && cp examples/systemd/*sync* ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now openwristkit-sync.timer
loginctl enable-linger            # so it also runs when you are not logged in
```

For podcasts at night, do the same with the two `openwristkit-podcasts` files.

The units expect `owk` in `~/.local/bin`, where pipx puts it. To use Zepp, stop the timer first: `systemctl --user stop openwristkit-sync.timer`.

## When it fails

| It says | Usually |
|---|---|
| could not connect | the phone has the watch, it is too far, or see [Bluetooth](#bluetooth) |
| the watch rejected the auth key | wrong watch, or it was reset or paired again: get the key again |
| the link broke | distance. Even a piece of furniture two meters away was enough for us |
| another openwristkit command is using the watch | wait: one at a time |
