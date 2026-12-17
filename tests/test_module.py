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
import keyglyph  # noqa: E402
import wardrive_run as wr  # noqa: E402
import wardrive_store as wardrive  # noqa: E402
store = wardrive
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
        self.assertIn("A-GPS off", s.lines())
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


def ink(c, x, y, w, h):
    """The pixels of a part of the canvas as rows of '#' and '.', to compare a drawn picture with the one meant."""
    return ["".join("#" if c.px[(y + j) * c.w + x + i] else "." for i in range(w)) for j in range(h)]


class Glyphs(unittest.TestCase):
    """The pictures of keys: what the user sees next to a setting. Bare by default, with a rectangle around each one as an option."""

    def setUp(self):
        self.addCleanup(setattr, keyglyph, "framed", False)
        keyglyph.framed = False

    def draw(self, key, ink_value=1, framed=False):
        keyglyph.framed = framed
        c = Canvas()
        if ink_value == 0:
            c.clear(1)
        keyglyph.draw(c, 2, 2, key, ink_value)
        return c

    BARE = {
        keys.RIGHT: ["#...", "##..", "###.", "####", "###.", "##..", "#..."],
        keys.LEFT: ["...#", "..##", ".###", "####", ".###", "..##", "...#"],
        keys.UP: [".......", ".......", "...#...", "..###..", ".#####.", "#######", "......."],
        keys.DOWN: [".......", "#######", ".#####.", "..###..", "...#...", ".......", "......."],
    }
    FRAMED = {
        keys.RIGHT: ["#########", "#..#....#", "#..##...#", "#..###..#", "#..##...#", "#..#....#", "#########"],
        keys.LEFT: ["#########", "#....#..#", "#...##..#", "#..###..#", "#...##..#", "#....#..#", "#########"],
        keys.UP: ["#########", "#.......#", "#...#...#", "#..###..#", "#.#####.#", "#.......#", "#########"],
        keys.DOWN: ["#########", "#.......#", "#.#####.#", "#..###..#", "#...#...#", "#.......#", "#########"],
    }

    def test_bare_arrows_are_plain_triangles_that_point_the_right_way(self):
        for k, picture in self.BARE.items():
            self.assertEqual(ink(self.draw(k), 2, 2, keyglyph.width(k), 7), picture, k)

    def test_up_and_down_are_triangles_and_not_crosses(self):
        """The rows of the picture grow (or shrink) by two ink pixels and none is a thin stem: a cross has one pixel in its lower rows."""
        for framed, pictures in ((False, self.BARE), (True, self.FRAMED)):
            for k in (keys.UP, keys.DOWN):
                rows = ink(self.draw(k, framed=framed), 2, 2, keyglyph.width(k), 7)
                self.assertEqual(rows, pictures[k])
                body = [r[1:-1] for r in rows[1:-1]] if framed else rows
                widths = [w for w in (r.count("#") for r in body) if w]
                if k == keys.DOWN:
                    widths.reverse()
                self.assertEqual(widths, [1, 3, 5] if framed else [1, 3, 5, 7])

    def test_framed_arrows_are_triangles_inside_a_rectangle(self):
        for k, picture in self.FRAMED.items():
            self.assertEqual(ink(self.draw(k, framed=True), 2, 2, 9, 7), picture, k)

    def test_the_mirrors_are_mirrors(self):
        for pictures in (self.BARE, self.FRAMED):
            self.assertEqual([r[::-1] for r in pictures[keys.RIGHT]], pictures[keys.LEFT])
            self.assertEqual(pictures[keys.UP][::-1], pictures[keys.DOWN])

    def test_every_glyph_has_the_size_it_says(self):
        for framed, widths in ((False, {keys.UP: 7, keys.DOWN: 7, keys.LEFT: 4, keys.RIGHT: 4, keys.OK: 10}),
                               (True, {keys.UP: 9, keys.DOWN: 9, keys.LEFT: 9, keys.RIGHT: 9, keys.OK: 13})):
            for k, w in widths.items():
                keyglyph.framed = framed
                self.assertEqual(keyglyph.width(k), w, (framed, k))
                c = self.draw(k, framed=framed)
                self.assertEqual(keyglyph.draw(Canvas(), 0, 0, k), w)
                rows = ink(c, 0, 0, c.w, c.h)
                cols = [i for i in range(c.w) if any(r[i] == "#" for r in rows)]
                self.assertLessEqual(cols[-1] - cols[0] + 1, w)
                if framed:
                    self.assertEqual((cols[0], cols[-1] - cols[0] + 1), (2, w))

    def test_ok_is_the_word_bare_and_in_a_rectangle_when_framed(self):
        bare = ink(self.draw(keys.OK), 2, 2, 10, 7)
        self.assertEqual(bare[0], "." * 10)                      # no rectangle
        self.assertGreater(sum(r.count("#") for r in bare), 10)
        framed = ink(self.draw(keys.OK, framed=True), 2, 2, 13, 7)
        self.assertEqual((framed[0], framed[-1]), ("#" * 13, "#" * 13))

    def test_on_an_inverted_row_the_glyph_is_white_on_black(self):
        c = self.draw(keys.RIGHT, 0)
        self.assertEqual(ink(c, 2, 2, 4, 7), [r.replace("#", "x").replace(".", "#").replace("x", ".") for r in self.BARE[keys.RIGHT]])
        self.assertEqual(ink(c, 0, 0, 1, 1), ["#"])                  # the paper around it stays black

    def test_a_row_of_glyphs(self):
        self.assertEqual(keyglyph.row_width([keys.LEFT, keys.RIGHT]), 9)
        self.assertEqual(keyglyph.row_width([keys.OK]), 10)
        self.assertEqual(keyglyph.row_width([]), 0)
        self.assertEqual(keyglyph.draw_row(Canvas(), 0, 0, [keys.UP, keys.DOWN, keys.OK]), 7 + 1 + 7 + 1 + 10)
        keyglyph.framed = True
        self.assertEqual(keyglyph.row_width([keys.LEFT, keys.RIGHT]), 19)


class SettingsScreen(Base):
    """The Settings scene: rows with their keys drawn, a database that moves to the card."""

    def setUp(self):
        super().setUp()
        self.card = os.path.join(self.d, "card")
        os.mkdir(self.card)
        old = store.CARD
        store.CARD = self.card
        self.addCleanup(setattr, store, "CARD", old)
        self.mounted = True
        real = store.card_present
        store.card_present = lambda: self.mounted
        self.addCleanup(setattr, store, "card_present", real)
        os.environ.pop("GOTHI_WARDRIVE_DB")
        self.home = os.path.join(self.d, "home")
        os.mkdir(self.home)
        real = store.default_path
        store.default_path = lambda: os.path.join(self.home, "w.db")
        self.addCleanup(setattr, store, "default_path", real)
        self.moves = []

    def scene(self, move=None):
        return wm.Settings(self.ctl(), spawn=lambda f: f(), move=move or self.fake_move)

    def fake_move(self, src, dst):
        self.moves.append((src, dst))
        store.move_db(src, dst)

    def make_db(self):
        s = store.Store(store.path_for("internal"))
        s.add([net(1)], FIX, self.now)
        s.close()

    def tick(self, sc):
        sc.tick(self.now, self.g)

    def test_rows_show_the_values_and_the_keys(self):
        sc = self.scene()
        self.assertEqual([sc.value(n) for n in range(5)], ["7 s", "off", "on", "phone", "off"])
        self.assertEqual([sc.keys_of(n) for n in range(5)], [[keys.LEFT, keys.RIGHT], [keys.OK], [keys.OK], [keys.LEFT, keys.RIGHT], [keys.OK]])
        c = self.draw(sc)
        # every visible row has its keys drawn: OK after an on/off value, a triangle at each end of a value to pick; none has a rectangle
        for n in range(4):
            y = 12 + n * 12 + 1
            rows = ink(c, c.w - 4 - 10, y, 10, 7) if sc.ITEMS[n][1] == "toggle" else ink(c, c.w - 4 - 4, y, 4, 7)
            self.assertEqual(set("".join(rows)), {"#", "."})            # something is drawn there (white on black on the chosen row)
            self.assertNotEqual(rows[0], "#" * len(rows[0]) if n != sc.sel else "")

    def test_the_period_follows_left_and_right_and_stays_in_range(self):
        sc = self.scene()
        for _ in range(9):
            sc.key(keys.RIGHT, self.g)
        self.assertEqual(wr.period(), 10)
        sc.key(keys.OK, self.g)
        self.assertEqual(wr.period(), 5)                              # OK goes up and wraps round
        for _ in range(9):
            sc.key(keys.LEFT, self.g)
        self.assertEqual(wr.period(), 5)
        self.assertEqual(sc.value(0), "5 s")
        self.running = True
        sc.ctl.refresh(force=True)
        sc.key(keys.RIGHT, self.g)
        self.assertEqual(wr.period(), 5)                              # not while a session runs

    def test_up_and_down_choose_the_row_and_wrap(self):
        sc = self.scene()
        sc.key(keys.UP, self.g)
        self.assertEqual((sc.sel, sc.top), (4, 1))                     # the fifth row scrolls the list up by one
        sc.key(keys.DOWN, self.g)
        self.assertEqual((sc.sel, sc.top), (0, 0))

    def test_the_rows_that_do_not_fit_scroll_and_show_a_bar(self):
        sc = self.scene()
        for _ in range(4):
            sc.key(keys.DOWN, self.g)
        c = self.draw(sc)
        self.assertEqual(sc.top, 1)
        self.assertTrue(all(r == "#" for r in ink(c, c.w - 1, 11, 1, 52)))         # the bar of the scroll
        sc.on_tap(60, 12 + 3 * 12 + 3, self.g)                          # the last visible row is the fifth one
        self.assertTrue(wr.key_frames())

    def test_key_frames_are_off_by_default_and_a_choice(self):
        sc = self.scene()
        self.assertFalse(wr.key_frames())
        self.draw(sc)
        self.assertFalse(keyglyph.framed)
        sc.sel = 4
        sc.key(keys.OK, self.g)
        self.assertTrue(wr.key_frames())
        c = self.draw(sc)
        self.assertTrue(keyglyph.framed)
        self.assertEqual(sc.value(4), "on")
        self.assertEqual(ink(c, c.w - 4 - 13, 12 + 3 * 12 + 1, 13, 1), ["." * 13])      # the top of the rectangle round OK (white: the row is chosen)
        sc.key(keys.OK, self.g)
        self.assertFalse(wr.key_frames())
        self.addCleanup(setattr, keyglyph, "framed", False)

    def test_ok_switches_the_detail_and_the_arrows_do_not(self):
        sc = self.scene()
        sc.key(keys.DOWN, self.g)
        sc.key(keys.DOWN, self.g)
        self.assertEqual(sc.value(2), "on")
        sc.key(keys.RIGHT, self.g)
        sc.key(keys.LEFT, self.g)
        self.assertTrue(wr.detailed())                                # an on/off row answers OK only
        sc.key(keys.OK, self.g)
        self.assertFalse(wr.detailed())
        self.assertEqual(sc.value(2), "off")
        sc.key(keys.OK, self.g)
        self.assertTrue(wr.detailed())

    def test_a_gps_asks_before_it_goes_on(self):
        sc = self.scene()
        sc.key(keys.DOWN, self.g)
        sc.key(keys.OK, self.g)
        self.assertEqual(sc.lines()[0], "A-GPS asks Google")
        self.draw(sc)
        sc.key(keys.BACK, self.g)
        self.assertFalse(wr.assisted())
        self.assertEqual(self.g.stack, [])                            # Back answered the question, it did not leave
        sc.key(keys.OK, self.g)
        sc.key(keys.OK, self.g)
        self.assertTrue(wr.assisted())
        sc.key(keys.OK, self.g)                                       # off again needs no question
        self.assertFalse(wr.assisted())

    def test_back_leaves(self):
        sc = self.scene()
        self.g.stack.append(sc)
        sc.key(keys.BACK, self.g)
        self.assertEqual(self.g.stack, [])

    def test_a_tap_acts_on_the_row_under_the_finger(self):
        sc = self.scene()
        sc.on_tap(60, 12 + 2 * 12 + 3, self.g)
        self.assertFalse(wr.detailed())
        sc.on_tap(60, 3, self.g)                                      # the title is not a row
        self.assertFalse(wr.detailed())

    def test_the_database_moves_to_the_card_and_back_after_a_question(self):
        self.make_db()
        sc = self.scene()
        sc.sel = 3
        sc.key(keys.RIGHT, self.g)
        self.assertEqual(sc.lines(), ["Move the database", "to the card?", "OK = move, Back = no"])
        self.assertEqual(wr.storage(), "internal")                    # nothing happens before the answer
        self.draw(sc)
        sc.key(keys.OK, self.g)
        self.tick(sc)
        self.assertEqual(wr.storage(), "card")
        self.assertEqual(self.moves, [(store.path_for("internal"), store.path_for("card"))])
        self.assertTrue(os.path.exists(store.path_for("card")))
        self.assertFalse(os.path.exists(store.path_for("internal")))
        self.assertEqual(self.g.stack[-1].title, "Database")
        self.assertEqual(sc.value(3), "card")
        sc.key(keys.LEFT, self.g)
        sc.key(keys.OK, self.g)
        self.tick(sc)
        self.assertEqual((wr.storage(), sc.value(3)), ("internal", "phone"))
        s = store.Store(store.path_for("internal"))
        self.assertEqual(len(s.rows()), 1)
        s.close()

    def test_no_to_the_question_changes_nothing(self):
        self.make_db()
        sc = self.scene()
        sc.sel = 3
        sc.key(keys.RIGHT, self.g)
        sc.key(keys.BACK, self.g)
        self.assertEqual((wr.storage(), self.moves), ("internal", []))
        self.assertTrue(os.path.exists(store.path_for("internal")))

    def test_without_a_card_there_is_no_move(self):
        self.make_db()
        self.mounted = False
        sc = self.scene()
        sc.sel = 3
        sc.key(keys.RIGHT, self.g)
        self.assertEqual(self.g.stack[-1].lines[0], "no memory card")
        self.assertEqual((wr.storage(), sc.asking), ("internal", None))

    def test_no_move_while_a_session_runs(self):
        self.make_db()
        self.running = True
        sc = self.scene()
        sc.ctl.refresh(force=True)
        sc.sel = 3
        sc.key(keys.RIGHT, self.g)
        self.assertEqual(self.g.stack[-1].lines[0], "stop the session")
        self.assertEqual(wr.storage(), "internal")

    def test_with_no_database_yet_the_setting_just_changes(self):
        sc = self.scene()
        sc.sel = 3
        sc.key(keys.RIGHT, self.g)
        self.assertEqual((wr.storage(), sc.asking, self.moves), ("card", None, []))

    def test_a_database_on_the_card_already_is_used_and_not_overwritten(self):
        self.make_db()
        other = store.Store(store.path_for("card"))
        other.add([net(7)], FIX, self.now)
        other.close()
        sc = self.scene()
        sc.sel = 3
        sc.key(keys.RIGHT, self.g)
        self.assertEqual(wr.storage(), "card")
        self.assertIn("the other stays", self.g.stack[-1].lines)
        self.assertTrue(os.path.exists(store.path_for("internal")))   # both are still there
        self.assertEqual(self.moves, [])

    def test_a_failed_move_is_said_and_the_database_stays(self):
        self.make_db()

        def fail(src, dst):
            raise OSError(28, "No space left on device")
        sc = self.scene(move=fail)
        sc.sel = 3
        sc.key(keys.RIGHT, self.g)
        sc.key(keys.OK, self.g)
        self.tick(sc)
        self.assertEqual(wr.storage(), "internal")
        self.assertEqual(self.g.stack[-1].lines[0], "not moved:")
        self.assertIn("nothing was lost", self.g.stack[-1].lines)
        self.assertFalse(sc.busy)
        self.assertTrue(os.path.exists(store.path_for("internal")))

    def test_while_moving_the_keys_wait(self):
        self.make_db()
        pending = []
        sc = wm.Settings(self.ctl(), spawn=pending.append, move=self.fake_move)
        sc.sel = 3
        sc.key(keys.RIGHT, self.g)
        sc.key(keys.OK, self.g)
        self.assertTrue(sc.busy)
        self.draw(sc)
        sc.key(keys.DOWN, self.g)
        sc.key(keys.OK, self.g)
        self.assertEqual((sc.sel, wr.detailed()), (3, True))
        pending[0]()
        self.assertFalse(sc.busy)

    def test_a_session_does_not_start_when_the_card_is_gone_and_the_screen_says_so(self):
        wr.set_setting("storage", "card")
        self.mounted = False
        ctl = self.ctl()
        ctl.run_cmd = lambda command: 3
        s = wm.Session(ctl)
        s.key(keys.OK, self.g)
        self.assertIn("no memory card", s.lines())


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

    def test_statistics_show_the_detail_when_there_is_some(self):
        self.fill()
        self.assertIn("scans 2, seen 3", wm.Statistics().rows(self.g))
        os.remove(self.db)
        s = store.Store(self.db, detailed=False)
        s.add([net(1)], FIX, self.now)
        s.close()
        self.assertNotIn("scans", " ".join(r for r in wm.Statistics().rows(self.g) if isinstance(r, str)))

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
        self.assertEqual([i[0] for i in menu.items], ["Session", "Settings", "Statistics", "New networks", "Networks", "Export"])
        for name, factory in [(i[0], i[1]) for i in menu.items]:
            self.draw(factory(self.g))
        self.assertIn("wardrive_network", data["deeds"])


if __name__ == "__main__":
    unittest.main()
