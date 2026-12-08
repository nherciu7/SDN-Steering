#!/bin/bash
# Cut the primary link s1-s2 during a run, or bring it back.
#
#   sudo bash topology/link_failure.sh [delay_seconds]   wait, then cut (default 20 s)
#   sudo bash topology/link_failure.sh restore           bring the link back up
#
# The switch interfaces live in the root namespace, so this works from a
# normal terminal while Mininet is running. Needs root.

set -e  # stop at the first command that fails (e.g. Mininet not running)

# The two ends of the s1-s2 link: s1 port 4 and s2 port 1.
END1=s1-eth4
END2=s2-eth1

if [ "$1" = "restore" ]; then
    ip link set $END1 up
    ip link set $END2 up
    echo "link s1-s2 UP   at $(date +%s.%N)"
    exit 0
fi

DELAY=${1:-20}   # first argument, or 20 if there is none
echo "link s1-s2 goes down in $DELAY s"
sleep "$DELAY"

# Take the time just before the cut: this is the moment the failure starts.
T=$(date +%s.%N)
# Cut BOTH ends, like a real cable cut: each switch sees its own port go down.
ip link set $END1 down
ip link set $END2 down
echo "link s1-s2 DOWN at $T"
