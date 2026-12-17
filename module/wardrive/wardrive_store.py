"""Wardriving, the data part (docs/wardriving.md, step 1): the store of the networks seen, the rule where a network is, statistics and the exports.
No scanning and no GPS here: the networks come as the dicts of gothi.wifi.parse_scan (the library of gothi), the position as a dict {"lat", "lon", "alt", "accuracy"} or None.

Passive only. A list of network names with places is personal data: it stays on the phone, an export is written only when asked and nothing is uploaded.

The database has two layers. `networks` is the summary, one row per access point, with the place where its signal was the strongest: what the screens and the exports
use. `scans` and `sightings` are the detail (schema version 2): one row per scan with the position of that moment, and one row per network heard in it with its signal.
From them a computer can place an access point better than "where it was loudest" (tools/wardrive_query.py locate). Both layers live in one file, which can be
on the phone or on the memory card."""
import csv
import io
import os
import shutil
import sqlite3
import time
from xml.sax.saxutils import escape

SCHEMA = """
CREATE TABLE IF NOT EXISTS networks (
    bssid TEXT PRIMARY KEY, ssid TEXT NOT NULL, security TEXT NOT NULL, channel INTEGER NOT NULL,
    best_signal INTEGER, lat REAL, lon REAL, alt REAL, accuracy REAL,
    first_seen INTEGER NOT NULL, last_seen INTEGER NOT NULL, seen INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS scans (
    id INTEGER PRIMARY KEY, ts INTEGER NOT NULL, lat REAL, lon REAL, alt REAL, eph REAL, speed REAL, sats INTEGER);
CREATE TABLE IF NOT EXISTS sightings (
    scan_id INTEGER NOT NULL, bssid TEXT NOT NULL, signal INTEGER, PRIMARY KEY (scan_id, bssid)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS sightings_bssid ON sightings (bssid);
"""
VERSION = 2          # PRAGMA user_version: 1 had only `networks`, 2 adds `scans` and `sightings`

#: the memory card of the N900 (a vfat volume, empty directory when no card is in); N900_CARD replaces it (tests, another phone)
CARD = os.environ.get("N900_CARD") or "/media/mmc1"
INTERNAL, CARD_NAME = "internal", "card"


def default_path():
    return os.path.expanduser("~/MyDocs/gothi/wardrive/wardrive.db")


def card_present():
    """True when a memory card is mounted. The empty mount point stays when the card is out, so the directory alone says nothing."""
    return os.path.ismount(CARD)


def path_for(where):
    """The place of the database: "internal" (MyDocs of the phone) or "card" (gothi/wardrive/ on the memory card)."""
    if where == CARD_NAME:
        return os.path.join(CARD, "gothi", "wardrive", "wardrive.db")
    return default_path()


def move_db(src, dst):
    """Copy the database to `dst` with the SQLite backup (safe while nothing writes), check the copy and only then delete `src`.
    Raises OSError (no space, no card, the target exists) or sqlite3.Error; the source stays whole in every case. Returns the size of the copy in bytes."""
    if os.path.exists(dst):
        raise OSError("the target exists")
    size = os.path.getsize(src)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    free = shutil.disk_usage(os.path.dirname(dst)).free
    if free < size * 1.1 + 5_000_000:
        raise OSError("not enough free space")
    tmp = dst + ".moving"
    try:
        a, b = sqlite3.connect(src), sqlite3.connect(tmp)
        try:
            a.backup(b)
            same = all(a.execute("SELECT COUNT(*) FROM " + t).fetchone() == b.execute("SELECT COUNT(*) FROM " + t).fetchone()
                       for t in ("networks", "scans", "sightings") if _has_table(a, t))
            if not same or b.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise sqlite3.DatabaseError("the copy differs from the original")
        finally:
            a.close()
            b.close()
        os.replace(tmp, dst)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    for extra in ("", "-journal", "-wal", "-shm"):
        try:
            os.remove(src + extra)
        except OSError:
            pass
    return os.path.getsize(dst)


def _has_table(con, name):
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def clean(text):
    """A network name is whatever the access point sends: control characters are taken out before it goes into a file."""
    return "".join(c for c in text if c.isprintable())


class Store:
    """One row per access point. The position of a network is the place where its signal was the strongest: nearest to where it was heard loudest.
    best_signal belongs to that position; without any position it stays empty. add() does not commit: call commit() every few seconds.
    With `detailed` every scan is also written to `scans` and `sightings` (a scan without a position too: its time lets a computer put it on the GPX track later)."""

    def __init__(self, path=None, detailed=True):
        self.detailed = detailed
        path = path or default_path()
        if path != ":memory:":
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        if self.db.execute("PRAGMA user_version").fetchone()[0] < VERSION:
            self.db.execute("PRAGMA user_version=%d" % VERSION)
            self.db.commit()

    def add(self, nets, fix=None, now=None):
        """Record one scan. Returns the number of networks that were not known before."""
        now = int(time.time() if now is None else now)
        new = 0
        for n in nets:
            row = self.db.execute("SELECT best_signal, lat FROM networks WHERE bssid=?", (n["bssid"],)).fetchone()
            ssid = clean(n.get("ssid") or "")
            if row is None:
                new += 1
                self.db.execute("INSERT INTO networks (bssid, ssid, security, channel, first_seen, last_seen, seen) VALUES (?,?,?,?,?,?,1)",
                                (n["bssid"], ssid, n["security"], n["channel"], now, now))
            else:
                # a hidden network that shows its name once keeps it
                self.db.execute("UPDATE networks SET ssid=CASE WHEN ?='' THEN ssid ELSE ? END, security=?, channel=?, last_seen=?, seen=seen+1 WHERE bssid=?",
                                (ssid, ssid, n["security"], n["channel"], now, n["bssid"]))
            signal = n.get("signal")
            if fix and (row is None or row["lat"] is None or (signal is not None and (row["best_signal"] is None or signal > row["best_signal"]))):
                self.db.execute("UPDATE networks SET best_signal=?, lat=?, lon=?, alt=?, accuracy=? WHERE bssid=?",
                                (signal, fix["lat"], fix["lon"], fix.get("alt"), fix.get("accuracy"), n["bssid"]))
        if self.detailed and nets:
            fix = fix or {}
            cur = self.db.execute("INSERT INTO scans (ts, lat, lon, alt, eph, speed, sats) VALUES (?,?,?,?,?,?,?)",
                                  (now, fix.get("lat"), fix.get("lon"), fix.get("alt"), fix.get("accuracy"), fix.get("speed"), fix.get("sats")))
            self.db.executemany("INSERT OR REPLACE INTO sightings (scan_id, bssid, signal) VALUES (?,?,?)",
                                [(cur.lastrowid, n["bssid"], n.get("signal")) for n in nets])
        return new

    def counts(self):
        """(scans, sightings) stored in the detail tables."""
        return (self.db.execute("SELECT COUNT(*) FROM scans").fetchone()[0], self.db.execute("SELECT COUNT(*) FROM sightings").fetchone()[0])

    def commit(self):
        self.db.commit()

    def close(self):
        self.db.commit()
        self.db.close()

    def rows(self):
        """All networks as dicts, the first seen first."""
        return [dict(r) for r in self.db.execute("SELECT * FROM networks ORDER BY first_seen, bssid")]


def stats(rows):
    """Counts for the statistics screen."""
    security, channels = {}, {}
    for r in rows:
        security[r["security"]] = security.get(r["security"], 0) + 1
        channels[r["channel"]] = channels.get(r["channel"], 0) + 1
    signals = [r["best_signal"] for r in rows if r["best_signal"] is not None]
    return {"count": len(rows), "placed": sum(1 for r in rows if r["lat"] is not None), "open": security.get("OPEN", 0),
            "hidden": sum(1 for r in rows if not r["ssid"]), "security": security, "channels": channels, "strongest": max(signals) if signals else None}


def auth_mode(security):
    """The security of gothi.wifi -> the capability string WiGLE uses, for example [WPA2-PSK-CCMP][ESS]. The scan does not tell the cipher."""
    if security == "OPEN":
        return "[ESS]"
    if security == "WEP":
        return "[WEP][ESS]"
    key = "EAP" if security.endswith(" EAP") else "PSK"
    return "".join("[%s-%s]" % (kind, key) for kind in security.replace(" EAP", "").split("/")) + "[ESS]"


def wigle_csv(rows, release="0.1"):
    """The WigleWifi-1.4 CSV of the networks that have a position. The format is written from memory: check it against the documentation of WiGLE before
    the first upload."""
    out = io.StringIO()
    out.write("WigleWifi-1.4,appRelease=%s,model=N900,release=Maemo5,device=RX-51,display=,board=,brand=Nokia\n" % release)
    w = csv.writer(out, lineterminator="\n")
    w.writerow("MAC,SSID,AuthMode,FirstSeen,Channel,RSSI,CurrentLatitude,CurrentLongitude,AltitudeMeters,AccuracyMeters,Type".split(","))
    for r in rows:
        if r["lat"] is None:
            continue
        w.writerow([r["bssid"], r["ssid"], auth_mode(r["security"]), time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(r["first_seen"])), r["channel"],
                    "" if r["best_signal"] is None else r["best_signal"], "%.6f" % r["lat"], "%.6f" % r["lon"],
                    "" if r["alt"] is None else round(r["alt"], 1), "" if r["accuracy"] is None else round(r["accuracy"], 1), "WIFI"])
    return out.getvalue()


def kml(rows):
    """The networks with a position as points, for a map on the computer."""
    out = ['<?xml version="1.0" encoding="UTF-8"?>', '<kml xmlns="http://www.opengis.net/kml/2.2">', "<Document>"]
    for r in rows:
        if r["lat"] is None:
            continue
        signal = "" if r["best_signal"] is None else ", %d dBm" % r["best_signal"]
        out.append("<Placemark><name>%s</name><description>%s</description><Point><coordinates>%.6f,%.6f</coordinates></Point></Placemark>"
                   % (escape(r["ssid"] or "(hidden)"), escape("%s, %s, channel %d%s" % (r["bssid"], r["security"], r["channel"], signal)), r["lon"], r["lat"]))
    out += ["</Document>", "</kml>"]
    return "\n".join(out) + "\n"
