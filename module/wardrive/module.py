"""Wardriving for gothi (docs/wardriving.md, step 3): the screens. The session itself (wardrive_run.py) runs in the background, so it goes on when gothi is
closed and the screen is off; here it is started and stopped, its counters are shown, and the stored networks (wardrive_store.py) are shown and exported.
Passive only. The list of networks and places is personal data: an export is written only when asked, nothing is sent anywhere."""
import os
import sqlite3
import subprocess
import sys
import threading
import time

from gothi import keys
from gothi.apps import Message
from gothi.sensors import trace
from gothi.ui import Menu, Scene, ScrollView

import keyglyph
import wardrive_run as run
import wardrive_store as store

HERE = os.path.dirname(os.path.abspath(__file__))
LIST_MAX = 100                  # rows of the list of networks, the last heard first


def _thread(fn):
    threading.Thread(target=fn, daemon=True).start()


def run_session(command):
    """start / stop as a separate process: a fork inside gothi, which has threads and SDL, is not a good idea."""
    try:
        p = subprocess.run([sys.executable or "python3", os.path.join(HERE, "wardrive_run.py"), command], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60, start_new_session=True)
        return p.returncode
    except (OSError, subprocess.SubprocessError):
        return 1


def db_path():
    """The database the session writes: on the phone or on the memory card, by the setting (GOTHI_WARDRIVE_DB replaces it in tests)."""
    return run.db_path()


def load_rows(path=None):
    """All stored networks; [] before the first session, None when the database cannot be read (the session is writing it just now)."""
    path = path or db_path()
    if not os.path.exists(path):
        return []
    try:
        s = store.Store(path)
        try:
            return s.rows()
        finally:
            s.close()
    except sqlite3.Error:
        return None


def detail_counts(path=None):
    """(scans, sightings) stored in the detail tables, None when there are none or the database cannot be read."""
    path = path or db_path()
    try:
        s = store.Store(path)
        try:
            counts = s.counts()
        finally:
            s.close()
    except sqlite3.Error:
        return None
    return counts if counts[0] else None


def fmt_dur(seconds):
    s = max(0, int(seconds))
    return "%d:%02d:%02d" % (s // 3600, s // 60 % 60, s % 60) if s >= 3600 else "%d:%02d" % (s // 60, s % 60)


class Control:
    """What the screens know about the session: its state file once a second, and the commands to start and stop it (in a thread)."""

    def __init__(self, run_cmd=run_session, spawn=_thread, clock=time.time, pid=None):
        self.run_cmd, self.spawn, self.clock = run_cmd, spawn, clock
        self.pid = pid or run.read_pid
        self.st, self.track = {}, {}
        self.running = False
        self.busy = None                 # "starting" / "stopping" while a command runs
        self.failed = False
        self.checked = None
        self.refresh(force=True)

    def refresh(self, force=False):
        now = self.clock()
        if not force and self.checked is not None and now - self.checked < 1.0:
            return False
        self.checked = now
        self.running = self.pid() is not None
        self.st = run.read_json(run.status_file())
        self.track = run.read_json(os.path.join(run.state_dir(), "gps-track.json"))
        return True

    def start(self):
        self._go("start", "starting")

    def stop(self):
        self._go("stop", "stopping")

    def _go(self, command, busy):
        if self.busy:
            return
        self.busy, self.failed = busy, False
        self.spawn(lambda: self._cmd(command))

    def _cmd(self, command):
        try:
            self.failed = self.run_cmd(command) != 0
        finally:
            self.busy = None
            self.refresh(force=True)


class Session(Scene):
    """Start and stop (OK) and the live counters. While stopped, Up/Down set the time between two scans and Right switches A-GPS."""
    title = "Wardriving"

    def __init__(self, ctl):
        self.ctl = ctl
        self.was_running = ctl.running
        self.asking = False              # A-GPS is being switched on: it asks a server, say so first
        self.seen_new = ctl.st.get("new", 0) if ctl.running else 0

    def tick(self, now, gothi):
        self.ctl.refresh()
        new = self.ctl.st.get("new", 0)
        if self.ctl.running:
            if new > self.seen_new:
                gothi.deed("wardrive_network")          # once for what one look found, not once per network
            self.seen_new = new
        elif self.was_running and new:
            gothi.deed("wardrive_session")
        self.was_running = self.ctl.running

    def key(self, k, gothi):
        ctl = self.ctl
        if self.asking:
            if k == keys.OK:
                run.set_setting("assisted", True)
            if k in (keys.OK, keys.BACK, keys.LEFT):
                self.asking = False
        elif k == keys.OK:
            if ctl.running or ctl.busy == "stopping":
                ctl.stop()
            else:
                self.seen_new = 0
                ctl.start()
        elif k in (keys.UP, keys.DOWN) and not ctl.running and not ctl.busy:
            run.set_period(run.period() + (1 if k == keys.UP else -1))
        elif k == keys.RIGHT and not ctl.running and not ctl.busy:
            if run.assisted():
                run.set_setting("assisted", False)
            else:
                self.asking = True
        elif k in (keys.BACK, keys.LEFT):
            gothi.pop()

    def on_tap(self, x, y, gothi):
        self.key(keys.OK, gothi)

    def lines(self):
        ctl, st = self.ctl, self.ctl.st
        if self.asking:
            return ["A-GPS asks Google", "(learns your cell).", "OK = on, Back = no"]
        if ctl.running:
            place = "position ok" if st.get("fix") else "no position"
            if ctl.track.get("running") and ctl.track.get("distance") is not None:
                d = ctl.track["distance"]
                place += "  " + ("%.0f m" % d if d < 1000 else "%.2f km" % (d / 1000.0))
            if not st.get("fix"):
                place = "no GPS, %d/%d sat" % (st.get("su", 0), st.get("sv", 0))
            r = ["new %d, total %d" % (st.get("new", 0), st.get("networks", 0)), "heard now %d" % st.get("heard", 0), place]
            if not st.get("fix") and st.get("scans") and not st.get("error"):
                r.append("saved without place")
        else:
            r = ["scan every %d s" % run.period(), "may disturb Wi-Fi", "A-GPS %s" % ("on" if run.assisted() else "off")]
            if ctl.failed:
                r[1] = "no memory card" if not run.db_ready() else "it did not start"
            elif st.get("scans"):
                r[1] = "last: %d new" % st.get("new", 0)
                if st.get("fixes") == 0:
                    r[1] += ", no GPS"
        if st.get("error"):
            r.append(st["error"][:21])
        return r

    def draw(self, c, gothi):
        ctl = self.ctl
        c.text(2, 2, self.title)
        c.hline(0, 9, c.w)
        if ctl.busy:
            c.text(3, 14, "...", scale=2)
            c.text(4, 36, ctl.busy)
            return
        if self.asking:
            for i, ln in enumerate(self.lines()):
                c.text(4, 16 + i * 10, ln)
            return
        label = "stop" if ctl.running else "start"          # what OK does, shown as the key itself
        c.text(c.w - 3 - c.text_width(label), 2, label)
        keyglyph.framed = run.key_frames()
        keyglyph.draw(c, c.w - 3 - c.text_width(label) - 2 - keyglyph.width(keys.OK), 1, keys.OK)
        c.text(3, 13, "REC" if ctl.running else "STOP", scale=2)
        if ctl.running:
            el = fmt_dur(ctl.clock() - ctl.st.get("started", ctl.clock()))
            c.text(c.w - 3 - c.text_width(el), 16, el)
        hints = {} if ctl.running or ctl.failed else {0: [keys.UP, keys.DOWN], 2: [keys.RIGHT]}   # the lines a key changes
        for i, ln in enumerate(self.lines()):
            y = 28 + i * 9
            if y + 6 > c.h:
                break
            c.text(4, y, ln)
            if i in hints:
                keyglyph.draw_row(c, c.w - 3 - keyglyph.row_width(hints[i]), y - 1, hints[i])


class Settings(Scene):
    """What can be changed, one row each, with the key that changes it drawn next to it: OK switches an on/off row, Left and Right pick a value.
    Up and Down choose the row, Back leaves. The database moves between the phone and the memory card here (not while a session runs)."""
    title = "Settings"
    ROW = 12
    # (label, kind): "range" and "choice" are changed with Left / Right, "toggle" with OK
    ITEMS = [("Scan every", "range"), ("A-GPS", "toggle"), ("Detail", "toggle"), ("Database", "choice"), ("Key frames", "toggle")]
    VALUE_WIDTH = 28

    def __init__(self, ctl, spawn=_thread, move=store.move_db):
        self.ctl, self.spawn, self.move = ctl, spawn, move
        self.sel = 0
        self.top = 0                     # the first row shown (the rows do not all fit)
        self.asking = None               # "agps" or "move": a question is on the screen, OK says yes, Back no
        self.busy = False
        self.result = None               # the Message a finished move leaves for the next tick
        self.target = None

    # what each row shows
    def value(self, n):
        if n == 0:
            return "%d s" % run.period()
        if n == 1:
            return "on" if run.assisted() else "off"
        if n == 2:
            return "on" if run.detailed() else "off"
        if n == 4:
            return "on" if run.key_frames() else "off"
        if run.storage() == store.CARD_NAME:
            return "card" if store.card_present() or os.environ.get("GOTHI_WARDRIVE_DB") else "no card"
        return "phone"

    def keys_of(self, n):
        return [keys.OK] if self.ITEMS[n][1] == "toggle" else [keys.LEFT, keys.RIGHT]

    def tick(self, now, gothi):
        self.ctl.refresh()
        if self.result is not None:
            result, self.result = self.result, None
            gothi.push(result)

    def key(self, k, gothi):
        if self.busy:
            return
        if self.asking:
            if k == keys.OK:
                what, self.asking = self.asking, None
                if what == "agps":
                    run.set_setting("assisted", True)
                else:
                    self._start_move()
            elif k in (keys.BACK, keys.LEFT):
                self.asking = None
            return
        if k == keys.UP:
            self.sel = (self.sel - 1) % len(self.ITEMS)
            self._scroll(gothi.h)
        elif k == keys.DOWN:
            self.sel = (self.sel + 1) % len(self.ITEMS)
            self._scroll(gothi.h)
        elif k == keys.BACK:
            gothi.pop()
        elif k == keys.OK or (k in (keys.LEFT, keys.RIGHT) and self.ITEMS[self.sel][1] != "toggle"):
            self.change(k, gothi)

    def _scroll(self, h):
        """Keep the chosen row on the screen."""
        rows = max(1, (h - 12) // self.ROW)
        self.top = min(max(self.top, self.sel - rows + 1), self.sel)

    def on_tap(self, x, y, gothi):
        n = (y - 12) // self.ROW + self.top
        if y >= 12 and 0 <= n < len(self.ITEMS):
            self.sel = n
            self.key(keys.OK, gothi)

    def change(self, k, gothi):
        n = self.sel
        if n == 0:
            if self.ctl.running:
                return
            step = -1 if k == keys.LEFT else 1                    # OK on a range goes up and wraps round
            if k == keys.OK:
                run.set_period(run.period() + 1 if run.period() < run.PERIOD_RANGE[1] else run.PERIOD_RANGE[0])
            else:
                run.set_period(run.period() + step)
        elif n == 1:
            if run.assisted():
                run.set_setting("assisted", False)
            else:
                self.asking = "agps"
        elif n == 2:
            run.set_setting("detailed", not run.detailed())
        elif n == 4:
            run.set_setting("key_frames", not run.key_frames())
        else:
            self._choose_storage(store.INTERNAL if k == keys.LEFT else store.CARD_NAME if k == keys.RIGHT else
                                 (store.INTERNAL if run.storage() == store.CARD_NAME else store.CARD_NAME), gothi)

    def _choose_storage(self, where, gothi):
        if where == run.storage():
            return
        if self.ctl.running:
            gothi.push(Message("Database", ["stop the session", "first"]))
            return
        dst = store.path_for(where)
        if where == store.CARD_NAME and not store.card_present():
            gothi.push(Message("Database", ["no memory card"]))
            return
        src = store.path_for(run.storage())
        if not os.path.exists(src):                              # nothing to move yet
            run.set_setting("storage", where)
        elif os.path.exists(dst):                                # never overwrite: the one there is used, the other stays
            run.set_setting("storage", where)
            gothi.push(Message("Database", ["there is one already", "- it is used now,", "the other stays"]))
        else:
            self.target = where
            self.asking = "move"

    def _start_move(self):
        self.busy = True
        self.spawn(self._move)

    def _move(self):
        where, src = self.target, store.path_for(run.storage())
        try:
            self.move(src, store.path_for(where))
            run.set_setting("storage", where)
            self.result = Message("Database", ["moved to", "the memory card" if where == store.CARD_NAME else "the phone"])
        except (OSError, sqlite3.Error) as e:
            self.result = Message("Database", ["not moved:", str(getattr(e, "strerror", None) or e)[:21], "nothing was lost"])
        finally:
            self.busy = False

    def lines(self):
        """The question on the screen, if any."""
        if self.asking == "agps":
            return ["A-GPS asks Google", "(learns your cell).", "OK = on, Back = no"]
        if self.asking == "move":
            dst = "the card" if self.target == store.CARD_NAME else "the phone"
            return ["Move the database", "to " + dst + "?", "OK = move, Back = no"]
        return []

    def draw(self, c, gothi):
        c.text(2, 2, self.title)
        c.hline(0, 9, c.w)
        if self.busy:
            c.text(3, 14, "...", scale=2)
            c.text(4, 36, "moving")
            return
        if self.asking:
            for i, ln in enumerate(self.lines()):
                c.text(4, 16 + i * 10, ln)
            return
        keyglyph.framed = run.key_frames()
        rows = max(1, (c.h - 12) // self.ROW)
        self._scroll(c.h)
        for n in range(self.top, min(len(self.ITEMS), self.top + rows)):
            label, kind = self.ITEMS[n]
            y = 12 + (n - self.top) * self.ROW
            ink = 0 if n == self.sel else 1
            if n == self.sel:
                c.box(0, y - 1, c.w, self.ROW - 1)
            c.text(4, y + 2, label, v=ink)
            glyphs, value = self.keys_of(n), self.value(n)
            right = c.w - 4
            if kind == "toggle":
                keyglyph.draw(c, right - keyglyph.width(keys.OK), y + 1, keys.OK, ink)
                right -= keyglyph.width(keys.OK) + 3
                c.text(right - c.text_width(value), y + 2, value, v=ink)
            else:
                left_x = right - keyglyph.row_width(glyphs) - self.VALUE_WIDTH - 4
                keyglyph.draw(c, left_x, y + 1, keys.LEFT, ink)
                keyglyph.draw(c, right - keyglyph.width(keys.RIGHT), y + 1, keys.RIGHT, ink)
                c.text(left_x + keyglyph.width(keys.LEFT) + 2 + (self.VALUE_WIDTH - c.text_width(value)) // 2, y + 2, value, v=ink)
        if len(self.ITEMS) > rows:                                   # a scroll bar, as in the menus
            bar = c.h - 12
            h = max(4, bar * rows // len(self.ITEMS))
            c.vline(c.w - 1, 11, bar)
            c.box(c.w - 2, 11 + (bar - h) * self.top // (len(self.ITEMS) - rows), 2, h)


class Statistics(ScrollView):
    title = "Statistics"

    def __init__(self):
        super().__init__()
        self.data = load_rows()

    def rows(self, gothi):
        if self.data is None:
            return ["database busy,", "open again"]
        if not self.data:
            return ["nothing stored yet"]
        s = store.stats(self.data)
        r = ["networks %d" % s["count"], "with position %d" % s["placed"], "hidden %d" % s["hidden"],
             "open %d (%d%%)" % (s["open"], round(100.0 * s["open"] / s["count"])), ("bar", s["open"] / s["count"])]
        if s["strongest"] is not None:
            r.append("strongest %d dBm" % s["strongest"])
        scans = detail_counts()
        if scans:
            r.append("scans %d, seen %d" % scans)
        r.append("by security:")
        r += [" %s %d" % (k, v) for k, v in sorted(s["security"].items(), key=lambda kv: (-kv[1], kv[0]))]
        r.append("by channel:")
        top = max(s["channels"].values())
        for ch, n in sorted(s["channels"].items()):
            r += [" ch %d: %d" % (ch, n), ("bar", n / top)]
        return r


def growth(rows, started, until, width):
    """The number of networks first seen since `started`, as `width` values from `started` to `until`."""
    first = sorted(r["first_seen"] for r in rows if r["first_seen"] >= int(started))
    span = max(1.0, until - started)
    out, i = [], 0
    for x in range(width):
        t = started + span * (x + 1) / width
        while i < len(first) and first[i] <= t:
            i += 1
        out.append(i)
    return out


class Growth(Scene):
    """How the number of new networks grew during the last (or the running) session."""
    title = "New networks"
    WIDTH = 120

    def __init__(self, ctl):
        self.ctl = ctl
        self.values, self.span = [], 0
        self.loaded = None

    def tick(self, now, gothi):
        self.ctl.refresh()
        if self.loaded is None or (self.ctl.running and now - self.loaded >= 5):
            self.load(now)

    def load(self, now):
        self.loaded = now
        st, rows = self.ctl.st, load_rows()
        if rows is None or not st.get("started"):
            return
        until = self.ctl.clock() if self.ctl.running else st.get("updated", st["started"])
        self.span = until - st["started"]
        self.values = growth(rows, st["started"], until, self.WIDTH)

    def key(self, k, gothi):
        if k in (keys.BACK, keys.LEFT, keys.OK):
            gothi.pop()

    def on_tap(self, x, y, gothi):
        gothi.pop()

    def draw(self, c, gothi):
        if self.loaded is None:
            self.load(self.ctl.clock())
        c.text(2, 2, self.title)
        c.hline(0, 9, c.w)
        if not self.values:
            c.text(4, 20, "no session yet")
            return
        top = max(1, self.values[-1])
        trace(c, self.values, 4, 20, c.w - 8, c.h - 30, 0, top)
        c.text(4, 12, "%d" % self.values[-1])
        d = fmt_dur(self.span)
        c.text(c.w - 3 - c.text_width(d), c.h - 7, d)


def name_of(r):
    return r["ssid"] or "(hidden)"


class Detail(ScrollView):
    def __init__(self, r):
        super().__init__()
        self.r = r
        self.title = name_of(r)[:20]

    def rows(self, gothi):
        r = self.r
        stamp = lambda t: time.strftime("%d.%m. %H:%M", time.localtime(t))
        out = [r["bssid"], "%s, channel %d" % (r["security"], r["channel"])]
        if r["best_signal"] is not None:
            out.append("best %d dBm" % r["best_signal"])
        if r["lat"] is None:
            out.append("no position")
        else:
            out.append("position stored" if r["accuracy"] is None else "position +-%.0f m" % r["accuracy"])
        out += ["seen %d times" % r["seen"], "first " + stamp(r["first_seen"]), "last  " + stamp(r["last_seen"])]
        return out


class Networks(Menu):
    """The stored networks, the last heard first; OK shows one."""

    def __init__(self):
        rows = load_rows()
        if rows is None:
            items = [("busy, open again", lambda g: Message("Networks", ["the session is", "writing just now"]))]
        else:
            rows.sort(key=lambda r: (-r["last_seen"], name_of(r)))
            items = [(name_of(r)[:19], lambda g, r=r: Detail(r)) for r in rows[:LIST_MAX]]
        super().__init__("Networks", items or [("none yet", lambda g: Message("Networks", ["nothing stored:", "start a session"]))])


def export(kind, gothi, folder=None, clock=time.time):
    """Write the stored networks as "csv" (WiGLE) or "kml" next to the database; returns the message to show."""
    rows = load_rows()
    if rows is None:
        return Message("Export", ["database busy,", "try again"])
    placed = [r for r in rows if r["lat"] is not None]
    if not placed:
        return Message("Export", ["no network with a", "position yet"])
    folder = folder or os.path.dirname(db_path())
    name = "wardrive-%s.%s" % (time.strftime("%Y%m%d-%H%M", time.localtime(clock())), kind)
    text = store.wigle_csv(rows) if kind == "csv" else store.kml(rows)
    try:
        with open(os.path.join(folder, name), "w", encoding="utf-8") as f:
            f.write(text)
    except OSError as e:
        return Message("Export", ["cannot write:", str(e.strerror)[:21]])
    gothi.deed("wardrive_export")
    return Message("Saved", [name[:9], name[9:], "%d networks" % len(placed), "in MyDocs/gothi/", "wardrive/", "personal data!"])


def create(module):
    ctl = Control()
    menu = Menu("Wardriving", [
        ("Session", lambda g: Session(ctl)),
        ("Settings", lambda g: Settings(ctl)),
        ("Statistics", lambda g: Statistics()),
        ("New networks", lambda g: Growth(ctl)),
        ("Networks", lambda g: Networks()),
        ("Export", lambda g: Menu("Export", [("WiGLE CSV", lambda g: export("csv", g)), ("KML map", lambda g: export("kml", g))])),
    ])
    menu.deed_name = module.deed
    return menu
