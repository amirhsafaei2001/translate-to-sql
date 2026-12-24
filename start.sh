#!/bin/sh
# Installs on the first run, then starts Translate To SQL. See README.md.
folder=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
for python in python3 python3.14 python3.13 python3.12 python; do
    if "$python" -c 'import sys; sys.exit(sys.version_info < (3, 12))' >/dev/null 2>&1; then
        exec "$python" -X utf8 "$folder/launch.py" "$@"
    fi
done
echo "Python 3.12 or newer was not found. Install it first: https://www.python.org" >&2
exit 1
