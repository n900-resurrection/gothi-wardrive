#!/usr/bin/env python3
"""Wardriving, the session (docs/wardriving.md, step 2):  wardrive_run.py start | stop | status

A background process, like the GPS track recorder: every few seconds it scans for Wi-Fi networks, reads the latest position from the recorder
and stores both (wardrive_store). It goes on when gothi is closed or the screen is off. `start` starts the track recorder too when it is not running
(so a session also makes a GPX of the route), and `stop` stops it only in that case. Passive only: nothing connects anywhere, nothing is uploaded."""
import json
import os
import select
import shlex
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
# the scan (gothi.wifi) and the battery (gothi.sysinfo) come from the library of gothi; GOTHI_LIB replaces its place (tests, a PC)
sys.path.append(os.environ.get("GOTHI_LIB") or "/opt/gothi/lib")

import wardrive_store as wardrive  # noqa: E402
from gothi import sysinfo, wifi  # noqa: E402

MARK = b"wardrive_run"
PERIOD = 7                    # seconds between the starts of two scans (the screen sets 5 to 10)
PERIOD_RANGE = (5, 10)
FIX_MAX_AGE = 5               # an older position is no position
MAX_HOURS = 8
MIN_BATTERY = 15              # percent: below this the session stops by itself (it would drain the phone)


def state_dir():
    return os.environ.get("GOTHI_STATE_DIR") or os.path.join(os.path.expanduser("~"), ".cache", "gothi")


def pid_file():
    return os.path.join(state_dir(), "wardrive.pid")


def status_file():
    return os.path.join(state_dir(), "wardrive.json")


def read_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def write_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def settings_file():
    return os.path.join(state_dir(), "wardrive-settings.json")


def period():
    """Seconds between two scans, as set on the screen."""
    value = read_json(settings_file()).get("period", PERIOD)
    return min(PERIOD_RANGE[1], max(PERIOD_RANGE[0], value)) if isinstance(value, int) else PERIOD


def set_setting(name, value):
    os.makedirs(state_dir(), exist_ok=True)
    write_json(settings_file(), dict(read_json(settings_file()), **{name: value}))


def set_period(value):
    set_setting("period", min(PERIOD_RANGE[1], max(PERIOD_RANGE[0], int(value))))


def assisted():
    """A-GPS for the track recorder that a session starts: off unless it was switched on (a server then learns the cell of the phone)."""
    return read_json(settings_file()).get("assisted") is True


def detailed():
    """Whether every scan is stored in detail (scans and sightings), on by default: without them no later, better placing of a network is possible."""
    return read_json(settings_file()).get("detailed") is not False


def key_frames():
    """Whether the pictures of keys on the screens get a rectangle around them: off by default."""
    return read_json(settings_file()).get("key_frames") is True


def storage():
    """Where the database is: "internal" (default) or "card"."""
    return wardrive.CARD_NAME if read_json(settings_file()).get("storage") == wardrive.CARD_NAME else wardrive.INTERNAL


def db_path():
    """The database of the session and the screens: GOTHI_WARDRIVE_DB (tests), else by the setting."""
    return os.environ.get("GOTHI_WARDRIVE_DB") or wardrive.path_for(storage())


def db_ready():
    """False when the database is on the memory card and the card is not in: a session then does not start (it would write to the wrong place)."""
    return bool(os.environ.get("GOTHI_WARDRIVE_DB")) or storage() != wardrive.CARD_NAME or wardrive.card_present()


def satellites(path=None):
    """(used, in view) as the running track recorder reports them, (0, 0) without one."""
    st = read_json(path or os.path.join(state_dir(), "gps-track.json"))
    return (st.get("su", 0), st.get("sv", 0)) if st.get("running") else (0, 0)


def read_fix(now, path=None, max_age=FIX_MAX_AGE):
    """The position of the track recorder as the store wants it, None without a recent fix."""
    st = read_json(path or os.path.join(state_dir(), "gps-track.json"))
    if not st.get("running") or st.get("mode", 0) < 2 or st.get("lat") is None or st.get("lon") is None:
        return None
    if now - st.get("fix_time", st.get("updated", 0)) > max_age:
        return None
    return {"lat": st["lat"], "lon": st["lon"], "alt": st.get("alt"), "accuracy": st.get("accuracy"), "speed": st.get("speed"), "sats": st.get("su")}


def battery_percent():
    b = sysinfo.battery()
    return b["percent"] if b and not b.get("charging") else None


def scan():
    """GOTHI_SCAN_CMD replaces the real scan (tests): a command that prints what iwlist would."""
    cmd = os.environ.get("GOTHI_SCAN_CMD")
    if not cmd:
        nets = wifi.scan()
        if not nets and wifi.is_up() is False:     # otherwise a walk records nothing and says nothing
            raise RuntimeError("Wi-Fi is off")
        return nets
    return wifi.scan(lambda: subprocess.run(shlex.split(cmd), capture_output=True, text=True, timeout=15).stdout)


def loop(store, st, scan_fn, fix_fn, stopped, clock=time.time, sleep=time.sleep, save=lambda st: None, battery=battery_percent,
         period=PERIOD, max_seconds=MAX_HOURS * 3600, sats=satellites):
    """Scan and store until stopped, the time is up or the battery is low. st is the status shown on the screen."""
    started = clock()
    while not stopped() and clock() - started < max_seconds:
        level = battery()
        if level is not None and level < MIN_BATTERY:
            st["error"] = "battery low, stopped"
            break
        began = clock()
        try:
            nets = scan_fn()
            fix = fix_fn(clock())
            st["new"] += store.add(nets, fix, clock())
            store.commit()
            rows = store.rows()
            used, view = sats()
            st.update(su=used, sv=view, sv_max=max(view, st.get("sv_max", 0)), fixes=st.get("fixes", 0) + (fix is not None))
            st.update(scans=st["scans"] + 1, heard=len(nets), networks=len(rows), placed=sum(1 for r in rows if r["lat"] is not None),
                      fix=fix is not None, error=None)
        except Exception as e:                     # one failed scan must not end a walk
            st["error"] = str(e)[:60]
        st["updated"] = clock()
        save(st)
        while not stopped() and clock() - began < period:
            sleep(0.5)


def new_status(now):
    return {"running": True, "pid": os.getpid(), "started": now, "updated": now, "scans": 0, "heard": 0, "networks": 0, "placed": 0,
            "new": 0, "fix": False, "error": None, "own_recorder": False}


def read_pid():
    """The pid of the running session, None when there is none (a stale file is removed)."""
    try:
        with open(pid_file()) as f:
            pid = int(f.read().strip())
        os.kill(pid, 0)
        with open("/proc/%d/cmdline" % pid, "rb") as f:
            if MARK not in f.read():
                raise OSError("the pid belongs to another program now")
        return pid
    except (OSError, ValueError):
        try:
            os.remove(pid_file())
        except OSError:
            pass
        return None


def recorder(command, *options):
    """Run the GPS track recorder of gothi-gps: its exit code, 127 when it is not installed. GOTHI_RECORDER replaces it (tests)."""
    path = os.environ.get("GOTHI_RECORDER") or "/opt/gothi/modules/gps-track/recorder.py"
    if not os.path.exists(path):
        return 127
    return subprocess.run([sys.executable, path, command] + list(options), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          timeout=20).returncode


def run(ready, own_recorder, every=PERIOD):
    stop = []
    signal.signal(signal.SIGTERM, lambda *_: stop.append(1))
    signal.signal(signal.SIGINT, lambda *_: stop.append(1))
    store = wardrive.Store(db_path(), detailed=detailed())
    st = new_status(time.time())
    st["own_recorder"] = own_recorder
    with open(pid_file(), "w") as f:
        f.write(str(os.getpid()))
    write_json(status_file(), st)
    os.write(ready, b"1")
    try:
        loop(store, st, scan, read_fix, lambda: bool(stop), save=lambda s: write_json(status_file(), s), period=every)
    finally:
        wifi.release()                             # wlan0 as it was, when a scan had to switch it on
        store.close()
        st.update(running=False, updated=time.time())
        write_json(status_file(), st)
        if st["own_recorder"]:
            recorder("stop")                       # also when the session ended by itself (battery, time)
        try:
            os.remove(pid_file())
        except OSError:
            pass


def start():
    """0: runs (started now or before), 1: it did not come up, 3: the database is on a memory card that is not in. The command line of the child keeps `wardrive_run`, so read_pid knows it."""
    if read_pid():
        return 0
    os.makedirs(state_dir(), exist_ok=True)
    if not db_ready():
        write_json(status_file(), dict(read_json(status_file()), running=False, error="no memory card"))
        return 3
    own = recorder("status") == 1 and recorder("start", *(["--assisted"] if assisted() else [])) == 0
    r, w = os.pipe()
    if os.fork() == 0:
        os.close(r)
        os.setsid()
        null = os.open(os.devnull, os.O_RDWR)
        for n in (0, 1, 2):
            os.dup2(null, n)
        try:
            run(w, own, float(os.environ.get("GOTHI_WARDRIVE_PERIOD") or period()))
        except BaseException:
            pass
        os._exit(0)
    os.close(w)
    if select.select([r], [], [], 10)[0] and os.read(r, 1) == b"1":
        return 0
    if own:
        recorder("stop")
    return 1


def stop():
    pid = read_pid()
    if pid:
        os.kill(pid, signal.SIGTERM)
        for _ in range(200):                       # a scan in progress ends first
            if read_pid() is None:
                break
            time.sleep(0.1)
    return 0


def main(argv):
    cmd = argv[0] if argv else ""
    if cmd == "start":
        return start()
    if cmd == "stop":
        return stop()
    if cmd == "status":
        st = read_json(status_file())
        running = read_pid() is not None
        if st:
            print("%s: %d networks (%d new), %d with a position, %d scans%s" % ("running" if running else "stopped", st["networks"], st["new"],
                  st["placed"], st["scans"], "" if st["fix"] or not running else ", no position"))
        return 0 if running else 1
    print("usage: wardrive_run.py start | stop | status", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
