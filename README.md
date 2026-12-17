# gothi-wardrive

A module for [gothi](https://github.com/n900-resurrection/n900-gothi) on the Nokia N900: it records the Wi-Fi networks you pass, each with the place where
its signal was the strongest. **Passive only**: it lists what access points announce, never connects, never sends anything and never uploads.

Status: the store, the exports (WiGLE CSV, KML), the background session and the screens in gothi work. Not yet tried outdoors.

In gothi: **Modules / Wardriving**.

| screen | what it does |
|---|---|
| Session | OK starts and stops; live counters. While stopped, Up / Down set the time between scans (5 to 10 s), Right switches A-GPS; the keys are drawn next to what they change |
| Settings | scan period, A-GPS, **Detail** (every scan is stored, see below), **Database** on the phone or on the memory card, **Key frames** |
| Statistics | open and hidden networks, by security, by channel, the strongest signal |
| New networks | how the number of new networks grew during the last session |
| Networks | the stored networks, the last heard first, with a detail |
| Export | WiGLE CSV or KML into `~/MyDocs/gothi/wardrive/` |

A network gets a position only when the GPS has a fix at the moment it is heard; without one the screen says so and how many satellites are used and in
view. A cold start of the GPS takes many minutes. **A-GPS** (Right on the session screen, off by default) makes it fast, but the server, `supl.google.com`,
learns the cell the phone is in; it needs a network connection when the session starts.

**Keys on the screen.** A setting shows the key that changes it, drawn as a small key: arrows (`◄ ►`, `▲ ▼`) next to a value you pick with Left / Right (or
Up / Down), `OK` next to an on/off value that OK switches. Up / Down choose the row, Back leaves. The keys are drawn bare; Settings / **Key frames** puts a rectangle around each, like a key cap.

**Detail.** Besides the summary (one row per access point, with the place where its signal was the strongest) every scan is stored: its time and position, and
the signal of every network heard in it (tables `scans` and `sightings`; about 2 MB for a long walk). A scan made without a GPS fix is stored too, with its time,
so a computer can give it a position afterwards from the GPX/JSONL track. The detail is what [the tools on the PC](#tools-on-the-pc) place the networks from
(`locate`); without it only the single loudest point is known. It is on by default and can be switched off in Settings.

**Memory card.** Settings / Database moves the database to the card (`/media/mmc1/gothi/wardrive/`) and back: the file is copied, checked and only then
deleted from the old place, so a failure loses nothing. A database that already is at the target is used and never overwritten. With the card selected and no card in,
a session does not start (it would write to the wrong place). The GPX tracks of the recorder (gothi-gps) and the exports stay where they are.

A scan may disturb a connected Wi-Fi. The session goes on when gothi is closed, so stop it when you are done.

From a shell:

```bash
# on the phone, as the normal user
python3 /opt/gothi/modules/wardrive/wardrive_run.py start     # also starts the GPS track recorder of gothi-gps
python3 /opt/gothi/modules/wardrive/wardrive_run.py status
python3 /opt/gothi/modules/wardrive/wardrive_run.py stop
```

## Tools on the PC

Copy `wardrive.db` (and, if you like, the GPS tracks of `gothi-gps`, `~/MyDocs/gothi/tracks/*.jsonl`) from the phone. The tools in `tools/` use only the
standard library, open the database **read-only** and never touch the phone.

**`wardrive_query.py`** asks questions of the database:

```bash
python3 tools/wardrive_query.py wardrive.db stats                       # counts by security, channel, day; positions, signal, accuracy
python3 tools/wardrive_query.py wardrive.db find --ssid '^cafe' --security OPEN --since 2026-12-16
python3 tools/wardrive_query.py wardrive.db find --near 50.0,15.0,300 --format csv > near.csv
python3 tools/wardrive_query.py wardrive.db find --vendor 'tp-link|zyxel' --security OPEN   # by the maker of the device
python3 tools/wardrive_query.py wardrive.db weak                        # open, WEP and WPA-only networks
python3 tools/wardrive_query.py wardrive.db dups --min-aps 3            # one name on several access points, and how far apart they are
python3 tools/wardrive_query.py wardrive.db sql "SELECT channel, COUNT(*) FROM networks GROUP BY 1"
```

The filters are the same in every command: `--ssid REGEX`, `--bssid PREFIX`, `--vendor REGEX`, `--security`, `--channel`, `--hidden` / `--named`, `--min-signal`, `--min-seen`,
`--since` / `--until` (local time), `--positioned` / `--unpositioned`, `--max-accuracy`, `--near LAT,LON,METRES`, `--bbox S,W,N,E`; they are ANDed.
`--format table|csv|json`. `vendor(bssid)` is also an SQL function for the `sql` command. The table of `networks` is described in [docs/wardriving.md](docs/wardriving.md).

**Better places from the detail** (databases of version 0.4 and newer). `locate` works out the place of each access point from all its sightings: the average
of the five loudest, weighted by power and by how good the GPS fix was, with a radius that says how scattered the evidence is and how far it moved from the stored point.
A GPX/JSONL track gives a position to the scans that were made without a fix:

```bash
python3 tools/wardrive_query.py wardrive.db locate --track tracks/*.jsonl --min-sightings 3 --format csv > places.csv
```

Be realistic: one pass along a street cannot tell on which side of it an access point is, and a GPS fix in a town is wrong by tens of metres. On simulated drives the
averaging gains 5 to 12 % of the error; networks heard from several streets are placed much better, and the radius tells you which places to trust. The test
suite measures this against simulated drives (`tests/tools_test.py`).

**`wardrive_map.py`** draws the database on a map, with the same filters (`--estimate` draws the places of `locate` and, as circles, their radius):

```bash
python3 tools/wardrive_map.py wardrive.db -o map.html --serve --track tracks/*.jsonl --min-signal -85 --max-accuracy 60
```

`--serve` publishes the page on `http://127.0.0.1:8000/` only (until Ctrl+C) and opens the browser: OpenStreetMap does not serve tiles to a page opened from a
file. Each network is a dot coloured by its security and sized by its signal; a click shows the name, BSSID, channel, signal, how many times it was seen and,
as a circle, how accurate the position is. The panel on the right switches the security types and the track on and off. Networks without a position are
not drawn. The page loads Leaflet and the tiles from the internet; the HTML holds positions and names, so keep it private.

**Vendors, offline.** The maker of a device comes from the first bytes of its BSSID and the public list of the IEEE Registration Authority, kept in
`tools/oui.tsv.gz` (MA-L, MA-M and MA-S blocks, the longest prefix wins). A BSSID with the "locally administered" bit set, typical of the extra networks
of one access point, has no maker and shows as `(local)`. `python3 -I tools/oui_update.py` refreshes the list from `standards-oui.ieee.org` (the only
thing in the tools that uses the internet; nothing about you is sent).

Tests of the tools (pytest, a made-up database): `python3 -m pytest tests/tools_test.py` (add `--cov=tools` for the coverage).

The data stays in `~/MyDocs/gothi/wardrive/wardrive.db`. A list of network names with places is **personal data**: do not publish it without thinking about
whose names are in it. The design is in [docs/wardriving.md](docs/wardriving.md).

Needs `gothi` (the Wi-Fi scan and its sudo rule) and `gothi-gps` (the position). Tests of the module: `python3 -m unittest discover -s tests` with `n900-gothi` next to this
repository, or `GOTHI_LIB` pointing at it.

MIT, see [LICENSE](LICENSE).
