import csv
import os
import shutil
import sys
import tempfile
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
