TEST_NAME=gothi-wardrive
need_pkg gothi-wardrive
W="python3 /opt/gothi/modules/wardrive/wardrive_run.py"
ok installed test -x /opt/gothi/modules/wardrive/wardrive_run.py
# a short real session as the normal user into a database that is thrown away: starts, scans, stops (indoors there is no position)
export GOTHI_WARDRIVE_DB=/home/user/wardrive-test.db
ok session-starts su user -c "GOTHI_WARDRIVE_DB=$GOTHI_WARDRIVE_DB $W start"
sleep 20
contains session-scans "running:" su user -c "$W status"
ok session-stops su user -c "$W stop"
contains stopped "stopped:" su user -c "$W status; true"
rm -f "$GOTHI_WARDRIVE_DB"
summary
