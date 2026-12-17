"""Where is an access point? Estimates from the many sightings of it (the tables ``scans`` and ``sightings`` of a database of gothi-wardrive 0.4 or newer),
better than the single point "where it was loudest" that the phone keeps in ``networks``. Pure functions; standard library only.

Do not expect miracles: one pass along a street cannot tell on which side of it the access point is, and a GPS fix is wrong by tens of metres in a town. On simulated
drives the averaging gains 5 to 12 % of the error; more passes from other directions gain more (an access point heard from two crossing streets is placed far
better), and the radius that comes with every estimate says how much to trust it.

The idea: every sighting is a noisy measurement. The GPS is wrong by tens of metres (its own estimate is ``eph``) and a signal strength jumps by several dB
from one scan to the next, so the loudest scan is often not the nearest one. Averaging the positions of the strongest sightings, each weighted by how
strong it was and how good the GPS fix was, cancels much of that noise. How much better it is, is measured against simulated drives in tests/tools_test.py.

Scans made without a position (the GPS had no fix yet) can be given one afterwards from the GPX/JSONL track that the recorder of gothi-gps wrote at the
same time: :func:`load_track` and :func:`fill_from_track`."""
import json
import math
from collections import namedtuple

#: one sighting of one network: Unix time, signal (dBm), the position of the phone then (degrees, None when unknown), the GPS error estimate (m), speed (m/s)
Obs = namedtuple("Obs", "ts signal lat lon eph speed")
#: the result: position, ``radius_m`` how scattered the evidence is (an estimate of the uncertainty), ``n`` the sightings used
Estimate = namedtuple("Estimate", "lat lon radius_m n method")

METHODS = ("strongest", "centroid")
DEFAULT_EPH = 50.0          # metres: what a fix without an error estimate is trusted as
M_PER_DEG = 111320.0        # metres in a degree of latitude (a sphere is good enough at this scale)


def _usable(o, max_eph, max_speed):
    if o.lat is None or o.lon is None or o.signal is None:
        return False
    if max_eph is not None and (o.eph is None or o.eph > max_eph):
        return False
    return max_speed is None or o.speed is None or o.speed <= max_speed


def estimate(obs, method="centroid", max_eph=None, max_speed=None, top=5, gamma=1.0):
    """Estimate the position of one access point from its sightings (a list of :class:`Obs`); None if none has a position and a signal.

    ``method="strongest"`` is what the phone does: the position of the loudest sighting. ``"centroid"`` averages the ``top`` loudest ones (all when None),
    each weighted by ``(power in mW) ** gamma`` times ``1 / eph**2`` (a fix of 20 m counts 6 times as much as one of 50 m). ``gamma`` 0 ignores the signal
    strength among those chosen, 1 (the default) follows the power. On simulated drives (tests/tools_test.py) ``top=5, gamma=1`` was the best of those tried. ``max_eph`` drops sightings whose GPS error is larger
    (or unknown), ``max_speed`` (m/s) those taken while moving fast (the position then lags behind the scan).
    The radius is the weighted root mean square distance of the sightings used from the estimate: how far apart they lie."""
    if method not in METHODS:
        raise ValueError("unknown method %r, use one of %s" % (method, ", ".join(METHODS)))
    pts = [o for o in obs if _usable(o, max_eph, max_speed)]
    if not pts:
        return None
    pts.sort(key=lambda o: (-o.signal, o.ts))
    if method == "strongest":
        best = pts[0]
        return Estimate(best.lat, best.lon, best.eph if best.eph is not None else DEFAULT_EPH, 1, method)
    if top:
        pts = pts[:top]
    lat0 = sum(o.lat for o in pts) / len(pts)
    lon0 = sum(o.lon for o in pts) / len(pts)
    k = math.cos(math.radians(lat0))
    weights = [10 ** (o.signal / 10.0 * gamma) / (o.eph if o.eph else DEFAULT_EPH) ** 2 for o in pts]
    total = sum(weights)
    xs = [(o.lon - lon0) * k * M_PER_DEG for o in pts]
    ys = [(o.lat - lat0) * M_PER_DEG for o in pts]
    x = sum(w * v for w, v in zip(weights, xs)) / total
    y = sum(w * v for w, v in zip(weights, ys)) / total
    rms = math.sqrt(sum(w * ((a - x) ** 2 + (b - y) ** 2) for w, a, b in zip(weights, xs, ys)) / total)
    return Estimate(lat0 + y / M_PER_DEG, lon0 + x / (k * M_PER_DEG), rms, len(pts), method)


def load_track(paths):
    """The points ``(time, lat, lon, eph)`` of gothi-gps tracks (``track-*.jsonl``), sorted by time. Lines that are not points are skipped."""
    pts = []
    for path in paths:
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    p = json.loads(line)
                except ValueError:
                    continue
                if isinstance(p, dict) and "t" in p and "lat" in p and "lon" in p:
                    pts.append((float(p["t"]), p["lat"], p["lon"], p.get("eph")))
    pts.sort()
    return pts


def fill_from_track(obs, track, max_gap=10.0):
    """Give the sightings without a position one from the track: the straight line between the two track points around their time.

    Only when both points are at most ``max_gap`` seconds away (a longer hole in the track is not guessed across). The error estimate is the larger of the
    two points'. Returns a new list; sightings that already have a position are unchanged. ``track`` is the result of :func:`load_track`."""
    import bisect
    times = [p[0] for p in track]
    out = []
    for o in obs:
        if o.lat is not None or not track:
            out.append(o)
            continue
        i = bisect.bisect_left(times, o.ts)
        if i < len(times) and times[i] == o.ts:
            a = b = track[i]
        elif 0 < i < len(times) and o.ts - times[i - 1] <= max_gap and times[i] - o.ts <= max_gap:
            a, b = track[i - 1], track[i]
        else:
            out.append(o)
            continue
        f = 0.0 if b[0] == a[0] else (o.ts - a[0]) / (b[0] - a[0])
        eph = max(e for e in (a[3], b[3]) if e is not None) if any(e is not None for e in (a[3], b[3])) else None
        out.append(o._replace(lat=a[1] + (b[1] - a[1]) * f, lon=a[2] + (b[2] - a[2]) * f, eph=eph))
    return out
