#!/usr/bin/env python3
"""Draw a gothi-wardrive database on a map: one self-contained HTML file.

Filters are those of wardrive_query.py (--ssid, --security, --since, --near ...).
Run it on the PC with the database copied from the phone
(~/MyDocs/gothi/wardrive/wardrive.db); standard library only.

    python3 tools/wardrive_map.py wardrive.db -o map.html
    python3 tools/wardrive_map.py wardrive.db -o map.html --serve
    python3 tools/wardrive_map.py wardrive.db -o map.html --serve --track private/wardrive/tracks/*.jsonl --min-signal -85

The page loads Leaflet and the OpenStreetMap tiles from the internet when you
open it (the browser fetches them, nothing is sent from this script). OpenStreetMap
blocks pages opened from a file, so use --serve: it serves the page on
127.0.0.1 only, until Ctrl+C, and opens the browser. The file
holds personal data (positions, SSIDs): keep it private.
"""
import argparse
import json
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import oui  # noqa: E402
import wardrive_data as wd  # noqa: E402
import wardrive_query as wq  # noqa: E402

COLORS = {"OPEN": "#d62728", "WEP": "#ff7f0e", "WPA": "#bcbd22", "WPA2": "#2ca02c",
          "WPA/WPA2": "#17becf", "WPA2 EAP": "#1f77b4", "WPA/WPA2 EAP": "#9467bd"}


def load(con, args, estimate=False):
    """The networks with a position that pass the filters, as the rows the page draws, and the number of all networks.

    With ``estimate`` the places are worked out from all the sightings (see locate.py and the options of ``wardrive_query.py locate``) and the circle of
    a network is the spread of its sightings; otherwise they are the places stored by the phone and the circle is the GPS error of the fix."""
    nets = []
    total = con.execute("SELECT COUNT(*) FROM networks").fetchone()[0]
    if estimate:
        rows, found = wq.estimates(con, args)
        for bssid, e in found.items():
            r = rows[bssid]
            nets.append([round(e.lat, 6), round(e.lon, 6), r["ssid"], bssid, r["security"], r["channel"], r["best_signal"], round(e.radius_m), r["seen"],
                         wd.fmt_time(r["first_seen"]), wd.fmt_time(r["last_seen"]), oui.vendor(bssid), e.n])
        return nets, total
    for r in wd.select(con, args, positioned=True):
        nets.append([round(r["lat"], 6), round(r["lon"], 6), r["ssid"], r["bssid"], r["security"], r["channel"], r["best_signal"],
                     None if r["accuracy"] is None else round(r["accuracy"]), r["seen"],
                     wd.fmt_time(r["first_seen"]), wd.fmt_time(r["last_seen"]), oui.vendor(r["bssid"]), None])
    return nets, total


def load_track(paths):
    lines = []
    for path in paths:
        pts = []
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    p = json.loads(line)
                except ValueError:
                    continue
                if "lat" in p and "lon" in p:
                    pts.append([round(p["lat"], 6), round(p["lon"], 6)])
        if pts:
            lines.append(pts)
    return lines


PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Wardriving map</title>
<link rel="icon" href="data:,">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<style>html,body,#map{height:100%;margin:0}
.info{background:#fffe;padding:6px 10px;border-radius:4px;font:13px sans-serif;line-height:1.5}
.info i{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:5px}
.info label{cursor:pointer;display:block}</style></head><body><div id="map"></div>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script>
var NETS = __NETS__, TRACKS = __TRACKS__, COLORS = __COLORS__, TOTAL = __TOTAL__;
var map = L.map('map', {preferCanvas: true});
// OpenStreetMap's tile server refuses pages opened from a file (no Referer, "Access blocked"):
// open the page through http://, see --serve.
L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',
  {maxZoom: 19, attribution: '&copy; OpenStreetMap contributors'}).addTo(map);
function esc(s){return String(s).replace(/[&<>"']/g, function(c){
  return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];});}
var groups = {}, counts = {}, bounds = [];
NETS.forEach(function(n){
  var sec = n[4], col = COLORS[sec] || '#7f7f7f';
  var g = groups[sec] || (groups[sec] = L.layerGroup()); counts[sec] = (counts[sec] || 0) + 1;
  var m = L.circleMarker([n[0], n[1]], {radius: 4 + Math.max(0, Math.min(5, (n[6] + 90) / 8)),
    color: col, weight: 1, fillColor: col, fillOpacity: 0.55});
  m.bindPopup('<b>' + (n[2] ? esc(n[2]) : '<i>hidden</i>') + '</b><br>' + esc(n[3]) +
    '<br>' + esc(sec) + ', channel ' + n[5] + '<br>best signal ' + n[6] + ' dBm' +
    '<br>position accuracy ' + (n[7] === null ? '?' : n[7] + ' m') +
    '<br>seen ' + n[8] + 'x<br>' + n[9] + ' &ndash; ' + n[10] +
    (n[11] ? '<br>made by ' + esc(n[11]) : '') + (n[12] ? '<br>placed from ' + n[12] + ' sightings' : ''));
  if (n[7]) m.on('popupopen', function(){ this._acc = L.circle([n[0], n[1]], {radius: n[7],
    color: col, weight: 1, fill: false, dashArray: '4'}).addTo(map); })
   .on('popupclose', function(){ if (this._acc) map.removeLayer(this._acc); });
  g.addLayer(m); bounds.push([n[0], n[1]]);
});
var tl = L.layerGroup();
TRACKS.forEach(function(t){ L.polyline(t, {color: '#444', weight: 2, opacity: 0.6}).addTo(tl); t.forEach(function(p){bounds.push(p);}); });
if (TRACKS.length) tl.addTo(map);
var ctl = L.control({position: 'topright'});
ctl.onAdd = function(){
  var d = L.DomUtil.create('div', 'info'); L.DomEvent.disableClickPropagation(d);
  var h = '<b>' + NETS.length + ' of ' + TOTAL + ' networks</b>';
  Object.keys(groups).sort().forEach(function(s){
    groups[s].addTo(map);
    h += '<label><input type="checkbox" checked data-g="' + esc(s) + '"> <i style="background:' +
      (COLORS[s] || '#7f7f7f') + '"></i>' + esc(s) + ' (' + counts[s] + ')</label>'; });
  if (TRACKS.length) h += '<label><input type="checkbox" checked data-t="1"> GPS track</label>';
  d.innerHTML = h;
  d.addEventListener('change', function(e){ var c = e.target, l = c.dataset.t ? tl : groups[c.dataset.g];
    if (c.checked) l.addTo(map); else map.removeLayer(l); });
  return d; };
ctl.addTo(map);
if (bounds.length) map.fitBounds(bounds, {padding: [20, 20]}); else map.setView([50, 15], 6);
</script></body></html>
"""


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("db", help="wardrive.db copied from the phone")
    ap.add_argument("-o", "--output", default="wardrive-map.html")
    ap.add_argument("--track", nargs="*", default=[], metavar="JSONL",
                    help="GPS track files of gothi-gps (track-*.jsonl) drawn as lines (with --estimate they also place scans made without a fix)")
    wd.add_filter_args(ap)
    ap.add_argument("--estimate", action="store_true",
                    help="place the networks from all their sightings instead of the place the phone stored (needs data of gothi-wardrive 0.4); "
                         "the --track files then also give a position to scans made without a fix")
    wq.locate_args(ap, track=False)
    ap.add_argument("--serve", nargs="?", type=int, const=8000, metavar="PORT",
                    help="serve the page on http://127.0.0.1:PORT (default 8000) and open the browser")
    a = ap.parse_args()
    try:
        con = wd.open_db(a.db)
        try:
            nets, total = load(con, a, a.estimate)
        finally:
            con.close()
        tracks = load_track(a.track)
    except (sqlite3.Error, OSError, ValueError) as e:
        sys.exit("error: %s" % e)

    def js(x):  # keep the data from closing the script element
        return json.dumps(x, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = (PAGE.replace("__NETS__", js(nets)).replace("__TRACKS__", js(tracks))
            .replace("__COLORS__", js(COLORS)).replace("__TOTAL__", str(total)))
    with open(a.output, "w", encoding="utf-8") as f:
        f.write(html)
    print("%d of %d networks with a position%s -> %s" % (len(nets), total,
          ", %d track(s)" % len(tracks) if tracks else "", a.output))
    if a.serve is not None:
        serve(a.output, a.serve)


def serve(path, port):
    import functools
    import http.server
    import os
    import shutil
    import tempfile
    import webbrowser
    with tempfile.TemporaryDirectory() as tmp:  # only the page, not the folder it lies in
        shutil.copyfile(path, os.path.join(tmp, "index.html"))
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=tmp)
        try:
            httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
        except OSError as e:
            sys.exit("error: cannot listen on port %d: %s" % (port, e))
        url = "http://127.0.0.1:%d/" % port
        print("serving %s (Ctrl+C to stop)" % url)
        webbrowser.open(url)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            httpd.server_close()


if __name__ == "__main__":
    main()
