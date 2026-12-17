"""Tests of the PC tools in tools/ (wardrive_data.py, wardrive_query.py, wardrive_map.py) on a made-up database: fictional names, BSSIDs and places.
They use pytest (fixtures, parametrization), so the file is not named test_*.py and `python3 -m unittest discover -s tests` leaves it out:

    python3 -m pytest tests/tools_test.py
    python3 -m pytest tests/tools_test.py --cov=tools --cov-report=term-missing
"""
import csv
import gzip
import io
import json
import os
import sqlite3
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
sys.path.insert(0, os.path.join(HERE, "..", "module", "wardrive"))
import oui  # noqa: E402
import oui_update  # noqa: E402
import wardrive_data as wd  # noqa: E402
import wardrive_map as wm  # noqa: E402
import wardrive_query as wq  # noqa: E402
import wardrive_store  # noqa: E402

DAY1 = 1797000000  # a fixed moment; the tests compare days, so they pin the time zone below
DAY2 = DAY1 + 2 * 86400


@pytest.fixture(autouse=True)
def utc(monkeypatch):
    import time
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def net(bssid, ssid, security="WPA2", channel=6, signal=-60):
    return {"bssid": bssid, "ssid": ssid, "security": security, "channel": channel, "signal": signal}


def fix(lat, lon, accuracy=20.0):
    return {"lat": lat, "lon": lon, "alt": 100.0, "accuracy": accuracy}


@pytest.fixture(autouse=True)
def registry(tmp_path, monkeypatch):
    """A tiny made-up registry in place of the shipped one: cc:00:00 belongs to "Example Maker"."""
    path = tmp_path / "oui-test.tsv.gz"
    with gzip.open(path, "wt", encoding="utf-8") as f:
        f.write("# made up for the tests\nCC0000\tExample Maker\nDD0000F\tExample Sub\nDD0000FAB\tTiny Block\n")
    monkeypatch.setattr(oui, "DEFAULT_PATH", str(path))
    return str(path)


@pytest.fixture
def db(tmp_path):
    """Eight networks around the made-up place (10.0, 20.0): two on the first day, the rest on the third."""
    path = str(tmp_path / "wardrive.db")
    st = wardrive_store.Store(path)
    st.add([net("aa:00:00:00:00:01", "Cafe Alpha", "OPEN", 1, -50)], fix(10.0000, 20.0000, 10), now=DAY1)
    st.add([net("aa:00:00:00:00:02", "Home_Net", "WPA2", 6, -70)], fix(10.0010, 20.0000, 50), now=DAY1 + 60)
    st.add([net("aa:00:00:00:00:03", "Home_Net", "WPA2", 11, -65)], fix(10.0100, 20.0100, 30), now=DAY2)
    st.add([net("aa:00:00:00:00:04", "", "WPA2", 11, -80)], fix(10.0100, 20.0110, 200), now=DAY2 + 10)
    st.add([net("bb:00:00:00:00:05", "Old Router", "WEP", 1, -75)], fix(10.0200, 20.0200, 40), now=DAY2 + 20)
    st.add([net("bb:00:00:00:00:06", "Legacy WPA", "WPA", 3, -72)], None, now=DAY2 + 30)  # no position
    st.add([net("cc:00:00:00:00:07", "Uni EAP", "WPA2 EAP", 6, -55)], fix(10.0005, 20.0005, 15), now=DAY2 + 40)
    st.add([net("cc:00:00:00:00:08", "</script><b>x", "OPEN", 11, -85)], fix(10.0300, 20.0300, 25), now=DAY2 + 50)
    st.add([net("aa:00:00:00:00:01", "Cafe Alpha", "OPEN", 1, -45)], fix(10.0001, 20.0001, 8), now=DAY2 + 60)  # heard again, louder
    st.commit()
    st.db.close()
    return path


@pytest.fixture
def con(db):
    c = wd.open_db(db)
    yield c
    c.close()


def parse(*argv):
    """The filter arguments as wardrive_query.py reads them."""
    import argparse
    ap = argparse.ArgumentParser()
    wd.add_filter_args(ap)
    return ap.parse_args(list(argv))


def bssids(con, *argv, **kw):
    return sorted(r["bssid"][-2:] for r in wd.select(con, parse(*argv), **kw))


def run(capsys, db, *argv):
    wq.main([db] + list(argv))
    return capsys.readouterr()


# ---- wardrive_data -------------------------------------------------------------------------------------------------

def test_distance_known_values():
    assert wd.distance_m(10, 20, 10, 20) == 0
    assert wd.distance_m(0, 0, 1, 0) == pytest.approx(111195, rel=1e-3)  # one degree of latitude
    assert wd.distance_m(0, 0, 0, 180) == pytest.approx(20015000, rel=1e-3)  # half the circumference


@pytest.mark.parametrize("text,expected", [("2026-12-16", "2026-12-16 00:00"), ("2026-12-16 14:30", "2026-12-16 14:30")])
def test_parse_time_roundtrip(text, expected):
    assert wd.fmt_time(wd.parse_time(text)) == expected


@pytest.mark.parametrize("text", ["", "16.12.2026", "2026-13-01", "yesterday"])
def test_parse_time_rejects_nonsense(text):
    with pytest.raises(ValueError):
        wd.parse_time(text)


def test_open_db_is_read_only(db):
    con = wd.open_db(db)
    with pytest.raises(sqlite3.OperationalError):
        con.execute("DELETE FROM networks")
    with pytest.raises(sqlite3.OperationalError):
        con.execute("CREATE TABLE x (a)")
    con.close()


def test_open_db_refuses_a_foreign_database(tmp_path):
    other = tmp_path / "other.db"
    c = sqlite3.connect(other)
    c.execute("CREATE TABLE t (a)")
    c.close()
    with pytest.raises(sqlite3.OperationalError):
        wd.open_db(str(other))


def test_open_db_does_not_create_a_missing_file(tmp_path):
    with pytest.raises(sqlite3.OperationalError):
        wd.open_db(str(tmp_path / "missing.db"))
    assert not (tmp_path / "missing.db").exists()


@pytest.mark.parametrize("argv,expected", [
    ([], ["01", "02", "03", "04", "05", "06", "07", "08"]),
    (["--security", "OPEN"], ["01", "08"]),
    (["--security", "open", "--security", "wep"], ["01", "05", "08"]),  # case ignored, repeatable
    (["--channel", "11"], ["03", "04", "08"]),
    (["--hidden"], ["04"]),
    (["--named"], ["01", "02", "03", "05", "06", "07", "08"]),
    (["--ssid", "^home"], ["02", "03"]),  # regex, case ignored
    (["--ssid", "cafe|uni"], ["01", "07"]),
    (["--bssid", "BB:"], ["05", "06"]),  # prefix, case ignored
    (["--min-signal", "-60"], ["01", "07"]),
    (["--min-seen", "2"], ["01"]),
    (["--positioned"], ["01", "02", "03", "04", "05", "07", "08"]),
    (["--unpositioned"], ["06"]),
    (["--max-accuracy", "20"], ["01", "07"]),  # implies a position
    (["--since", "2026-12-12"], ["01", "03", "04", "05", "06", "07", "08"]),  # last heard on or after
    (["--until", "2026-12-11"], ["01", "02"]),  # a bare date means its end
    (["--until", "2026-12-11 00:00"], []),
    (["--near", "10.0,20.0,200"], ["01", "02", "07"]),
    (["--bbox", "9.99,19.99,10.005,20.005"], ["01", "02", "07"]),
    (["--hidden", "--channel", "6"], []),  # filters are ANDed
])
def test_filters(con, argv, expected):
    assert bssids(con, *argv) == expected


def test_filters_that_need_a_position_exclude_unpositioned(con):
    assert "06" not in bssids(con, "--near", "10.0,20.0,1000000")


def test_bssid_prefix_is_not_a_pattern(con):
    assert bssids(con, "--bssid", "%") == []
    assert bssids(con, "--bssid", "_a") == []


def test_ssid_with_sql_quotes_is_harmless(con):
    assert bssids(con, "--ssid", "'; DROP TABLE networks; --") == []
    assert len(wd.select(con, parse())) == 8


@pytest.mark.parametrize("argv", [["--ssid", "("], ["--near", "1,2"], ["--near", "a,b,c"], ["--bbox", "1,2,3"],
                                  ["--since", "nonsense"], ["--positioned", "--unpositioned"]])
def test_bad_filter_values_are_value_errors(con, argv):
    with pytest.raises(ValueError):
        wd.select(con, parse(*argv))


def test_select_positioned_flag_and_limit(con):
    assert "06" not in bssids(con, positioned=True)
    assert len(wd.select(con, parse(), limit=3)) == 3


# ---- wardrive_query ------------------------------------------------------------------------------------------------

def test_find_table_has_header_and_aligned_columns(capsys, db):
    r = run(capsys, db, "find", "--security", "OPEN", "--sort", "ssid")
    lines = r.out.splitlines()
    assert lines[0].split()[:3] == ["bssid", "vendor", "ssid"]
    assert len(lines) == 3 and "2 network(s)" in r.err
    assert all(len(l) == len(lines[0].rstrip()) or l.rstrip() == l for l in lines)  # no trailing blanks


def test_find_json_is_machine_readable(capsys, db):
    rows = json.loads(run(capsys, db, "find", "--format", "json", "--bssid", "aa:00:00:00:00:01").out)
    assert len(rows) == 1
    assert rows[0]["ssid"] == "Cafe Alpha" and rows[0]["seen"] == 2
    assert rows[0]["signal"] == -45  # the louder hearing replaced the position, and the signal belongs to it
    assert rows[0]["lat"] == pytest.approx(10.0001)


def test_find_csv_roundtrips_hard_names(capsys, db):
    out = run(capsys, db, "find", "--format", "csv", "--security", "OPEN").out
    rows = list(csv.DictReader(io.StringIO(out)))
    assert {r["ssid"] for r in rows} == {"Cafe Alpha", "</script><b>x"}


def test_find_hidden_network_is_named_hidden(capsys, db):
    assert "(hidden)" in run(capsys, db, "find", "--hidden").out


def test_find_sort_and_limit(capsys, db):
    rows = json.loads(run(capsys, db, "find", "--format", "json", "--sort", "signal", "--limit", "2").out)
    assert [r["signal"] for r in rows] == [-45, -55]


def test_stats_json(capsys, db):
    s = json.loads(run(capsys, db, "stats", "--format", "json").out)
    summary = {r["what"]: r["value"] for r in s["summary"]}
    assert summary["networks"] == 8
    assert summary["with a position"] == 7 and summary["without a position"] == 1
    assert summary["hidden"] == 1 and summary["open"] == 2
    assert summary["strongest signal dBm"] == -45
    assert {r["security"]: r["networks"] for r in s["by security"]}["OPEN"] == 2
    assert {r["day"]: r["networks"] for r in s["by day first heard"]} == {"2026-12-11": 2, "2026-12-13": 6}


def test_stats_respects_filters_and_handles_empty(capsys, db):
    assert "OPEN" not in run(capsys, db, "stats", "--security", "WEP").out.split("by security")[1].split("by channel")[0].replace("WEP", "")
    s = json.loads(run(capsys, db, "stats", "--format", "json", "--ssid", "no such name").out)
    assert {r["what"]: r["value"] for r in s["summary"]}["networks"] == 0


def test_weak_lists_open_wep_and_wpa_only(capsys, db):
    rows = json.loads(run(capsys, db, "weak", "--format", "json").out)
    assert {r["security"] for r in rows} == {"OPEN", "WEP", "WPA"}
    assert len(rows) == 4
    assert "4 network(s): OPEN 2, WEP 1, WPA 1" in run(capsys, db, "weak").err


def test_weak_cannot_be_widened_to_strong_networks(capsys, db):
    rows = json.loads(run(capsys, db, "weak", "--format", "json", "--security", "WPA2").out)
    assert {r["security"] for r in rows} == {"OPEN", "WEP", "WPA"}


def test_dups_groups_by_name_and_measures_span(capsys, db):
    rows = json.loads(run(capsys, db, "dups", "--format", "json").out)
    assert [r["ssid"] for r in rows] == ["Home_Net"]
    assert rows[0]["access_points"] == 2
    assert 1400 < rows[0]["span_m"] < 1600  # (10.001, 20.0) to (10.01, 20.01) is about 1.5 km
    assert run(capsys, db, "dups", "--min-aps", "3", "--format", "json").out.strip() == "[]"


def test_sql_select_works_and_writes_are_refused(capsys, db):
    out = json.loads(run(capsys, db, "sql", "SELECT channel, COUNT(*) AS n FROM networks GROUP BY 1 ORDER BY 1", "--format", "json").out)
    assert out[0] == {"channel": 1, "n": 2}
    for statement in ("DELETE FROM networks", "DROP TABLE networks", "UPDATE networks SET ssid=''"):
        with pytest.raises(SystemExit) as e:
            wq.main([db, "sql", statement])
        assert "error" in str(e.value)
    check = wd.open_db(db)
    assert len(wd.select(check, parse())) == 8
    check.close()


@pytest.mark.parametrize("argv", [["find", "--near", "x"], ["find", "--ssid", "("], ["sql", "SELEKT 1"]])
def test_errors_exit_with_a_message_not_a_traceback(db, argv):
    with pytest.raises(SystemExit) as e:
        wq.main([db] + argv)
    assert str(e.value).startswith("error:")


def test_missing_database_is_an_error(tmp_path):
    with pytest.raises(SystemExit) as e:
        wq.main([str(tmp_path / "nope.db"), "stats"])
    assert str(e.value).startswith("error:")


# ---- wardrive_map --------------------------------------------------------------------------------------------------

def test_map_rows_only_positioned_and_filtered(con):
    nets, total = wm.load(con, parse())
    assert total == 8 and len(nets) == 7
    nets, _ = wm.load(con, parse("--security", "OPEN", "--max-accuracy", "9"))
    assert [n[3] for n in nets] == ["aa:00:00:00:00:01"]
    row = nets[0]
    assert len(row) == 12 and row[0] == pytest.approx(10.0001) and row[7] == 8


def test_map_page_cannot_be_broken_out_of_by_a_name(tmp_path, db, monkeypatch):
    out = tmp_path / "map.html"
    monkeypatch.setattr(sys, "argv", ["wardrive_map.py", db, "-o", str(out)])
    wm.main()
    html = out.read_text(encoding="utf-8")
    assert html.count("</script>") == 2  # the page's own two; the name carries "<\/script>"
    assert "<\\/script><b>x" in html
    assert "__NETS__" not in html and "__TOTAL__" not in html


def test_map_track_loader_skips_headers_and_bad_lines(tmp_path):
    f = tmp_path / "t.jsonl"
    f.write_text('{"v":1,"app":"gothi-gps"}\n{"t":1,"lat":10.5,"lon":20.5}\nnot json\n\n{"t":2,"lat":10.6,"lon":20.6,"eph":5}\n')
    empty = tmp_path / "e.jsonl"
    empty.write_text('{"v":1}\n')
    assert wm.load_track([str(f), str(empty)]) == [[[10.5, 20.5], [10.6, 20.6]]]


def test_map_unknown_file_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["wardrive_map.py", str(tmp_path / "nope.db"), "-o", str(tmp_path / "m.html")])
    with pytest.raises(SystemExit) as e:
        wm.main()
    assert str(e.value).startswith("error:")


def test_map_serve_publishes_only_the_page_on_localhost(tmp_path, monkeypatch):
    import threading
    import urllib.error
    import urllib.request
    import webbrowser
    page = tmp_path / "map.html"
    page.write_text("<html>the page</html>")
    (tmp_path / "secret.db").write_text("personal data")
    monkeypatch.setattr(webbrowser, "open", lambda url: True)
    started = threading.Event()
    seen = {}
    import http.server
    real = http.server.ThreadingHTTPServer

    class Server(real):
        def serve_forever(self, *a, **k):
            seen["server"] = self
            started.set()
            super().serve_forever(*a, **k)
    monkeypatch.setattr(http.server, "ThreadingHTTPServer", Server)
    t = threading.Thread(target=wm.serve, args=(str(page), 0), daemon=True)
    t.start()
    assert started.wait(5)
    server = seen["server"]
    try:
        host, port = server.server_address
        assert host == "127.0.0.1"
        with urllib.request.urlopen("http://127.0.0.1:%d/" % port) as r:
            assert b"the page" in r.read()
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen("http://127.0.0.1:%d/secret.db" % port)
        assert e.value.code == 404
        e.value.close()
    finally:
        server.shutdown()
        t.join(5)
        server.server_close()


# ---- oui.py and oui_update.py --------------------------------------------------------------------------------------

@pytest.mark.parametrize("mac,expected", [
    ("cc:00:00:12:34:56", "Example Maker"),
    ("CC-00-00-12-34-56", "Example Maker"),  # other spellings and cases
    ("cc0000123456", "Example Maker"),
    ("cc.00.00.12.34.56", "Example Maker"),
    ("dd:00:00:f1:23:45", "Example Sub"),  # a 28-bit block
    ("dd:00:00:fa:b1:23", "Tiny Block"),  # a 36-bit block inside it: the longest wins
    ("ac:11:22:33:44:55", None),  # not assigned
    ("aa:bb:cc:dd:ee:ff", oui.LOCAL),  # the locally administered bit
    ("02:00:00:00:00:01", oui.LOCAL),
    ("", None), (None, None), ("cc:00:00", None), ("zz:00:00:00:00:00", None), ("cc:00:00:00:00:00:00", None),
])
def test_vendor_lookup(mac, expected):
    assert oui.vendor(mac) == expected


def test_vendor_of_a_missing_registry_is_unknown_not_an_error(tmp_path):
    assert oui.load(str(tmp_path / "missing.gz")) == {}
    assert oui.vendor("cc:00:00:12:34:56", str(tmp_path / "missing.gz")) is None


def test_shipped_registry_is_complete_and_wellformed():
    table = oui.load(os.path.join(HERE, "..", "tools", "oui.tsv.gz"))
    assert len(table) > 30000
    assert {len(k) for k in table} == {6, 7, 9}
    assert all(k == k.upper() and all(c in "0123456789ABCDEF" for c in k) for k in table)
    assert all(v == v.strip() and "\t" not in v and "\n" not in v for v in table.values())


def write_csv(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Registry", "Assignment", "Organization Name", "Organization Address"])
        w.writerows(rows)


def test_oui_update_builds_the_list_from_the_three_csv_files(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    write_csv(src / "oui.csv", [["MA-L", "001122", "  Example\tMaker,   Inc ", "somewhere"], ["MA-L", "BADHEX", "x", ""], ["MA-L", "00112", "short", ""]]
              + [["MA-L", "%06X" % (0x100000 + i), "Filler %d" % i, ""] for i in range(10001)])
    write_csv(src / "mam.csv", [["MA-M", "0011223", "Block Seven", ""], ["MA-M", "00112233", "too long", ""]])
    write_csv(src / "oui36.csv", [["MA-S", "001122334", "Block Nine", ""]])
    out = tmp_path / "out.tsv.gz"
    n = oui_update.build(str(src), str(out))
    assert n == 10001 + 3
    table = oui.load(str(out))
    assert table["001122"] == "Example Maker, Inc"  # blanks squeezed, the tab is gone
    assert table["0011223"] == "Block Seven" and table["001122334"] == "Block Nine"
    assert "BADHEX" not in table and "00112" not in table and "00112233" not in table
    with gzip.open(out, "rt") as f:
        assert f.readline().startswith("# IEEE Registration Authority")
    assert oui.vendor("00:11:22:33:4f:ff", str(out)) == "Block Nine"  # the longest block wins


def test_oui_update_refuses_damaged_lists_and_keeps_the_old_file(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    for name in ("oui.csv", "mam.csv", "oui36.csv"):
        write_csv(src / name, [["MA-L", "001122", "Only one", ""]])
    out = tmp_path / "out.tsv.gz"
    out.write_text("the old file")
    with pytest.raises(ValueError):
        oui_update.build(str(src), str(out))
    assert out.read_text() == "the old file" and not (tmp_path / "out.tsv.gz.part").exists()


def test_oui_update_main_reports_errors(tmp_path):
    with pytest.raises(SystemExit) as e:
        oui_update.main(["--from", str(tmp_path / "nothing"), "-o", str(tmp_path / "o.gz")])
    assert str(e.value).startswith("error:")


# ---- vendors in the tools --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("argv,expected", [
    (["--vendor", "example"], ["07", "08"]),
    (["--vendor", "^\\(local\\)$"], ["01", "02", "03", "04", "05", "06"]),
    (["--vendor", "^$"], []),  # no unknown vendor in the data
    (["--vendor", "example", "--security", "OPEN"], ["08"]),
])
def test_vendor_filter(con, argv, expected):
    assert bssids(con, *argv) == expected


def test_vendor_regex_is_validated(con):
    with pytest.raises(ValueError):
        wd.select(con, parse("--vendor", "("))


def test_vendor_function_in_sql(capsys, db):
    out = json.loads(run(capsys, db, "sql", "SELECT vendor(bssid) AS v, COUNT(*) AS n FROM networks GROUP BY 1 ORDER BY 2", "--format", "json").out)
    assert {r["v"]: r["n"] for r in out} == {"Example Maker": 2, "(local)": 6}


def test_find_and_stats_show_the_vendor(capsys, db):
    rows = json.loads(run(capsys, db, "find", "--format", "json", "--vendor", "maker").out)
    assert {r["vendor"] for r in rows} == {"Example Maker"}
    s = json.loads(run(capsys, db, "stats", "--format", "json", "--top", "1").out)
    assert s["by vendor"] == [{"vendor": "(local)", "networks": 6}]
    s = json.loads(run(capsys, db, "stats", "--format", "json").out)
    assert {r["vendor"] for r in s["by vendor"]} == {"(local)", "Example Maker"}


def test_map_rows_carry_the_vendor(con):
    nets, _ = wm.load(con, parse("--vendor", "maker"))
    assert {n[11] for n in nets} == {"Example Maker"}
