"""Tests of the screens of module.py (session, statistics, growth, networks, export) with a fake session and made-up networks and places:
python3 -m unittest discover -s tests"""
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, "..", "module", "wardrive")
sys.path.insert(0, PATH)
GOTHI = os.environ.get("GOTHI_LIB") or os.path.join(HERE, "..", "..", "n900-gothi")
sys.path.append(GOTHI)
import wardrive_run as wr  # noqa: E402
import wardrive_store as wardrive  # noqa: E402
from gothi import keys  # noqa: E402
from gothi.canvas import Canvas  # noqa: E402

spec = importlib.util.spec_from_file_location("wardrive_module", os.path.join(PATH, "module.py"))
wm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wm)


def net(i, **kw):
    return dict({"bssid": "02:00:00:00:00:%02x" % i, "ssid": "Example-%d" % i, "signal": -50 - i, "security": "WPA2", "channel": 1 + i % 3}, **kw)


FIX = {"lat": 50.0, "lon": 15.0, "alt": 200.0, "accuracy": 9.0}


class Gothi:
    h = 64

    def __init__(self):
        self.stack, self.deeds = [], []

    def deed(self, name):
        self.deeds.append(name)

    def pop(self):
        self.stack.pop()

    def push(self, s):
        self.stack.append(s)


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.db = os.path.join(self.d, "w.db")
        old = {k: os.environ.get(k) for k in ("GOTHI_WARDRIVE_DB", "GOTHI_STATE_DIR")}
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v) for k, v in old.items()])
        os.environ["GOTHI_WARDRIVE_DB"], os.environ["GOTHI_STATE_DIR"] = self.db, self.d
        self.now = 1800000000.0
        self.running = False
        self.commands = []
        self.g = Gothi()

    def fill(self):
        s = wardrive.Store(self.db)
        s.add([net(1), net(2, security="OPEN", ssid="")], FIX, self.now)
        s.add([net(3)], None, self.now + 60)
        s.close()

    def status(self, **kw):
        wr.write_json(wr.status_file(), dict({"running": self.running, "started": self.now - 10, "updated": self.now + 100, "scans": 3, "heard": 2,
                                              "networks": 3, "placed": 2, "new": 3, "fix": True, "error": None}, **kw))

    def run_cmd(self, command):
        self.commands.append(command)
        self.running = command == "start"
        self.status()
        return 0

    def ctl(self):
        return wm.Control(run_cmd=self.run_cmd, spawn=lambda f: f(), clock=lambda: self.now, pid=lambda: 1 if self.running else None)

    def draw(self, scene):
        c = Canvas()
        scene.draw(c, self.g)
        return c


class Session(Base):
    def test_start_and_stop_and_the_deeds(self):
        ctl = self.ctl()
        s = wm.Session(ctl)
        self.assertIn("OK = start", s.lines())
        self.draw(s)
        s.key(keys.OK, self.g)
        self.now += 2
        s.tick(self.now, self.g)
        s.tick(self.now, self.g)
        self.assertEqual(self.commands, ["start"])
        self.assertEqual(self.g.deeds, ["wardrive_network"])           # once, not at every tick
        self.assertIn("new 3, total 3", s.lines())
        self.draw(s)
        s.key(keys.OK, self.g)
        self.now += 2
        s.tick(self.now, self.g)
        self.assertEqual(self.commands, ["start", "stop"])
        self.assertEqual(self.g.deeds, ["wardrive_network", "wardrive_session"])
        self.assertIn("last: 3 new", s.lines())

    def test_a_start_that_fails_is_said(self):
        ctl = self.ctl()
        ctl.run_cmd = lambda command: 1
        s = wm.Session(ctl)
        s.key(keys.OK, self.g)
        self.assertIn("it did not start", s.lines())

    def test_a_gps_is_asked_for_first_and_is_off_by_default(self):
        s = wm.Session(self.ctl())
        self.assertIn("A-GPS off (right)", s.lines())
        s.key(keys.RIGHT, self.g)
        self.assertIn("(learns your cell).", s.lines())
        self.draw(s)
        s.key(keys.BACK, self.g)                                       # no: nothing changes, the screen stays
        self.assertFalse(wr.assisted())
        s.key(keys.RIGHT, self.g)
        s.key(keys.OK, self.g)
        self.assertTrue(wr.assisted())
        self.assertEqual(self.commands, [])                            # that OK did not start a session
        s.key(keys.UP, self.g)
        self.assertTrue(wr.assisted())                                 # the period keeps the other setting
        s.key(keys.RIGHT, self.g)
        self.assertFalse(wr.assisted())

    def test_a_walk_without_gps_is_said(self):
        ctl = self.ctl()
        s = wm.Session(ctl)
        s.key(keys.OK, self.g)
        self.status(fix=False, su=1, sv=4)
        ctl.refresh(force=True)
        self.assertIn("no GPS, 1/4 sat", s.lines())
        self.assertIn("saved without place", s.lines())
        self.draw(s)
        self.running = False
        self.status(fixes=0)
        ctl.refresh(force=True)
        self.assertIn("last: 3 new, no GPS", s.lines())

    def test_the_period_is_set_while_stopped_and_stays_in_range(self):
        s = wm.Session(self.ctl())
        self.assertEqual(wr.period(), 7)
        for _ in range(9):
            s.key(keys.UP, self.g)
        self.assertEqual(wr.period(), 10)
        for _ in range(9):
            s.key(keys.DOWN, self.g)
        self.assertEqual(wr.period(), 5)
        self.assertIn("scan every 5 s", s.lines())
        self.running = True
        s.ctl.refresh(force=True)
        s.key(keys.UP, self.g)
        self.assertEqual(wr.period(), 5)


class Screens(Base):
    def test_empty(self):
        self.assertEqual(wm.Statistics().rows(self.g), ["nothing stored yet"])
        self.assertFalse(os.path.exists(self.db))                      # looking does not make the database
        n = wm.Networks()
        self.assertEqual(n.items[0][0], "none yet")
        g = wm.Growth(self.ctl())
        self.draw(g)
        self.assertEqual(g.values, [])
        self.assertEqual(wm.export("csv", self.g).title, "Export")
        self.assertEqual(self.g.deeds, [])

    def test_statistics_and_list_and_detail(self):
        self.fill()
        rows = wm.Statistics().rows(self.g)
        for r in ("networks 3", "with position 2", "hidden 1", "open 1 (33%)", " WPA2 2", "by channel:"):
            self.assertIn(r, rows)
        self.draw(wm.Statistics())
        n = wm.Networks()
        self.assertEqual([i[0] for i in n.items], ["Example-3", "(hidden)", "Example-1"])      # the last heard first
        self.draw(n)
        first = n.items[0][1](self.g).rows(self.g)
        self.assertIn("no position", first)
        self.assertIn("position +-9 m", n.items[2][1](self.g).rows(self.g))

    def test_growth_of_the_last_session(self):
        self.fill()
        self.status()
        g = wm.Growth(self.ctl())
        self.draw(g)
        self.assertEqual(len(g.values), g.WIDTH)
        self.assertEqual((g.values[0], g.values[-1]), (0, 3))
        self.assertEqual(g.values, sorted(g.values))
        self.assertEqual(wm.growth([{"first_seen": 5}], 10, 20, 4), [0, 0, 0, 0])

    def test_export(self):
        self.fill()
        for kind, mark in (("csv", "WigleWifi-1.4"), ("kml", "<Placemark>")):
            msg = wm.export(kind, self.g, clock=lambda: self.now)
            self.assertEqual(msg.title, "Saved")
            found = [f for f in os.listdir(self.d) if f.endswith("." + kind)]
            self.assertEqual(len(found), 1)
            with open(os.path.join(self.d, found[0]), encoding="utf-8") as f:
                self.assertIn(mark, f.read())
        self.assertEqual(self.g.deeds, ["wardrive_export"] * 2)

    def test_the_manifest_and_the_menu(self):
        with open(os.path.join(PATH, "module.json")) as f:
            data = json.load(f)

        class Module:
            deed = data["deed"]

        menu = wm.create(Module())
        self.assertEqual([i[0] for i in menu.items], ["Session", "Statistics", "New networks", "Networks", "Export"])
        for name, factory in [(i[0], i[1]) for i in menu.items]:
            self.draw(factory(self.g))
        self.assertIn("wardrive_network", data["deeds"])


if __name__ == "__main__":
    unittest.main()
