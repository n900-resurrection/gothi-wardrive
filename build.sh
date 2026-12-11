#!/bin/bash
# Pure Python: syntax and unit tests (made-up networks and places; needs the library of gothi from apps/n900-gothi); nothing is compiled.
set -euo pipefail
cd /project/apps/gothi-wardrive
for f in module/wardrive/*.py; do python3 -I -c "import ast,sys; ast.parse(open('$f').read())"; done
python3 -I -m unittest discover -s tests
