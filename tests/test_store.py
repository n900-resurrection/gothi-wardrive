import csv
import os
import shutil
import sqlite3
import sys
import tempfile
import types
import unittest
from xml.dom import minidom

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "module", "wardrive"))
# the library of gothi: from the repository next to this one, or GOTHI_LIB
GOTHI = os.environ.get("GOTHI_LIB") or os.path.join(HERE, "..", "..", "n900-gothi")
sys.path.append(GOTHI)
import wardrive_store as wardrive  # noqa: E402
from gothi import wifi  # noqa: E402

# made-up networks and places
SCAN = '''wlan0     Scan completed :
          Cell 01 - Address: 02:00:00:00:00:01
                    ESSID:"Example Cafe"
                    Channel:6
                    Quality=60/70  Signal level=-50 dBm
                    Encryption key:off
          Cell 02 - Address: 02:00:00:00:00:02
                    ESSID:""
                    Channel:11
                    Quality=20/70  Signal level=-85 dBm
                    Encryption key:on
                    IE: IEEE 802.11i/WPA2 Version 1
'''
HERE = {"lat": 50.0, "lon": 15.0, "alt": 300.0, "accuracy": 12.0}
THERE = {"lat": 50.001, "lon": 15.001, "alt": 301.0, "accuracy": 8.0}


def net(bssid="02:00:00:00:00:01", ssid="Example", signal=-70, security="WPA2", channel=1):
    return {"bssid": bssid, "ssid": ssid, "signal": signal, "security": security, "channel": channel}


class StoreRules(unittest.TestCase):
    def setUp(self):
        self.s = wardrive.Store(":memory:")
        self.addCleanup(self.s.close)

    def one(self):
        return self.s.rows()[0]

    def test_new_networks_are_counted_once(self):
        nets = wifi.parse_scan(SCAN)
        self.assertEqual(self.s.add(nets, HERE, now=1000), 2)
        self.assertEqual(self.s.add(nets, HERE, now=1005), 0)
        r = self.one()
        self.assertEqual((r["seen"], r["first_seen"], r["last_seen"]), (2, 1000, 1005))

    def test_the_strongest_sample_says_where(self):
        self.s.add([net(signal=-70)], HERE)
        self.s.add([net(signal=-80)], THERE)
        self.assertEqual((self.one()["lat"], self.one()["best_signal"]), (50.0, -70))
        self.s.add([net(signal=-60)], THERE)
        self.assertEqual((self.one()["lat"], self.one()["best_signal"], self.one()["accuracy"]), (50.001, -60, 8.0))

    def test_without_a_position_it_is_counted_but_not_placed(self):
        self.s.add([net(signal=-40)])
        self.assertEqual((self.one()["lat"], self.one()["best_signal"]), (None, None))
        self.s.add([net(signal=-90)], HERE)                          # the first position counts, however weak
        self.assertEqual((self.one()["lat"], self.one()["best_signal"]), (50.0, -90))

    def test_a_name_seen_once_is_kept_and_cleaned(self):
        self.s.add([net(ssid="")])
        self.s.add([net(ssid="Ex\x07ample\n")])
        self.s.add([net(ssid="")])
        self.assertEqual(self.one()["ssid"], "Example")

    def test_it_survives_closing(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        path = os.path.join(d, "sub", "w.db")
        s = wardrive.Store(path)
        s.add([net()], HERE)
        s.close()
        s = wardrive.Store(path)
        self.assertEqual(len(s.rows()), 1)
        s.close()


class Detail(unittest.TestCase):
    """The scans and sightings behind the summary."""

    def setUp(self):
        self.s = wardrive.Store(":memory:")
        self.addCleanup(self.s.close)

    def sightings(self):
        return self.s.db.execute("SELECT s.ts, s.lat, s.eph, s.speed, s.sats, g.bssid, g.signal FROM scans s JOIN sightings g ON g.scan_id = s.id ORDER BY s.id, g.bssid").fetchall()

    def test_every_scan_is_one_row_and_every_network_in_it_another(self):
        a, b = net("02:00:00:00:00:01", signal=-70), net("02:00:00:00:00:02", signal=-60)
        self.s.add([a, b], dict(HERE, speed=3.0, sats=5), now=100)
        self.s.add([a], THERE, now=107)
        self.assertEqual(self.s.counts(), (2, 3))
        self.assertEqual([tuple(r) for r in self.sightings()], [
            (100, 50.0, 12.0, 3.0, 5, "02:00:00:00:00:01", -70), (100, 50.0, 12.0, 3.0, 5, "02:00:00:00:00:02", -60),
            (107, 50.001, 8.0, None, None, "02:00:00:00:00:01", -70)])

    def test_a_scan_without_a_position_is_kept_with_its_time(self):
        self.s.add([net()], None, now=500)
        self.assertEqual([tuple(r) for r in self.sightings()], [(500, None, None, None, None, "02:00:00:00:00:01", -70)])
        self.assertIsNone(self.s.rows()[0]["lat"])             # the summary still has no place

    def test_the_sightings_keep_what_the_summary_forgets(self):
        for sig, where in ((-80, HERE), (-60, THERE), (-75, HERE)):
            self.s.add([net(signal=sig)], where)
        self.assertEqual(self.s.rows()[0]["best_signal"], -60)
        self.assertEqual([r["signal"] for r in self.sightings()], [-80, -60, -75])

    def test_an_empty_scan_writes_nothing(self):
        self.s.add([], HERE)
        self.assertEqual(self.s.counts(), (0, 0))

    def test_detail_can_be_off(self):
        s = wardrive.Store(":memory:", detailed=False)
        s.add([net()], HERE)
        self.assertEqual((s.counts(), len(s.rows())), ((0, 0), 1))
        s.close()

    def test_a_signal_the_scan_did_not_give_is_stored_empty(self):
        self.s.add([dict(net(), signal=None)], HERE)
        self.assertIsNone(self.sightings()[0]["signal"])

    def test_an_old_database_is_upgraded_and_keeps_its_networks(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        path = os.path.join(d, "old.db")
        con = sqlite3.connect(path)
        con.executescript(OLD_SCHEMA)
        con.execute("INSERT INTO networks VALUES ('02:00:00:00:00:09','Old','WPA2',6,-70,50.0,15.0,1.0,9.0,10,20,3)")
        con.commit()
        con.close()
        s = wardrive.Store(path)
        self.assertEqual((len(s.rows()), s.counts()), (1, (0, 0)))
        self.assertEqual(s.db.execute("PRAGMA user_version").fetchone()[0], wardrive.VERSION)
        s.add([net()], HERE)
        self.assertEqual(s.counts(), (1, 1))
        s.close()


OLD_SCHEMA = """CREATE TABLE networks (bssid TEXT PRIMARY KEY, ssid TEXT NOT NULL, security TEXT NOT NULL, channel INTEGER NOT NULL,
    best_signal INTEGER, lat REAL, lon REAL, alt REAL, accuracy REAL, first_seen INTEGER NOT NULL, last_seen INTEGER NOT NULL, seen INTEGER NOT NULL);"""


class MoveDb(unittest.TestCase):
    """Moving the database to the memory card and back."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.src = os.path.join(self.d, "a", "w.db")
        self.dst = os.path.join(self.d, "card", "gothi", "wardrive", "w.db")
        s = wardrive.Store(self.src)
        for i in range(3):
            s.add([net("02:00:00:00:00:0%d" % i)], HERE, now=100 + i)
        s.close()

    def test_the_copy_is_complete_and_the_original_is_gone(self):
        size = wardrive.move_db(self.src, self.dst)
        self.assertEqual(size, os.path.getsize(self.dst))
        self.assertFalse(os.path.exists(self.src))
        self.assertFalse(os.path.exists(self.dst + ".moving"))
        s = wardrive.Store(self.dst)
        self.assertEqual((len(s.rows()), s.counts()), (3, (3, 3)))
        s.close()

    def test_it_refuses_to_overwrite_and_keeps_the_original(self):
        os.makedirs(os.path.dirname(self.dst))
        with open(self.dst, "w") as f:
            f.write("another database")
        with self.assertRaises(OSError):
            wardrive.move_db(self.src, self.dst)
        self.assertTrue(os.path.exists(self.src))
        with open(self.dst) as f:
            self.assertEqual(f.read(), "another database")

    def test_not_enough_space_keeps_the_original(self):
        real = shutil.disk_usage
        shutil.disk_usage = lambda p: types.SimpleNamespace(free=1000)
        self.addCleanup(setattr, shutil, "disk_usage", real)
        with self.assertRaisesRegex(OSError, "free space"):
            wardrive.move_db(self.src, self.dst)
        self.assertTrue(os.path.exists(self.src))
        self.assertFalse(os.path.exists(self.dst))

    def test_a_failing_copy_leaves_nothing_behind(self):
        real = wardrive._has_table

        def broken(con, name):
            raise sqlite3.DatabaseError("boom")
        wardrive._has_table = broken
        self.addCleanup(setattr, wardrive, "_has_table", real)
        with self.assertRaises(sqlite3.DatabaseError):
            wardrive.move_db(self.src, self.dst)
        self.assertTrue(os.path.exists(self.src))
        self.assertEqual(os.listdir(os.path.dirname(self.dst)), [])

    def test_there_and_back(self):
        wardrive.move_db(self.src, self.dst)
        wardrive.move_db(self.dst, self.src)
        s = wardrive.Store(self.src)
        self.assertEqual(len(s.rows()), 3)
        s.close()


class Where(unittest.TestCase):
    def test_paths(self):
        self.assertEqual(wardrive.path_for("internal"), wardrive.default_path())
        self.assertEqual(wardrive.path_for("nonsense"), wardrive.default_path())
        self.assertTrue(wardrive.path_for("card").startswith(wardrive.CARD + "/gothi/wardrive/"))

    def test_an_empty_mount_point_is_no_card(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        old = wardrive.CARD
        wardrive.CARD = d
        self.addCleanup(setattr, wardrive, "CARD", old)
        self.assertFalse(wardrive.card_present())


class Results(unittest.TestCase):
    def setUp(self):
        s = wardrive.Store(":memory:")
        s.add(wifi.parse_scan(SCAN), HERE, now=0)
        s.add([net("02:00:00:00:00:03", 'A,"<&>', security="WPA/WPA2 EAP")], None, now=1)
        self.rows = s.rows()
        s.close()

    def test_statistics(self):
        st = wardrive.stats(self.rows)
        self.assertEqual((st["count"], st["placed"], st["open"], st["hidden"], st["strongest"]), (3, 2, 1, 1, -50))
        self.assertEqual(st["channels"], {6: 1, 11: 1, 1: 1})
        self.assertEqual(wardrive.stats([])["strongest"], None)

    def test_auth_modes(self):
        self.assertEqual([wardrive.auth_mode(x) for x in ("OPEN", "WEP", "WPA2", "WPA/WPA2 EAP")],
                         ["[ESS]", "[WEP][ESS]", "[WPA2-PSK][ESS]", "[WPA-EAP][WPA2-EAP][ESS]"])

    def test_wigle_csv_has_only_placed_networks(self):
        lines = wardrive.wigle_csv(self.rows).splitlines()
        self.assertTrue(lines[0].startswith("WigleWifi-1.4,"))
        rows = list(csv.reader(lines[1:]))
        self.assertEqual(len(rows), 3)                               # the header and the two with a position
        self.assertEqual(rows[1][:3], ["02:00:00:00:00:01", "Example Cafe", "[ESS]"])
        self.assertEqual(rows[1][3], "1970-01-01 00:00:00")

    def test_kml_is_well_formed_even_with_odd_names(self):
        rows = [dict(self.rows[0], ssid='A,"<&>')]
        doc = minidom.parseString(wardrive.kml(rows).encode())
        self.assertEqual(doc.getElementsByTagName("name")[0].firstChild.data, 'A,"<&>')
        self.assertEqual(doc.getElementsByTagName("coordinates")[0].firstChild.data, "15.000000,50.000000")
        self.assertEqual(len(minidom.parseString(wardrive.kml(self.rows).encode()).getElementsByTagName("Placemark")), 2)


if __name__ == "__main__":
    unittest.main()
