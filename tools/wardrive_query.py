#!/usr/bin/env python3
"""Ask questions of a gothi-wardrive database on the PC (copy ~/MyDocs/gothi/wardrive/wardrive.db from the phone). Read-only, standard library only.

    wardrive_query.py wardrive.db stats
    wardrive_query.py wardrive.db find --ssid '^cafe' --security OPEN --since 2026-12-16
    wardrive_query.py wardrive.db find --near 50.0,15.0,300 --format csv > near.csv
    wardrive_query.py wardrive.db find --vendor 'tp-link|d-link' --security OPEN
    wardrive_query.py wardrive.db locate --track tracks/*.jsonl --min-sightings 3
    wardrive_query.py wardrive.db weak
    wardrive_query.py wardrive.db dups --min-aps 3
    wardrive_query.py wardrive.db sql "SELECT channel, COUNT(*) FROM networks GROUP BY 1"

Filters (see --help of find) are the same in every command, and in wardrive_map.py. Output: --format table (default), csv or json.
Names and positions are personal data: keep the output private."""
import argparse
import csv
import json
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import locate  # noqa: E402
import oui  # noqa: E402
import wardrive_data as wd  # noqa: E402

WEAK = ("OPEN", "WEP", "WPA")  # no encryption, a broken one, and WPA alone (TKIP only)


def out(rows, headers, fmt, file=None):
    """rows: list of lists. The table is aligned; csv and json carry the same columns."""
    file = file or sys.stdout
    if fmt == "json":
        json.dump([dict(zip(headers, r)) for r in rows], file, ensure_ascii=False, indent=1)
        file.write("\n")
    elif fmt == "csv":
        w = csv.writer(file)
        w.writerow(headers)
        w.writerows(rows)
    else:
        cells = [[("" if c is None else str(c)) for c in r] for r in rows]
        widths = [max([len(h)] + [len(r[i]) for r in cells]) for i, h in enumerate(headers)]
        file.write("  ".join(h.ljust(w) for h, w in zip(headers, widths)).rstrip() + "\n")
        for r in cells:
            file.write("  ".join(c.ljust(w) for c, w in zip(r, widths)).rstrip() + "\n")


def net_row(r):
    return [r["bssid"], oui.vendor(r["bssid"]), r["ssid"] or "(hidden)", r["security"], r["channel"], r["best_signal"],
            None if r["accuracy"] is None else round(r["accuracy"]),
            r["seen"], wd.fmt_time(r["first_seen"]), wd.fmt_time(r["last_seen"]),
            r["lat"], r["lon"]]


NET_HEADERS = ["bssid", "vendor", "ssid", "security", "channel", "signal", "accuracy_m", "seen", "first", "last", "lat", "lon"]
SORTS = {"last": "last_seen DESC", "first": "first_seen ASC", "signal": "best_signal DESC", "seen": "seen DESC",
         "ssid": "ssid COLLATE NOCASE ASC", "accuracy": "accuracy ASC"}


def cmd_find(con, a):
    rows = wd.select(con, a, order=SORTS[a.sort], limit=a.limit or None)
    out([net_row(r) for r in rows], NET_HEADERS, a.format)
    if a.format == "table":
        print("%d network(s)" % len(rows), file=sys.stderr)


def cmd_stats(con, a):
    rows = wd.select(con, a)
    n = len(rows)

    def count(key):
        d = {}
        for r in rows:
            d[key(r)] = d.get(key(r), 0) + 1
        return sorted(d.items(), key=lambda kv: (-kv[1], str(kv[0])))
    placed = [r for r in rows if r["lat"] is not None]
    summary = [
        ["networks", n],
        ["with a position", len(placed)],
        ["without a position", n - len(placed)],
        ["hidden", sum(1 for r in rows if not r["ssid"])],
        ["open", sum(1 for r in rows if r["security"] == "OPEN")],
        ["heard once", sum(1 for r in rows if r["seen"] == 1)],
    ]
    sig = [r["best_signal"] for r in placed if r["best_signal"] is not None]
    if sig:
        summary += [["strongest signal dBm", max(sig)], ["mean best signal dBm", round(sum(sig) / len(sig))]]
    acc = sorted(r["accuracy"] for r in placed if r["accuracy"] is not None)
    if acc:
        summary += [["accuracy median m", round(acc[len(acc) // 2])], ["accuracy over 100 m", sum(1 for x in acc if x > 100)]]
    sections = [("summary", ["what", "value"], summary),
                ("by security", ["security", "networks"], count(lambda r: r["security"])),
                ("by channel", ["channel", "networks"], count(lambda r: r["channel"])),
                ("by vendor", ["vendor", "networks"], count(lambda r: oui.vendor(r["bssid"]) or "(unknown)")[:a.top]),
                ("by day first heard", ["day", "networks"], sorted(count(lambda r: wd.fmt_time(r["first_seen"])[:10])))]
    if a.format == "json":
        json.dump({t: [dict(zip(h, r)) for r in rs] for t, h, rs in sections}, sys.stdout, indent=1)
        print()
        return
    for title, headers, rs in sections:
        if a.format == "csv":
            print("# " + title)
        else:
            print("\n" + title)
        out([list(r) for r in rs], headers, a.format)


def cmd_weak(con, a):
    a.security = [s for s in (a.security or WEAK) if s in WEAK] or list(WEAK)
    rows = wd.select(con, a, order="security, ssid COLLATE NOCASE")
    out([net_row(r) for r in rows], NET_HEADERS, a.format)
    if a.format == "table":
        by = {}
        for r in rows:
            by[r["security"]] = by.get(r["security"], 0) + 1
        print("%d network(s): %s" % (len(rows), ", ".join("%s %d" % kv for kv in sorted(by.items())) or "none"), file=sys.stderr)


def cmd_dups(con, a):
    """The same name on several access points: one network with many APs, or a common default name."""
    groups = {}
    for r in wd.select(con, a):
        if r["ssid"]:
            groups.setdefault(r["ssid"], []).append(r)
    rows = []
    for ssid, g in groups.items():
        if len(g) < a.min_aps:
            continue
        pos = [(r["lat"], r["lon"]) for r in g if r["lat"] is not None]
        span = None
        if len(pos) > 1:
            span = round(wd.distance_m(min(p[0] for p in pos), min(p[1] for p in pos), max(p[0] for p in pos), max(p[1] for p in pos)))
        rows.append([ssid, len(g), span, ", ".join(sorted({r["security"] for r in g}))])
    rows.sort(key=lambda r: (-r[1], r[0].lower()))
    out(rows, ["ssid", "access_points", "span_m", "security"], a.format)


def estimates(con, a):
    """(rows of the networks, {bssid: Estimate}) for the filters and the options of locate; needs the detail tables."""
    if not wd.has_detail(con):
        raise ValueError("this database has no sightings (it is from before gothi-wardrive 0.4, or the detail was switched off)")
    rows = {r["bssid"]: r for r in wd.select(con, a)}
    obs = wd.observations(con, a)
    if a.track:
        track = locate.load_track(a.track)
        obs = {b: locate.fill_from_track(o, track, a.max_gap) for b, o in obs.items()}
    found = {}
    for bssid, o in obs.items():
        e = locate.estimate(o, a.method, a.max_eph, a.max_speed, a.top or None, a.gamma)
        if e is not None and sum(1 for x in o if x.lat is not None and x.signal is not None) >= a.min_sightings:
            found[bssid] = e
    return rows, found


def cmd_locate(con, a):
    """A better place for each network from all its sightings, with how far it moved from the stored one and how uncertain it is."""
    rows, found = estimates(con, a)
    table = []
    for bssid, e in sorted(found.items(), key=lambda kv: (rows[kv[0]]["ssid"].lower(), kv[0])):
        r = rows[bssid]
        shift = None if r["lat"] is None else round(wd.distance_m(r["lat"], r["lon"], e.lat, e.lon))
        table.append([bssid, oui.vendor(bssid), r["ssid"] or "(hidden)", round(e.lat, 6), round(e.lon, 6), round(e.radius_m), e.n, shift])
    out(table, ["bssid", "vendor", "ssid", "lat", "lon", "radius_m", "sightings", "shift_m"], a.format)
    if a.format == "table":
        shifts = sorted(r[7] for r in table if r[7] is not None)
        print("%d network(s) placed%s" % (len(table), ", median shift %d m from the stored place" % shifts[len(shifts) // 2] if shifts else ""), file=sys.stderr)


def cmd_sql(con, a):
    try:
        cur = con.execute(a.query)
    except sqlite3.Error as e:
        sys.exit("error: %s" % e)
    headers = [d[0] for d in cur.description or []]
    out([list(r) for r in cur.fetchall()], headers, a.format)


def locate_args(p, track=True):
    """The options that say how a place is worked out; shared with wardrive_map.py (--estimate)."""
    g = p.add_argument_group("how to place a network")
    g.add_argument("--method", choices=locate.METHODS, default="centroid", help="centroid (default): weighted mean of the loudest sightings; strongest: the loudest one")
    g.add_argument("--top", type=int, default=5, metavar="N", help="centroid of the N loudest sightings (default 5, 0 = all)")
    g.add_argument("--gamma", type=float, default=1.0, help="weight = power ** gamma (default 1)")
    g.add_argument("--max-eph", type=float, metavar="M", help="drop sightings whose GPS error is larger or unknown")
    g.add_argument("--max-speed", type=float, metavar="MS", help="drop sightings taken faster than this (m/s)")
    g.add_argument("--min-sightings", type=int, default=1, metavar="N", help="place only networks with at least N sightings that have a position")
    if track:
        g.add_argument("--track", nargs="*", default=[], metavar="JSONL", help="gothi-gps tracks that give a position to scans made without a fix")
    g.add_argument("--max-gap", type=float, default=10.0, metavar="S", help="a track point further away in time than this is not used (default 10 s)")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0],
                                 epilog="Run '<command> --help' for the filters.")
    ap.add_argument("db", help="wardrive.db copied from the phone")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p, filters=True):
        p.add_argument("--format", choices=("table", "csv", "json"), default="table")
        if filters:
            wd.add_filter_args(p)
        return p
    p = common(sub.add_parser("find", help="list the networks that match the filters"))
    p.add_argument("--sort", choices=sorted(SORTS), default="last")
    p.add_argument("--limit", type=int, default=0, help="at most N rows (default all)")
    p.set_defaults(run=cmd_find)
    p = common(sub.add_parser("stats", help="counts by security, channel, vendor and day, positions, signal"))
    p.add_argument("--top", type=int, default=15, metavar="N", help="how many vendors to list (default 15)")
    p.set_defaults(run=cmd_stats)
    common(sub.add_parser("weak", help="open, WEP and WPA-only networks")).set_defaults(run=cmd_weak)
    p = common(sub.add_parser("locate", help="place the networks from all their sightings (needs gothi-wardrive 0.4 data)"))
    locate_args(p)
    p.set_defaults(run=cmd_locate)
    p = common(sub.add_parser("dups", help="the same name on several access points"))
    p.add_argument("--min-aps", type=int, default=2, metavar="N")
    p.set_defaults(run=cmd_dups)
    p = common(sub.add_parser("sql", help="a SELECT of your own on the table networks"), filters=False)
    p.add_argument("query")
    p.set_defaults(run=cmd_sql)
    a = ap.parse_args(argv)
    con = None
    try:
        con = wd.open_db(a.db)
        a.run(con, a)
    except (sqlite3.Error, OSError, ValueError) as e:
        sys.exit("error: %s" % e)
    except BrokenPipeError:
        pass
    finally:
        if con is not None:
            con.close()


if __name__ == "__main__":
    main()
