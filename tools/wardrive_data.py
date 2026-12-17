"""Shared part of the PC tools for a gothi-wardrive database (wardrive_query.py, wardrive_map.py): opening the database read-only
and the filters common to every command. Standard library only.

The database is the file the phone writes, ~/MyDocs/gothi/wardrive/wardrive.db, copied to the PC. It has one table, ``networks``, one row per access point:

    bssid        the MAC address of the access point, lower case ``aa:bb:cc:dd:ee:ff`` (the key)
    ssid         the network name; an empty string is a hidden network
    security     OPEN, WEP, WPA, WPA2, "WPA/WPA2", "WPA2 EAP" or "WPA/WPA2 EAP"
    channel      the Wi-Fi channel, 1 to 14
    best_signal  the strongest signal in dBm (negative; nearer 0 is stronger); belongs to the position below
    lat, lon     where the signal was the strongest, degrees; NULL when the GPS had no fix at that moment
    alt          altitude in metres, may be NULL
    accuracy     the estimated error of the position in metres (the GPS ``eph``), may be NULL
    first_seen   Unix time of the first scan that heard it, last_seen the last one
    seen         how many scans heard it

A typical use is a filter built from the command line and handed to :func:`select`::

    con = open_db("wardrive.db")
    for row in select(con, args, positioned=True, limit=10):
        print(row["ssid"], row["best_signal"])

The positions and names in the database are personal data: what these tools print or write stays on your computer."""
import math
import re
import sqlite3
from datetime import datetime

import locate
import oui

#: the columns of ``networks`` that :func:`select` returns, in this order
COLUMNS = "bssid, ssid, security, channel, best_signal, lat, lon, alt, accuracy, first_seen, last_seen, seen"


def distance_m(lat1, lon1, lat2, lon2):
    """Great-circle distance in metres between two points given in degrees (haversine formula, a sphere of the mean Earth radius).

    The error against the real ellipsoid is below 0.5 %, far less than the accuracy of a GPS position in a town. Also available in SQL as ``dist_m(lat1, lon1, lat2, lon2)``."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 12742000 * math.asin(math.sqrt(a))


def open_db(path):
    """Open the database at ``path`` read-only and return the connection (rows are ``sqlite3.Row``, so ``row["ssid"]`` works).

    Read-only twice over: the file is opened with ``mode=ro`` (a missing file is an error, never created) and ``PRAGMA query_only`` refuses writes.
    Three SQL functions are added for the filters and for your own queries: ``dist_m(lat1, lon1, lat2, lon2)`` in metres, ``regexp(pattern, text)``
    (case ignored) and ``vendor(bssid)``, the maker of the device from the offline IEEE list of ``oui.py`` (NULL when unknown, ``'(local)'`` for a locally
    administered address). Raises ``sqlite3.Error`` when the file is not a SQLite database or has no table ``networks``; the connection is closed in that case."""
    con = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA query_only=1")
    con.create_function("dist_m", 4, lambda a, b, c, d: None if None in (a, b, c, d) else distance_m(a, b, c, d))
    con.create_function("vendor", 1, oui.vendor)
    con.create_function("regexp", 2, lambda pat, s: s is not None and re.search(pat, s, re.I) is not None)
    try:
        con.execute("SELECT 1 FROM networks LIMIT 1")  # fails early when it is not a wardrive database
    except sqlite3.Error:
        con.close()
        raise
    return con


def parse_time(text):
    """Turn ``'2026-12-16'`` or ``'2026-12-16 14:30'`` (local time) into a Unix timestamp; a bare date means 00:00.

    Raises ``ValueError`` with a message that says which formats are accepted."""
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return int(datetime.strptime(text, fmt).timestamp())
        except ValueError:
            pass
    raise ValueError("bad time %r, use YYYY-MM-DD or 'YYYY-MM-DD HH:MM'" % text)


def fmt_time(ts):
    """A Unix timestamp as ``'YYYY-MM-DD HH:MM'`` in local time (the reverse of :func:`parse_time`)."""
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")


def add_filter_args(ap):
    """Add the filter options to an ``argparse`` parser, in their own group "filters".

    The options only describe the filter; :func:`build_where` and :func:`select` apply it. All given options must match (they are ANDed)."""
    g = ap.add_argument_group("filters (all must match)")
    g.add_argument("--ssid", metavar="REGEX", help="name matches the regular expression (case ignored)")
    g.add_argument("--bssid", metavar="PREFIX", help="BSSID starts with this, e.g. aa:bb:cc")
    g.add_argument("--vendor", metavar="REGEX", help="the maker of the device (offline IEEE list) matches; '^$' finds the unknown ones")
    g.add_argument("--security", action="append", metavar="TYPE",
                   help="OPEN, WEP, WPA, WPA2, 'WPA/WPA2', 'WPA2 EAP'... (repeatable)")
    g.add_argument("--channel", type=int, action="append", metavar="N", help="channel (repeatable)")
    g.add_argument("--hidden", action="store_true", help="only networks without a name")
    g.add_argument("--named", action="store_true", help="only networks with a name")
    g.add_argument("--min-signal", type=int, metavar="DBM", help="best signal >= DBM")
    g.add_argument("--min-seen", type=int, metavar="N", help="heard at least N times")
    g.add_argument("--since", metavar="TIME", help="heard on or after (YYYY-MM-DD [HH:MM], local time)")
    g.add_argument("--until", metavar="TIME", help="first heard before (YYYY-MM-DD [HH:MM]; a bare date means its end)")
    g.add_argument("--positioned", action="store_true", help="only networks with a position")
    g.add_argument("--unpositioned", action="store_true", help="only networks without a position")
    g.add_argument("--max-accuracy", type=float, metavar="M", help="position accuracy <= M metres (needs a position)")
    g.add_argument("--near", metavar="LAT,LON,M", help="position within M metres of a point")
    g.add_argument("--bbox", metavar="S,W,N,E", help="position inside the box (degrees)")


def build_where(args, positioned=False):
    """Translate the parsed filter options into ``(condition, parameters)`` for a WHERE clause; the condition is ``"1"`` when nothing is filtered.

    Every value goes through a ``?`` placeholder, never into the SQL text, so a name or an expression from the command line cannot inject SQL
    (``--bssid`` also has its ``%`` and ``_`` escaped, because it is a prefix and not a pattern).

    ``positioned=True`` demands a position whatever the options say (the map needs one); ``--max-accuracy``, ``--near`` and ``--bbox`` imply it.
    Raises ``ValueError`` for a bad ``--ssid`` or ``--vendor`` expression, ``--near``, ``--bbox``, time, or for ``--positioned`` together with ``--unpositioned``.
    ``--since`` matches a network last heard on or after the time, ``--until`` one first heard before it (a bare date means the end of that day)."""
    cond, par = [], []
    if args.ssid:
        try:
            re.compile(args.ssid)
        except re.error as e:
            raise ValueError("bad --ssid expression: %s" % e)
        cond.append("regexp(?, ssid)")
        par.append(args.ssid)
    if args.bssid:
        cond.append("lower(bssid) LIKE ? ESCAPE '\\'")
        par.append(args.bssid.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
    if args.vendor:
        try:
            re.compile(args.vendor)
        except re.error as e:
            raise ValueError("bad --vendor expression: %s" % e)
        cond.append("regexp(?, COALESCE(vendor(bssid), ''))")
        par.append(args.vendor)
    if args.security:
        cond.append("security IN (%s)" % ",".join("?" * len(args.security)))
        par += [s.upper() for s in args.security]
    if args.channel:
        cond.append("channel IN (%s)" % ",".join("?" * len(args.channel)))
        par += args.channel
    if args.hidden:
        cond.append("ssid = ''")
    if args.named:
        cond.append("ssid != ''")
    if args.min_signal is not None:
        cond.append("best_signal >= ?")
        par.append(args.min_signal)
    if args.min_seen is not None:
        cond.append("seen >= ?")
        par.append(args.min_seen)
    if args.since:
        cond.append("last_seen >= ?")
        par.append(parse_time(args.since))
    if args.until:
        end = parse_time(args.until)
        if len(args.until) == 10:
            end += 86400
        cond.append("first_seen < ?")
        par.append(end)
    if args.positioned or positioned or args.max_accuracy is not None or args.near or args.bbox:
        cond.append("lat IS NOT NULL AND lon IS NOT NULL")
    if args.unpositioned:
        cond.append("lat IS NULL")
    if args.max_accuracy is not None:
        cond.append("accuracy <= ?")
        par.append(args.max_accuracy)
    if args.near:
        try:
            lat, lon, radius = (float(x) for x in args.near.split(","))
        except ValueError:
            raise ValueError("--near wants LAT,LON,METRES")
        cond.append("dist_m(lat, lon, ?, ?) <= ?")
        par += [lat, lon, radius]
    if args.bbox:
        try:
            s, w, n, e = (float(x) for x in args.bbox.split(","))
        except ValueError:
            raise ValueError("--bbox wants SOUTH,WEST,NORTH,EAST")
        cond.append("lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?")
        par += [s, n, w, e]
    if args.positioned and args.unpositioned:
        raise ValueError("--positioned and --unpositioned exclude each other")
    return (" AND ".join(cond) or "1"), par


def select(con, args, positioned=False, order="last_seen DESC", limit=None):
    """The networks that pass the filters, as a list of ``sqlite3.Row`` with the columns of :data:`COLUMNS`.

    ``args`` is the result of parsing the options of :func:`add_filter_args`. ``order`` is an SQL ORDER BY expression, by default the last heard first;
    it is part of the SQL text, so pass only a constant of your own, never user input. ``limit`` is the largest number of rows (None for all).
    Raises ``ValueError`` as :func:`build_where` does."""
    where, par = build_where(args, positioned)
    sql = "SELECT %s FROM networks WHERE %s ORDER BY %s" % (COLUMNS, where, order)
    if limit:
        sql += " LIMIT %d" % limit
    return con.execute(sql, par).fetchall()


def has_detail(con):
    """True when the database has the tables ``scans`` and ``sightings`` (gothi-wardrive 0.4 and newer) and something in them."""
    try:
        return con.execute("SELECT 1 FROM sightings LIMIT 1").fetchone() is not None
    except sqlite3.OperationalError:
        return False


def observations(con, args, positioned=False):
    """The sightings of the networks that pass the filters, as ``{bssid: [locate.Obs, ...]}``, each list in time order.

    The filters are those of :func:`select` (they are applied to the networks); a sighting of a scan without a position has ``lat`` and ``lon`` None
    unless it is filled from a track (``locate.fill_from_track``). Needs :func:`has_detail`; without the tables it raises ``sqlite3.OperationalError``."""
    where, par = build_where(args, positioned)
    rows = con.execute(
        "SELECT g.bssid, s.ts, g.signal, s.lat, s.lon, s.eph, s.speed FROM sightings g JOIN scans s ON s.id = g.scan_id "
        "WHERE g.bssid IN (SELECT bssid FROM networks WHERE %s) ORDER BY g.bssid, s.ts" % where, par)
    out = {}
    for bssid, ts, signal, lat, lon, eph, speed in rows:
        out.setdefault(bssid, []).append(locate.Obs(ts, signal, lat, lon, eph, speed))
    return out
