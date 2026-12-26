#!/bin/sh
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
LOGDIR=${2:-/logs/verifier}
mkdir -p "$LOGDIR"
printf '0\n' > "$LOGDIR/reward.txt"
exec python3 -I -S -B "$HERE/grade.py" "${1:-/app}" "$LOGDIR"
