#!/bin/bash
# Final matrix, then parse the logs and draw the plots.
#   E1: 3 modes x bulk {0,1} x 5 reps, no failure        = 30 runs
#   E2: 3 modes x 5 reps, bulk 0, s1-s2 cut at t = 20 s   = 15 runs
# Interleaved: each repetition goes through all 9 combinations before
# the next one starts, so slow drift in the VM hits every mode equally.
# Usage (from the repo root):  bash measurement/run_all.sh [duration]
DURATION=${1:-60}
REPS=5
cd "$(dirname "$0")/.." || exit 1

TOTAL=$(( REPS * 9 ))
n=0
for rep in $(seq 1 $REPS); do
  for mode in static reactive failover; do
    # E1 (bulk 0 and 1, no failure), then E2 (bulk 0, with failure)
    for combo in "0 0" "1 0" "0 1"; do
      set -- $combo   # $1 = bulk, $2 = fail
      n=$(( n + 1 ))
      echo "=== run $n/$TOTAL: mode=$mode bulk=$1 fail=$2 rep=$rep ($(date +%H:%M:%S))"
      sudo python3 measurement/run_test.py --mode $mode --bulk $1 --fail $2 \
           --rep $rep --duration $DURATION
    done
  done
done

# These two do not need root.
python3 measurement/parse_results.py
python3 measurement/plot_results.py
