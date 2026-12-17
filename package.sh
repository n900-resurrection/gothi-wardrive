#!/bin/bash
# Package gothi-wardrive as a .deb for Maemo 5: make -C apps/gothi-wardrive deb
set -euo pipefail
PROJ=/project
. "$PROJ/scripts/debpack.sh"
PY_CONTENT_MTIME=1      # the date of every .py depends on its content: a stale .pyc is never used after an upgrade (see scripts/debpack.sh)

PKG=gothi-wardrive
VERSION="${VERSION:-0.2.0}"
HERE="$PROJ/apps/gothi-wardrive"
STAGE="$PROJ/build/deb/stage-$PKG"

rm -rf "$STAGE"
mkdir -p "$STAGE/opt/gothi/modules/wardrive"
install -m 755 "$HERE/module/wardrive/wardrive_run.py" "$STAGE/opt/gothi/modules/wardrive/"
install -m 644 "$HERE/module/wardrive/wardrive_store.py" "$HERE/module/wardrive/keyglyph.py" "$HERE/module/wardrive/module.py" "$HERE/module/wardrive/module.json" \
  "$STAGE/opt/gothi/modules/wardrive/"

SECTION=user/utilities
DEPENDS="gothi (>= 0.16.1), gothi-gps (>= 0.3.2), python3.11"
DISPLAY_NAME="gothi: wardriving"
SHORT_DESC="Record Wi-Fi networks with their GPS position (passive)"
LONG_DESC="A background session that scans for Wi-Fi networks every few seconds and stores each with the place where its signal was the strongest, in MyDocs/gothi/wardrive or on the memory card, with the detail of every scan (for a better place on a computer).
In gothi: Modules / Wardriving (session, settings, statistics, list of networks, export as WiGLE CSV or KML).
From a shell, as the user: python3 /opt/gothi/modules/wardrive/wardrive_run.py start, status, stop.
Passive only: nothing connects and nothing is uploaded. A list of network names with places is personal data: think before you share it."
debpack_build
