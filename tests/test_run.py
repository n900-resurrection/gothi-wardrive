import io
import os
import shutil
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "module", "wardrive"))
# the library of gothi: from the repository next to this one, or GOTHI_LIB
GOTHI = os.environ.get("GOTHI_LIB") or os.path.join(HERE, "..", "..", "n900-gothi")
sys.path.append(GOTHI)
import wardrive_run as wr  # noqa: E402
import wardrive_store as wardrive  # noqa: E402

NET = {"bssid": "02:00:00:00:00:01", "ssid": "Example", "signal": -60, "security": "WPA2", "channel": 6}


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


class Fix(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        self.path = os.path.join(d, "gps-track.json")

    def write(self, **kw):
        wr.write_json(self.path, dict({"running": True, "mode": 3, "lat": 50.0, "lon": 15.0, "alt": 200.0, "accuracy": 9.0, "speed": 3.5, "su": 5,
                                       "fix_time": 100.0, "updated": 100.0}, **kw))

    def test_only_a_recent_fix_of_a_running_recorder_counts(self):
        self.assertIsNone(wr.read_fix(100, self.path))                 # no file
        self.write()
        self.assertEqual(wr.read_fix(104, self.path), {"lat": 50.0, "lon": 15.0, "alt": 200.0, "accuracy": 9.0, "speed": 3.5, "sats": 5})
        self.assertIsNone(wr.read_fix(106, self.path))                 # old, although "updated" may be rewritten
        self.write(updated=500.0)
        self.assertIsNone(wr.read_fix(500, self.path))
        self.write(mode=1)
        self.assertIsNone(wr.read_fix(100, self.path))
        self.write(running=False)
        self.assertIsNone(wr.read_fix(100, self.path))


class Loop(unittest.TestCase):
    def run_loop(self, scans, fix=None, battery=lambda: None, max_seconds=30):
        clock, store, st, saved = Clock(), wardrive.Store(":memory:"), wr.new_status(1000.0), []
        self.addCleanup(store.close)
        todo = list(scans)

        def scan():
            item = todo.pop(0) if todo else []
            if isinstance(item, Exception):
                raise item
            return item
        wr.loop(store, st, scan, lambda now: fix, lambda: False, clock, clock.sleep, lambda s: saved.append(dict(s)), battery,
                period=10, max_seconds=max_seconds)
        return st, saved, clock

    def test_scans_every_period_and_counts(self):
        st, saved, clock = self.run_loop([[NET], [NET, dict(NET, bssid="02:00:00:00:00:02")], []], {"lat": 50.0, "lon": 15.0})
        self.assertEqual((st["scans"], st["networks"], st["new"], st["placed"], st["heard"], st["fix"]), (3, 2, 2, 2, 0, True))
        self.assertEqual(clock.t, 1030.0)
        self.assertEqual(len(saved), 3)

    def test_a_failed_scan_does_not_end_the_session(self):
        st, saved, _ = self.run_loop([OSError("scan broke"), [NET]], max_seconds=20)
        self.assertEqual(saved[0]["error"], "scan broke")
        self.assertEqual((st["scans"], st["networks"], st["placed"], st["error"]), (1, 1, 0, None))

    def test_low_battery_stops(self):
        st, saved, _ = self.run_loop([[NET]], battery=lambda: wr.MIN_BATTERY - 1)
        self.assertEqual((st["scans"], st["error"]), (0, "battery low, stopped"))


class RealProcess(unittest.TestCase):
    """start, stop and status with a real fork; the scan and the GPS recorder are small scripts."""

    def setUp(self):
        d = self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        scan = os.path.join(d, "scan.py")
        with open(scan, "w") as f:
            f.write('print("""wlan0 Scan completed :\\n          Cell 01 - Address: 02:00:00:00:00:01\\n    ESSID:"Example"\\n    Encryption key:off\\n""")')
        rec = os.path.join(d, "recorder.py")
        with open(rec, "w") as f:                      # status: 1 = not running; every call is written down
            f.write("import sys\nopen(%r, 'a').write(sys.argv[1] + '\\n')\nsys.exit(1 if sys.argv[1] == 'status' else 0)\n" % os.path.join(d, "calls"))
        env = {"GOTHI_STATE_DIR": d, "GOTHI_WARDRIVE_DB": os.path.join(d, "w.db"), "GOTHI_RECORDER": rec,
               "GOTHI_SCAN_CMD": "%s %s" % (sys.executable, scan), "GOTHI_WARDRIVE_PERIOD": "1", "GOTHI_LIB": GOTHI}
        old = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v) for k, v in old.items()])
        self.addCleanup(wr.stop)

    def command(self, *args):
        import subprocess
        p = subprocess.run([sys.executable, wr.__file__] + list(args), capture_output=True, text=True, timeout=40)
        return p.returncode, p.stdout

    def test_start_status_stop(self):
        self.assertEqual(self.command("status")[0], 1)
        self.assertEqual(self.command("start")[0], 0)
        for _ in range(50):
            code, out = self.command("status")
            if "1 networks" in out:
                break
            time.sleep(0.2)
        self.assertEqual(code, 0)
        self.assertIn("running: 1 networks (1 new), 0 with a position", out)
        self.assertEqual(self.command("start")[0], 0)                  # a second start changes nothing
        self.assertEqual(self.command("stop")[0], 0)
        code, out = self.command("status")
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith("stopped:"))
        with open(os.path.join(self.d, "calls")) as f:
            self.assertEqual(f.read().split(), ["status", "start", "stop"])       # it started the recorder, so it stopped it
        s = wardrive.Store(os.environ["GOTHI_WARDRIVE_DB"])
        self.assertEqual(len(s.rows()), 1)
        s.close()


class Settings(unittest.TestCase):
    """The settings of the session: detail on by default, the database inside the phone by default, a missing card stops a start."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.env = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(self.env)))
        os.environ.pop("GOTHI_WARDRIVE_DB", None)
        os.environ["GOTHI_STATE_DIR"] = self.d
        self.card = os.path.join(self.d, "card")
        os.mkdir(self.card)
        self.old_card = wardrive.CARD
        wardrive.CARD = self.card
        self.addCleanup(setattr, wardrive, "CARD", self.old_card)

    def test_defaults(self):
        self.assertTrue(wr.detailed())
        self.assertEqual(wr.storage(), "internal")
        self.assertEqual(wr.db_path(), wardrive.default_path())
        self.assertTrue(wr.db_ready())

    def test_detail_can_be_switched_off(self):
        wr.set_setting("detailed", False)
        self.assertFalse(wr.detailed())
        wr.set_setting("detailed", True)
        self.assertTrue(wr.detailed())

    def test_card_setting_chooses_the_path_and_needs_a_mounted_card(self):
        wr.set_setting("storage", "card")
        self.assertEqual(wr.storage(), "card")
        self.assertEqual(wr.db_path(), os.path.join(self.card, "gothi", "wardrive", "wardrive.db"))
        self.assertFalse(wr.db_ready())                                # an empty mount point is not a card
        real = wardrive.os.path.ismount
        wardrive.os.path.ismount = lambda p: p == self.card
        self.addCleanup(setattr, wardrive.os.path, "ismount", real)
        self.assertTrue(wr.db_ready())

    def test_a_bad_value_means_the_phone(self):
        wr.set_setting("storage", "somewhere")
        self.assertEqual(wr.storage(), "internal")

    def test_the_test_variable_wins(self):
        wr.set_setting("storage", "card")
        os.environ["GOTHI_WARDRIVE_DB"] = "/x/y.db"
        self.assertEqual(wr.db_path(), "/x/y.db")
        self.assertTrue(wr.db_ready())

    def test_start_refuses_without_the_card_and_says_why(self):
        wr.set_setting("storage", "card")
        self.assertEqual(wr.start(), 3)
        self.assertEqual(wr.read_json(wr.status_file())["error"], "no memory card")
        self.assertIsNone(wr.read_pid())


if __name__ == "__main__":
    unittest.main()
