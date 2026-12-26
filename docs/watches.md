# Which watches

**Everything in this repository was tested on one watch: the Amazfit Active 3 Premium**, with firmware 3.24.0.1, 6.6.14.5 and 6.6.23.1. No other model has been tried.

It is likely to work, at least in part, with other watches that run **Zepp OS**. The reason: [Gadgetbridge](https://gadgetbridge.org/) talks to all of these with the same protocol this project uses (its code, commit `ed37d5f`):

| Family | Models |
|---|---|
| Active | Active, Active Edge, Active Max, Active 2 (round, square, NFC), **Active 3 Premium ✅ tested** |
| Balance | Balance, Balance 2, Balance 2 XT, Balance 3, Balance Ultra |
| Bip | Bip 5, Bip 5 Unity, Bip 6, Bip Max |
| Cheetah | Cheetah (round, square), Cheetah Pro, Cheetah 2 Pro, Cheetah 2 Ultra |
| GTR and GTS | GTR 3, GTR 3 Pro, GTR 4, GTR Mini, GTS 3, GTS 4, GTS 4 Mini |
| T-Rex | T-Rex 2, T-Rex 3, T-Rex 3 Pro (44 and 48 mm), T-Rex Ultra, T-Rex Ultra 2, Falcon |
| Bands | Amazfit Band 7, Xiaomi Smart Band 7 |

What to expect on them. This is our reasoning, not a test:

| Feature | On another Zepp OS watch |
|---|---|
| Connecting, `info`, workouts | the most likely: it is the oldest and best known part |
| Laps with exercise and block | seen with 103 bytes on Zepp OS 6; older versions send 99, without those fields |
| Music | if `owk info` lists `music` under files. Models with Wi-Fi may expect it another way |
| Templates | if it lists `sport`, and the watch has templates in Zepp |
| Podcasts | if it lists `jsapp` and the watch has the Podcast app |
| Storage and list of songs | the least known: we found those messages on this model |

**Not these:** Amazfit from before Zepp OS (Bip U, GTR 2, GTS 2, T-Rex Pro and older) and Xiaomi bands from the 8 on. They speak other protocols; Gadgetbridge supports many of them.

## Tell us about yours

Start with what only reads: `owk info`, then `owk sync`. Then open a **[device report](https://github.com/techthropic/openwristkit/issues/new?template=device-report.md)**, whether it worked or not: "it does not connect" is useful too. Each report becomes a row here, with your credit if you want it. Leave out your key, addresses, serial number and routes.
