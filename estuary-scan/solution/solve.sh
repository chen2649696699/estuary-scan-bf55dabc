#!/bin/sh
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
WORK=${1:-/app}
test -f "$WORK/estuary/core.py"
cp "$HERE/paging.py" "$WORK/estuary/paging.py"
cp "$HERE/test_paging.py" "$WORK/test_paging.py"
