TEST_NAME=gothi-wardrive
need_pkg gothi-wardrive
W="python3 /opt/gothi/modules/wardrive/wardrive_run.py"
ok installed test -x /opt/gothi/modules/wardrive/wardrive_run.py
contains module-found "Wardriving (python)" sh -c 'PYTHONPATH=/opt/gothi/lib python3 -W ignore -m gothi --modules'
# the screens load and draw with the gothi of the phone (nothing is started; an empty database of its own)
screens() { su user -c "cd /tmp && GOTHI_WARDRIVE_DB=/home/user/wardrive-none.db GOTHI_STATE_DIR=/home/user/wardrive-none PYTHONPATH=/opt/gothi/lib:/opt/gothi/modules/wardrive python3 -W ignore -c 'import module as m; from gothi.canvas import Canvas; c = m.Control(); [s.draw(Canvas(), None) for s in (m.Session(c), m.Settings(c), m.Statistics(), m.Growth(c), m.Networks())]; print(\"drawn\")'"; }
contains screens-draw "drawn" screens
# a short real session as the normal user into a database that is thrown away: starts, scans, stops (indoors there is no position)
export GOTHI_WARDRIVE_DB=/home/user/wardrive-test.db
ok session-starts su user -c "GOTHI_WARDRIVE_DB=$GOTHI_WARDRIVE_DB $W start"
sleep 20
contains session-scans "running:" su user -c "$W status"
ok session-stops su user -c "$W stop"
contains stopped "stopped:" su user -c "$W status; true"
# the detail of every scan is stored (scans and sightings), also without a position
contains detail-stored "scans" su user -c "python3 -c \"import sqlite3; c = sqlite3.connect('$GOTHI_WARDRIVE_DB'); print('scans', c.execute('select count(*) from scans').fetchone()[0], 'sightings', c.execute('select count(*) from sightings').fetchone()[0], 'version', c.execute('pragma user_version').fetchone()[0])\""
rm -f "$GOTHI_WARDRIVE_DB"
summary
