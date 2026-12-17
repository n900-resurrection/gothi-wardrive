# gothi-wardrive

A module for [gothi](https://github.com/n900-resurrection/n900-gothi) on the Nokia N900: it records the Wi-Fi networks you pass, each with the place where
its signal was the strongest. **Passive only**: it lists what access points announce, never connects, never sends anything and never uploads.

Status: the store, the exports (WiGLE CSV, KML), the background session and the screens in gothi work. Not yet tried outdoors.

In gothi: **Modules / Wardriving**.

| screen | what it does |
|---|---|
| Session | OK starts and stops; live counters. While stopped, Up / Down set the time between scans (5 to 10 s) |
| Statistics | open and hidden networks, by security, by channel, the strongest signal |
| New networks | how the number of new networks grew during the last session |
| Networks | the stored networks, the last heard first, with a detail |
| Export | WiGLE CSV or KML into `~/MyDocs/gothi/wardrive/` |

A network gets a position only when the GPS has a fix at the moment it is heard; without one the screen says so and how many satellites are used and in
view. A cold start of the GPS takes many minutes. **A-GPS** (Right on the session screen, off by default) makes it fast, but the server, `supl.google.com`,
learns the cell the phone is in; it needs a network connection when the session starts.

A scan may disturb a connected Wi-Fi. The session goes on when gothi is closed, so stop it when you are done.

From a shell:

```bash
# on the phone, as the normal user
python3 /opt/gothi/modules/wardrive/wardrive_run.py start     # also starts the GPS track recorder of gothi-gps
python3 /opt/gothi/modules/wardrive/wardrive_run.py status
python3 /opt/gothi/modules/wardrive/wardrive_run.py stop
```

The data stays in `~/MyDocs/gothi/wardrive/wardrive.db`. A list of network names with places is **personal data**: do not publish it without thinking about
whose names are in it. The design is in [docs/wardriving.md](docs/wardriving.md).

Needs `gothi` (the Wi-Fi scan and its sudo rule) and `gothi-gps` (the position). Tests: `python3 -m unittest discover -s tests` with `n900-gothi` next to this
repository, or `GOTHI_LIB` pointing at it.

MIT, see [LICENSE](LICENSE).
