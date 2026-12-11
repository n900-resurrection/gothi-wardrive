# gothi-wardrive

A module for [gothi](https://github.com/n900-resurrection/n900-gothi) on the Nokia N900: it records the Wi-Fi networks you pass, each with the place where
its signal was the strongest. **Passive only**: it lists what access points announce, never connects, never sends anything and never uploads.

Status: the store, the exports (WiGLE CSV, KML) and the background session work; **there are no screens yet** (see the issues). Not yet tried outdoors.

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
